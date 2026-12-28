import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import studio


class Studio(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.source = self.home / "captions.vtt"
        self.source.write_text("WEBVTT\n\n00:01.100 --> 00:02.200\n<b>One</b> two\n\n"
                               "00:02.200 --> 00:03.500\nOne two &amp; three\n")
        self.rows = studio.run({"mode": "load", "source": str(self.source)})["rows"]

    def save(self, path, **options):
        return studio.run({"mode": "save", "output": str(path), "rows": self.rows, **options})

    def test_editor_round_trip(self):
        self.assertEqual(self.rows[0], [1100, 2200, "One two"])
        self.rows[0][2] = "नमस्ते R&B"
        for suffix in ("srt", "vtt"):
            result = self.home / ("edited." + suffix)
            self.save(result, offset=50)
            self.assertEqual(studio.load(result)["rows"][0], [1150, 2250, self.rows[0][2]])
            self.assertIn("R&amp;B" if suffix == "vtt" else "R&B", result.read_text())

    def test_long_cue_error(self):
        self.source.write_text("WEBVTT\n\n00:01.000 --> 00:02.000\n" + "x" * 2001)
        with self.assertRaisesRegex(ValueError, "Cue 1"):
            studio.load(self.source)


    def test_clean_transcript(self):
        result = self.home / "output.txt"
        self.save(result, clean=True, timestamps=True, offset=-100)
        self.assertEqual(result.read_text(), "[00:00:01.000] One two\n[00:00:02.100] & three\n")

    def test_validation_preserves_files(self):
        old = self.source.read_bytes()
        with self.assertRaises(ValueError):
            self.save(self.source)
        self.assertEqual(old, self.source.read_bytes())
        bad = self.home / "new.srt"
        for row in ([100, 50, "x"], [True, 3, "x"], [1, 2, ""], [1, 2, "abc\nxyz"]):
            self.rows = [row]
            with self.assertRaises(ValueError):
                self.save(bad)
        self.assertFalse(bad.exists())

    def test_local_only(self):
        for name in ("https://example.invalid", "filename.vtt", str(self.home)):
            with self.assertRaises(ValueError):
                studio.run({"mode":"load", "source":name})

    def test_ipc(self):
        for request, code in [({"mode": "load", "source": str(self.source)}, 0), (None, 1)]:
            proc = subprocess.run([sys.executable, studio.__file__], text=True, capture_output=True,
                                  input=json.dumps(request)+"\n", timeout=5)
            self.assertEqual(proc.returncode, code, proc.stderr)
            response = json.loads(proc.stdout)
            self.assertIn("error" if code else "rows", response)

    def test_speech(self):
        target = self.home / "out.srt"
        request = dict(mode="speech", model=str(self.source), source=str(self.source),
                       output=str(target), translate=True, language="hi")
        with patch("studio.captions.transcribe") as transcribe:
            with self.assertRaisesRegex(ValueError, "No speech"):
                studio.run(request)
            self.assertFalse(target.exists())
            transcribe.side_effect = lambda *args: args[2].write_text("subtitles")
            studio.run(request)
            self.assertEqual(transcribe.call_args.args[-2:], ("hi", True))
            self.assertEqual(target.read_text(), "subtitles")

    @unittest.skipUnless(shutil.which("ffmpeg"), "Needs FFmpeg")
    def test_local_media(self):
        src = self.home / "movie.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=160x90:d=1",
                        "-f", "lavfi", "-i", "anullsrc=d=1", "-c:v", "mpeg4", "-c:a", "aac",
                        str(src)], check=True)
        for mode, output in [("normalize", "audio.wav"), ("embed", "output.mkv")]:
            file = self.home / output
            result = studio.run(dict(mode=mode, source=str(src), output=str(file),
                                     subtitles=str(self.source)))
            self.assertEqual(result["path"], str(file))
            self.assertGreater(file.stat().st_size, 0)
