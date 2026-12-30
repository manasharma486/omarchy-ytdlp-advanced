"""Release robustness of schedules, subscriptions, recordings and the systemd timer.

Edge cases only: damaged state, clock steps, cleared queue jobs, many rules, interrupted
writes and concurrent timer commands. No network, no worker, no real systemd or pacman.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
import errno
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import engine
import extras
import jobs
import toolbox

URL = "https://example.invalid/clip"
ROOT = Path(__file__).resolve().parents[1]


def run_main(*argv):
    """extras.main as the panel sees it: exit code, the JSON line, standard error."""
    mask = os.umask(0o077)
    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = extras.main(list(argv))
    finally:
        os.umask(mask)
    return code, json.loads(out.getvalue()), err.getvalue()


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = {"HOME": temp.name, "PATH": os.defpath}
        for name in ("STATE_HOME", "CONFIG_HOME", "DATA_HOME", "CACHE_HOME", "RUNTIME_DIR"):
            env["XDG_" + name] = str(self.home / name)
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.now = self.enterContext(patch.object(extras.time, "time", return_value=1710000000))
        self.enqueue = self.enterContext(patch.object(extras, "enqueue", return_value={"id": "a"}))
        self.file = extras.state() / "automation.json"

    def cli(self, *args):
        return extras.execute(extras.parser().parse_args(args))

    def rule(self, rid, **fields):
        base = dict(id=rid, url=URL, kind="schedule", options={}, enabled=True, next=1, every=None,
                    last_job=None, error="", network=None, reconnect=0)
        return {**base, **fields}


class DamagedState(Fixture):
    def test_numbers_json_cannot_store_are_reported_as_damaged_state(self):
        # Python reads NaN, Infinity and 1e999 but refuses to write them back.
        # Without a check on load every command, even list and remove, fails
        # with an unrelated message and the timer stops for all other rules.
        for literal in ("NaN", "Infinity", "-Infinity", "1e999"):
            text = '{"presets": {}, "rules": {"r": {"id": "r", "next": %s}}}' % literal
            self.file.write_text(text)
            for command in (("list",), ("tick",), ("remove", "r"), ("presets",)):
                with self.subTest(literal=literal, command=command):
                    with self.assertRaisesRegex(ValueError, "Invalid scheduler state.*automation.json"):
                        self.cli(*command)
            self.assertEqual(self.file.read_text(), text)
        self.enqueue.assert_not_called()

    def test_unreadable_documents_are_kept_for_inspection(self):
        samples = [b"", b"\xff\xfe{}", b"[]", b'{"presets": {}, "rules": []}', b'{"rules": {}}',
                   b'{"presets": {}, "rules": {}} trailing', b"[" * 200000]
        for raw in samples:
            self.file.write_bytes(raw)
            with self.subTest(raw=raw[:30]):
                code, reply, err = run_main("tick")
                self.assertEqual(code, 1)
                self.assertIn("automation.json", reply["error"])
                self.assertIn("automation.json", err)
                self.assertEqual(self.file.read_bytes(), raw)
        self.enqueue.assert_not_called()

    def test_oversized_state_is_refused_without_reading_it_all(self):
        self.file.write_bytes(b'{"presets": {}, "rules": {}}' + b" " * extras.MAX_STATE_BYTES)
        size = self.file.stat().st_size
        code, reply, _ = run_main("list")
        self.assertEqual((code, reply), (1, {"error": "Invalid scheduler state in %s. Restore a backup "
                                                      "or move this file aside." % self.file}))
        self.assertEqual(self.file.stat().st_size, size)

    def test_damaged_rules_are_reported_kept_and_removable(self):
        good = self.rule("good")
        damaged = {
            "list": [], "text": "rule", "null": None,
            "mismatch": self.rule("other"),
            "kind": self.rule("kind", kind="zip"),
            "options": self.rule("options", options="--exec evil"),
            "next": self.rule("next", next="soon"),
            "network": {k: v for k, v in self.rule("network").items() if k != "network"},
            "enabled": {k: v for k, v in self.rule("enabled").items() if k != "enabled"},
        }
        with extras.store() as data:
            data["rules"].update(damaged)
            data["rules"]["good"] = good
        result = self.cli("tick")
        self.assertEqual([r["id"] for r in result], [*damaged, "good"])
        for record in result[:-1]:
            self.assertEqual(record["error"], "Invalid rule in automation.json")
        self.assertEqual(result[-1]["error"], "")
        self.enqueue.assert_called_once_with(URL, {})
        stored = json.loads(self.file.read_text())["rules"]
        self.assertEqual({k: stored[k] for k in damaged}, damaged)
        # A forced run of a damaged rule answers with an error, never a traceback or a job.
        for rid in ("network", "enabled", "list", "text", "null"):
            code, reply, _ = run_main("run", rid)
            self.assertEqual((code, list(reply)), (1, ["error"]), rid)
        self.enqueue.assert_called_once()
        for rid in damaged:
            self.cli("remove", rid)
        self.assertEqual([r["id"] for r in self.cli("list")], ["good"])

    def test_failed_replace_keeps_the_old_state_and_leaves_no_temporary_file(self):
        self.cli("save", "Clips", "--options", '{"quality":"480"}')
        before = self.file.read_bytes()
        with patch.object(extras.os, "replace", side_effect=OSError(errno.ENOSPC, "No space left")):
            code, reply, _ = run_main("save", "Other", "--options", '{"quality":"720"}')
        self.assertEqual((code, reply), (1, {"error": "Automation failed. Check settings and user service."}))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.file.parent.iterdir()),
                         ["automation.json", "automation.lock"])
        self.assertNotIn("Other", self.cli("presets"))

    def test_due_rule_is_not_submitted_when_its_state_cannot_be_saved(self):
        # The "submission in progress" marker must be on disk before the queue is asked.
        rule = self.cli("schedule", URL, "--at", "2024-03-09T16:01:00+00:00")
        self.now.return_value = rule["next"]
        before = self.file.read_bytes()
        with patch.object(extras, "MAX_STATE_BYTES", len(before)):
            with self.assertRaisesRegex(ValueError, "4 MiB"):
                self.cli("tick")
        self.enqueue.assert_not_called()
        self.assertEqual(self.file.read_bytes(), before)
        with patch.object(extras, "write_file", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaises(OSError):
                self.cli("tick")
        self.enqueue.assert_not_called()
        self.assertEqual(len(self.cli("tick")), 1)
        self.enqueue.assert_called_once()

    def test_damaged_hidden_preset_list_is_reported_as_damaged_state(self):
        # Every command reads this list. A wrong type stopped the timer for all rules
        # with the generic message, and "forget" ended in a traceback without a reply.
        for hidden in ("5", "null", '"Songs"', '{"Songs": 1}', "true"):
            text = '{"presets": {}, "rules": {}, "hidden_presets": %s}' % hidden
            self.file.write_text(text)
            for command in (("list",), ("tick",), ("presets",), ("forget", "Videos"),
                            ("schedule", URL, "--at", "2030-01-01T00:00:00+00:00")):
                with self.subTest(hidden=hidden, command=command[0]):
                    code, reply, _ = run_main(*command)
                    self.assertEqual(code, 1)
                    self.assertRegex(reply["error"], "Invalid scheduler state.*automation.json")
            self.assertEqual(self.file.read_text(), text)
        # A well-formed list still hides a built-in preset, also with odd entries in it.
        self.file.write_text('{"presets": {}, "rules": {}, "hidden_presets": [5, ["x"], {"a": 1}, "Songs"]}')
        self.assertNotIn("Songs", self.cli("presets"))
        self.assertNotIn("Videos", self.cli("forget", "Videos"))
        self.enqueue.assert_not_called()

    def test_damaged_interval_is_reported_and_never_submitted(self):
        # The command line allows 5 minutes to a year. A smaller, zero or negative interval
        # in the file would otherwise submit on every check of the timer.
        archive = {"archive": "/nowhere/archive.txt"}
        damaged = {name: self.rule(name, kind="subscribe", every=every, options=dict(archive))
                   for name, every in (("negative", -100), ("zero", 0), ("second", 1), ("short", 299),
                                       ("fraction", 300.5), ("huge", 1e308), ("text", "300"), ("list", [300]), ("flag", True))}
        damaged["repeating"] = self.rule("repeating", every=5)
        with extras.store() as data:
            data["rules"].update(damaged)
            data["rules"]["edge"] = self.rule("edge", kind="subscribe", every=300, options=dict(archive))
        for _ in range(2):
            result = self.cli("tick")
            self.assertEqual([r["error"] for r in result if r["id"] in damaged],
                             ["Invalid rule in automation.json"] * len(damaged))
            self.now.return_value += 60
        self.enqueue.assert_called_once_with(URL, archive)
        stored = json.loads(self.file.read_text())["rules"]
        self.assertEqual({k: stored[k] for k in damaged}, damaged)
        self.assertEqual(stored["edge"]["next"], 1710000000 + 300)

    def test_unusable_preset_is_refused_without_a_job_or_a_rule(self):
        for preset in ("5", "null", '"mode=audio"', '["mode"]'):
            self.file.write_text('{"presets": {"P": %s}, "rules": {}}' % preset)
            for command in ("add", "subscribe", "record"):
                with self.subTest(preset=preset, command=command):
                    code, reply, _ = run_main(command, URL, "--preset", "P")
                    self.assertEqual((code, list(reply)), (1, ["error"]))
            self.assertEqual(self.cli("list"), [])
        self.enqueue.assert_not_called()


class Clock(Fixture):
    def test_a_long_gap_submits_a_subscription_once_and_restarts_the_interval(self):
        rule = self.cli("subscribe", URL, "--minutes", "5")
        self.assertEqual(self.enqueue.call_count, 1)
        self.now.return_value += 400 * 86400
        with patch("jobs.dispatch", return_value={"id": "a", "status": "completed"}):
            self.assertEqual(len(self.cli("tick")), 1)
            self.assertEqual(self.cli("tick"), [])
        self.assertEqual(self.enqueue.call_count, 2)
        self.assertEqual(self.cli("list")[0]["next"], self.now.return_value + rule["every"])

    def test_a_clock_set_back_neither_resubmits_nor_loses_rules(self):
        sub = self.cli("subscribe", URL, "--minutes", "5")
        later = self.cli("schedule", URL, "--at", "2024-03-09T17:00:00+00:00")
        self.enqueue.reset_mock()
        self.now.return_value -= 20 * 365 * 86400
        with patch("jobs.dispatch", return_value={"id": "a", "status": "completed"}):
            self.assertEqual(self.cli("tick"), [])
        self.enqueue.assert_not_called()
        by_id = {r["id"]: r for r in self.cli("list")}
        self.assertEqual((by_id[sub["id"]]["next"], by_id[later["id"]]["next"]), (sub["next"], later["next"]))
        self.assertTrue(all(r["enabled"] for r in by_id.values()))

    def test_reconnect_never_records_longer_than_requested(self):
        # The failed job was stamped by a clock that ran ahead and was corrected since.
        self.cli("record", URL, "--duration", "90", "--reconnect", "2")
        first = {"id": "a", "status": "failed", "started": self.now.return_value + 5000}
        self.now.return_value += 60
        with patch("jobs.dispatch", return_value=first):
            self.cli("tick")
        self.assertEqual(self.enqueue.call_count, 2)
        self.assertLessEqual(self.enqueue.call_args[0][1]["duration"], 90)
        self.assertEqual(self.cli("list")[0]["options"]["duration"], 90)

    def test_reconnects_share_one_recording_window(self):
        # The window starts no later than the first reconnect, whatever the failed job's
        # stamp says, and later reconnects only get what is left of it.
        start = self.now.return_value
        self.cli("record", URL, "--duration", "90", "--reconnect", "5")
        for stamp in (start + 5000, start + 60, start + 120):
            self.now.return_value += 60
            with patch("jobs.dispatch", return_value={"id": "a", "status": "failed", "started": stamp}):
                self.cli("tick")
        durations = [call.args[1]["duration"] for call in self.enqueue.call_args_list]
        self.assertEqual(durations, [90, 90, 30])
        stored = self.cli("list")[0]
        self.assertEqual((stored["enabled"], stored["next"], stored["error"]),
                         (False, None, "Recording window ended"))

    def test_window_end_stored_from_a_wrong_stamp_does_not_lengthen_the_recording(self):
        # A release before the fix could store a window end taken from a clock that ran ahead.
        rule = self.cli("record", URL, "--duration", "90", "--reconnect", "5")
        with extras.store() as data:
            data["rules"][rule["id"]]["record_until"] = self.now.return_value + 5090
        self.now.return_value += 60
        with patch("jobs.dispatch", return_value={"id": "a", "status": "failed"}):
            self.cli("tick")
        self.assertEqual([call.args[1]["duration"] for call in self.enqueue.call_args_list], [90, 90])

    def test_past_start_is_refused_and_far_future_start_waits(self):
        for when in ("2024-03-09T15:59:59+00:00", "1970-01-01T00:00:00+00:00"):
            with self.assertRaisesRegex(ValueError, "future"):
                self.cli("schedule", URL, "--at", when)
        rule = self.cli("record", URL, "--at", "9999-12-31T23:59:59+00:00")
        self.assertEqual(self.cli("tick"), [])
        self.enqueue.assert_not_called()
        self.assertTrue(json.loads(self.file.read_text())["rules"][rule["id"]]["enabled"])


class Submission(Fixture):
    def test_timed_out_one_shot_stays_paused_until_the_user_resumes(self):
        rule = self.cli("schedule", URL, "--at", "2024-03-09T16:01:00+00:00")
        self.now.return_value = rule["next"]
        self.enqueue.side_effect = subprocess.TimeoutExpired("main.py", 30)
        self.assertIn("Unknown submission result", self.cli("tick")[0]["error"])
        self.enqueue.side_effect = None
        for _ in range(3):
            self.now.return_value += 300
            self.assertEqual(self.cli("tick"), [])
        self.assertEqual(self.enqueue.call_count, 1)
        self.assertFalse(self.cli("list")[0]["enabled"])
        self.cli("resume", rule["id"])
        self.assertEqual(self.cli("tick")[0]["error"], "")
        self.assertEqual(self.enqueue.call_count, 2)

    def test_timed_out_subscription_after_a_long_gap_waits_a_full_interval(self):
        rule = self.cli("subscribe", URL, "--minutes", "5")
        self.now.return_value += 400 * 86400
        self.enqueue.side_effect = subprocess.TimeoutExpired("main.py", 30)
        with patch("jobs.dispatch", return_value={"id": "a", "status": "completed"}):
            self.cli("tick")
            stored = self.cli("list")[0]
            self.assertEqual((stored["next"], stored["recovering"], stored["enabled"]),
                             (self.now.return_value + rule["every"], True, True))
            # Not due again one minute later, although the start time was 400 days old.
            self.now.return_value += 60
            self.assertEqual(self.cli("tick"), [])
        self.assertEqual(self.enqueue.call_count, 2)

    def test_timed_out_subscription_adopts_the_job_that_did_reach_the_queue(self):
        self.enqueue.side_effect = subprocess.TimeoutExpired("main.py", 30)
        rule = self.cli("subscribe", URL)
        self.assertTrue(rule["recovering"] and rule["enabled"])
        self.enqueue.side_effect = None
        self.now.return_value = self.cli("list")[0]["next"]
        other = {"id": "other", "status": "queued", "options": {"archive": "/elsewhere/archive.txt"}}
        mine = {"id": "mine", "status": "queued", "options": rule["options"]}
        with patch("jobs.iter_jobs", return_value=(job for job in ({"id": "odd", "status": "queued"}, other, mine))):
            self.cli("tick")
        stored = self.cli("list")[0]
        self.assertEqual((stored["last_job"], "recovering" in stored), ("mine", False))
        self.assertEqual(self.enqueue.call_count, 1)

    def test_refused_subscription_retries_without_scanning_the_queue(self):
        self.enqueue.side_effect = ValueError("Queue limit")
        rule = self.cli("subscribe", URL)
        self.assertNotIn("recovering", rule)
        self.enqueue.side_effect = None
        self.now.return_value = rule["next"]
        with patch("jobs.iter_jobs", side_effect=AssertionError("no scan expected")):
            self.assertEqual(self.cli("tick")[0]["error"], "")
        self.assertEqual(self.enqueue.call_count, 2)

    def test_two_rules_for_one_link_keep_separate_archives_and_lives(self):
        first = self.cli("subscribe", URL)
        second = self.cli("subscribe", URL)
        self.assertNotEqual(first["id"], second["id"])
        archives = {first["options"]["archive"], second["options"]["archive"]}
        self.assertEqual(len(archives), 2)
        self.now.return_value = max(first["next"], second["next"])
        self.enqueue.reset_mock()
        with patch("jobs.dispatch", return_value={"id": "a", "status": "completed"}):
            self.assertEqual(len(self.cli("tick")), 2)
        self.assertEqual({call.args[1]["archive"] for call in self.enqueue.call_args_list}, archives)
        self.cli("remove", first["id"])
        with self.assertRaisesRegex(ValueError, "Unknown rule"):
            self.cli("remove", first["id"])
        self.assertEqual([r["id"] for r in self.cli("list")], [second["id"]])

    def test_many_idle_rules_cost_no_write_and_many_due_rules_run_once_each(self):
        with extras.store() as data:
            for index in range(3000):
                rid = "%016x" % index
                data["rules"][rid] = self.rule(rid, next=self.now.return_value + 3600)
        before = self.file.stat()
        self.assertEqual(self.cli("tick"), [])
        after = self.file.stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        self.enqueue.assert_not_called()
        with extras.store() as data:
            for rid in list(data["rules"])[150:]:
                del data["rules"][rid]
            for rule in data["rules"].values():
                rule["next"] = self.now.return_value
        self.assertEqual(len(self.cli("tick")), 150)
        self.assertEqual(self.cli("tick"), [])
        self.assertEqual(self.enqueue.call_count, 150)
        self.assertTrue(all(r["next"] is None and not r["enabled"] and r["last_job"] == "a"
                            for r in self.cli("list")))


class ClearedQueue(Fixture):
    """Rules against the real queue after the panel's clear-queue removed their job."""

    def setUp(self):
        super().setUp()
        # Never start a detached worker from these tests.
        self.enterContext(patch.object(jobs, "_claim", return_value=False))
        self.enqueue.side_effect = lambda url, options: jobs.dispatch("add", url=url, options=options)

    def queued(self):
        with closing(jobs.iter_jobs()) as rows:
            return [job["id"] for job in rows]

    def test_subscription_continues_after_its_job_was_cleared(self):
        rule = self.cli("subscribe", URL)
        self.assertEqual(self.queued(), [rule["last_job"]])
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 1})
        self.assertEqual(self.cli("tick"), [])
        self.assertEqual(self.queued(), [])
        self.now.return_value = rule["next"]
        self.assertEqual(self.cli("tick")[0]["error"], "")
        stored = self.cli("list")[0]
        self.assertEqual(self.queued(), [stored["last_job"]])
        self.assertNotEqual(stored["last_job"], rule["last_job"])
        self.assertTrue(stored["enabled"])

    def test_live_subscription_job_blocks_a_second_one_until_cleared(self):
        rule = self.cli("subscribe", URL)
        self.now.return_value = rule["next"]
        self.assertEqual(self.cli("tick"), [])
        self.assertEqual(self.cli("run", rule["id"])["error"], "Previous job still active")
        self.assertEqual(self.queued(), [rule["last_job"]])
        jobs.dispatch("clear-queue")
        self.assertEqual(self.cli("run", rule["id"])["error"], "")
        self.assertEqual(len(self.queued()), 1)

    def test_cleared_recording_is_not_restarted_by_its_reconnect_budget(self):
        rule = self.cli("record", URL, "--reconnect", "5")
        self.assertEqual(rule["next"], self.now.return_value + 60)
        jobs.dispatch("clear-queue")
        self.now.return_value += 60
        self.cli("tick")
        stored = self.cli("list")[0]
        self.assertEqual((stored["enabled"], stored["next"], stored["error"]), (False, None, ""))
        self.assertEqual(self.queued(), [])
        self.assertEqual(self.enqueue.call_count, 1)
        # The user can still start it again on purpose.
        self.assertEqual(self.cli("run", rule["id"])["error"], "")
        self.assertEqual(len(self.queued()), 1)

    def test_lost_reply_then_cleared_job_is_submitted_again_exactly_once(self):
        def lost(url, options):
            jobs.dispatch("add", url=url, options=options)
            raise KeyboardInterrupt

        self.enqueue.side_effect = lost
        with self.assertRaises(KeyboardInterrupt):
            self.cli("subscribe", URL)
        rule = self.cli("list")[0]
        self.assertTrue(rule["recovering"] and rule["last_job"] is None)
        orphan = self.queued()
        self.assertEqual(len(orphan), 1)
        self.enqueue.side_effect = lambda url, options: jobs.dispatch("add", url=url, options=options)
        # While the unacknowledged job is still queued it is adopted, not duplicated.
        self.now.return_value = rule["next"]
        self.cli("tick")
        self.assertEqual((self.queued(), self.cli("list")[0]["last_job"]), (orphan, orphan[0]))
        jobs.dispatch("clear-queue")
        self.now.return_value = self.cli("list")[0]["next"]
        self.cli("tick")
        stored = self.cli("list")[0]
        self.assertEqual(self.queued(), [stored["last_job"]])
        self.assertNotIn(stored["last_job"], orphan)
        self.assertNotIn("recovering", stored)


