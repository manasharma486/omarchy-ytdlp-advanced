"""Isolated worker feature tests with real process groups, no network or desktop."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import download
import jobs
import main


URL = "https://example.invalid/media"


class Worker4(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {"HOME": str(self.root), "PATH": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.db = jobs._connect(self.root)
        self.addCleanup(self.db.close)

    def script(self, name, body):
        file = self.root / name
        file.write_text(f"#!{sys.executable}\nimport sys, time\nfrom pathlib import Path\nhome = Path.home()\n" + body)
        file.chmod(0o700)
        return str(file)

    def add(self, **options):
        with self.db:
            return jobs._command(self.db, "add", url=URL, options=dict(dest=str(self.root), **options))

    def test_options_do_not_reach_yt_dlp(self):
        for build in download.build_args, download.inspect_args:
            self.assertEqual(build(URL, {}), build(URL, dict(completion="folder", auto_recover=True,
                                                           inhibit_sleep=True)))
            for opts in (dict(auto_recover=1), dict(inhibit_sleep="yes"), dict(completion="exec")):
                with self.assertRaises(ValueError):
                    build(URL, opts)

    def test_rotate_queued_only(self):
        a, b, c, d = [self.add()["id"] for _ in range(4)]
        with self.db:
            jobs._command(self.db, "pause", job_id=b)
            jobs._command(self.db, "move", job_id=d, direction="0")
            self.assertEqual([row["id"] for row in jobs._command(self.db, "list")], [d, b, a, c])
            jobs._command(self.db, "move", job_id=d, direction="2")
            self.assertEqual([row["id"] for row in jobs._command(self.db, "list")], [a, b, c, d])
            for index in ("-1", "2.5", "3", "3e4", "x"):
                with self.assertRaises(ValueError):
                    jobs._command(self.db, "move", job_id=d, direction=index)

    def test_access(self):
        for error, expected in [("DRM protected", "drm"), ("join this channel", "members"),
                                ("Sign in to watch", "login"), ("private video", "private"),
                                ("only available to Music Premium members", "premium"),
                                ("not DRM protected", "unknown"), ("DRM explained.mp4", "unknown"),
                                ("Error signing request", "unknown"), ("Private video diary.mp4", "unknown"),
                                ("HTTP 403", "unknown")]:
            self.assertEqual(jobs.access_error(error), {"access": expected, "drm": expected == "drm"})
        info = {"availability": "subscriber_only", "formats": [
            {"has_drm": True, "format_id": "locked"}, {"format_id": "available"}]}
        with patch("engine.resolve", return_value="stub"), patch("main.probe", return_value=info):
            result = main.inspect(URL, {})
            self.assertEqual(result["access"], "members")
            self.assertTrue(result["drm"])
            self.assertEqual([f["format_id"] for f in result["formats"]], ["available"])
            self.assertTrue(result["mixed_drm"])
            info["formats"].pop()
            with self.assertRaisesRegex(ValueError, "DRM"):
                main.inspect(URL, {})
            info.update(_has_drm=True, formats=[])
            with self.assertRaisesRegex(ValueError, "DRM"):
                main.inspect(URL, {})
            info.update(_has_drm="maybe", formats=[{"format_id":"mixed", "has_drm":"maybe"}])
            self.assertFalse(main.inspect(URL, {})["drm"])

    def test_stall_switches_once_and_inhibitor_exits(self):
        exe = self.script("yt-dlp", """
import json
with (home / 'calls').open('a') as log:
    print(json.dumps(sys.argv), file=log)
print('MADN_TITLE:"a"', flush=True)
print('MADN_PROTOCOL:"https"', flush=True)
if "http,https:aria2c" not in sys.argv:
    tmp = Path(next(a[5:] for a in sys.argv if a.startswith("temp:")))
    (tmp / "progress.part").touch()
    (tmp / "v.f137.mp4").touch()
    time.sleep(3)
    sys.exit(1)
print("MADN_PATH:" + json.dumps(str(home / 'result.mp4')))
""")
        self.script("aria2c", "")
        self.script("systemd-inhibit", """
sys.stdin.read()
with (home / 'released').open('a') as f:
    print('ok', file=f)
