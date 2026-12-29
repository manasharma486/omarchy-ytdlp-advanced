"""Exercise queue overflow and paging without launching any download processes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import jobs
import json_command


class QueuePages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = jobs._connect(self.root / "madn.ytdlp")
        self.addCleanup(self.db.close)

    def put(self, pos, status="paused", **values):
        job = dict(id=f"{pos:032x}", status=status, options={"mode": "video"}, finished=pos,
                   url="https://example.invalid/", created=pos)
        job.update(values)
        self.db.execute("INSERT INTO jobs VALUES (?,?,?)", (job["id"], pos, json.dumps(job)))
        return job["id"]

    def page(self, section="queue", **kwargs):
        return jobs._command(self.db, "list", section=section, **kwargs)

    def cli(self, *args):
        self.db.commit()
        reply = subprocess.check_output(
            [sys.executable, "-I", "-S", "json_command.py", "main.py", *args],
            env=dict(os.environ, HOME=str(self.root), XDG_STATE_HOME=str(self.root)),
            cwd=Path(__file__).resolve().parents[1], timeout=15)
        self.assertLess(len(reply), json_command.MAX_OUTPUT)
        return json.loads(reply)

    def test_old_queue_can_be_paged_and_managed_without_loading_every_job(self):
        for n in range(535):
            self.put(n)
        last = self.put(535, paths=["/" + "a" * 3000] * 2000)
        with patch("jobs.json.loads", wraps=json.loads) as loads:
            first = self.page()
            self.assertEqual(loads.call_count, 20)
        self.assertEqual(first["pending"], 536)
        self.assertFalse(first["busy"])
        page = self.cli("list", "--section", "queue", "--offset", "520")
        self.assertEqual(page["items"][-1]["id"], last)
        self.assertNotIn("paths", page["items"][-1])
        self.assertEqual(self.cli("cancel", last)["status"], "cancelled")
        self.assertEqual(self.cli("remove", last)["id"], last)
        self.assertEqual(self.page()["total"], 535)

    def test_unicode_and_long_paths_stay_below_output_cap(self):
        for n in range(20):
            self.put(n, title="🎧" * 2500, path="/" + "楽" * 1000, error="🎧" * 3000,
                     paths=["x" * 2500] * 54, options={"mode": "audio", "headers": {"x": "hidden"}})
        for args in ((), ("--section", "queue")):
            reply = self.cli("list", *args)
            items = reply["items"] if args else reply
            self.assertEqual(len(items), 20)
            self.assertEqual(items[0]["options"], {"mode": "audio"})
            self.assertNotIn("paths", items[0])
            self.assertEqual(items[0]["path"], "/" + "楽" * 1000)

    def test_search_before_paging_and_clamp_after_removal(self):
        for n in range(45):
            self.put(n, "completed", title="Straße" if n % 2 == 0 else "Other")
        page = self.page("history", search="STRASSE", offset=20)
        self.assertEqual((page["total"], page["history"]), (23, 45))
        self.assertEqual([j["finished"] for j in jobs._command(self.db, "list", limit=2)], [44, 43])
        self.assertEqual([int(j["id"], 16) for j in page["items"]], [4, 2, 0])
        self.db.execute("DELETE FROM jobs WHERE pos<10")
        self.assertEqual(self.page("history", search="Straße", offset=20)["offset"], 0)
        self.assertEqual(self.page("history", search="none")["items"], [])

    def test_counts_and_reorder_across_pages(self):
        for n in range(21):
            self.put(n, "queued" if n % 2 == 0 else "paused")
        self.put(21, "running", speed_bps=270, progress=35, phase="downloading")
        page = self.page()
        self.assertEqual((page["pending"], page["active"], page["rate"], page["progress"]), (22, 1, 270, 35))
        moved = self.page(offset=20)["items"][0]
        self.assertEqual(moved["queueIndex"], 10)
        jobs._command(self.db, "move", job_id=moved["id"], direction="up")
        self.assertEqual(self.page()["items"][18]["id"], moved["id"])

    def test_invalid_page_bounds(self):
        for invalid in ({"offset": -1}, {"limit": 0}, {"limit": 21}, {"search": "x" * 257}):
            with self.assertRaises(ValueError):
                self.page(**invalid)
