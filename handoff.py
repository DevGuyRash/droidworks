"""Identify a build and seal the verified APK for a private recipient."""
import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile
import tomllib
from zipfile import ZipFile

import dw


def source_tree(ref="HEAD"):
    # All Kotlin patch sources compile into a single bundle. Include the whole build graph.
    entries = subprocess.check_output(["git", "ls-tree", "-r", "-z", ref], cwd=dw.ROOT)
    ignored = {b"README.md", b"renovate.json", b".gitignore", b"ios.py", b"ios.toml",
               b".github/workflows/automerge.yml",
               b".github/workflows/check.yml", b".github/workflows/renovate.yml"}
    records = []
    for entry in entries.split(b"\0"):
        path = entry.partition(b"\t")[2]
        if path and path not in ignored and not path.startswith((b"docs/", b"tests/")):
            records.append(entry)
    return b"\0".join(records) + b"\0"


def transport():
    return tomllib.loads((dw.ROOT / "transport.toml").read_text())


def build_key(app, upstream):
    return hashlib.sha256(source_tree() + app.encode() + b"\0" + upstream.encode()).hexdigest()


def plan(app, mode="private"):
    recipe = dw.recipe(app)
    dw.require(mode in ("private", "public") and recipe["delivery"]["mode"] == mode,
               "Recipe does not authorize this delivery mode")
    if mode == "public":
        import release
        release.public_policy(app)
    if app in dw.FIXTURES:
        upstream = "fixture"
    else:
        _, upstream = dw.latest(recipe["github"])
    key = build_key(app, upstream)
    tag = f"sealed-{app}-{key}" if mode == "private" else key
    return dict(app=app, upstream=upstream, key=key, tag=tag,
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


def discover(app, mode="private"):
    info = plan(app, mode)
    releases = json.loads(subprocess.check_output([
        "gh", "api", "--paginate", "--slurp",
        f"repos/{os.environ['GITHUB_REPOSITORY']}/releases?per_page=100",
    ]))
    def matches(tag):
        if mode == "public":
            return tag.startswith(f"public/{app}/") and tag.endswith("-" + info["key"])
        return tag == info["tag"]

    matched = [r for page in releases for r in page if matches(r["tag_name"])]
    if matched:
        assets = matched[0]["assets"]
        expected = {"build.age"} if mode == "private" else {f"{app}.apk", "receipt.json"}
        dw.require(not matched[0]["draft"] and {a["name"] for a in assets} == expected
                   and all(a["state"] == "uploaded" and a["size"] > 0 for a in assets),
                   "Incomplete release. Inspect it before retrying.")
        if mode == "public":
            import release
            policy = release.public_policy(app)
            record = matched[0]
            raw = subprocess.check_output(["gh", "release", "download", record["tag_name"], "--repo",
                                           os.environ["GITHUB_REPOSITORY"], "--pattern", "receipt.json", "-O", "-"])
            receipt = json.loads(raw)
            digests = {a["name"]: a["digest"] for a in assets}
            dw.require(receipt["app"] == app and receipt["package"] == policy["package"]
                       and receipt["certificate"] == policy["certificate"] and receipt["build_key"] == info["key"]
                       and receipt["source"] == record["target_commitish"]
                       and record["tag_name"] == f"public/{app}/{receipt['version_code']}-{info['key']}"
                       and digests["receipt.json"] == "sha256:" + hashlib.sha256(raw).hexdigest()
                       and digests[f"{app}.apk"] == "sha256:" + receipt["signed_sha256"],
                       "Published release does not match its receipt")
        print("Unchanged build. Skipping patching.")
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("skip=true", file=out)
        return
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print("tag=" + info["tag"], file=out)


def prepare(app, mode):
    info = plan(app, mode)
    dw.require(info["tag"] == os.environ["TAG"], "Build inputs changed since discovery")
    directory = dw.build(app, update=app not in dw.FIXTURES, expected=info["upstream"])
    if mode == "private":
        seal(directory, info, transport()["recipient"], Path("build.age"))
    else:
        out = Path("candidate")
        out.mkdir()
        receipt = json.loads((directory / "receipt.json").read_text())
        receipt.update(app=app, build_key=info["key"], source=os.environ["GITHUB_SHA"])
        shutil.copyfile(directory / "unsigned.apk", out / "unsigned.apk")
        (out / "receipt.json").write_text(json.dumps(receipt))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["discover", "prepare"])
    parser.add_argument("app")
    parser.add_argument("mode", choices=["private", "public"])
    args = parser.parse_args()
    (discover if args.action == "discover" else prepare)(args.app, args.mode)
