# App and release guide

## Architecture

One Gradle project compiles the Kotlin in every `apps/*/patches/` directory into one desktop bundle. The [Morphe template](https://github.com/MorpheApp/morphe-patches-template) provides the build conventions. Each app owns its compatibility declarations, chosen patches and tests. A shared bundle avoids duplicating compiler and plugin settings. A compile failure can affect every app, so CI always builds the whole bundle. Split a module out if it needs incompatible dependencies or a different trust boundary. Treat all Kotlin and verifier code as trusted build code.

Use distinct packages and patch names across apps. Declare Morphe compatibility on each patch so it remains meaningful outside DroidWorks. Keep patch selection explicit in the recipe. The runner uses exclusive selection and fingerprint validation, checks Morphe's per-patch report and confirms Android package, version name and code survived. Include any named dependency that the CLI reports as applied. The runner supports standalone APKs and [explicit device-specific split sets](sources.md) that retain their identity. It does not change package IDs or install production apps.

## Local first

1. Put an authorized original in the ignored `input/` directory. Establish its provenance independently. Record its SHA-256 with `sha256sum`, its package and version with `aapt2 dump badging`, and its signer with [apksigner verify --print-certs](https://developer.android.com/tools/apksigner). Use the certificate SHA-256, not the public key hash.
2. Add `apps/reader/recipe.toml`. Replace the placeholders below. Leave out the entire GitHub table for a pinned local file. See [Android sources](sources.md) for direct HTTPS downloads and device collection.
3. Put the implementation in `apps/reader/patches/`. Start with a known version and fail if the resource or method you expect has drifted. Use REA to inspect package declarations or methods and zword for archive members or native code as needed. Keep disassembly and proprietary inputs outside Git.
4. Write `apps/reader/verify.py`. It receives the original and unsigned result as positional paths. Exit nonzero if the intended change is absent or an important invariant changed. Read the actual packaged bytes. Add cases for incompatible inputs and a device journey for behavior that can't be established statically.
5. Run `python3 dw.py build reader --apk input/reader.apk`. Run the suite from the README before merging. Include a distributable synthetic case in CI when the original must stay local.

```toml
package = "org.example.reader"
sha256 = "<64 lowercase hex characters for the approved original>"
patches = ["Reader greeting"]

# Optional. Use only for public standalone APK releases.
[github]
repo = "example/reader"
asset = "reader-*-universal.apk"
version_code = 123
signer = "<64 lowercase hex characters from the trusted signing certificate>"

[delivery]
mode = "local"
```

## Unattended updates

The [daily workflow](../.github/workflows/updates.yml) runs at 05:23 UTC on main. It discovers public and private recipes with a GitHub or direct source and starts independent jobs. GitHub can delay scheduled runs and [disables schedules after 60 days of inactivity on public repos](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). Check the Actions page for missed runs or use manual dispatch.

The [latest stable release](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) must have exactly one asset matching the case-sensitive glob and a SHA-256 digest. Use the repository's canonical capitalization. The scheduler compares the digest and build inputs before downloading. A change to either triggers verification. A matching digest must carry the pinned version code. A different digest must carry a higher version code. GitHub metadata requests are anonymous and subject to rate limits. The digest detects changed bytes. The independent signer pin establishes publisher continuity. Signing rotations and ambiguous variants need review. Keep compatibility narrow until you have evidence that a wider range works. An unsupported update should break the check. Morphe can accept future versions via `AppTarget(version = null)` for apps with strong compatibility checks. Test a changed version name as well as a changed code before opting in.

A passing build never rewrites the pin. Promote the approved digest and version code together in a PR to update the baseline. The floor is the approved version code. A candidate newer than the floor can still be older than a previous candidate. To replay a candidate, retain the original locally and use its digest and version code in a local recipe. To return to an earlier build, use its source commit and corresponding original.

## Publication and signing

Choose `[delivery]` with one `mode` in each recipe. Without this table the app stays local. Run `python3 dw.py watchlist` to see scheduled apps. For a one-off smoke test use **Check for updates** on main with `public-demo` or `fixture`. These two source fixtures are excluded from the schedule.

- **Local** keeps the signed result in the ignored `output/<app>/<build>/local/` directory. For recurring checks with update history, use `python3 dw.py sync reader`. For a completely untracked app put the recipe, verification and optional Kotlin sources under `apps.local/<id>/` with a unique ID. Only that local build includes the extra sources. Run `python3 dw.py local reader --apk input/reader.apk` or `python3 dw.py local reader --latest`. The first run generates a persistent key per package under `$XDG_DATA_HOME/droidworks/keys` (default `~/.local/share/droidworks/keys`). Protect and back up this owner-only directory. No third-party vault is required.
- **Public** requires permission to distribute both the candidate and the signed result. Enroll a dedicated signing key once. The maintainer runs `python3 provision.py reader --public ../droidworks` in the delivery checkout and commits only the resulting `apps/reader/signing.json` certificate pin here. Other installations can use their own key manager. The contract is a package and lowercase SHA-256 certificate fingerprint in that file, plus an Actions secret named `APK_READER` (uppercase ID, hyphens become underscores) containing a base64 PEM key and certificate bundle. Restrict workflow and main branch changes to trusted maintainers. The read-only build, signing and release jobs run separately. The final job checks the certificate, alignment and digest, refuses downgrades, publishes the APK and receipt and verifies a fresh download. Public copies cannot be recalled.
- **Private** requires separate enrollment in a private signer. See [sealed delivery](#sealed-delivery). Only select this for apps with public upstream inputs, identifiers, logs and patch sources. Encrypted transfer protects the output in transit. Keep confidential projects local.

The local and hosted signers are separate. [Android signing continuity](https://developer.android.com/studio/publish/app-signing#considerations) matters for in-place updates. A store build or a different delivery mode will generally have a different certificate. Back up app data before changing installations. Changing the recipe stops future publication through the previous route. Retire the previous enrollment separately.

## Sealed delivery

Set `mode = "private"` and configure the delivery service’s public age recipient in [transport.toml](../transport.toml). Forks must supply their own recipient. A read-only build job encrypts the verified APK and receipt. A separate job attests the ciphertext and publishes only `build.age` as a public prerelease. Public ciphertext can be copied indefinitely. The private consumer verifies the producer, reviewed source, provenance and package before signing. Private signing keys and delivery credentials never enter this repository.

For both hosted modes the tag identifies the app, upstream digest and build tree. The tree includes the shared Kotlin bundle, tool pins, verification, setup and delivery workflows. Documentation, tests, dependency automation and iOS watches are excluded. A matching release with complete nonempty assets skips SDK setup. Inspect drafts or incomplete releases before retrying. A build input change needs review in the private signer. New upstream APKs using the same build code require no pin change.

## iOS version notices

Copy the commented block in [ios.toml](../ios.toml) for each public listing. Set the numeric store ID, bundle identifier, two-letter storefront and last reviewed version. Run `python3 ios.py` or check the warnings in the daily update workflow. A different marketing version produces a local warning. On main the daily run records each changed listing and version in a public issue once, including previously closed issues in the duplicate check. Keep sensitive app lists outside this checkout. Apple lookup failures are separate from Android builds. This checks [Apple listing metadata](https://developer.apple.com/library/archive/documentation/AudioVideo/Conceptual/iTuneSearchAPI/LookupExamples.html) only. An authorized iOS build needs its own source, Apple signing and distribution pipeline. Google Play-only apps also need a supported, authorized APK source before automatic patching.
