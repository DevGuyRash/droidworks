"""Compare public App Store metadata with the last reviewed marketing version."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib
import urllib.request


def notify(app, version):
    # A closed issue is still a record of a version already announced.
    title = f"iOS update · {app['bundle']} · {app['country']} · {app['id']} · {version}"
    titles = subprocess.check_output(["gh", "api", "--paginate",
                                      "repos/{owner}/{repo}/issues?state=all&creator=github-actions%5Bbot%5D&per_page=100",
                                      "--jq", ".[] | select(.pull_request == null) | .title"], text=True)
    if title not in titles.splitlines():
        listing = f"https://apps.apple.com/{app['country']}/app/id{app['id']}"
        subprocess.run(["gh", "issue", "create", "--title", title, "--body",
                        f"[App Store listing]({listing}) now shows {version}. Review the source and update ios.toml."],
                       check=True)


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
        return version


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notify", action="store_true", help="Record each changed version once as a GitHub issue")
    parser.add_argument("--enabled", action="store_true", help="Print whether the watchlist contains apps")
    args = parser.parse_args()
    apps = tomllib.loads(Path("ios.toml").read_text()).get("app", [])
    if args.enabled:
        print("true" if apps else "false")
        return
    failed = False
    for app in apps:
        try:
            version = check(app)
        except (OSError, ValueError, TypeError, KeyError) as error:
            print(f"::warning::App Store lookup failed ({type(error).__name__})")
            failed = True
            continue
        if version and args.notify:
            try:
                notify(app, version)
            except (OSError, subprocess.CalledProcessError):
                print("::warning::Could not create or check the iOS update issue")
                failed = True
    if failed:
        sys.exit("One or more iOS checks failed")


if __name__ == "__main__":
    main()
