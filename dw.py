"""Build and verify one DroidWorks APK, locally or on a clean CI runner."""
import argparse
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "apps"
LOCAL_APPS = ROOT / "apps.local"
FIXTURES = {"fixture", "public-demo"}
OUTPUT = ROOT / "output"
LOCAL = ROOT / "droidworks.local.toml"
CLI = tomllib.loads((ROOT / "tools.toml").read_text())["desktop"]
DESKTOP = CLI["tag"].removeprefix("v")
DESKTOP_SHA = CLI["sha256"]
SDK = Path(os.environ.get("ANDROID_HOME", Path.home() / "Android/Sdk"))
BUILD_TOOLS = "37.0.0"
ANDROID = "android-37.0"
TOOLS = SDK / "build-tools" / BUILD_TOOLS
PLATFORM = SDK / "platforms" / ANDROID / "android.jar"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def folder_for(app):
    require(re.fullmatch("[a-z][a-z0-9-]{0,48}", app), "Invalid app ID")
    if (APPS / app).is_dir():
        return APPS / app
    return LOCAL_APPS / app


def verifier(app):
    return folder_for("fixture" if app == "public-demo" else app) / "verify.py"


def recipe(app):
    folder = folder_for(app)
    data = tomllib.loads((folder / "recipe.toml").read_text())
    fields = {"package", "patches"}
    if "delivery" in data:
        fields.add("delivery")
        require(isinstance(data["delivery"], dict) and set(data["delivery"]) == {"mode"},
                "Specify delivery.mode")
    mode = data.get("delivery", {}).get("mode", "local")
    require(mode in ("local", "private", "public"), "Invalid delivery mode")
    require(mode == "local" or folder.parent == APPS, "Untracked recipes must be local")
    if app not in FIXTURES:
        require(mode == "local" or "github" in data, "Scheduled apps need an upstream release")
        fields.add("sha256")
        require(re.fullmatch("[0-9a-f]{64}", data["sha256"]), "Invalid APK digest")
        if "github" in data:
            fields.add("github")
            source = data["github"]
            if "publish_unsigned" in source:
                require(source.pop("publish_unsigned") is False, "Use delivery.mode instead of publishing unsigned APKs")
            require(set(source) == {"repo", "asset", "signer", "version_code"},
                    "Invalid github fields")
            require(re.fullmatch(r"[\w.-]+/[\w.-]+", source["repo"]), "Invalid GitHub repository")
            require(re.fullmatch("[0-9a-f]{64}", source["signer"]), "Invalid signer digest")
            require(source["asset"].endswith(".apk"), "Specify a standalone APK pattern")
            require(type(source["version_code"]) is int and source["version_code"] > 0,
                    "Invalid baseline version code")
    require(set(data) == fields, f"Invalid fields in {app}/recipe.toml")
    require(re.fullmatch(r"[\w]+(?:\.[\w]+)+", data["package"]), "Invalid package")
    names = data["patches"]
    require(isinstance(names, list) and names and all(isinstance(n, str) and n.strip() for n in names)
            and len(set(names)) == len(names), "Expected distinct patch names")
    require(verifier(app).is_file(), f"Missing acceptance check for {app}")
    data["delivery"] = {"mode": mode}
    return data


def download(url, path, digest):
    with urllib.request.urlopen(url, timeout=90) as response, path.open("wb") as out:
        shutil.copyfileobj(response, out)
    require(sha(path) == digest, f"SHA-256 mismatch for {path.name}")


def desktop():
    name = f"morphe-desktop-{DESKTOP}-all.jar"
    path = ROOT / "build" / name
    path.parent.mkdir(exist_ok=True)
    if not path.exists():
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            jar = Path(tmp) / name
            download(f"https://github.com/MorpheApp/morphe-desktop/releases/download/v{DESKTOP}/{name}",
                     jar, DESKTOP_SHA)
            jar.replace(path)
    require(sha(path) == DESKTOP_SHA, f"Remove corrupt cache file {path}")
    return path


def latest(source):
    repo = source["repo"]
    with urllib.request.urlopen(f"https://api.github.com/repos/{repo}/releases/latest", timeout=30) as r:
        release = json.load(r)
    matches = [a for a in release["assets"] if fnmatch.fnmatchcase(a["name"], source["asset"])]
    require(len(matches) == 1, f"Expected one matching APK from {repo}, got {len(matches)}")
    asset = matches[0]
    url = asset["browser_download_url"]
    require(url.startswith(f"https://github.com/{repo}/releases/download/"), "Unexpected asset URL")
    require(re.fullmatch("sha256:[0-9a-f]{64}", asset.get("digest") or ""), "Missing GitHub digest")
    return url, asset["digest"][7:]


def identity(apk):
    badging = subprocess.check_output([TOOLS / "aapt2", "dump", "badging", apk], text=True)
    match = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'(.*)$",
                      badging, re.MULTILINE)
    require(match and "split=" not in match[4], "Expected a standalone APK with version information")
    return match[1], int(match[2]), match[3]


def check_publisher(apk, expected):
    certs = subprocess.check_output([TOOLS / "apksigner", "verify", "--print-certs", apk], text=True)
    # Build Tools 37 reports e.g. "V3.0 Signer:" instead of "Signer #1".
    observed = re.findall(r"^(?:V[\d.]+ )?Signer(?: #\d+)?:? certificate SHA-256 digest: ([0-9a-f]+)$",
                          certs, re.MULTILINE)
    require(set(observed) == {expected}, "Unexpected APK signing certificate")


