"""Durable per-user queue. SQLite serializes commands; one detached worker owns children."""
import fcntl
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing

BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
CAPTIONS_SCRIPT = Path(__file__).with_name("captions.py")
TRANSCRIPT_SECONDS = 300
STALL_SECONDS = 90
IDLE_SECONDS = 10 * 60
LONG_IDLE_SECONDS = 60 * 60
MAX_RUN_SECONDS = 7 * 86400
BACKOFF_SECONDS = 5
MAX_PENDING = 500
MAX_PATHS = 2000
PAGE_SIZE = 20
# Include only valid rows in the covering index. In particular, never sort the
# potentially large JSON blobs containing playlist paths to produce a page.
_STATE = "CASE WHEN json_valid(data) THEN CASE WHEN json_extract(data,'$.id')=id THEN json_extract(data,'$.status') END END"
_FINISHED = "CASE WHEN json_valid(data) THEN coalesce(json_extract(data,'$.finished'),0) END"
_LIVE = "CASE WHEN json_valid(data) THEN json_extract(data,'$.options.live') END"
_PENDING = "('running','paused','queued')"
_HISTORY = "('completed','failed','cancelled')"
TERMINAL = ("completed", "failed", "cancelled")
SOURCES = {
    "pause": ("queued", "running"), "resume": ("paused",),
    "cancel": ("queued", "running", "paused"), "retry": TERMINAL,
    "remove": TERMINAL, "move": ("queued",), "take": ("queued", "paused"),
}
MAX_TAKEN = 1024 * 1024
REPORT = [
    "--newline", "--progress", "--no-colors", "--no-simulate",
    "--progress-template", "download:MADN_PROGRESS:[%(progress._percent_str|null)j,"
    "%(progress._speed_str|null)j,%(progress._eta_str|null)j,%(progress.downloaded_bytes|0)s,"
    "%(progress.speed|0)s]",
    "--progress-template", "postprocess:MADN_PROCESSING:",
    "--print", "before_dl:MADN_TITLE:%(title)j",
    "--print", "before_dl:MADN_PROTOCOL:%(protocol)j",
    "--print", "before_dl:MADN_ITEM:[%(playlist_index|0)j,%(playlist_count,n_entries|0)j]",
    "--print", "after_move:MADN_PATH:%(filepath)j",
]


