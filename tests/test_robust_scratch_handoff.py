"""Launch hand-off of private transfer folders: stops, rollbacks and swaps between setup and download.

Real launcher, worker and cleanup processes around a stand-in downloader. No network, no user state.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

import jobs


def hexes():
    return uuid.uuid4().hex


BLOCK = """
    if (Path.home() / "hold").exists():
        signal.alarm(8)
        (Path.home() / "blocked").write_text(str(os.getpid()))
        with (Path.home() / "pipe").open("rb") as stream:
            stream.read()
        signal.alarm(0)
"""

FAKE = """
import json, sys
from pathlib import Path
home = Path.home()
temp = [a[5:] for a in sys.argv if a.startswith("temp:")]
with (home / "calls").open("a") as log:
    print(temp[0] if temp else "", file=log)
if (home / "fail-once").exists():
    (home / "fail-once").unlink()
    folder = Path(temp[0])
    (folder / "Channel" / "empty").mkdir(parents=True)
    (folder / "Channel" / "saved.part").write_text("resume me")
    print("ERROR: connection lost")
    sys.exit(1)
print("MADN_PATH:" + json.dumps(str(home / "done.mp4")))
"""


class Handoff(unittest.TestCase):
    """Real launcher, worker and cleanup processes around a stand-in downloader."""

    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(root)
        self.enterContext(patch.dict(os.environ, HOME=root, PATH=root, XDG_STATE_HOME=root))
        self.dest = self.home / "dest"
        self.db = self.enterContext(closing(jobs._connect(self.home)))
        self.db.execute("PRAGMA busy_timeout=300")
        self.script = self.home / "jobs.py"
        shutil.copyfile(jobs.__file__, self.script)
        self.enterContext(patch.object(jobs, "__file__", str(self.script)))
        os.mkfifo(self.home / "pipe")
        (self.home / "download.py").write_text('def build_args(url, options): return ["--", url]\n')
        (self.home / "engine.py").write_text(
            "import os, signal\nfrom pathlib import Path\ndef resolve(channel):" + BLOCK
            + '    return str(Path.home() / "fake")\n')
        fake = self.home / "fake"
        fake.write_text(f"#!{sys.executable}\n" + FAKE)
        fake.chmod(0o700)

    def edit_script(self, old, new):
        text = self.script.read_text()
        self.assertEqual(text.count(old), 1, old)
        self.script.write_text(text.replace(old, new))

    def add(self, **options):
        with self.db:
            return jobs._command(self.db, "add", url="https://example.invalid/a",
                                 options={"dest": str(self.dest), **options})["id"]

    def command(self, name, key):
        with self.db:
            return jobs._command(self.db, name, job_id=key)

    def row(self, key):
        return jobs._command(self.db, "get", job_id=key)

    def worker(self):
        with closing(jobs._connect(self.home)) as db, (self.home / "worker.lock").open("w") as lock:
            jobs._worker(db, lock)

    def hidden(self):
        return sorted(p for p in self.dest.glob(".madn-*")) if self.dest.exists() else []

    def calls(self):
        file = self.home / "calls"
        return file.read_text().splitlines() if file.exists() else []

    def wait(self, condition, message, seconds=5):
        deadline = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), deadline, message)
            time.sleep(.02)

    def blocked(self):
        file = self.home / "blocked"
        return file.exists() and file.stat().st_size > 0

    def folder(self, key, group="native"):
        row = self.row(key)
        return jobs._scratch_path(row, group, row["scratch_identity"][group])

    def interrupted(self, **options):
        """A download that failed after writing partial data into its committed folder."""
        (self.home / "fail-once").touch()
        key = self.add(**options)
        self.worker()
        self.assertEqual(self.row(key)["status"], "failed")
        folder = self.folder(key)
        self.assertEqual(self.calls(), [str(folder)])
        return key, folder

    def test_failed_download_keeps_its_partial_data_and_loses_only_empty_subfolders(self):
        key, folder = self.interrupted()
        self.wait(lambda: not (folder / "Channel" / "empty").exists(), "empty subfolder stays")
        self.assertEqual((folder / "Channel" / "saved.part").read_text(), "resume me")
        self.assertEqual(self.hidden(), [folder])
        self.assertEqual(self.row(key)["error"], "connection lost")

    def test_stop_after_the_commit_takes_back_an_unused_folder(self):
        (self.home / "hold").touch()
        key = self.add(auto_recover=True)
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.worker)
            self.wait(self.blocked, "launcher never reached the downloader lookup")
            folder = self.folder(key)  # Recorded before the launcher went on.
            self.assertTrue(folder.is_dir())
            self.command("cancel", key)
            future.result(timeout=5)
        self.wait(lambda: not self.hidden(), "unused folder stays behind")
        self.assertEqual(self.row(key)["status"], "cancelled")
        self.assertEqual(self.calls(), [])
        # The record still names the folder that is gone. A retry simply makes another.
        (self.home / "hold").unlink()
        self.command("retry", key)
        self.worker()
        self.assertEqual(self.row(key)["status"], "completed", self.row(key)["error"])
        actual, = self.calls()
        self.assertNotEqual(actual, str(folder))
        self.wait(lambda: not self.hidden(), "completed folder stays behind")

    def test_stop_during_a_retry_keeps_the_partial_data_of_the_earlier_attempt(self):
        for command in ("cancel", "pause"):
            with self.subTest(command=command):
                key, folder = self.interrupted(auto_recover=True)
                (self.home / "hold").touch()
                self.command("retry", key)
                with ThreadPoolExecutor(1) as pool:
                    future = pool.submit(self.worker)
                    self.wait(self.blocked, "launcher never reached the downloader lookup")
                    self.command(command, key)
                    future.result(timeout=5)
                time.sleep(.3)  # The detached tidy has had its chance.
                self.assertEqual((folder / "Channel" / "saved.part").read_text(), "resume me")
                self.assertEqual(self.calls(), [str(folder)])  # The stopped attempt never downloaded.
                self.assertEqual(self.folder(key), folder)
                (self.home / "hold").unlink()
                (self.home / "blocked").unlink()
                if command == "cancel":  # A retry of a failed job in its folder is covered elsewhere.
                    shutil.rmtree(folder)
                    (self.home / "calls").unlink()
                    continue
                self.command("resume", key)
                self.worker()
                self.assertEqual(self.row(key)["status"], "completed", self.row(key)["error"])
                self.assertEqual(self.calls(), [str(folder), str(folder)])
                self.assertEqual((folder / "Channel" / "saved.part").read_text(), "resume me")
                self.assertEqual(self.hidden(), [folder])
                (self.home / "calls").unlink()
                shutil.rmtree(folder)

    def test_stop_before_the_setup_report_takes_back_the_unrecorded_folder(self):
        self.edit_script('                args[-2:-2] = ["--paths", "temp:" + str(scratch)]\n',
                         '                args[-2:-2] = ["--paths", "temp:" + str(scratch)]\n'
                         '                (Path.home() / "made").write_text(str(scratch))\n'
                         '                time.sleep(8)\n')
        key = self.add()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.worker)
            self.wait((self.home / "made").exists, "launcher never made its folder")
            self.wait(lambda: (self.home / "made").stat().st_size, "launcher never made its folder")
            folder = Path((self.home / "made").read_text())
            self.assertTrue(folder.is_dir())
            self.assertNotIn("scratch_identity", self.row(key))
            self.command("cancel", key)
            future.result(timeout=5)
        self.wait(lambda: not self.hidden(), "unrecorded folder stays behind")
        self.assertNotIn("scratch_identity", self.row(key))
        self.assertEqual(self.calls(), [])

    def test_folder_swapped_between_commit_and_start_is_refused_and_left_alone(self):
        (self.home / "hold").touch()
        key = self.add()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.worker)
            self.wait(self.blocked, "launcher never reached the downloader lookup")
            folder = self.folder(key)
            marker, = os.listdir(folder)
            moved = self.home / "moved"
            folder.rename(moved)
            folder.mkdir(mode=0o700)
            (folder / marker).touch(mode=0o600)
            (folder / "theirs.part").write_text("unrelated")
            with (self.home / "pipe").open("wb"):
                pass
            future.result(timeout=5)
        row = self.row(key)
        self.assertEqual(row["status"], "failed")
        self.assertIn("Invalid transfer folder", row["error"])
        self.assertEqual(self.calls(), [])
        time.sleep(.2)  # Neither the launcher's exit nor the tidy removes what it cannot verify.
        self.assertEqual(sorted(os.listdir(folder)), sorted([marker, "theirs.part"]))
        self.assertEqual(os.listdir(moved), [marker])

    def test_setup_that_is_never_acknowledged_starts_no_download(self):
        self.edit_script("select.select([ack], [], [], 30)", "select.select([ack], [], [], .3)")
        key = self.add(auto_recover=True)
        with patch.object(jobs.Download, "acknowledge_setup", lambda self: None):
            self.worker()
        row = self.row(key)
        self.assertEqual(row["status"], "failed")
        self.assertIn("not committed", row["error"])
        self.assertEqual(self.calls(), [])
        self.wait(lambda: not self.hidden(), "unused folder stays behind")

    def test_anything_but_the_agreed_acknowledgement_starts_no_download(self):
        def wrong(child):
            if child.ack_fd is not None:
                os.write(child.ack_fd, b"0")
                os.close(child.ack_fd)
                child.ack_fd = None

        key, folder = self.interrupted()
        self.command("retry", key)
        with patch.object(jobs.Download, "acknowledge_setup", wrong):
            self.worker()
        row = self.row(key)
        self.assertEqual(row["status"], "failed")
        self.assertIn("not committed", row["error"])
        self.assertEqual(self.calls(), [str(folder)])
        time.sleep(.2)
        # The refused launch reused a folder with data. It is not this launch's to take back.
        self.assertEqual((folder / "Channel" / "saved.part").read_text(), "resume me")
        self.command("retry", key)
        self.worker()
        self.assertEqual(self.row(key)["status"], "completed", self.row(key)["error"])
        self.assertEqual(self.calls(), [str(folder), str(folder)])

    def test_rolled_back_start_leaves_no_folder_behind(self):
        save = jobs._save
        failed = []

        def full_once(db, job):
            save(db, job)
            if not failed and job.get("status") == "running" and "scratch_identity" not in job:
                failed.append(job["id"])
                # Not before the launcher has made its folder: that is what must not stay.
                self.wait(self.hidden, "launcher never made its folder")
                raise sqlite3.OperationalError("database or disk is full")

        key = self.add()
        with patch.object(jobs, "_save", full_once):
            self.worker()
        self.assertEqual(failed, [key])
        row = self.row(key)
        self.assertEqual(row["status"], "completed", row["error"])
        self.assertEqual(len(self.calls()), 1)
        self.wait(lambda: not self.hidden(), "folder of the rolled back start stays behind", 2)

    def test_damaged_identity_in_the_queue_does_not_block_the_download(self):
        good = hexes()
        for damaged in ({"native": {"suffix": "../../x", "token": good}}, ["native"]):
            with self.subTest(record=damaged):
                key = self.add(auto_recover=True)
                with self.db:
                    job = jobs._get(self.db, key)
                    job["scratch_identity"] = damaged
                    jobs._save(self.db, job)
                self.worker()
                row = self.row(key)
                self.assertEqual(row["status"], "completed", row["error"])
                self.assertEqual(set(row["scratch_identity"]), {"native"})
                self.assertEqual(self.calls()[-1], str(self.folder(key)))
                self.wait(lambda: not self.hidden(), "completed folder stays behind")

    def test_live_recording_with_a_damaged_record_fails_without_stopping_the_worker(self):
        fake = self.home / "fake"
        fake.write_text(fake.read_text().replace('print("MADN_PATH', 'sys.exit(3)\nprint("MADN_PATH'))
        broken, following = self.add(live=True), self.add(mode="subtitles")
        with self.db:
            for key in (broken, following):
                job = jobs._get(self.db, key)
                job["scratch_identity"] = ["damaged"]
                jobs._save(self.db, job)
        self.worker()  # A crash here would take every other running download with it.
        for key in (broken, following):
            self.assertEqual(self.row(key)["status"], "failed")
            self.assertIn("status 3", self.row(key)["error"])
        self.assertEqual(self.calls(), ["", ""])


if __name__ == "__main__":
    unittest.main()
