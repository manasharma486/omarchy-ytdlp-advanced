"""Queue commands of the single-screen panel: clear-queue, take and retry with an options patch.

In-process, with the real option validator and real process groups. No worker, network or desktop.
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
import main


URL = "https://example.org/media/"


class QueueCommands(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dest = directory.name
        self.root = Path(self.dest) / "madn.ytdlp"
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=self.dest))
        # Never start a detached worker from these tests.
        self.enterContext(patch.object(jobs, "_claim", return_value=False))
        jobs.dispatch("settings")

    def add(self, name="a", **options):
        return jobs.dispatch("add", url=URL + name, options=dict(dest=self.dest, **options))["id"]

    def stored(self):
        with closing(jobs._connect(self.root)) as db:
            return {job["id"]: job for _, job in jobs._rows(db)}

    def edit(self, job_id, **fields):
        with closing(jobs._connect(self.root)) as db, db:
            job = jobs._get(db, job_id)
            job.update(fields)
            jobs._save(db, job)
        return job

    def leader(self, code="import time; time.sleep(30)"):
        process = subprocess.Popen([sys.executable, "-c", code], start_new_session=True)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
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

    # clear-queue

    def test_clear_queue_removes_only_pending_jobs(self):
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 0})
        finished = [self.add(str(i)) for i in range(3)]
        jobs.dispatch("cancel", job_id=finished[0])
        self.edit(finished[1], status="completed", finished=time.time())
        self.edit(finished[2], status="failed", finished=time.time(), error="offline")
        queued, paused, running = [self.add(str(i)) for i in range(3, 6)]
        jobs.dispatch("pause", job_id=paused)
        self.edit(running, status="running")
        with closing(jobs._connect(self.root)) as db, db:
            db.execute("INSERT INTO jobs VALUES ('damaged', 99, 'not json')")
        history = {key: job for key, job in self.stored().items() if key in finished}
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 3})
        self.assertEqual(self.stored(), history)
        stats = jobs.dispatch("stats")
        self.assertEqual((stats["total"], stats["queued"], stats["paused"], stats["active"]), (3, 0, 0, 0))
        page = jobs.dispatch("list", section="queue")
        self.assertEqual((page["items"], page["pending"], page["busy"], page["history"]), ([], 0, False, 3))
        with closing(jobs._connect(self.root)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0], 4)
        for job_id in (queued, paused, running):
            for command in ("retry", "resume", "cancel", "take", "get"):
                with self.assertRaisesRegex(ValueError, "No such job"):
                    jobs.dispatch(command, job_id=job_id)
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 0})

    def test_clear_queue_signals_only_verified_process_groups(self):
        current, stale = self.leader(), self.leader()
        running, reused = self.add("running"), self.add("reused")
        self.edit(running, status="running", boot=jobs.BOOT, pid=current.pid,
                  start_ticks=jobs._identity(current.pid))
        # A new process reusing a recorded PID has another start time.
        self.edit(reused, status="running", boot=jobs.BOOT, pid=stale.pid, start_ticks="-1")
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 2})
        self.assertEqual(current.wait(timeout=5), -signal.SIGTERM)
        time.sleep(.2)
        self.assertIsNone(stale.poll())
        self.assertEqual(self.stored(), {})

    def test_clear_queue_frees_capacity_and_rolls_back_as_a_whole(self):
        with patch.object(jobs, "MAX_PENDING", 2):
            self.add("a"), self.add("b")
            with self.assertRaisesRegex(ValueError, "Queue limit"):
                self.add("c")
            before = self.stored()
            with patch.object(jobs, "_signal", side_effect=RuntimeError("interrupted")):
                self.edit(next(iter(before)), status="running")
                before = self.stored()
                with self.assertRaises(RuntimeError):
                    jobs.dispatch("clear-queue")
            self.assertEqual(self.stored(), before)
            self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 2})
            self.add("c"), self.add("d")
        self.assertEqual(len(self.stored()), 2)

    def test_clear_queue_and_take_discard_recorded_partial_files(self):
        cleared, taken, kept, cancelled = [self.add(name, auto_recover=True) for name in "abcd"]
        gone = [self.scratch(cleared, "native", (".part", ".f137.mp4", ".part-Frag3")),
                self.scratch(cleared, "aria2", (".mp4.aria2",)), self.scratch(taken)]
        mixed = self.scratch(kept, "native", (".part", ".notes.txt"))
        outside = Path(self.dest) / "outside.part"
        outside.write_text("unrelated")
        (mixed / "link.part").symlink_to(outside)
        untouched = self.scratch(cancelled)
        jobs.dispatch("pause", job_id=taken)
        jobs.dispatch("cancel", job_id=cancelled)
        unrecorded = Path(self.dest) / f".madn-{cleared}-native"
        unrecorded.mkdir()
        (unrecorded / "clip.part").touch()
        self.assertEqual(jobs.dispatch("take", job_id=taken)["id"], taken)
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 2})
        for path in gone:
            self.wait_gone(path)
        deadline = time.monotonic() + 10
        while (mixed / "clip.part").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        # Only recognised partial files inside a verified folder are removed.
        self.assertEqual(sorted(p.name for p in mixed.iterdir() if not p.name.startswith(".owner-")),
                         ["clip.notes.txt", "link.part"])
        self.assertEqual(outside.read_text(), "unrelated")
        self.assertTrue((unrecorded / "clip.part").exists())
        # A cancelled job stays in history and keeps its partial data for a retry.
        self.assertTrue((untouched / "clip.part").exists())
        self.assertEqual(list(self.stored()), [cancelled])

    def test_discard_ignores_replaced_folders_and_foreign_requests(self):
        job_id = self.add("a", auto_recover=True)
        folder = self.scratch(job_id)
        record = jobs._abandoned(self.stored()[job_id])
        self.assertEqual(set(record), {"id", "path", "options", "scratch_identity"})
        self.assertEqual(record["options"], {"dest": self.dest})
        moved = Path(self.dest) / "moved"
        folder.rename(moved)
        folder.mkdir(mode=0o700)
        (folder / "clip.part").touch()
        outside = Path(self.dest) / "elsewhere"
        outside.mkdir(mode=0o700)
        (outside / "clip.part").touch()
        for request in (record, dict(record, id="../elsewhere"),
                        dict(record, options={"dest": str(outside)}), dict(record, scratch_identity={"native": {}})):
            for group in ("native", "aria2", "../elsewhere"):
                try:
                    jobs._clear_scratch(request, group)
                except (OSError, ValueError, TypeError, KeyError):
                    pass
        self.assertTrue((folder / "clip.part").exists())
        self.assertTrue((moved / "clip.part").exists())
        self.assertTrue((outside / "clip.part").exists())
        self.assertIsNone(jobs._abandoned({"id": job_id, "options": {}}))

    def test_history_removal_discards_recorded_partial_files(self):
        removed, wiped, kept = [self.add(name) for name in "abc"]
        gone = [self.scratch(removed), self.scratch(wiped, "aria2", (".mp4.aria2", ".part"))]
        for job_id in (removed, wiped):
            self.edit(job_id, status="failed", finished=time.time(), error="offline")
        untouched = self.scratch(kept)
        jobs.dispatch("remove", job_id=removed)
        self.wait_gone(gone[0])
        self.assertTrue(gone[1].exists())
        self.assertEqual(jobs.dispatch("clear"), {"removed": 1})
        self.wait_gone(gone[1])
        # The queued job is no history row. Its folder is still needed.
        self.assertTrue((untouched / "clip.part").exists())
        self.assertEqual(list(self.stored()), [kept])

    def test_finished_rows_report_their_size_on_disk(self):
        whole, merged, lost, failed, waiting = [self.add(name) for name in "abcde"]
        video, audio = Path(self.dest) / "clip.mp4", Path(self.dest) / "clip.m4a"
        video.write_bytes(b"x" * 3000)
        audio.write_bytes(b"x" * 500)
        done = dict(status="completed", finished=time.time(), bytes=7)
        self.edit(whole, path=str(video), paths=[str(video)], **done)
        self.edit(merged, path=str(audio), paths=[str(video), str(audio), str(video)], **done)
        self.edit(lost, path=str(video) + ".gone", paths=[str(video), str(video) + ".gone"], **done)
        self.edit(failed, status="failed", finished=time.time(), path=str(video), bytes=7)
        rows = {row["id"]: row for row in jobs.dispatch("list", section="history")["items"]}
        # The stored count is the last stream's alone, so it is never shown as the size.
        self.assertEqual(rows[whole]["bytes"], 3000)
        self.assertEqual(rows[merged]["bytes"], 3500)
        for job_id in (lost, failed):
            self.assertNotIn("bytes", rows[job_id])
        self.assertNotIn("bytes", jobs.dispatch("list", section="queue")["items"][0])
        # A folder that does not answer leaves the rows without a size instead of holding the list up.
        started = time.monotonic()
        def stuck(*_):
            time.sleep(2)
            raise OSError("no answer")
        with patch.object(jobs.os, "stat", side_effect=stuck):
            page = jobs.dispatch("list", section="history")
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertFalse(any("bytes" in row for row in page["items"]))

    def test_history_cap_discards_recorded_partial_files(self):
        old, new = self.add("old"), self.add("new")
        folder = self.scratch(old)
        self.edit(old, status="failed", finished=1.0, error="offline")
        with closing(jobs._connect(self.root)) as db, db:
            db.execute("INSERT INTO jobs VALUES ('damaged', 99, 'not json')")
            records = []
            self.assertEqual(jobs._prune(db, 0, records), 1)
        self.assertEqual([record["id"] for record in records], [old])
        self.assertEqual(set(records[0]), {"id", "path", "options", "scratch_identity"})
        self.assertTrue((folder / "clip.part").exists())  # The caller discards after its commit.
        self.assertEqual(list(self.stored()), [new])

    def test_retry_to_another_destination_gives_up_the_old_folders(self):
        moved, stays = [self.add(name, auto_recover=True) for name in "ab"]
        old = [self.scratch(moved, "aria2", (".mp4.aria2", ".part")), self.scratch(moved)]
        resumable = self.scratch(stays)
        for job_id in (moved, stays):
            self.edit(job_id, status="failed", finished=time.time(), error="offline")
        other = Path(self.dest) / "Other"
        job = jobs.dispatch("retry", job_id=moved, options={"dest": str(other)})
        self.assertNotIn("scratch_identity", job)
        self.assertEqual(job["options"]["dest"], str(other))
        for path in old:
            self.wait_gone(path)
        # The same destination, also spelled out anew, keeps partial data for the retry.
        job = jobs.dispatch("retry", job_id=stays, options={"dest": self.dest, "browser": "firefox"})
        self.assertEqual(list(job["scratch_identity"]), ["native"])
        time.sleep(1.5)
        self.assertTrue((resumable / "clip.part").exists())

    def test_completion_clears_the_other_downloaders_folder_and_empty_subfolders(self):
        job_id = self.add("a")
        earlier = self.scratch(job_id, "aria2", (".mp4.aria2", ".part"))
        current = self.scratch(job_id, "native", ())
        (current / "Channel - A" / "deep").mkdir(parents=True)
        job = self.stored()[job_id]
        request = dict(id=job_id, path=str(Path(self.dest) / "done.mp4"), status="completed", group="native",
                       options={"dest": self.dest}, scratch_identity=job["scratch_identity"])
        # A retry with other options changed the downloader. No recovery switch was recorded.
        jobs._helper("--cleanup", dict(request, recovery=""), subprocess.DEVNULL).wait(timeout=10)
        self.assertFalse(current.exists())
        self.assertFalse(earlier.exists())
        # A stopped attempt gives back only an empty folder.
        earlier, current = self.scratch(job_id, "aria2"), self.scratch(job_id, "native", ())
        job = self.stored()[job_id]
        request.update(path="", status="stopped", scratch_identity=job["scratch_identity"])
        jobs._helper("--cleanup", request, subprocess.DEVNULL).wait(timeout=10)
        self.assertFalse(current.exists())
        self.assertTrue((earlier / "clip.part").exists())
        request.update(group="aria2")
        jobs._helper("--cleanup", request, subprocess.DEVNULL).wait(timeout=10)
        self.assertTrue((earlier / "clip.part").exists())

    def test_unusable_folder_is_taken_back(self):
        job_id = self.add("a")
        job = self.stored()[job_id]
        made = []
        with patch.object(jobs, "_owns_scratch", return_value=False):
            with self.assertRaisesRegex(ValueError, "Invalid transfer folder"):
                jobs._prepare_scratch(job, "native", made)
        self.assertEqual(len(made), 1)
        self.assertEqual([p.name for p in Path(self.dest).iterdir() if p.name.startswith(".madn-")], [])
        # Taking back never touches a folder that holds data.
        path, identity = jobs._prepare_scratch(job, "native", made)
        (path / "clip.part").touch()
        jobs._drop_unused_scratch(path, identity)
        self.assertTrue((path / "clip.part").exists())

    # take

    def test_take_only_queued_or_paused(self):
        queued, paused, running, done = [self.add(name, quality=720) for name in "abcd"]
        jobs.dispatch("pause", job_id=paused)
        self.edit(running, status="running")
        for status in jobs.TERMINAL:
            self.edit(done, status=status, finished=time.time())
            with self.assertRaisesRegex(ValueError, f"Cannot take a {status} job"):
                jobs.dispatch("take", job_id=done)
        with self.assertRaisesRegex(ValueError, "Cannot take a running job"):
            jobs.dispatch("take", job_id=running)
        with self.assertRaisesRegex(ValueError, "No such job"):
            jobs.dispatch("take", job_id="0" * 32)
        before = self.stored()
        taken = jobs.dispatch("take", job_id=queued)
        self.assertEqual(taken, before[queued])
        self.assertEqual((taken["url"], taken["options"]), (URL + "a", {"dest": self.dest, "quality": 720}))
        self.assertEqual(jobs.dispatch("take", job_id=paused)["status"], "paused")
        self.assertEqual(set(self.stored()), {running, done})
        with self.assertRaisesRegex(ValueError, "No such job"):
            jobs.dispatch("take", job_id=queued)

    def test_take_keeps_queue_order_and_returns_exact_request(self):
        ids = [self.add(str(i)) for i in range(4)]
        jobs.dispatch("take", job_id=ids[1])
        page = jobs.dispatch("list", section="queue")
        self.assertEqual([(row["id"], row["queueIndex"]) for row in page["items"]],
                         [(ids[0], 0), (ids[2], 1), (ids[3], 2)])
        jobs.dispatch("move", job_id=ids[3], direction="0")
        self.assertEqual([row["id"] for row in jobs.dispatch("list", section="queue")["items"]],
                         [ids[3], ids[0], ids[2]])
        # A large paused playlist record keeps its link and options through the CLI wrapper.
        self.edit(ids[0], status="paused", paths=["/" + "x" * 4000] * 40)
        with patch.object(main, "default_dest", return_value=self.dest):
            taken = main.run("take", job_id=ids[0])
        self.assertEqual((taken["url"], taken["options"], taken["paths"]), (URL + "0", {"dest": self.dest}, []))
        self.assertNotIn("summary", taken)
        self.edit(ids[2], title="x" * (jobs.MAX_TAKEN + 1))
        with self.assertRaisesRegex(ValueError, "too large"):
            jobs.dispatch("take", job_id=ids[2])
        self.assertEqual(set(self.stored()), {ids[2], ids[3]})

    # retry with an options patch

    def failed(self, **options):
        job_id = self.add("a", **options)
        self.edit(job_id, status="failed", finished=time.time(), error="Sign in to confirm your age",
                  access="login", progress=40, recovery="recovery")
        return job_id

    def test_retry_patch_merges_and_resets(self):
        job_id = self.failed(quality=1080, languages="en")
        job = jobs.dispatch("retry", job_id=job_id, options={"browser": "chromium", "languages": None})
        self.assertEqual(job["options"], {"dest": self.dest, "quality": 1080, "browser": "chromium"})
        self.assertEqual((job["status"], job["error"], job["access"], job["progress"], job["recovery"]),
                         ("queued", "", "unknown", 0, ""))
        self.assertEqual(self.stored()[job_id], job)
        # An empty patch validates the stored request and leaves it unchanged.
        self.edit(job_id, status="cancelled", finished=time.time())
        self.assertEqual(jobs.dispatch("retry", job_id=job_id, options={})["options"], job["options"])
        self.edit(job_id, status="completed", finished=time.time())
        self.assertEqual(jobs.dispatch("retry", job_id=job_id)["options"], job["options"])

    def test_retry_patch_rejects_invalid_and_internal_options(self):
        job_id = self.failed(quality=1080)
        before = self.stored()
        for patch_, message in (
                ({"bogus": True}, "Unknown download option"),
                ({"pid": 1}, "Unknown download option"),
                ({"scratch_identity": {"native": [0, 0]}}, "Unknown download option"),
                ({"status": "completed"}, "Unknown download option"),
                ({"options": {"browser": "chromium"}}, "Unknown download option"),
                ({"_browser": "chromium"}, "Unknown download option"),
                ({"playlist": "yes"}, "Expected boolean"),
                ({"engine": "preview"}, "Invalid engine"),
                ({"connections": 99}, "connections"),
                ({"profile": "Work"}, "Choose a browser"),
                ({"browser": "chromium\n--exec"}, "Invalid browser"),
                ({"dest": "relative/path"}, "absolute"),
                ({"mode": "exec"}, "Invalid mode"),
                ({"quality": float("nan")}, ""),
                ([], "object"), ("browser", "object")):
            with self.subTest(patch=patch_):
                with self.assertRaisesRegex(ValueError, message):
                    jobs.dispatch("retry", job_id=job_id, options=patch_)
                self.assertEqual(self.stored(), before)
        # Removing a required companion option is validated on the merged result.
        signed = self.failed(browser="chromium", profile="Work")
        with self.assertRaisesRegex(ValueError, "Choose a browser"):
            jobs.dispatch("retry", job_id=signed, options={"browser": None})
        self.assertEqual(self.stored()[signed]["status"], "failed")
        job = jobs.dispatch("retry", job_id=signed, options={"browser": None, "profile": None})
        self.assertEqual(job["options"], {"dest": self.dest})

    def test_retry_patch_needs_terminal_job_and_room(self):
        queued, paused, running = [self.add(name) for name in "abc"]
        jobs.dispatch("pause", job_id=paused)
        self.edit(running, status="running")
        before = self.stored()
        for job_id, status in ((queued, "queued"), (paused, "paused"), (running, "running")):
            for patch_ in ({"browser": "chromium"}, {"bogus": 1}, {}):
                with self.assertRaisesRegex(ValueError, f"Cannot retry a {status} job"):
                    jobs.dispatch("retry", job_id=job_id, options=patch_)
        with self.assertRaisesRegex(ValueError, "No such job"):
            jobs.dispatch("retry", job_id="missing", options={"browser": "chromium"})
        self.assertEqual(self.stored(), before)
        old = self.failed()
        before = self.stored()
        with patch.object(jobs, "MAX_PENDING", 3):
            with self.assertRaisesRegex(ValueError, "Queue limit"):
                jobs.dispatch("retry", job_id=old, options={"browser": "chromium"})
            self.assertEqual(self.stored(), before)
            jobs.dispatch("clear-queue")
            self.assertEqual(jobs.dispatch("retry", job_id=old, options={"browser": "chromium"})["status"], "queued")

    def test_retry_patch_detects_a_request_changed_during_validation(self):
        import download
        job_id = self.failed()
        original = download.build_args

        def racing(url, options):
            result = original(url, options)
            jobs.dispatch("retry", job_id=job_id)
            jobs.dispatch("cancel", job_id=job_id)
            self.edit(job_id, options={"dest": self.dest, "quality": 480})
            return result

        with patch.object(download, "build_args", racing):
            with self.assertRaisesRegex(ValueError, "changed"):
                jobs.dispatch("retry", job_id=job_id, options={"browser": "chromium"})
        self.assertEqual(self.stored()[job_id]["options"], {"dest": self.dest, "quality": 480})
        self.assertEqual(self.stored()[job_id]["status"], "cancelled")

    def test_cli_retry_patch_uses_default_destination_like_add(self):
        job_id = self.failed()
        with patch.object(main, "default_dest", return_value=self.dest + "/Videos"):
            job = main.run("retry", job_id=job_id, options={"dest": ""})
            self.assertEqual(job["options"]["dest"], self.dest + "/Videos")
            self.edit(job_id, status="failed")
            self.assertEqual(main.run("retry", job_id=job_id, options=None)["options"], job["options"])
        with patch.object(sys, "argv", ["main.py", "retry", job_id]):
            self.assertEqual(main.parse_args(), {"command": "retry", "job_id": job_id, "options": None})
        with patch.object(sys, "argv", ["main.py", "retry", job_id, "--options", '{"browser":"chromium"}']):
            self.assertEqual(main.parse_args()["options"], {"browser": "chromium"})
        for argv in (["retry", job_id, "--options", "[]"], ["retry", job_id, "--options", "null"],
                     ["take"], ["take", job_id, "--options", "{}"], ["clear-queue", job_id]):
            with patch.object(sys, "argv", ["main.py", *argv]), self.assertRaises(ValueError):
                main.parse_args()


if __name__ == "__main__":
    unittest.main()