class Timer(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.home / "config"
        self.root = self.config / "systemd/user"
        self.root.mkdir(parents=True, mode=0o700)
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.config),
                                     XDG_STATE_HOME=str(self.home / "state")))
        self.run_command = self.enterContext(patch("extras.subprocess.run"))
        self.run_command.return_value = subprocess.CompletedProcess([], 0, stdout="active")
        self.names = sorted(extras.unit_files())

    def listing(self):
        return sorted(p.name for p in self.root.iterdir())

    def test_status_during_install_waits_for_the_whole_set(self):
        # Hold the install after its first unit: the timer file is not there yet.
        publish, written, release = extras._publish_unit, threading.Event(), threading.Event()

        def slow(folder, name, body, previous):
            publish(folder, name, body, previous)
            written.set()
            self.assertTrue(release.wait(10))

        with patch.object(extras, "_publish_unit", side_effect=slow), ThreadPoolExecutor(2) as pool:
            install = pool.submit(extras.timer, "install")
            try:
                self.assertTrue(written.wait(10))
                self.assertLess(len(self.listing()), len(self.names))
                status = pool.submit(extras.timer, "status")
                with self.assertRaises(TimeoutError):
                    status.result(timeout=.3)
            finally:
                release.set()
            self.assertTrue(install.result(10)["installed"])
            self.assertEqual(status.result(10), {"active": True, "installed": True, "status": "active"})
        self.assertEqual(self.listing(), self.names)

    def test_status_during_remove_waits_until_the_units_are_gone(self):
        extras.timer("install")
        disabling, release = threading.Event(), threading.Event()

        def systemctl(command, **kwargs):
            if "disable" in command:
                disabling.set()
                self.assertTrue(release.wait(10))
            return subprocess.CompletedProcess([], 3, stdout="inactive\n")

        self.run_command.side_effect = systemctl
        with ThreadPoolExecutor(2) as pool:
            remove = pool.submit(extras.timer, "remove")
            try:
                self.assertTrue(disabling.wait(10))
                status = pool.submit(extras.timer, "status")
                with self.assertRaises(TimeoutError):
                    status.result(timeout=.3)
            finally:
                release.set()
            self.assertFalse(remove.result(10)["installed"])
            self.assertEqual(status.result(10), {"active": False, "installed": False, "status": "inactive"})
        self.assertEqual(self.listing(), [])

    def test_many_status_requests_at_once_all_answer(self):
        extras.timer("install")
        with ThreadPoolExecutor(8) as pool:
            replies = list(pool.map(extras.timer, ["status"] * 24))
        self.assertEqual(replies, [{"active": True, "installed": True, "status": "active"}] * 24)

    @unittest.skipIf(os.geteuid() == 0, "root reads any folder")
    def test_unreadable_folder_is_an_error_reply_for_every_action(self):
        extras.timer("install")
        self.run_command.reset_mock()
        self.root.chmod(0)
        self.addCleanup(self.root.chmod, 0o700)
        for action in ("status", "install", "remove"):
            code, reply, _ = run_main("timer", action)
            self.assertEqual((code, list(reply)), (1, ["error"]), action)
        self.run_command.assert_not_called()
        self.root.chmod(0o700)
        self.assertEqual(self.listing(), self.names)

    def test_missing_folder_is_reported_and_never_created_by_status_or_remove(self):
        self.root.rmdir()
        self.root.parent.rmdir()
        self.config.rmdir()
        for action in ("status", "remove"):
            self.assertEqual(extras.timer(action), {"active": False, "installed": False, "status": "unavailable"})
        self.assertFalse(self.config.exists())
        self.run_command.assert_not_called()

    def test_file_in_place_of_the_folder_is_refused_and_untouched(self):
        self.root.rmdir()
        self.root.write_text("not a folder")
        for action in ("status", "install", "remove"):
            code, reply, _ = run_main("timer", action)
            self.assertEqual((code, list(reply)), (1, ["error"]), action)
        self.assertEqual(self.root.read_text(), "not a folder")
        self.run_command.assert_not_called()

    def test_folder_writable_by_others_is_refused(self):
        for mode in (0o770, 0o707, 0o777):
            self.root.chmod(mode)
            for action in ("status", "install", "remove"):
                with self.subTest(mode=oct(mode), action=action), self.assertRaisesRegex(ValueError, "private"):
                    extras.timer(action)
        self.assertEqual(self.listing(), [])
        self.run_command.assert_not_called()

    def test_relative_or_dotted_configuration_home_is_refused(self):
        for value in ("relative-config", str(self.home / "a/../config")):
            with patch.dict(os.environ, XDG_CONFIG_HOME=value):
                for action in ("status", "install", "remove"):
                    with self.subTest(value=value, action=action), self.assertRaisesRegex(ValueError, "absolute"):
                        extras.timer(action)
        self.assertFalse(Path("relative-config").exists())
        self.assertFalse((self.home / "a").exists())
        self.run_command.assert_not_called()

    def test_failed_enable_leaves_a_set_that_install_and_remove_still_own(self):
        def systemctl(command, **kwargs):
            if "enable" in command:
                raise subprocess.CalledProcessError(1, command)
            return subprocess.CompletedProcess([], 3, stdout="inactive\n")

        self.run_command.side_effect = systemctl
        code, reply, _ = run_main("timer", "install")
        self.assertEqual((code, list(reply)), (1, ["error"]))
        self.assertEqual(self.listing(), self.names)
        self.assertEqual(extras.timer("status"), {"active": False, "installed": True, "status": "inactive"})
        inodes = {p.name: p.stat().st_ino for p in self.root.iterdir()}
        self.run_command.side_effect = None
        self.assertTrue(extras.timer("install")["active"])
        self.assertEqual(inodes, {p.name: p.stat().st_ino for p in self.root.iterdir()})
        extras.timer("remove")
        self.assertEqual(self.listing(), [])

    def test_write_failure_mid_install_leaves_no_temporary_file_and_can_be_retried(self):
        sync, calls = os.fsync, []

        def failing(fd):
            calls.append(fd)
            if len(calls) == 3:
                raise OSError(errno.EIO, "I/O error")
            return sync(fd)

        with patch.object(extras.os, "fsync", side_effect=failing), self.assertRaises(OSError):
            extras.timer("install")
        left = self.listing()
        self.assertEqual(len(left), 2)
        self.assertFalse([name for name in left if name.startswith(".")])
        self.run_command.assert_not_called()
        self.assertTrue(extras.timer("install")["installed"])
        self.assertEqual(self.listing(), self.names)

    def test_timeout_and_missing_systemctl_are_error_replies(self):
        for failure in (subprocess.TimeoutExpired("systemctl", 20), FileNotFoundError("systemctl")):
            self.run_command.side_effect = failure
            for action in ("status", "install"):
                code, reply, _ = run_main("timer", action)
                self.assertEqual((code, list(reply)), (1, ["error"]), (failure, action))
                self.assertNotIn("systemctl", reply["error"])

    def test_oversized_environment_is_refused_before_any_write(self):
        long_path = os.pathsep.join("/opt/%04d/" % i + "x" * 200 for i in range(400))
        with patch.dict(os.environ, PATH=long_path):
            for action in ("install", "status", "remove"):
                with self.subTest(action=action), self.assertRaisesRegex(ValueError, "64 KiB"):
                    extras.timer(action)
        self.assertEqual(self.listing(), [])
        self.run_command.assert_not_called()

    def test_hostile_path_and_location_cannot_add_unit_lines_or_specifiers(self):
        plain = extras.unit_files()
        hostile = os.pathsep.join(["/opt/a%b", "/x\nExecStartPre=/bin/evil", "relative/bin", "",
                                   '/q"uote', "/dollar$HOME", "/back\\slash", "/caf\u00e9"])
        where = Path('/srv/pl ug$HOME%h"in\nExecStopPost=/bin/evil')
        with patch.dict(os.environ, PATH=hostile), patch.object(extras, "ROOT", where):
            units = extras.unit_files()
            keys = lambda text: [line.partition("=")[0] for line in text.splitlines()]
            for name, text in units.items():
                with self.subTest(name=name):
                    self.assertEqual(keys(text), keys(plain[name]))
                    self.assertIsNone(re.search(r"(?<!%)%(?!%)", text.replace("%%", "")))
            service = units[extras.UNIT + ".service"]
            self.assertNotIn("relative/bin", service)
            start = next(line for line in service.splitlines() if line.startswith("ExecStart="))
            self.assertIn('$$HOME%%h\\"in\\nExecStopPost=/bin/evil/extras.py" tick', start)
            self.assertIsNone(re.search(r"(?<!\$)\$(?!\$)", start.replace("$$", "")))
            # The set is still recognised as ours: a second install changes nothing.
            extras.timer("install")
            inodes = {p.name: p.stat().st_ino for p in self.root.iterdir()}
            extras.timer("install")
            self.assertEqual(inodes, {p.name: p.stat().st_ino for p in self.root.iterdir()})
            extras.timer("remove")
        self.assertEqual(self.listing(), [])


