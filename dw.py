"""Build and verify one DroidWorks APK, locally or on a clean CI runner."""
import argparse
import fcntl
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

from android import ANDROID, BUILD_TOOLS, PLATFORM, SDK, TOOLS, check_publisher, identity, prepare, require, sha
from providers import FIELDS, collect, latest, validate

ROOT = Path(__file__).resolve().parent
APPS = ROOT / "apps"
LOCAL_APPS = ROOT / "apps.local"
FIXTURES = {"fixture", "public-demo"}
OUTPUT = ROOT / "output"
LOCAL = ROOT / "droidworks.local.toml"
CLI = tomllib.loads((ROOT / "tools.toml").read_text())["desktop"]
DESKTOP = CLI["tag"].removeprefix("v")
DESKTOP_SHA = CLI["sha256"]

def folder_for(app):
    require(re.fullmatch("[a-z][a-z0-9-]{0,48}", app), "Invalid app ID")
    if (APPS / app).is_dir():
        return APPS / app
    return LOCAL_APPS / app


def verifier(app):
    return folder_for("fixture" if app == "public-demo" else app) / "verify.py"


def provider(data):
    return next((data[key] for key in FIELDS if key in data), None)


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
        kind = validate(data, mode)
        if kind:
            fields.add(kind)
        if kind != "device":
            fields.add("sha256")
            require(re.fullmatch("[0-9a-f]{64}", data["sha256"]), "Invalid APK digest")
        if "splits" in data:
            fields.add("splits")
            names = data["splits"]
            require(kind and isinstance(names, list) and names and all(isinstance(n, str)
                    and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", n) and n != "base" for n in names)
                    and len(set(names)) == len(names), "Expected distinct Android split IDs and a publisher")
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


def patch(app, data, original, work):
    source = provider(data)
    prepared, (package, code, version), parts = prepare(original, data, source, work)
    require(package == data["package"], "Wrong package")
    if source:
        if not parts:
            check_publisher(original, source["signer"])
        if "device" in data:
            require(code >= source["version_code"], "Installed version below minimum")
        elif sha(original) == data["sha256"]:
            require(code == source["version_code"], "Wrong baseline version code")
        else:
            require(code > source["version_code"], "Expected an update above the pinned version")

    local = [f"-PdwLocalApp={app}"] if folder_for(app).parent == LOCAL_APPS else []
    bundle = work / "droidworks.mpp"
    # The Gradle output path is shared even when the local source set differs.
    with (OUTPUT / "bundle.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        subprocess.run(["gradle", "-q", "--max-workers=2", *local, ":patches:jar"], cwd=ROOT, check=True)
        shutil.copyfile(ROOT / "patches/build/libs/droidworks.mpp", bundle)
    result = work / "result.json"
    output = work / "unsigned.apk"
    subprocess.run(["java", "-jar", desktop(), "patch", "-p", bundle, "--exclusive",
                    *[f"--enable={name}" for name in data["patches"]],
                    "--validate", "--unsigned", "--save-original=OFF",
                    "-r", result, "-o", output, prepared],
                   cwd=work, env=dict(os.environ, MORPHE_DATA_DIR=str(work / "data")), check=True)
    report = json.loads(result.read_text())
    require(report["success"] is True and report["failedPatches"] == []
            and sorted(report["appliedPatches"]) == sorted(data["patches"])
            and report["packageName"] == package and report["packageVersion"] == version,
            "Morphe did not apply the selected patches cleanly")
    require(identity(output) == (package, code, version), "APK identity changed")
    subprocess.run([sys.executable, verifier(app), prepared, output], check=True)

    receipt = dict(package=package, version=version, version_code=code,
                   patches=report["appliedPatches"], desktop=DESKTOP, desktop_sha256=DESKTOP_SHA,
                   bundle_sha256=sha(bundle), input_sha256=sha(original), output_sha256=sha(output))
    if parts:
        receipt["components"] = parts
    ready = work / "ready"
    ready.mkdir()
    output.rename(ready / "unsigned.apk")
    (ready / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return ready


def preferences():
    try:
        settings = tomllib.loads(LOCAL.read_text(encoding="utf-8"))
    except FileNotFoundError:
        settings = {}
    except (ValueError, OSError) as error:
        raise ValueError(f"Cannot read {LOCAL.name}: {error}") from None
    require(settings.keys() <= {"inputs", "devices"} and all(isinstance(table, dict) for table in settings.values()),
            f"Only [inputs] and [devices] tables are supported in {LOCAL.name}")
    return settings


def local_apk(app):
    path = preferences().get("inputs", {}).get(app)
    require(isinstance(path, str) and path.strip(),
            f"Provide --apk or set inputs.{app} in {LOCAL.name}")
    try:
        return LOCAL.parent / Path(path).expanduser()
    except RuntimeError as error:
        raise ValueError(f"Invalid inputs.{app} in {LOCAL.name}: {error}") from None


def build(app, apk=None, update=False, expected=None, serial=None, previous=None):
    data = recipe(app)
    dest = OUTPUT / app
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        original = work / "input.apk"
        if "device" in data:
            require(update and not apk, "Use sync with --serial for a device source")
            collect(serial, data["package"], original)
        elif update:
            source = provider(data)
            require(source, "No update provider")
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

        digest = sha(original)
        if previous and previous["input"] == digest:
            require(re.fullmatch("[0-9a-f]{64}", previous["build"]), "Invalid local build reference")
            target = dest / previous["build"]
            if target.exists():
                require(sha(target / "receipt.json") == target.name, "Previous build receipt changed")
                if (target / "local").exists():
                    print("Unchanged build. Skipping patching.")
                    return target
        ready = patch(app, data, original, work)
        target = dest / sha(ready / "receipt.json")
        if target.exists():
            require(all(sha(target / f.name) == sha(f) for f in ready.iterdir()),
                    "An existing build differs from its receipt")
        else:
            ready.rename(target)
        print(target)
        return target


def local_sources(app):
    files = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                                     "--", "*.py", "*.toml", "*.kts", "*.properties", "apps", "patches", "gradle"],
                                    cwd=ROOT).decode().strip("\0").split("\0")
    paths = {ROOT / name for name in files if name not in ("ios.py", "ios.toml", "renovate.json")
             and not name.startswith("tests/")}
    if folder_for(app).parent == LOCAL_APPS:
        paths.update(folder_for(app).rglob("*"))
    digest = hashlib.sha256()
    for path in sorted(paths):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(str(path.relative_to(ROOT)).encode() + b"\0" + bytes.fromhex(sha(path)))
    return digest.hexdigest()


def sync(app, serial):
    import release
    data = recipe(app)
    require(data["delivery"]["mode"] == "local" and provider(data), "Sync needs a local update provider")
    if "device" in data:
        if serial is None:
            serial = preferences().get("devices", {}).get(app)
        require(isinstance(serial, str) and serial, "Specify --serial or configure [devices] in droidworks.local.toml")
    else:
        require(serial is None, "Specify --serial only for device sources")
    dest = OUTPUT / app
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "sync.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = dest / "history.json"
        history = json.loads(state.read_text()) if state.exists() else []
        previous = history[-1] if history else None
        sources = local_sources(app)
        reuse = previous if previous and previous["sources"] == sources else None
        target = build(app, update=True, serial=serial, previous=reuse)
        receipt = json.loads((target / "receipt.json").read_text())
        code = receipt["version_code"]
        require(not previous or code >= previous["version_code"], "Refusing a local downgrade")
        require(not previous or previous["package"] == receipt["package"], "Cannot change a synced package")
        require(sources == local_sources(app), "Local sources changed during sync")
        pin = previous["certificate"] if previous else None
        certificate = release.local(app, target, pin)
        entry = dict(build=target.name, input=receipt["input_sha256"], version_code=code, sources=sources,
                     package=receipt["package"], certificate=certificate)
        if previous != entry:
            tmp = dest / "history.tmp"
            tmp.write_text(json.dumps([*history, entry], indent=2) + "\n")
            tmp.replace(state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("install-sdk", help="Install the pinned platform and build tools with sdkmanager")
    watch = commands.add_parser("watchlist")
    watch.add_argument("--matrix", action="store_true")
    watch.add_argument("--only", default="")
    refresh = commands.add_parser("sync", help="Check a local provider and sign changed builds")
    refresh.add_argument("app")
    refresh.add_argument("--serial", help="Explicit adb device serial")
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
    elif args.command == "sync":
        sync(args.app, args.serial)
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
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"DroidWorks failed — {exc}")
