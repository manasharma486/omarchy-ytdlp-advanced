"""Exercise speech processing with real subprocesses, no media or language model."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import captions


TOOL = r"""
import fcntl, os, signal, sys, time
from pathlib import Path
root = Path(__file__).parent
stage = Path(sys.argv[0]).name
if stage == "ffmpeg":
    output = Path(sys.argv[-1])
    data = b"fake PCM data"
else:
    output = Path(sys.argv[sys.argv.index("-of") + 1] + ".srt")
    data = b"1\n00:00:00,100 --> 00:00:01,000\nExample\n"
target, behavior = (root / "mode").read_text().split()
(root / (stage + ".called")).write_text(str(output.parent))
if target == stage:
    if behavior == "block":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        handle = (root / "process.lock").open("wb")
        fcntl.flock(handle, fcntl.LOCK_EX)
        pid = os.fork()
        if pid:
            (root / "blocked").write_text(str(pid))
        time.sleep(8)
        sys.exit(1)
    if behavior == "fifo":
        os.mkfifo(output)
        sys.exit(0)
    if behavior == "link":
        output.symlink_to(root / "source")
        sys.exit(0)
    if behavior == "empty":
        data = b""
    if behavior == "oversize":
        data = b"x" * 65536
    if behavior == "exact":
        data = b"x" * 8192
    if behavior == "missing":
        sys.exit(0)
    if behavior == "race":
        (root / "speech.srt").write_bytes(b"first writer")
output.write_bytes(data)
if target == stage and behavior == "failed":
    sys.exit(1)
"""


class SpeechLimits(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), PATH=str(self.root)))
        self.source = self.root / "source"
        self.source.write_bytes(b"local fixture")
        self.model = self.root / "model"
        self.model.write_bytes(b"model fixture")
        self.out = self.root / "speech.srt"
        for tool in ("whisper-cli", "ffmpeg"):
            script = self.root / tool
            script.write_text(f"#!{sys.executable}\n" + TOOL)
            script.chmod(0o700)

    def invoke(self, stage, behavior):
        (self.root / "mode").write_text(f"{stage} {behavior}")
        captions.transcribe(self.source, self.model, self.out, "auto", False)

    def check_cleanup(self, stage):
        marker = self.root / (stage + ".called")
        self.assertTrue(marker.is_file(), stage)
        self.assertFalse(Path(marker.read_text()).exists(), "Staging directory survived")
        self.assertEqual(self.source.read_bytes(), b"local fixture")
        self.assertFalse(list(self.root.glob(".transcript-*")))
        for call in self.root.glob("*.called"):
            call.unlink()

    def test_timeouts_stop_all_processes_and_remove_staging(self):
        for stage, limit in (("ffmpeg", "FFMPEG_SECONDS"), ("whisper-cli", "WHISPER_SECONDS")):
            with self.subTest(stage=stage), patch.object(captions, limit, .75):
                start = time.monotonic()
                with self.assertRaises(ValueError):
                    self.invoke(stage, "block")
                self.assertLess(time.monotonic() - start, 5)
                (self.root / "blocked").unlink()  # The fake tool reached its fork.
                # The grandchild also holds the lock and ignores SIGTERM.
                with (self.root / "process.lock").open("rb") as handle:
                    deadline = time.monotonic() + 1
                    while True:
                        try:
                            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                self.fail(f"Orphaned child of {stage}")
                            time.sleep(.02)
                self.assertFalse(self.out.exists())
                self.check_cleanup(stage)

    def test_invalid_intermediate_and_final_outputs(self):
        for stage, limit in (("ffmpeg", "MAX_AUDIO_BYTES"), ("whisper-cli", "MAX_SUBTITLE_BYTES")):
            for behavior in ("empty", "oversize", "link", "missing", "failed"):
                with self.subTest(stage=stage, behavior=behavior), patch.object(captions, limit, 8192):
                    with self.assertRaises(ValueError):
                        self.invoke(stage, behavior)
                    self.assertFalse(self.out.exists())
                    if stage == "ffmpeg":
                        self.assertFalse((self.root / "whisper-cli.called").exists())
                    self.check_cleanup(stage)

    def test_fifo_staging_output_needs_no_reader(self):
        # Bound the harness too if a regression reintroduces a blocking open.
        check = """
import captions, sys
from pathlib import Path
root = Path(sys.argv[1])
try:
    captions.transcribe(root / "source", root / "model", root / "speech.srt", "auto", False)
except ValueError:
    pass
else:
    raise AssertionError("Accepted a FIFO")
"""
        for stage in ("ffmpeg", "whisper-cli"):
            with self.subTest(stage=stage):
                (self.root / "mode").write_text(f"{stage} fifo")
                subprocess.run([sys.executable, "-c", check, self.root], check=True,
                               cwd=Path(captions.__file__).parent, timeout=5)
                self.assertFalse(self.out.exists())
                self.check_cleanup(stage)

    def test_exact_size_limit_is_inclusive(self):
        for stage, limit in (("ffmpeg", "MAX_AUDIO_BYTES"), ("whisper-cli", "MAX_SUBTITLE_BYTES")):
            with self.subTest(stage=stage), patch.object(captions, limit, 8192):
                self.invoke(stage, "exact")
                if stage == "whisper-cli":
                    self.assertEqual(self.out.stat().st_size, 8192)
                self.out.unlink()
                self.check_cleanup(stage)

    def test_output_created_during_conversion_is_preserved(self):
        with self.assertRaises((FileExistsError, ValueError)):
            self.invoke("whisper-cli", "race")
        self.assertEqual(self.out.read_bytes(), b"first writer")
        self.check_cleanup("whisper-cli")

    def test_successful_conversion_only_exposes_complete_output(self):
        self.invoke("whisper-cli", "ok")
        self.assertEqual(self.out.read_text(), "1\n00:00:00,100 --> 00:00:01,000\nExample\n")
        self.check_cleanup("whisper-cli")
