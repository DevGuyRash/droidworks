"""Identify a build and seal the verified APK for a private recipient."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
from zipfile import ZipFile

import dw


def source_tree(ref="HEAD"):
    # All Kotlin patch sources compile into a single bundle. Include the whole build graph.
    entries = subprocess.check_output(["git", "ls-tree", "-r", "-z", ref], cwd=dw.ROOT)
    ignored = {b"README.md", b"renovate.json", b".gitignore", b".github/scripts/publish.sh",
               b".github/workflows/check.yml", b".github/workflows/renovate.yml"}
    records = []
    for entry in entries.split(b"\0"):
        path = entry.partition(b"\t")[2]
        if path and path not in ignored and not path.startswith((b"docs/", b"tests/")):
            records.append(entry)
    return b"\0".join(records) + b"\0"


def transport():
    return tomllib.loads((dw.ROOT / "transport.toml").read_text())


def plan(app):
    recipe = dw.recipe(app)
    dw.require(app in transport()["apps"], "App not enrolled for sealed delivery")
    if app == "fixture":
        upstream = "fixture"
    else:
        dw.require(recipe["github"]["publish_unsigned"] is False, "Disable public APK publication")
        _, upstream = dw.latest(recipe["github"])
    key = hashlib.sha256(source_tree() + app.encode() + b"\0" + upstream.encode()).hexdigest()
    return dict(app=app, upstream=upstream, key=key, tag=f"sealed-{app}-{key}",
                package=recipe["package"], patches=recipe["patches"])


def seal(directory, info, recipient, destination):
    receipt = json.loads((directory / "receipt.json").read_text())
    dw.require(receipt["output_sha256"] == dw.sha(directory / "unsigned.apk"), "APK digest mismatch")
    if info["app"] != "fixture":
        dw.require(receipt["input_sha256"] == info["upstream"], "Original digest mismatch")
    receipt.update(app=info["app"], build_key=info["key"], source=os.environ["GITHUB_SHA"])
    with tempfile.TemporaryDirectory() as tmp:
        payload = Path(tmp) / "build.zip"
        with ZipFile(payload, "w") as package:
            package.write(directory / "unsigned.apk", "unsigned.apk")
            package.writestr("receipt.json", json.dumps(receipt))
        subprocess.run(["age", "-r", recipient, "-o", destination, payload], check=True)


def discover(app):
    enrolled = transport()["apps"]
    if app not in enrolled:
        return
    info = plan(app)
    releases = json.loads(subprocess.check_output([
        "gh", "api", "--paginate", "--slurp",
        f"repos/{os.environ['GITHUB_REPOSITORY']}/releases?per_page=100",
    ]))
    matched = [r for page in releases for r in page if r["tag_name"] == info["tag"]]
    if matched:
        assets = matched[0]["assets"]
        dw.require(not matched[0]["draft"] and len(assets) == 1 and assets[0]["name"] == "build.age"
                   and assets[0]["state"] == "uploaded" and assets[0]["size"] > 0,
                   "Incomplete sealed release. Inspect it before retrying.")
        print("Unchanged build. Skipping patching.")
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("skip=true", file=out)
        return
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("tag=" + info["tag"], file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["discover", "seal"])
    parser.add_argument("app")
    args = parser.parse_args()
    if args.action == "discover":
        discover(args.app)
    else:
        info = plan(args.app)
        dw.require(info["tag"] == os.environ["TAG"], "Build inputs changed since discovery")
        directory = dw.build(args.app, update=args.app != "fixture", expected=info["upstream"])
        seal(directory, info, transport()["recipient"], Path("build.age"))
