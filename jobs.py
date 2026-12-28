"""Durable per-user queue. SQLite serializes commands; one detached worker owns children."""
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
import warnings
from contextlib import closing

BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
TERMINAL = ("completed", "failed", "cancelled")
SOURCES = {
    "pause": ("queued", "running"), "resume": ("paused",),
    "cancel": ("queued", "running", "paused"), "retry": TERMINAL,
    "remove": TERMINAL, "move": ("queued",),
}
REPORT = [
    "--newline", "--progress", "--no-colors", "--no-simulate",
    "--progress-template", "download:MADN_PROGRESS:[%(progress._percent_str|null)j,"
    "%(progress._speed_str|null)j,%(progress._eta_str|null)j,%(progress.downloaded_bytes|0)s,"
    "%(progress.speed|0)s]",
    "--progress-template", "postprocess:MADN_PROCESSING:",
    "--print", "before_dl:MADN_TITLE:%(title)j",
    "--print", "before_dl:MADN_ITEM:[%(playlist_index|0)j,%(playlist_count,n_entries|0)j]",
    "--print", "after_move:MADN_PATH:%(filepath)j",
]


def _connect(root):
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    root.chmod(0o700)
    file = root / "jobs.db"
    with open(os.open(file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as handle:
        os.fchmod(handle.fileno(), 0o600)
    db = sqlite3.connect(file, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, pos INTEGER, data TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS settings (concurrency INTEGER)")
    return db


def _concurrency(db):
    return (db.execute("SELECT concurrency FROM settings").fetchone() or (2,))[0]


def _save(db, job):
    db.execute("UPDATE jobs SET data=? WHERE id=?", (json.dumps(job), job["id"]))


def _rows(db, active=False):
    sql = "SELECT id,pos,data FROM jobs WHERE json_valid(data)"
    if active:
        sql += " AND json_extract(data,'$.status') IN ('queued','running')"
    for key, pos, raw in db.execute(sql + " ORDER BY pos"):
        job = json.loads(raw)
        if isinstance(job, dict) and job.get("id") == key and "status" in job:
            yield pos, job


def _prune(db, retain=200):
    return db.execute("""
        DELETE FROM jobs WHERE id IN (
            SELECT id FROM jobs WHERE json_valid(data)
            AND json_extract(data,'$.status') IN ('completed','failed','cancelled')
            ORDER BY json_extract(data,'$.finished') DESC LIMIT -1 OFFSET ?
        )""", (retain,)).rowcount


def _status(job, status):
    job.update(status=status, phase="", speed="", speed_bps=0, eta="")
    if status in TERMINAL:
        job["finished"] = time.time()


def _reset(job):
    _status(job, "queued")
    job.update(progress=0, paths=[], path="", error="", message="", bytes=0, item=0, count=0, finished=0)


def _command(db, command, url=None, options=None, job_id=None, direction=None):
    if command == "settings":
        if options:
            n = options.get("concurrency")
            if set(options) != {"concurrency"} or type(n) is not int or not 1 <= n <= 8:
                raise ValueError("Expected concurrency from 1 to 8")
            db.execute("DELETE FROM settings")
            db.execute("INSERT INTO settings VALUES (?)", (n,))
        return {"concurrency": _concurrency(db)}
    if command == "add":
        from download import build_args
        options = {} if options is None else options
        build_args(url, options)
        job = dict(id=uuid.uuid4().hex, created=time.time(), url=url, title="", options=options)
        _reset(job)
        db.execute("INSERT INTO jobs SELECT ?,coalesce(max(pos),0)+1,? FROM jobs",
                   (job["id"], json.dumps(job)))
        return job
    if command == "clear":
        return {"removed": _prune(db, 0)}
    rows = list(_rows(db))
    if command == "list":
        pending = [j for _, j in rows if j["status"] not in TERMINAL]
        history = [j for _, j in rows if j["status"] in TERMINAL]
        return pending + sorted(history, key=lambda j: j.get("finished", 0), reverse=True)
    if command == "stats":
        statuses = [j["status"] for _, j in rows]
        return dict(total=len(rows), active=statuses.count("running"),
                    **{s: statuses.count(s) for s in ("queued", "paused", *TERMINAL)})
    job = next((j for _, j in rows if j["id"] == job_id), None)
    if not job:
        raise ValueError("No such job")
    if job["status"] not in SOURCES[command]:
        raise ValueError(f"Cannot {command} a {job['status']} job")
    if command == "remove":
        db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
    elif command == "move":
        if direction not in ("up", "down"):
            raise ValueError("Choose up or down")
        queue = [(pos, j["id"]) for pos, j in rows if j["status"] == "queued"]
        i = next(i for i, (_, key) in enumerate(queue) if key == job_id)
        k = i + (1 if direction == "down" else -1)
        if 0 <= k < len(queue):
            db.executemany("UPDATE jobs SET pos=? WHERE id=?",
                           [(queue[k][0], job_id), (queue[i][0], queue[k][1])])
    else:
        if job["status"] == "running":
            # Stop promptly even if the worker crashed just before this request.
            _signal(job, signal.SIGTERM)
            job.pop("pid", None)
            job.pop("start_ticks", None)
        if command == "retry":
            _reset(job)
        else:
            _status(job, {"pause": "paused", "cancel": "cancelled", "resume": "queued"}[command])
        _save(db, job)
        if command == "cancel":
            _prune(db)
    return job


def _identity(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if int(fields[2]) == pid and int(fields[3]) == pid:
            return fields[19]  # start time, field 22
    except (OSError, IndexError, ValueError):
        pass
    return None


def _signal(job, sig):
    if job.get("boot") != BOOT:
        return
    pid = job.get("pid")
    if type(pid) is int and pid > 1 and job.get("start_ticks") and _identity(pid) == job["start_ticks"]:
        try:
            os.killpg(pid, sig)
        except ProcessLookupError:
            pass


def _number(value):
    try:
        return max(0, int(float(value)))
    except (ValueError, TypeError, OverflowError):
        return 0


class Download:
    def __init__(self, job):
        from download import build_args
        from engine import resolve

        options = job["options"]
        args = build_args(job["url"], options)
        exe = resolve(options.get("engine", "system"))
        self.mode = options.get("mode", "video")
        args[-2:-2] = REPORT
        if self.mode in ("subtitles", "transcript"):
            args[-2:-2] = ["--print", "after_video:MADN_SUBS:%(requested_subtitles.:.filepath)j"]
        if self.mode == "thumbnail":
            args[-2:-2] = ["--print", "before_dl:MADN_THUMB:%(thumbnails.:.filepath)j"]
        if self.mode == "metadata":
            args[-2:-2] = ["--print", "before_dl:MADN_PATH:%(infojson_filename)j"]
        self.paths = []
        self.buffer = b""
        self.error = ""
        self.stopping = None
        self.job = job
        job.update(status="running", phase="starting", started=time.time(), title="", paths=[], path="")
        self.proc = subprocess.Popen([exe, *args], start_new_session=True,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT)
        job.update(boot=BOOT, pid=self.proc.pid, start_ticks=_identity(self.proc.pid))
        os.set_blocking(self.proc.stdout.fileno(), False)

    def _line(self, line):
        job = self.job
        key, _, raw = line.partition(":")
        if key == "ERROR" or line.startswith("yt-dlp: error:"):
            self.error = re.sub(r'https?://\S+', '[URL]', raw.strip())[:500]
        if not key.startswith("MADN_"):
            return
        if key == "MADN_PROCESSING":
            job.update(phase="processing", speed="", speed_bps=0, eta="")
            return
        try:
            value = json.loads(raw)
        except ValueError:
            return
        if key == "MADN_PROGRESS" and isinstance(value, list) and len(value) >= 3:
            pct, speed, eta, size, bps = (value + [0, 0])[:5]
            match = re.search(r"[0-9]+(?:\.[0-9]+)?", str(pct))
            job.update(phase="downloading", speed=str(speed or "").strip(), eta=str(eta or "").strip(),
                       progress=min(100, float(match[0])) if match else 0,
                       bytes=_number(size), speed_bps=_number(bps))
        elif key == "MADN_TITLE" and isinstance(value, str):
            job.update(title=value, phase="downloading")
        elif key == "MADN_ITEM" and isinstance(value, list) and len(value) == 2:
            job.update(item=_number(value[0]), count=_number(value[1]))
        elif key == "MADN_PATH" and isinstance(value, str):
            job["path"] = value
            if len(job["paths"]) < 2000:
                job["paths"].append(value)
        elif key in ("MADN_SUBS", "MADN_THUMB") and isinstance(value, list):
            self.paths.extend(p for p in value if isinstance(p, str) and p)
            if self.paths:
                job["path"] = self.paths[-1]
                job["paths"] = self.paths[:2000]

    def tick(self, cancelled):
        job = self.job
        if cancelled:
            if self.stopping is None:
                _signal(job, signal.SIGTERM)
                self.stopping = time.monotonic()
            # Keep the leader unreaped while signalling its group to avoid PID reuse.
            if time.monotonic() - self.stopping < .75:
                return False
            _signal(job, signal.SIGKILL)
        # Read after checking for exit, so a final path written just before
        # exit is still consumed if it arrived between two ticks.
        if (job["options"].get("live") and job["phase"] == "starting"
                and time.time() - job["started"] > 3600):
            raise ValueError("Recording did not start within one hour")
        if self.proc.returncode is None and os.waitid(
                os.P_PID, self.proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            # The zombie still owns its PID, so any surviving helpers are ours.
            _signal(job, signal.SIGKILL)
            self.proc.wait()
        code = self.proc.returncode
        for _ in range(16):
            data = self.proc.stdout.read(65536)
            if not data:
                break
            lines = (self.buffer + data).split(b"\n")
            self.buffer = lines.pop()[-65536:]
            for line in lines:
                self._line(line.decode("utf-8", "replace").strip())
        else:
            return False
        if code is None:
            return False
        self.proc.stdout.close()
        if self.buffer:
            self._line(self.buffer.decode("utf-8", "replace").strip())
        if cancelled:
            return True
        # yt-dlp uses exit 101 when --max-downloads deliberately stops a playlist.
        reached_limit = code == 101 and job["options"].get("max_downloads") and job["path"]
        if code and not reached_limit:
            raise ValueError(self.error or f"yt-dlp exited with status {code}")
        if job["options"].get("archive") and not job["path"] and not job["title"]:
            job["message"] = "No new items (archived or filtered)"
        elif self.mode == "transcript":
            from captions import finish_transcripts
            with warnings.catch_warnings(record=True) as messages:
                warnings.simplefilter("always")
                outputs = finish_transcripts(job["options"], job["started"], self.paths)
                job.update(path=outputs[-1], paths=outputs[:2000])
            job["message"] = " ".join(str(w.message) for w in messages)
        elif self.mode in ("subtitles", "thumbnail", "metadata"):
            if not job["path"] or not Path(job["path"]).is_file():
                raise ValueError(f"No matching {self.mode} found")
        _status(job, "completed")
        job.update(progress=100)
        return True


def _claim(lock):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _stop(child):
    if child.proc.returncode is None:
        _signal(child.job, signal.SIGKILL)
        child.proc.wait()
    child.proc.stdout.close()


def _recover(job):
    if job.get("boot") != BOOT:
        return
    _signal(job, signal.SIGKILL)
    leader = job.get("pid")
    if type(leader) is not int or leader <= 1 or not job.get("start_ticks"):
        return
    # If the worker and downloader both died, helpers may still own the session.
    if Path(f"/proc/{leader}").exists():
        return
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
            if (int(fields[2]) == leader == int(fields[3])
                    and int(fields[19]) >= int(job["start_ticks"])
                    and stat.stat().st_uid == os.getuid()
                    and not Path(f"/proc/{leader}").exists()):
                os.killpg(leader, signal.SIGKILL)
                return
        except (OSError, IndexError, ValueError):
            continue


def _worker(db, lock):
    if not _claim(lock):
        return {"started": False}
    active, finished = {}, {}
    last_flush, delay = 0, .1
    try:
        while True:
            started = {}
            try:
                # Drain outputs and convert transcripts without holding a write lock.
                rows = {j["id"]: j for _, j in _rows(db, active=True)}
                for key, child in list(active.items()):
                    job = child.job
                    cancelled = rows.get(key, {}).get("status") != "running"
                    try:
                        done = child.tick(cancelled)
                    except Exception as exc:
                        _stop(child)
                        _status(job, "failed")
                        job["error"] = str(exc)
                        done = True
                    if done:
                        del active[key]
                        job.pop("pid", None)
                        job.pop("start_ticks", None)
                        if not cancelled:
                            finished[key] = job

                flush = time.monotonic() - last_flush >= .5
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    rows = {j["id"]: j for _, j in _rows(db, active=True)}
                    limit = _concurrency(db)
                    for key, job in rows.items():
                        if job["status"] == "running":
                            if key in finished:
                                _save(db, finished[key])
                            elif key in active:
                                if flush and active[key].job != job:
                                    _save(db, active[key].job)
                            else:
                                _recover(job)
                                _status(job, "failed")
                                job["error"] = "Worker interrupted. Retry to continue."
                                job.pop("pid", None)
                                job.pop("start_ticks", None)
                                _save(db, job)
                            continue
                        if key in active:
                            continue
                        live = bool(job["options"].get("live"))
                        used = sum(bool(c.job["options"].get("live")) == live
                                   for c in (*active.values(), *started.values()))
                        if used >= (4 if live else limit):
                            continue
                        try:
                            started[key] = Download(job)
                        except Exception as exc:
                            _status(job, "failed")
                            job["error"] = str(exc)
                        _save(db, job)
                    if finished or any(j["status"] == "failed" for j in rows.values()):
                        _prune(db)
                active.update(started)
                finished.clear()
                if flush:
                    last_flush = time.monotonic()
                delay = .1
                if not active:
                    # Serialize the last check and handoff with concurrent add.
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        if next(_rows(db, active=True), None) is None:
                            fcntl.flock(lock, fcntl.LOCK_UN)
                            return {"started": True}
            except sqlite3.OperationalError:
                # Retry full or busy state storage without killing committed transfers.
                for child in started.values():
                    if child.job["id"] not in active:
                        _stop(child)
                delay = min(2, delay * 2)
            time.sleep(delay)
    finally:
        for child in active.values():
            _stop(child)


def dispatch(command, **kwargs):
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    root = Path(state) / "madn.ytdlp"
    with closing(_connect(root)) as db, open(
            os.open(root / "worker.lock", os.O_CREAT | os.O_RDWR, 0o600), "r+") as lock:
        if command == "worker":
            return _worker(db, lock)
        with db:
            db.execute("BEGIN IMMEDIATE")
            result = _command(db, command, **kwargs)
            # Also recover interrupted queues after logout/crash on the next poll.
            if next(_rows(db, active=True), None) and _claim(lock):
                fcntl.flock(lock, fcntl.LOCK_UN)
                subprocess.Popen([sys.executable, str(Path(__file__).with_name("main.py")), "worker"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
            return result
