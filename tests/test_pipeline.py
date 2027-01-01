from contextlib import chdir
import base64
import hashlib
import io
import json
import os
import re
import tomllib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
from zipfile import ZipFile

import dw
import handoff
import release


class Pipeline(unittest.TestCase):
    def test_tool_pins(self):
        config = json.loads((dw.ROOT / "renovate.json").read_text())
        self.assertIn("github>FutureDevGuys/.github:mend-majors", config["extends"])
        rules = config["packageRules"]
        held = {name for rule in rules if "manual-review" in rule.get("addLabels", [])
                for name in rule.get("matchDepNames", []) + rule.get("matchPackageNames", [])}
        self.assertNotIn("MorpheApp/smali", held)
        patcher = "io.github.morpheapp:morphe-patcher"
        self.assertIn(patcher, held)
        mirror, = (rule for rule in rules if "registryUrls" in rule)
        self.assertEqual(mirror["matchDatasources"], ["maven"])
        self.assertEqual(mirror["matchPackageNames"], [patcher])
        self.assertEqual(mirror["registryUrls"], ["https://maven-central.storage-download.googleapis.com/maven2/"])
        managers = config["customManagers"]
        desktop, smali, bundletool = managers
        def captures(manager, path):
            expression = manager["matchStrings"][0].replace("(?<", "(?P<")
            return re.search(expression, (dw.ROOT / path).read_text()).groupdict()

        self.assertEqual(captures(desktop, "tools.toml"),
                         {"currentValue": "v" + dw.DESKTOP, "currentDigest": dw.DESKTOP_SHA})
        catalog = dw.ROOT / "gradle/libs.versions.toml"
        probe = captures(bundletool, "tests/test_probe.py")
        self.assertRegex(probe["currentValue"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(len(probe["currentDigest"]), 64)
        short = tomllib.loads(catalog.read_text())["versions"]["smali"]
        self.assertEqual(short, captures(smali, catalog)["currentDigest"][:10])

    def test_matrix(self):
        for app, mode, secret in [("public-demo", "public", "APK_PUBLIC_DEMO"), ("fixture", "private", "")]:
            data = subprocess.check_output([sys.executable, dw.ROOT / "dw.py", "watchlist", "--matrix", "--only", app])
            self.assertEqual(json.loads(data), [dict(app=app, mode=mode, secret=secret)])

    def test_fixture_cli(self):
        result = subprocess.check_output(
            [sys.executable, dw.ROOT / "dw.py", "build", "fixture"], text=True
        )
        print(result)
        directory = Path(result.splitlines()[-1])
        apk = directory / "unsigned.apk"
        receipt = json.loads((directory / "receipt.json").read_text())
        self.assertEqual(receipt["output_sha256"], hashlib.sha256(apk.read_bytes()).hexdigest())
        self.assertEqual(receipt["patches"], ["Mark DroidWorks fixture"])
        self.assertEqual(receipt["package"], "dev.droidworks.fixture")
        with ZipFile(apk) as archive:
            self.assertEqual(archive.read("assets/greeting.txt"), b"Hello, DroidWorks!\n")
        self.assertEqual(sorted(p.name for p in directory.iterdir()), ["receipt.json", "unsigned.apk"])


class Updates(unittest.TestCase):
    """Host a new signed upstream APK in memory. Only the network is simulated."""

    @classmethod
    def setUpClass(cls):
        dw.desktop()
        tmp = tempfile.TemporaryDirectory(dir=dw.ROOT / "build")
        cls.addClassCleanup(tmp.cleanup)
        cls.root = root = Path(tmp.name)
        fixture = dw.APPS / "fixture"
        (root / "apps/test").mkdir(parents=True)
        shutil.copy(fixture / "verify.py", root / "apps/test")
        manifest = (fixture / "source/AndroidManifest.xml").read_text()
        updated = manifest.replace('versionCode="1"', 'versionCode="2"').replace('versionName="1.0"', 'versionName="1.1"')
        (root / "AndroidManifest.xml").write_text(updated)
        (root / "assets").mkdir()
        # A disposable signing identity for this test only.
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj",
                        "/CN=Fixture", "-out", "cert.pem", "-keyout", "key.pem"],
                       cwd=root, check=True, stderr=subprocess.DEVNULL)
        subprocess.run(["openssl", "pkcs8", "-topk8", "-nocrypt", "-in", "key.pem",
                        "-outform", "DER", "-out", "test.pk8"], cwd=root, check=True)
        cert = subprocess.check_output(["openssl", "x509", "-in", "cert.pem", "-outform", "DER"], cwd=root)
        cls.signer = hashlib.sha256(cert).hexdigest()
        cls.good = cls.sign("Hello, Android!\n")
        cls.drift = cls.sign("Changed by upstream\n")

    @classmethod
    def sign(cls, text):
        (cls.root / "assets/greeting.txt").write_text(text)
        subprocess.run([dw.TOOLS / "aapt2", "link", "-I", dw.PLATFORM, "--manifest",
                        "AndroidManifest.xml", "-A", "assets", "-o", "new.apk"], cwd=cls.root, check=True)
        cls.sign_apk("new.apk", "signed.apk")
        return (cls.root / "signed.apk").read_bytes()

    @classmethod
    def sign_apk(cls, original, output):
        subprocess.run([dw.TOOLS / "apksigner", "sign", "--key", "test.pk8", "--cert",
                        "cert.pem", "--out", output, original], cwd=cls.root, check=True)

    def setUp(self):
        self.directory = self.root / self._testMethodName
        self.output = self.directory / "output"
        self.github = self.directory / "github"
        self.directory.mkdir()
        self.enterContext(patch.object(dw, "APPS", self.root / "apps"))
        self.enterContext(patch.object(dw, "OUTPUT", self.output))
        self.enterContext(patch.object(dw, "LOCAL", self.directory / "droidworks.local.toml"))
        self.enterContext(patch.dict(os.environ, GITHUB_OUTPUT=str(self.github)))
        self.enterContext(patch.object(sys, "argv", ["dw.py", "update", "test"]))
        self.apk = self.good
        self.url = "https://github.com/example/app/releases/download/v2/app.apk"
        self.asset = dict(name="app.apk", browser_download_url=self.url)
        self.assets = [self.asset]
        self.enterContext(patch("urllib.request.urlopen", side_effect=self.fetch))
        self.configure()

    def configure(self, publish=False, signer=None, code=1, digest="0" * 64):
        (self.root / "apps/test/recipe.toml").write_text(f"""
package = "dev.droidworks.fixture"
patches = ["Mark DroidWorks fixture"]
sha256 = "{digest}"
[github]
repo = "example/app"
asset = "*.apk"
version_code = {code}
signer = "{signer or self.signer}"
[delivery]
mode = "{'public' if publish else 'private'}"
""")

    def fetch(self, url, timeout):
        if url == self.url:
            return io.BytesIO(self.apk)
        self.assertEqual(url, "https://api.github.com/repos/example/app/releases/latest")
        self.asset.setdefault("digest", "sha256:" + hashlib.sha256(self.apk).hexdigest())
        return io.BytesIO(json.dumps(dict(assets=self.assets)).encode())

    def test_public_candidate(self):
        self.configure(publish=True)
        policy = dict(package="dev.droidworks.fixture", certificate=self.signer)
        (dw.APPS / "test/signing.json").write_text(json.dumps(policy))
        self.enterContext(chdir(self.directory))
        info = handoff.plan("test", "public")
        self.enterContext(patch.dict(os.environ, TAG=info["key"], GITHUB_SHA="a"*40,
                                     GITHUB_REF="refs/heads/main", GITHUB_REPOSITORY="example/app",
                                     PATH=f"{self.directory}:{os.environ['PATH']}"))
        (self.directory / "gh").symlink_to(dw.ROOT / "tests/github.py")
        handoff.prepare("test", "public")
        release.validate_public("test", Path("candidate"))
        with patch.dict(os.environ, TAG="0"*64), self.assertRaisesRegex(ValueError, "revision"):
            release.validate_public("test", Path("candidate"))
        bundle = self.directory / "test.pem"
        bundle.write_bytes((self.root / "key.pem").read_bytes() + (self.root / "cert.pem").read_bytes())
        with tempfile.TemporaryFile() as stream, patch.object(sys, "stdin", stream), \
                patch.object(sys, "argv", ["release.py", "sign", "test"]):
            stream.write(base64.b64encode(bundle.read_bytes()))
            stream.seek(0)
            release.main()
        with patch.dict(os.environ, GITHUB_SHA="b"*40), self.assertRaisesRegex(ValueError, "Stale"):
            release.publish("test", policy)
        self.assertFalse(Path("remote").exists())
        with patch.object(sys, "argv", ["release.py", "publish", "test"]):
            release.main()
            release.main()
        self.assertEqual(Path("tag").read_text(), "public/test/2-" + info["key"])
        self.assertEqual(sorted(p.name for p in Path("remote").iterdir()), ["receipt.json", "test.apk"])
        receipt = json.loads(Path("remote/receipt.json").read_text())
        self.assertEqual((receipt["version_code"], receipt["version"]), (2, "1.1"))
        signed = Path("remote/test.apk")
        subprocess.run([dw.TOOLS / "apksigner", "verify", signed], check=True)
        with ZipFile(signed) as archive:
            self.assertEqual(archive.read("assets/greeting.txt"), b"Hello, DroidWorks!\n")

        handoff.discover("test", "public")
        self.assertEqual(self.github.read_text(), "skip=true\n")
        self.github.unlink()
        signed.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "does not match"):
            handoff.discover("test", "public")
        self.assertFalse(self.github.exists())
        with self.assertRaisesRegex(ValueError, "signed digest"):
            release.publish("test", policy)

    def test_local_signing(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, XDG_DATA_HOME=home):
            app = "local-" + uuid.uuid4().hex
            self.configure(digest=hashlib.sha256(self.good).hexdigest(), code=2)
            folder = dw.LOCAL_APPS / app
            shutil.copytree(dw.APPS / "test", folder)
            self.addCleanup(shutil.rmtree, folder)
            original = (dw.ROOT / "apps/fixture/patches/Fixture.kt").read_text()
            (folder / "patches").mkdir()
            (folder / "patches/Local.kt").write_text(original.replace("val fixturePatch", "val localPatch")
                                                    .replace("Mark DroidWorks fixture", "Mark local fixture"))
            recipe = folder / "recipe.toml"
            with self.assertRaisesRegex(ValueError, "must be local"):
                dw.recipe(app)
            recipe.write_text(recipe.read_text().split("[delivery]")[0].replace("Mark DroidWorks fixture", "Mark local fixture"))
            self.assertEqual(dw.recipe(app)["delivery"]["mode"], "local")
            with patch.object(sys, "argv", ["dw.py", "watchlist", "--only", app]):
                with self.assertRaisesRegex(ValueError, "local-only"):
                    dw.main()
            apk = self.directory / "original.apk"
            apk.write_bytes(self.good)
            with patch.object(sys, "argv", ["dw.py", "local", app, "--apk", str(apk)]):
                dw.main()
                signed = next(self.output.rglob(f"{app}.apk"))
                cert = json.loads(signed.with_name("receipt.json").read_text())["certificate"]
                shutil.rmtree(self.output)
                dw.main()
                dw.check_publisher(next(self.output.rglob(f"{app}.apk")), cert)
            self.assertFalse(self.github.exists())

    def test_direct_source_and_sync_history(self):
        digest = hashlib.sha256(self.good).hexdigest()
        recipe = dw.APPS / "test/recipe.toml"
        recipe.write_text(recipe.read_text().replace('[github]\nrepo = "example/app"\nasset = "*.apk"',
            '[direct]\nurl = "https://example.org/app.apk"\nsha256_url = "https://example.org/checksum"')
            .replace('mode = "private"', 'mode = "local"'))
        checksum = digest
        def fetch(url, timeout):
            if url == "https://example.org/checksum":
                return io.BytesIO((checksum + "  app.apk\n").encode())
            self.assertEqual(url, "https://example.org/app.apk")
            return io.BytesIO(self.good)
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, XDG_DATA_HOME=home), \
                patch("urllib.request.urlopen", side_effect=fetch), patch.object(sys, "argv", ["dw.py", "sync", "test"]):
            dw.main()
            record = self.output / "test/history.json"
            state = json.loads(record.read_text())
            self.assertEqual(len(state), 1)
            self.assertEqual(state[0]["input"], digest)
            with patch("dw.patch", side_effect=AssertionError("unexpected rebuild")):
                dw.main()
            self.assertEqual(json.loads(record.read_text()), state)
            signed = next(self.output.rglob("local/receipt.json"))
            saved = signed.read_bytes()
            signed.write_text(json.dumps(dict(json.loads(saved), input_sha256="f" * 64)))
            with self.assertRaisesRegex(ValueError, "different build"):
                dw.main()
            signed.write_bytes(saved)
            checksum = "f" * 64
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                dw.main()
            checksum = digest
            with tempfile.TemporaryDirectory() as empty, patch.dict(os.environ, XDG_DATA_HOME=empty):
                with self.assertRaisesRegex(ValueError, "Restore"):
                    dw.main()
            self.assertEqual(json.loads(record.read_text()), state)

            record.write_text(json.dumps([dict(state[-1], version_code=3)]))
            with patch("release.local", side_effect=AssertionError("unexpected signing")):
                with self.assertRaisesRegex(ValueError, "downgrade"):
                    dw.main()
            self.assertEqual(json.loads(record.read_text())[0]["version_code"], 3)
            record.write_text(json.dumps(state))
            shutil.rmtree(record.parent / state[-1]["build"])
            dw.main()
            restored = json.loads(record.read_text())[-1]
            self.assertEqual(restored["certificate"], state[0]["certificate"])
            self.assertTrue((record.parent / restored["build"] / "local/test.apk").is_file())

    def test_private_check_and_pinned_replay(self):
        dw.main()
        self.assertFalse(self.github.exists())
        self.assertEqual(len(list(self.output.rglob("unsigned.apk"))), 1)
        self.configure(digest=hashlib.sha256(self.good).hexdigest(), code=2)
        apk = self.directory / "local.apk"
        apk.write_bytes(self.good)
        with patch.object(sys, "argv", ["dw.py", "build", "test", "--apk", str(apk)]):
            dw.main()
            apk.write_bytes(self.drift)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                dw.main()
        self.assertFalse(self.github.exists())

    def test_local_input_and_explicit_override(self):
        self.configure(digest=hashlib.sha256(self.good).hexdigest(), code=2)
        apk = self.directory / "my original.apk"
        apk.write_bytes(self.good)
        with patch.object(sys, "argv", ["dw.py", "build", "test"]):
            with self.assertRaisesRegex(ValueError, "--apk"):
                dw.main()
            dw.LOCAL.write_text('[inputs]\ntest = "my original.apk"\n')
            dw.main()
            with ZipFile(next(self.output.rglob("unsigned.apk"))) as archive:
                self.assertEqual(archive.read("assets/greeting.txt"), b"Hello, DroidWorks!\n")
            dw.LOCAL.write_text('[inputs]\ntest = "other.apk"\n')
            (self.directory / "other.apk").write_bytes(self.drift)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                dw.main()
            with patch.object(sys, "argv", ["dw.py", "build", "test", "--apk", str(apk)]):
                dw.main()
            for invalid in ("[broken", "publish_unsigned = true", 'inputs.test = "~no!such!user/test.apk"'):
                dw.LOCAL.write_text(invalid)
                with self.assertRaisesRegex(ValueError, dw.LOCAL.name):
                    dw.main()
        self.assertFalse(self.github.exists())

    def test_current_pin_can_be_repatched(self):
        dw.LOCAL.write_text("invalid local syntax")
        self.configure(publish=True, digest=hashlib.sha256(self.good).hexdigest(), code=2)
        dw.main()
        self.assertFalse(self.github.exists())
        self.assertEqual(len(list(self.output.rglob("unsigned.apk"))), 1)

    def test_rejects_untrusted_or_incompatible_updates(self):
        for issue, expected in [
            ("ambiguous", "one matching"), ("digest", "SHA-256 mismatch"),
            ("signer", "certificate"), ("downgrade", "above the pinned"),
        ]:
            with self.subTest(issue=issue):
                self.asset.pop("digest", None)
                self.assets = [self.asset] * (2 if issue == "ambiguous" else 1)
                if issue == "digest":
                    self.asset["digest"] = "sha256:" + "f" * 64
                self.configure(True, signer="0" * 64 if issue == "signer" else None,
                               code=3 if issue == "downgrade" else 1)
                with self.assertRaisesRegex(ValueError, expected):
                    dw.main()
                self.assertFalse(self.github.exists())
        self.apk = self.drift
        self.asset.pop("digest", None)
        self.configure(publish=True)
        with self.assertRaises(subprocess.CalledProcessError) as error:
            dw.main()
        self.assertIn("patch", error.exception.cmd)
        self.assertFalse(self.github.exists())
        self.assertEqual(list(self.output.rglob("*.apk")), [])