def patch(app, data, original, work):
    package, code, version = identity(original)
    require(package == data["package"], "Wrong package")
    if "github" in data:
        source = data["github"]
        check_publisher(original, source["signer"])
        if sha(original) == data["sha256"]:
            require(code == source["version_code"], "Wrong baseline version code")
        else:
            require(code > source["version_code"], "Expected an update above the pinned version")

    local = [f"-PdwLocalApp={app}"] if folder_for(app).parent == LOCAL_APPS else []
    subprocess.run(["gradle", "-q", "--max-workers=2", *local, ":patches:jar"], cwd=ROOT, check=True)
    bundle = work / "droidworks.mpp"
    shutil.copyfile(ROOT / "patches/build/libs/droidworks.mpp", bundle)
    result = work / "result.json"
    output = work / "unsigned.apk"
    subprocess.run(["java", "-jar", desktop(), "patch", "-p", bundle, "--exclusive",
                    *[f"--enable={name}" for name in data["patches"]],
                    "--validate", "--unsigned", "--save-original=OFF",
                    "-r", result, "-o", output, original],
                   cwd=work, env=dict(os.environ, MORPHE_DATA_DIR=str(work / "data")), check=True)
    report = json.loads(result.read_text())
    require(report["success"] is True and report["failedPatches"] == []
            and sorted(report["appliedPatches"]) == sorted(data["patches"])
            and report["packageName"] == package and report["packageVersion"] == version,
            "Morphe did not apply the selected patches cleanly")
    require(identity(output) == (package, code, version), "APK identity changed")
    subprocess.run([sys.executable, verifier(app), original, output], check=True)

    receipt = dict(package=package, version=version, version_code=code,
                   patches=report["appliedPatches"], desktop=DESKTOP, desktop_sha256=DESKTOP_SHA,
                   bundle_sha256=sha(bundle), input_sha256=sha(original), output_sha256=sha(output))
    ready = work / "ready"
    ready.mkdir()
    output.rename(ready / "unsigned.apk")
    (ready / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return ready


def local_apk(app):
    try:
        settings = tomllib.loads(LOCAL.read_text(encoding="utf-8"))
    except FileNotFoundError:
        settings = {}
    except (ValueError, OSError) as error:
        raise ValueError(f"Cannot read {LOCAL.name}: {error}") from None
    inputs = settings.get("inputs", {})
    require(settings.keys() <= {"inputs"} and isinstance(inputs, dict),
            f"Only an [inputs] table is supported in {LOCAL.name}")
    path = inputs.get(app)
    require(isinstance(path, str) and path.strip(),
            f"Provide --apk or set inputs.{app} in {LOCAL.name}")
    try:
        return LOCAL.parent / Path(path).expanduser()
    except RuntimeError as error:
        raise ValueError(f"Invalid inputs.{app} in {LOCAL.name}: {error}") from None


def build(app, apk=None, update=False, expected=None):
    data = recipe(app)
    dest = OUTPUT / app
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        original = work / "input.apk"
        if update:
            source = data["github"]
            url, digest = latest(source)
            require(expected is None or digest == expected, "Upstream changed during discovery")
            print(f"{app} is current" if digest == data["sha256"] else f"New release for {app}")
            download(url, original, digest)
        elif app in FIXTURES:
            require(apk is None, "Fixture input is built from source")
            src = APPS / "fixture" / "source"
            rename = ["--rename-manifest-package", data["package"]] if app == "public-demo" else []
            subprocess.run([TOOLS / "aapt2", "link", "-I", PLATFORM, "--manifest",
                            src / "AndroidManifest.xml", *rename, "-A", src / "assets", "-o", original],
                           check=True)
        else:
            shutil.copyfile(apk if apk is not None else local_apk(app), original)
            require(sha(original) == data["sha256"], "Wrong input SHA-256")

        ready = patch(app, data, original, work)
        target = dest / sha(ready / "receipt.json")
        if target.exists():
            require(all(sha(target / f.name) == sha(f) for f in ready.iterdir()),
                    "An existing build differs from its receipt")
        else:
            ready.rename(target)
        print(target)
        return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install-sdk", help="Install the pinned platform and build tools with sdkmanager")
    watch = commands.add_parser("watchlist")
    watch.add_argument("--matrix", action="store_true")
    watch.add_argument("--only", default="")
    signed = commands.add_parser("local", help="Create an installable APK on this computer only")
    signed.add_argument("app")
    inputs = signed.add_mutually_exclusive_group()
    inputs.add_argument("--apk", type=Path)
    inputs.add_argument("--latest", action="store_true")
    local = commands.add_parser("build")
    local.add_argument("app")
    local.add_argument("--apk", type=Path, help=f"Original APK, overriding {LOCAL.name}")
    commands.add_parser("update").add_argument("app")
    args = parser.parse_args()
    if args.command == "install-sdk":
        manager = SDK / "cmdline-tools/latest/bin/sdkmanager"
        subprocess.run([manager if manager.is_file() else "sdkmanager",
                        f"build-tools;{BUILD_TOOLS}", f"platforms;{ANDROID}"], check=True)
    elif args.command == "watchlist":
        apps = sorted(p.parent.name for p in APPS.glob("*/recipe.toml"))
        selected = []
        for app in apps:
            data = recipe(app)
            mode = data["delivery"]["mode"]
            if mode == "local" or (args.only and app != args.only) or (not args.only and app in FIXTURES):
                continue
            secret = "APK_" + app.upper().replace("-", "_") if mode == "public" else ""
            selected.append(dict(app=app, mode=mode, secret=secret) if args.matrix else app)
        require(not args.only or selected, "Unknown or local-only app")
        print(json.dumps(selected))
    elif args.command == "local":
        import release
        release.local(args.app, build(args.app, args.apk, update=args.latest))
    elif args.command == "update":
        build(args.app, update=True)
    else:
        build(args.app, args.apk)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"DroidWorks failed — {exc}")
