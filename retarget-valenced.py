#!/usr/bin/env python3
"""Retarget the official Valenced bundle + loader to another Discord rehost APK.

What it does:
  1. Reads the target APK's package name, versionName and resource package.
  2. Retargets Valenced's discord-patches.jar (DiscordKt.class constants) and
     repacks it into a locally-signed .reseam bundle.
  3. Retargets the Valenced loader APK (TARGET_PACKAGE / FixResources), adds a
     one-time guard around the Valenced script injector, embeds the patched
     bundle and official repo-index snapshot, and seeds the default repository
     before any JS runs. Rebuilds and signs the loader.
  4. Runs Reseam `patch` on the original APK with the retargeted bundle/loader.

By default only the `valenced` patch is applied, so the APK keeps Gacord's
original package name, launcher label and icon. Pass --valenced-branding to
instead build the side-by-side app.valenced / Valenced-branded APK.

Requires: Python 3.9+, Java (for baksmali/smali), Android build-tools
(aapt, zipalign, apksigner). Paths to build-tools are auto-detected.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor"
PATCH_PREFIX = "valenced/app.valenced.patches.discord."
PATCH_VALENCED = PATCH_PREFIX + "valenced"


def log(msg: str) -> None:
    print(f"[retarget] {msg}", flush=True)


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    log("+ " + " ".join(str(c) for c in cmd))
    return subprocess.run([str(c) for c in cmd], check=True, **kwargs)


def find_build_tool(name: str) -> str | None:
    candidates: list[Path] = []
    env_bt = os.environ.get("ANDROID_BUILD_TOOLS")
    if env_bt:
        candidates.append(Path(env_bt))
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk = os.environ.get(env)
        if sdk:
            bt = Path(sdk) / "build-tools"
            if bt.is_dir():
                candidates.extend(sorted((p for p in bt.iterdir() if p.is_dir()), reverse=True))
    for base in (
        Path.home() / "android-sdk" / "build-tools",
        Path("/config/android-sdk/build-tools"),
        Path.home() / "Android" / "Sdk" / "build-tools",
        Path("/opt/android-sdk/build-tools"),
    ):
        if base.is_dir():
            candidates.extend(sorted((p for p in base.iterdir() if p.is_dir()), reverse=True))
    for d in candidates:
        tool = d / name
        if tool.exists():
            return str(tool)
    return shutil.which(name)


def require_tool(name: str) -> str:
    tool = find_build_tool(name)
    if not tool:
        sys.exit(f"error: could not find Android build-tool '{name}' (set ANDROID_BUILD_TOOLS)")
    return tool


def detect_apk_metadata(aapt: str, apk: Path) -> tuple[str, str, str]:
    out = subprocess.check_output([aapt, "dump", "badging", str(apk)], text=True, errors="replace")
    m = re.search(r"^package: name='([^']+)' versionCode='([^']*)' versionName='([^']*)'", out, re.M)
    if not m:
        raise RuntimeError("could not parse aapt dump badging output")
    manifest_pkg, version_code, version_name = m.groups()

    resources_pkg = manifest_pkg
    try:
        res = subprocess.check_output([aapt, "dump", "resources", str(apk)], text=True, errors="replace")
        r = re.search(r"^Package Group \d+ id=0x[0-9a-fA-F]+ packageCount=\d+ name=(\S+)", res, re.M)
        if r:
            resources_pkg = r.group(1)
    except subprocess.CalledProcessError:
        pass
    return manifest_pkg, version_name, resources_pkg


def patch_class_file(data: bytes, target_pkg: str, target_version: str) -> bytes:
    """Rewrite the package/version UTF-8 constants in DiscordKt.class."""
    if data[:4] != b"\xca\xfe\xba\xbe":
        raise ValueError("not a Java class file")
    cp_count = struct.unpack_from(">H", data, 8)[0]
    out = bytearray(data[:10])
    pos = 10
    i = 1
    pkg_repl = 0
    ver_repl = 0
    version_pat = re.compile(rb"^\d+\.\d+ - (?:Stable|PTB|Canary)$")
    while i < cp_count:
        tag = data[pos]
        if tag == 1:  # CONSTANT_Utf8
            ln = struct.unpack_from(">H", data, pos + 1)[0]
            raw = data[pos + 3 : pos + 3 + ln]
            new = raw
            if raw == b"com.discord":
                new = target_pkg.encode("utf-8")
                pkg_repl += 1
            elif version_pat.match(raw):
                new = target_version.encode("utf-8")
                ver_repl += 1
            out.append(1)
            out += struct.pack(">H", len(new)) + new
            pos += 3 + ln
        elif tag in (3, 4):  # Integer, Float
            out += data[pos : pos + 5]
            pos += 5
        elif tag in (5, 6):  # Long, Double (take two pool slots)
            out += data[pos : pos + 9]
            pos += 9
            i += 1
        elif tag in (7, 8, 16, 19, 20):  # Class, String, MethodType, Module, Package
            out += data[pos : pos + 3]
            pos += 3
        elif tag in (9, 10, 11, 12, 17, 18):  # Fieldref, Methodref, InterfaceMethodref, NameAndType, Dynamic, InvokeDynamic
            out += data[pos : pos + 5]
            pos += 5
        elif tag == 15:  # MethodHandle
            out += data[pos : pos + 4]
            pos += 4
        else:
            raise ValueError(f"unknown constant-pool tag {tag} at index {i}")
        i += 1
    if pkg_repl != 1 or ver_repl != 1:
        raise ValueError(f"unexpected DiscordKt.class constants: package={pkg_repl}, version={ver_repl}")
    out += data[pos:]
    return bytes(out)


def retarget_jar(src_jar: Path, out_jar: Path, target_pkg: str, target_version: str) -> None:
    patched = 0
    with zipfile.ZipFile(src_jar) as zin, zipfile.ZipFile(out_jar, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "app/valenced/patches/discord/DiscordKt.class":
                data = patch_class_file(data, target_pkg, target_version)
                patched += 1
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            zi.compress_type = item.compress_type
            zi.external_attr = item.external_attr
            zi.internal_attr = item.internal_attr
            zi.create_system = item.create_system
            zout.writestr(zi, data)
    if patched != 1:
        raise RuntimeError("DiscordKt.class not found in Valenced bundle jar")


def build_bundle(bundle_src: Path, bundle_out: Path, bundle_key: Path, reseam: Path,
                 target_pkg: str, target_version: str, work: Path) -> str:
    stage = work / "bundle_stage"
    stage.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(bundle_src) as z:
        for name in ("mimetype", "manifest.toml", "discord-patches.jar"):
            (stage / name).write_bytes(z.read(name))
    original_jar = stage / "discord-patches.jar"
    patched_jar = stage / "discord-patches.patched.jar"
    retarget_jar(original_jar, patched_jar, target_pkg, target_version)
    patched_jar.replace(original_jar)

    run([reseam, "bundle", "pack", stage, "--key", bundle_key, "--out", bundle_out])
    pubkey = subprocess.check_output(
        [str(reseam), "bundle", "pubkey", "--key", str(bundle_key)], text=True
    ).strip()
    if not re.fullmatch(r"[0-9a-f]{64}", pubkey):
        raise RuntimeError(f"unexpected bundle pubkey output: {pubkey!r}")
    return pubkey


def patch_loader_smali(smali_dir: Path, target_pkg: str) -> None:
    root = smali_dir / "app" / "valenced" / "xposed"
    if not root.is_dir():
        raise RuntimeError("unexpected loader smali layout")
    replacements = 0
    for path in root.rglob("*.smali"):
        text = path.read_text(encoding="utf-8")
        count = text.count('"com.discord"')
        if count:
            path.write_text(text.replace('"com.discord"', f'"{target_pkg}"'), encoding="utf-8")
            replacements += count
    if replacements == 0:
        raise RuntimeError('no exact "com.discord" constants found in loader smali')

    # Gacord calls loadScriptFromAssets twice (payload.js, then the main bundle).
    # Make Valenced's script injector run only once per process.
    script_loader = root / "tweaks" / "ValencedScriptLoaderKt.smali"
    text = script_loader.read_text(encoding="utf-8")
    if "valencedScriptsLoaded" not in text:
        field_anchor = ".field private static final valencedScriptLoader$delegate:Lkotlin/properties/ReadOnlyProperty;"
        if text.count(field_anchor) != 1:
            raise RuntimeError("could not find ValencedScriptLoaderKt field anchor")
        text = text.replace(
            field_anchor,
            field_anchor
            + "\n\n.field private static valencedScriptsLoaded:Z",
        )
        method_anchor = """.method private static final runValencedScripts(Lapp/valenced/xposed/tweaks/base/InjectorScope;)V
    .registers 11

    .line 20"""
        guard = """.method private static final runValencedScripts(Lapp/valenced/xposed/tweaks/base/InjectorScope;)V
    .registers 11

    sget-boolean v0, Lapp/valenced/xposed/tweaks/ValencedScriptLoaderKt;->valencedScriptsLoaded:Z

    if-eqz v0, :cond_guard_ok

    return-void

    :cond_guard_ok
    const/4 v0, 0x1

    sput-boolean v0, Lapp/valenced/xposed/tweaks/ValencedScriptLoaderKt;->valencedScriptsLoaded:Z

    .line 20"""
        if text.count(method_anchor) != 1:
            raise RuntimeError("could not find ValencedScriptLoaderKt method anchor")
        text = text.replace(method_anchor, guard)
        script_loader.write_text(text, encoding="utf-8")

    # Seed the official community repo and its index cache before any JS runs,
    # so the theme-stub installer can resolve plugins even if refresh is slow/fails.
    repo_methods = root / "tweaks" / "plugins" / "repos" / "RepoMethodsKt.smali"
    text = repo_methods.read_text(encoding="utf-8")
    if "DefaultRepoSeedKt" not in text:
        anchor = """    invoke-virtual {v1, v0}, Lapp/valenced/plugins/repos/SourcesStore;->ensureLoaded(Lapp/valenced/plugins/PluginPaths;)Ljava/util/Map;

    .line 50"""
        replacement = """    invoke-virtual {v1, v0}, Lapp/valenced/plugins/repos/SourcesStore;->ensureLoaded(Lapp/valenced/plugins/PluginPaths;)Ljava/util/Map;

    invoke-static {p0}, Lapp/valenced/xposed/tweaks/plugins/repos/DefaultRepoSeedKt;->seed(Lapp/valenced/xposed/Tweak;)V

    .line 50"""
        if text.count(anchor) != 1:
            raise RuntimeError("could not find RepoMethodsKt ensureLoaded anchor")
        text = text.replace(anchor, replacement)
        repo_methods.write_text(text, encoding="utf-8")


def patch_ktor_http_engine(smali_dir: Path) -> None:
    """Work around Ktor 3.5.1's synthetic-accessor calls on an interface.

    Ktor 3.5.1 exposes ``checkExtensions``, ``executeWithinCallContext`` and
    ``getClosed`` as private methods on the ``HttpClientEngine`` interface and
    reaches them through synthetic ``access$*`` interface-static methods. Some
    ART verifiers reject ``invoke-static`` targeting an interface with
    ``IncompatibleClassChangeError: Found interface HttpClientEngine, but class
    was expected`` (KTOR-9637 / KTOR-9357).

    Make the three helpers public interface default methods, call them
    directly with ``invoke-interface`` from ``install$1`` and the coroutine
    helpers, and remove the now-unused synthetic accessors. The ``$DefaultImpls``
    binary-compat shims are not on this path and stay untouched.
    """
    engine_dir = smali_dir / "io" / "ktor" / "client" / "engine"

    def edit(name: str, replacements: list[tuple[str, str]], removals: list[str] = ()) -> None:
        path = engine_dir / name
        if not path.is_file():
            raise RuntimeError(f"missing Ktor HTTP engine smali: {path}")
        text = path.read_text(encoding="utf-8")
        for old, new in replacements:
            count = text.count(old)
            if count != 1:
                raise RuntimeError(f"unexpected count {count} for {old!r} in {name}")
            text = text.replace(old, new)
        for method_prefix in removals:
            if text.count(method_prefix) != 1:
                raise RuntimeError(f"unexpected count for {method_prefix!r} in {name}")
            start = text.index(method_prefix)
            end = text.index("\n.end method\n", start) + len("\n.end method\n")
            while end < len(text) and text[end] == "\n":
                end += 1
            text = text[:start] + text[end:]
        path.write_text(text, encoding="utf-8")

    edit("HttpClientEngine.smali", [
        (".method private checkExtensions(", ".method public checkExtensions("),
        (".method private executeWithinCallContext(", ".method public executeWithinCallContext("),
        (".method private getClosed()Z", ".method public getClosed()Z"),
    ], removals=[
        ".method public static synthetic access$checkExtensions(",
        ".method public static synthetic access$executeWithinCallContext(",
        ".method public static synthetic access$getClosed(",
    ])
    edit("HttpClientEngine$install$1.smali", [
        ("invoke-static {v6, v3}, Lio/ktor/client/engine/HttpClientEngine;->access$checkExtensions(Lio/ktor/client/engine/HttpClientEngine;Lio/ktor/client/request/HttpRequestData;)V",
         "invoke-interface {v6, v3}, Lio/ktor/client/engine/HttpClientEngine;->checkExtensions(Lio/ktor/client/request/HttpRequestData;)V"),
        ("invoke-static {v6, v3, v7}, Lio/ktor/client/engine/HttpClientEngine;->access$executeWithinCallContext(Lio/ktor/client/engine/HttpClientEngine;Lio/ktor/client/request/HttpRequestData;Lkotlin/coroutines/Continuation;)Ljava/lang/Object;",
         "invoke-interface {v6, v3, v7}, Lio/ktor/client/engine/HttpClientEngine;->executeWithinCallContext(Lio/ktor/client/request/HttpRequestData;Lkotlin/coroutines/Continuation;)Ljava/lang/Object;"),
    ])
    edit("HttpClientEngine$executeWithinCallContext$1.smali", [
        ("invoke-static {p1, v0, p0}, Lio/ktor/client/engine/HttpClientEngine;->access$executeWithinCallContext(Lio/ktor/client/engine/HttpClientEngine;Lio/ktor/client/request/HttpRequestData;Lkotlin/coroutines/Continuation;)Ljava/lang/Object;",
         "invoke-interface {p1, v0, p0}, Lio/ktor/client/engine/HttpClientEngine;->executeWithinCallContext(Lio/ktor/client/request/HttpRequestData;Lkotlin/coroutines/Continuation;)Ljava/lang/Object;"),
    ])
    edit("HttpClientEngine$executeWithinCallContext$2.smali", [
        ("invoke-static {p1}, Lio/ktor/client/engine/HttpClientEngine;->access$getClosed(Lio/ktor/client/engine/HttpClientEngine;)Z",
         "invoke-interface {p1}, Lio/ktor/client/engine/HttpClientEngine;->getClosed()Z"),
    ])


def build_loader(loader_src: Path, loader_out: Path, target_pkg: str, work: Path,
                 baksmali: Path, smali: Path, zipalign: str, apksigner: str,
                 keystore: Path, keystore_password: str,
                 bundle_asset: Path | None = None,
                 repo_index_asset: Path | None = None) -> None:
    loader_work = work / "loader"
    loader_work.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(loader_src) as z:
        (loader_work / "classes.dex").write_bytes(z.read("classes.dex"))
    smali_dir = loader_work / "smali"
    if smali_dir.exists():
        shutil.rmtree(smali_dir)
    run(["java", "-jar", baksmali, "d", loader_work / "classes.dex", "-o", smali_dir])
    patch_loader_smali(smali_dir, target_pkg)
    patch_ktor_http_engine(smali_dir)
    seed_smali = VENDOR / "DefaultRepoSeedKt.smali"
    if not seed_smali.is_file():
        raise RuntimeError(f"missing seed smali: {seed_smali}")
    seed_dir = smali_dir / "app" / "valenced" / "xposed" / "tweaks" / "plugins" / "repos"
    shutil.copyfile(seed_smali, seed_dir / "DefaultRepoSeedKt.smali")
    new_dex = loader_work / "classes.new.dex"
    # The loader's minSdk is 24 (DEX 037). Smali defaults to API 15 (DEX 035),
    # which makes ART treat Ktor's interface default methods as legacy classes
    # (IncompatibleClassChangeError: Found interface HttpClientEngine...).
    run(["java", "-jar", smali, "a", "-a", "24", smali_dir, "-o", new_dex])

    unsigned = loader_work / "loader-unsigned.apk"
    bundle_bytes = bundle_asset.read_bytes() if bundle_asset else None
    repo_index_bytes = repo_index_asset.read_bytes() if repo_index_asset else None
    with zipfile.ZipFile(loader_src) as zin, zipfile.ZipFile(unsigned, "w") as zout:
        for item in zin.infolist():
            if item.filename == "classes.dex":
                data = new_dex.read_bytes()
            elif item.filename == "assets/valenced.bundle" and bundle_bytes is not None:
                data = bundle_bytes
            else:
                data = zin.read(item.filename)
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            zi.compress_type = item.compress_type
            zi.external_attr = item.external_attr
            zout.writestr(zi, data)
        if repo_index_bytes is not None:
            zi = zipfile.ZipInfo("assets/default-repo-index.json", date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(zi, repo_index_bytes)
    aligned = loader_work / "loader-aligned.apk"
    run([zipalign, "-f", "-p", "4", unsigned, aligned])
    run([
        apksigner, "sign",
        "--ks", keystore,
        "--ks-pass", f"pass:{keystore_password}",
        "--key-pass", f"pass:{keystore_password}",
        "--out", loader_out,
        aligned,
    ])
    idsig = Path(str(loader_out) + ".idsig")
    if idsig.exists():
        idsig.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("apk", type=Path, help="Original rehost APK to patch")
    parser.add_argument("--out", type=Path, help="Output patched APK (default: <apk-stem>-valenced.apk)")
    parser.add_argument("--package", help="Target manifest package (default: read from APK)")
    parser.add_argument("--version", help="Target versionName, e.g. '359.20 - Stable' (default: read from APK)")
    parser.add_argument("--resources-package", help="Resource package the loader should target (default: detected)")
    parser.add_argument("--loader", type=Path, default=VENDOR / "valenced-loader-1.4.3.apk")
    parser.add_argument("--bundle-asset", type=Path, default=VENDOR / "valenced-1.4.3-patched.bundle", help="Valenced bundle asset to embed in the loader APK")
    parser.add_argument("--repo-index", type=Path, default=VENDOR / "community-index.json", help="Official repo index snapshot seeded into the loader cache on first boot")
    parser.add_argument("--bundle", type=Path, default=VENDOR / "valenced-1.4.3.reseam")
    parser.add_argument("--bundle-key", type=Path, default=VENDOR / "bundle.key")
    parser.add_argument("--reseam", type=Path, default=VENDOR / "reseam")
    parser.add_argument("--baksmali", type=Path, default=VENDOR / "baksmali.jar")
    parser.add_argument("--smali", type=Path, default=VENDOR / "smali.jar")
    parser.add_argument("--keystore", type=Path, default=VENDOR / "gacord-signing.p12")
    parser.add_argument("--keystore-password", default="gacord123")
    parser.add_argument("--valenced-branding", action="store_true", help="Apply the side-by-side Valenced branding (app.valenced / Valenced / Valenced icon) instead of keeping Gacord's identity")
    parser.add_argument("--work-dir", type=Path, help="Keep intermediate files in this directory")
    args = parser.parse_args()

    apk = args.apk.resolve()
    if not apk.is_file():
        sys.exit(f"error: APK not found: {apk}")
    for p, label in [
        (args.loader, "--loader"), (args.bundle_asset, "--bundle-asset"), (args.repo_index, "--repo-index"),
        (args.bundle, "--bundle"),
        (args.bundle_key, "--bundle-key"), (args.reseam, "--reseam"),
        (args.baksmali, "--baksmali"), (args.smali, "--smali"),
        (args.keystore, "--keystore"),
    ]:
        if not p.is_file():
            sys.exit(f"error: {label} not found: {p}")
    out = args.out.resolve() if args.out else Path.cwd() / f"{apk.stem}-valenced.apk"

    pkg = args.package
    version = args.version
    resources_pkg = args.resources_package
    if not (pkg and version and resources_pkg):
        aapt = find_build_tool("aapt")
        if not aapt:
            sys.exit("error: aapt not found; pass --package, --version and --resources-package")
        det_pkg, det_ver, det_res = detect_apk_metadata(aapt, apk)
        pkg = pkg or det_pkg
        version = version or det_ver
        resources_pkg = resources_pkg or (pkg if args.package else det_res)
    pkg_re = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
    for value, label in ((pkg, "package"), (resources_pkg, "resources package")):
        if not pkg_re.fullmatch(value):
            sys.exit(f"error: invalid {label}: {value!r}")

    zipalign = require_tool("zipalign")
    apksigner = require_tool("apksigner")
    reseam = args.reseam.resolve()

    temp_ctx = None
    if args.work_dir:
        work = args.work_dir.resolve()
        work.mkdir(parents=True, exist_ok=True)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="valenced-retarget-")
        work = Path(temp_ctx.name)

    try:
        log(f"APK: {apk}")
        log(f"target package={pkg!r} version={version!r} resources={resources_pkg!r}")

        bundle_out = work / "retargeted.reseam"
        pubkey = build_bundle(
            args.bundle.resolve(), bundle_out, args.bundle_key.resolve(), reseam,
            pkg, version, work,
        )
        log(f"bundle signed with our key, trust={pubkey}")

        loader_out = work / "valenced-loader-retargeted.apk"
        build_loader(
            args.loader.resolve(), loader_out, resources_pkg, work,
            args.baksmali.resolve(), args.smali.resolve(), zipalign, apksigner,
            args.keystore.resolve(), args.keystore_password,
            args.bundle_asset.resolve(), args.repo_index.resolve(),
        )
        log(f"retargeted loader: {loader_out}")

        cmd = [
            str(reseam), "patch", str(apk),
            "--bundle", str(bundle_out),
            "--trust", pubkey,
            "--option", f"{PATCH_VALENCED}.module={loader_out}",
            "--keystore", str(args.keystore.resolve()),
            "--keystore-password", args.keystore_password,
            "--output", str(out),
        ]
        if args.valenced_branding:
            cmd += ["--preset", "recommended"]
        else:
            cmd += ["--preset", "none", "--enable", PATCH_VALENCED]
        run(cmd)
        if not out.is_file():
            sys.exit(f"error: expected output not produced: {out}")
        log(f"done: {out} ({out.stat().st_size} bytes)")
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
