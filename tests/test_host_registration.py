"""Regression tests for native messaging host registration on Linux."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from browser import host


class Registration(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        here = root / "browser"
        here.mkdir()
        (here / "extension.json").write_bytes((host.HERE / "extension.json").read_bytes())
        self.manifest = here / "manifest.json"
        self.config = root / "config"
        self.target = self.config / "chromium/NativeMessagingHosts/madn.ytdlp.json"
        self.other = root / "other"
        self.enterContext(patch.object(host, "HERE", here))
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=str(self.config)))
        self.output = self.enterContext(patch("builtins.print"))

    def test_repeat_preserves_original_files(self):
        host.install("chromium")
        self.output.assert_called_once_with(self.target)
        registered = json.loads(self.target.read_bytes())
        self.assertEqual(registered["path"], str(host.HERE / "host.py"))
        self.assertEqual(registered["allowed_origins"], [host.origin()])
        for path in (self.manifest, self.target):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            original = path.stat()
            host.install("chromium")
            self.assertEqual(original.st_ino, path.stat().st_ino)
            self.assertEqual(original.st_mtime_ns, path.stat().st_mtime_ns)

    def test_foreign_or_changed_config_is_preserved(self):
        host.install("chromium")
        original = json.loads(self.target.read_bytes())
        self.output.reset_mock()
        for content in (b"invalid", b"{}", json.dumps(dict(original, path="/other/host.py")).encode(),
                        json.dumps(dict(original, allowed_origins=["chrome-extension://other/"])).encode()):
            self.target.write_bytes(content)
            with self.assertRaises(ValueError):
                host.install("chromium")
            self.assertEqual(self.target.read_bytes(), content)
        self.output.assert_not_called()

    def test_wrong_owner_is_rejected_even_for_matching_content(self):
        host.install("chromium")
        with patch.object(os, "geteuid", return_value=os.geteuid() + 1), self.assertRaises(ValueError):
            host.install("chromium")

    def test_symlinks_and_dangling_links_are_never_followed(self):
        self.target.parent.mkdir(parents=True)
        for path in (self.manifest, self.target):
            path.symlink_to(self.other)
            with self.assertRaises(OSError):
                host.install("chromium")
            self.assertFalse(self.other.exists())
            self.other.write_text("private")
            with self.assertRaises(OSError):
                host.install("chromium")
            self.assertEqual(self.other.read_text(), "private")
            self.assertTrue(path.is_symlink())
            self.other.unlink()
            path.unlink()

    def test_symlinked_ancestor_is_not_followed(self):
        self.other.mkdir()
        self.config.mkdir()
        (self.config / "chromium").symlink_to(self.other)
        with self.assertRaises(OSError):
            host.install("chromium")
        self.assertEqual(list(self.other.iterdir()), [])

    def test_rejects_hardlinked_target_even_when_identical(self):
        host.install("chromium")
        self.other.hardlink_to(self.target)
        with self.assertRaises(ValueError):
            host.install("chromium")

    def test_rejects_fifo_without_blocking(self):
        self.target.parent.mkdir(parents=True)
        os.mkfifo(self.target)
        with self.assertRaises(ValueError):
            host.install("chromium")
        self.assertTrue(self.target.is_fifo())

    def test_concurrent_creator_wins_and_temp_is_removed(self):
        link = os.link

        def competing_link(src, dst, **kwargs):
            if dst == self.target.name:
                self.target.write_text("created elsewhere")
            return link(src, dst, **kwargs)

        with patch.object(os, "link", competing_link), self.assertRaises(FileExistsError):
            host.install("chromium")
        self.assertEqual(self.target.read_text(), "created elsewhere")
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])
        self.output.assert_not_called()

    def test_failed_flush_does_not_publish_partial_registration(self):
        self.manifest.write_bytes((host.HERE / "extension.json").read_bytes())
        with patch.object(os, "fsync", side_effect=OSError("disk full")), self.assertRaises(OSError):
            host.install("chromium")
        self.assertEqual(list(self.target.parent.iterdir()), [])
        self.output.assert_not_called()
