"""The launcher alone at the session boundary: what the downloader inherits, and a worker that vanishes.

Real launcher processes around a stand-in downloader. No network, no user state.
"""
from contextlib import closing
import errno
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

import jobs


def hexes():
    return uuid.uuid4().hex


FAKE = """
import json, os, signal, sys, time
from pathlib import Path
home = Path.home()
open_files = {}
for name in os.listdir("/proc/self/fd"):
    try:
        target = os.readlink("/proc/self/fd/" + name)
    except OSError:
        continue
    if not target.startswith("/proc/"):  # The listing itself.
        open_files[name] = target
report = dict(pid=os.getpid(), files=open_files, argv=sys.argv[1:], stdin=sys.stdin.read(),
              default=signal.getsignal(signal.SIGTERM) == signal.SIG_DFL,
              blocked=sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, [])))
with (home / "calls").open("a") as log:
    print(json.dumps(report), file=log)
if (home / "stay").exists():
    signal.alarm(8)
    time.sleep(8)
print("MADN_PATH:" + json.dumps(str(home / "done.mp4")))
"""


class Launcher(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(root)
        self.enterContext(patch.dict(os.environ, HOME=root, PATH=root, XDG_STATE_HOME=root))
        self.dest = self.home / "dest"
        self.dest.mkdir()
        self.script = self.home / "jobs.py"
        shutil.copyfile(jobs.__file__, self.script)
        self.enterContext(patch.object(jobs, "__file__", str(self.script)))
        (self.home / "download.py").write_text('def build_args(url, options): return ["--", url]\n')
        (self.home / "engine.py").write_text(
            'from pathlib import Path\ndef resolve(channel):\n    return str(Path.home() / "fake")\n')
        fake = self.home / "fake"
        fake.write_text(f"#!{sys.executable}\n" + FAKE)
        fake.chmod(0o700)

    def job(self, **fields):
        return dict({"id": hexes(), "url": "https://example.invalid/a", "options": {"dest": str(self.dest)},
                     "recoverable": False, "scratch": True}, **fields)

    def interrupted(self, job):
        """A committed folder that holds partial data of an earlier attempt."""
        path, identity = jobs._prepare_scratch(job, "native")
        job["scratch_identity"] = {"native": identity}
        (path / "clip.part").write_text("resume me")
        return path, identity

    def launch(self, job):
        """Start the launcher as the worker does. Returns the process and the worker's end of the gate."""
        reader, writer = os.pipe()
        try:
            process = jobs._helper("--launch", dict(job, ack_fd=reader), subprocess.PIPE, pass_fds=(reader,))
        except BaseException:
            os.close(writer)
            raise
        finally:
            os.close(reader)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(self.kill, process)
        return process, writer

    @staticmethod
    def kill(process):
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)

    def setup_record(self, process):
        """The launcher's first line. It waits for the commit after this."""
        key, _, raw = process.stdout.readline().decode().partition(":")
        self.assertEqual(key, "MADN_SETUP")
        return json.loads(raw)

    def folder(self, job, identity):
        return jobs._scratch_path(job, "native", identity)

    def hidden(self):
        return sorted(p.name for p in self.dest.iterdir() if p.name.startswith(".madn-"))

    def calls(self):
        file = self.home / "calls"
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def test_downloader_inherits_nothing_of_the_private_request_or_the_gate(self):
        job = self.job(options={"dest": str(self.dest), "cookies": "secret-session-value"})
        process, writer = self.launch(job)
        identity = self.setup_record(process)["identity"]
        folder = self.folder(job, identity)
        self.assertEqual(os.listdir(folder), [".owner-" + identity["token"]])
        self.assertEqual(self.calls(), [])  # Held until the worker has recorded the folder.
        os.write(writer, b"1")
        os.close(writer)
        output, _ = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0, output)
        report, = self.calls()
        # The same process, so the worker's recorded PID is the downloader's.
        self.assertEqual(report["pid"], process.pid)
        self.assertEqual(report["stdin"], "")
        self.assertEqual(sorted(report["files"]), ["0", "1", "2"], report["files"])
        self.assertEqual(report["files"]["0"], "/dev/null")
        self.assertNotIn("madn-job", json.dumps(report["files"]))
        # A stop must still end the downloader: nothing of the setup handler survives.
        self.assertTrue(report["default"])
        self.assertNotIn(int(signal.SIGTERM), report["blocked"])
        self.assertEqual(report["argv"][-2:], ["--", job["url"]])
        at = report["argv"].index("--paths")
        self.assertEqual(report["argv"][at + 1], "temp:" + str(folder))
        self.assertEqual(sum(a.startswith("temp:") for a in report["argv"]), 1)
        self.assertNotIn("secret-session-value", " ".join(report["argv"]))

    def test_worker_gone_before_the_setup_report_leaves_no_folder_and_no_download(self):
        process, writer = self.launch(self.job())
        process.stdout.close()  # Nobody is left to read the report or record the folder.
        self.assertNotEqual(process.wait(timeout=10), 0)
        os.close(writer)
        self.assertEqual(self.hidden(), [])
        self.assertEqual(self.calls(), [])

    def test_worker_gone_before_the_commit_keeps_partial_data_and_drops_only_a_new_folder(self):
        for reused in (False, True):
            with self.subTest(reused=reused):
                job = self.job(recoverable=True)
                if reused:
                    earlier, recorded = self.interrupted(job)
                process, writer = self.launch(job)
                identity = self.setup_record(process)["identity"]
                folder = self.folder(job, identity)
                self.assertTrue(folder.is_dir())
                if reused:
                    self.assertEqual((folder, identity), (earlier, recorded))
                os.close(writer)  # The worker died: its end closes without the agreed byte.
                output, _ = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 1)
                self.assertIn(b"not committed", output)
                self.assertEqual(self.calls(), [])
                if reused:
                    self.assertEqual((folder / "clip.part").read_text(), "resume me")
                    # Still its own folder for the next retry.
                    self.assertEqual(jobs._prepare_scratch(job, "native"), (folder, identity))
                    shutil.rmtree(folder)
                self.assertEqual(self.hidden(), [])

    def test_stop_while_waiting_for_the_commit_keeps_partial_data_and_drops_only_a_new_folder(self):
        for reused in (False, True):
            with self.subTest(reused=reused):
                job = self.job()
                if reused:
                    self.interrupted(job)
                process, writer = self.launch(job)
                identity = self.setup_record(process)["identity"]
                folder = self.folder(job, identity)
                self.assertTrue(folder.is_dir())
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=10)
                os.close(writer)
                self.assertEqual(process.returncode, 143)  # Its own orderly exit, not a kill.
                self.assertEqual(self.calls(), [])
                if reused:
                    self.assertEqual(sorted(os.listdir(folder)), sorted(["clip.part", ".owner-" + identity["token"]]))
                    shutil.rmtree(folder)
                self.assertEqual(self.hidden(), [])

    def test_late_commit_after_a_stop_starts_no_download(self):
        job = self.job()
        process, writer = self.launch(job)
        self.setup_record(process)
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
        # The worker's acknowledgement can cross a stop. Nobody is left to act on it.
        with self.assertRaises(BrokenPipeError):
            os.write(writer, b"1")
        os.close(writer)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.hidden(), [])

    def test_folder_of_the_other_downloader_is_never_handed_to_this_one(self):
        job = self.job(recoverable=True)
        other, recorded = jobs._prepare_scratch(job, "aria2")
        job["scratch_identity"] = {"aria2": recorded}
        (other / "clip.mp4.aria2").write_text("sparse ranges")
        process, writer = self.launch(job)
        identity = self.setup_record(process)["identity"]
        # Never append a native stream to ranges another downloader left out of order.
        self.assertNotEqual(identity["suffix"], recorded["suffix"])
        folder = self.folder(job, identity)
        os.write(writer, b"1")
        os.close(writer)
        process.communicate(timeout=10)
        report, = self.calls()
        self.assertIn("temp:" + str(folder), report["argv"])
        self.assertEqual((other / "clip.mp4.aria2").read_text(), "sparse ranges")


