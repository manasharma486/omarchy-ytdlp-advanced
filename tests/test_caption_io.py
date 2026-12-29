"""No blocking special files, unbounded reads, or partial transcript publication."""
import errno
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import captions


class CaptionIO(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.opts = {"dest": self.root}
        self.source = self.root / "file.srt"
        self.source.write_bytes(b"\xef\xbb\xbf1\r\n00:00:00,100 --> 00:00:01,000\r\nfirst\r\n\r\n"
                                b"2\r\n00:00:02,000 --> 00:00:03,000\r\nsecond\r\n")
        self.out = self.source.with_suffix(".txt")

    def finish(self):
        return captions.finish_transcripts(self.opts, 0, [self.source])

    def test_repeated_completion_and_crlf(self):
        for _ in range(2):
            self.assertEqual(self.finish(), [str(self.out)])
            self.assertEqual(self.out.read_bytes(), b"first\nsecond\n")
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)

    def test_fifo_input_and_existing_fifo_output_do_not_block(self):
        check = """
import captions, sys
try:
    captions.finish_transcripts({"dest": sys.argv[1]}, 0, [sys.argv[2]])
except ValueError as exc:
    assert "regular" in str(exc), exc
else:
    raise AssertionError("Accepted a FIFO")
"""
        fifo = self.root / "stalled.vtt"
        os.mkfifo(fifo)
        os.mkfifo(self.out)
        for source in (fifo, self.source):
            subprocess.run([sys.executable, "-c", check, self.root, source],
                           cwd=Path(captions.__file__).parent, check=True, timeout=3)
        self.assertTrue(self.out.is_fifo())
        self.assertFalse(fifo.with_suffix(".txt").exists())

    def test_nonregular_and_symlink_inputs(self):
        folder = self.root / "folder.vtt"
        folder.mkdir()
        link = self.root / "link.vtt"
        link.symlink_to(self.source)
        parent = self.root / "linked"
        parent.symlink_to(self.root, target_is_directory=True)
        for source in [link, folder, parent / self.source.name]:
            with self.assertRaises(ValueError):
                captions.finish_transcripts(self.opts, 0, [source])
        self.assertFalse(self.out.exists())

    def test_conflicting_link_is_never_followed(self):
        existing = self.root / "existing"
        existing.write_bytes(b"first\nsecond\n")
        self.out.symlink_to(existing)
        with self.assertRaises(ValueError):
            self.finish()
        self.assertTrue(self.out.is_symlink())
        self.assertEqual(existing.read_bytes(), b"first\nsecond\n")

    def test_size_limit_checked_after_read_even_if_file_grows(self):
        before = self.source.stat()
        self.source.write_bytes(self.source.read_bytes() + b"x")
        with (patch.object(captions, "MAX_SUBTITLE_BYTES", before.st_size),
              patch("captions.os.fstat", return_value=before),
              self.assertRaisesRegex(ValueError, "exceeds")):
            self.finish()
        self.assertFalse(self.out.exists())

    def test_partial_output_never_published_with_named_fallback(self):
        original = os.open

        def no_unnamed(path, flags, *args, **kwargs):
            if flags & os.O_TMPFILE == os.O_TMPFILE:
                raise OSError(errno.EOPNOTSUPP, "Unnamed files unsupported")
            return original(path, flags, *args, **kwargs)

        with patch("captions.os.open", side_effect=no_unnamed):
            with (patch("captions.os.fsync", side_effect=OSError("Write failed")),
                  self.assertRaisesRegex(ValueError, "Write failed")):
                self.finish()
            self.assertEqual(list(self.root.iterdir()), [self.source])
            self.finish()
            self.assertEqual(self.out.read_bytes(), b"first\nsecond\n")

    def test_concurrent_publication_does_not_overwrite(self):
        original = os.link

        def competing_link(*args, **kwargs):
            self.assertFalse(self.out.exists())
            self.out.write_bytes(b"other job")
            return original(*args, **kwargs)

        with patch("captions.os.link", side_effect=competing_link), self.assertRaisesRegex(ValueError, "already exists"):
            self.finish()
        self.assertEqual(self.out.read_bytes(), b"other job")

    def test_oversized_block_and_rendered_output(self):
        with (patch.object(captions, "MAX_BLOCK_CHARS", 8),
              self.assertRaisesRegex(ValueError, "block exceeds")):
            self.finish()
        self.source.write_text("00:01.000 --> 00:02.000\n" + "&" * 100)
        with (patch.object(captions, "MAX_SUBTITLE_BYTES", 150),
              self.assertRaisesRegex(ValueError, "Rendered subtitles")):
            captions.render(self.source, vtt=True)
