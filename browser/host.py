#!/usr/bin/env python3
"""Native messaging host. Accept only a URL, mode and language codes."""
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BROWSERS = {"chromium": "chromium", "chrome": "google-chrome", "brave": "BraveSoftware/Brave-Browser"}


def origin():
    key = json.loads((HERE / "extension.json").read_text())["key"]
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "chrome-extension://" + "".join(chr(97 + int(c, 16)) for c in digest) + "/"


@contextmanager
def directory(path, *, create=False):
    # Pin each component, including the browser profile, without following links.
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Expected an absolute configuration path without '..'")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    current = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=current)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=current)
            os.close(current)
            current = child
        yield current
    finally:
        os.close(current)


def publish(folder, path, content):
    """Install once. Repeating an identical setup never opens the target for writing."""
    name = path.name
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=folder)
    except FileNotFoundError:
        pass
    else:
        try:
            info = os.fstat(fd)
            if (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                    and info.st_nlink == 1 and info.st_size == len(content)
                    and os.read(fd, len(content) + 1) == content):
                return
        finally:
            os.close(fd)
        raise ValueError(f"Refusing to replace {path}. Inspect it and move it aside before retrying.")

    # Link a complete, private file into place. A competing creator always wins.
    temp = f".{name}.{secrets.token_hex(16)}"
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.link(temp, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
    finally:
        os.unlink(temp, dir_fd=folder)


def install(browser):
    # Omarchy treats a checked-in browser/manifest.json as a second shell plugin.
    # Materialize Chromium's manifest only when the user sets up the companion.
    template = (HERE / "extension.json").read_bytes()
    folder = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / BROWSERS[browser]
    target = folder / "NativeMessagingHosts" / "madn.ytdlp.json"
    data = dict(name="madn.ytdlp", description="Omarchy download queue", type="stdio",
                path=str(HERE / "host.py"), allowed_origins=[origin()])
    with directory(HERE) as extension, directory(target.parent, create=True) as hosts:
        publish(extension, HERE / "manifest.json", template)
        publish(hosts, target, json.dumps(data, indent=2).encode())
    print(target)


def receive(stream):
    size, = struct.unpack("=I", stream.read(4))
    if not 1 <= size <= 16384:
        raise ValueError()
    message = json.loads(stream.read(size))
    if not isinstance(message, dict) or message.keys() - {"url", "mode", "languages"}:
        raise ValueError()
    url = message["url"]
    mode = message["mode"]
    languages = message.get("languages", "en")
    if (mode not in ("video", "audio", "subtitles", "transcript", "thumbnail")
            or not re.fullmatch(r"https?://[^\s\x00-\x1f]+", url)
            or not re.fullmatch(r"[a-zA-Z0-9_,.-]{1,64}", languages)):
        raise ValueError()
    options = {"mode": mode, "languages": languages}
    result = subprocess.run([sys.executable, str(HERE.parent / "main.py"), "add", url,
                             "--options", json.dumps(options)], timeout=20,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    return result.returncode == 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "install" and sys.argv[2] in BROWSERS:
        try:
            install(sys.argv[2])
        except (OSError, ValueError) as exc:
            sys.exit(f"Browser registration failed: {exc}")
    else:
        try:
            ok = len(sys.argv) >= 2 and sys.argv[1] == origin() and receive(sys.stdin.buffer)
        except (OSError, ValueError, KeyError, TypeError, struct.error, subprocess.TimeoutExpired):
            ok = False
        data = json.dumps({"ok": ok}).encode()
        sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
