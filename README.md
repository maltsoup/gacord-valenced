# Gacord patched with Valenced

`gacord-valenced.apk` is the Gacord rehost APK (`com.gacord`, `359.20 - Stable`, versionCode `359020`) patched with the official Valenced loader/bundle (1.4.3) retargeted to Gacord — while **keeping Gacord's own branding**: package `com.gacord`, label **Gacord**, and Gacord's original icon.

The current build (fix 3) is published as `gacord-valenced-fix3.apk` on the GitHub release page.

## Quick install

```bash
adb uninstall com.gacord   # only if the original Gacord or a differently-signed build is installed
adb install gacord-valenced.apk
```

- Package: `com.gacord` (same identity as original Gacord)
- Label: **Gacord**
- Icon: original Gacord icon (`res/mipmap-anydpi-v26/ic_logo_square.xml`)
- Only the `valenced` patch is enabled; `changeAppName`, `changePackageName`, and `valencedIcon` are **not** applied.
- Signed with a local test key (`CN=Gacord Valenced, O=Local, C=US`, EC P-256), which differs from the official Gacord signature. Uninstall the original Gacord before installing, or use `./retarget-valenced.py ... --valenced-branding` to build the side-by-side `app.valenced` variant.
- `arm64-v8a` only (same as original Gacord). Reseam raises `minSdk` from 24 to 28 and leaves `targetSdk` 36.
- Installing over the previous patched build is fine; its existing app data is repaired on launch by the native repo seeder. Clear app data if you want a clean plugin state.

> **Runtime status:** on a Gacord device, fix 2 got past the startup repository error (native seed + `[v2]` retry code ran) and then hit a Ktor `IncompatibleClassChangeError` on `HttpClientEngine` during plugin download/update. Fix 3 rebuilds the loader DEX at API 24 (DEX 037) and removes Ktor 3.5.1's private interface helpers / synthetic interface-static accessors by making them public default methods called with `invoke-interface`; the error toast is now labelled `[v3]`. It is statically verified but not yet re-tested on a device. See [Caveats](#caveats).

## Files

| Path | Description |
| --- | --- |
| `gacord-valenced.apk` | Patched, aligned and signed output APK (~250 MB), Gacord-branded |
| `SHA256SUMS` | Hashes for this folder |
| `retarget-valenced.py` | End-to-end retargeting script for Gacord-like rehosts |
| `retargeted/gacord-valenced.reseam` | Valenced bundle retargeted to `com.gacord` / `359.20 - Stable` |
| `retargeted/valenced-loader-1.4.3-gacord.apk` | Patched Valenced loader embedded in `gacord-valenced.apk` (includes repo seed + Ktor `HttpClientEngine` fix) |
| `vendor/valenced-1.4.3-patched.bundle` | Official 1.4.3 Hermes bundle rebuilt with the startup repo fix (`[v3]` marker on errors) |
| `vendor/community-index.json` | Snapshot of the official community repo index embedded in the loader |
| `vendor/DefaultRepoSeedKt.smali` | Native smali injected into the loader to seed `repos.json` + cached index before JS loads |
| `vendor/` | Official Valenced 1.4.3 bundle/loader, Reseam CLI, baksmali/smali, local signing keys |

## What was changed

1. **Patch bundle metadata/constants**
   - Official `discord-patches.jar` has `app/valenced/patches/discord/DiscordKt.class` with package `com.discord` and version `358.15 - Stable`.
   - Rewrote those constants in the JVM class constant pool to `com.gacord` and `359.20 - Stable`.
   - Repacked and signed the bundle with the local Reseam bundle key (`c647f6b670f90cd9ddf62e0478c628bd881b38c14749cea03af6d68acb7294ed`).

