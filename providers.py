"""Release metadata and read-only collection from a designated Android device."""
import json
import fnmatch
import re
import subprocess
import urllib.request
from urllib.parse import urlsplit

from android import archive, require

FIELDS = {
    "github": {"repo", "asset"},
    "direct": {"url", "sha256_url"},
    "device": set(),
}


def validate(data, mode):
    kinds = data.keys() & FIELDS.keys()
    require(len(kinds) <= 1, "Choose one update provider")
    kind = next(iter(kinds), None)
    require(mode == "local" or kind in ("github", "direct"), "Scheduled apps need a public upstream release")
    if kind is None:
        return None
    source = data[kind]
    require(isinstance(source, dict), "Expected an update provider table")
    if kind == "github" and "publish_unsigned" in source:
        require(source.pop("publish_unsigned") is False, "Use delivery.mode instead of publishing unsigned APKs")
    require(set(source) == FIELDS[kind] | {"signer", "version_code"}, f"Invalid {kind} fields")
    require(re.fullmatch("[0-9a-f]{64}", source["signer"]), "Invalid signer digest")
    require(type(source["version_code"]) is int and source["version_code"] > 0, "Invalid baseline version code")
    if kind == "github":
        require(re.fullmatch(r"[\w.-]+/[\w.-]+", source["repo"]), "Invalid GitHub repository")
        require(source["asset"].endswith((".apk", ".apks")), "Specify an APK or APK set pattern")
    elif kind == "direct":
        for key in FIELDS[kind]:
            url = urlsplit(source[key])
            require(url.scheme == "https" and url.hostname and url.username is None and not url.fragment,
                       "Use public HTTPS publisher URLs")
    return kind


def latest(source):
    if "sha256_url" in source:
        with urllib.request.urlopen(source["sha256_url"], timeout=30) as response:
            checksum = response.read(4097)
        require(len(checksum) <= 4096 and len(checksum.strip().splitlines()) == 1,
                   "Expected one publisher checksum")
        digest = checksum.decode("ascii").split()[0]
        require(re.fullmatch("[0-9a-f]{64}", digest), "Invalid publisher digest")
        return source["url"], digest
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


def collect(serial, package, dest):
    require(serial and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", serial), "Specify an authorized --serial")
    require(re.fullmatch(r"[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+", package), "Invalid package")
    adb = ["adb", "-s", serial]

    def paths():
        result = subprocess.check_output([*adb, "shell", "pm", "path", "--user", "0", package],
                                         text=True, timeout=30)
        files = sorted(line.removeprefix("package:") for line in result.splitlines())
        require(0 < len(files) <= 128 and all(re.fullmatch(r"/data/app/[a-zA-Z0-9_~+=./-]+\.apk", f)
                   and "/../" not in f for f in files), "Expected accessible installed app APKs")
        return files

    snapshot = paths()
    files = {}
    for i, remote in enumerate(snapshot):
        path = dest.parent / f"device-{i}.apk"
        subprocess.run([*adb, "pull", remote, path], check=True, timeout=180, stdout=subprocess.DEVNULL)
        files[f"component-{i}.apk"] = path
    require(snapshot == paths(), "Package changed during collection. Retry.")
    if len(files) == 1:
        files["component-0.apk"].rename(dest)
    else:
        archive(files, dest)
