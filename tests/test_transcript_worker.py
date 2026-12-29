"""Exercise the queue against real transcript subprocesses in an isolated profile."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import jobs


DOWNLOADER = """
import json, sys, time
from pathlib import Path
root = Path.home()
name = sys.argv[-1].rsplit("/", 1)[-1]
if name == "sibling":
    deadline = time.monotonic() + 6
    while not (root / "converting").exists() and time.monotonic() < deadline:
        time.sleep(.02)
elif name == "next":
    pid = (root / "converting").read_text()
    (root / "observed").write_text("busy" if Path("/proc", pid).exists() else "released")
else:
    sources = [str(root / "source.vtt")]
    if name == "stuck":
        # Enough paths to fill the request pipe when the helper never reads stdin.
        # Keep individual downloader reports within their per-line limit.
        for batch in range(16):
            paths = [str(root / (str(batch) + str(n) + "x" * 180 + ".vtt")) for n in range(64)]
            print("MADN_SUBS:" + json.dumps(paths))
    if name == "same-stem":
        sources += ["/", str(root / "source.srt")]
    if name == "partial":
        sources += [str(root / "missing.vtt")]
    print("MADN_SUBS:" + json.dumps(sources))
"""

# Simulate a filesystem call that never returns even for a valid local file.
# The alarm limits the test itself if worker supervision regresses.
BLOCKED = """
import os, signal
from pathlib import Path
signal.alarm(8)
signal.signal(signal.SIGTERM, signal.SIG_IGN)
root = Path.home()
(root / "converting").write_text(str(os.getpid()))
with (root / "blocked").open("rb") as file:
    file.read()
"""


class TranscriptWorker(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(root)
        self.enterContext(patch.dict(os.environ, HOME=root, XDG_STATE_HOME=root))
        self.db = self.enterContext(closing(jobs._connect(self.root)))
        downloader = self.root / "yt-dlp"
        downloader.write_text(f"#!{sys.executable}\n" + DOWNLOADER)
        downloader.chmod(0o700)
        self.enterContext(patch("engine.resolve", return_value=str(downloader)))
        (self.root / "source.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:02.000\nSample text\n")

    def block(self, timeout):
        stub = self.root / "captions.py"
        stub.write_text(BLOCKED)
        os.mkfifo(self.root / "blocked")
        self.enterContext(patch.object(jobs, "CAPTIONS_SCRIPT", stub))
        self.enterContext(patch.object(jobs, "TRANSCRIPT_SECONDS", timeout))

    def add(self, name, mode="transcript"):
        with self.db:
            return jobs._command(self.db, "add", url=f"https://example.invalid/{name}",
                                 options={"mode": mode, "dest": str(self.root)})["id"]

    def worker(self):
        with closing(jobs._connect(self.root)) as db, (self.root / "lock").open("w") as lock:
            jobs._worker(db, lock)

    def row(self, job_id):
        return jobs._command(self.db, "get", job_id=job_id)

    def assert_reaped(self):
        pid = int((self.root / "converting").read_text())
        self.assertFalse(Path(f"/proc/{pid}").exists())

    def test_blocked_conversion_does_not_stall_other_slots(self):
        self.block(2)
        stuck = self.add("stuck")
        sibling = self.add("sibling", "video")
        following = self.add("next", "video")
        self.worker()
        self.assertEqual(self.row(sibling)["status"], "completed")
        self.assertEqual(self.row(following)["status"], "completed")
        # The third job started in the sibling's slot before conversion timed out.
        self.assertEqual((self.root / "observed").read_text(), "busy")
        self.assert_timeout(stuck)

    def assert_timeout(self, job_id):
        row = self.row(job_id)
        self.assertEqual(row["status"], "failed")
        self.assertRegex(row["error"].lower(), r"timed out|deadline|timeout")
        self.assertNotIn("pid", row)
        self.assert_reaped()

    def test_timeout_releases_the_only_slot(self):
        self.block(.75)
        with self.db:
            jobs._command(self.db, "settings", options={"concurrency": 1})
        stuck = self.add("stuck")
        following = self.add("next", "video")
        self.worker()
        self.assert_timeout(stuck)
        self.assertEqual(self.row(following)["status"], "completed")
        self.assertEqual((self.root / "observed").read_text(), "released")

    def test_cancel_stops_converter_ignoring_termination(self):
        self.block(15)
        stuck = self.add("stuck")
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.worker)
            deadline = time.monotonic() + 4
            while not (self.root / "converting").exists():
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.025)
            with self.db:
                jobs._command(self.db, "cancel", job_id=stuck)
            future.result(timeout=4)
        self.assertEqual(self.row(stuck)["status"], "cancelled")
        self.assert_reaped()

    def test_pause_tracks_converter_then_discards_late_reply_and_resumes(self):
        stub = self.root / "late.py"
        stub.write_text("""
