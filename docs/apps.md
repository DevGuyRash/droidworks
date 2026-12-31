# App and release guide

## Architecture

One Gradle project compiles the Kotlin in every `apps/*/patches/` directory into one desktop bundle. The [Morphe template](https://github.com/MorpheApp/morphe-patches-template) provides the build conventions. Each app owns its compatibility declarations, chosen patches and tests. A shared bundle avoids duplicating compiler and plugin settings. A compile failure can affect every app, so CI always builds the whole bundle. Split a module out if it needs incompatible dependencies or a different trust boundary. Treat all Kotlin and verifier code as trusted build code.

Use distinct packages and patch names across apps. Declare Morphe compatibility on each patch so it remains meaningful outside DroidWorks. Keep patch selection explicit in the recipe. The runner uses exclusive selection and fingerprint validation, checks Morphe's per-patch report and confirms Android package, version name and code survived. Include any named dependency that the CLI reports as applied. The runner supports standalone APKs that retain their identity. Split packages, repackaging under another ID, Android Manager bundles and device deployment need their own tests before adding support.

## Local first

1. Put an authorized original in the ignored `input/` directory. Establish its provenance independently. Record its SHA-256 with `sha256sum`, its package and version with `aapt2 dump badging`, and its signer with [apksigner verify --print-certs](https://developer.android.com/tools/apksigner). Use the certificate SHA-256, not the public key hash.
2. Add `apps/reader/recipe.toml`. Replace the placeholders below. Leave out the entire GitHub table for local-only inputs.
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
publish_unsigned = false
```

## Unattended updates

The [daily workflow](../.github/workflows/updates.yml) runs at 05:23 UTC on main. It discovers recipes with a GitHub table and starts independent jobs. GitHub can delay scheduled runs and [disables schedules after 60 days of inactivity on public repos](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule). Check the Actions page for missed runs or use manual dispatch.

The [latest stable release](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) must have exactly one asset matching the case-sensitive glob and a SHA-256 digest. Use the repository's canonical capitalization. Ordinary verification downloads and checks the latest release on every run so patch fixes also reach the current pinned version. A matching digest must carry the pinned version code. A different digest must carry a higher version code. GitHub metadata requests are anonymous and subject to rate limits. The digest detects changed bytes. The independent signer pin establishes publisher continuity. Signing rotations and ambiguous variants need review. Keep compatibility narrow until you have evidence that a wider range works. An unsupported update should break the check. Morphe can accept future versions via `AppTarget(version = null)` for apps with strong compatibility checks. Test a changed version name as well as a changed code before opting in.

A passing build never rewrites the pin. Until you promote the approved original's digest and version code together in a PR, ordinary verification retests any different release above that baseline on each run. The floor is the approved version code. A candidate newer than the floor can still be older than a previous candidate. To replay a candidate, retain the original locally and use its digest and version code in a local recipe. To return to an earlier build, use its source commit and corresponding original.

## Publication and signing

Without sealed delivery, with `publish_unsigned = false`, CI verifies the update and discards the files on the runner. Local update commands keep their verified output. Choose local-only builds when app names, inputs or diagnostics must stay private. Anyone with read access can [download Actions artifacts](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts).

Setting `publish_unsigned = true` authorizes public distribution of future passing update candidates. The [build job](../.github/workflows/update-app.yml) has read access and uploads just the unsigned result and receipt for one day. A separate job with release permissions checks the output digest and publishes a GitHub prerelease outside the Git tree. Its tag combines the app ID, upstream digest prefix and a hash of the app directory and shared build sources. Repeated runs verify the existing receipt and APK before skipping publication. A failed upload can leave a draft because [release creation uses multiple requests](https://cli.github.com/manual/gh_release_create). Inspect incomplete releases before retrying. Disable publication in the recipe to stop future uploads. Existing public copies cannot be recalled.

Keep installation signing separate. Use a consistent, backed-up key under your control, align before signing and verify the signed output with Android Build Tools. An APK signed with a different key normally cannot update the installed original in place. Plan for [Android signing continuity](https://developer.android.com/studio/publish/app-signing#considerations) before installing. No production signing key belongs in this project or its Actions jobs.

## Sealed delivery

Only use public runners for apps whose identity, source, logs and build process can be public. Keep `publish_unsigned = false` and add the app ID to `apps` in [transport.toml](../transport.toml) to opt into encrypted transfer. The fixture is manual only. The recipient must be your delivery service’s public age key. Forks should replace the recipient before enrolling anything.

The update workflow compares the upstream APK digest and the tracked build tree before SDK setup. The tree includes the shared Kotlin bundle, tool pins, verification code, setup, transport configuration and workflows. Documentation, tests and Renovate configuration are excluded. Changing a shared input invalidates all enrolled apps. The fixture uses its tracked source instead of an upstream digest.

A read-only build job checks and patches the APK, then encrypts the APK and receipt together. A separate job attests the ciphertext and publishes only `build.age` as a public prerelease under a deterministic tag. This keeps unchanged jobs cheap after short-lived artifacts expire. Public ciphertext can be copied indefinitely. Remove an incomplete or damaged transfer and rerun the workflow to regenerate it. The private consumer must verify the producer, revision, provenance and package before signing. No signing key or private-repository credential belongs here.
