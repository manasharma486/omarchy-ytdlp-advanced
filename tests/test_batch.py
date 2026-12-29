from contextlib import redirect_stdout
import io
import tempfile
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import batch


URL = "https://example.org/a"


class BatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.options = {"dest": tmp.name}
        listing = patch("batch.jobs.iter_jobs", return_value=[])
        self.listing = listing.start()
        self.addCleanup(listing.stop)
        mock = patch("batch.jobs.dispatch", return_value=["abc"])
        self.call = mock.start()
        self.addCleanup(mock.stop)

    def test_invalid_arguments_are_json(self):
        result = subprocess.run([sys.executable, batch.__file__, "watch", "--count", "wrong"],
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        self.assertIn("error", json.loads(result.stdout))

    def test_read(self):
        self.assertEqual(batch.read_urls(io.BytesIO(b"\xef\xbb\xbf# header\n\n https://example.org/a ")), [(3, URL)])
        for payload in [b"# empty", b"a\n" * 501, b"a" * 1048577]:
            with self.assertRaises(ValueError):
                batch.read_urls(io.BytesIO(payload))

    def test_validate_before_dispatch(self):
        with self.assertRaisesRegex(ValueError, "Line 8"):
            batch.enqueue([(1, URL), (8, "file:///tmp/clip")], self.options)
        with self.assertRaisesRegex(ValueError, "space"):
            batch.enqueue([(1, URL)], self.options, min_free_mib=10**15)
        self.call.assert_not_called()

    def test_spotify_lines_are_refused_by_line(self):
        spotify = "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"
        with self.assertRaisesRegex(ValueError, "^Line 2: Spotify links cannot be downloaded"):
            batch.enqueue([(1, URL), (2, spotify)], self.options, dry_run=True)
        self.call.assert_not_called()

    def test_dry_run_and_duplicates(self):
        self.listing.return_value = [dict(url=URL, status="completed", options=self.options)]
        result = batch.enqueue([(1, URL), (2, URL+"b"), (3, URL+"b")], self.options, dry_run=True)
        self.listing.assert_called_once_with()
        self.call.assert_not_called()
        self.assertEqual(result["skipped_lines"], [1, 3])
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(batch.enqueue([(1, URL)], self.options, duplicates=True)["ids"], ["abc"])

    def test_different_options(self):
        self.listing.return_value = [dict(url=URL, status="queued", options={})]
        self.assertEqual(batch.enqueue([(1, URL)], self.options)["ids"], ["abc"])

    def test_local_watch_and_search(self):
        self.listing.return_value = [dict(id="a", url=URL, title="Test", status="completed"),
                                  dict(id="b", status="running", speed_bps=1048576)]
        results = batch.search("tEsT")
        self.assertEqual(len(results), 1)
        self.assertNotIn("url", results[0])
        output = io.StringIO()
        with redirect_stdout(output):
            batch.watch(count=1)
        self.assertIn("1 active  1.00 MiB/s  █", output.getvalue())
