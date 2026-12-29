import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import captions


class Captions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "x.en.vtt"
        self.file.write_text("WEBVTT\n\n00:01.100 --> 00:02.200 align:start\n<b>One</b> two\n\n"
                             "2\n00:00:02,200 --> 00:00:04,000\nOne two &amp; three\n")

    def test_parse(self):
        self.assertEqual(captions.render(self.file), "One two\n& three\n")
        self.assertEqual(captions.render(self.file, timestamps=True, offset=300, search="THREE"),
                         "[00:00:02.500] & three\n")
        self.assertIn("00:00:00,000 --> 00:00:00,200", captions.render(self.file, srt=True, offset=-2000))

    def test_paths(self):
        options = {"dest": self.root}
        paths = captions.finish_transcripts(options, 0, [self.file])
        self.assertEqual(Path(paths[0]).read_text(), captions.render(self.file))
        with self.assertRaises(ValueError):
            captions.finish_transcripts({"dest": self.root / "elsewhere"}, 0, [self.file])
        with self.assertRaises(ValueError):
            captions.finish_transcripts(options, 0)
        Path(paths[0]).write_text("mine")
        with self.assertRaisesRegex(ValueError, "already exists"):
            captions.finish_transcripts(options, 0, [self.file])

    def test_whisper(self):
        def fake(cmd, timeout, size):
            if cmd[0] == "ffmpeg":
                Path(cmd[-1]).write_bytes(b"audio")
            if cmd[0] == "whisper-cli":
                self.assertIn("-tr", cmd)
                Path(cmd[cmd.index("-of")+1] + ".srt").write_text("subtitles")
        with patch("captions.run_tool", side_effect=fake):
            captions.transcribe(self.file, self.file, self.root / "out", "auto", True)
        self.assertEqual((self.root / "out").read_text(), "subtitles")
