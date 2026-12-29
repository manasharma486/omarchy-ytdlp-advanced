"""Exercise restart at the handoff from launcher setup to the durable queue."""
from contextlib import closing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import jobs


# Exit between SQLite UPDATE and COMMIT, after the launcher reported its folder.
# This deliberately bypasses normal worker exception handling and cleanup.
CRASH = """
import os
from pathlib import Path
import jobs

save = jobs._save
def interrupted(db, job):
    save(db, job)
    if job.get("scratch_identity", {}).get("native"):
        assert db.in_transaction
        home = Path.home()
        directory, = (home / "downloads").iterdir()
        (home / "attempt").write_text(str(directory))
        os._exit(77)
jobs._save = interrupted
"""

FAKE = """
import json, sqlite3, sys
from pathlib import Path
home = Path.home()
folder = Path(next(a[5:] for a in sys.argv if a.startswith("temp:")))
with (home / "calls").open("a") as log:
    print(folder, file=log)
# An independent reader must already see ownership before the first write.
db = sqlite3.connect(home / "madn.ytdlp" / "jobs.db")
job = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
info = folder.stat()
identity = job["scratch_identity"]["native"]
assert identity["key"] == [info.st_dev, info.st_ino]
assert (folder / (".owner-" + identity["token"])).is_file()
if (home / "fail-once").exists():
    (home / "fail-once").unlink()
    (folder / "saved.part").write_text("resume me")
    sys.exit(1)
print("MADN_PATH:" + json.dumps(str(home / "done.mp4")))
"""


class RecoveryHandoff(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = str(self.home)
        self.enterContext(patch.dict(os.environ, {"HOME": root, "PATH": root,
                                                  "XDG_STATE_HOME": root}, clear=True))
        fake = self.home / "yt-dlp"
        fake.write_text(f"#!{sys.executable}\n" + FAKE)
        fake.chmod(0o700)
        self.db = self.enterContext(closing(jobs._connect(self.home / "madn.ytdlp")))
        with self.db:
            job = jobs._command(self.db, "add", url="https://example.invalid/test",
                                options={"dest": str(self.home / "downloads"), "auto_recover": True})
        self.key = job["id"]

    def worker(self, preamble="", expected=0):
        script = "import jobs\n" + preamble + '\njobs.dispatch("worker")'
        result = subprocess.run([sys.executable, "-c", script], cwd=Path(jobs.__file__).parent,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, expected, result.stderr)
        return jobs._get(self.db, self.key)

    def retry(self):
        with self.db:
            jobs._command(self.db, "retry", job_id=self.key)
        return self.worker()

    def test_uncommitted_directory_cannot_block_retry_or_be_adopted(self):
        interrupted = self.worker(CRASH, expected=77)
        self.assertFalse(interrupted.get("scratch_identity", {}).get("native"))
        self.assertEqual(self.worker()["status"], "failed")
        self.assertFalse((self.home / "calls").exists(), "downloader started before setup committed")

        # Even a private, same-owner directory at the interrupted path is untrusted.
        abandoned = Path((self.home / "attempt").read_text())
        abandoned.mkdir(mode=0o700, exist_ok=True)
        unrelated = abandoned / "unrelated.part"
        unrelated.write_text("preserve me")
        completed = self.retry()
        self.assertEqual(completed["status"], "completed", completed.get("error"))
        actual, = (self.home / "calls").read_text().splitlines()
        self.assertNotEqual(Path(actual), abandoned)
        self.assertEqual(unrelated.read_text(), "preserve me")

    def test_committed_identity_preserves_partial_on_retry(self):
        (self.home / "fail-once").touch()
        self.assertEqual(self.worker()["status"], "failed")
        completed = self.retry()
        self.assertEqual(completed["status"], "completed", completed.get("error"))
        first, second = (self.home / "calls").read_text().splitlines()
        self.assertEqual(first, second)
        self.assertEqual((Path(second) / "saved.part").read_text(), "resume me")

    def test_committed_before_ack_drops_unused_folder_without_early_download(self):
        interrupted = self.worker("import os\njobs.Download.acknowledge_setup = lambda self: os._exit(77)",
                                  expected=77)
        identity = interrupted["scratch_identity"]["native"]
        folder = jobs._scratch_path(interrupted, "native", identity)
        # The launcher never heard back. Nothing was written, so it takes its folder back.
        deadline = time.monotonic() + 5
        while folder.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertFalse(folder.exists())
        self.assertEqual(self.worker()["status"], "failed")
        self.assertFalse((self.home / "calls").exists())
        self.assertEqual(self.retry()["status"], "completed")
        actual, = (self.home / "calls").read_text().splitlines()
        self.assertNotEqual(actual, str(folder))
        self.assertEqual(list((self.home / "downloads").iterdir()), [])

    def test_transient_rollback_requires_another_commit_before_exec(self):
        result = self.worker("""
import sqlite3
save = jobs._save
def rollback_once(db, job):
    save(db, job)
    if job.get("scratch_identity"):
        jobs._save = save
        raise sqlite3.OperationalError("simulated busy database")
jobs._save = rollback_once
""")
        self.assertEqual(result["status"], "completed", result.get("error"))
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 1)

    def test_missing_marker_prevents_reuse_even_with_matching_inode(self):
        (self.home / "fail-once").touch()
        failed = self.worker()
        self.assertEqual(failed["status"], "failed")
        folder = Path((self.home / "calls").read_text().strip())
        (folder / (".owner-" + failed["scratch_identity"]["native"]["token"])).unlink()
        self.assertEqual(self.retry()["status"], "completed")
        first, second = (self.home / "calls").read_text().splitlines()
        self.assertNotEqual(first, second)
        self.assertEqual((folder / "saved.part").read_text(), "resume me")

    def test_unrecorded_legacy_name_is_left_alone(self):
        legacy = self.home / "downloads" / f".madn-{self.key}-native"
        legacy.mkdir(mode=0o700, parents=True)
        (legacy / "other.part").write_text("unrelated")
        self.assertEqual(self.worker()["status"], "completed")
        self.assertNotEqual((self.home / "calls").read_text().strip(), str(legacy))
        self.assertEqual((legacy / "other.part").read_text(), "unrelated")
