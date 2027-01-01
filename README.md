# DroidWorks

DroidWorks keeps Morphe patch source, recipes and acceptance checks for Android apps we own or are authorized to modify. APKs, compiled patch bundles and signing material stay out of Git. The two release samples share a source fixture with no launcher. A separate instrumented test APK exercises actual DEX edits, split resources and upgrades.

## Try a complete build

You can contribute from a fresh clone. Building the fixture and running the tests require no 1Password account, GitHub login, private repository or personal signing key. The tests generate disposable signing keys. No local configuration is required.

Use Linux, Python 3.11+, JDK 21, Gradle 9.9.4, OpenSSL, age 1.4+, Git, Bash, jq and Android SDK command-line tools. Set `ANDROID_HOME` to your SDK (the local default is `~/Android/Sdk`). Put the JDK, Gradle and `sdkmanager` on PATH. The install step is only needed if the pinned SDK packages are missing.

```sh
python3 dw.py install-sdk
python3 dw.py build fixture
python3 -m unittest discover -s tests -v
python3 dw.py local fixture
```

The first build fetches the [Morphe Desktop CLI](https://github.com/MorpheApp/morphe-desktop/blob/v2.9.0/docs/documentation.md) and checks its SHA-256 before use. Gradle resolves the [official patches plugin](https://github.com/MorpheApp/morphe-patches-gradle-plugin) and compiles the desktop bundle at `patches/build/libs/droidworks.mpp`. Morphe changes the greeting in the APK to “Hello, DroidWorks!” and the verifier checks the result against the original. No emulator or phone is needed.

A successful build prints an `output/<app>/<receipt-hash>/` directory containing `unsigned.apk` and `receipt.json`. The receipt records the input, patch bundle, CLI and output hashes, selected patches and Android identity. Tool timestamps can change hashes across rebuilds. A failed build leaves prior outputs intact. Only use the directory printed by a successful command.

## Add an app

Keep its recipe, Kotlin patches and independent postconditions together in `apps/<id>/`. Use a short lowercase ID such as `reader`. Start with [the fixture](apps/fixture) and follow the [app and release guide](docs/apps.md). The fixture's `source/` directory exists only to manufacture test inputs.

```sh
python3 dw.py build reader --apk input/reader.apk
python3 dw.py watchlist
python3 dw.py update reader
```

The last command requires a GitHub release or a direct HTTPS source. For local collection and signing, see [Android sources](docs/sources.md). [Checks](.github/workflows/check.yml) run the fixture and update tests on pull requests and main. [Updates](.github/workflows/updates.yml) check configured apps daily and on manual dispatch. The watchlist starts empty. The release test runs the publication script with a stand-in for the GitHub CLI.

To reuse input paths, copy [droidworks.local.example.toml](droidworks.local.example.toml) to the Git-ignored `droidworks.local.toml` at the repo root. After adding the example reader recipe and setting its path, run `python3 dw.py build reader`. An explicit `--apk` takes precedence. Local builds without `--apk` and device sync without `--serial` consult this file. Fixture builds, updates, digest checks and publication policy stay independent of local preferences. Keep credentials out of it.

## Choose a destination

| Recipe delivery mode | How to get an installable APK |
| --- | --- |
| `local` (default) | Run `python3 dw.py local reader` or add `--latest` for a GitHub source. Use the final path printed. Nothing is uploaded. |
| `private` | The public builder sends an encrypted APK to a separate signer. Download from its private Releases page while signed in. |
| `public` | Anyone can download the signed APK from [Releases](https://github.com/DevGuyRash/droidworks/releases). Choose Watch → Custom → Releases for notifications. |

Use the [delivery guide](docs/apps.md#publication-and-signing) before enabling distribution. Public workflows expose app identities, build inputs and logs even for encrypted delivery. Keep confidential apps under `apps.local/`. The optional [iOS watchlist](ios.toml) opens a GitHub issue for each new App Store version that differs from the baseline. Morphe patches Android APKs only.

## Tool updates

[Hosted Renovate](https://github.com/apps/renovate) is the sole dependency writer. Keep the [FutureDevGuys hosted preset](https://github.com/FutureDevGuys/.github/blob/main/mend-majors.json) alongside the local managers and review rules. The Android update workflow is independent of Renovate.

[Renovate](renovate.json) tracks the Desktop release tag and JAR digest together in [tools.toml](tools.toml) and watches MorpheApp/smali main for the Gradle catalog’s short commit pin. The catalog also names the patcher’s Maven coordinate. Check the fixture and upstream compatibility before accepting updates. Smali digest PRs can merge after the shared policy and the DEX regression pass. The pin controls compilation. Desktop supplies the runtime. Changes to Desktop, the patcher and the Gradle plugin still require review. A merged Smali digest changes the build inputs. The next update run can publish new public builds and private delivery will propose an updated builder pin for review.

[Automatic merging](.github/workflows/automerge.yml) uses the shared FutureDevGuys policy after a successful `verify` check and retries daily. Manual runs preview by default. All triggers stay in preview until the repository variable `RENOVATE_MERGE_ENABLED` equals `true`. Verify a genuine Renovate App PR starts CI automatically and check the preview result before enabling writes. Clear the variable to pause merging. New major upgrades can merge after the same identity, label, current branch and CI checks. Workflow changes qualify only for existing official Actions pins with verified numeric tag comments or Ubuntu runner upgrades also exercised in `check.yml`. Changes to workflow logic stay blocked. Composite action upgrades still need review. Replacements, existing review holds and the project-specific release tooling listed above still need approval. An Actions-token merge explicitly dispatches Check on main if the merged commit is still current.

## Verify Android compatibility

The normal suite runs a synthetic split APK through the same CLI as local builds. It downloads the pinned, digest-checked Google bundletool, signs each original component with a disposable publisher identity and checks the resulting DEX and split-only resource, then reads and writes the DEX with the pinned Smali dependency independently of Desktop. Renovate tracks bundletool and its checksum together. Run the [emulator test](docs/sources.md#emulator-check) to observe the modified method and an in-place update on Android.
