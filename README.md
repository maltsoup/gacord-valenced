# Gacord patched with Valenced

`gacord-valenced.apk` is the Gacord rehost APK (`com.gacord`, `359.20 - Stable`, versionCode `359020`) patched with the official Valenced loader/bundle (1.4.3) retargeted to Gacord — while **keeping Gacord's own branding**: package `com.gacord`, label **Gacord**, and Gacord's original icon.

## Quick install

```bash
adb uninstall com.gacord   # only if the original Gacord is installed; signing keys differ
adb install gacord-valenced.apk
```

- Package: `com.gacord` (same identity as original Gacord)
- Label: **Gacord**
- Icon: original Gacord icon (`res/mipmap-anydpi-v26/ic_logo_square.xml`)
- Only the `valenced` patch is enabled; `changeAppName`, `changePackageName`, and `valencedIcon` are **not** applied.
- Signed with a local test key (`CN=Gacord Valenced, O=Local, C=US`, EC P-256), which differs from the official Gacord signature. Uninstall the original Gacord before installing, or use `./retarget-valenced.py ... --valenced-branding` to build the side-by-side `app.valenced` variant.
- `arm64-v8a` only (same as original Gacord). Reseam raises `minSdk` from 24 to 28 and leaves `targetSdk` 36.

> **Runtime status:** the previous build was launched successfully on a Gacord device (reached the Discord Welcome screen) and exposed a startup theme-stub repository error. This build patches that repo seeding/refresh path; it is statically verified but not yet re-tested on a device. See [Caveats](#caveats).

## Files

| Path | Description |
| --- | --- |
| `gacord-valenced.apk` | Patched, aligned and signed output APK (~239 MB), Gacord-branded |
| `SHA256SUMS` | Hashes for this folder |
| `retarget-valenced.py` | End-to-end retargeting script for Gacord-like rehosts |
| `retargeted/gacord-valenced.reseam` | Valenced bundle retargeted to `com.gacord` / `359.20 - Stable` |
| `retargeted/valenced-loader-1.4.3-gacord.apk` | Patched Valenced loader embedded in `gacord-valenced.apk` |
| `vendor/valenced-1.4.3-patched.bundle` | Official 1.4.3 Hermes bundle rebuilt with the startup repo-seeding fix |
| `vendor/` | Official Valenced 1.4.3 bundle/loader, patched bundle asset, Reseam CLI, baksmali/smali, local signing keys |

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
   - Rebuilt `classes.dex` with baksmali/smali, repacked the loader APK, zipaligned and signed it with the local key.

3. **Fix startup repo seeding (bundle patch)**
   - Rebuilt the official 1.4.3 bundle from the exact release commit (`1919252`); before patching, the rebuild reproduced the official `assets/valenced.bundle` byte-for-byte.
   - `valenced.settings.themes` on startup called `updatePlugins` before the default official repository (`https://community.valenced.app/index.json`) existed or had a cached index, producing `Plugin '...' is not available from any repository`.
   - Patched the theme stub to ensure the default repo is configured, refresh its index on failure, and retry updates; patched `settings.plugins` repo restore to persist `defaultRepoRestored` and refresh immediately.
   - The bundle manifest is unchanged; the patched bundle (`vendor/valenced-1.4.3-patched.bundle`) is embedded into the loader APK by `retarget-valenced.py` (`--bundle-asset`).

4. **Reseam patch**
   - `--preset none --enable valenced/app.valenced.patches.discord.valenced` applies only the `valenced` patch.
   - `valenced` loads `retargeted/valenced-loader-1.4.3-gacord.apk` as the Xposed module.
   - Result: package `com.gacord`, label `Gacord`, original Gacord icon, resources package `com.gacord`, LSPatch metaloader in front of `com.discord.phoenix_launch.FatClientComponentFactory`.

Gacord's own assets (`assets/gacord/payload.js`, `assets/index.android.bundle`, `assets/index.android.bundle.patch`) and native libraries are byte-identical to the original APK.

## Retargeting another rehost APK

```bash
cd gacord-valenced
./retarget-valenced.py /path/to/Rehost.apk --out build/Rehost-valenced.apk --work-dir build/work
```

By default this applies only the `valenced` patch, preserving the target app's package name, label and icon.

The script reads the APK's package, `versionName` and resource package via `aapt`, then:

1. Retargets `DiscordKt.class` constants and packs a locally-signed `.reseam` bundle.
2. Retargets the loader smali (`TARGET_PACKAGE`, `FixResources`), applies the one-time injector guard, rebuilds/re-signs the loader.
3. Runs Reseam `patch` with the retargeted bundle/loader and signs the APK.

Useful options:

- `--package com.example.rehost` / `--version "123.4 - Stable"` — override auto-detected values.
- `--resources-package com.example.rehost` — override loader resource package.
- `--valenced-branding` — apply the 4-patch side-by-side Valenced branding (`app.valenced`, label `Valenced`, Valenced icon) instead of keeping the app's identity.
- `--out`, `--work-dir` — output path and retained intermediates.

Requirements: Python 3.9+, Java (JDK 17+; tested with JDK 21), Android build-tools (`aapt`, `zipalign`, `apksigner`). Build-tools are found through `ANDROID_BUILD_TOOLS`, `ANDROID_HOME`, `ANDROID_SDK_ROOT`, `~/android-sdk/build-tools`, or `PATH`.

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
- Embedded `assets/lspatch/modules/app.valenced.xposed.apk` SHA-256 matches `retargeted/valenced-loader-1.4.3-gacord.apk`; its `classes.dex` contains the retargeted constants and the one-time guard.
- `assets/lspatch/config.json`: `useManager:false`, no added permissions, `injectDocumentsProvider:false`, component factory `com.discord.phoenix_launch.FatClientComponentFactory`.
- Gacord assets and native libs: 50 files checked, 0 changed/missing.
- Hermes bytecode magic/version: both the Gacord bundle and Valenced bundle are Hermes v98 (`0x1f1903c103bc1fc6`).
- Static bridge/class checks against Gacord DEX: `Arguments`, `ReadableMap`, `Promise`, `NativeArray`, `ReactInstance`, `FileReaderModule`, `RNSVGRenderableManager` and required methods exist; Gacord bundle contains the strings Valenced's module finders look for (`_asyncToGenerator`, `_classCallCheck`, `_createClass`, `fileFinishedImporting`, `markAndLog`, `__registerSegment`).
- `retarget-valenced.py` was run end-to-end with default (Gacord identity, `applied=1`) and `--valenced-branding` (`applied=4`).

## Caveats

- **Partially runtime-tested.** The previous build launched to Discord's Welcome screen on a Gacord device, which revealed the theme-stub repository error fixed in this build. The new APK is structurally verified; if anything still fails, check logcat first.
- **Same package as original Gacord:** `com.gacord`, different signing key. Uninstall the original Gacord first; otherwise installation fails with a signature mismatch.
- **Version drift:** Valenced 1.4.3 (latest official release) targets Discord `358.15 - Stable`, while Gacord is `359.20 - Stable`. Valenced mostly finds modules by properties/functions rather than fixed IDs, and both bundles are Hermes v98, but some Valenced patches/plugins may not match 359.20. If a newer Valenced release targets 359.20+, swap the two files in `vendor/` (`valenced-loader-<ver>.apk`, `valenced-<ver>.reseam`) and rerun the script — check that the loader smali anchors still match.
- **Valenced Manager is not modified.** Valenced Manager itself only handles official Discord installs (`com.discord`); this is a standalone retargeting/Reseam workflow, not a Manager fork for importing local APKs.
- **Local test key only.** `vendor/gacord-signing.p12` (password `gacord123`) and `vendor/bundle.key` are for local builds; replace them for real distribution.

### If it crashes

```bash
adb logcat -c
adb shell monkey -p com.gacord 1
adb logcat -d | grep -iE 'valenced|lspatch|hermes|ReactNativeJS|AndroidRuntime'
```

Or:

```bash
adb logcat -s ValencedAndroid:V LSPatch:V AndroidRuntime:E ReactNativeJS:V
```
