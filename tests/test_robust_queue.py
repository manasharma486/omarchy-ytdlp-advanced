"""Edge cases of the queue commands: damaged rows, exact limits, racing commands and handed-over folders.

In-process, with the real option validator. The discard helper is recorded
instead of started, so no test waits for a process. No worker, network or desktop.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import download
import jobs


URL = "https://example.org/media/"
IDENTITY = {"native": {"suffix": "1" * 32, "token": "2" * 32, "key": [1, 2]}}


class QueueCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dest = directory.name
        self.root = Path(self.dest) / "madn.ytdlp"
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=self.dest, HOME=self.dest))
        # Never start a detached worker or helper from these tests.
        self.enterContext(patch.object(jobs, "_claim", return_value=False))
        self.helper = self.enterContext(patch.object(jobs, "_helper"))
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

    def raw(self, pos, status="queued", key=None, **fields):
        key = key or f"{pos:032x}"
        job = dict(id=key, status=status, url=URL + str(pos), options={"dest": self.dest}, created=pos)
        job.update(fields)
        self.insert(key, pos, json.dumps(job))
        return key

    def insert(self, key, pos, data):
        with closing(jobs._connect(self.root)) as db, db:
            db.execute("INSERT INTO jobs VALUES (?,?,?)", (key, pos, data))

    def row_count(self):
        with closing(jobs._connect(self.root)) as db:
            return db.execute("SELECT count(*) FROM jobs").fetchone()[0]

    def discarded(self):
        """The records of every discard request, one list per started helper."""
        for call in self.helper.call_args_list:
            self.assertEqual(call.args[0], "--discard")
        return [call.args[1] for call in self.helper.call_args_list]

    def failed(self, name="a", **options):
        job_id = self.add(name, **options)
        self.edit(job_id, status="failed", finished=time.time(), error="offline")
        return job_id


class RobustQueue(QueueCase):
    # damaged rows

    def test_rows_with_damaged_options_still_list_and_can_be_dropped(self):
        waiting = [self.raw(n, options=value) for n, value in enumerate(("text", None, [1], 5))]
        done = [self.raw(10 + n, "completed", options=value, finished=10 + n)
                for n, value in enumerate(("text", None))]
        queue = jobs.dispatch("list", section="queue")
        self.assertEqual([row["id"] for row in queue["items"]], waiting)
        self.assertEqual({row["options"]["mode"] for row in queue["items"]}, {"video"})
        history = jobs.dispatch("list", section="history")
        self.assertEqual([row["id"] for row in history["items"]], done[::-1])
        # The rows stay manageable, so the user can get rid of them.
        self.assertEqual(jobs.dispatch("take", job_id=waiting[0])["options"], "text")
        self.assertEqual(jobs.dispatch("cancel", job_id=waiting[1])["status"], "cancelled")
        self.assertEqual(jobs.dispatch("remove", job_id=done[0])["id"], done[0])
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 2})
        self.assertEqual(jobs.dispatch("clear"), {"removed": 2})
        self.assertEqual(self.row_count(), 0)
        self.assertEqual(self.discarded(), [])

    def test_rows_with_wrongly_typed_fields_are_summarised_not_trusted(self):
        key = self.raw(1, "completed", url=5, title={"t": 1}, path=["x"], paths={"a": 1}, finished="soon",
                       error=7, speed_bps="fast", progress=None, options={"mode": ["a" * 500]}, access=[],
                       bytes="many")
        self.raw(2, "completed", path="/" + "p" * 5000, title="t" * 5000, finished=2)
        page = jobs.dispatch("list", section="history")
        rows = {row["id"]: row for row in page["items"]}
        row = rows[key]
        self.assertEqual((row["url"], row["title"], row["path"], row["error"], row["access"]), ("", "", "", "", ""))
        for field in ("finished", "speed_bps", "progress", "bytes"):
            self.assertNotIn(field, row)
        self.assertLessEqual(len(row["options"]["mode"]), 64)
        # A path is passed on whole or not at all. A title is only shortened.
        self.assertEqual((rows[f"{2:032x}"]["path"], len(rows[f"{2:032x}"]["title"])), ("", 512))
        json.dumps(page, allow_nan=False)
        self.assertEqual(jobs.dispatch("list", section="history", search="soon")["total"], 0)

    def test_absurd_speeds_never_break_the_listing(self):
        speeds = (9000000000000000000, 9000000000000000000, 1e30, "fast", -500, None, [4], 120.9)
        for n, speed in enumerate(speeds[:2]):
            self.raw(n, "running", speed_bps=speed, phase="downloading", progress=n)
        # Two whole numbers whose sum no longer fits a 64-bit integer.
        self.assertEqual(jobs.dispatch("list", section="queue")["rate"], 2 * 1024 ** 4)
        for n, speed in enumerate(speeds[2:], 2):
            self.raw(n, "running", speed_bps=speed, phase="downloading", progress=n)
        page = jobs.dispatch("list", section="queue")
        self.assertEqual((page["active"], len(page["items"])), (8, 8))
        self.assertIs(type(page["rate"]), int)
        # Three capped rows and the one sane row. Text, negative and missing speeds add nothing.
        self.assertEqual(page["rate"], 3 * 1024 ** 4 + 120)
        json.dumps(page, allow_nan=False)
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 8})
        self.assertEqual(jobs.dispatch("list", section="queue")["rate"], 0)

    def test_rows_without_their_own_identity_are_invisible_to_every_command(self):
        real = self.add("real")
        record = json.dumps(self.stored()[real])
        # A second row holding a copy of another job's record must not double it.
        for pos, (key, data) in enumerate((("copy", record), ("list", "[1]"), ("text", '"queued"'),
                                           ("torn", record[:-5]), ("empty", ""), ("null", "null"),
                                           ("nostatus", '{"id":"nostatus"}')), 50):
            self.insert(key, pos, data)
        page = jobs.dispatch("list", section="queue")
        self.assertEqual(([row["id"] for row in page["items"]], page["pending"], page["total"]), ([real], 1, 1))
        self.assertEqual(jobs.dispatch("stats")["total"], 1)
        self.assertEqual([job["id"] for job in jobs.dispatch("list")], [real])
        for key in ("copy", "list", "text", "torn", "empty", "null", "nostatus"):
            for command in ("take", "cancel", "remove", "retry", "pause"):
                with self.subTest(key=key, command=command), self.assertRaisesRegex(ValueError, "No such job"):
                    jobs.dispatch(command, job_id=key)
            with self.assertRaisesRegex(ValueError, "No such job"):
                jobs.dispatch("retry", job_id=key, options={"quality": 720})
        self.assertEqual(jobs.dispatch("take", job_id=real)["id"], real)
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 0})
        self.assertEqual(jobs.dispatch("clear"), {"removed": 0})
        self.assertEqual(self.row_count(), 7)
        # New work is still admitted behind the damaged rows.
        self.assertEqual(jobs.dispatch("list", section="queue", offset=0)["items"], [])
        added = self.add("next")
        self.assertEqual(list(self.stored()), [added])

    def test_reading_all_jobs_survives_a_queue_cleared_midway(self):
        for n in range(150):
            self.raw(n)
        with closing(jobs._connect(self.root)) as db:
            reader = jobs._rows(db)
            first = next(reader)[1]
            self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 150})
            late = self.add("late")
            rest = [job["id"] for _, job in reader]
        self.assertEqual(first["id"], f"{0:032x}")
        # Rows deleted since the page was read are skipped, never returned stale.
        self.assertLessEqual(set(rest), {late})

    # take

    def test_take_limit_is_exact_and_ignores_downloaded_paths(self):
        edge, over, bulky = [self.add(name) for name in "abc"]
        self.edit(over, scratch_identity=IDENTITY)
        base = len(json.dumps(dict(self.stored()[edge], paths=[], title="")))
        self.edit(edge, title="x" * (jobs.MAX_TAKEN - base))
        base = len(json.dumps(dict(self.stored()[over], paths=[], title="")))
        # Non-ASCII text counts with the size it has in the reply, not its length.
        self.edit(over, title="x" * (jobs.MAX_TAKEN - base - 11) + "\U0001f3a7")
        self.edit(bulky, status="paused", paths=["/" + "p" * 4000] * 2000)
        before = self.stored()
        with self.assertRaisesRegex(ValueError, "too large"):
            jobs.dispatch("take", job_id=over)
        # A refused request stays whole: its row, its state and its partial files.
        self.assertEqual(self.stored(), before)
        self.assertEqual(self.discarded(), [])
        taken = jobs.dispatch("take", job_id=edge)
        self.assertEqual(len(json.dumps(dict(taken, paths=[]))), jobs.MAX_TAKEN)
        self.assertEqual(taken, before[edge])
        self.assertEqual(jobs.dispatch("take", job_id=bulky)["url"], URL + "c")
        self.assertEqual(list(self.stored()), [over])
        # The oversized request can still be cancelled and removed.
        jobs.dispatch("cancel", job_id=over)
        self.assertEqual(self.discarded(), [])
        jobs.dispatch("remove", job_id=over)
        self.assertEqual([[record["id"] for record in records] for records in self.discarded()], [[over]])

    def test_take_frees_a_slot_and_pause_does_not(self):
        with patch.object(jobs, "MAX_PENDING", 2):
            first, second = self.add("a"), self.add("b")
            jobs.dispatch("pause", job_id=second)
            with self.assertRaisesRegex(ValueError, "Queue limit"):
                self.add("c")
            jobs.dispatch("take", job_id=second)
            third = self.add("c")
            with self.assertRaisesRegex(ValueError, "Queue limit"):
                self.add("d")
        self.assertEqual(list(self.stored()), [first, third])

    def test_racing_takes_hand_out_every_request_exactly_once(self):
        ids = [self.add(str(n)) for n in range(4)]
        for job_id in ids[::2]:
            jobs.dispatch("pause", job_id=job_id)
        for job_id in ids:
            self.edit(job_id, scratch_identity=IDENTITY)
        start = threading.Barrier(16)

        def take(job_id):
            start.wait(timeout=10)
            try:
                return jobs.dispatch("take", job_id=job_id)["id"]
            except ValueError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(take, ids * 4))
        self.assertEqual(sorted(r for r in results if r in ids), sorted(ids))
        self.assertEqual({r for r in results if r not in ids}, {"No such job"})
        # Each request's partial files are handed over once, by the command that won.
        self.assertEqual(sorted(record["id"] for records in self.discarded() for record in records), sorted(ids))
        self.assertEqual(self.stored(), {})

    def test_racing_take_clear_and_add_account_for_every_request(self):
        with patch.object(jobs, "MAX_PENDING", 12):
            ids = [self.add(str(n)) for n in range(12)]
            start = threading.Barrier(13)

            def run(command, **kwargs):
                start.wait(timeout=10)
                try:
                    return jobs.dispatch(command, **kwargs)
                except ValueError as error:
                    return str(error)

            with ThreadPoolExecutor(max_workers=13) as pool:
                takes = [pool.submit(run, "take", job_id=job_id) for job_id in ids[:6]]
                adds = [pool.submit(run, "add", url=URL + f"new{n}", options={"dest": self.dest}) for n in range(6)]
                cleared = pool.submit(run, "clear-queue").result()["removed"]
                taken = [job.result() for job in takes]
                added = [job.result() for job in adds]
        won = {job["id"] for job in taken if isinstance(job, dict)}
        self.assertEqual({job for job in taken if not isinstance(job, dict)} - {"No such job"}, set())
        admitted = {job["id"] for job in added if isinstance(job, dict)}
        for refusal in (job for job in added if not isinstance(job, dict)):
            self.assertIn("Queue limit", refusal)
        remaining = set(self.stored())
        self.assertLessEqual(remaining, admitted)
        self.assertLessEqual(won, set(ids[:6]))
        self.assertEqual(len(won) + cleared + len(remaining), 12 + len(admitted))

    # retry with an options patch

    def gated_validation(self, parties):
        """Hold every patched retry after its validation until all of them got there."""
        gate = threading.Barrier(parties)
        original = download.build_args

        def build_args(url, options):
            result = original(url, options)
            gate.wait(timeout=10)
            return result

        return patch.object(download, "build_args", build_args)

    def retry(self, job_id, **options):
        try:
            return jobs.dispatch("retry", job_id=job_id, options=options)
        except ValueError as error:
            return str(error)

    def test_racing_patched_retries_of_one_job_cannot_both_win(self):
        job_id = self.failed(quality=1080)
        self.edit(job_id, scratch_identity=IDENTITY)
        others = [str(Path(self.dest) / name) for name in ("One", "Two")]
        with self.gated_validation(2), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda dest: self.retry(job_id, dest=dest), others))
        winners = [job for job in results if isinstance(job, dict)]
        self.assertEqual(len(winners), 1, results)
        self.assertEqual([r for r in results if not isinstance(r, dict)], ["Cannot retry a queued job"])
        job = self.stored()[job_id]
        self.assertEqual(job, winners[0])
        self.assertIn(job["options"]["dest"], others)
        self.assertEqual((job["options"]["quality"], job["status"]), (1080, "queued"))
        # The old folders are given up once, by the retry that was stored.
        self.assertEqual([[r["id"] for r in records] for records in self.discarded()], [[job_id]])

    def test_racing_patched_retries_share_the_last_slot_and_the_loser_keeps_its_folders(self):
        first, second = self.failed("a"), self.failed("b")
        for job_id in (first, second):
            self.edit(job_id, scratch_identity=IDENTITY)
        before = self.stored()
        other = str(Path(self.dest) / "Other")
        with patch.object(jobs, "MAX_PENDING", 1), self.gated_validation(2), \
                ThreadPoolExecutor(max_workers=2) as pool:
            results = dict(zip((first, second), pool.map(lambda key: self.retry(key, dest=other), (first, second))))
        winner, = [key for key, job in results.items() if isinstance(job, dict)]
        loser, = set(results) - {winner}
        self.assertIn("Queue limit", results[loser])
        after = self.stored()
        self.assertEqual(after[loser], before[loser])
        self.assertNotIn("scratch_identity", after[winner])
        # A refused retry rolled back, so its partial files are still its own.
        self.assertEqual([[r["id"] for r in records] for records in self.discarded()], [[winner]])

    def test_job_removed_or_requeued_during_validation_is_not_resurrected(self):
        removed, requeued = self.failed("a"), self.failed("b")
        original = download.build_args

        def racing(url, options):
            result = original(url, options)
            if url.endswith("/a"):
                jobs.dispatch("remove", job_id=removed)
            else:
                jobs.dispatch("retry", job_id=requeued)
            return result

        with patch.object(download, "build_args", racing):
            with self.assertRaisesRegex(ValueError, "No such job"):
                jobs.dispatch("retry", job_id=removed, options={"quality": 720})
            with self.assertRaisesRegex(ValueError, "Cannot retry a queued job"):
                jobs.dispatch("retry", job_id=requeued, options={"quality": 720})
        stored = self.stored()
        self.assertEqual(list(stored), [requeued])
        self.assertEqual(stored[requeued]["options"], {"dest": self.dest})

    def test_request_replaced_during_validation_is_not_overwritten(self):
        # Meanwhile the job ran again with other options, or for another link, and failed again.
        for name, change in (("options", {"options": {"dest": self.dest, "quality": 480}}), ("url", {"url": URL + "new"})):
            with self.subTest(name):
                job_id = self.failed(name)
                self.edit(job_id, scratch_identity=IDENTITY)
                original = download.build_args

                def racing(url, options):
                    result = original(url, options)
                    self.edit(job_id, **change)
                    return result

                with patch.object(download, "build_args", racing), self.assertRaisesRegex(ValueError, "Job changed"):
                    jobs.dispatch("retry", job_id=job_id, options={"dest": self.dest + "/Other", "quality": 720})
                job = self.stored()[job_id]
                expected = dict({"url": URL + name, "options": {"dest": self.dest}}, **change)
                self.assertEqual((job["status"], job["url"], job["options"], job["scratch_identity"]),
                                 ("failed", expected["url"], expected["options"], IDENTITY))
        self.assertEqual(self.discarded(), [])

    def test_patched_retry_keeps_partial_data_when_the_folder_is_only_spelled_differently(self):
        home = str(Path(self.dest) / "Downloads")
        for name, stored, patch_ in (("slash", self.dest, {"dest": self.dest + "/"}),
                                     ("double", self.dest, {"dest": self.dest + "//"}),
                                     ("default", home, {"dest": None}),
                                     ("unset", None, {"dest": home})):
            with self.subTest(name):
                job_id = self.failed(name)
                options = {} if stored is None else {"dest": stored}
                self.edit(job_id, scratch_identity=IDENTITY, options=options)
                job = jobs.dispatch("retry", job_id=job_id, options=patch_)
                self.assertEqual(job["scratch_identity"], IDENTITY)
                self.assertEqual(jobs._scratch_root(job["options"]), jobs._scratch_root(options))
        self.assertEqual(self.discarded(), [])

    def test_patched_retry_to_another_folder_hands_over_the_old_one_only(self):
        job_id = self.failed("a", browser="firefox")
        self.edit(job_id, scratch_identity=IDENTITY, boot=jobs.BOOT, pid=os.getpid(),
                  start_ticks=jobs._identity(os.getpid()) or "1", path="/old/clip.mp4")
        # Removing the destination moves the retry to the default folder.
        job = jobs.dispatch("retry", job_id=job_id, options={"dest": None, "quality": 720})
        self.assertNotIn("dest", job["options"])
        self.assertNotIn("scratch_identity", self.stored()[job_id])
        record, = [record for records in self.discarded() for record in records]
        # The folders are looked up under the old destination. No process is named:
        # the retried job may already be running again when the helper gets to it.
        self.assertEqual(record, dict(id=job_id, path="/old/clip.mp4", options={"dest": self.dest},
                                      scratch_identity=IDENTITY))

    def test_patched_retry_of_a_row_with_damaged_options_starts_from_the_patch(self):
        for n, damaged in enumerate(("text", None, ["dest"], 5)):
            with self.subTest(options=damaged):
                key = self.raw(n, "failed", options=damaged, finished=n, scratch_identity=IDENTITY)
                with self.assertRaisesRegex(ValueError, "Unknown download option"):
                    jobs.dispatch("retry", job_id=key, options={"bogus": 1})
                self.assertEqual(self.stored()[key]["options"], damaged)
                job = jobs.dispatch("retry", job_id=key, options={"dest": self.dest, "quality": 720})
                self.assertEqual((job["options"], job["status"]), ({"dest": self.dest, "quality": 720}, "queued"))
        # Nothing of a damaged record says where its folders were.
        self.assertEqual(self.discarded(), [])

    # discard records

    def test_only_well_formed_folder_records_reach_the_helper(self):
        secret = {"dest": self.dest, "cookies": "/secret/cookies.txt", "headers": {"Authorization": "token"},
                  "username": "me", "password": "hunter2"}
        good = self.raw(1, "paused", options=secret, scratch_identity=IDENTITY, title="private title",
                        error="token", boot=jobs.BOOT, pid=4242, start_ticks="77", path="/x/clip.mp4")
        for n, identity in enumerate(("text", [], {}, 5, None, [[1, 2]]), 2):
            self.raw(n, "paused", scratch_identity=identity)
        self.raw(20, "paused", options="text", scratch_identity=IDENTITY)
        self.raw(21, "completed", finished=1, scratch_identity="text")
        self.raw(22, "failed", finished=2, options=None, scratch_identity=IDENTITY)
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 8})
        self.assertEqual(jobs.dispatch("clear"), {"removed": 2})
        records, = self.discarded()
        # Only what locates the folders and their owner. Never credentials, titles or errors.
        self.assertEqual(records, [dict(id=good, path="/x/clip.mp4", options={"dest": self.dest},
                                        scratch_identity=IDENTITY, boot=jobs.BOOT, pid=4242, start_ticks="77")])
        self.assertNotIn("hunter2", json.dumps(records))

    def test_bulk_removal_hands_every_folder_to_one_helper(self):
        for n in range(300):
            self.raw(n, ("queued", "paused", "running")[n % 3], scratch_identity=IDENTITY)
        for n in range(300, 450):
            self.raw(n, "failed", finished=n, scratch_identity=IDENTITY)
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 300})
        self.assertEqual(jobs.dispatch("clear"), {"removed": 150})
        self.assertEqual([len(records) for records in self.discarded()], [300, 150])
        self.assertEqual(len({record["id"] for records in self.discarded() for record in records}), 450)

    def test_a_helper_that_cannot_start_does_not_fail_or_undo_the_command(self):
        self.helper.side_effect = OSError("no memory")
        waiting, old = self.raw(1, scratch_identity=IDENTITY), self.raw(2, "failed", finished=2, scratch_identity=IDENTITY)
        kept = self.raw(3, "paused", scratch_identity=IDENTITY)
        self.assertEqual(jobs.dispatch("take", job_id=waiting)["id"], waiting)
        self.assertEqual(jobs.dispatch("retry", job_id=old, options={"dest": self.dest + "/Other"})["status"], "queued")
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 2})
        self.assertEqual(self.helper.call_count, 3)
        self.assertEqual(self.row_count(), 0)
        self.assertNotIn(kept, self.stored())

    def test_commands_that_fail_or_delete_nothing_start_no_helper(self):
        running = self.raw(1, "running", scratch_identity=IDENTITY)
        done = self.raw(2, "completed", finished=2, scratch_identity=IDENTITY)
        for command, key in (("take", running), ("take", done), ("remove", running), ("take", "missing")):
            with self.assertRaises(ValueError):
                jobs.dispatch(command, job_id=key)
        with self.assertRaisesRegex(ValueError, "absolute"):
            jobs.dispatch("retry", job_id=done, options={"dest": "relative"})
        with patch.object(jobs, "MAX_PENDING", 1):
            with self.assertRaisesRegex(ValueError, "Queue limit"):
                jobs.dispatch("retry", job_id=done, options={"dest": self.dest + "/Other"})
        # Pausing, cancelling and a plain retry keep the partial data for the next attempt.
        jobs.dispatch("pause", job_id=running)
        jobs.dispatch("cancel", job_id=running)
        jobs.dispatch("retry", job_id=running)
        jobs.dispatch("retry", job_id=done)
        self.assertEqual(self.discarded(), [])
        self.assertEqual({job["scratch_identity"]["native"]["token"] for job in self.stored().values()}, {"2" * 32})

    def test_cancel_at_the_history_cap_drops_the_oldest_row_and_hands_over_its_folders(self):
        for n in range(1, 201):
            self.raw(n, ("completed", "failed", "cancelled")[n % 3], finished=1000 + n,
                     **({"scratch_identity": IDENTITY} if n in (1, 2) else {}))
        waiting = self.raw(500, scratch_identity=IDENTITY)
        self.assertEqual(jobs.dispatch("cancel", job_id=waiting)["status"], "cancelled")
        stored = self.stored()
        self.assertEqual(len(stored), 200)
        self.assertNotIn(f"{1:032x}", stored)
        # The cancelled job itself stays resumable.
        self.assertEqual(stored[waiting]["scratch_identity"], IDENTITY)
        self.assertEqual([[r["id"] for r in records] for records in self.discarded()], [[f"{1:032x}"]])


class FinishedSizes(QueueCase):
    """Sizes on disk of finished rows, and the page fields the single screen reads."""

    def done(self, pos, paths, **fields):
        fields.setdefault("path", paths[-1] if paths and isinstance(paths, list) and isinstance(paths[-1], str) else "")
        return self.raw(pos, "completed", finished=pos, paths=paths, **fields)

    def sizes(self, **kwargs):
        page = jobs.dispatch("list", section="history", **kwargs)
        return {row["id"]: row.get("bytes") for row in page["items"]}

    def test_only_regular_files_that_are_all_present_are_measured(self):
        folder = Path(self.dest) / "out"
        folder.mkdir()
        clip = folder / "clip.mp4"
        clip.write_bytes(b"x" * 1234)
        (folder / "link.mp4").symlink_to(clip)
        (folder / "dangling.mp4").symlink_to(folder / "gone.mp4")
        (folder / "loop.mp4").symlink_to(folder / "loop.mp4")
        os.mkfifo(folder / "pipe.mp4")
        (folder / "empty.mp4").touch()
        many = []
        for n in range(257):
            many.append(str(folder / f"part{n:03}.mp4"))
            Path(many[-1]).write_bytes(b"x" * 10)
        expected = {
            self.done(1, [str(clip)]): 1234,
            self.done(2, [str(folder / "link.mp4")]): 1234,
            self.done(3, many[:256]): 2560,
            self.done(4, many): None,
            self.done(5, [str(clip), str(folder)]): None,
            self.done(6, [str(clip), str(folder / "pipe.mp4")]): None,
            self.done(7, [str(folder / "dangling.mp4")]): None,
            self.done(8, [str(folder / "loop.mp4")]): None,
            self.done(9, [str(clip), str(clip) + "\0hidden"]): None,
            self.done(10, [str(clip), 7]): None,
            self.done(11, [str(clip), ""]): None,
            self.done(12, {"0": str(clip)}): None,
            self.done(13, [], path=str(clip)): 1234,
            self.done(14, [], path=""): None,
            self.done(15, [str(folder / "empty.mp4")]): None,
            self.done(16, [str(clip), "/" + "n" * 300 + "/clip.mp4"]): None,
            self.done(17, [str(clip), "/" + "d/" * 3000 + "clip.mp4"]): None,
        }
        # A loaded machine may need longer than the usual patience for 800 files.
        with patch.object(jobs._measure, "__defaults__", (30,)):
            self.assertEqual(self.sizes(), expected)
        # Cancelled and failed rows never claim a size, whatever they recorded.
        self.raw(30, "cancelled", finished=30, path=str(clip), paths=[str(clip)], bytes=99)
        self.raw(31, "failed", finished=31, path=str(clip), paths=[str(clip)], bytes=99)
        sizes = self.sizes(limit=2)
        self.assertEqual(sizes, {f"{31:032x}": None, f"{30:032x}": None})

    def test_a_slow_folder_keeps_the_sizes_measured_before_it(self):
        fast, slow = Path(self.dest) / "fast.mp4", Path(self.dest) / "slow.mp4"
        fast.write_bytes(b"x" * 700)
        slow.write_bytes(b"x" * 900)
        later = self.done(1, [str(fast)])
        stuck = self.done(2, [str(slow)])
        first = self.done(3, [str(fast)])
        real = os.stat
        release = threading.Event()
        self.addCleanup(release.set)

        def stat(path, *args, **kwargs):
            if str(path) == str(slow):
                release.wait(5)
            return real(path, *args, **kwargs)

        started = time.monotonic()
        with patch.object(jobs.os, "stat", stat):
            sizes = self.sizes()
        self.assertLess(time.monotonic() - started, 2)
        # Rows are measured in page order. Everything from the silent mount on goes without a size.
        self.assertEqual(sizes, {first: 700, stuck: None, later: None})
        release.set()
        self.assertEqual(self.sizes(), {first: 700, stuck: 900, later: 700})

    def test_queue_index_is_continuous_across_pages_and_matches_move(self):
        states = ("queued", "paused", "queued", "running", "queued", "queued", "paused")
        expected = []
        for n in range(45):
            key = self.raw(n, states[n % len(states)])
            if states[n % len(states)] == "queued":
                expected.append(key)
        for limit in (1, 7, 20):
            with self.subTest(limit=limit):
                seen, rows = [], 0
                for offset in range(0, 45, limit):
                    page = jobs.dispatch("list", section="queue", offset=offset, limit=limit)
                    rows += len(page["items"])
                    for row in page["items"]:
                        self.assertEqual("queueIndex" in row, row["status"] == "queued")
                        if row["status"] == "queued":
                            seen.append((row["id"], row["queueIndex"]))
                self.assertEqual(rows, 45)
                self.assertEqual(seen, [(key, index) for index, key in enumerate(expected)])
        # The index shown on a later page is the one move accepts.
        jobs.dispatch("move", job_id=expected[20], direction="3")
        page = jobs.dispatch("list", section="queue", offset=0, limit=20)
        self.assertEqual([row["id"] for row in page["items"] if row["status"] == "queued"][3], expected[20])
        with self.assertRaisesRegex(ValueError, "existing queued index"):
            jobs.dispatch("move", job_id=expected[0], direction=str(len(expected)))

    def test_history_pages_are_stable_for_equal_finish_times_and_report_global_fields(self):
        for n in range(45):
            self.raw(n, ("completed", "failed", "cancelled")[n % 3], finished=1000, title="old")
        newest = self.raw(100, "failed", finished=2000, title="fresh")
        unfinished = self.raw(101, "cancelled", title="old")
        seen = []
        for offset in (0, 20, 40):
            page = jobs.dispatch("list", section="history", offset=offset)
            seen += [row["id"] for row in page["items"]]
        # No row is repeated or skipped between pages. A row without a finish time comes last.
        self.assertEqual(seen, [newest] + [f"{n:032x}" for n in range(45)] + [unfinished])
        page = jobs.dispatch("list", section="history", search="OLD", offset=40)
        self.assertEqual((page["total"], page["history"], page["offset"], len(page["items"])), (46, 47, 40, 6))
        # The newest finished job is reported even when the search hides it.
        self.assertEqual(page["latest"], newest)
        self.assertEqual({row["finished"] for row in page["items"][:-1]}, {1000})
        self.assertEqual(page["items"][-1]["finished"], 0)
        self.assertEqual((page["busy"], page["pending"], page["active"]), (False, 0, 0))
        jobs.dispatch("remove", job_id=newest)
        self.assertEqual(jobs.dispatch("list", section="queue")["latest"], f"{0:032x}")
        jobs.dispatch("clear")
        page = jobs.dispatch("list", section="history", search="old", offset=40)
        self.assertEqual((page["latest"], page["total"], page["offset"], page["items"]), ("", 0, 0, []))

    def test_search_text_is_matched_literally(self):
        plain = self.raw(1, "completed", finished=1, title="100% real_deal")
        self.raw(2, "completed", finished=2, title="100 percent realXdeal")
        quoted = self.raw(3, "failed", finished=3, title="it's \"quoted\"); DROP TABLE jobs;--")
        for search, expected in (("100%", [plain]), ("real_deal", [plain]), ("%", [plain]), ("_", [plain]),
                                 ("'", [quoted]), ("\"); DROP TABLE jobs;--", [quoted]), ("\\", []),
                                 ("x" * 256, [])):
            with self.subTest(search=search):
                page = jobs.dispatch("list", section="history", search=search)
                self.assertEqual([row["id"] for row in page["items"]], expected)
        with self.assertRaisesRegex(ValueError, "search"):
            jobs.dispatch("list", section="history", search="x" * 257)
        self.assertEqual(self.row_count(), 3)


class UnprintableRows(QueueCase):
    """Stored text and numbers that SQLite or a JSON reply cannot carry as they are."""

    HALF = "half \ud83c emoji"  # A title cut in the middle of a character pair.

    def test_half_character_pairs_and_undecodable_file_names_do_not_break_search(self):
        folder = os.fsencode(self.dest) + b"/out"
        os.mkdir(folder)
        try:
            with open(folder + b"/clip\xff.mp4", "wb") as file:
                file.write(b"x" * 321)
        except OSError:
            self.skipTest("This filesystem accepts only UTF-8 names")
        name = os.fsdecode(folder + b"/clip\xff.mp4")
        odd = self.raw(1, "completed", finished=1, title=self.HALF, path=name, paths=[name])
        plain = self.raw(2, "failed", finished=2, title="Stra\u00dfe plain")
        linked = self.raw(3, "cancelled", finished=3, title="", url=URL + "\udcfe/watch")
        page = jobs.dispatch("list", section="history")
        rows = {row["id"]: row for row in page["items"]}
        # The exact title and file name are passed on, and the file is still found and measured.
        self.assertEqual((rows[odd]["title"], rows[odd]["path"], rows[odd]["bytes"]), (self.HALF, name, 321))
        json.dumps(page, allow_nan=False).encode()
        for search, expected in (("plain", [plain]), ("STRASSE", [plain]), ("emoji", [odd]), ("clip", [odd]),
                                 ("/watch", [linked]), ("cancelled", [linked]), ("", [linked, plain, odd]),
                                 ("\ud83c", []), ("\0", []), ("nothing", [])):
            with self.subTest(search=search):
                found = jobs.dispatch("list", section="history", search=search)
                self.assertEqual(([row["id"] for row in found["items"]], found["total"]), (expected, len(expected)))
        # A waiting request keeps its exact link and folder through take and a patched retry.
        waiting = self.raw(4, "paused", title=self.HALF, url=URL + "\udcfe", options={"dest": name})
        self.assertEqual(jobs.dispatch("list", section="queue")["items"][0]["title"], self.HALF)
        taken = jobs.dispatch("take", job_id=waiting)
        self.assertEqual((taken["url"], taken["title"], taken["options"]), (URL + "\udcfe", self.HALF, {"dest": name}))
        self.assertEqual(jobs.dispatch("retry", job_id=plain, options={"dest": self.dest})["status"], "queued")
        self.assertEqual(jobs.dispatch("clear"), {"removed": 2})

    def infinite(self, pos, status, field, **fields):
        """A hand-edited record: 1e999 is valid JSON, and reads back as infinity."""
        key = f"{pos:032x}"
        job = dict(id=key, status=status, url=URL + str(pos), options={"dest": self.dest}, **fields)
        job[field] = "@"
        self.insert(key, pos, json.dumps(job).replace('"@"', "-1e999" if pos % 2 else "1e999"))
        return key

    def test_infinite_numbers_are_left_out_of_pages(self):
        fields = ("progress", "created", "finished", "speed_bps", "item", "count", "bytes")
        waiting = [self.infinite(n, "queued", field) for n, field in enumerate(fields)]
        done = [self.infinite(10 + n, "completed", field) for n, field in enumerate(fields)]
        for section, keys in (("queue", waiting), ("history", done)):
            page = jobs.dispatch("list", section=section)
            json.dumps(page, allow_nan=False)
            self.assertEqual(sorted(row["id"] for row in page["items"]), keys)
            for row in page["items"]:
                field = fields[int(row["id"], 16) % 10]
                self.assertNotIn(field, row)
                # Every other number of the row is still reported.
                self.assertEqual({name: row[name] for name in fields[:6] if name != field},
                                 {name: 0 for name in fields[:6] if name != field})
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 7})
        self.assertEqual(jobs.dispatch("clear"), {"removed": 7})

    def test_overall_progress_and_rate_stay_numbers(self):
        for n, progress in enumerate(("@", "half", [50], None)):
            with self.subTest(progress=progress):
                key = self.infinite(n, "running", "progress", phase="downloading", speed_bps=7) if progress == "@" \
                    else self.raw(n, "running", phase="downloading", progress=progress, speed_bps=7)
                page = jobs.dispatch("list", section="queue")
                json.dumps(page, allow_nan=False)
                self.assertEqual((page["active"], page["progress"], page["rate"]), (1, 0, 7))
                jobs.dispatch("pause", job_id=key)
        sane = self.raw(9, "running", phase="downloading", progress=42.5, speed_bps=7)
        self.assertEqual(jobs.dispatch("list", section="queue")["progress"], 42.5)
        # An infinite speed counts as the cap, not as an error.
        self.infinite(20, "running", "speed_bps")
        page = jobs.dispatch("list", section="queue")
        self.assertEqual((page["active"], page["progress"], page["rate"]), (2, 0, 1024 ** 4 + 7))
        self.assertEqual([row["speed_bps"] for row in page["items"] if row["id"] == sane], [7])

    def test_take_refuses_a_request_it_could_not_print(self):
        for n, field in enumerate(("created", "progress", "bytes")):
            with self.subTest(field=field):
                key = self.infinite(n, "queued", field, scratch_identity=IDENTITY)
                before = self.stored()[key]
                # The reply would fail after the row was deleted, and the request would be lost.
                with self.assertRaises(ValueError):
                    jobs.dispatch("take", job_id=key)
                self.assertEqual(json.dumps(self.stored()[key]), json.dumps(before))
        self.assertEqual(self.discarded(), [])
        # Such a row can still be dropped.
        self.assertEqual(jobs.dispatch("clear-queue"), {"removed": 3})
        self.assertEqual(len(self.discarded()[0]), 3)


if __name__ == "__main__":
    unittest.main()
