"""Run only on a disposable probe AVD, never on a personal device."""
import os
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dw
import test_probe


class Device(test_probe.Probe):
    test_split_bytecode = None
    test_device_boundaries = None

    def test_upgrade(self):
        serial = os.environ["ANDROID_SERIAL"]
        self.assertRegex(serial, r"^emulator-\d+$")
        def adb(*args):
            return subprocess.check_output(["adb", "-s", serial, *args], timeout=120, text=True).strip()
        self.assertEqual(adb("emu", "avd", "name").splitlines()[0], "droidworks_probe_test")
        package = test_probe.PACKAGE
        self.assertNotIn(package, adb("shell", "pm", "list", "packages", package))
        self.configure()
        results = []

        def greeting():
            return adb("shell", "am", "instrument", "-w", package + "/.Probe")

        for version in (1, 2):
            root = self.make_set(version).parent
            self.assertIn("Success", adb("install-multiple", "-r", root / "base-master.apk", root / "base-fr.apk"))
            if version == 1:
                self.addCleanup(adb, "uninstall", package)
            self.assertIn("greeting=before", greeting())
            result = self.cli("sync", "--serial", serial)
            results.append(result)
            self.assertEqual(result, self.cli("sync", "--serial", serial))
            print(f"Collected and verified original {version} with a stable retry", flush=True)
        history = json.loads((dw.OUTPUT / self.app / "history.json").read_text())
        self.assertEqual([entry["version_code"] for entry in history], [1, 2])
        # Swap an intact, correctly signed prior version into the current build's directory.
        current = results[1].parent
        saved = current.rename(current.with_name("backup"))
        shutil.copytree(results[0].parent, current)
        self.cli("sync", "--serial", serial, reject="different build")
        shutil.rmtree(current)
        saved.rename(current)
        self.assertEqual(adb("uninstall", package), "Success")
        for code, result in enumerate(results, 1):
            self.assertIn("Success", adb("install", "-r", result))
            self.assertIn("greeting=after", greeting())
            info = adb("shell", "dumpsys", "package", package)
            self.assertIn(f"versionCode={code} ", info)
            installed = re.search(r"firstInstallTime=(.*)", info)[1]
            if code == 1:
                initial = installed
            self.assertEqual(initial, installed)
            print(f"Executed patched DEX on Android, version {code}, first installation {installed}", flush=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
