import concurrent.futures
import json
import os
import sqlite3
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import extras

URL = "https://example.invalid/clip"


class Automation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=".team" if Path(".team").is_dir() else None)
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = {"HOME": temp.name, "PATH": os.defpath}
        for name in ("STATE_HOME", "CONFIG_HOME", "DATA_HOME", "CACHE_HOME", "RUNTIME_DIR"):
            env["XDG_" + name] = str(self.home / name)
        environ = patch.dict(os.environ, env, clear=True)
        environ.start()
        self.addCleanup(environ.stop)
        clock = patch.object(extras.time, "time", return_value=1710000000)
        self.now = clock.start()
        self.addCleanup(clock.stop)
        enqueue = patch.object(extras, "enqueue", return_value={"id": "a"})
        self.enqueue = enqueue.start()
        self.addCleanup(enqueue.stop)

    def cli(self, *args):
        return extras.execute(extras.parser().parse_args(args))

    def test_one_shot(self):
        rule = self.cli("schedule", URL, "--at", "2024-03-09T16:01:00+00:00")
        self.assertEqual(rule["next"], 1710000060)
        self.assertEqual(self.cli("tick"), [])
        self.now.return_value += 60
        self.cli("pause", rule["id"])
        self.assertEqual(self.cli("tick"), [])
        self.cli("resume", rule["id"])
        self.assertEqual(len(self.cli("tick")), 1)
        self.assertEqual(self.cli("tick"), [])
        self.enqueue.assert_called_once_with(URL, {})
        self.assertIsNone(self.cli("list")[0]["next"])
        self.cli("remove", rule["id"])
        self.assertEqual(self.cli("list"), [])

    def test_scheduling_time_validation(self):
        with patch.dict(os.environ, {"TZ": "EST5EDT,M3.2.0,M11.1.0"}):
            try:
                time.tzset()
                for when in ("2024-03-10T02:30", "2024-11-03T01:30", "2000-01-01T00:00"):
                    with self.assertRaises(ValueError):
                        self.cli("schedule", URL, "--at", when)
                self.cli("schedule", URL, "--at", "2024-11-03T01:30-04:00")
            finally:
                os.environ.pop("TZ", None)
                time.tzset()
        self.enqueue.assert_not_called()

    def test_subscription(self):
        rule = self.cli("subscribe", URL, "--minutes", "10", "--limit", "4",
                        "--options", '{"min_duration":60,"title_contains":"show"}')
        opts = rule["options"]
        self.assertEqual(opts["playlist_items"], "1:4")
        self.assertEqual(Path(opts["archive"]).parent, extras.state())
        self.now.return_value += 600
        with patch("jobs.dispatch", return_value={"id": "a", "status": "paused"}):
            self.assertEqual(self.cli("tick"), [])
        with patch("jobs.dispatch", return_value={"id": "a", "status": "completed"}):
            self.assertEqual(len(self.cli("tick")), 1)
        self.assertEqual(self.enqueue.call_count, 2)
        self.enqueue.assert_called_with(URL, opts)

    def test_record_and_network(self):
        with patch.object(extras, "connected", return_value=False):
            rule = self.cli("record", URL, "--network", "Home", "--duration", "120")
        self.assertTrue(rule["error"])
        self.enqueue.assert_not_called()
        with patch.object(extras, "connected", return_value=True):
            self.cli("tick")
        self.enqueue.assert_called_once_with(
            URL, {"live": True, "playlist": False, "wait_for_video": 60, "duration": 120})

    def test_recording_drops_playlist_choices_of_the_current_options(self):
        rule = self.cli("record", URL, "--at", "2027-06-01T10:00", "--reconnect", "3", "--options",
                        json.dumps({"playlist": True, "playlist_items": "1-3", "playlist_reverse": True,
                                    "mode": "audio"}))
        self.assertEqual(rule["options"], {"playlist": False, "mode": "audio", "live": True,
                                           "wait_for_video": 60})

    def test_recover_queue_failure(self):
        self.enqueue.side_effect = ValueError("secret")
        rule = self.cli("record", URL)
        self.assertNotIn("secret", rule["error"])
        self.assertGreater(rule["next"], self.now.return_value)
        self.enqueue.side_effect = None
        self.now.return_value = rule["next"]
        self.assertFalse(self.cli("tick")[0]["error"])

    def test_interrupted_submission_stays_paused(self):
        self.enqueue.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.cli("record", URL)
        self.assertFalse(self.cli("list")[0]["enabled"])
        self.assertEqual(self.cli("tick"), [])

    def test_reconnect_failed_recording_only(self):
        self.cli("record", URL, "--reconnect", "2")
        self.now.return_value += 60
        with patch("jobs.dispatch", side_effect=[
            {"id": "a", "status": "failed"}, {"id": "a", "status": "cancelled"}
        ]), patch.object(extras, "queue", return_value={"id": "a"}) as queue:
            self.cli("tick")
            queue.assert_called_with("retry", "a")
            self.assertEqual(self.cli("list")[0]["reconnect"], 1)
            self.now.return_value += 60
            self.cli("tick")
        self.assertFalse(self.cli("list")[0]["enabled"])
        self.assertEqual(self.enqueue.call_count, 1)

    def test_forced_failure_keeps_schedule(self):
        original = self.cli("schedule", URL, "--at", "2030-01-01")
        self.enqueue.side_effect = ValueError("Queue unavailable")
        failed = self.cli("run", original["id"])
        self.assertEqual(failed["next"], original["next"])
        self.assertTrue(failed["enabled"])
        self.assertTrue(failed["error"])

    def test_transient_lookup_failure_preserves_rule(self):
        rule = self.cli("subscribe", URL)
        self.now.return_value += rule["every"]
        with patch("jobs.dispatch", side_effect=sqlite3.OperationalError("locked")):
            self.cli("tick")
        changed = self.cli("list")[0]
        self.assertTrue(changed["enabled"])
        self.assertGreater(changed["next"], self.now.return_value)

    def test_reconcile_interrupted_subscription(self):
        self.enqueue.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.cli("subscribe", URL)
        rule = self.cli("list")[0]
        self.assertTrue(rule["enabled"])
        self.now.return_value = rule["next"]
        existing = {"id": "found", "status": "running", "options": rule["options"]}
        def rows():
            for index in range(500):
                yield {"id": str(index), "status": "completed"}
            yield existing
            self.fail("Recovery should stop at the matching active job")

        stream = rows()
        with patch("jobs.iter_jobs", return_value=stream):
            self.cli("tick")
        self.assertIsNone(stream.gi_frame)
        self.assertEqual(self.cli("list")[0]["last_job"], "found")
        self.assertEqual(self.enqueue.call_count, 1)

    def test_lookup_missing_after_prune_allows_next_subscription(self):
        rule = self.cli("subscribe", URL)
        self.now.return_value = rule["next"]
        with patch("jobs.dispatch", side_effect=ValueError("No such job")) as get:
            self.cli("tick")
        get.assert_called_once_with("get", job_id="a")
        self.assertEqual(self.enqueue.call_count, 2)

    def test_failed_scan_keeps_recovery_marker(self):
        self.enqueue.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.cli("subscribe", URL)
        self.now.return_value = self.cli("list")[0]["next"]
        with patch("jobs.iter_jobs", side_effect=sqlite3.OperationalError("locked")):
            self.cli("tick")
        self.assertTrue(self.cli("list")[0]["recovering"])
        self.assertEqual(self.enqueue.call_count, 1)

    def test_stats_uses_entire_queue_without_cli(self):
        rows = (dict(created=1000, status="running", speed_bps=100, options={}) for _ in range(501))
        with patch("jobs.iter_jobs", return_value=rows), patch.object(extras, "queue") as cli:
            result = self.cli("stats")
        cli.assert_not_called()
        self.assertEqual(result["total"], 501)
        self.assertEqual(result["active_bytes_per_sec"], 50100)

    def test_broken_rules_do_not_stop_later_checks(self):
        with extras.store() as data:
            data["rules"]["broken"] = {"id": "broken"}
        self.cli("schedule", URL, "--at", "2024-03-09T16:01:00+00:00")
        self.now.return_value += 60
        result = self.cli("tick")
        self.assertIn("automation.json", result[0]["error"])
        self.assertEqual(result[1]["error"], "")
        self.enqueue.assert_called_once_with(URL, {})

    def test_corrupt_state_reports_error_plain_add_works(self):
        (extras.state() / "automation.json").write_text("{")
        with self.assertRaisesRegex(ValueError, "automation.json"):
            self.cli("tick")
        self.cli("add", URL)
        self.enqueue.assert_called_once_with(URL, {})

    def test_duration_reconnect_uses_remaining_window(self):
        rule = self.cli("record", URL, "--duration", "90", "--reconnect", "2")
        first = {"id": "a", "status": "failed", "started": self.now.return_value}
        self.now.return_value += 60
        with patch("jobs.dispatch", return_value=first):
            self.cli("tick")
            self.assertEqual(self.enqueue.call_args[0][1]["duration"], 30)
            self.now.return_value += 60
            self.cli("tick")
        self.assertEqual(self.enqueue.call_count, 2)
        self.assertFalse(self.cli("list")[0]["enabled"])

    def test_playlist_bytes(self):
        files = [self.home / name for name in ("one", "two")]
        for file in files:
            file.write_bytes(b"clip")
        job = dict(created=1, status="completed", options={}, path=str(files[-1]),
                   paths=list(map(str, files)))
        self.assertEqual(extras.stats([job, job])["output_bytes"], 8)

    def test_validation(self):
        for cmd in [("subscribe", "file:///etc/passwd"), ("subscribe", URL, "--minutes", "0"),
                    ("record", URL, "--duration", "0"), ("save", "one", "--options", "null"),
                    ("schedule", URL, "--at", "yesterday"), ("subscribe", URL, "--options", "[]"),
                    ("add", URL, "--preset", "not found")]:
            with self.assertRaises(ValueError):
                self.cli(*cmd)
        self.enqueue.assert_not_called()

    def test_presets(self):
        self.cli("save", "Clips", "--options", '{"quality":"480","mode":"video"}')
        self.cli("add", URL, "--preset", "Clips", "--options", '{"quality":"720"}')
        self.enqueue.assert_called_once_with(URL, {"quality": "720", "mode": "video"})
        self.assertEqual(self.cli("presets")["Clips"]["quality"], "480")
        self.assertNotIn("Clips", self.cli("forget", "Clips"))
        self.assertEqual((extras.state() / "automation.json").stat().st_mode & 0o777, 0o600)

    def test_playlist_defaults(self):
        from download import build_args
        presets = self.cli("presets")
        self.assertEqual(set(presets), {"Songs", "Videos", "Private Songs", "Private Videos"})
        for name, options in presets.items():
            with self.subTest(name=name):
                self.cli("add", URL, "--preset", name)
                self.enqueue.assert_called_with(URL, options)
                args = build_args(URL, options)
                self.assertIn("--yes-playlist", args)
                self.assertIn("--no-overwrites", args)
                self.assertIn("%(playlist_index)s", args[args.index("--output") + 1])
                self.assertEqual("-x" in args, name.endswith("Songs"))
                if name.endswith("Songs"):
                    self.assertEqual(args[args.index("--audio-format") + 1], "mp3")
                    self.assertEqual(args[args.index("--audio-quality") + 1], "320K")
                else:
                    self.assertEqual(options["quality"], "best")
                if name.startswith("Private"):
                    self.assertEqual(args[args.index("--cookies-from-browser") + 1], "chromium")
                else:
                    self.assertNotIn("--cookies-from-browser", args)

    def test_existing_and_deleted_defaults(self):
        with extras.store() as data:
            data["presets"]["Private Songs"] = {"mode": "video"}
        self.assertEqual(self.cli("presets")["Private Songs"], {"mode": "video"})
        for name in ("Private Songs", "Videos"):
            self.cli("forget", name)
            self.assertNotIn(name, self.cli("presets"))
            with self.assertRaises(ValueError):
                self.cli("add", URL, "--preset", name)
        self.cli("save", "Videos", "--options", '{"quality":"720"}')
        self.assertEqual(self.cli("presets")["Videos"], {"quality": "720"})

    def test_stats(self):
        clip = self.home / "file"
        clip.write_bytes(b"song")
        jobs = [dict(created=1000, status="completed", path=str(clip), options={"mode": "audio"})] * 2
        jobs += [dict(created=1000, status="running", speed="1.5 MiB/s", options={}),
                 dict(created=1000, status="running", speed_bps=1000, options={})]
        result = extras.stats(jobs)
        self.assertEqual(result["output_bytes"], 4)
        self.assertEqual(result["by_mode"], {"video": 2, "audio": 2})
        self.assertEqual(result["active_bytes_per_sec"], 1573864)

    @patch("extras.subprocess.run")
    def test_timer(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, stdout="active")
        self.assertTrue(self.cli("timer", "install")["installed"])
        unit = self.home / "CONFIG_HOME/systemd/user" / (extras.UNIT + ".service")
        self.assertIn('extras.py" tick', unit.read_text())
        self.assertNotIn('engine.py" update-all', unit.read_text())
        self.assertIn("PATH=" + os.defpath, unit.read_text())
        self.assertIn("XDG_STATE_HOME=" + str(self.home / "STATE_HOME"), unit.read_text())
        updater = unit.with_name(extras.UPDATES + ".service")
        self.assertIn('engine.py" update-all', updater.read_text())
        self.assertFalse(self.cli("timer", "remove")["installed"])
        self.assertFalse(unit.exists())
        self.assertFalse(updater.exists())

    def test_parallel_ticks_submit_once(self):
        # Exercise actual subprocess boundaries with a queue stub and a shared state file.
        for filename in ("extras.py", "download.py", "local_state.py"):
            (self.home / filename).write_bytes((extras.ROOT / filename).read_bytes())
        (self.home / "main.py").write_text(
            'import sys, json\n'
            'assert sys.argv[1:4] == ["add", "https://example.invalid/clip", "--options"]\n'
            'with open("called", "a") as f: f.write("1")\n'
            'print(json.dumps({"id":"abc"}))\n')
        def call(*args):
            return json.loads(subprocess.check_output([sys.executable, "extras.py", *args],
                                                      cwd=self.home, timeout=15))
        call("schedule", URL, "--at", "2099-01-01")
        with extras.store() as data:
            next(iter(data["rules"].values()))["next"] = 1
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            list(pool.map(call, ["tick"] * 3))
        self.assertEqual((self.home / "called").read_text(), "1")
        self.assertEqual(call("list")[0]["last_job"], "abc")


if __name__ == "__main__":
    unittest.main()
