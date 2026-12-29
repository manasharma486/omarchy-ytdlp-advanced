"""Exercise the real CLI and detached worker with a local, gated fake downloader."""

import concurrent.futures
import fcntl
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
URL = "https://example.invalid/"

ENGINE = '''
from pathlib import Path

def resolve(channel="system"):
    return str(Path(__file__).resolve().with_name("fake-" + channel))
'''

DOWNLOAD = '''
from pathlib import Path

def build_args(url, options):
    if not url.startswith("https://"):
        raise ValueError("Invalid URL")
    if url.endswith("/expired") and (Path.home() / "reject").exists():
        raise ValueError("Rejected during revalidation")
    return ["--ignore-config", "--", url]

def inspect_args(url, options):
    return ["--dump-single-json"] + build_args(url, options)
'''

# The release files let tests check the state at well-defined times, even
# when CLI startup and polling take longer on a busy CI runner.
FAKE = r'''
import json
import os
from pathlib import Path
import signal
import sys
import time
from urllib.parse import urlsplit

home = Path.home()
args = sys.argv[1:]
assert args[-2] == "--" and "--ignore-config" in args
name = urlsplit(args[-1]).path.strip("/")
if "--dump-single-json" in args:
    print(json.dumps({"title": "Track", "formats": [
        {"format_id": "140", "ext": "m4a", "resolution": "audio only",
         "format_note": "medium", "filesize": 12345},
    ]}))
    sys.exit()

assert {"--progress-template", "--newline", "--progress", "--no-simulate"} <= set(args)
assert "MADN_PROGRESS:" in " ".join(args)
assert os.getsid(0) == os.getpgrp() == os.getpid()

def terminate(signum, frame):
    (home / (name + ".terminated")).touch()
    sys.exit(1)

signal.signal(signal.SIGTERM, terminate)
with (home / "calls").open("a") as log:
    print(json.dumps([Path(sys.argv[0]).name, args[-1]]), file=log)
if name == "flaky" and not (home / "retry-ok").exists():
    sys.exit("ERROR: offline")
if name == "orphan":
    import fcntl

    # The helper inherits the lock, just as ffmpeg would inherit an open
    # output. A retry cannot safely start until the last writer has exited.
    writer = (home / "writer.lock").open("w")
    fcntl.flock(writer, fcntl.LOCK_EX)
    if os.fork():
        os._exit(1)
    deadline = time.monotonic() + 15
    while home.exists() and not (home / "release-all").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    os._exit(0)
if name == "archived":
    sys.exit()
if name == "captions":
    source = home / "title.en.vtt"
    source.write_text("WEBVTT\n\n00:01.000 --> 00:02.000\nTranscript\n")
    empty = home / "title.hi.vtt"
    empty.touch()
    print("MADN_SUBS:" + json.dumps([str(source), str(empty)]))
    sys.exit()
print("MADN_TITLE:" + json.dumps('A "quoted" title'), flush=True)
print('MADN_PROGRESS:[" 42.5%","1MiB/s","00:02",1000,1048576]', flush=True)
deadline = time.monotonic() + 15
while not (home / name).exists() and not (home / "release-all").exists():
    if time.monotonic() > deadline:
        sys.exit("test gate timed out")
    time.sleep(0.02)
path = home / (name + " clip.mp4")
path.touch()
print("MADN_PATH:" + json.dumps(str(path)))
'''


class QueueCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        for filename in ("main.py", "jobs.py", "captions.py", "local_state.py"):
            shutil.copyfile(ROOT / filename, self.home / filename)
        (self.home / "engine.py").write_text(ENGINE)
        (self.home / "download.py").write_text(DOWNLOAD)
        for name in ("fake-system", "fake-nightly"):
            exe = self.home / name
            exe.write_text(f"#!{sys.executable}\n" + FAKE)
            exe.chmod(0o700)
        opener = self.home / "xdg-open"
        opener.write_text(f"#!{sys.executable}\nimport sys\n"
                          "from pathlib import Path\n"
                          "path, = sys.argv[1:]\n"
                          "(Path.home() / ('opened-' + Path(path).name)).touch()\n")
        opener.chmod(0o700)
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.home),
            "TMPDIR": str(self.home),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        for key in ("STATE_HOME", "CACHE_HOME", "DATA_HOME", "CONFIG_HOME", "RUNTIME_DIR"):
            path = self.home / key
            path.mkdir(mode=0o700)
            self.env["XDG_" + key] = str(path)
        self.addCleanup(self.release_worker)

    def release_worker(self):
        (self.home / "release-all").touch()
        lock = self.home / "STATE_HOME" / "madn.ytdlp" / "worker.lock"
        if not lock.exists():
            return
        with lock.open() as handle:
            deadline = time.monotonic() + 8
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        self.fail("detached worker did not shut down")
                    time.sleep(0.05)

    def cli(self, *args, error=False):
        proc = subprocess.run(
            [sys.executable, "main.py", *args], env=self.env, cwd=self.home,
            capture_output=True, text=True, timeout=10,
        )
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(len(proc.stdout.splitlines()), 1, (args, proc.stderr, proc.stdout))
        result = json.loads(proc.stdout)
        if error:
            self.assertNotEqual(proc.returncode, 0, (args, result))
            self.assertTrue(result["error"])
        else:
            self.assertEqual(proc.returncode, 0, (args, result, proc.stderr))
        return result

    def add(self, name, **options):
        return self.cli("add", URL + name, "--options", json.dumps(options))["id"]

    def wait_job(self, job_id, status, progress=None):
        deadline = time.monotonic() + 8
        while True:
            jobs = self.cli("list")
            job = next((j for j in jobs if j["id"] == job_id), None)
            if job and job["status"] == status and (progress is None or job["progress"] == progress):
                return job
            if time.monotonic() >= deadline:
                self.fail(f"expected {job_id} {status} at {progress}, got {jobs!r}")
            time.sleep(0.05)

    def test_progress_engine_and_history(self):
        name = "sample?x=1&y=2"
        job_id = self.add(name, engine="nightly", quality="720")
        running = self.wait_job(job_id, "running", 42.5)
        self.cli("open", job_id, error=True)
        self.assertEqual(running["options"]["quality"], "720")
        self.assertEqual(running["title"], 'A "quoted" title')
        self.assertEqual(running["speed"], "1MiB/s")
        self.assertEqual(running["eta"], "00:02")
        self.assertEqual((running["bytes"], running["speed_bps"]), (1000, 1048576))
        self.assertEqual(json.loads((self.home / "calls").read_text()), ["fake-nightly", URL + name])
        (self.home / "sample").touch()
        finished = self.wait_job(job_id, "completed")
        self.assertEqual(finished["progress"], 100)
        self.assertEqual(finished["path"], str(self.home / "sample clip.mp4"))
        self.assertEqual(self.cli("stats")["completed"], 1)
        for action, path in (("open", finished["path"]), ("folder", str(self.home))):
            self.assertEqual(self.cli(action, job_id)["path"], path)
            deadline = time.monotonic() + 3
            while not (self.home / ("opened-" + Path(path).name)).exists():
                if time.monotonic() >= deadline:
                    self.fail(f"{action} did not launch xdg-open with {path}")
                time.sleep(0.02)
        self.cli("remove", job_id)
        self.assertEqual(self.cli("list"), [])
        self.assertTrue(Path(finished["path"]).exists())

    def test_reorder_and_slot_release(self):
        self.cli("settings", "--options", '{"concurrency":1}')
        self.assertEqual(self.cli("settings")["concurrency"], 1)
        first = self.add("first")
        self.wait_job(first, "running", 42.5)
        second = self.add("second")
        third = self.add("third")
        self.cli("move", third, "up")
        self.assertEqual([j["id"] for j in self.cli("list") if j["status"] == "queued"],
                         [third, second])
        self.cli("pause", first)
        self.wait_job(first, "paused")
        self.wait_job(third, "running", 42.5)
        self.assertTrue((self.home / "first.terminated").exists())
        self.cli("remove", third, error=True)
        self.cli("pause", second)
        self.cli("cancel", third)
        self.wait_job(third, "cancelled")
        self.cli("clear")
        self.assertEqual({j["id"] for j in self.cli("list")}, {first, second})
        self.assertEqual(self.cli("stats")["paused"], 2)
        self.cli("cancel", second)
        (self.home / "first").touch()
        self.cli("resume", first)
        self.wait_job(first, "completed")
        self.assertTrue((self.home / "third.terminated").exists())
        self.assertEqual(self.cli("stats")["cancelled"], 1)

    def test_recovers_interrupted_worker_without_signalling_stale_pid(self):
        self.assertEqual(self.cli("list"), [])
        state = self.home / "STATE_HOME" / "madn.ytdlp"
        self.assertEqual(state.stat().st_mode & 0o777, 0o700)
        self.assertEqual((state / "jobs.db").stat().st_mode & 0o777, 0o600)
        # Simulate a persisted running job and a new process reusing its PID.
        sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                                   env=self.env, cwd=self.home, start_new_session=True)
        try:
            job = {"id": "stale", "status": "running", "pid": sleeper.pid, "start_ticks": "-1"}
            db = sqlite3.connect(state / "jobs.db")
            try:
                with db:
                    db.execute("INSERT INTO jobs (id, pos, data) VALUES (?, 1, ?)",
                               (job["id"], json.dumps(job)))
            finally:
                db.close()
            self.cli("worker")
            self.assertTrue(self.wait_job("stale", "failed")["error"])
            self.assertIsNone(sleeper.poll())
        finally:
            sleeper.kill()
            sleeper.wait(timeout=5)

    def test_concurrent_adds_and_limited_workers(self):
        self.cli("settings", "--options", '{"concurrency":2}')
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            ids = set(pool.map(self.add, ("one", "two", "three", "four")))
        jobs = self.cli("list")
        self.assertEqual(len(ids), 4)
        self.assertEqual({job["id"] for job in jobs}, ids)
        for job in jobs[:2]:
            self.wait_job(job["id"], "running", 42.5)
        self.assertFalse(self.cli("worker")["started"])
        stats = self.cli("stats")
        self.assertEqual((stats["total"], stats["active"], stats["queued"]), (4, 2, 2))
        (self.home / "release-all").touch()
        for job_id in ids:
            self.wait_job(job_id, "completed")
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 4)

    def test_live_slot_is_independent_of_normal_concurrency(self):
        self.cli("settings", "--options", '{"concurrency":1}')
        regular = self.add("regular")
        self.wait_job(regular, "running", 42.5)
        waiting = self.add("waiting")
        live = self.add("live", live=True, wait_for_video=60)
        second_live = self.add("second-live", live=True, wait_for_video=60)
        self.wait_job(live, "running", 42.5)
        self.wait_job(second_live, "running", 42.5)
        self.assertEqual({j["id"]: j["status"] for j in self.cli("list")}, {
            regular: "running", waiting: "queued", live: "running", second_live: "running",
        })
        (self.home / "live").touch()
        self.wait_job(live, "completed")
        self.wait_job(second_live, "running", 42.5)
        self.wait_job(waiting, "queued")
        (self.home / "regular").touch()
        self.wait_job(waiting, "running", 42.5)
        self.wait_job(second_live, "running", 42.5)

    def test_failed_downloader_does_not_leave_orphaned_writer(self):
        job_id = self.add("orphan")
        self.wait_job(job_id, "failed")
        with (self.home / "writer.lock").open() as writer:
            deadline = time.monotonic() + 2
            while True:
                try:
                    fcntl.flock(writer, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        self.fail("Downloader failed but its child still holds the output lock")
                    time.sleep(0.02)

    def test_failure_and_retry(self):
        job_id = self.add("flaky")
        self.assertIn("offline", self.wait_job(job_id, "failed")["error"])
        (self.home / "retry-ok").touch()
        (self.home / "flaky").touch()
        self.cli("retry", job_id)
        self.assertFalse(self.wait_job(job_id, "completed")["error"])
        self.assertEqual(self.cli("stats")["total"], 1)

    def test_archive_hit_and_partial_transcript(self):
        archived = self.add("archived", archive=str(self.home / "archive.txt"))
        captions = self.add("captions", mode="transcript", dest=str(self.home))
        skipped = self.wait_job(archived, "completed")
        self.assertEqual(skipped["message"], "No new items (archived or filtered)")
        self.assertFalse(skipped["path"])
        transcript = self.wait_job(captions, "completed")
        self.assertEqual(Path(transcript["path"]).read_text(), "Transcript\n")
        self.assertIn("skipped", transcript["message"])

    def test_worker_revalidates_pending_requests_and_continues(self):
        self.cli("settings", "--options", '{"concurrency":1}')
        first = self.add("first")
        self.wait_job(first, "running", 42.5)
        expired = self.add("expired")
        last = self.add("last")
        (self.home / "reject").touch()
        (self.home / "release-all").touch()
        self.assertIn("revalidation", self.wait_job(expired, "failed")["error"])
        self.wait_job(last, "completed")
        self.assertNotIn("/expired", (self.home / "calls").read_text())

    def test_reject_invalid_input(self):
        self.cli("add", URL, "--options", "{", error=True)
        self.cli("add", URL, "--options", "[]", error=True)
        self.cli("add", "file:///bad", "--options", "{}", error=True)
        self.cli("settings", "--options", '{"concurrency":0}', error=True)
        self.cli("cancel", "missing", error=True)
        self.assertEqual(self.cli("list"), [])

    def test_inspect_and_folder_completion(self):
        result = self.cli("inspect", URL + "track", "--options", "{}")
        self.assertEqual(result["title"], "Track")
        audio, = result["formats"]
        self.assertEqual((audio["format_id"], audio["ext"], audio["size"]), ("140", "m4a", 12345))
        (self.home / "My Videos").mkdir()
        (self.home / "My File").touch()
        self.assertEqual([Path(p) for p in self.cli("folders", "~/My")], [self.home / "My Videos"])
        (self.home / "-videos").mkdir()
        self.assertEqual(self.cli("folders", "--", "-v"), [str(self.home / "-videos") + "/"])
        self.assertEqual(self.cli("list"), [])

    def wait_marker(self, name):
        deadline = time.monotonic() + 8
        while not (self.home / name).exists():
            if time.monotonic() > deadline:
                self.fail(f"Missing worker marker {name}")
            time.sleep(.05)

    def test_storage_recovers_without_killing_sibling(self):
        with (self.home / "jobs.py").open("a") as module:
            module.write("""
original_save = _save
def _save(db, job):
    if job["status"] == "completed" and not (Path.home() / "recovered").exists():
        (Path.home() / "full").touch()
        raise sqlite3.OperationalError("database or disk is full")
    original_save(db, job)
""")
        first, sibling = self.add("first"), self.add("sibling")
        self.wait_job(first, "running", 42.5)
        self.wait_job(sibling, "running", 42.5)
        (self.home / "first").touch()
        self.wait_marker("full")
        (self.home / "recovered").touch()
        (self.home / "sibling").touch()
        self.wait_job(first, "completed")
        self.wait_job(sibling, "completed")
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 2)

    def test_transcript_conversion_does_not_lock_queue(self):
        module = self.home / "captions.py"
        before, marker, after = module.read_text().partition('if __name__ == "__main__":')
        self.assertTrue(marker)
        module.write_text(before + """
import time
original_finish = finish_transcripts
def finish_transcripts(*args):
    (Path.home() / "converting").touch()
    deadline = time.monotonic() + 5
    while not (Path.home() / "converted").exists():
        if time.monotonic() > deadline:
            raise ValueError("Queue was blocked during conversion")
        time.sleep(.05)
    return original_finish(*args)
""" + marker + after)
        job = self.add("captions", mode="transcript", dest=str(self.home))
        self.wait_marker("converting")
        self.assertEqual(self.cli("list")[0]["status"], "running")
        (self.home / "converted").touch()
        self.wait_job(job, "completed")

    def wait_worker_exit(self):
        lock = self.home / "STATE_HOME" / "madn.ytdlp" / "worker.lock"
        with lock.open() as handle:
            deadline = time.monotonic() + 8
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        self.fail("worker kept running after its queue was cleared")
                    time.sleep(0.05)

    def test_clear_queue_stops_live_worker_jobs_and_keeps_history(self):
        self.assertEqual(self.cli("clear-queue"), {"removed": 0})
        self.cli("settings", "--options", '{"concurrency":1}')
        done = self.add("done")
        (self.home / "done").touch()
        self.wait_job(done, "completed")
        first = self.add("first")
        self.wait_job(first, "running", 42.5)
        second, third = self.add("second"), self.add("third")
        self.cli("pause", third)
        self.assertEqual(self.cli("clear-queue"), {"removed": 3})
        # Nothing moves to history, and the worker neither resurrects nor replaces a job.
        self.assertEqual([j["id"] for j in self.cli("list")], [done])
        self.wait_marker("first.terminated")
        self.wait_worker_exit()
        self.assertEqual([(j["id"], j["status"]) for j in self.cli("list")], [(done, "completed")])
        stats = self.cli("stats")
        self.assertEqual((stats["total"], stats["cancelled"], stats["failed"]), (1, 0, 0))
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 2)
        self.assertFalse((self.home / "first clip.mp4").exists())
        for job_id in (first, second, third):
            self.cli("retry", job_id, error=True)
        self.assertEqual(self.cli("clear-queue"), {"removed": 0})
        # The queue still hands new work to a worker.
        after = self.add("after")
        self.wait_job(after, "running", 42.5)
        (self.home / "after").touch()
        self.wait_job(after, "completed")

    def test_clear_queue_with_concurrent_adds_loses_no_request(self):
        self.cli("settings", "--options", '{"concurrency":2}')
        early = [self.add(f"early{i}") for i in range(3)]
        self.wait_job(early[0], "running", 42.5)
        with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
            added = [pool.submit(self.add, f"late{i}") for i in range(6)]
            cleared = pool.submit(self.cli, "clear-queue")
            ids = {job.result() for job in added}
            removed = cleared.result()["removed"]
        remaining = {job["id"] for job in self.cli("list")}
        # Every admitted request was either removed by the clear or is still pending.
        self.assertLessEqual(remaining, ids)
        self.assertEqual(removed + len(remaining), 9)
        self.assertGreaterEqual(removed, 3)
        stats = self.cli("stats")
        self.assertEqual(stats["total"], len(remaining))
        self.assertEqual(self.cli("clear-queue"), {"removed": len(remaining)})
        self.wait_worker_exit()
        self.assertEqual(self.cli("list"), [])

    def test_take_returns_request_of_waiting_jobs_only(self):
        self.cli("settings", "--options", '{"concurrency":1}')
        running = self.add("running")
        self.wait_job(running, "running", 42.5)
        queued = self.add("queued?x=1&y=2", quality="720", mode="audio")
        paused = self.add("paused", engine="nightly")
        last = self.add("last")
        self.cli("pause", paused)
        self.assertIn("running", self.cli("take", running, error=True)["error"])
        self.cli("take", "missing", error=True)
        self.cli("take", error=True)
        taken = self.cli("take", queued)
        self.assertEqual((taken["id"], taken["url"], taken["status"]), (queued, URL + "queued?x=1&y=2", "queued"))
        self.assertEqual(taken["options"], {"quality": "720", "mode": "audio", "dest": taken["options"]["dest"]})
        self.assertNotIn("summary", taken)
        self.assertEqual(self.cli("take", paused)["options"]["engine"], "nightly")
        self.cli("take", queued, error=True)
        self.assertEqual([j["id"] for j in self.cli("list")], [running, last])
        self.assertEqual(self.cli("list", "--section", "queue")["pending"], 2)
        (self.home / "release-all").touch()
        self.wait_job(running, "completed")
        self.wait_job(last, "completed")
        self.assertIn("completed", self.cli("take", running, error=True)["error"])
        # Taken requests never ran and left no history.
        self.assertEqual(self.cli("stats")["total"], 2)
        self.assertEqual(len((self.home / "calls").read_text().splitlines()), 2)

    def test_retry_with_options_patch(self):
        job_id = self.add("flaky", quality="720")
        self.wait_job(job_id, "failed")
        for patch in ("{", "[]", '"nightly"'):
            self.cli("retry", job_id, "--options", patch, error=True)
        self.cli("retry", job_id, "--opt", '{"engine":"nightly"}', error=True)
        self.assertEqual(self.wait_job(job_id, "failed")["options"]["quality"], "720")
        (self.home / "retry-ok").touch()
        (self.home / "flaky").touch()
        retried = self.cli("retry", job_id, "--options", '{"engine":"nightly","quality":null}')
        self.assertEqual(retried["status"], "queued")
        self.assertEqual(retried["options"], {"engine": "nightly", "dest": retried["options"]["dest"]})
        finished = self.wait_job(job_id, "completed")
        self.assertEqual(finished["options"], retried["options"])
        calls = [json.loads(line) for line in (self.home / "calls").read_text().splitlines()]
        self.assertEqual(calls, [["fake-system", URL + "flaky"], ["fake-nightly", URL + "flaky"]])
        self.assertEqual(self.cli("stats")["total"], 1)

    def test_retry_patch_is_validated_before_the_job_changes(self):
        self.cli("settings", "--options", '{"concurrency":1}')
        first = self.add("first")
        self.wait_job(first, "running", 42.5)
        expired = self.add("expired")
        self.cli("retry", expired, "--options", '{"engine":"nightly"}', error=True)
        self.cli("retry", first, "--options", '{"engine":"nightly"}', error=True)
        self.cli("cancel", expired)
        (self.home / "reject").touch()
        self.assertIn("revalidation", self.cli("retry", expired, "--options", '{"engine":"nightly"}',
                                               error=True)["error"])
        stored = next(j for j in self.cli("list") if j["id"] == expired)
        self.assertEqual(stored["status"], "cancelled")
        self.assertNotIn("engine", stored["options"])
        # Without a patch a retry stays a plain state change, as before.
        self.assertEqual(self.cli("retry", expired)["status"], "queued")

