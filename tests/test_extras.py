import concurrent.futures
import json
import os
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
        with patch.object(extras, "queue", return_value=[{"id": "a", "status": "paused"}]):
            self.assertEqual(self.cli("tick"), [])
        with patch.object(extras, "queue", return_value=[{"id": "a", "status": "completed"}]):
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
        with patch.object(extras, "queue", side_effect=[
            [{"id": "a", "status": "failed"}], {"id": "a"},
            [{"id": "a", "status": "cancelled"}]
        ]) as queue:
            self.cli("tick")
            queue.assert_called_with("retry", "a")
            self.assertEqual(self.cli("list")[0]["reconnect"], 1)
            self.now.return_value += 60
            self.cli("tick")
        self.assertFalse(self.cli("list")[0]["enabled"])
        self.assertEqual(self.enqueue.call_count, 1)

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
        self.assertEqual(self.cli("forget", "Clips"), {})
        self.assertEqual((extras.state() / "automation.json").stat().st_mode & 0o777, 0o600)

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
        self.assertIn('engine.py" update-all', unit.read_text())
        self.assertFalse(self.cli("timer", "remove")["installed"])
        self.assertFalse(unit.exists())

    def test_parallel_ticks_submit_once(self):
        # Exercise actual subprocess boundaries with a queue stub and a shared state file.
        for filename in ("extras.py", "download.py"):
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
