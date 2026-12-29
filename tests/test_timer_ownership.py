"""Timer operations must never change unrelated systemd user units."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import extras


class TimerOwnership(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.home / "config"
        self.root = self.config / "systemd/user"
        self.root.mkdir(parents=True, mode=0o700)
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.config),
                                     XDG_STATE_HOME=str(self.home / "state")))
        self.run_command = self.enterContext(patch("extras.subprocess.run"))
        self.run_command.return_value = subprocess.CompletedProcess([], 0, stdout="active")
        self.units = extras.unit_files()
        self.last = self.root / list(self.units)[-1]

    def test_preflight_refuses_unrelated_file_before_any_changes(self):
        self.last.write_text("existing configuration")
        for action in ("install", "remove"):
            with self.assertRaises(ValueError):
                extras.timer(action)
            self.assertEqual(list(self.root.iterdir()), [self.last])
            self.assertEqual(self.last.read_text(), "existing configuration")
        self.run_command.assert_not_called()

    def test_manual_edit_after_install_is_preserved(self):
        extras.timer("install")
        self.run_command.reset_mock()
        self.last.write_text(self.last.read_text() + "# custom change\n")
        before = {f: f.read_bytes() for f in self.root.iterdir()}
        for action in ("install", "remove"):
            with self.assertRaises(ValueError):
                extras.timer(action)
            self.assertEqual({f: f.read_bytes() for f in self.root.iterdir()}, before)
        self.run_command.assert_not_called()

    def test_relocation_and_legacy_install(self):
        for name, body in self.units.items():
            (self.root / name).write_text(body)
        extras.timer("install")
        before = {f: f.stat().st_ino for f in self.root.iterdir()}
        extras.timer("install")
        self.assertEqual(before, {f: f.stat().st_ino for f in self.root.iterdir()})
        with patch.object(extras, "ROOT", self.home / "moved"):
            extras.timer("install")
            self.assertIn("moved/extras.py", (self.root / (extras.UNIT + ".service")).read_text())
        extras.timer("remove")
        self.assertFalse(list(self.root.iterdir()))
        for call in self.run_command.call_args_list:
            self.assertEqual(call.args[0][:2], ["systemctl", "--user"])
            self.assertEqual(call.kwargs["timeout"], 20)

    def test_status_reads_share_the_folder_and_changes_do_not(self):
        import fcntl
        holder = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, holder)
        fcntl.flock(holder, fcntl.LOCK_SH)
        # A second status request made while the first is still running is answered.
        self.assertEqual(extras.timer("status"), {"active": True, "installed": False, "status": "active"})
        for action in ("install", "remove"):
            with self.assertRaises(BlockingIOError):
                extras.timer(action)
        self.assertFalse(list(self.root.iterdir()))

    def test_linked_and_special_files(self):
        other = self.home / "file"
        other.write_text(self.units[self.last.name])
        for create in (lambda: self.last.hardlink_to(other), lambda: self.last.symlink_to(other),
                       lambda: os.mkfifo(self.last)):
            create()
            with self.assertRaises(ValueError):
                extras.timer("install")
            with self.assertRaises(ValueError):
                extras.timer("remove")
            self.last.unlink()
        self.run_command.assert_not_called()
        self.assertEqual(other.read_text(), self.units[self.last.name])

    def test_linked_directory_is_rejected(self):
        self.root.rmdir()
        self.root.symlink_to(self.home, target_is_directory=True)
        for action in ("install", "remove"):
            with self.assertRaises(OSError):
                extras.timer(action)
        self.assertEqual(list(self.home.iterdir()), [self.config])
        self.run_command.assert_not_called()

    def test_competing_install_never_replaces_new_file(self):
        link = os.link

        def publish(source, target, **kwargs):
            (self.root / target).write_text("another writer")
            return link(source, target, **kwargs)

        with patch("extras.os.link", side_effect=publish), self.assertRaises(FileExistsError):
            extras.timer("install")
        self.assertEqual([f.read_text() for f in self.root.iterdir()], ["another writer"])
        self.run_command.assert_not_called()

    def test_change_during_disable(self):
        extras.timer("install")

        def change(*args, **kwargs):
            self.last.write_text("edited while disabling")
            return subprocess.CompletedProcess([], 0, stdout="active")

        self.run_command.side_effect = change
        with self.assertRaises(ValueError):
            extras.timer("remove")
        self.assertEqual(self.last.read_text(), "edited while disabling")

    def test_status_does_not_create_units(self):
        self.root.rmdir()
        self.assertFalse(extras.timer("status")["installed"])
        self.assertFalse(self.root.exists())
        self.run_command.assert_not_called()
