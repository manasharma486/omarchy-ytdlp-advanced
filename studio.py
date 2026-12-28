"""Bounded local media operations for the Studio panel."""
import html
import json
import os
import signal
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import captions
import media

MAX_CUES = 20_000
MAX_TEXT = 2_000
MAX_BYTES = 4 * 1024 * 1024
MAX_TIME = 360_000_000 - 1


def local(value, output=False):
    if not isinstance(value, str) or len(value) > 4096 or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid local file")
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError("Enter a local absolute path")
    if output:
        if not path.parent.is_dir():
            raise ValueError("The output folder does not exist")
        if path.exists() or path.is_symlink():
            raise ValueError("Use a new filename. Existing files are protected.")
    elif not path.is_file():
        raise ValueError("Source file not found")
    return path


def integer(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError(f"Enter a whole number between {lower} and {upper}")
    return value


def cue(row):
    if not isinstance(row, list) or len(row) != 3:
        raise ValueError("Invalid subtitle row")
    start, end, text = row
    integer(start, 0, MAX_TIME)
    integer(end, start + 1, MAX_TIME)
    if (not isinstance(text, str) or len(text) > MAX_TEXT or not text.strip()
            or any(ord(ch) < 32 for ch in text)):
        raise ValueError("Each cue needs 1–2,000 characters of text on a single line")
    return [start, end, text.strip()]


def load(source):
    if source.suffix.lower() not in (".srt", ".vtt"):
        raise ValueError("Choose a SubRip or WebVTT file")
    if source.stat().st_size > MAX_BYTES:
        raise ValueError("The editor accepts subtitle files up to 4 MiB")
    rows = []
    for item in captions.read_cues(source):
        if len(rows) >= MAX_CUES:
            raise ValueError("More than 20,000 cues")
        try:
            rows.append(cue(list(item)))
        except ValueError as error:
            raise ValueError(f"Cue {len(rows) + 1}: {error}") from error
    if not rows:
        raise ValueError("No readable captions in this file")
    if len(json.dumps(rows, ensure_ascii=False).encode()) > MAX_BYTES - 8192:
        raise ValueError("Subtitle data exceeds the editor limit")
    return {"rows": rows}


def export(data, output):
    rows = data.get("rows")
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_CUES:
        raise ValueError("Expected 1–20,000 cues")
    offset = integer(data.get("offset", 0), -86_400_000, 86_400_000)
    suffix = output.suffix.lower()
    if suffix not in (".srt", ".txt", ".vtt"):
        raise ValueError("Choose .srt, .vtt or .txt for subtitle output")
    # Reuse the command-line tool's rolling-caption cleanup and time shift.
    lines = []
    for start, end, text in sorted(map(cue, rows), key=lambda row: row[0]):
        if end + offset > MAX_TIME:
            raise ValueError("Shifted cue exceeds the 100-hour editor limit")
        lines.append(f"{captions.stamp(start)} --> {captions.stamp(end)}\n"
                     f"{html.escape(text, quote=False)}\n")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "captions.vtt"
        source.write_text("WEBVTT\n\n" + "\n".join(lines), encoding="utf-8")
        out = captions.render(source, srt=suffix == ".srt", vtt=suffix == ".vtt",
                              offset=offset, clean=data.get("clean") is True,
                              timestamps=data.get("timestamps") is True)
    if not out.strip():
        raise ValueError("No subtitles remain after shifting")
    with output.open("x", encoding="utf-8") as handle:
        if suffix == ".vtt":
            handle.write("WEBVTT\n\n")
        handle.write(out)


def run(data):
    if not isinstance(data, dict):
        raise ValueError("Expected an object")
    mode = data.get("mode")
    if mode == "load":
        return load(local(data.get("source")))
    output = local(data.get("output"), output=True)
    if mode == "save":
        export(data, output)
    elif mode == "speech":
        if output.suffix.lower() != ".srt":
            raise ValueError("Speech output must end in .srt")
        language = data.get("language") or "auto"
        if not isinstance(language, str) or not re.fullmatch("[a-z]{2,3}|auto", language):
            raise ValueError("Enter auto or a two- or three-letter language code")
        model = local(data.get("model"))
        if data.get("translate") is True and model.name.lower().endswith(".en.bin"):
            raise ValueError("Translation needs a multilingual model")
        # Check the result before publishing it. Whisper can report success with no text.
        with tempfile.TemporaryDirectory() as tmp:
            speech = Path(tmp) / "speech.srt"
            captions.transcribe(local(data.get("source")), model, speech, language,
                                data.get("translate") is True)
            if not speech.is_file() or not speech.stat().st_size:
                raise ValueError("No speech detected")
            with output.open("xb") as dest:
                dest.write(speech.read_bytes())
    elif mode in ("embed", "normalize"):
        source = local(data.get("source"))
        media.process(source, output, mode, target=integer(data.get("target", -16), -35, -5),
                      subtitles=local(data.get("subtitles")) if mode == "embed" else None)
    else:
        raise ValueError("Unknown Studio mode")
    return {"path": str(output)}


def cancel(signum, frame):
    # Child processes inherit this worker's private process group. Signal the
    # group before unwinding subprocess.run and removing temporary files.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    os.killpg(os.getpid(), signal.SIGTERM)
    raise RuntimeError("Cancelled")


def main():
    if os.getpgrp() != os.getpid():
        os.setpgid(0, 0)
    signal.signal(signal.SIGTERM, cancel)
    line = sys.stdin.buffer.readline(MAX_BYTES + 1)
    if len(line) > MAX_BYTES or not line.endswith(b"\n"):
        raise ValueError("Studio request must fit in 4 MiB")
    # Third-party tools can write progress to standard output. Keep the IPC
    # channel exclusively for the JSON response.
    saved = os.dup(1)
    try:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
            result = run(json.loads(line))
    finally:
        os.dup2(saved, 1)
        os.close(saved)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print(json.dumps({"error": Path(error.cmd[0]).name + " failed. Check the input and output formats."}))
        sys.exit(1)
    except (ValueError, OSError, RuntimeError, TypeError) as error:
        print(json.dumps({"error": str(error)[:500]}))
        sys.exit(1)
