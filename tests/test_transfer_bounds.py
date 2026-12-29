"""Offline checks for Spotify Import's storage and panel protocol."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import transfer


class TransferBounds(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.env = {"HOME": home, "PATH": os.defpath, "XDG_STATE_HOME": home}
        self.enterContext(patch.dict(os.environ, self.env))
        self.key = "a" * 16
        self.path = transfer.session_path(self.key)
        self.row = {"track": {"title": "Example", "artists": ["Sample"]}, "match": None}

    def test_size_limit_preserves_last_working_session(self):
        transfer.save({"id": self.key, "rows": [self.row]})
        before = self.path.read_bytes()
        with patch.object(transfer, "SESSION_LIMIT", 200), self.assertRaisesRegex(ValueError, "64 MiB"):
            transfer.save({"id": self.key, "rows": [self.row], "name": "月" * 90})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(list(self.path.parent.glob(".session-*")))

    def test_session_growing_after_stat_is_rejected(self):
        self.path.write_bytes(b'{"rows":[]}' + b" " * 50)
        info = self.path.stat()
        with patch.object(transfer, "SESSION_LIMIT", info.st_size - 1), patch.object(os, "fstat") as check:
            check.return_value.st_size = 1
            check.return_value.st_mode = info.st_mode
            with self.assertRaisesRegex(ValueError, "64 MiB"):
                transfer.read_session(self.path)

    def test_status_reads_only_recent_sessions(self):
        for i in range(6):
            key = f"{i:016x}"
            transfer.save({"id": key, "rows": [self.row]})
            os.utime(transfer.session_path(key), (100 + i, 100 + i))
        with patch.object(transfer, "STATUS_LIMIT", 2), patch.object(
                transfer, "read_session", wraps=transfer.read_session) as read:
            info = transfer.status({}, None, lambda: False)
        self.assertEqual(read.call_count, 2)
        self.assertEqual({s["id"] for s in info["sessions"]}, {"0000000000000004", "0000000000000005"})

    def test_large_playlist_streams_ordered_rows_and_keeps_cli_response(self):
        self.row["track"]["artists"] = ["界" * 500] * 6
        transfer.save({"id": self.key, "rows": [self.row] * 205})
        request = {"action": "show", "session": self.key, "panel": True}
        result = subprocess.run([sys.executable, transfer.__file__], input=json.dumps(request).encode(),
                                capture_output=True, env=self.env, check=True, timeout=15)
        lines = result.stdout.splitlines()
        self.assertTrue(all(len(line) <= transfer.PANEL_LIMIT for line in lines))
        events = [json.loads(line) for line in lines]
        self.assertEqual(events[-1]["count"], 205)
        chunks = events[:-1]
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(msg["event"] == "rows" and 0 < len(msg["rows"]) <= 100 for msg in chunks))
        rows = [row for event in chunks for row in event["rows"]]
        self.assertEqual([row["index"] for row in rows], list(range(205)))
        request.pop("panel")
        self.assertEqual(transfer.show(request, None, lambda: False)["rows"], rows)
