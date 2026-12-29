"""File safety and concurrency checks for the managed engine registry."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import engine


class EngineFiles(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=str(self.home)))
        self.root = engine._root()
        self.root.mkdir(mode=0o700, parents=True)
        self.settings = self.root / "channels.json"
        self.lock = self.root / "lock"

    def test_reject_links_without_modifying_target(self):
        victim = self.home / "victim"
        victim.write_text("{}")
        victim.chmod(0o644)
        for path in (self.settings, self.lock):
            for link in (os.symlink, os.link):
                with self.subTest(name=path.name, link=link):
                    link(victim, path)
                    with self.assertRaises((ValueError, OSError)):
                        engine.auto("nightly", False)
                    self.assertEqual(victim.stat().st_mode & 0o777, 0o644)
                    self.assertEqual(victim.read_text(), "{}")
                    self.assertTrue(path.samefile(victim))
                    path.unlink()
            self.lock.unlink(missing_ok=True)

    def test_fifo_guard_finishes_without_a_peer(self):
        for path in (self.settings, self.lock):
            with self.subTest(name=path.name):
                os.mkfifo(path)
                result = subprocess.run(
                    [sys.executable, engine.__file__, "auto", "nightly", "off"],
                    capture_output=True, timeout=3)
                self.assertEqual(result.returncode, 1, result)
                self.assertTrue(path.is_fifo())
                path.unlink()
            self.lock.unlink(missing_ok=True)

    def test_directory_symlink_rejected_and_pinned_during_publish(self):
        old = self.home / "original"
        other = self.home / "other"
        other.mkdir()
        with engine._edit() as state:
            state["stable"] = {"auto": False}
            self.root.rename(old)
            self.root.symlink_to(other, target_is_directory=True)
        self.assertTrue((old / "channels.json").exists())
        with self.assertRaises(OSError):
            engine.auto("nightly", False)
        with self.assertRaises(OSError):
            engine._state()
        self.assertEqual(list(other.iterdir()), [])

    def test_bounded_settings_read_and_write(self):
        self.settings.write_text("{}" + " " * engine.MAX_SETTINGS)
        with self.assertRaisesRegex(ValueError, "too large"):
            engine._state()
        self.settings.write_text("{}")
        with self.assertRaisesRegex(ValueError, "too large"):
            with engine._edit() as state:
                state["custom"] = {"path": "a" * engine.MAX_SETTINGS}
        self.assertEqual(self.settings.read_text(), "{}")

    def test_lock_contention_is_bounded(self):
        with self.lock.open("wb") as holder, patch.object(engine, "LOCK_TIMEOUT", 0.01):
            fcntl.flock(holder, fcntl.LOCK_EX)
            with self.assertRaisesRegex(TimeoutError, "busy"):
                engine.auto("nightly", False)
        self.assertFalse(self.settings.exists())
        engine.auto("nightly", False)
        self.assertFalse(engine._state()["nightly"]["auto"])
        self.assertEqual(self.settings.stat().st_mode & 0o777, 0o600)
