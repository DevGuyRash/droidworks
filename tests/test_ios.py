from contextlib import chdir
import io
from pathlib import Path
import sys
import tempfile
import json
import unittest
from unittest.mock import patch

import ios


class Store(unittest.TestCase):
    def test_store_identity_and_version(self):
        config = dict(id=123, bundle="org.example.app", country="us", version="1.0")
        def lookup(url, timeout):
            self.assertEqual(url, "https://itunes.apple.com/lookup?id=123&country=us")
            return io.BytesIO(json.dumps({"results": [dict(trackId=123, bundleId="org.example.app",
                                                           version="1.1")]}).encode())
        with patch("urllib.request.urlopen", side_effect=lookup), patch("builtins.print") as message:
            ios.check(config)
            self.assertIn("1.1", message.call_args.args[0])
            ios.check(dict(config, version="1.1"))
            message.assert_called_once()
            with self.assertRaisesRegex(ValueError, "identity"):
                ios.check(dict(config, bundle="org.other"))

    def test_cli_announces_each_store_version_once(self):
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            Path("ios.toml").write_text('[[app]]\nid=123\nbundle="org.example.app"\ncountry="us"\nversion="1.0"')
            listing = dict(trackId=123, bundleId="org.example.app", version="1.1")
            titles = []
            def create(cmd, check):
                self.assertEqual(cmd[:3], ["gh", "issue", "create"])
                self.assertIn("https://apps.apple.com/us/app/id123", cmd[-1])
                titles.append(cmd[cmd.index("--title") + 1])
            def lookup(*args, **kwargs):
                return io.BytesIO(json.dumps({"results": [listing]}).encode())
            with patch.object(sys, "argv", ["ios.py", "--notify"]), patch("urllib.request.urlopen", side_effect=lookup), \
                    patch("subprocess.check_output", side_effect=lambda *a, **k: "\n".join(titles)), \
                    patch("subprocess.run", side_effect=create):
                ios.main()
                ios.main()
                listing["version"] = "1.2"
                ios.main()
            self.assertEqual(len(titles), 2)
            self.assertTrue(titles[0].endswith("1.1") and titles[1].endswith("1.2"))
