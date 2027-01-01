"""Android SDK inspection and validation of original APKs."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
from zipfile import BadZipFile, ZipFile, ZipInfo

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


def component(apk):
    badging = subprocess.check_output([TOOLS / "aapt2", "dump", "badging", apk], text=True)
    match = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']*)'(.*)$",
                      badging, re.MULTILINE)
    require(match, "Invalid Android package metadata")
    split = re.search(r"\bsplit='([^']+)'", match[4])
    return match[1], int(match[2]), match[3], split[1] if split else ""


def identity(apk):
    package, code, version, split = component(apk)
    require(not split and version, "Expected a standalone APK with version information")
    return package, code, version


def check_publisher(apk, expected):
    certs = subprocess.check_output([TOOLS / "apksigner", "verify", "--print-certs", apk], text=True)
    # Build Tools 37 reports e.g. "V3.0 Signer:" instead of "Signer #1".
    observed = re.findall(r"^(?:V[\d.]+ )?Signer(?: #\d+)?:? certificate SHA-256 digest: ([0-9a-f]+)$",
                          certs, re.MULTILINE)
    require(set(observed) == {expected}, "Unexpected APK signing certificate")


def archive(files, destination):
    # Ignore local timestamps and paths. Identical Android packages give the same digest.
    with ZipFile(destination, "x") as output:
        for name, path in sorted(files.items()):
            with path.open("rb") as src, output.open(ZipInfo(name), "w", force_zip64=True) as target:
                shutil.copyfileobj(src, target)


def prepare(original, recipe, source, work):
    try:
        with ZipFile(original) as container:
            if "AndroidManifest.xml" in container.namelist():
                require(not recipe.get("splits"), "Missing required APK splits")
                return original, identity(original), {}
            expected = recipe.get("splits")
            require(source and expected, "Split input needs a pinned signer and exact split IDs")
            entries = [i for i in container.infolist() if not i.is_dir() and i.filename != "toc.pb"]
            require(len(entries) == len(expected) + 1 and len(entries) <= 128
                       and sum(i.file_size for i in entries) <= 4 * 1024**3, "Unexpected APK set size")
            parts = {}
            for index, entry in enumerate(entries):
                require(re.fullmatch(r"(?:splits/)?[A-Za-z0-9_.+-]+\.apk", entry.filename),
                           "Only device-specific APK sets are supported")
                path = work / f"part-{index}.apk"
                with container.open(entry) as stream, path.open("xb") as out:
                    shutil.copyfileobj(stream, out)
                check_publisher(path, source["signer"])
                package, code, version, split = component(path)
                require(package == recipe["package"] and split not in parts, "Unexpected or duplicate APK component")
                parts[split] = (path, code, version)
    except BadZipFile:
        raise ValueError("Invalid APK or split archive") from None

    require(set(parts) == {"", *expected}, "Wrong APK split inventory")
    _, code, version = parts[""]
    require(version and all(c == code and v in ("", version) for _, c, v in parts.values()),
               "Inconsistent APK versions")
    flat = work / "verified.apks"
    archive({(f"split_{name}.apk" if name else "base.apk"): p for name, (p, _, _) in parts.items()}, flat)
    digests = {name or "base": sha(p) for name, (p, _, _) in parts.items()}
    return flat, (recipe["package"], code, version), digests
