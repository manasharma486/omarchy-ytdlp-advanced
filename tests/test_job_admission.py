"""SQLite admission and retained downloader path limits, with no network or worker."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import batch
import download
import jobs


URL = "https://example.org/media/"


class JobAdmission(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dest = directory.name
        self.root = Path(self.dest) / "madn.ytdlp"
        self.enterContext(patch.dict(os.environ, XDG_STATE_HOME=self.dest))
        self.enterContext(patch.object(jobs, "_claim", return_value=False))
        self.enterContext(patch.object(jobs, "MAX_PENDING", 3))
        jobs.dispatch("settings")

    def add(self, index):
        return jobs.dispatch("add", url=URL + str(index))["id"]

    def stored(self):
        with closing(jobs._connect(self.root)) as db:
            return {j["id"]: j["status"] for _, j in jobs._rows(db)}

    def test_paused_and_running_count_history_does_not(self):
        old = self.add(0)
        jobs.dispatch("cancel", job_id=old)
        paused, running, queued = [self.add(i) for i in range(1, 4)]
        jobs.dispatch("pause", job_id=paused)
        with closing(jobs._connect(self.root)) as db, db:
            db.execute("UPDATE jobs SET data=json_set(data,'$.status','running') WHERE id=?", (running,))
        before = self.stored()
        with self.assertRaisesRegex(ValueError, "Queue limit"):
            self.add(4)
        with self.assertRaisesRegex(ValueError, "Queue limit"):
            jobs.dispatch("retry", job_id=old)
        self.assertEqual(self.stored(), before)
        jobs.dispatch("resume", job_id=paused)
        jobs.dispatch("cancel", job_id=queued)
        jobs.dispatch("retry", job_id=old)
        self.assertEqual(self.stored()[old], "queued")

    def test_legacy_oversized_queue_can_drain(self):
        with patch.object(jobs, "MAX_PENDING", 5):
            ids = [self.add(i) for i in range(5)]
        for job_id in ids[:3]:
            with self.assertRaisesRegex(ValueError, "Queue limit"):
                self.add(100)
            jobs.dispatch("cancel", job_id=job_id)
        self.add(100)
        self.assertEqual(list(self.stored().values()).count("queued"), 3)

    def test_batch_at_capacity_is_all_or_nothing(self):
        first = self.add(0)
        entries = [(i, URL + str(i)) for i in range(1, 4)]
        with self.assertRaisesRegex(ValueError, "2 slots"):
            batch.enqueue(entries, {"dest": self.dest}, duplicates=True)
        self.assertEqual(self.stored(), {first: "queued"})
        result = batch.enqueue(entries[:2], {"dest": self.dest}, duplicates=True)
        self.assertEqual(list(self.stored()), [first, *result["ids"]])

    def test_duplicate_detection_sees_jobs_beyond_first_page(self):
        with patch.object(jobs, "MAX_PENDING", 50):
            rows = [(i, URL + str(i)) for i in range(25)]
            batch.enqueue(rows, {"dest": self.dest})
            preview = batch.enqueue([rows[-1]], {"dest": self.dest}, dry_run=True)
            self.assertEqual(preview["skipped_lines"], [24])
            self.assertEqual(preview["accepted"], 0)

    def test_late_invalid_batch_entry_rolls_back(self):
        with self.assertRaises(ValueError):
            jobs.dispatch("add_batch", urls=[URL, "file:///tmp/test"])
        self.assertEqual(self.stored(), {})

    def test_slow_validation_does_not_block_worker_writes(self):
        # Try a second connection as each item is checked. A held write lock
        # would give SQLITE_BUSY immediately, even during the last batch item.
        validate = download.build_args
        with closing(jobs._connect(self.root)) as writer:
            writer.execute("PRAGMA busy_timeout=0")

            def checked(link, options):
                with writer:
                    writer.execute("BEGIN IMMEDIATE")
                    writer.execute("UPDATE settings SET concurrency=1")
                return validate(link, options)

            with patch.object(download, "build_args", side_effect=checked) as calls:
                self.add(0)
                jobs.dispatch("add_batch", urls=[URL + "1", URL + "2"])
                self.assertEqual(calls.call_count, 3)
        self.assertEqual(len(self.stored()), 3)

    def test_capacity_rechecked_after_validation(self):
        validate = download.build_args
        self.add(0)
        self.add(1)

        def checked(link, options):
            with patch.object(download, "build_args", validate):
                self.add(2)
            return validate(link, options)

        with patch.object(download, "build_args", side_effect=checked):
            with self.assertRaisesRegex(ValueError, "Queue limit"):
                self.add(3)
        self.assertEqual(len(self.stored()), 3)

    def test_competing_producers_share_last_slot(self):
        self.add(0)
        self.add(1)
        ready = threading.Barrier(5)

        def attempt(i):
            ready.wait(timeout=5)
            try:
                self.add(i)
                return True
            except ValueError as exc:
                self.assertIn("Queue limit", str(exc))
                return False

        with ThreadPoolExecutor(max_workers=5) as executor:
            self.assertEqual(sum(executor.map(attempt, range(2, 7))), 1)
        self.assertEqual(len(self.stored()), 3)


class RetainedPaths(unittest.TestCase):
    def test_cap_persists_across_messages_and_preserves_last_path(self):
        for kind in ("MADN_SUBS", "MADN_THUMB", "MADN_PATH"):
            with self.subTest(kind=kind), patch.object(jobs, "MAX_PATHS", 3):
                transfer = jobs.Download.__new__(jobs.Download)
                transfer.job = {"paths": [], "path": ""}
                transfer.paths = []
                for i in range(10):
                    value = str(i) if kind == "MADN_PATH" else [None, "", str(i)]
                    transfer._line(kind + ":" + json.dumps(value))
                self.assertEqual(transfer.job["paths"], ["0", "1", "2"])
                self.assertEqual(transfer.job["path"], "9")
                self.assertLessEqual(len(transfer.paths), 3)

    def test_oversize_paths_are_not_retained(self):
        transfer = jobs.Download.__new__(jobs.Download)
        transfer.job = {"paths": [], "path": ""}
        transfer.paths = []
        transfer._line("MADN_SUBS:" + json.dumps(["valid", "a" * 4096, "x\0y"]))
        self.assertEqual(transfer.paths, ["valid"])
        self.assertEqual(transfer.job["path"], "valid")
