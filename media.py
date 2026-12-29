"""Local FFmpeg finishing tools for completed downloads."""
import argparse
import errno
import shutil
import os
from pathlib import Path
import subprocess
import tempfile

from captions import run_tool

MAX_MEDIA_BYTES = 32 * 1024**3
MEDIA_SECONDS = 2 * 3600

AUDIO = {".mp3": ["libmp3lame", "-b:a", "192k"], ".m4a": ["aac", "-b:a", "192k"],
         ".opus": ["libopus", "-b:a", "128k"], ".flac": ["flac"], ".wav": ["pcm_s16le"]}


def process(source, output, mode, target=-16, subtitles=None):
    source = source.resolve(strict=True)
    if not source.is_file():
        raise ValueError("Choose a local media file")
    suffix = output.suffix.lower()
    if output.exists() or output.is_symlink():
        raise ValueError("Choose an unused output path")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-n", "-protocol_whitelist", "file,pipe",
           "-i", str(source)]
    if mode == "normalize":
        if suffix not in AUDIO or not -35 <= target <= -5:
            raise ValueError("Use MP3, M4A, Opus, FLAC or WAV and a target of -35 to -5 LUFS")
        cmd += ["-map", "0:a:0", "-vn", "-af", f"loudnorm=I={target}:TP=-1.5:LRA=11",
                "-ar", "48000", "-c:a", *AUDIO[suffix]]
    elif mode == "embed":
        if suffix not in (".mkv", ".mp4") or not subtitles or not subtitles.is_file():
            raise ValueError("Use an MKV or MP4 output and a local subtitle file")
        cmd += ["-protocol_whitelist", "file,pipe", "-i", str(subtitles.resolve()),
                "-map", "0:v:0", "-map", "0:a?", "-map", "1:s:0", "-c", "copy",
                "-c:s", "mov_text" if suffix == ".mp4" else "srt"]
    else:
        raise ValueError("Expected normalize or embed")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        result = Path(tmp).resolve() / ("media" + suffix)
        run_tool([*cmd, str(result)], MEDIA_SECONDS, MAX_MEDIA_BYTES)
        if result.is_symlink() or not result.is_file() or not 0 < result.stat().st_size <= MAX_MEDIA_BYTES:
            raise ValueError("Invalid or oversized media output")
        # Hard-link publication cannot replace a file created while FFmpeg was working.
        try:
            os.link(result, output)
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.ENOSYS):
                raise
            with result.open("rb") as src, output.open("xb") as dst:
                shutil.copyfileobj(src, dst)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("normalize", "embed"))
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--target", type=int, default=-16, help="Integrated loudness in LUFS")
    p.add_argument("--subtitles", type=Path)
    try:
        process(**vars(p.parse_args()))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        p.error(str(exc))
