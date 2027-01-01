# Android sources

Choose one source per app. Keep the package, patch names, verifier and delivery policy in the [app recipe](apps.md). A listing is a signal that a release may exist. Only accept files you are authorized to use. Confirm the original publisher certificate independently and review redistribution rights separately. Prefer the publisher's standalone APK where possible.

## Publisher downloads

GitHub releases remain supported. For an HTTPS publisher offering a stable download URL and a separate checksum for the current file, replace the GitHub table with this one.

```toml
[direct]
url = "https://downloads.example.org/latest.apk"
sha256_url = "https://downloads.example.org/latest.apk.sha256"
signer = "<original certificate SHA-256 in lowercase hex>"
version_code = 123
```

Set the top-level `sha256` to the approved baseline artifact digest and match its version code. The sidecar must contain one lowercase SHA-256 digest, optionally followed by a filename. The runner verifies downloaded bytes, package, signer, version and patch outcome. Use public URLs free of credentials. GitHub and direct recipes support local, private and public delivery. Hosted runs use upstream digests and tracked build inputs for change detection. Private delivery still checks the reviewed builder revision.

## Local Google Play collection

Use a separate authorized Android device with the original app enrolled in Play auto-updates. A re-signed build generally cannot replace the Play copy. The collector reads owner-user package files with ADB. It needs an already authorized device, an accessible installed package and permission to process it. It never signs into Google, installs an update, reads app data or uploads the APK. New versions become visible when the source device actually receives them. Staged rollouts may delay that.

Keep a personal recipe, its patches and its verifier under `apps.local/reader/`. Device sources use the publisher certificate and a minimum version code in place of a pinned file hash. The only destination for this source is local.

```toml
package = "org.example.reader"
patches = ["Reader greeting"]
# For split installs, list the exact manifest split IDs. Omit for a standalone APK.
splits = ["config.arm64_v8a", "config.en", "config.xxhdpi"]

[device]
signer = "<original certificate SHA-256 in lowercase hex>"
version_code = 123

[delivery]
mode = "local"
```

Run `python3 dw.py sync reader --serial DEVICE_SERIAL` or map `reader` under `[devices]` in the ignored `droidworks.local.toml`. A command-line serial wins. The collector rechecks package paths after copying and refuses changed inventories. Confirm split IDs from the original APK manifests. Device-specific sets can omit on-demand features or support only one architecture. Test every required feature on the target device. Never assume a device collection is a universal build.

Local sync also works with GitHub and direct recipes in local mode. It checks the original bytes and build inputs, skips unchanged patching, verifies the signed result and prints its path. Successful changes append to `output/reader/history.json`. Keep that history for downgrade and signer checks. Back up the per-package key outside the repository. Restore a missing key before attempting another update.

## Optional daily checks on Linux

The included user units assume a clone at `~/repos/droidworks`. Adjust the working directory in the installed service if needed. Set PATH, ANDROID_HOME and JAVA_HOME for your SDK, ADB, JDK 21 and Gradle in `~/.config/droidworks/environment` if the user service does not already have them. Use full paths. Keep credentials out of that file. Test the command interactively first.

```sh
mkdir -p ~/.config/systemd/user
cp contrib/droidworks@.service contrib/droidworks@.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user start droidworks@reader.service
journalctl --user -u droidworks@reader.service -n 20
systemctl --user enable --now droidworks@reader.timer
```

The service runs once per day while the user manager is active and catches missed runs on restart. An offline device fails that run. Reconnect and restart the service or wait for the next check. Use `systemctl --user disable --now droidworks@reader.timer` to stop scheduling it.

## Split archives

Declare the exact `splits` array at the top of the recipe and a source signer. Select a single target device set first. For hosted sources, publish a device-specific `.apks` archive and pin the original archive digest. The runner accepts APK entries at the root or under `splits/`, and optional `toc.pb`. It verifies each APK before repacking the same bytes at the archive root for Morphe. The verifier receives this normalized archive and the patched standalone APK. The receipt preserves the original digest and each component digest. Unknown files, missing or duplicate splits, mixed package versions and wrong signing certificates stop the build.

## Emulator check

Use an empty, disposable Android emulator named `droidworks_probe_test`. Set ANDROID_SERIAL to its emulator serial. The test refuses to replace an existing probe. It installs only synthetic packages, removes its own original before switching signing keys, checks the method before and after patching, and installs a second signed version over the first.

```sh
ANDROID_SERIAL=emulator-5554 python3 tests/device_smoke.py
```

The default suite verifies bytecode and resource contents without a device. The emulator check additionally tests real ADB collection, repeated sync, execution and signing continuity. Neither test guarantees compatibility with a third-party app.