2. **Retarget the Valenced loader module (`app.valenced.xposed`)**
   - `ValencedConstants.TARGET_PACKAGE`: `com.discord` → `com.gacord`.
   - `FixResourcesKt`: both `"com.discord"` literals → `"com.gacord"`.
   - Since the delivered APK is packaged as `com.gacord` and its resource table is also `com.gacord`, `FixResources` sees host package == target package and returns early; the resources already resolve under `com.gacord`.
   - Added a one-time guard (`ValencedScriptLoaderKt.valencedScriptsLoaded`) around the Valenced script injector: Gacord calls `loadScriptFromAssets` twice before its main bundle (`assets/gacord/payload.js`, then `assets/index.android.bundle`), which would otherwise inject `assets/valenced.bundle` twice.
   - Rebuilt `classes.dex` at API 24 so the DEX magic is `037` (matching the official loader; smali's default would be `035`).
   - Patched Ktor's `io.ktor.client.engine.HttpClientEngine` (see section 5), then repacked the loader APK, zipaligned and signed it with the local key.

3. **Fix startup repo seeding (native + bundle patch)**
   - Rebuilt the official 1.4.3 bundle from the exact release commit (`1919252`); before patching, the rebuild reproduced the official `assets/valenced.bundle` byte-for-byte.
   - The startup error (`valenced.api.themes` / `valenced.settings.themes`: `Plugin '...' is not available from any repository`) came from `valenced.settings.themes` running `updatePlugins` before the official repository (`https://community.valenced.app/index.json`) existed, was enabled, or had a cached index.
   - **Native seed:** `DefaultRepoSeedKt.seed` is called from the `pluginRepos` tweak (before the script loader injects JS). It loads `RepoStore`, ensures the official repo is present and `enabled: true` (prepends it if missing, enables it if disabled), and — if no valid cached index exists — writes the bundled `assets/default-repo-index.json` snapshot to `repos/cache/<sha256(url)>/index.json`. It never overwrites an existing cache and logs under tag `ValencedSeed`.
   - **Bundle patch:** `valenced.settings.themes` now ensures the default repo exists **and is enabled**, refreshes it on failure, and retries failed updates up to 5 attempts with exponential backoff. If errors remain, the toast is labelled `[v3]`.
   - `valenced.settings.plugins` repo restore now persists `defaultRepoRestored` and refreshes immediately (`addDefaultRepoIfNeeded(true)`).
   - The bundle manifest is unchanged; the patched bundle (`vendor/valenced-1.4.3-patched.bundle`) and index snapshot are embedded into the loader APK by `retarget-valenced.py`.

4. **Reseam patch**
   - `--preset none --enable valenced/app.valenced.patches.discord.valenced` applies only the `valenced` patch.
   - `valenced` loads `retargeted/valenced-loader-1.4.3-gacord.apk` as the Xposed module.
   - Result: package `com.gacord`, label `Gacord`, original Gacord icon, resources package `com.gacord`, LSPatch metaloader in front of `com.discord.phoenix_launch.FatClientComponentFactory`.

5. **Fix Ktor `HttpClientEngine` runtime crash (fix 3)**
   - The fix 2 on-device toast showed: `Errors occurred while updating plugins [v2]: valenced.api.themes: Found interface io.ktor.client.engine.HttpClientEngine, but class was expected (declaration ... appears in /data/user/0/com.gacord/Anonymous-DexFile@....jar)` (same for `valenced.settings.themes`).
   - Ktor 3.5.1 declares `checkExtensions`, `executeWithinCallContext` and `getClosed` as **private methods on the `HttpClientEngine` interface**, called through synthetic interface-static `access$*` accessors. Some ART verifiers reject that (KTOR-9637 / KTOR-9357, the same bug Ktor fixed by moving these helpers to file-level statics in 3.5.1-eap-1630).
   - `retarget-valenced.py` now converts those three methods to public interface default methods, rewrites the four executed-path calls (`HttpClientEngine$install$1` ×2, `$executeWithinCallContext$1`, `$executeWithinCallContext$2`) from interface-static accessors to `invoke-interface` on the methods directly, and removes the three now-unused synthetic accessors. The `$DefaultImpls` binary-compat shims are left untouched (not on the runtime path).
   - Smali is assembled with `-a 24`, producing DEX 037 instead of 035. The resulting DEX has **zero private methods on interfaces**, no references to the removed accessors, and all four hot-path calls use `invoke-interface`.

Gacord's own assets (`assets/gacord/payload.js`, `assets/index.android.bundle`, `assets/index.android.bundle.patch`) and native libraries are byte-identical to the original APK.

## Retargeting another rehost APK

```bash
cd gacord-valenced
./retarget-valenced.py /path/to/Rehost.apk --out build/Rehost-valenced.apk --work-dir build/work
```

By default this applies only the `valenced` patch, preserving the target app's package name, label and icon.

The script reads the APK's package, `versionName` and resource package via `aapt`, then:

1. Retargets `DiscordKt.class` constants and packs a locally-signed `.reseam` bundle.
2. Retargets the loader smali (`TARGET_PACKAGE`, `FixResources`), applies the one-time injector guard, patches Ktor's `HttpClientEngine` accessors, inserts the repo seed and bundled index asset, rebuilds the DEX at API 24, and re-signs the loader.
3. Runs Reseam `patch` with the retargeted bundle/loader and signs the APK.

Useful options:

- `--package com.example.rehost` / `--version "123.4 - Stable"` — override auto-detected values.
- `--resources-package com.example.rehost` — override loader resource package.
- `--bundle-asset PATH` — embed a different patched Valenced Hermes bundle in the loader.
- `--repo-index PATH` — embed a different official repo index snapshot to seed on first boot.
- `--valenced-branding` — apply the 4-patch side-by-side Valenced branding (`app.valenced`, label `Valenced`, Valenced icon) instead of keeping the app's identity.
- `--out`, `--work-dir` — output path and retained intermediates.

Requirements: Python 3.9+, Java (JDK 17+; tested with JDK 25), Android build-tools (`aapt`, `zipalign`, `apksigner`). Build-tools are found through `ANDROID_BUILD_TOOLS`, `ANDROID_HOME`, `ANDROID_SDK_ROOT`, `~/android-sdk/build-tools`, or `PATH`.

### Manual Reseam command for Gacord

```bash
PUB=c647f6b670f90cd9ddf62e0478c628bd881b38c14749cea03af6d68acb7294ed
vendor/reseam patch /path/to/Gacord.apk \
  --bundle retargeted/gacord-valenced.reseam --trust "$PUB" \
  --preset none --enable valenced/app.valenced.patches.discord.valenced \
  --option "valenced/app.valenced.patches.discord.valenced.module=$PWD/retargeted/valenced-loader-1.4.3-gacord.apk" \
  --keystore vendor/gacord-signing.p12 --keystore-password gacord123 \
  --output build/gacord-valenced.apk
```

For the side-by-side Valenced-branded variant, replace `--preset none --enable ...` with `--preset recommended`.

## Verification performed

- `apksigner verify`: v2 signature verifies; signer `CN=Gacord Valenced, O=Local, C=US`.
- `aapt dump badging`: package `com.gacord`, versionCode `359020`, versionName `359.20 - Stable`, label `Gacord`, original icon `res/mipmap-anydpi-v26/ic_logo_square.xml`, `sdkVersion 28`, `targetSdkVersion 36`, native-code `arm64-v8a`.
- `aapt dump resources`: package group `com.gacord`.
- Embedded `assets/lspatch/modules/app.valenced.xposed.apk` SHA-256 matches `retargeted/valenced-loader-1.4.3-gacord.apk`; its `classes.dex` contains the retargeted constants, the one-time guard, `DefaultRepoSeedKt.seed` and the `ValencedSeed` log tag.
- Loader `classes.dex`: DEX magic `037`; `HttpClientEngine.checkExtensions`, `executeWithinCallContext` and `getClosed` are public default methods; `install$1`/coroutine helpers invoke them with `invoke-interface`; the three old `access$*` accessors are gone; no interface in the loader DEX declares private methods.
- Loader assets: `assets/valenced.bundle` matches `vendor/valenced-1.4.3-patched.bundle`; `assets/default-repo-index.json` matches `vendor/community-index.json`; `assets/manifest.json` contents match the official loader manifest.
- Official community index snapshot contains 59 plugins including `valenced.api.themes` 1.1.0 and `valenced.settings.themes` 1.0.3 with reachable artifact URLs.
- `assets/lspatch/config.json`: `useManager:false`, no added permissions, `injectDocumentsProvider:false`, component factory `com.discord.phoenix_launch.FatClientComponentFactory`.
- Gacord assets and native libs: 50 files checked, 0 changed/missing.
- Hermes bytecode magic/version: both the Gacord bundle and Valenced bundle are Hermes v98 (`0x1f1903c103bc1fc6`).
- Static bridge/class checks against Gacord DEX: `Arguments`, `ReadableMap`, `Promise`, `NativeArray`, `ReactInstance`, `FileReaderModule`, `RNSVGRenderableManager` and required methods exist; Gacord bundle contains the strings Valenced's module finders look for (`_asyncToGenerator`, `_classCallCheck`, `_createClass`, `fileFinishedImporting`, `markAndLog`, `__registerSegment`).
- `retarget-valenced.py` was run end-to-end with default (Gacord identity, `applied=1`) and previously with `--valenced-branding` (`applied=4`).

## Caveats

- **Partially runtime-tested.** The first build launched to Discord's Welcome screen and exposed the startup theme-stub repository error. Fix 2 launched further on a Gacord device, ran the native repo seed and `[v2]` retry code, and exposed the Ktor `HttpClientEngine` error fixed in fix 3. The current APK is structurally verified; if anything still fails, check logcat first (the error toast now includes `[v3]` if the patched theme stub is the code running).
- **Same package as original Gacord:** `com.gacord`, different signing key. Uninstall the original Gacord first; otherwise installation fails with a signature mismatch.
- **Version drift:** Valenced 1.4.3 (latest official release) targets Discord `358.15 - Stable`, while Gacord is `359.20 - Stable`. Valenced mostly finds modules by properties/functions rather than fixed IDs, and both bundles are Hermes v98, but some Valenced patches/plugins may not match 359.20. If a newer Valenced release targets 359.20+, swap the two files in `vendor/` (`valenced-loader-<ver>.apk`, `valenced-<ver>.reseam`) and rerun the script — check that the loader smali anchors still match.
- **Embedded index is a snapshot.** It is only used when no valid cached index exists (first launch or after cache loss); `refreshRepo`/auto-update refresh it normally. If the index changes while offline, installed plugins still resolve from the snapshot.
- **Valenced Manager is not modified.** Valenced Manager itself only handles official Discord installs (`com.discord`); this is a standalone retargeting/Reseam workflow, not a Manager fork for importing local APKs.
- **Local test key only.** `vendor/gacord-signing.p12` (password `gacord123`) and `vendor/bundle.key` are for local builds; replace them for real distribution.

### If it crashes or the toast persists

```bash
adb logcat -c
adb shell monkey -p com.gacord 1
adb logcat -d | grep -iE 'valenced|ValencedSeed|lspatch|hermes|ReactNativeJS|AndroidRuntime'
```

Or:

```bash
adb logcat -s ValencedAndroid:V ValencedSeed:V LSPatch:V AndroidRuntime:E ReactNativeJS:V
```
