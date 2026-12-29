"""Real supervised launch and cleanup processes with no network or user state."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import jobs


BLOCK = """
    signal.alarm(8)
    home = Path.home()
    (home / "blocked").write_text(str(os.getpid()))
    with (home / "pipe").open("rb") as stream:
        stream.read()
"""


class LaunchSafety(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(root)
        self.enterContext(patch.dict(os.environ, HOME=root, PATH=root, XDG_STATE_HOME=root))
        self.db = self.enterContext(closing(jobs._connect(self.home)))
        self.db.execute("PRAGMA busy_timeout=300")
        self.script = self.home / "jobs.py"
        shutil.copyfile(jobs.__file__, self.script)
        self.enterContext(patch.object(jobs, "__file__", str(self.script)))
        os.mkfifo(self.home / "pipe")
        (self.home / "download.py").write_text('def build_args(url, options): return ["--", url]\n')
        (self.home / "engine.py").write_text("""
import os, signal
from pathlib import Path
def resolve(channel):
    if channel != "stable":
        return str(Path.home() / "fake")
""" + BLOCK)
        fake = self.home / "fake"
        fake.write_text(f"#!{sys.executable}\n" + """
from pathlib import Path
import sys
assert sys.stdin.read() == ""
name = sys.argv[-1].rsplit("/", 1)[-1]
(Path.home() / name).touch()
print('MADN_TITLE:"ready"')
""")
        fake.chmod(0o700)

    def add(self, name, **options):
        with self.db:
            return jobs._command(self.db, "add", url="https://example.invalid/" + name,
                                 options={"dest": str(self.home), **options})

    def worker(self):
        with closing(jobs._connect(self.home)) as db, (self.home / "worker.lock").open("w") as lock:
            jobs._worker(db, lock)

    def row(self, job):
        return jobs._command(self.db, "get", job_id=job["id"])

    def wait_for(self, name, deadline):
        path = self.home / name
        while not path.exists() or (name == "blocked" and not path.stat().st_size):
            self.assertLess(time.monotonic(), deadline, name)
            time.sleep(.02)

    def test_engine_resolution_does_not_block_other_slots_or_queue_writes(self):
        stalled = self.add("stalled", engine="stable")
        sibling = self.add("sibling")
        with patch.object(jobs, "IDLE_SECONDS", 2), ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.worker)
            deadline = time.monotonic() + 4
            self.wait_for("blocked", deadline)
            pid = (self.home / "blocked").read_text()
            # This must commit while the other connection's launcher is still hung.
            following = self.add("following")
            self.wait_for("following", deadline)
            self.assertEqual(self.row(sibling)["status"], "completed")
            self.assertEqual(self.row(stalled)["status"], "running")
            self.assertTrue(Path("/proc", pid).exists())
            future.result(timeout=5)
        self.assertFalse(Path("/proc", pid).exists())
        self.assertIn("stalled while starting", self.row(stalled)["error"])
        self.assertEqual(self.row(following)["status"], "completed")

    def test_failed_launch_frees_single_slot(self):
        with self.db:
            jobs._command(self.db, "settings", options={"concurrency": 1})
        stalled = self.add("stalled", engine="stable")
        following = self.add("following")
        with patch.object(jobs, "IDLE_SECONDS", .9):
            self.worker()
        self.assertIn("stalled while starting", self.row(stalled)["error"])
        self.assertEqual(self.row(following)["status"], "completed")
        self.assertNotIn("pid", self.row(stalled))

    def test_ordinary_download_uses_a_private_folder_or_falls_back(self):
        fake = self.home / "fake"
        fake.write_text(fake.read_text() + "(Path.home() / (name + '.args')).write_text(chr(10).join(sys.argv))\n")

        def hidden():
            return [p.name for p in self.home.iterdir() if p.name.startswith(".madn-")]

        plain = self.add("plain")
        live = self.add("live", live=True)
        self.worker()
        self.assertEqual(self.row(plain)["status"], "completed", self.row(plain)["error"])
        identity = self.row(plain)["scratch_identity"]["native"]
        folder = jobs._scratch_path(self.row(plain), "native", identity)
        self.assertIn("temp:" + str(folder), (self.home / "plain.args").read_text().splitlines())
        # A live recording keeps writing beside its target.
        self.assertNotIn("scratch_identity", self.row(live))
        self.assertNotIn("temp:", (self.home / "live.args").read_text())
        self.assertEqual(hidden(), [])  # Completion removed the empty folder.

        # A filesystem that cannot keep a folder private: only recovery insists on one.
        self.script.write_text(self.script.read_text().replace(
            "def _owns_scratch(fd, identity):", "def _owns_scratch(fd, identity):\n    return False"))
        open_, strict = self.add("open"), self.add("strict", auto_recover=True)
        self.worker()
        self.assertEqual(self.row(open_)["status"], "completed", self.row(open_)["error"])
        self.assertNotIn("scratch_identity", self.row(open_))
        self.assertNotIn("temp:", (self.home / "open.args").read_text())
        self.assertEqual(self.row(strict)["status"], "failed")
        self.assertIn("Invalid transfer folder", self.row(strict)["error"])
        self.assertFalse((self.home / "strict").exists())
        self.assertEqual(hidden(), [])

    def test_cleanup_timeout_preserves_success_and_reaps_child(self):
        self.script.write_text(self.script.read_text().replace("def _cleanup():", "def _cleanup():" + BLOCK))
        job = self.add("done", auto_recover=True)
        child = jobs.Download(job)
        self.addCleanup(child.release)
        self.addCleanup(jobs._stop, child)
        deadline = time.monotonic() + 4
        while not child.cleaning:
            self.assertFalse(child.tick(False))
            if child.setup and child.ack_fd is not None:
                with self.db:
                    jobs._save(self.db, job)
                child.acknowledge_setup()
            self.assertLess(time.monotonic(), deadline)
            time.sleep(.02)
        self.wait_for("blocked", deadline)
        self.assertLessEqual(child.deadline, time.monotonic() + 15)
        self.assertFalse(child.tick(False))
        child.deadline = 0
        self.assertTrue(child.tick(False))
        self.assertEqual(job["status"], "completed")
        self.assertIn("partial", job["message"])
        self.assertFalse(Path("/proc", str(child.proc.pid)).exists())