class Interrupted(unittest.TestCase):
    """Setup of one folder broken off after the folder exists, and names that became links."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = str(self.home)
        self.enterContext(patch.dict(os.environ, HOME=root, PATH=root, XDG_STATE_HOME=root))
        self.dest = self.home / "dest"
        self.dest.mkdir()

    def job(self):
        return {"id": hexes(), "options": {"dest": str(self.dest)}}

    def test_setup_that_fails_after_making_the_folder_takes_it_back(self):
        def no_room(path, flags, mode=0o777, *, dir_fd=None):
            if str(path).startswith(".owner-"):
                raise OSError(errno.ENOSPC, "No space left on device")
            return opened(path, flags, mode, dir_fd=dir_fd)

        opened = os.open
        before = sorted(os.listdir("/proc/self/fd"))
        # A filesystem that reports other owners or modes, a full disk, and a stop in the middle.
        for failure, change in ((ValueError, patch.object(jobs, "_owns_scratch", return_value=False)),
                                (OSError, patch.object(jobs.os, "open", no_room)),
                                (SystemExit, patch.object(jobs, "_owns_scratch", side_effect=SystemExit(143)))):
            with self.subTest(failure=failure.__name__):
                made = []
                with change, self.assertRaises(failure):
                    jobs._prepare_scratch(self.job(), "native", made)
                (path, identity), = made
                self.assertEqual(os.listdir(self.dest), [])
                jobs._drop_unused_scratch(path, identity)  # The launcher repeats it on its way out.
        self.assertEqual(sorted(os.listdir("/proc/self/fd")), before)

    def test_recorded_name_turned_into_a_link_to_its_own_folder_is_not_followed(self):
        job = self.job()
        path, identity = jobs._prepare_scratch(job, "native")
        job["scratch_identity"] = {"native": identity}
        (path / "clip.part").write_text("partial")
        moved = self.home / "moved"
        path.rename(moved)
        # Same inode and marker behind the name: only the name itself gives it away.
        path.symlink_to(moved, target_is_directory=True)
        again, fresh = jobs._prepare_scratch(job, "native")
        self.assertNotEqual(again, path)
        jobs._clear_scratch(job, "native")
        jobs._drop_unused_scratch(path, identity)
        request = dict(job, group="native", path="", status="stopped")
        process = jobs._helper("--cleanup", request, subprocess.PIPE)
        process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0)
        self.assertTrue(path.is_symlink())
        self.assertEqual(sorted(os.listdir(moved)), sorted(["clip.part", ".owner-" + identity["token"]]))


LIVE = """
import os, signal, time
from pathlib import Path
signal.signal(signal.SIGTERM, signal.SIG_IGN)  # A downloader that is slow to stop.
(Path.home() / "recording").write_text(str(os.getpid()))
signal.alarm(8)
time.sleep(8)
"""


class WorkerFailure(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(root)
        self.enterContext(patch.dict(os.environ, HOME=root, PATH=root, XDG_STATE_HOME=root))
        self.db = self.enterContext(closing(jobs._connect(self.home)))
        self.script = self.home / "jobs.py"
        shutil.copyfile(jobs.__file__, self.script)
        self.enterContext(patch.object(jobs, "__file__", str(self.script)))
        (self.home / "download.py").write_text('def build_args(url, options): return ["--", url]\n')
        (self.home / "engine.py").write_text(
            'from pathlib import Path\ndef resolve(channel):\n    return str(Path.home() / "fake")\n')
        fake = self.home / "fake"
        fake.write_text(f"#!{sys.executable}\n" + LIVE)
        fake.chmod(0o700)

    def test_unexpected_worker_error_leaves_no_unsupervised_download_or_folder(self):
        dest = self.home / "dest"
        with self.db:
            live = jobs._command(self.db, "add", url="https://example.invalid/live",
                                 options={"dest": str(dest), "live": True})["id"]
            plain = jobs._command(self.db, "add", url="https://example.invalid/plain",
                                  options={"dest": str(dest)})["id"]
        save = jobs._save
        recording = self.home / "recording"

        def broken(db, job):
            save(db, job)
            if job["id"] == plain and job["status"] == "running":
                # The recording has no commit gate and is writing by now. The other
                # launcher has made its folder and waits for a commit that never comes.
                deadline = time.monotonic() + 5
                while not (recording.exists() and recording.stat().st_size and list(dest.glob(".madn-*"))):
                    self.assertLess(time.monotonic(), deadline, "launchers never got that far")
                    time.sleep(.02)
                raise RuntimeError("unexpected failure while scheduling")

        with patch.object(jobs, "_save", broken), self.assertRaisesRegex(RuntimeError, "unexpected failure"), \
                closing(jobs._connect(self.home)) as db, (self.home / "worker.lock").open("w") as lock:
            jobs._worker(db, lock)
        # Neither start was saved: both rows are queued again for the next worker.
        self.assertEqual([jobs._get(self.db, key)["status"] for key in (live, plain)], ["queued", "queued"])
        self.assertFalse(Path("/proc", recording.read_text()).exists(), "recording runs on without a worker")
        self.assertEqual(list(dest.glob(".madn-*")), [])


if __name__ == "__main__":
    unittest.main()
