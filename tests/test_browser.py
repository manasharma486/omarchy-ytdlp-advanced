import io
import json
import struct
import unittest
from unittest.mock import patch
from browser import host


def frame(**kwargs):
    data = json.dumps(kwargs).encode()
    return io.BytesIO(struct.pack("=I", len(data)) + data)


class Browser(unittest.TestCase):
    @patch("browser.host.subprocess.run")
    def test_allowlist(self, run):
        run.return_value.returncode = 0
        self.assertRegex(host.origin(), "^chrome-extension://[a-p]{32}/$")
        for opts in (dict(url="file:///tmp/file"), dict(url="https://example.org", browser="chrome")):
            with self.assertRaises(ValueError):
                host.receive(frame(mode="video", **opts))
        run.assert_not_called()
        self.assertTrue(host.receive(frame(url="https://example.org", mode="subtitles", languages="hi")))
        self.assertEqual(json.loads(run.call_args.args[0][-1]), {"mode":"subtitles","languages":"hi"})