class Packages(unittest.TestCase):
    def setUp(self):
        self.run_command = self.enterContext(patch("subprocess.run"))
        self.run_command.return_value = subprocess.CompletedProcess([], 0, stdout="python-ytmusicapi 1.10.3-1\n",
                                                                    stderr="")

    def test_plan_for_the_music_library_asks_pacman_without_privileges(self):
        plan = toolbox.run({"action": "plan", "package": "python-ytmusicapi"})
        self.run_command.assert_called_once()
        command = self.run_command.call_args.args[0]
        self.assertEqual(command, ["/usr/bin/pacman", "-Sp", "--needed", "--print-format", "%n %v", "--",
                                   "python-ytmusicapi"])
        self.assertEqual(self.run_command.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(plan, {"package": "python-ytmusicapi", "packages": "python-ytmusicapi 1.10.3-1",
                                "command": "/usr/bin/pkexec /usr/bin/pacman -S --needed --noconfirm -- "
                                           "python-ytmusicapi"})

    def test_near_misses_and_odd_types_never_reach_a_process(self):
        odd = ["python-ytmusicapi ", " python-ytmusicapi", "Python-Ytmusicapi", "python-ytmusicapi\n",
               "python-ytmusicapi\x00", "ytmusicapi", "python-ytmusicapi python-evil", "-U", "", None, 0, True,
               ["python-ytmusicapi"], {"python-ytmusicapi": 1}, ("python-ytmusicapi",), "whisper-cli", "node"]
        for action in ("plan", "install"):
            for package in odd:
                with self.subTest(action=action, package=package), self.assertRaises((ValueError, TypeError)):
                    toolbox.run({"action": action, "package": package})
            with self.assertRaises(KeyError):
                toolbox.run({"action": action})
        self.run_command.assert_not_called()

    def test_every_package_the_health_section_offers_is_installable_and_nothing_else(self):
        health = (ROOT / "omarchy/Health.qml").read_text()
        offered = set(re.findall(r'^\s*add\(.*"([a-z0-9-]+)"(?:, true)?\)\s*$', health, re.M))
        self.assertIn("python-ytmusicapi", offered)
        self.assertGreaterEqual(len(offered), 7)
        for package in offered:
            self.assertEqual(toolbox.package_command(package)[-2:], ["--", package])
        self.assertEqual(offered, set(toolbox.DEPENDENCIES.values()) - {"yt-dlp"} | toolbox.LIBRARIES)
        # A library has no program, so the doctor must not list it as one.
        with patch("engine.doctor", return_value={}):
            listed = toolbox.run({"action": "doctor"})["packages"]
        self.assertFalse(toolbox.LIBRARIES & {row["package"] for row in listed})

    def test_plan_output_is_bounded_and_an_empty_plan_is_an_error(self):
        self.run_command.return_value.stdout = "p 1\n" * 5000
        self.assertEqual(len(toolbox.run({"action": "plan", "package": "python-ytmusicapi"})["packages"]), 4096)
        self.run_command.return_value.stdout = " \n"
        with self.assertRaisesRegex(ValueError, "No new packages"):
            toolbox.run({"action": "plan", "package": "python-ytmusicapi"})
        self.run_command.return_value = subprocess.CompletedProcess([], 1, stdout="x 1", stderr="e" * 5000 + "end")
        with self.assertRaises(ValueError) as caught:
            toolbox.run({"action": "plan", "package": "python-ytmusicapi"})
        self.assertEqual((len(str(caught.exception)), str(caught.exception)[-3:]), (400, "end"))

    def test_install_failure_text_survives_bad_bytes_and_is_bounded(self):
        self.run_command.return_value = subprocess.CompletedProcess(
            [], 1, stderr=b"\xff\xfe" + "fehlgeschlagen \u00fc".encode("latin-1") * 100 + b" target not found\n")
        with self.assertRaises(ValueError) as caught:
            toolbox.run({"action": "install", "package": "python-ytmusicapi"})
        message = str(caught.exception)
        self.assertTrue(message.endswith("target not found"))
        self.assertLessEqual(len(message), 400)
        self.assertEqual(self.run_command.call_args.args[0][:2], ["/usr/bin/pkexec", "/usr/bin/pacman"])
        self.assertEqual(self.run_command.call_args.kwargs["timeout"], 900)


class PackageRequests(unittest.TestCase):
    """The request reader itself. Only requests that are refused before any program runs."""

    def ask(self, raw):
        with tempfile.TemporaryDirectory() as home:
            env = {"HOME": home, "XDG_STATE_HOME": home, "PATH": os.defpath}
            proc = subprocess.run([sys.executable, str(ROOT / "toolbox.py")], input=raw, env=env,
                                  capture_output=True, timeout=30)
        return proc.returncode, proc.stdout, proc.stderr

    def test_malformed_requests_answer_with_one_error_line(self):
        requests = [b"", b"null", b"[]", b'"install"', b"{", b"\xff", b'{"action": "plan"}',
                    b'{"action": "install", "package": ["python-ytmusicapi"]}',
                    b'{"action": "install", "package": "python-ytmusicapi "}',
                    b'{"action": "plan", "package": {"python-ytmusicapi": 1}}',
                    b"[" * 100000, b" " * (2 * toolbox.LIMIT + 1)]
        for raw in requests:
            with self.subTest(raw=raw[:40]):
                code, out, err = self.ask(raw)
                self.assertEqual(code, 1)
                self.assertEqual(err, b"")
                reply = json.loads(out)
                self.assertEqual(list(reply), ["error"])
                self.assertLessEqual(len(reply["error"]), 400)

    def test_error_text_built_from_the_request_is_cut(self):
        code, out, err = self.ask(b'{"action": "preview", "file": "/' + b"a" * 5000 + b'", "options": {}}')
        reply = json.loads(out)
        self.assertEqual((code, err, list(reply), len(reply["error"])), (1, b"", ["error"], 400))


class EngineUpdates(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=self.home, XDG_STATE_HOME=self.home, PATH=self.home))
        self.fetch = self.enterContext(patch("engine._fetch", side_effect=AssertionError("no network")))
        self.install = self.enterContext(patch("engine.install", side_effect=AssertionError("no install")))

    def channels(self, **records):
        with engine._edit() as state:
            state.update(records)

    def test_check_time_from_a_clock_that_ran_ahead_does_not_stop_updates(self):
        ahead = engine.time.time() + 10 * 365 * 86400
        self.channels(nightly={"auto": True, "checked": ahead})
        latest = {"channel": "nightly", "version": None, "available": False, "notes": ""}
        with patch("engine.check", return_value=latest) as check:
            self.assertEqual(engine.update_all(), {"updates": {"nightly": latest}, "ok": True})
            # The corrected time is stored, so the daily limit applies again.
            self.assertEqual(engine.update_all(), {"updates": {}, "ok": True})
        check.assert_called_once_with("nightly")
        self.assertLess(engine._state()["nightly"]["checked"], ahead)

    def test_one_failing_channel_does_not_stop_the_others(self):
        self.channels(nightly={"auto": True}, stable={"auto": True}, master={"auto": False},
                      custom={"path": "/usr/bin/true", "auto": True})

        def check(channel):
            if channel == "nightly":
                raise TimeoutError("temporarily down")
            return {"channel": channel, "version": None, "available": False, "notes": ""}

        with patch("engine.check", side_effect=check) as called:
            result = engine.update_all()
        self.assertEqual(sorted(c.args[0] for c in called.call_args_list), ["nightly", "stable"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["updates"]["nightly"], {"error": "temporarily down"})
        self.assertFalse(result["updates"]["stable"]["available"])
        self.install.assert_not_called()

    def test_damaged_settings_stop_the_timer_run_with_a_reply_not_a_traceback(self):
        root = engine._root()
        self.channels(nightly={"auto": True})
        for raw in (b"{", b"[]", b'{"nightly": {"auto": "yes"}}', b'{"nightly": {"checked": "now"}}',
                    b'{"zip": {}}', b"\xff"):
            (root / "channels.json").write_bytes(raw)
            with self.subTest(raw=raw), patch.object(sys, "argv", ["engine.py", "update-all"]):
                out = io.StringIO()
                with redirect_stdout(out):
                    code = engine.main()
                reply = json.loads(out.getvalue())
                self.assertEqual((code, reply["ok"]), (1, False))
                self.assertIn("channels.json", reply["error"])
                self.assertEqual((root / "channels.json").read_bytes(), raw)
        self.fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
