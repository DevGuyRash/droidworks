"""Use a real Android bundle, a disposable publisher and the production CLI."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
from zipfile import ZipFile

import providers

import dw

PROBE = dw.ROOT / "tests/probe"
PACKAGE = "dev.droidworks.probe"
BUNDLETOOL = "1.18.3"
CHECKSUM = "a099cfa1543f55593bc2ed16a70a7c67fe54b1747bb7301f37fdfd6d91028e29"


def tool():
    jar = dw.ROOT / "build" / f"bundletool-all-{BUNDLETOOL}.jar"
    jar.parent.mkdir(exist_ok=True)
    if not jar.exists():
        with tempfile.TemporaryDirectory(dir=jar.parent) as tmp:
            file = Path(tmp) / jar.name
            dw.download(f"https://github.com/google/bundletool/releases/download/{BUNDLETOOL}/{jar.name}",
                        file, CHECKSUM)
            file.replace(jar)
    if dw.sha(jar) != CHECKSUM:
        raise ValueError("Unexpected bundletool digest")
    return jar


class Probe(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = "probe-" + uuid.uuid4().hex
        self.folder = dw.LOCAL_APPS / self.app
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, dw.OUTPUT / self.app, ignore_errors=True)
        shutil.copy(PROBE / "verify.py", self.folder)
        self.env = dict(os.environ, XDG_DATA_HOME=str(self.tmp / "keys"),
                        ANDROID_USER_HOME=str(self.tmp / "user"), HOME=str(self.tmp))
        self.env["JAVA_TOOL_OPTIONS"] = self.env.get("JAVA_TOOL_OPTIONS", "") + f" -Duser.home={self.tmp}"
        self.env["ANDROID_HOME"] = str(dw.SDK)
        self.run_tool("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=Test",
                      "-out", "cert.pem", "-keyout", "key.pem", stderr=subprocess.DEVNULL)
        self.run_tool("openssl", "pkcs8", "-topk8", "-nocrypt", "-in", "key.pem", "-outform", "DER", "-out", "key.pk8")
        self.signer = hashlib.sha256(subprocess.check_output(
            ["openssl", "x509", "-in", self.tmp / "cert.pem", "-outform", "DER"])).hexdigest()

    def run_tool(self, *cmd, **kwargs):
        subprocess.run(cmd, cwd=self.tmp, env=self.env, check=True, **kwargs)

    def make_set(self, code=1):
        root = self.tmp / str(code)
        root.mkdir()
        module = root / "module"
        (module / "dex").mkdir(parents=True)
        (module / "manifest").mkdir()
        self.run_tool("javac", "--release", "11", "-classpath", dw.PLATFORM, "-d", root, PROBE / "Probe.java")
        self.run_tool(dw.TOOLS / "d8", "--min-api", "32", "--lib", dw.PLATFORM, "--output", module / "dex",
                      root / "dev/droidworks/probe/Probe.class")
        self.run_tool(dw.TOOLS / "aapt2", "compile", "--dir", PROBE / "res", "-o", root / "resources.zip")
        self.run_tool(dw.TOOLS / "aapt2", "link", "--proto-format", "-I", dw.PLATFORM, "--manifest",
                      PROBE / "AndroidManifest.xml", "--replace-version", "--version-code", str(code),
                      "--version-name", f"1.{code-1}", "-o", root / "proto.zip", root / "resources.zip")
        with ZipFile(root / "proto.zip") as proto:
            (module / "manifest/AndroidManifest.xml").write_bytes(proto.read("AndroidManifest.xml"))
            (module / "resources.pb").write_bytes(proto.read("resources.pb"))
        shutil.make_archive(str(root / "base"), "zip", module)
        (root / "device.json").write_text(json.dumps(dict(supportedAbis=["arm64-v8a"], sdkVersion=35,
                                                      supportedLocales=["fr-FR", "en-US"], screenDensity=480)))
        self.run_tool("java", "-jar", tool(), "build-bundle", f"--modules={root}/base.zip", f"--output={root}/app.aab")
        self.run_tool("java", "-jar", tool(), "build-apks", f"--bundle={root}/app.aab",
                      f"--device-spec={root}/device.json", f"--output={root}/device.apks", "--max-threads=1")
        with ZipFile(root / "device.apks") as original, ZipFile(root / "signed.apks", "w") as result:
            result.writestr("toc.pb", original.read("toc.pb"))
            for name in ["base-master.apk", "base-fr.apk"]:
                (root / "unsigned.apk").write_bytes(original.read("splits/" + name))
                self.run_tool(dw.TOOLS / "apksigner", "sign", "--key", "key.pk8", "--cert", "cert.pem",
                              "--out", root / name, root / "unsigned.apk")
                result.write(root / name, "splits/" + name)
        return root / "signed.apks"

    def configure(self, source="device", digest=None):
        head = f'package = "{PACKAGE}"\npatches = ["Edit probe bytecode"]\nsplits = ["config.fr"]\n'
        if digest:
            head += f'sha256 = "{digest}"\n'
        (self.folder / "recipe.toml").write_text(head + f'[{source}]\nsigner = "{self.signer}"\nversion_code = 1\n'
            + ('repo = "example/probe"\nasset = "probe.apks"\n' if source == "github" else ""))

    def cli(self, action, *args, reject=None):
        proc = subprocess.run([sys.executable, dw.ROOT / "dw.py", action, self.app, *args],
                              env=dict(os.environ, XDG_DATA_HOME=str(self.tmp / "keys")), capture_output=True, text=True)
        if reject:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(reject, proc.stderr)
            return
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return Path(proc.stdout.strip().splitlines()[-1])

    def test_split_bytecode(self):
        apk = self.make_set()
        self.configure("github", dw.sha(apk))
        result = self.cli("local", "--apk", apk)
        subprocess.run([dw.TOOLS / "apksigner", "verify", result], check=True)
        with ZipFile(result) as patched:
            dex = self.tmp / "classes.dex"
            dex.write_bytes(patched.read("classes.dex"))
        subprocess.run(["gradle", "-q", "--max-workers=2", f"-PprobeDex={dex}", ":patches:roundTripDex"],
                       cwd=dw.ROOT, check=True)
        text = subprocess.check_output([dw.TOOLS / "dexdump", "-d", str(dex) + ".roundtrip.dex"], text=True)
        self.assertIn('const-string v0, "after"', text)
        self.assertNotIn('const-string v0, "before"', text)
        receipt = json.loads(result.with_name("receipt.json").read_text())
        self.assertEqual(receipt["patches"], ["Edit probe bytecode"])
        self.assertEqual(receipt["input_sha256"], dw.sha(apk))
        self.assertEqual(receipt["components"], {"base": dw.sha(apk.parent / "base-master.apk"),
                                                 "config.fr": dw.sha(apk.parent / "base-fr.apk")})
        self.signer = "0" * 64
        self.configure("github", dw.sha(apk))
        self.cli("local", "--apk", apk, reject="certificate")
        single = apk.parent / "base-master.apk"
        self.configure("github", dw.sha(single))
        self.cli("local", "--apk", single, reject="Missing required")

    def test_device_boundaries(self):
        self.configure()
        self.cli("sync", reject="--serial")
        config = self.folder / "recipe.toml"
        config.write_text(config.read_text() + '[delivery]\nmode = "public"\n')
        self.cli("sync", "--serial", "ignored", reject="must be local")
        with patch("subprocess.check_output", side_effect=["package:/data/app/one/base.apk",
                                                          "package:/data/app/two/base.apk"]), \
                patch("subprocess.run") as pull:
            with self.assertRaisesRegex(ValueError, "changed during collection"):
                providers.collect("test", PACKAGE, self.tmp / "input.apk")
            self.assertEqual(pull.call_args.args[0][:4], ["adb", "-s", "test", "pull"])
