#!/usr/bin/env python3
"""Native messaging host. Accept only a URL, mode and language codes."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BROWSERS = {"chromium": "chromium", "chrome": "google-chrome", "brave": "BraveSoftware/Brave-Browser"}


def origin():
    key = json.loads((HERE / "extension.json").read_text())["key"]
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "chrome-extension://" + "".join(chr(97 + int(c, 16)) for c in digest) + "/"


def install(browser):
    # Omarchy treats a checked-in browser/manifest.json as a second shell plugin.
    # Materialize Chromium's manifest only when the user sets up the companion.
    manifest = HERE / "manifest.json"
    template = (HERE / "extension.json").read_bytes()
    if manifest.is_symlink():
        raise ValueError("Refusing to write a linked extension manifest")
    if not manifest.exists() or manifest.read_bytes() != template:
        if manifest.exists():
            raise ValueError("Existing browser/manifest.json differs. Back it up and move it before setup.")
        with manifest.open("xb") as output:
            output.write(template)
    folder = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / BROWSERS[browser]
    target = folder / "NativeMessagingHosts" / "madn.ytdlp.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    data = dict(name="madn.ytdlp", description="Omarchy download queue", type="stdio",
                path=str(HERE / "host.py"), allowed_origins=[origin()])
    target.write_text(json.dumps(data, indent=2))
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
        install(sys.argv[2])
    else:
        try:
            ok = len(sys.argv) >= 2 and sys.argv[1] == origin() and receive(sys.stdin.buffer)
        except (OSError, ValueError, KeyError, TypeError, struct.error, subprocess.TimeoutExpired):
            ok = False
        data = json.dumps({"ok": ok}).encode()
        sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