import os, signal
from pathlib import Path

def finish(*args):
    print('{"indices":[0],"message":"stale"}', flush=True)
    (Path.home() / "late").touch()
    raise SystemExit

signal.alarm(8)
signal.signal(signal.SIGTERM, finish)
(Path.home() / "converting").write_text(str(os.getpid()))
signal.pause()
""")
        key = self.add("pause")
        with patch.object(jobs, "CAPTIONS_SCRIPT", stub), ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.worker)
            deadline = time.monotonic() + 4
            marker = self.root / "converting"
            while True:
                row = self.row(key)
                if marker.exists() and str(row.get("pid")) == marker.read_text():
                    break
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.025)
            self.assertEqual(row["phase"], "processing")
            self.assertEqual(row["start_ticks"], jobs._identity(row["pid"]))
            with self.db:
                jobs._command(self.db, "pause", job_id=key)
            future.result(timeout=4)
        self.assert_reaped()
        self.assertTrue((self.root / "late").exists())
        paused = self.row(key)
        self.assertEqual(paused["status"], "paused")
        self.assertNotIn("pid", paused)
        self.assertNotIn("stale", paused["message"])
        self.assertFalse(paused["path"].endswith(".txt"))
        with self.db:
            jobs._command(self.db, "resume", job_id=key)
        self.worker()
        self.assertEqual(self.row(key)["status"], "completed")
        self.assertEqual((self.root / "source.txt").read_text(), "Sample text\n")

    def test_rejects_invalid_and_oversized_replies(self):
        stub = self.root / "captions.py"
        self.enterContext(patch.object(jobs, "CAPTIONS_SCRIPT", stub))
        self.enterContext(patch.object(jobs, "TRANSCRIPT_SECONDS", 3))
        for output in ("print('invalid')", "print('{\"indices\":[19]}')",
                       "print('{\"indices\":[0],\"message\":\"' + 'x' * 5000000 + '\"}')"):
            with self.subTest(output=output):
                stub.write_text("import sys\nsys.stdin.read()\n" + output)
                key = self.add("invalid")
                self.worker()
                row = self.row(key)
                self.assertEqual(row["status"], "failed")
                self.assertLess(len(row["error"]), 4096)
                self.assertNotIn("pid", row)

    def test_success_and_partial_warning(self):
        for name in ("success", "partial"):
            with self.subTest(name=name):
                key = self.add(name)
                self.worker()
                row = self.row(key)
                self.assertEqual(row["status"], "completed", row["error"])
                self.assertEqual(row["paths"], [str(self.root / "source.txt")])
                self.assertEqual(Path(row["path"]).read_text(), "Sample text\n")
                self.assertEqual("skipped" in row["message"], name == "partial")


    def test_same_stem_and_invalid_source_preserve_valid_result(self):
        (self.root / "source.srt").write_bytes((self.root / "source.vtt").read_bytes())
        key = self.add("same-stem")
        self.worker()
        row = self.row(key)
        self.assertEqual(row["status"], "completed", row["error"])
        self.assertEqual(row["paths"], [str(self.root / "source.txt")])
        self.assertIn("skipped", row["message"])

    def test_standalone_output_checks_share_watchdog(self):
        self.block(.5)
        key = self.add("stuck", "subtitles")
        self.worker()
        self.assert_timeout(key)
