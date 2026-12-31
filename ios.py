"""Compare public App Store metadata with the last reviewed marketing version."""
import json
from pathlib import Path
import re
import sys
import tomllib
import urllib.request


def check(app):
    store, country = app["id"], app["country"]
    if not (type(store) is int and store > 0 and re.fullmatch("[a-z]{2}", country)
            and re.fullmatch(r"[\w.-]+", app["bundle"]) and isinstance(app["version"], str)):
        raise ValueError("Invalid iOS watch entry")
    with urllib.request.urlopen(f"https://itunes.apple.com/lookup?id={store}&country={country}", timeout=15) as r:
        entry, = json.load(r)["results"]
    if entry["trackId"] != store or entry["bundleId"] != app["bundle"]:
        raise ValueError("Unexpected App Store identity")
    version = entry["version"]
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", version):
        raise ValueError("Unexpected App Store version")
    if version != app["version"]:
        print(f"::warning::{app['bundle']} now lists {version}. Review the authorized iOS build.")


def main():
    failed = False
    for app in tomllib.loads(Path("ios.toml").read_text()).get("app", []):
        try:
            check(app)
        except (OSError, ValueError, TypeError, KeyError) as error:
            print(f"::warning::App Store lookup failed ({type(error).__name__})")
            failed = True
    if failed:
        sys.exit("One or more iOS lookups failed")


if __name__ == "__main__":
    main()
