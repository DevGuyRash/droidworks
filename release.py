"""Sign local builds or publish explicitly public releases from a clean runner."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import dw
import handoff


def certificate(bundle):
    cert = subprocess.check_output(["openssl", "x509", "-in", bundle, "-outform", "DER"])
    return hashlib.sha256(cert).hexdigest()


def verify(app, directory, policy):
    apk = directory / f"{app}.apk"
    receipt = json.loads((directory / "receipt.json").read_text())
    dw.require(receipt["app"] == app and receipt["package"] == policy["package"]
               and receipt["certificate"] == policy["certificate"], "Unexpected release identity")
    dw.require(not apk.is_symlink() and dw.sha(apk) == receipt["signed_sha256"], "Wrong signed digest")
    dw.require(dw.identity(apk) == (policy["package"], receipt["version_code"], receipt["version"]),
               "Wrong signed APK")
    dw.check_publisher(apk, policy["certificate"])
    subprocess.run([dw.TOOLS / "zipalign", "-c", "-P", "16", "4", apk], check=True)
    return receipt


def sign(app, directory, out, bundle, policy):
    receipt = json.loads((directory / "receipt.json").read_text())
    apk = directory / "unsigned.apk"
    dw.require(not apk.is_symlink() and dw.sha(apk) == receipt["output_sha256"], "Wrong unsigned digest")
    dw.require(receipt["package"] == policy["package"] and
               dw.identity(apk) == (policy["package"], receipt["version_code"], receipt["version"]),
               "Unexpected input APK")
    dw.require(certificate(bundle) == policy["certificate"], "Signing identity changed")
    out.mkdir()
    signed = out / f"{app}.apk"
    with tempfile.TemporaryDirectory(dir="/dev/shm") as keys, tempfile.TemporaryDirectory() as work:
        cert, key = Path(keys) / "cert.pem", Path(keys) / "key.pk8"
        aligned = Path(work) / "aligned.apk"
        subprocess.run(["openssl", "x509", "-in", bundle, "-out", cert], check=True)
        subprocess.run(["openssl", "pkcs8", "-topk8", "-nocrypt", "-in", bundle,
                        "-outform", "DER", "-out", key], check=True)
        subprocess.run([dw.TOOLS / "zipalign", "-P", "16", "4", apk, aligned], check=True)
        subprocess.run([dw.TOOLS / "apksigner", "sign", "--key", key, "--cert", cert,
                        "--v4-signing-enabled", "false", "--out", signed, aligned], check=True)
    receipt.update(app=app, certificate=policy["certificate"], signed_sha256=dw.sha(signed))
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    verify(app, out, policy)


def local(app, directory, expected=None):
    package = dw.recipe(app)["package"]
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    keys = (home / "droidworks/keys").resolve()
    dw.require(keys.is_absolute() and not keys.is_relative_to(dw.ROOT), "Store local keys outside the checkout")
    keys.mkdir(mode=0o700, parents=True, exist_ok=True)
    dw.require(keys.stat().st_uid == os.getuid() and not keys.stat().st_mode & 0o077,
               "Local key directory must be owner-only")
    bundle = keys / f"{package}.pem"
    if not bundle.exists():
        dw.require(not expected, "Restore the original local signing key before syncing")
        with tempfile.TemporaryDirectory(dir=keys) as tmp:
            key, cert = Path(tmp) / "key", Path(tmp) / "cert"
            subprocess.run(["openssl", "req", "-newkey", "rsa:3072", "-nodes", "-x509", "-sha256",
                            "-days", "14610", "-subj", f"/CN={app}", "-keyout", key, "-out", cert],
                           check=True, stderr=subprocess.DEVNULL)
            with key.open("ab") as stream:
                subprocess.run(["cat", cert], stdout=stream, check=True)
            os.link(key, bundle)
    dw.require(not bundle.is_symlink() and not bundle.stat().st_mode & 0o077, "Unsafe local key file")
    policy = dict(package=package, certificate=certificate(bundle))
    dw.require(not expected or expected == policy["certificate"], "Local signing identity changed")
    out = directory / "local"
    if out.exists():
        signed = verify(app, out, policy)
        original = json.loads((directory / "receipt.json").read_text())
        dw.require(all(signed.get(field) == value for field, value in original.items()),
                   "Signed APK belongs to a different build")
    else:
        with tempfile.TemporaryDirectory(dir=directory) as tmp:
            ready = Path(tmp) / "ready"
            sign(app, directory, ready, bundle, policy)
            ready.rename(out)
    print(out / f"{app}.apk")
    return policy["certificate"]


def public_policy(app):
    recipe = dw.recipe(app)
    dw.require(recipe["delivery"]["mode"] == "public", "Public release requires explicit opt-in")
    policy = json.loads((dw.APPS / app / "signing.json").read_text())
    dw.require(recipe["package"] == policy["package"] and re.fullmatch("[a-f0-9]{64}", policy["certificate"]),
               "Invalid public signer enrollment")
    return policy


def current():
    tip = subprocess.check_output(["gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/commits/main",
                                   "--jq", ".sha"], text=True).strip()
    dw.require(os.environ["GITHUB_REF"] == "refs/heads/main" and tip == os.environ["GITHUB_SHA"],
               "Stale public release. Run the current main workflow.")


def validate_public(app, folder):
    receipt = json.loads((folder / "receipt.json").read_text())
    upstream = "fixture" if app in dw.FIXTURES else receipt["input_sha256"]
    dw.require(receipt["app"] == app and receipt["source"] == os.environ["GITHUB_SHA"]
               and receipt["build_key"] == handoff.build_key(app, upstream) == os.environ["TAG"]
               and sorted(receipt["patches"]) == sorted(dw.recipe(app)["patches"]), "Unexpected build revision")


def publish(app, policy):
    folder = Path("signed")
    receipt = verify(app, folder, policy)
    code = receipt["version_code"]
    prefix = f"public/{app}/"
    tag = f"{prefix}{code}-{receipt['build_key']}"
    tags = subprocess.check_output(["gh", "api", "--paginate", f"repos/{os.environ['GITHUB_REPOSITORY']}/releases?per_page=100",
                                    "--jq", ".[] | select(.draft == false) | .tag_name"], text=True).splitlines()
    for prior in tags:
        if prior.startswith(prefix):
            dw.require(int(prior[len(prefix):].split("-")[0]) <= code, "Refusing Android downgrade")
    name = f"{app}.apk"
    if tag not in tags:
        current()
        subprocess.run(["gh", "release", "create", tag, folder / name, folder / "receipt.json",
                        "--target", receipt["source"], "--title", f"{app} {receipt['version']} · build {code}",
                        "--notes", f"Download {name} to install. Signing certificate SHA-256: {policy['certificate']}"],
                       check=True)
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["gh", "release", "download", tag, "--dir", tmp, "--pattern", name,
                        "--pattern", "receipt.json"], check=True)
        dw.require(verify(app, Path(tmp), policy) == receipt, "Uploaded release differs from signed build")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("current", "sign", "publish"))
    parser.add_argument("app")
    args = parser.parse_args()
    policy = public_policy(args.app)
    if args.action == "current":
        current()
        return
    validate_public(args.app, Path("candidate" if args.action == "sign" else "signed"))
    if args.action == "sign":
        with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
            bundle = Path(tmp) / "bundle.pem"
            with bundle.open("xb") as stream:
                subprocess.run(["base64", "--decode"], stdin=sys.stdin, stdout=stream, check=True)
            sign(args.app, Path("candidate"), Path("signed"), bundle, policy)
    else:
        publish(args.app, policy)


if __name__ == "__main__":
    main()
