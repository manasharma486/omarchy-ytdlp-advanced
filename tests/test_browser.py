import io
import json
import struct
import tempfile
from pathlib import Path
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

    def test_setup_creates_manifest_for_each_browser(self):
        original = (host.HERE / "extension.json").read_bytes()
        with tempfile.TemporaryDirectory() as temp, patch.object(host, "HERE", Path(temp)), \
                patch.dict("os.environ", XDG_CONFIG_HOME=temp), patch("builtins.print"):
            (host.HERE / "extension.json").write_bytes(original)
            manifest = host.HERE / "manifest.json"
            for browser, folder in host.BROWSERS.items():
                host.install(browser)
                self.assertEqual(manifest.read_bytes(), original)
                target = host.HERE / folder / "NativeMessagingHosts/madn.ytdlp.json"
                self.assertEqual(json.loads(target.read_text())["allowed_origins"], [host.origin()])
            manifest.write_text("custom")
            with self.assertRaises(ValueError):
                host.install("chromium")
            self.assertEqual(manifest.read_text(), "custom")
