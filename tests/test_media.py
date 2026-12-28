from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from media import process


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs FFmpeg")
class Media(unittest.TestCase):
    def test_normalize_and_mux(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            source = home / "input.mp4"
            sub = home / "captions.srt"
            sub.write_text("1\n00:00:00,100 --> 00:00:00,800\nRead me\n")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=160x90:d=1",
                            "-f", "lavfi", "-i", "anullsrc=d=1", "-c:v", "mpeg4", "-c:a", "aac",
                            str(source)], check=True)
            for mode, ext, track in [("normalize", "wav", "audio"), ("embed", "mkv", "subtitle")]:
                output = home / ("finished." + ext)
                process(source, output, mode, subtitles=sub)
                types = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                                 "stream=codec_type", str(output)], text=True)
                self.assertIn(track, types)
                with self.assertRaises(ValueError):
                    process(source, output, mode, subtitles=sub)
