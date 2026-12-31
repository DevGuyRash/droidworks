import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import dw
import handoff


class Handoff(unittest.TestCase):
    def test_build_graph(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dw, "ROOT", Path(tmp)):
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=tmp, text=True).strip()

            def tree():
                git("add", ".")
                return handoff.source_tree(git("write-tree"))

            git("init", "-q")
            base = tree()
            Path(tmp, "README.md").write_text("docs")
            self.assertEqual(tree(), base)
            for name in ("tools.toml", "apps/reader/patches/New.kt", "gradle/libs.versions.toml",
                         "apps/reader/recipe.toml", ".github/workflows/update-app.yml"):
                path = Path(tmp, name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("changed")
                self.assertNotEqual(tree(), base)
                base = tree()

    def test_preflight(self):
        source = {"github": {"publish_unsigned": False}, "package": "a.b", "patches": ["one"]}
        with patch.object(dw, "recipe", return_value=source), \
                patch.object(handoff, "transport", return_value={"apps": ["reader"]}), \
                patch.object(dw, "latest", return_value=("url", "a" * 64)) as latest, \
                patch.object(handoff, "source_tree", return_value=b"code"):
            info = handoff.plan("reader")
            latest.return_value = ("url", "b" * 64)
            self.assertNotEqual(handoff.plan("reader")["tag"], info["tag"])
            source["github"]["publish_unsigned"] = True
            with self.assertRaisesRegex(ValueError, "Disable public"):
                handoff.plan("reader")

    def test_existing_and_partial_transfer(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "out"
            release = dict(tag_name="test", draft=False, assets=[dict(name="build.age", state="uploaded", size=100)])
            with patch.dict(os.environ, GITHUB_OUTPUT=str(output), GITHUB_REPOSITORY="example/app"), \
                    patch.object(handoff, "plan", return_value={"tag": "test"}), \
                    patch("subprocess.check_output") as api:
                api.return_value = "[[]]"
                handoff.discover("fixture")
                self.assertEqual(output.read_text(), "tag=test\n")
                output.unlink()
                api.return_value = json.dumps([[release]])
                handoff.discover("fixture")
                self.assertEqual(output.read_text(), "skip=true\n")
                release["draft"] = True
                api.return_value = json.dumps([[release]])
                with self.assertRaisesRegex(ValueError, "Incomplete"):
                    handoff.discover("fixture")

    def test_configured_recipient(self):
        encrypted = subprocess.check_output(["age", "-r", handoff.transport()["recipient"]], input=b"probe")
        self.assertTrue(encrypted.startswith(b"age-encryption.org/v1"))

    def test_sealed_payload(self):
        with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp, patch.dict(os.environ, GITHUB_SHA="a" * 40):
            root = Path(tmp)
            identity = root / "identity"
            subprocess.run(["age-keygen", "-o", identity], stderr=subprocess.DEVNULL, check=True)
            recipient = subprocess.check_output(["age-keygen", "-y", identity], text=True).strip()
            original = b"test bytes for sealed transport"
            (root / "unsigned.apk").write_bytes(original)
            (root / "receipt.json").write_text(json.dumps(dict(output_sha256=hashlib.sha256(original).hexdigest())))
            sealed = root / "build.age"
            handoff.seal(root, handoff.plan("fixture"), recipient, sealed)
            self.assertNotIn(original, sealed.read_bytes())
            payload = root / "out.zip"
            subprocess.run(["age", "-d", "-i", identity, "-o", payload, sealed], check=True)
            with ZipFile(payload) as archive:
                self.assertEqual(archive.read("unsigned.apk"), original)
                self.assertEqual(json.loads(archive.read("receipt.json"))["app"], "fixture")
