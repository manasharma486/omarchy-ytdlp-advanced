"""Exercise the actual queue, installed yt-dlp and FFmpeg using only loopback."""
import functools
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def run(home, url):
    env = dict(os.environ, HOME=str(home), NO_PROXY="*", no_proxy="*")
    for name in ("CONFIG", "DATA", "CACHE", "STATE"):
        env[f"XDG_{name}_HOME"] = str(home / name)

    def cli(*args):
        proc = subprocess.run([sys.executable, str(ROOT / "main.py"), *args], env=env,
                              capture_output=True, text=True, timeout=70)
        if proc.returncode:
            raise RuntimeError(proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    assert cli("inspect", url, "--options", "{}")["formats"]
    for mode, suffix in [("video", ".mp4"), ("subtitles", ".srt"), ("transcript", ".txt")]:
        dest = home / mode
        options = dict(dest=str(dest), mode=mode, speed="balanced", languages="en")
        job = cli("add", url, "--options", json.dumps(options))
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            row = next(row for row in cli("list") if row["id"] == job["id"])
            if row["status"] in ("completed", "failed"):
                break
            time.sleep(.3)
        assert row["status"] == "completed", row
        file = Path(row["path"])
        assert file.is_file() and file.suffix == suffix and file.stat().st_size > 0, (row, list(dest.iterdir()))
        if mode != "video":
            assert "Local test" in file.read_text()
            assert not list(dest.glob("*.mp4"))
        print(mode, file.name, file.stat().st_size, flush=True)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        site = home / "site"
        site.mkdir()
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=c=teal:s=160x90:d=2", "-c:v", "mpeg4", str(site / "clip.mp4")], check=True)
        (site / "clip.vtt").write_text("WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nLocal test\n")
        (site / "index.html").write_text("""<html><head><title>Offline check</title></head><body>
        <video controls><source src="clip.mp4" type="video/mp4">
        <track kind="subtitles" src="clip.vtt" srclang="en"></video></body></html>""")
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=site)) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                run(home, f"http://127.0.0.1:{server.server_port}/index.html")
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