def _connect(root):
    from local_state import private_directory, private_file
    private_directory(root)
    file = root / "jobs.db"
    with private_file(file, create=True):
        pass
    db = sqlite3.connect(file, timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, pos INTEGER, data TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS settings (concurrency INTEGER)")
    db.execute(f"CREATE INDEX IF NOT EXISTS queued_slots ON jobs (pos,{_LIVE},id) WHERE {_STATE}='queued'")
    db.execute("CREATE INDEX IF NOT EXISTS jobs_order ON jobs (pos)")
    db.execute(f"CREATE INDEX IF NOT EXISTS queue_summary ON jobs ({_STATE},pos,{_FINISHED},id)")
    return db


def _concurrency(db):
    return (db.execute("SELECT concurrency FROM settings").fetchone() or (2,))[0]


def _save(db, job):
    db.execute("UPDATE jobs SET data=? WHERE id=?", (json.dumps(job), job["id"]))


def _rows(db):
    # Never hold a reader lock across a yield. History consumers may stat files
    # on an unavailable mount, while the worker must still be able to commit.
    end = db.execute("SELECT max(pos) FROM jobs").fetchone()[0]
    after = -1
    while end is not None and after < end:
        page = db.execute(f"SELECT pos,id FROM jobs WHERE pos>? AND pos<=? AND {_STATE} IS NOT NULL "
                          "ORDER BY pos LIMIT 64", (after, end)).fetchall()
        if not page:
            return
        for after, key in page:
            row = db.execute("SELECT data FROM jobs WHERE id=?", (key,)).fetchone()
            if row:
                yield after, json.loads(row[0])


def _has_work(db):
    return db.execute(f"SELECT 1 FROM jobs WHERE {_STATE} IN ('queued','running') LIMIT 1").fetchone() is not None


def _prune(db, retain=200, discard=None):
    surplus = f"""SELECT id FROM jobs WHERE {_STATE} IN {_HISTORY}
                  ORDER BY {_FINISHED} DESC, pos LIMIT -1 OFFSET ?"""
    if discard is not None:
        # A deleted row can never be retried. Hand over only its recorded private folders.
        for key, in db.execute(f"SELECT id FROM jobs WHERE id IN ({surplus}) AND "
                               "CASE WHEN json_valid(data) THEN json_type(data,'$.scratch_identity') END='object'", (retain,)).fetchall():
            record = _abandoned(_get(db, key))
            if record:
                discard.append(record)
    return db.execute(f"DELETE FROM jobs WHERE id IN ({surplus})", (retain,)).rowcount


def _status(job, status):
    job.update(status=status, phase="", speed="", speed_bps=0, eta="")
    if status in TERMINAL:
        job["finished"] = time.time()


def _reset(job):
    _status(job, "queued")
    job.update(access="unknown", drm=False, recovery="", recovery_at=0, progress=0,
               paths=[], path="", error="", message="", bytes=0, item=0, count=0, finished=0)


def _require_room(db, requested):
    # dispatch holds BEGIN IMMEDIATE until insertion/retry commits. Competing
    # browser, scheduler and CLI producers cannot reserve the same last slot.
    pending, = db.execute(f"SELECT count(*) FROM jobs WHERE {_STATE} IN {_PENDING}").fetchone()
    remaining = max(0, MAX_PENDING - pending)
    if requested > remaining:
        raise ValueError(f"Queue limit is {MAX_PENDING} pending jobs. {remaining} slots available. "
                         "Wait for jobs to finish or cancel pending jobs.")


def iter_jobs():
    """Stream full records for local automation and duplicate checks, independent of UI pages."""
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    with closing(_connect(Path(state) / "madn.ytdlp")) as db:
        for _, job in _rows(db):
            yield job


def _finite(value):
    """A stored 1e999 reads back as infinity, which no reply can carry."""
    return isinstance(value, (int, float)) and value == value and abs(value) != float("inf")


def _summary(job):
    # Keep action targets exact. Never pass a shortened filename to Studio.
    def text(key, size):
        value = job.get(key)
        return value[:size] if isinstance(value, str) else ""

    path = job.get("path") or ""
    options = job.get("options")  # A damaged row must not take the whole page down.
    result = {k: job.get(k, 0) for k in ("progress", "created", "finished", "speed_bps", "item", "count")
              if _finite(job.get(k, 0))}
    result.update(id=job["id"], status=job["status"], title=text("title", 512),
                  url=text("url", 2048), phase=text("phase", 40), speed=text("speed", 64),
                  eta=text("eta", 64), error=text("error", 1024), message=text("message", 512),
                  drm=bool(job.get("drm")), access=text("access", 40),
                  path=path if isinstance(path, str) and len(path) <= 4096 else "",
                  options={"mode": str(options.get("mode", "video") if isinstance(options, dict) else "video")[:64]})
    return result


def _measure(items, files, patience=.25):
    """Add the size on disk to finished rows whose files are all still there.

    The stored byte count is that of the last stream alone. A mount that does
    not answer must never hold up the listing, so the rows go without a size.
    """
    if not files:
        return
    sizes = {}

    def work():
        for key, names in files.items():
            try:
                infos = [os.stat(name) for name in dict.fromkeys(names)]
            except (OSError, ValueError):
                continue
            if all(stat.S_ISREG(info.st_mode) for info in infos):
                sizes[key] = sum(info.st_size for info in infos)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(patience)
    known = dict(sizes)
    for row in items:
        if known.get(row["id"]):
            row["bytes"] = known[row["id"]]


def _counts(db):
    return dict(db.execute(f"SELECT {_STATE},count(*) FROM jobs INDEXED BY queue_summary GROUP BY 1"))


def _page(db, offset, limit, section, search):
    if type(offset) is not int or not 0 <= offset <= 2147483647 or type(limit) is not int or not 1 <= limit <= PAGE_SIZE:
        raise ValueError("Use a nonnegative offset and a limit from 1 to 20")
    if section not in ("all", "queue", "history") or not isinstance(search, str) or len(search) > 256:
        raise ValueError("Invalid queue section or search")
    order = "pos"
    if section == "all":
        where = f"{_STATE} IS NOT NULL"
        order = f"({_STATE} IN {_HISTORY}), CASE WHEN {_STATE} IN {_HISTORY} THEN {_FINISHED} END DESC, pos"
    elif section == "queue":
        where = f"{_STATE} IN {_PENDING}"
    else:
        where = f"{_STATE} IN {_HISTORY}"
        order = f"{_FINISHED} DESC, pos"
        if search:
            term = search.casefold()
            # As bytes: a title or file name with half a character pair is no text to SQLite.
            db.create_function("matches_job", 4, lambda *parts: term in " ".join(
                (p or b"").decode("utf-8", "replace") for p in parts).casefold())
            where += " AND matches_job(" + ",".join(
                f"CAST(json_extract(data,'$.{k}') AS BLOB)" for k in ("title", "path", "status", "url")) + ")"
    source = f"FROM jobs INDEXED BY queue_summary WHERE {where}"
    if section != "all":
        counts = _counts(db)
        history = sum(counts.get(s, 0) for s in TERMINAL)
        active = counts.get("running", 0)
        queued = counts.get("queued", 0)
        pending = active + queued + counts.get("paused", 0)
        total = pending if section == "queue" else history
        if section == "history" and search:
            total = db.execute("SELECT count(*) " + source).fetchone()[0]
        offset = min(offset, max(0, (total - 1) // limit * limit))
    keys = db.execute(f"SELECT id,pos {source} ORDER BY {order} LIMIT ? OFFSET ?", (limit, offset))
    items = []
    files = {}
    rank = 0
    for key, pos in keys:
        if not items and section == "queue" and offset:
            rank = db.execute(f"SELECT count(*) FROM jobs WHERE {_STATE}='queued' AND pos<?", (pos,)).fetchone()[0]
        job = _get(db, key)
        # Preserve ordinary CLI records. Even maximally escaped rows fit the
        # wrapper's 4 MiB response budget across all 20 records.
        if section == "all" and len(json.dumps(job)) <= 128 * 1024:
            items.append(job)
            continue
        row = _summary(job)
        if section == "all":
            row["summary"] = True
        if job["status"] == "queued":
            row["queueIndex"] = rank
            rank += 1
        items.append(row)
        if section == "history" and job["status"] == "completed":
            names = job.get("paths") or [job.get("path")]
            if isinstance(names, list) and len(names) <= 256 and all(isinstance(n, str) and n for n in names):
                files[job["id"]] = names
    if section == "all":
        return items
    _measure(items, files)
    speed, progress = db.execute(f"""
        SELECT sum(min(max(CAST(json_extract(data,'$.speed_bps') AS INTEGER),0),1099511627776)),
               max(CASE WHEN json_extract(data,'$.phase')='downloading' THEN json_extract(data,'$.progress') END)
        FROM jobs WHERE {_STATE}='running'""").fetchone()
    latest = db.execute(f"SELECT id FROM jobs WHERE {_STATE} IN {_HISTORY} ORDER BY {_FINISHED} DESC,pos LIMIT 1").fetchone()
    return dict(items=items, offset=offset, limit=limit, total=total, pending=pending, history=history,
                latest=latest[0] if latest else "", active=active, busy=bool(queued or active),
                rate=speed or 0, progress=progress if active == 1 and _finite(progress) and progress else 0)


def _get(db, job_id):
    row = db.execute(f"SELECT data FROM jobs WHERE id=? AND {_STATE} IS NOT NULL", (job_id,)).fetchone()
    if not row:
        raise ValueError("No such job")
    return json.loads(row[0])


def _abandoned(job):
    """Describe a deleted job's recorded private folders, with nothing else from its record."""
    identity = job.get("scratch_identity")
    options = job.get("options")
    if not isinstance(identity, dict) or not identity or not isinstance(options, dict):
        return None
    record = dict(id=job["id"], path=job.get("path") or "", options={"dest": options.get("dest")},
                  scratch_identity=identity)
    record.update({key: job[key] for key in ("boot", "pid", "start_ticks") if key in job})
    return record


def _clear_queue(db, discard):
    # The caller holds the writer lock. The worker observes a missing row the
    # same way as a cancelled one. It stops the process group and never saves.
    keys = [key for key, in db.execute(f"SELECT id FROM jobs WHERE {_STATE} IN {_PENDING}")]
    for key in keys:
        job = _get(db, key)
        if job["status"] == "running":
            # Stop promptly even if the worker crashed just before this request.
            _signal(job, signal.SIGTERM)
        record = _abandoned(job)
        if record and discard is not None:
            discard.append(record)
    return db.execute(f"DELETE FROM jobs WHERE {_STATE} IN {_PENDING}").rowcount


def _patched(db, job_id, patch):
    """Validate a retry with changed options before taking the writer lock, as add does."""
    from download import build_args
    if not isinstance(patch, dict):
        raise ValueError("Options must be an object")
    patch = json.loads(json.dumps(patch, allow_nan=False))
    job = _get(db, job_id)
    if job["status"] not in SOURCES["retry"]:
        raise ValueError(f"Cannot retry a {job['status']} job")
    stored = job.get("options")
    options = dict(stored) if isinstance(stored, dict) else {}
    for key, value in patch.items():
        if value is None:
            options.pop(key, None)  # JSON merge patch: null removes a stored option.
        else:
            options[key] = value
    build_args(job.get("url"), options)
    return job.get("url"), stored, options


def _command(db, command, url=None, options=None, job_id=None, direction=None, urls=None,
             offset=0, limit=PAGE_SIZE, section="all", search="", discard=None):
    if command == "settings":
        if options:
            n = options.get("concurrency")
            if set(options) != {"concurrency"} or type(n) is not int or not 1 <= n <= 8:
                raise ValueError("Expected concurrency from 1 to 8")
            db.execute("DELETE FROM settings")
            db.execute("INSERT INTO settings VALUES (?)", (n,))
        return {"concurrency": _concurrency(db)}
    if command in ("add", "add_batch"):
        from download import build_args
        # Validate all inputs before taking the writer lock. Archive checks,
        # command lookup and runtime detection can touch a slow filesystem.
        options = {} if options is None else json.loads(json.dumps(options, allow_nan=False))
        links = (url,) if command == "add" else tuple(urls)
        if len(links) > MAX_PENDING:
            raise ValueError(f"Queue limit is {MAX_PENDING} pending jobs.")
        for link in links:
            build_args(link, options)
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        _require_room(db, len(links))
        position, = db.execute("SELECT coalesce(max(pos),0) FROM jobs INDEXED BY jobs_order").fetchone()
        ids = []
        for index, link in enumerate(links, 1):
            job = dict(id=uuid.uuid4().hex, created=time.time(), url=link, title="", options=options)
            _reset(job)
            db.execute("INSERT INTO jobs VALUES (?, ?, ?)", (job["id"], position + index, json.dumps(job)))
            if command == "add":
                return job
            ids.append(job["id"])
        return ids
    if command == "clear":
        return {"removed": _prune(db, 0, discard)}
    if command == "clear-queue":
        return {"removed": _clear_queue(db, discard)}
    if command == "list":
        return _page(db, offset, limit, section, search)
    if command == "stats":
        counts = _counts(db)
        return dict(total=sum(counts.get(s, 0) for s in ("running", "queued", "paused", *TERMINAL)),
                    active=counts.get("running", 0),
                    **{s: counts.get(s, 0) for s in ("queued", "paused", *TERMINAL)})
    patched = None
    if command == "retry" and options is not None:
        patched = _patched(db, job_id, options)
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
    job = _get(db, job_id)
    if command == "get":
        return job
    if job["status"] not in SOURCES[command]:
        raise ValueError(f"Cannot {command} a {job['status']} job")
    if patched:
        # Another command may have replaced the request during validation.
        if (job.get("url"), job.get("options")) != patched[:2]:
            raise ValueError("Job changed during retry. Try again.")
        if _scratch_root(patched[2]) != _scratch_root(job.get("options")):
            # Recorded folders are found through the destination. Under another
            # one they could never be resumed or removed, so give them up now.
            record = _abandoned(job)
            if record and discard is not None:
                for key in ("boot", "pid", "start_ticks"):
                    record.pop(key, None)
                discard.append(record)
            job.pop("scratch_identity", None)
        job["options"] = patched[2]
    if command in ("remove", "take"):
        # Refuse before deleting. The caller must receive the whole request.
        # A request that cannot be printed would be deleted and never arrive.
        if command == "take" and len(json.dumps(dict(job, paths=[]), allow_nan=False)) > MAX_TAKEN:
            raise ValueError("Job is too large to edit")
        record = _abandoned(job)
        if record and discard is not None:
            discard.append(record)
        db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
    elif command == "move":
        queue = db.execute(f"SELECT pos,id FROM jobs WHERE {_STATE}='queued' ORDER BY pos").fetchall()
        i = next(i for i, (_, key) in enumerate(queue) if key == job_id)
        if direction in ("up", "down"):
            k = max(0, min(len(queue) - 1, i + (1 if direction == "down" else -1)))
        elif re.fullmatch(r"[0-9]{1,9}", str(direction)) and int(direction) < len(queue):
            k = int(direction)
        else:
            raise ValueError("Choose up, down or an existing queued index")
        # Rotate only queued positions. Running and paused jobs keep their slots.
        start, last = sorted((i, k))
        positions, ids = zip(*queue[start:last + 1])
        ordered = list(ids)
        ordered.insert(k - start, ordered.pop(i - start))
        db.executemany("UPDATE jobs SET pos=? WHERE id=?", zip(positions, ordered))
    else:
        if job["status"] == "running":
            # Stop promptly even if the worker crashed just before this request.
            _signal(job, signal.SIGTERM)
            job.pop("pid", None)
            job.pop("start_ticks", None)
        if command == "retry":
            _require_room(db, 1)
            _reset(job)
        else:
            _status(job, {"pause": "paused", "cancel": "cancelled", "resume": "queued"}[command])
        _save(db, job)
        if command == "cancel":
            _prune(db, discard=discard)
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


def access_error(message):
    """Classify explicit diagnostics only. A bare HTTP failure is ambiguous."""
    access = "unknown"
    # Ignore quoted URLs, path-shaped text and filenames in filesystem errors.
    message = re.sub(r"https?://\S+|\S+\.(?:mp4|webm|mkv|m4a|mp3|wav|srt|vtt)\b", "[file]", message, flags=re.I)
    for label, pattern in (
        ("drm", r"(?<!not )\b(?:drm[- ]protect(?:ed|ion)|protected (?:by|with) drm)\b"),
        ("premium", r"\bpremium(?:[- ]only| subscription| members?| required)\b"),
        ("members", r"\b(?:members?[- ]only|join this channel|channel members|membership required|subscribers?[- ]only)\b"),
        ("private", r"\bprivate (?:video|account|playlist|post)(?=$|[.,:!])|\b(?:video|account|playlist|post) is private\b"),
        ("login", r"\b(?:sign[- ]?in|log[- ]?in|requires authentication|authentication required)\b"),
    ):
        if re.search(pattern, message.strip(), re.I):
            access = label
            break
    return {"access": access, "drm": access == "drm"}


def _desktop_action(job, revealed):
    """Run at most once, only after the completion transaction committed."""
    if job["status"] != "completed" or not job.get("path"):
        return
    action = job["options"].get("completion")
    if action == "notify":
        args = ["notify-send", "Omarchy Downloads", "Download complete"]
    elif action == "folder":
        dest = Path(job["options"].get("dest") or Path.home() / "Downloads").absolute()
        target = Path(job["path"])
        if not target.is_relative_to(dest) or ".." in target.parts or dest in revealed:
            return
        revealed.add(dest)
        # resolve() and is_dir() can block too. Run both off the worker.
        args = [sys.executable, "-I", "-S", __file__, "--reveal", str(dest), str(target)]
    else:
        return
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def _inhibit():
    # The inhibitor and its child exit on pipe EOF, even if the worker crashes.
    return subprocess.Popen(["systemd-inhibit", "--what=sleep", "--mode=block",
                             "--who=Omarchy Downloads", "--why=Active download", "/usr/bin/cat"],
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)


class Stalled(Exception):
    pass


def _writes(pid, processing=False):
    """Observe writes by aria2c/FFmpeg, plus reads during analysis passes."""
    counters = ("write_bytes:", "rchar:") if processing else ("write_bytes:",)
    try:
        children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
        total = 0
        for child in [pid, *children[:16]]:
            for line in Path(f"/proc/{child}/io").read_text().splitlines():
                if line.startswith(counters):
                    total += int(line.split()[1])
        return total
    except (OSError, ValueError, IndexError):
        return None


def _scratch_key(info):
    return [info.st_dev, info.st_ino]


def _scratch_root(options):
    dest = options.get("dest") if isinstance(options, dict) else None
    return Path(dest if isinstance(dest, str) and dest else Path.home() / "Downloads")


def _scratch_path(job, group, identity):
    """Derive names locally. Never treat persisted data as a destination path."""
    if not re.fullmatch(r"[0-9a-f]{32}", job["id"]) or group not in ("native", "aria2"):
        raise ValueError("Invalid transfer id")
    dest = _scratch_root(job["options"])
    name = f".madn-{job['id']}-{group}"
    if isinstance(identity, dict):
        for field in ("suffix", "token"):
            if not isinstance(identity.get(field), str) or not re.fullmatch(r"[0-9a-f]{32}", identity[field]):
                raise ValueError("Invalid transfer folder identity")
        name += "-" + identity["suffix"]
    return dest / name


def _owns_scratch(fd, identity):
    info = os.fstat(fd)
    if info.st_uid != os.geteuid() or info.st_mode & 0o077:
        return False
    if isinstance(identity, list):  # Previously committed device/inode pair.
        return _scratch_key(info) == identity
    if not isinstance(identity, dict) or _scratch_key(info) != identity.get("key"):
        return False
    # An unrelated directory can reuse a recently freed inode.
    try:
        marker = os.stat(".owner-" + identity["token"], dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return (stat.S_ISREG(marker.st_mode) and marker.st_uid == os.geteuid()
            and marker.st_nlink == 1 and marker.st_size == 0 and not marker.st_mode & 0o077)


_DIR_FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


def _check_scratch(path, identity):
    fd = os.open(path, _DIR_FLAGS)
    try:
        if not _owns_scratch(fd, identity):
            raise ValueError("Invalid transfer folder")
    finally:
        os.close(fd)


def _recorded(job, group):
    """A damaged record names no folder."""
    owned = job.get("scratch_identity")
    return owned.get(group) if isinstance(owned, dict) else None


def _prepare_scratch(job, group, made=None):
    identity = _recorded(job, group)
    if identity is not None:
        try:
            path = _scratch_path(job, group, identity)
            _check_scratch(path, identity)
        except (FileNotFoundError, NotADirectoryError, PermissionError, ValueError):
            pass  # Removed, replaced, damaged or partially cleaned. Leave the old name alone.
        else:
            return path, identity

    # An interrupted setup may have created an unrecorded directory. Never
    # enumerate, adopt or remove it. Allocate a new private name for this try.
    identity = {"suffix": uuid.uuid4().hex, "token": uuid.uuid4().hex}
    path = _scratch_path(job, group, identity)
    if made is not None:
        made.append((path, identity))  # Before it exists, so a stop cannot lose the name.
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        fd = os.open(path, _DIR_FLAGS)
        try:
            identity["key"] = _scratch_key(os.fstat(fd))
            marker = os.open(".owner-" + identity["token"], os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                             0o600, dir_fd=fd)
            os.close(marker)
            if not _owns_scratch(fd, identity):
                raise ValueError("Invalid transfer folder")
        finally:
            os.close(fd)
    except BaseException:
        # Nobody has recorded this name yet. Take back what this call just made.
        _drop_unused_scratch(path, identity)
        raise
    return path, identity


def _drop_unused_scratch(path, identity):
    """Remove a folder this process created and no downloader has used: the marker, then the empty folder."""
    try:
        fd = os.open(path, _DIR_FLAGS)
    except OSError:
        return
    try:
        if _scratch_key(os.fstat(fd)) == identity.get("key", _scratch_key(path.lstat())):
            try:
                os.unlink(".owner-" + identity["token"], dir_fd=fd)
            except FileNotFoundError:
                pass
            path.rmdir()  # Refuses a folder that holds anything else.
    except OSError:
        pass
    finally:
        os.close(fd)


def _remove_empty_scratch(path, fd, identity):
    if not _owns_scratch(fd, identity) or _scratch_key(path.lstat()) != _scratch_key(os.fstat(fd)):
        return
    if isinstance(identity, dict):
        marker = ".owner-" + identity["token"]
        with os.scandir(fd) as entries:
            if any(entry.name != marker for entry in entries):
                return
        os.unlink(marker, dir_fd=fd)
    path.rmdir()


def _clear_abandoned(job, group):
    """Only remove temporary data from this job's previously created folder."""
    if job.get("status") != "completed" or not job.get("path"):
        return
    _clear_scratch(job, group)


def _clear_scratch(job, group):
    if not re.fullmatch(r"[0-9a-f]{32}", job["id"]) or group not in ("aria2", "native"):
        return
    expected = _recorded(job, group)
    if not expected:
        return
    try:
        previous = _scratch_path(job, group, expected)
        rootfd = os.open(previous, _DIR_FLAGS)
    except (OSError, ValueError):
        return
    try:
        root = os.fstat(rootfd)
        if (not _owns_scratch(rootfd, expected) or job.get("path")
                and Path(job["path"]).resolve().is_relative_to(previous.resolve())):
            return
        for _, dirs, files, fd in os.fwalk(".", topdown=False, dir_fd=rootfd, follow_symlinks=False):
            for name in files:
                info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                if (info.st_dev == root.st_dev and info.st_uid == root.st_uid and stat.S_ISREG(info.st_mode)
                        and re.search(r"\.(?:part(?:-Frag\d+)?|aria2|ytdl|f[\w.-]+\."
                                      r"(?:mp4|m4[av]|webm|mkv|mka|mov|ts|opus|ogg|aac|mp3|flac|wav))$", name, re.I)):
                    os.unlink(name, dir_fd=fd)
            for name in dirs:
                try:
                    os.rmdir(name, dir_fd=fd)
                except OSError:
                    pass
        _remove_empty_scratch(previous, rootfd, expected)
    except (OSError, RuntimeError):
        pass
    finally:
        os.close(rootfd)


def _launch():
    """Prepare on the downloader side of the session boundary, then retain this PID."""
    sys.path.insert(0, str(Path(__file__).parent))
    from download import build_args
    from engine import resolve

    job = json.load(sys.stdin)
    # The downloader must never inherit the private request as stdin.
    with open(os.devnull, "rb") as empty:
        os.dup2(empty.fileno(), 0)
    options = job["options"]
    recoverable = job["recoverable"]
    if recoverable and job.get("recovery"):
        options = dict(options, speed=job["recovery"], fragments=1, connections=2, retries=3)
    args = build_args(job["url"], options)
    sleep_max = int(args[args.index("--max-sleep-interval") + 1]) if "--max-sleep-interval" in args else 0
    external = "http,https:aria2c" in args
    scratch = identity = None
    made = []
    try:
        if job.get("scratch", recoverable):
            # Never append a native stream to sparse out-of-order aria2 ranges.
            group = "aria2" if external else "native"
            # A stop during setup takes back a folder that no record names yet.
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
            try:
                scratch, identity = _prepare_scratch(job, group, made)
                args[-2:-2] = ["--paths", "temp:" + str(scratch)]
            except (OSError, ValueError):
                # Some filesystems cannot keep a folder private. Only recovery needs
                # one. An ordinary download then writes beside its target as before.
                if recoverable:
                    raise
                scratch = identity = None
        mode = options.get("mode", "video")
        args[-2:-2] = REPORT
        if mode in ("subtitles", "transcript"):
            args[-2:-2] = ["--print", "after_video:MADN_SUBS:%(requested_subtitles.:.filepath)j"]
        if mode == "thumbnail":
            args[-2:-2] = ["--print", "before_dl:MADN_THUMB:%(thumbnails.:.filepath)j"]
        if mode == "metadata":
            args[-2:-2] = ["--print", "before_dl:MADN_PATH:%(infojson_filename)j"]
        # The first record is always written by this launcher before exec. No
        # subsequent line from the downloader can change scratch ownership.
        state = {"external": external, "sleep": sleep_max,
                 "aria2": bool(recoverable and shutil.which("aria2c")),
                 "identity": identity}
        print("MADN_SETUP:" + json.dumps(state), flush=True)
        if "ack_fd" in job:
            # The worker owns the only writer. A crash, cancelled launch or failed
            # commit cannot authorize a downloader to use an unrecorded directory.
            with os.fdopen(job["ack_fd"], "rb", buffering=0) as ack:
                if not select.select([ack], [], [], 30)[0] or ack.read(1) != b"1":
                    raise ValueError("Transfer setup was not committed. Retry to continue.")
        exe = resolve(options.get("engine", "system"))
        if scratch:
            _check_scratch(scratch, identity)
    except BaseException:
        # Nothing has been downloaded. An empty folder made by this launch is of
        # no use to a retry, whether or not the worker recorded its name.
        for path, created in made:
            _drop_unused_scratch(path, created)
        raise
    os.execv(exe, [exe, *args])


def _helper(action, request, output, *, pass_fds=()):
    # Seekable anonymous input avoids filling a pipe or exposing credentials
    # through command-line arguments. Use the installed Python interpreter.
    with os.fdopen(os.memfd_create("madn-job"), "w+b") as payload:
        payload.write(json.dumps(request).encode("ascii"))
        payload.seek(0)
        return subprocess.Popen([sys.executable, "-I", "-S", __file__, action],
                                stdin=payload, stdout=output, stderr=subprocess.STDOUT, pass_fds=pass_fds,
                                start_new_session=True)


def _cleanup():
    # Best effort only. Never make the worker wait for a directory walk.
    signal.alarm(15)
    job = json.load(sys.stdin)
    group = job["group"]
    if not re.fullmatch(r"[0-9a-f]{32}", job["id"]) or group not in ("native", "aria2"):
        return
    identity = job["scratch_identity"][group]
    scratch = _scratch_path(job, group, identity)
    try:
        fd = os.open(scratch, _DIR_FLAGS)
        try:
            if _owns_scratch(fd, identity):
                # An organized or playlist output leaves its empty subfolders behind.
                for _, dirs, _, sub in os.fwalk(".", topdown=False, dir_fd=fd, follow_symlinks=False):
                    for name in dirs:
                        try:
                            os.rmdir(name, dir_fd=sub)
                        except OSError:
                            pass
            _remove_empty_scratch(scratch, fd, identity)
        finally:
            os.close(fd)
    except OSError:
        pass
    # The other downloader's folder holds only what an earlier attempt gave up:
    # after a recovery switch, or a retry whose new options changed the downloader.
    _clear_abandoned(job, "native" if group == "aria2" else "aria2")


def _alive(job):
    pid = job.get("pid")
    return (job.get("boot") == BOOT and type(pid) is int and pid > 1 and bool(job.get("start_ticks"))
            and _identity(pid) == job["start_ticks"])


def _discard():
    """Remove partial data of jobs deleted from the queue. Runs detached, after the commit."""
    # Best effort only. No queue command waits for a signal or a directory walk.
    signal.alarm(30)
    records = [job for job in json.load(sys.stdin) if isinstance(job, dict)]
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and any(_alive(job) for job in records):
        time.sleep(.05)
    for job in records:
        _signal(job, signal.SIGKILL)  # No worker was left to stop this group.
    # A worker kills a paused or cleared job's group within a second.
    time.sleep(1)
    for job in records:
        for group in ("native", "aria2"):
            try:
                _clear_scratch(job, group)
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
                pass


class Download:
    def __init__(self, job):
        options = job["options"]
        # Partial media stays in a private folder of this job, so leaving the
        # queue can remove it. A live recording keeps its partial file in view.
        self.scratch = (options.get("mode", "video") in ("audio", "video", "video-only")
                        and not any(options.get(k) for k in ("live", "live_from_start", "wait_for_video")))
        self.recoverable = bool(self.scratch and options.get("auto_recover") and
                                not any(options.get(k) for k in ("playlist", "duration", "section")))
        self.setup = False
        self.external = self.aria2 = False
        self.sleep_max = min(86400, _number(options.get("sleep_max") or options.get("sleep")))
        self.mode = options.get("mode", "video")
        # Timing starts when the worker claims a due job, never while queued.
        self.waiting = bool(options.get("live") or options.get("wait_for_video"))
        self.start_limit = (LONG_IDLE_SECONDS if self.waiting or options.get("playlist") else IDLE_SECONDS)
        if self.waiting:
            self.start_limit = max(self.start_limit, _number(options.get("wait_for_video")) + IDLE_SECONDS)
        self.start_limit += self.sleep_max
        self.launched = self.last_change = self.sampled = time.monotonic()
        self.deadline = self.launched + self.start_limit + MAX_RUN_SECONDS + _number(options.get("duration"))
        self.writes = None
        self.protocol = ""
        self.inhibitor = None
        self.paths = []
        self.buffer = b""
        self.error = ""
        self.cleaning = False
        self.finishing = False
        self.stopping = None
        self.job = job
        job.update(status="running", phase="starting", started=time.time(), title="", paths=[], path="")
        request = {key: job[key] for key in ("id", "url", "options", "scratch_identity", "recovery") if key in job}
        request.update(recoverable=self.recoverable, scratch=self.scratch)
        self.ack_fd = None
        if self.scratch:
            reader, writer = os.pipe()
            try:
                request["ack_fd"] = reader
                self.proc = _helper("--launch", request, subprocess.PIPE, pass_fds=(reader,))
                self.ack_fd = writer
            except BaseException:
                os.close(writer)
                raise
            finally:
                os.close(reader)
        else:
            self.proc = _helper("--launch", request, subprocess.PIPE)
        job.update(boot=BOOT, pid=self.proc.pid, start_ticks=_identity(self.proc.pid))
        os.set_blocking(self.proc.stdout.fileno(), False)
        if options.get("inhibit_sleep"):
            try:
                self.inhibitor = _inhibit()
            except OSError:
                job["message"] = "Sleep inhibition unavailable"

    def acknowledge_setup(self):
        if self.ack_fd is not None:
            try:
                os.write(self.ack_fd, b"1")
            except BrokenPipeError:
                pass  # The launcher has already exited. tick() handles its status.
            finally:
                os.close(self.ack_fd)
                self.ack_fd = None

    def release(self):
        if self.ack_fd is not None:
            os.close(self.ack_fd)
            self.ack_fd = None
        if self.inhibitor:
            self.inhibitor.stdin.close()
            try:
                self.inhibitor.wait(timeout=.3)
            except subprocess.TimeoutExpired:
                self.inhibitor.terminate()
            self.inhibitor = None

    def _start_cleanup(self):
        job = self.job
        request = dict(id=job["id"], path=job["path"], recovery=job.get("recovery"),
                       status="completed", group="aria2" if self.external else "native",
                       options={"dest": job["options"].get("dest")},
                       scratch_identity=job["scratch_identity"])
        self.proc = _helper("--cleanup", request, subprocess.PIPE)
        self.cleaning = True
        self.deadline = min(self.deadline, time.monotonic() + 15)
        job.update(phase="processing", speed="", speed_bps=0, eta="",
                   pid=self.proc.pid, start_ticks=_identity(self.proc.pid))

    def tidy(self):
        """After a stop that left the row out of the queue: drop this attempt's folder if it holds nothing."""
        job = self.job
        group = "aria2" if self.external else "native"
        if not self.setup or not _recorded(job, group):
            return
        request = dict(id=job["id"], path="", status="stopped", group=group,
                       options={"dest": job["options"].get("dest")},
                       scratch_identity=job["scratch_identity"])
        try:
            _helper("--cleanup", request, subprocess.DEVNULL)
        except OSError:
            pass

    def watchdog(self):
        job = self.job
        phase = job["phase"]
        now = time.monotonic()
        # No stream of duplicate progress messages or incidental I/O can keep
        # an attempt running forever. Scheduled recordings get their full window.
        if now >= self.deadline:
            raise ValueError("Download exceeded the maximum runtime. Retry to continue.")
        if phase == "starting" and self.waiting and now >= self.launched + self.start_limit:
            raise ValueError("Recording did not start within its waiting period")
        if now - self.sampled >= 2:
            self.sampled = now
            writes = _writes(self.proc.pid, phase == "processing")
            if writes is not None and self.writes is not None and writes > self.writes:
                self.last_change = now
            self.writes = writes
        recover = self.recoverable and phase == "downloading"
        # yt-dlp can sleep before each stream in a video plus audio pair.
        if phase == "starting":
            limit = self.start_limit
        elif phase == "processing":
            limit = LONG_IDLE_SECONDS
        else:
            limit = (STALL_SECONDS if recover else IDLE_SECONDS) + self.sleep_max
        if now - self.last_change < limit:
            return
        if self.error and access_error(self.error)["access"] != "unknown":
            raise ValueError(self.error)
        if not recover:
            raise ValueError(f"Job stalled while {phase}. Retry to continue.")
        if job.get("recovery"):
            raise ValueError("Transfer stalled after recovery. Check the connection and retry.")
        self.switch()

    def switch(self):
        job = self.job
        alternate = (not self.external and self.protocol in ("http", "https") and self.aria2
                     and not any(job["options"].get(k) for k in ("browser", "cookies_file",
                                                                  "chunk_size", "throttled_rate")))
        raise Stalled("auto" if alternate else "recovery")

    def _line(self, line):
        job = self.job
        key, _, raw = line.partition(":")
        if key == "MADN_SETUP" and not self.setup:
            info = json.loads(raw)
            self.setup = True
            self.aria2 = info["aria2"]
            self.external = info["external"]
            self.sleep_max = info["sleep"]
            if self.scratch and info["identity"]:
                group = "aria2" if self.external else "native"
                if not isinstance(job.get("scratch_identity"), dict):
                    job["scratch_identity"] = {}  # A damaged record names no folder.
                job["scratch_identity"][group] = info["identity"]
            else:
                self.scratch = False  # No private folder could be made here.
            self.last_change = time.monotonic()
            return
        if key == "ERROR" or line.startswith("yt-dlp: error:"):
            self.error = re.sub(r'https?://\S+', '[URL]', raw.strip())[:500]
        if not key.startswith("MADN_"):
            return
        if key == "MADN_PROCESSING":
            if job["phase"] != "processing":
                self.last_change = time.monotonic()
                self.writes = None
            job.update(phase="processing", speed="", speed_bps=0, eta="")
            return
        try:
            value = json.loads(raw)
        except ValueError:
            return
        if key == "MADN_PROGRESS" and isinstance(value, list) and len(value) >= 3:
            pct, speed, eta, size, bps = (value + [0, 0])[:5]
            match = re.search(r"[0-9]+(?:\.[0-9]+)?", str(pct))
            if job["phase"] != "downloading" or _number(size) != job.get("bytes"):
                self.last_change = time.monotonic()
            job.update(phase="downloading", speed=str(speed or "").strip(), eta=str(eta or "").strip(),
                       progress=min(100, float(match[0])) if match else 0,
                       bytes=_number(size), speed_bps=_number(bps))
        elif key == "MADN_TITLE" and isinstance(value, str):
            if job["phase"] != "downloading" or value != job.get("title"):
                self.last_change = time.monotonic()
                self.writes = None
            job.update(title=value, phase="downloading")
        elif key == "MADN_PROTOCOL" and isinstance(value, str):
            self.protocol = value
        elif key == "MADN_ITEM" and isinstance(value, list) and len(value) == 2:
            if _number(value[0]) != job.get("item"):
                self.last_change = time.monotonic()
            job.update(item=_number(value[0]), count=_number(value[1]))
        elif key == "MADN_PATH" and isinstance(value, str):
            self._record_paths([value], job["paths"])
        elif key in ("MADN_SUBS", "MADN_THUMB") and isinstance(value, list):
            self._record_paths(value, self.paths)
            if self.paths:
                job["paths"] = self.paths.copy()

    def _record_paths(self, values, retained):
        # Preserve the last actual file for Open even after the history cap.
        for path in values:
            if not isinstance(path, str) or not path or "\0" in path or len(path.encode("utf-8", "surrogatepass")) >= 4096:
                continue
            self.job["path"] = path
            if len(retained) < MAX_PATHS:
                retained.append(path)

    def signal_group(self, sig):
        # The worker alone owns this unreaped start_new_session child, so the
        # group ID cannot be reused. Stored jobs still need _signal's identity
        # checks. A transient /proc failure must not disable this watchdog.
        if self.proc.returncode is None:
            try:
                os.killpg(self.proc.pid, sig)
            except ProcessLookupError:
                pass

    def _start_completion(self):
        # A converter may block even opening a regular file on a remote mount.
        # Never call into its filesystem or wait for it on the worker thread.
        job = self.job
        self.finishing = True
        self.buffer = bytearray()
        self.deadline = min(self.deadline, time.monotonic() + TRANSCRIPT_SECONDS)
        request = {"mode": self.mode, "dest": job["options"].get("dest"), "started": job["started"],
                   "paths": self.paths if self.mode == "transcript" else [job["path"]]}
        # Avoid blocking on a full stdin pipe if the child never starts reading.
        with os.fdopen(os.memfd_create("madn-completion"), "w+b") as payload:
            payload.write(json.dumps(request, ensure_ascii=False).encode("utf8", "backslashreplace"))
            payload.seek(0)
            self.proc = subprocess.Popen(
                [sys.executable, "-I", "-S", str(CAPTIONS_SCRIPT), "--finish-job"],
                stdin=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=True)
        os.set_blocking(self.proc.stdout.fileno(), False)
        job.update(phase="processing", speed="", speed_bps=0, eta="",
                   pid=self.proc.pid, start_ticks=_identity(self.proc.pid))

    def _poll_completion(self, code):
        if time.monotonic() >= self.deadline:
            label = "Transcript conversion" if self.mode == "transcript" else "Output verification"
            raise ValueError(f"{label} timed out. Retry to continue.")
        chunk = self.proc.stdout.read(65537 - len(self.buffer))
        if chunk:
            self.buffer.extend(chunk)
            if len(self.buffer) > 65536:
                raise ValueError("Oversized completion response")
        if code is None:
            return False
        if chunk:
            return False  # Drain until EOF across ticks, even after exit.
        self.proc.stdout.close()
        if code:
            raise ValueError(f"File processing exited with status {code}")
        try:
            result = json.loads(self.buffer)
        except (ValueError, RecursionError):
            raise ValueError("Invalid completion response") from None
        if not isinstance(result, dict) or set(result) - {"error", "indices", "message"}:
            raise ValueError("Invalid completion response")
        if isinstance(result.get("error"), str) and result["error"]:
            raise ValueError(result["error"][:1024])
        indices = result.get("indices")
        message = result.get("message", "")
        count = len(self.paths) if self.mode == "transcript" else 1
        if (not isinstance(indices, list) or not 0 < len(indices) <= count
                or any(type(i) is not int or not 0 <= i < count for i in indices)
                or len(set(indices)) != len(indices) or not isinstance(message, str)):
            raise ValueError("Invalid completion response")
        if self.mode == "transcript":
            outputs = [str(Path(self.paths[i]).with_suffix(".txt")) for i in indices]
            self.job.update(path=outputs[-1], paths=outputs, message=message[:1024])
        return self._complete()

    def tick(self, cancelled):
        job = self.job
        if self.inhibitor and self.inhibitor.poll() is not None:
            job["message"] = "Sleep inhibition unavailable"
            self.inhibitor.stdin.close()
            self.inhibitor = None
        if cancelled:
            if self.stopping is None:
                self.signal_group(signal.SIGTERM)
                self.stopping = time.monotonic()
            # Keep the leader unreaped while signalling its group to avoid PID reuse.
            if time.monotonic() - self.stopping < .75:
                return False
            _stop(self)
            return True
        # Read after checking for exit, so a final path written just before
        # exit is still consumed if it arrived between two ticks.
        if self.proc.returncode is None and os.waitid(
                os.P_PID, self.proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            # The zombie still owns its PID, so any surviving helpers are ours.
            self.signal_group(signal.SIGKILL)
            self.proc.wait()
        code = self.proc.returncode
        if self.cleaning:
            if code is None and time.monotonic() < self.deadline:
                return False
            _stop(self)
            if code != 0:
                job["message"] = "Download complete. Check the destination for leftover partial files."
            return self._complete()
        if self.finishing:
            return self._poll_completion(code)
        for _ in range(16):
            data = self.proc.stdout.read(65536)
            if not data:
                break
            lines = (self.buffer + data).split(b"\n")
            self.buffer = lines.pop()[-65536:]
            for line in lines:
                self._line(line.decode("utf-8", "replace").strip())
        else:
            # Busy stdout must not starve the watchdog. An exited process can
            # have more than one tick of buffered output to drain.
            if code is not None:
                if time.monotonic() >= self.deadline:
                    self.proc.stdout.close()
                    raise ValueError("Download output exceeded the maximum runtime")
                return False
        if code is None:
            self.watchdog()
            return False
        self.proc.stdout.close()
        if self.buffer:
            self._line(self.buffer.decode("utf-8", "replace").strip())
        # yt-dlp uses exit 101 when --max-downloads deliberately stops a playlist.
        reached_limit = code == 101 and job["options"].get("max_downloads") and job["path"]
        if code and not reached_limit:
            if (self.recoverable and not job.get("recovery") and job["phase"] == "downloading"
                    and access_error(self.error)["access"] == "unknown"
                    and re.search(r"read timed out|read timeout|connection reset by peer", self.error, re.I)):
                self.switch()
            raise ValueError(self.error or f"yt-dlp exited with status {code}")
        if job["options"].get("archive") and not job["path"] and not job["title"]:
            job["message"] = "No new items (archived or filtered)"
        elif self.mode in ("transcript", "subtitles", "thumbnail", "metadata"):
            self._start_completion()
            return False
        if self.scratch and self.setup:
            try:
                self._start_cleanup()
                return False
            except OSError:
                job["message"] = "Download complete. Could not start partial file cleanup."
        return self._complete()

    def _complete(self):
        job = self.job
        _status(job, "completed")
        if job.get("recovery") and job["message"].startswith("Stalled transfer."):
            job["message"] = "Transfer recovered."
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
        child.signal_group(signal.SIGKILL)
        try:
            child.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            # A kernel I/O wait may delay SIGKILL. Keep other slots moving.
            pass
    child.proc.stdout.close()


def _withdraw(children):
    """Let launchers of a start that was not saved take back their folders. Never waits long."""
    for child in children:
        child.signal_group(signal.SIGTERM)
    deadline = time.monotonic() + .5
    for child in children:
        # Keep the leader unreaped, so _stop can still signal its group.
        while child.proc.returncode is None and time.monotonic() < deadline and not os.waitid(
                os.P_PID, child.proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            time.sleep(.01)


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
    revealed = set()
    last_flush, delay = 0, .1
    try:
        while True:
            started = {}
            try:
                # Poll downloader and completion children without holding a write lock.
                transitioned = set()
                running = {key for key, in db.execute(f"SELECT id FROM jobs WHERE {_STATE}='running'")}
                for key, child in list(active.items()):
                    job = child.job
                    cancelled = key not in running
                    try:
                        previous = child.proc
                        prepared = child.setup
                        done = child.tick(cancelled)
                        if child.proc is not previous or child.setup != prepared:
                            transitioned.add(key)
                    except Stalled as stalled:
                        _stop(child)
                        _status(job, "queued")
                        job.update(recovery=str(stalled), progress=0, bytes=0,
                                   recovery_at=time.time() + BACKOFF_SECONDS,
                                   message="Stalled transfer. Retrying with alternate settings.")
                        done = True
                    except Exception as exc:
                        _stop(child)
                        _status(job, "failed")
                        job["error"] = str(exc)
                        job.update(access_error(job["error"]))
                        done = True
                    if done:
                        child.release()
                        del active[key]
                        job.pop("pid", None)
                        job.pop("start_ticks", None)
                        if not cancelled:
                            finished[key] = job
                        state = job["status"]
                        if cancelled:
                            state, = db.execute(f"SELECT {_STATE} FROM jobs WHERE id=?", (key,)).fetchone() or ("",)
                        if state in ("failed", "cancelled", ""):
                            child.tidy()

                committed = []
                acknowledge = []
                pruned = []
                flush = time.monotonic() - last_flush >= .5
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    # Snapshot only identifiers before changing statuses. Read payloads
                    # one at a time and stop scheduling once both pools are full.
                    rows = db.execute(f"SELECT id,NULL FROM jobs WHERE {_STATE}='running'").fetchall()
                    rows.extend(db.execute(f"SELECT id,coalesce({_LIVE},0) FROM jobs INDEXED BY queued_slots "
                                           f"WHERE {_STATE}='queued' ORDER BY pos"))
                    limit = _concurrency(db)
                    failed = False
                    for key, live in rows:
                        if live is None:
                            if key in finished:
                                _save(db, finished[key])
                                committed.append(finished[key])
                            elif key in active:
                                child = active[key]
                                if child.ack_fd is not None and child.setup and child.stopping is None:
                                    # Keep waiting across SQLite rollback, even if this
                                    # tick did not receive a new setup record.
                                    _save(db, child.job)
                                    acknowledge.append(child)
                                elif key in transitioned or (flush and child.job != _get(db, key)):
                                    _save(db, child.job)
                            else:
                                job = _get(db, key)
                                failed = True
                                _recover(job)
                                _status(job, "failed")
                                job["error"] = "Worker interrupted. Retry to continue."
                                job.pop("pid", None)
                                job.pop("start_ticks", None)
                                _save(db, job)
                            continue
                        if key in active or len(active) + len(started) >= limit + 4:
                            continue
                        used = sum(bool(c.job["options"].get("live")) == live
                                   for c in (*active.values(), *started.values()))
                        if used >= (4 if live else limit):
                            continue
                        job = _get(db, key)
                        if job.get("recovery_at", 0) > time.time():
                            continue
                        try:
                            started[key] = Download(job)
                        except Exception as exc:
                            _status(job, "failed")
                            job["error"] = str(exc)
                            failed = True
                        _save(db, job)
                    if finished or failed:
                        _prune(db, discard=pruned)
                if pruned:
                    # Only after the deletion committed, as in dispatch.
                    try:
                        _helper("--discard", pruned, subprocess.DEVNULL)
                    except OSError:
                        pass
                for child in acknowledge:
                    child.acknowledge_setup()
                active.update(started)
                finished.clear()
                for result in committed:
                    try:
                        _desktop_action(result, revealed)
                    except (OSError, ValueError, RuntimeError):
                        pass  # A missing desktop service must not undo a completed job.
                if flush:
                    last_flush = time.monotonic()
                delay = .1
                if not active:
                    # Serialize the last check and handoff with concurrent add.
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        if not _has_work(db):
                            fcntl.flock(lock, fcntl.LOCK_UN)
                            return {"started": True}
            except sqlite3.OperationalError:
                # Retry full or busy state storage without killing committed transfers.
                unsaved = [child for child in started.values() if child.job["id"] not in active]
                _withdraw(unsaved)
                for child in unsaved:
                    _stop(child)
                    child.release()
                delay = min(2, delay * 2)
            time.sleep(delay)
    finally:
        # A start that was never saved has no row for the next worker to stop it by.
        unsaved = [child for key, child in started.items() if key not in active]
        _withdraw(unsaved)
        for child in (*unsaved, *active.values()):
            _stop(child)
            child.release()


def dispatch(command, **kwargs):
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    root = Path(state) / "madn.ytdlp"
    from local_state import private_file
    with closing(_connect(root)) as db, private_file(root / "worker.lock", create=True) as lock:
        if command == "worker":
            return _worker(db, lock)
        discard = []
        if command in ("clear-queue", "take", "remove", "clear", "cancel", "retry"):
            kwargs["discard"] = discard
        with db:
            # Producers begin their own transaction after validating the
            # whole request. Capacity checks and inserts stay atomic.
            if command not in ("add", "add_batch") and not (
                    command == "retry" and kwargs.get("options") is not None):
                db.execute("BEGIN IMMEDIATE")
            result = _command(db, command, **kwargs)
            # Also recover interrupted queues after logout/crash on the next poll.
            if _has_work(db) and _claim(lock):
                fcntl.flock(lock, fcntl.LOCK_UN)
                subprocess.Popen([sys.executable, str(Path(__file__).with_name("main.py")), "worker"],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
        if discard:
            # Only after the deletion committed. A rolled back request keeps its partial files.
            try:
                _helper("--discard", discard, subprocess.DEVNULL)
            except OSError:
                pass
        return result


if __name__ == "__main__" and sys.argv[1:] == ["--launch"]:
    try:
        _launch()
    except Exception as error:
        print("ERROR: " + str(error).replace("\n", " ")[:500], flush=True)
        sys.exit(1)
elif __name__ == "__main__" and sys.argv[1:] == ["--cleanup"]:
    _cleanup()
elif __name__ == "__main__" and sys.argv[1:] == ["--discard"]:
    _discard()
elif __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--reveal":
    signal.alarm(15)
    destination = Path(sys.argv[2]).resolve(strict=True)
    folder = Path(sys.argv[3]).resolve(strict=True).parent
    if folder.is_relative_to(destination) and folder.is_dir():
        signal.alarm(0)  # Do not pass the lookup timer to the file manager.
        os.execlp("xdg-open", "xdg-open", str(folder))