""")
        self.add(speed="balanced", auto_recover=True, inhibit_sleep=True)
        with (patch("engine.resolve", return_value=exe), patch.object(jobs, "STALL_SECONDS", .15),
              patch.object(jobs, "BACKOFF_SECONDS", .05), (self.root / "lock").open("w") as lock):
            jobs._worker(self.db, lock)
        job, = jobs._command(self.db, "list")
        self.assertEqual(job["status"], "completed", job)
        self.assertEqual(job["message"], "Transfer recovered.")
        self.assertFalse(list(self.root.glob(".madn-*")))
        first, second = [json.loads(line) for line in (self.root / "calls").read_text().splitlines()]
        self.assertNotIn("http,https:aria2c", first)
        self.assertIn("http,https:aria2c", second)
        self.assertNotEqual(next(a for a in first if a.startswith("temp:")),
                            next(a for a in second if a.startswith("temp:")))
        self.assertEqual((self.root / "released").read_text().splitlines(), ["ok", "ok"])

    def test_cleanup_guard(self):
        job = self.add()
        job.update(path=str(self.root / "done.mp4"), status="completed")
        folder = self.root / (".madn-" + job["id"] + "-native")
        folder.mkdir(mode=0o700)
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "external.f251.webm").touch()
        (folder / "v.f137.mp4").touch()
        (folder / "notes.txt").touch()
        (folder / "linked").symlink_to(outside)
        (folder / "linked.part").symlink_to(outside / "external.f251.webm")
        jobs._clear_abandoned(job, "native")
        self.assertTrue((folder / "v.f137.mp4").exists())  # No ownership record.
        job["scratch_identity"] = {"native": jobs._scratch_key(folder.stat())}
        jobs._clear_abandoned(job, "native")
        self.assertFalse((folder / "v.f137.mp4").exists())
        self.assertTrue((folder / "notes.txt").exists())
        self.assertTrue((folder / "linked.part").is_symlink())
        self.assertTrue((outside / "external.f251.webm").exists())
        folder.rename(self.root / "original")
        folder.symlink_to(outside)
        jobs._clear_abandoned(job, "native")
        self.assertTrue((outside / "external.f251.webm").exists())

    def test_watchdog_sleep_and_auth_limits(self):
        exe = self.script("yt-dlp", "time.sleep(8)")
        job = self.add(auto_recover=True, sleep=180, sleep_max=190, browser="firefox")
        with patch("engine.resolve", return_value=exe):
            child = jobs.Download(job)
        try:
            child._line('MADN_TITLE:"hi"')
            child.last_change = time.monotonic() - 120
            child.watchdog()  # valid sleep
            child._line('MADN_PROGRESS:["1%", "1K/s", "", 10, 1024]')
            child.last_change = time.monotonic() - 120
            child.watchdog()  # valid second sleep for the audio stream
            child.last_change = time.monotonic() - 300
            with self.assertRaisesRegex(jobs.Stalled, "recovery"):
                child.watchdog()
            child.error = "Sign in required"
            with self.assertRaisesRegex(ValueError, "Sign in required"):
                child.watchdog()
            child.error = ""
            job["recovery"] = "recovery"
            with self.assertRaisesRegex(ValueError, "stalled after recovery"):
                child.watchdog()
        finally:
            jobs._stop(child)
            child.release()

    def test_completion(self):
        job = self.add(completion="folder")
        job.update(path=str(self.root / "test.mp4"), status="completed", title="<img src='wrong'>")
        seen = set()
        with patch("jobs.subprocess.Popen") as launch:
            jobs._desktop_action(job, seen)
            jobs._desktop_action(job, seen)
            self.assertEqual(launch.call_count, 1)
            self.assertEqual(launch.call_args.args[0][-3:], ["--reveal", str(self.root), job["path"]])
            job["path"] = "/outside/name"
            jobs._desktop_action(job, set())
            self.assertEqual(launch.call_count, 1)
            job["options"]["completion"] = "notify"
            jobs._desktop_action(job, seen)
            self.assertEqual(launch.call_args.args[0], ["notify-send", "Omarchy Downloads", "Download complete"])
            job["status"] = "cancelled"
            jobs._desktop_action(job, seen)
            self.assertEqual(launch.call_count, 2)
