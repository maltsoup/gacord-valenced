# Gacord × Valenced

Prebuilt APK: **[Download gacord-valenced.apk](https://github.com/maltsoup/gacord-valenced/releases/latest/download/gacord-valenced.apk)**

- Package: `app.valenced` (side-by-side with original Gacord `com.gacord`)
- Label: **Valenced** (Valenced icon)
- Version: `359.20 - Stable` (versionCode `359020`)
- Resources package: `com.gacord`
- Native ABI: `arm64-v8a` only
- minSdk 28, targetSdk 36
- SHA-256: `c4b60bfc981c8c7a6d45d9fec940aa53eccc68b7c43b439b9395388395091a89`

## Install

```bash
adb install gacord-valenced.apk
```

Or download the APK from the [release page](../../releases/latest) on your phone and open it.

## What it is

Gacord (a Discord rehost) patched with the official Valenced 1.4.3 loader/bundle, retargeted from `com.discord` / `358.15 - Stable` to `com.gacord` / `359.20 - Stable`. Gacord's bundles and native libraries are unchanged.

## Caveats

- Signed with a local test key.
- **Not runtime-tested** on a device (static checks only).
- Valenced 1.4.3 officially targets Discord `358.15 - Stable`; Gacord is `359.20`. Some Valenced patches may not match.
- Valenced Manager itself was not modified; this is a standalone Reseam-based retargeting workflow.

## Retargeting another APK

The `retarget-valenced.py` script and full tooling are in the workspace folder `gacord-valenced/` (not committed here because the vendor tools total ~50 MB). Usage:

```bash
./retarget-valenced.py /path/to/Rehost.apk --out build/Rehost-valenced.apk --work-dir build/work
```

See the release notes for logcat debugging commands.
