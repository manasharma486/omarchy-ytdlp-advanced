"""Protect existing local files when opening scheduler and queue state."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import extras
import jobs
import local_state


class PrivateState(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=str(self.base)))
        self.target = self.base / "unrelated"
        self.target.write_text("untouched")
        self.target.chmod(0o640)
        self.root = self.base / "madn.ytdlp"

    def test_state_directory_link_is_not_chmodded(self):
        other = self.base / "other"
        other.mkdir()
        other.chmod(0o750)
        self.root.symlink_to(other, target_is_directory=True)
        for fn in (extras.state, lambda: jobs.dispatch("stats")):
            with self.assertRaises((OSError, ValueError)):
                fn()
        self.assertEqual(other.stat().st_mode & 0o777, 0o750)
        self.assertFalse(list(other.iterdir()))

    def test_linked_database_and_locks_refused(self):
        self.root.mkdir(mode=0o700)
        for name in ("jobs.db", "worker.lock", "automation.lock", "automation.json"):
            for link in ("hardlink_to", "symlink_to"):
                path = self.root / name
                getattr(path, link)(self.target)
                with self.subTest(name=name, link=link), self.assertRaises((OSError, ValueError)):
                    if name.startswith("automation"):
                        with extras.store():
                            pass
                    else:
                        jobs.dispatch("stats")
                self.assertEqual(self.target.stat().st_mode & 0o777, 0o640)
                self.assertEqual(self.target.read_text(), "untouched")
                path.unlink()

    def test_state_size_and_lock_contention(self):
        with extras.store() as records:
            records["presets"]["one"] = {}
        path = self.root / "automation.json"
        before = path.read_bytes()
        with patch.object(extras, "MAX_STATE_BYTES", len(before)), self.assertRaises(ValueError):
            with extras.store() as records:
                records["presets"]["two"] = {}
        self.assertEqual(path.read_bytes(), before)
        with extras.store(), local_state.private_file(self.root / "automation.lock") as lock:
            with self.assertRaisesRegex(ValueError, "busy"):
                local_state.lock_with_timeout(lock, seconds=0)
