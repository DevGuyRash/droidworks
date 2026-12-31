import io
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
