"""Queue commands against the real discard helper, real process groups and the real CLI.

Only paused and finished jobs reach the CLI, so no worker and no downloader ever starts.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import jobs
import json_command


ROOT = Path(__file__).resolve().parents[1]
URL = "https://example.org/media/"


class RobustDiscard(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dest = directory.name
        self.root = Path(self.dest) / "madn.ytdlp"
        # Without a search path no downloader could start even if a job were queued by mistake.
        self.env = dict(os.environ, XDG_STATE_HOME=self.dest, HOME=self.dest, PATH=self.dest)
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=self.dest, HOME=self.dest))
        # Never start a detached worker from these tests.
        self.enterContext(patch.object(jobs, "_claim", return_value=False))
        jobs.dispatch("settings")
        start = jobs._helper

        def helper(*args, **kwargs):
            process = start(*args, **kwargs)
            self.addCleanup(process.wait, 20)
            return process

        self.enterContext(patch.object(jobs, "_helper", helper))

    def add(self, name="a", dest=None, **options):
        return jobs.dispatch("add", url=URL + name, options=dict(dest=dest or self.dest, **options))["id"]

    def stored(self):
        with closing(jobs._connect(self.root)) as db:
            return {job["id"]: job for _, job in jobs._rows(db)}

    def edit(self, job_id, **fields):
        with closing(jobs._connect(self.root)) as db, db:
            job = jobs._get(db, job_id)
            job.update(fields)
            jobs._save(db, job)
        return job

    def leader(self, code):
        """A session leader that reports when it is set up."""
        ready = Path(self.dest) / f"ready-{time.monotonic_ns()}"
        process = subprocess.Popen(
            [sys.executable, "-c", code + f"\nopen({str(ready)!r}, 'w').close()\nimport time\ntime.sleep(30)"],
            start_new_session=True)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        deadline = time.monotonic() + 10
        while not ready.exists():
            if process.poll() is not None or time.monotonic() >= deadline:
                self.fail("process group did not start")
            time.sleep(.02)
        return process

    def scratch(self, job_id, group="native", files=(".part",)):
        job = self.stored()[job_id]
        path, identity = jobs._prepare_scratch(job, group)
        fd = os.open(path, jobs._DIR_FLAGS)
        try:
            identity["key"] = jobs._scratch_key(os.fstat(fd))
        finally:
            os.close(fd)
        for name in files:
            (path / ("clip" + name)).write_text("partial")
        identities = dict(job.get("scratch_identity", {}), **{group: identity})
        self.edit(job_id, scratch_identity=identities)
        return path

    def wait_gone(self, path):
        deadline = time.monotonic() + 10
        while path.exists():
            if time.monotonic() >= deadline:
                self.fail(f"{path} was not removed: {list(path.iterdir())}")
            time.sleep(.05)

    def cli(self, *args, wrapped=False):
        argv = [sys.executable, "-I", "-S", "json_command.py", "main.py"] if wrapped else [sys.executable, "main.py"]
        return subprocess.Popen([*argv, *args], env=self.env, cwd=ROOT, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def reply(self, process):
        out, err = process.communicate(timeout=20)
        self.assertNotIn(b"Traceback", err)
        self.assertEqual(len(out.splitlines()), 1, (out[:300], err[:300]))
        return process.returncode, json.loads(out)

    def test_group_that_ignores_the_stop_request_is_killed_before_its_files_go(self):
        stubborn = self.leader("import signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)")
        running = self.add("running")
        folder = self.scratch(running, files=(".part", ".f251.webm"))
        self.edit(running, status="running", boot=jobs.BOOT, pid=stubborn.pid,
                  start_ticks=jobs._identity(stubborn.pid))
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 1})
        # No worker is left to stop the group. The helper does it, then removes the files.
        self.assertEqual(stubborn.wait(timeout=10), -signal.SIGKILL)
        self.wait_gone(folder)
        self.assertEqual(self.stored(), {})

    def test_hostile_records_neither_stop_the_helper_nor_widen_what_it_removes(self):
        bystander = self.leader("")
        odd = Path(self.dest) / "odd \u697d\U0001f3a7 'x' (y)"
        odd.mkdir()
        outside = Path(self.dest) / "outside"
        outside.mkdir()
        (outside / "clip.part").write_text("unrelated")
        ids = [self.add(name) for name in "abcdef"] + [self.add("g", dest=str(odd))]
        folders = [self.scratch(job_id) for job_id in ids]
        records = [jobs._abandoned(self.stored()[job_id]) for job_id in ids]
        # 0: a finished file still inside the folder. 1: a path that is no text.
        (folders[0] / "clip.mp4").write_text("finished")
        records[0]["path"] = str(folders[0] / "clip.mp4")
        records[1]["path"] = [1]
        # 2: another job's id. 3: another destination. 4: a folder swapped for a link.
        records[2]["id"] = ids[3]
        records[3]["options"] = {"dest": str(outside)}
        folders[4].rename(outside / "moved")
        folders[4].symlink_to(outside / "moved", target_is_directory=True)
        # 5: an honest record whose folder holds links out of it, and a recycled process id.
        (folders[5] / "sub").symlink_to(outside, target_is_directory=True)
        (folders[5] / "link.part").symlink_to(outside / "clip.part")
        (folders[5] / "deep").mkdir()
        (folders[5] / "deep" / "clip.part-Frag7").write_text("partial")
        records[5].update(boot=jobs.BOOT, pid=bystander.pid, start_ticks="-1")
        junk = [5, None, "text", [], {}, {"id": 5}, {"id": ids[6]}, {"id": "../outside", "options": {"dest": self.dest},
                                                                      "scratch_identity": {"native": [1, 2]}},
                {"id": ids[6], "options": "text", "scratch_identity": []},
                {"id": ids[6], "options": {"dest": self.dest}, "scratch_identity": {"native": {"suffix": "../outside",
                                                                                               "token": "x"}}},
                {"id": ids[6], "boot": jobs.BOOT, "pid": [bystander.pid], "start_ticks": {}, "options": {}},
                {"id": ids[6], "boot": jobs.BOOT, "pid": -bystander.pid, "start_ticks": "1", "options": {}},
                {"id": ids[6], "boot": jobs.BOOT, "pid": 1, "start_ticks": jobs._identity(1) or "1", "options": {}}]
        helper = jobs._helper("--discard", junk + records, subprocess.DEVNULL)
        self.assertEqual(helper.wait(timeout=20), 0)
        # The last record, under a folder with an awkward name, was still served.
        self.assertFalse(folders[6].exists())
        self.assertFalse((folders[5] / "clip.part").exists())
        self.assertFalse((folders[5] / "deep").exists())
        self.assertEqual(sorted(p.name for p in folders[5].iterdir() if not p.name.startswith(".owner-")),
                         ["link.part", "sub"])
        for kept in (folders[0] / "clip.part", folders[0] / "clip.mp4", folders[1] / "clip.part",
                     folders[2] / "clip.part", folders[3] / "clip.part", outside / "moved" / "clip.part"):
            self.assertTrue(kept.exists(), kept)
        self.assertEqual((outside / "clip.part").read_text(), "unrelated")
        self.assertIsNone(bystander.poll())

    def test_a_helper_request_that_is_no_list_fails_closed(self):
        job_id = self.add("a")
        folder = self.scratch(job_id)
        record = jobs._abandoned(self.stored()[job_id])
        # A single record is not a list of records. Nothing is guessed from it.
        helpers = [jobs._helper("--discard", request, subprocess.DEVNULL) for request in (record, 7, None, "text")]
        for helper in helpers:
            helper.wait(timeout=20)
        self.assertTrue((folder / "clip.part").exists())

    def test_racing_cli_takes_return_the_request_once(self):
        job_id = self.add("clip?list=1&t=2", quality=720)
        jobs.dispatch("pause", job_id=job_id)
        replies = [self.reply(process) for process in [self.cli("take", job_id) for _ in range(6)]]
        won = [reply for code, reply in replies if code == 0]
        self.assertEqual(len(won), 1, replies)
        self.assertEqual((won[0]["id"], won[0]["url"], won[0]["status"]), (job_id, URL + "clip?list=1&t=2", "paused"))
        self.assertEqual(won[0]["options"], {"dest": self.dest, "quality": 720})
        self.assertEqual({(code, reply.get("error")) for code, reply in replies if code}, {(1, "No such job")})
        self.assertEqual(self.stored(), {})

    def test_cli_take_of_the_largest_request_fits_the_reply_budget(self):
        job_id = self.add("big")
        jobs.dispatch("pause", job_id=job_id)
        base = len(json.dumps(dict(self.stored()[job_id], paths=[], title="")))
        # Every character of this title takes twelve bytes in the reply.
        title = "\U0001f3a7" * ((jobs.MAX_TAKEN - base) // 12)
        self.edit(job_id, title=title, paths=["/" + "p" * 4000] * 2000)
        process = self.cli("take", job_id, wrapped=True)
        out, _ = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0, out[:300])
        self.assertLess(len(out), json_command.MAX_OUTPUT)
        taken = json.loads(out)
        self.assertEqual((taken["id"], taken["title"], taken["paths"], taken["url"], taken["options"]),
                         (job_id, title, [], URL + "big", {"dest": self.dest}))
        self.assertNotIn("summary", taken)
        self.assertEqual(self.stored(), {})
        # One character more and the request stays in the queue, whole.
        other = self.add("bigger")
        jobs.dispatch("pause", job_id=other)
        base = len(json.dumps(dict(self.stored()[other], paths=[], title="")))
        self.edit(other, title="x" * (jobs.MAX_TAKEN - base + 1))
        _, reply = self.reply(self.cli("take", other, wrapped=True))
        self.assertEqual(reply, {"error": "Job is too large to edit"})
        self.assertEqual(list(self.stored()), [other])

    def test_cli_retry_rejects_hostile_patches_without_touching_the_job(self):
        job_id = self.add("a", quality=720)
        folder = self.scratch(job_id)
        self.edit(job_id, status="failed", finished=time.time(), error="offline")
        before = self.stored()
        patches = ['{"dest":' + "[" * 50000, '{"dest":' + "[" * 3000 + "]" * 3000 + "}", '{"quality": NaN}',
                   '{"quality": 1e999}', '{"dest": "/tmp", "dest": "relative"}', '{"": 1}', "{} {}", "",
                   b'{"bogus\xff": 1}', b'{"dest": "relative-\xff"}', '{"dest": "/x\\u0000y"}',
                   '{"dest": "\\ud800"}', '{"quality": ' + "9" * 5000 + "}"]
        for process in [self.cli("retry", job_id, "--options", patch_) for patch_ in patches]:
            code, reply = self.reply(process)
            self.assertEqual(code, 1, reply)
            self.assertTrue(reply["error"])
        self.assertEqual(self.stored(), before)
        time.sleep(.3)
        self.assertTrue((folder / "clip.part").exists())


if __name__ == "__main__":
    unittest.main()
