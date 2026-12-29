"""Local subtitle tools. Reads WebVTT and SubRip, never renders embedded markup."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import errno
import html
import os
import re
import secrets
import stat
import subprocess
from pathlib import Path

MAX_SUBTITLE_BYTES = 32 * 1024 * 1024
MAX_BLOCK_CHARS = 256 * 1024
CLOCK = r"(?:(?:\d{1,4}):)?\d{2}:\d{2}[.,]\d{3}"
TIMING = re.compile(rf"^({CLOCK})\s+-->\s+({CLOCK})")


def milliseconds(value):
    parts = value.replace(",", ".").split(":")
    return round(sum(float(v) * 60**i for i, v in enumerate(reversed(parts))) * 1000)


def stamp(value):
    seconds, ms = divmod(max(0, value), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{ms:03}"


@contextmanager
def _directory(path):
    # Pin each directory so a playlist folder cannot be swapped for a link
    # between reading the subtitles and publishing the companion transcript.
    path = path.absolute()
    if ".." in path.parts:
        raise ValueError("Unexpected subtitle directory")
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def _read_regular(folder, name):
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW, dir_fd=folder)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Expected a regular subtitle or transcript file")
        if info.st_size > MAX_SUBTITLE_BYTES:
            raise ValueError("Subtitle exceeds 32 MiB")
        # The file can grow after fstat. Limit the actual read too.
        raw = handle.read(MAX_SUBTITLE_BYTES + 1)
        if len(raw) > MAX_SUBTITLE_BYTES:
            raise ValueError("Subtitle exceeds 32 MiB")
        return raw


def read_cues(path, *, folder=None):
    path = Path(path)
    if folder is None:
        with _directory(path.parent) as parent:
            raw = _read_regular(parent, path.name)
    else:
        raw = _read_regular(folder, path.name)
    text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    del raw
    # Avoid building a list for every delimiter, including repeated blank lines.
    pos = 0
    for boundary in re.finditer(r"\n[ \t]*\n|\Z", text):
        if boundary.start() - pos > MAX_BLOCK_CHARS:
            raise ValueError("Subtitle block exceeds 262144 characters")
        lines = text[pos:boundary.start()].strip().splitlines()
        pos = boundary.end()
        if not lines or lines[0].startswith(("NOTE ", "STYLE", "REGION")):
            continue
        for i, line in enumerate(lines[:2]):
            match = TIMING.match(line)
            if match:
                body = html.unescape(re.sub(r"<[^>\n]{1,256}>", "", " ".join(lines[i+1:])))
                start, end = map(milliseconds, match.groups())
                if body.strip() and end > start:
                    yield start, end, " ".join(body.split())
                break


def render(path, *, timestamps=False, clean=True, offset=0, search="", srt=False, vtt=False, folder=None):
    previous, last_end, rows = [], -10000, []
    output_bytes = 0
    for start, end, text in read_cues(path, folder=folder):
        words = text.split()
        if clean and start <= last_end + 300:
            # Rolling captions frequently repeat the previous line in the next cue.
            for n in range(min(len(previous), len(words), 100), 0, -1):
                if previous[-n:] == words[:n] and (n > 1 or words == previous):
                    text = " ".join(words[n:])
                    break
        previous, last_end = words, end
        if not text or search.casefold() not in text.casefold() or end + offset <= 0:
            continue
        a, b = stamp(start + offset), stamp(end + offset)
        if vtt:
            rows.append(f"{a} --> {b}\n{html.escape(text, quote=False)}\n")
        elif srt:
            times = f"{a} --> {b}".replace(".", ",")
            rows.append(f"{len(rows)+1}\n{times}\n{text}\n")
        else:
            rows.append((f"[{a}] " if timestamps else "") + text)
        output_bytes += len(rows[-1].encode()) + 1
        if output_bytes > MAX_SUBTITLE_BYTES:
            raise ValueError("Rendered subtitles exceed 32 MiB")
    return "\n".join(rows) + ("\n" if rows else "")


def finish_transcripts(options, started, paths=None):
    """Use the exact subtitle paths reported by this job only."""
    dest = Path(options.get("dest") or Path.home() / "Downloads").absolute()
    written, errors = [], []
    for source in dict.fromkeys(paths or []):
        try:
            written.append(_write_one(dest, Path(source)))
        except (ValueError, OSError) as exc:
            if len(errors) < 3:
                errors.append(str(exc)[:512])
    if not written:
        raise ValueError("; ".join(errors[:3]) or "No matching subtitles. Check the language or try transcription.")
    if errors:
        import warnings
        warnings.warn("Some subtitles were skipped: " + "; ".join(errors[:3]))
    return written


def _publish(folder, name, data):
    # Linux unnamed files disappear even on SIGKILL. Use a private staging
    # name on filesystems without O_TMPFILE. Never replace an existing target.
    temp = None
    try:
        fd = os.open(".", os.O_TMPFILE | os.O_WRONLY, 0o600, dir_fd=folder)
    except OSError as exc:
        if exc.errno not in (errno.EOPNOTSUPP, errno.EISDIR, errno.EINVAL):
            raise
        temp = ".transcript-" + secrets.token_hex(16)
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(fd)
            if temp is None:
                os.link(f"/proc/self/fd/{fd}", name, dst_dir_fd=folder)
            else:
                os.link(temp, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
    finally:
        if temp is not None:
            os.unlink(temp, dir_fd=folder)


def _write_one(dest, path):
    if not path.absolute().is_relative_to(dest) or path.suffix.lower() not in {".vtt", ".srt"}:
        raise ValueError("Unexpected transcript input")
    out = path.with_suffix(".txt")
    with _directory(path.parent) as folder:
        data = render(path, folder=folder).encode()
        if not data:
            raise ValueError("No readable subtitles")
        try:
            _publish(folder, out.name, data)
        except FileExistsError:
            if _read_regular(folder, out.name) != data:
                raise ValueError("Transcript already exists. Rename it or choose another folder.") from None
    return str(out)


# 16 kHz, 16-bit mono PCM consumes approximately 110 MiB per hour.
MAX_AUDIO_BYTES = 512 * 1024 * 1024
FFMPEG_SECONDS = 30 * 60
WHISPER_SECONDS = 2 * 60 * 60


def _exec_limited():
    """Apply limits in a fresh process, never in the desktop shell or worker."""
    import resource
    import signal
    import sys

    tool, seconds, size, *args = sys.argv[2:]
    if tool not in ("ffmpeg", "whisper-cli"):
        raise ValueError("Unknown media tool")
    # The extra byte distinguishes an overflow from a valid exact-size file,
    # even when a tool ignores a short write and exits successfully.
    limit = int(size) + 1
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    signal.alarm(int(float(seconds)) + 5)
    os.execvp(tool, [tool, *args])


def run_tool(command, timeout, max_bytes):
    """Enforce wall time and a per-file limit. Never buffer subprocess logs."""
    import signal
    import sys
    import time

    tool = command[0]
    deadline = time.monotonic() + timeout
    proc = subprocess.Popen([sys.executable, "-I", "-S", __file__, "--limited-tool",
                             tool, str(timeout), str(max_bytes), *command[1:]],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        # Pin the process group until descendants have been stopped. wait()
        # alone would reap the leader and allow reuse of its PID.
        while not os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError(f"{tool} timed out after {timeout} seconds")
            time.sleep(min(.1, remaining))
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
    if proc.returncode == -signal.SIGXFSZ:
        raise ValueError(f"{tool} exceeded its file size limit")
    if proc.returncode != 0:
        raise ValueError(f"{tool} failed. Check the installed program, input and output limits.")


def transcribe(media, model, output, language, translate):
    """Convert one local track and publish a complete, bounded SRT without replacement."""
    import tempfile

    if not re.fullmatch("[a-z]{2,3}|auto", language):
        raise ValueError("Enter auto or a two- or three-letter language code")
    media, model = media.resolve(strict=True), model.resolve(strict=True)
    if not media.is_file() or not model.is_file():
        raise ValueError("Choose regular local media and model files")
    with _directory(output.parent) as destination, tempfile.TemporaryDirectory() as tmp:
        try:
            os.stat(output.name, dir_fd=destination, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise ValueError("Choose an unused output path")
        audio = Path(tmp) / "audio.wav"
        run_tool(["ffmpeg", "-nostdin", "-loglevel", "error", "-n", "-protocol_whitelist",
                  "file", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000",
                  "-c:a", "pcm_s16le", "-fs", str(MAX_AUDIO_BYTES + 1), str(audio)],
                 FFMPEG_SECONDS, MAX_AUDIO_BYTES)
        try:
            info = audio.lstat()
        except OSError as exc:
            raise ValueError("FFmpeg produced no readable audio") from exc
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_AUDIO_BYTES:
            raise ValueError("Invalid or oversized intermediate audio. Try a shorter clip.")
        base = Path(tmp) / "result"
        run_tool(["whisper-cli", "-m", str(model), "-f", str(audio), "-l", language,
                  "-osrt", "-of", str(base)] + (["-tr"] if translate else []),
                 WHISPER_SECONDS, MAX_SUBTITLE_BYTES)
        with _directory(base.parent) as folder:
            try:
                data = _read_regular(folder, "result.srt")
            except FileNotFoundError:
                raise ValueError("No speech detected") from None
            except OSError as exc:
                raise ValueError("Invalid subtitle output from Whisper") from exc
        if not data.strip():
            raise ValueError("No speech detected")
        _publish(destination, output.name, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--timestamps", action="store_true")
    parser.add_argument("--keep-repeats", action="store_true")
    parser.add_argument("--offset", type=int, default=0, help="Milliseconds")
    parser.add_argument("--search", default="")
    parser.add_argument("--srt", action="store_true")
    parser.add_argument("--model", type=Path, help="Transcribe media with a local whisper.cpp model")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--translate", action="store_true", help="Translate speech to English")
    args = parser.parse_args()
    try:
        if args.model:
            return transcribe(args.file, args.model, args.output or args.file.with_suffix(".srt"),
                              args.language, args.translate)
        if args.translate:
            parser.error("--translate requires --model")
        data = render(args.file, timestamps=args.timestamps, clean=not args.keep_repeats,
                      search=args.search, srt=args.srt, offset=args.offset)
        if args.output:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(data)
        else:
            print(data, end="")
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


def _finish_job():
    """Read only local paths and return their indices, never arbitrary file targets."""
    import json
    import resource
    import signal
    import sys
    import warnings

    # Bound the converter even if its supervising worker exits unexpectedly.
    signal.alarm(310)
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = 512 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (cap if hard < 0 else min(cap, hard), hard))
    try:
        # The worker supplies a bounded, seekable memory file. Path strings
        # may be JSON escaped, so allow up to six bytes per input byte.
        source = os.fstat(0)
        if not stat.S_ISREG(source.st_mode) or source.st_size > 48 * 1024 * 1024:
            raise ValueError("Completion request too large")
        data = json.load(sys.stdin)
        mode = data["mode"]
        paths = data["paths"]
        if not isinstance(paths, list) or len(paths) > 2000 or any(
                not isinstance(p, str) or len(p) > 4096 for p in paths):
            raise ValueError("Invalid completion paths")
        if mode == "transcript":
            with warnings.catch_warnings(record=True) as messages:
                warnings.simplefilter("always")
                outputs = finish_transcripts({"dest": data["dest"]}, data["started"], paths)
            lookup = {str(Path(p).with_suffix(".txt")): i for i, p in enumerate(paths)
                      if Path(p).suffix.lower() in {".srt", ".vtt"}}
            reply = {"indices": [lookup[p] for p in dict.fromkeys(outputs)],
                     "message": " ".join(str(w.message) for w in messages)[:1024]}
        elif mode in ("subtitles", "thumbnail", "metadata"):
            if not paths or not stat.S_ISREG(os.lstat(paths[0]).st_mode):
                raise ValueError(f"No matching {mode} found")
            reply = {"indices": [0], "message": ""}
        else:
            raise ValueError("Unexpected completion mode")
    except (OSError, ValueError, KeyError, MemoryError, OverflowError) as error:
        reply = {"error": (str(error) or "File processing exceeded resource limits")[:1024]}
    print(json.dumps(reply))


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["--limited-tool"]:
        _exec_limited()
    elif sys.argv[1:] == ["--finish-job"]:
        _finish_job()
    else:
        import signal
        def stop(*_):
            raise SystemExit(143)
        signal.signal(signal.SIGTERM, stop)
        main()
