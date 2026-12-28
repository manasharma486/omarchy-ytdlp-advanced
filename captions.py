"""Local subtitle tools. Reads WebVTT and SubRip, never renders embedded markup."""
from __future__ import annotations

import argparse
import html
import re
import subprocess
from pathlib import Path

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


def read_cues(path):
    path = Path(path)
    if path.stat().st_size > 32 * 1024 * 1024:
        raise ValueError("Subtitle exceeds 32 MiB")
    for block in re.split(r"\n[ \t]*\n", path.read_text(encoding="utf-8-sig")):
        lines = block.strip().splitlines()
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


def render(path, *, timestamps=False, clean=True, offset=0, search="", srt=False, vtt=False):
    previous, last_end, rows = [], -10000, []
    for start, end, text in read_cues(path):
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
    return "\n".join(rows) + ("\n" if rows else "")


def finish_transcripts(options, started, paths=None):
    """Use the exact subtitle paths reported by this job only."""
    dest = Path(options.get("dest") or Path.home() / "Downloads").resolve()
    written, errors = [], []
    for source in dict.fromkeys(paths or []):
        try:
            written.append(_write_one(dest, Path(source)))
        except (ValueError, OSError) as exc:
            errors.append(str(exc))
    if not written:
        raise ValueError("; ".join(errors[:3]) or "No matching subtitles. Check the language or try transcription.")
    if errors:
        import warnings
        warnings.warn("Some subtitles were skipped: " + "; ".join(errors[:3]))
    return written


def _write_one(dest, path):
    if (path.is_symlink() or not path.resolve().is_relative_to(dest)
            or path.suffix.lower() not in {".vtt", ".srt"}):
        raise ValueError("Unexpected transcript input")
    text = render(path)
    if not text:
        raise ValueError("No readable subtitles")
    out = path.with_suffix(".txt")
    if (not out.is_symlink() and out.is_file() and out.stat().st_size <= 33554432
            and out.read_bytes() == text.encode()):
        return str(out)
    try:
        with out.open("x", encoding="utf-8") as handle:
            handle.write(text)
    except FileExistsError:
        raise ValueError("Transcript already exists. Rename it or choose another folder.") from None
    return str(out)


def transcribe(media, model, output, language, translate):
    # whisper.cpp uses a local model. No silent model download or cloud upload.
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / "audio.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist",
                        "file,pipe", "-i", str(media.resolve(strict=True)), "-vn", "-ac", "1",
                        "-ar", "16000", "-c:a", "pcm_s16le", str(audio)], check=True)
        base = Path(tmp) / "result"
        subprocess.run(["whisper-cli", "-m", str(model.resolve(strict=True)), "-f", str(audio),
                        "-l", language, "-osrt", "-of", str(base)] + (["-tr"] if translate else []),
                       check=True)
        data = base.with_suffix(".srt").read_bytes()
        with output.open("xb") as handle:
            handle.write(data)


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


if __name__ == "__main__":
    main()
