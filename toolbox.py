"""Local operations used by the panel (batch card, Settings → Health). Requests are read from standard input."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import sys
from urllib.parse import urlsplit

import batch
import engine

DEPENDENCIES = {
    "yt-dlp": "yt-dlp", "ffmpeg": "ffmpeg", "ffprobe": "ffmpeg", "aria2c": "aria2",
    "node": "nodejs", "deno": "deno", "whisper-cli": "whisper-cpp", "wl-paste": "wl-clipboard",
}
# Packages that may be installed although no program on PATH stands for them.
LIBRARIES = {"python-ytmusicapi"}
LIMIT = 1024 * 1024


def read_batch(data):
    if data.get("file"):
        path = Path(data["file"]).expanduser()
        if not path.is_absolute():
            raise ValueError("Use an absolute path")
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:
                raise ValueError("Choose a regular text file up to 1 MiB")
            entries = batch.read_urls(source)
    else:
        entries = batch.read_urls(io.BytesIO(data.get("links", "").encode()))
    opts = data["options"]
    if not isinstance(opts, dict):
        raise ValueError("Invalid batch options")
    if opts.get("completion") == "folder":
        opts = dict(opts, completion="none")
    if any(opts.get(k) for k in ("browser", "cookies_file", "headers", "proxy", "referer")):
        if not data.get("allowAuth"):
            raise ValueError("Review the sites and confirm authenticated batch access")
    minimum = int(data.get("minimum") or 0)
    duplicates = bool(data.get("duplicates"))
    signature = hashlib.sha256(json.dumps([entries, opts, minimum, duplicates], sort_keys=True).encode()).hexdigest()
    if data["action"] == "enqueue" and data.get("signature") != signature:
        raise ValueError("Batch changed. Preview again before queuing.")
    result = batch.enqueue(entries, opts, dry_run=data["action"] == "preview",
                           duplicates=duplicates, min_free_mib=minimum)
    result["signature"] = signature
    result["sites"] = sorted({urlsplit(url).hostname for _, url in entries})
    return result


def package_command(package):
    if package not in DEPENDENCIES.values() and package not in LIBRARIES:
        raise ValueError("Choose a known dependency")
    return ["/usr/bin/pkexec", "/usr/bin/pacman", "-S", "--needed", "--noconfirm", "--", package]


def preview_package(package):
    command = package_command(package)
    result = subprocess.run(["/usr/bin/pacman", "-Sp", "--needed", "--print-format", "%n %v", "--", package],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
    if result.returncode or not result.stdout.strip():
        raise ValueError(result.stderr.strip()[-400:] or "No new packages to install. Check your PATH.")
    return {"package": package, "command": " ".join(command), "packages": result.stdout.strip()[:4096]}


def install_package(package):
    # Never elevate the plugin or a user-specified path. Only pacman receives privileges.
    command = package_command(package)
    proc = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, timeout=900)
    if proc.returncode:
        if proc.returncode in (126, 127):
            raise ValueError("Installation cancelled or not authorized")
        raise ValueError(proc.stderr.decode("utf-8", "replace").strip()[-400:] or "Package installation failed")
    return {"installed": package}


def run(data):
    action = data["action"]
    if action in ("preview", "enqueue"):
        return read_batch(data)
    if action == "plan":
        return preview_package(data["package"])
    if action == "install":
        return install_package(data["package"])
    if action == "disk":
        return batch.disk(data.get("dest"))
    if action == "doctor":
        report = engine.doctor()
        report["packages"] = [{"program": name, "package": package, "found": bool(shutil.which(name))}
                              for name, package in DEPENDENCIES.items()]
        return report
    raise ValueError("Unknown tool")


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(2 * LIMIT + 1)
        if len(raw) > 2 * LIMIT:
            raise ValueError("Request too large")
        print(json.dumps(run(json.loads(raw))))
    except (ValueError, TypeError, AttributeError, KeyError, OSError, sqlite3.Error,
            subprocess.SubprocessError, RecursionError) as exc:
        print(json.dumps({"error": str(exc)[:400]}))
        sys.exit(1)
