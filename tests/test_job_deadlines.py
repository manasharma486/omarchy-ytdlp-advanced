"""Offline tests for downloader deadlines and worker slot reclamation."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import jobs


class Deadlines(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = jobs._connect(self.root)
        self.addCleanup(self.db.close)
        env = patch.dict(os.environ, HOME=tmp.name, PATH=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.exe = self.root / "yt-dlp"
        self.script("time.sleep(8)")
        resolve = patch("engine.resolve", return_value=str(self.exe))
        resolve.start()
        self.addCleanup(resolve.stop)

    def script(self, body):
        self.exe.write_text(f"#!{sys.executable}\nimport time, sys, os\nfrom pathlib import Path\n" + body)
        self.exe.chmod(0o700)

    def add(self, name="one", **options):
        with self.db:
            return jobs._command(self.db, "add", url=f"https://example.invalid/{name}",
                                 options={"dest": str(self.root), **options})

    def child(self, **options):
        child = jobs.Download(self.add(**options))
        self.addCleanup(child.release)
        self.addCleanup(jobs._stop, child)
        return child

    def test_initialization_and_nonrecoverable_downloads_have_idle_limits(self):
        for options in ({}, {"auto_recover": True}, {"playlist": True}, {"mode": "subtitles"}):
            with self.subTest(options=options):
                child = self.child(**options)
                child.last_change -= child.start_limit + 1
                with self.assertRaisesRegex(ValueError, "stalled while starting"):
                    child.watchdog()
                if not child.recoverable:
                    child._line('MADN_TITLE:"Title"')
                    child.last_change -= jobs.IDLE_SECONDS + child.sleep_max + 1
                    child._line('MADN_TITLE:"Title"')
                    with self.assertRaisesRegex(ValueError, "stalled while downloading"):
                        child.watchdog()

    def test_processing_progress_renews_idle_budget_but_duplicate_markers_do_not(self):
        child = self.child(auto_recover=True)
        child.last_change -= jobs.LONG_IDLE_SECONDS + 10
        child._line("MADN_PROCESSING:")
        child.watchdog()
        child.last_change -= jobs.LONG_IDLE_SECONDS + 10
        child.sampled -= 5
        child.writes = 123
        with patch("jobs._writes", return_value=456) as activity:
            child.watchdog()
            activity.assert_called_once_with(child.proc.pid, True)
        child.last_change -= jobs.LONG_IDLE_SECONDS + 10
        child._line("MADN_PROCESSING:")
        with self.assertRaisesRegex(ValueError, "stalled while processing"):
            child.watchdog()

    def test_recording_wait_duration_and_hard_cap(self):
        child = self.child(live=True, wait_for_video=7200, duration=14 * 86400)
        with patch("jobs.time.monotonic", return_value=child.launched + 7201):
            child.watchdog()
        with patch("jobs.time.monotonic", return_value=child.launched + child.start_limit):
            with self.assertRaisesRegex(ValueError, "did not start"):
                child.watchdog()
        with patch("jobs.time.monotonic", return_value=child.launched + 14 * 86400):
            child._line('MADN_PROGRESS:["99%", "", "", 9999, 1]')
            child.watchdog()
        with patch("jobs.time.monotonic", return_value=child.deadline):
            child._line('MADN_PROGRESS:["99%", "", "", 10000, 1]')
            with self.assertRaisesRegex(ValueError, "maximum runtime"):
                child.watchdog()

    def test_noisy_stdout_cannot_bypass_deadline(self):
        child = self.child()
        child.deadline = 0
        with patch.object(child.proc, "stdout") as stdout:
            stdout.read.return_value = b"noise\n"
            with self.assertRaisesRegex(ValueError, "maximum runtime"):
                child.tick(False)

    def test_worker_reaps_hung_group_and_starts_next_job(self):
        self.script("""
if sys.argv[-1].endswith('/one'):
    helper = os.fork()
    if helper:
        Path.home().joinpath('group').write_text(f'{os.getpid()} {helper}')
    time.sleep(5)
else:
    print('MADN_TITLE:"next"')
""")
        with self.db:
            jobs._command(self.db, "settings", options={"concurrency": 1})
        stalled = self.add()
        queued = self.add("two")
        with (patch.object(jobs, "IDLE_SECONDS", .6), patch.object(jobs, "_identity", return_value=None),
              (self.root / "lock").open("w") as lock):
            jobs._worker(self.db, lock)
        rows = {row["id"]: row for row in jobs._command(self.db, "list")}
        self.assertEqual(rows[stalled["id"]]["status"], "failed")
        self.assertIn("stalled while starting", rows[stalled["id"]]["error"])
        self.assertEqual(rows[queued["id"]]["status"], "completed")
        leader, helper = (self.root / "group").read_text().split()
        self.assertFalse(Path(f"/proc/{leader}").exists())
        try:
            state = Path(f"/proc/{helper}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except FileNotFoundError:
            return
        self.assertEqual(state, "Z")  # Already killed, awaiting reaping by init.
