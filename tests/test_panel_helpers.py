"""Resource bounds for panel requests outside the regular action queue."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import json_command
import main


ROOT = Path(__file__).resolve().parents[1]


class PanelHelpers(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def paste(self, body):
        # Only this disposable executable is on PATH. Never ask the real compositor.
        stub = self.home / "wl-paste"
        stub.write_text(f"#!{sys.executable}\nimport os, sys, time\n" + body)
        stub.chmod(0o700)
        return subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "--paste"],
            env={"HOME": str(self.home), "PATH": str(self.home)}, timeout=6)

    def test_manual_paste_passes_only_complete_http_links(self):
        link = "https://example.invalid/clip?t=1&x=2"
        self.assertEqual(self.paste(f"print('  {link}  ')"), link.encode())
        # Several links come back one per line: the composer turns them into a batch.
        self.assertEqual(self.paste(f"print('{link}'); print('{link}/b')"), f"{link}\n{link}/b".encode())
        for body in (f"print('{link}'); print('not a link')", "print('https://name:secret@example.invalid')",
                     "print('http://example.invalid:0')", "print('file:///etc/passwd')",
                     "print('https://example.invalid/' + 'x' * 8192)",
                     f"print('{link}'); sys.exit(1)", "os.write(1, b'\\xff')",
                     f"print('{link}' + ' ' * 1000000)"):
            with self.subTest(body=body):
                self.assertEqual(self.paste(body), b"")

    def test_manual_paste_does_not_accept_stalled_prefix(self):
        self.assertEqual(self.paste("print('https://example.invalid', flush=True); time.sleep(20)"), b"")

    def test_folder_completion_sorted_capped_and_hides_dotfiles(self):
        for i in range(274):
            (self.home / f"{i:03}").mkdir()
        (self.home / ".hidden").mkdir()
        (self.home / "file").touch()
        result = subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "main.py", "folders",
             "--", str(self.home) + "/"], timeout=7)
        self.assertEqual(json.loads(result), [str(self.home / f"{i:03}") + "/" for i in range(256)])
        self.assertEqual(main.folders(str(self.home) + "/."), [str(self.home / ".hidden") + "/"])
        with patch("main.os.scandir") as scan:
            self.assertEqual(main.folders("é" * 2048), [])
            scan.assert_not_called()

    def test_qml_helpers_are_supervised(self):
        panel = (ROOT / "omarchy/Panel.qml").read_text()
        folders = (ROOT / "omarchy/FolderField.qml").read_text()
        for file in (ROOT / "omarchy").glob("*.qml"):
            with self.subTest(file=file.name):
                self.assertNotIn("wl-paste", file.read_text())
        self.assertIn('"--paste"', panel)
        # What the helper returns is still checked link by link and capped before it is used.
        self.assertIn("link.length <= 8192", panel)
        self.assertIn(".slice(0, 501)", panel)
        self.assertEqual(json_command.MAX_LINKS, 501)
        self.assertIn('"main.py", "inspect"', panel)
        self.assertIn('Qt.resolvedUrl("../json_command.py")', folders)
        self.assertIn('"main.py", "folders"', folders)
        self.assertEqual(json_command.DEADLINES["main.py", "folders"], 5)
        self.assertEqual(json_command.DEADLINES["main.py", "inspect"], 75)
