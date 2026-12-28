"""Verify real yt-dlp subscription archiving and stats against a loopback fixture."""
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

from smoke import Handler, ROOT


def check(home, url):
    env = dict(os.environ, HOME=str(home), NO_PROXY="*", no_proxy="*")
    for name in ("CONFIG", "DATA", "CACHE", "STATE"):
        env[f"XDG_{name}_HOME"] = str(home / name)

    def cli(*args, script="extras.py"):
        proc = subprocess.run([sys.executable, str(ROOT / script), *args], env=env,
                              capture_output=True, text=True, timeout=45)
        if proc.returncode:
            raise RuntimeError(proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def completed(rule):
        assert rule["last_job"] and not rule["error"], rule
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            jobs = cli("list", script="main.py")
            job = next(j for j in jobs if j["id"] == rule["last_job"])
            if job["status"] == "completed":
                return job
            if job["status"] not in ("queued", "running"):
                raise RuntimeError(job)
            time.sleep(.25)
        raise TimeoutError("Queue failed to finish the subscription check")

    dest = home / "media"
    options = {"dest": str(dest), "speed": "balanced", "sleep": 0, "sleep_max": 0}
    rule = cli("subscribe", url, "--limit", "1", "--options", json.dumps(options))
    first = completed(rule)
    clip = Path(first["path"])
    assert clip.is_file() and clip.parent == dest and clip.suffix == ".mp4", first
    initial = clip.stat()
    assert initial.st_size > 0
    assert Path(rule["options"]["archive"]).read_text().strip()
    assert cli("tick") == [], "Another check started before the interval elapsed"
    repeated = completed(cli("run", rule["id"]))
    assert first["id"] != repeated["id"]
    assert repeated["message"] in ("Already downloaded", "No new items (archived or filtered)"), repeated
    assert list(dest.iterdir()) == [clip] and clip.stat().st_mtime_ns == initial.st_mtime_ns
    stats = cli("stats")
    assert stats["counts"]["completed"] == 2 and stats["output_bytes"] == initial.st_size, stats
    cli("remove", rule["id"])
    assert cli("list") == []
    print(f"Subscription archive verified. Two checks, one file ({initial.st_size} bytes).")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        site = home / "site"
        site.mkdir()
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=c=blue:s=160x120:d=1", "-an", "-c:v", "mpeg4",
                        str(site / "blue.mp4")], check=True, timeout=20)
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=site)) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                check(home, f"http://127.0.0.1:{server.server_port}/blue.mp4")
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
