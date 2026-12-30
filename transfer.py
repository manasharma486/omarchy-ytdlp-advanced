"""Spotify Import: a playlist's exported track list in, reviewed YouTube Music links out.

One JSON request on standard input, NDJSON events on standard output. This tool reads
track titles, artists, durations and Spotify IDs from a local CSV or JSON file, searches
song metadata on YouTube Music when a request allows it and writes link lists. It never
contacts Spotify, asks for no sign-in, never retrieves recordings and never hands
anything to the download queue. The "exports" action only lists playlist CSV files at the
top level of the download folder and of the extra folders a request names.
"""
import csv
import errno
import hashlib
import heapq
import io
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import stat
import sys
import tempfile
import threading
import time

import spotify
import ytmusic

LIMIT = 2 * 1024 * 1024
SESSION_LIMIT = 64 * 1024 * 1024
STATUS_LIMIT = 200
PANEL_LIMIT = 512 * 1024
EXPORT_PREFIX = 64 * 1024  # bytes read to recognise a playlist export by its header
EXPORT_SCAN = 50           # most recently modified CSV files examined
EXPORT_LIMIT = 5           # exports returned
EXPORT_BYTES = 4 * spotify.MAX_FILE  # read in full per folder, over all recognised files
EXPORT_FOLDERS = 4         # extra folders one listing may name
VERSION = 1
SAVE_EVERY = 20       # results
SAVE_SECONDS = 3.0
SEARCH = None         # tests and helper scripts may set search(query) -> raw song dicts
TRACK_FIELDS = ("title", "artists", "duration_ms", "spotify_id")
CANDIDATE_FIELDS = ("video_id", "title", "artists", "duration_s", "score", "url")
STATUSES = ("matched", "uncertain", "missing", "error")
COLUMNS = ("position", "title", "artists", "duration", "spotify_link", "status", "confidence",
           "match_title", "match_artists", "match_link")
SESSION_ID = re.compile(r"[0-9a-f]{16}")
VIDEO_ID = re.compile(r"[0-9A-Za-z_-]{11}")
CONTROL = re.compile(r"[\x00-\x1f\x7f\ud800-\udfff]")  # and lone surrogates: not encodable as UTF-8
USER_DIR = re.compile(r'XDG_DOWNLOAD_DIR\s*=\s*"(.*)"')
LINK_SOURCE = ("Spotify links are not read: nothing here contacts Spotify. Export the playlist as a CSV file, "
               "for example with Exportify (https://exportify.app/), and import that file.")
ERRORS = (ValueError, TypeError, AttributeError, KeyError, IndexError, OSError, ImportError,
          sqlite3.Error, RecursionError)


class Cancelled(Exception):
    def __init__(self, **details):
        super().__init__("cancelled")
        self.details = details


# ---- state ---------------------------------------------------------------------------

def state_dir():
    base = os.environ.get("XDG_STATE_HOME", "")
    root = Path(base) if os.path.isabs(base) else Path.home() / ".local" / "state"
    path = root / "madn.ytdlp" / "transfer"
    for folder in (path, path / "matches"):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
    return path


def text(value, limit=512):
    return CONTROL.sub(" ", value if isinstance(value, str) else "").strip()[:limit]


def number(value, cast=int):
    try:
        found = cast(value)
        return found if found > 0 else cast(0)  # not a number (NaN) is 0 as well
    except (TypeError, ValueError, OverflowError):
        return cast(0)


def clean_track(track):
    """Keep the four Track fields and nothing else, whatever the input carried."""
    artists = track.get("artists")
    return {"title": text(track.get("title")),
            "artists": [name for name in map(text, artists if isinstance(artists, list) else []) if name][:32],
            "duration_ms": number(track.get("duration_ms")),
            "spotify_id": text(track.get("spotify_id"), 64)}


def clean_candidate(item):
    video = text(item.get("video_id"), 32)
    artists = item.get("artists")
    return {"video_id": video, "title": text(item.get("title")),
            "artists": [name for name in map(text, artists if isinstance(artists, list) else []) if name][:32],
            "duration_s": number(item.get("duration_s")),
            "score": round(min(number(item.get("score"), float), 1.0), 4),
            "url": match_link(video)}


def clean_match(match, key):
    if not isinstance(match, dict):
        return None
    candidates = [clean_candidate(item) for item in (match.get("candidates") or [])[:3] if isinstance(item, dict)]
    candidates = [item for item in candidates if item["url"]]
    status = match.get("status") if match.get("status") in STATUSES else "missing"
    selected = match.get("selected")
    if isinstance(selected, bool) or not isinstance(selected, int) or not 0 <= selected < len(candidates):
        selected = None
    result = {"key": key, "status": status, "confidence": round(min(number(match.get("confidence"), float), 1.0), 4),
              "candidates": candidates, "selected": selected, "corrected": match.get("corrected") is True}
    if status == "error":
        result["error"] = text(match.get("error"), 400)
    return result


def match_link(video_id):
    return f"https://music.youtube.com/watch?v={video_id}" if VIDEO_ID.fullmatch(video_id or "") else ""


def session_path(session_id):
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        raise ValueError("Unknown session. Import the playlist again.")
    return state_dir() / f"{session_id}.json"


def read_session(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with open(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > SESSION_LIMIT:
            raise ValueError("Saved playlist is not readable. Import it again.")
        raw = source.read(SESSION_LIMIT + 1)
        if len(raw) > SESSION_LIMIT:
            raise ValueError("Saved playlist exceeds 64 MiB")
        data = json.loads(raw)
        del raw
    if (not isinstance(data, dict) or not isinstance(data.get("rows"), list)
            or len(data["rows"]) > spotify.MAX_TRACKS):
        raise ValueError("Saved playlist is not readable. Import it again.")
    rows = []
    for row in data["rows"]:
        track = clean_track(row["track"])
        rows.append({"track": track, "match": clean_match(row.get("match"), ytmusic.key(track))})
    source = data.get("source") if isinstance(data.get("source"), dict) else {}
    return {"version": VERSION, "id": path.stem, "name": text(data.get("name"), 200),
            "source": {"kind": text(source.get("kind"), 16), "value": text(source.get("value"), 4096)},
            "updated": number(data.get("updated")), "rows": rows}


def load(request):
    session = read_session(session_path(request["session"]))
    if session is None:
        raise ValueError("Unknown session. Import the playlist again.")
    return session


def save(session):
    session["updated"] = int(time.time())
    folder = state_dir()
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".session-", suffix=".tmp")  # 0600
    try:
        with open(fd, "wb") as target:
            remaining = SESSION_LIMIT
            encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            for part in encoder.iterencode(session):
                chunk = part.encode("utf-8")
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError("Playlist exceeds 64 MiB. Split it into smaller lists.")
                target.write(chunk)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temp, folder / f"{session['id']}.json")
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def counts(rows):
    tally = {"matched": 0, "uncertain": 0, "missing": 0, "errors": 0}
    for row in rows:
        if row["match"]:
            tally["errors" if row["match"]["status"] == "error" else row["match"]["status"]] += 1
    return tally


def chosen(match):
    """The candidate the user (or a confident automatic match) selected, else None."""
    if match and match["selected"] is not None and match["status"] in ("matched", "uncertain"):
        return match["candidates"][match["selected"]]
    return None


def matcher():
    return ytmusic.Matcher(state_dir() / "matches", search=SEARCH)


def choose(current, key, candidate):
    """The row's match with the user's candidate selected; other candidates stay listed."""
    candidates = list(current["candidates"]) if current else []
    videos = [item["video_id"] for item in candidates]
    if candidate["video_id"] in videos:
        selected = videos.index(candidate["video_id"])
    else:
        candidates, selected = ([candidate] + candidates)[:3], 0
    return {"key": key, "status": "matched", "confidence": candidates[selected]["score"],
            "candidates": candidates, "selected": selected, "corrected": True}


def unselect(match):
    """Back to review: candidates stay listed, nothing is selected or exported."""
    candidates = match["candidates"]
    return {"key": match["key"], "status": "uncertain" if candidates else "missing",
            "confidence": candidates[0]["score"] if candidates else 0.0,
            "candidates": candidates, "selected": None, "corrected": False}


def correct(rows):
    """Bring rows in line with the stored corrections, which win over carried-over and cached
    matches: apply them, drop a choice whose correction was cleared in another playlist, and
    give pending repeats the match of their twin. Returns the indexes of the rows that changed."""
    engine = matcher()
    store, fixed, twin, changed = engine.store, {}, {}, []
    for index, row in enumerate(rows):
        key = ytmusic.key(row["track"])
        if key not in fixed:
            found = store.correction(key)
            fixed[key] = clean_candidate(found) if isinstance(found, dict) else None
        want, pick = fixed[key], chosen(row["match"])
        if want and want["url"] and not (pick and pick["video_id"] == want["video_id"] and row["match"]["corrected"]):
            row["match"] = choose(row["match"], key, want)
            changed.append(index)
        elif not want and row["match"] and row["match"]["corrected"]:
            if key not in twin:  # the cached automatic result if there is one, else no selection
                auto = clean_match(engine.lookup(row["track"]), key)
                twin[key] = auto if auto and auto["candidates"] else unselect(row["match"])
            row["match"] = dict(twin[key])
            changed.append(index)
        if row["match"]:
            twin.setdefault(key, row["match"])
    for index, row in enumerate(rows):
        key = ytmusic.key(row["track"])
        if row["match"] is None and key in twin:
            row["match"] = dict(twin[key])
            changed.append(index)
    return sorted(changed)


def reconcile(session):
    """correct() for a saved session, kept on disk. Every action that reads a session starts here."""
    changed = correct(session["rows"])
    if changed:
        save(session)
    return changed


# ---- actions -------------------------------------------------------------------------

def recent_sessions(cancelled):
    # Stream directory entries and retain at most the number the panel can show.
    with os.scandir(state_dir()) as entries:
        for entry in entries:
            if cancelled():
                raise Cancelled()
            if not entry.name.endswith(".json") or not SESSION_ID.fullmatch(entry.name[:-5]):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and info.st_size <= SESSION_LIMIT:
                yield info.st_mtime_ns, entry.path


def status(request, emit, cancelled):
    """Whether the search package is there and the saved playlists, newest first. "sessions": false
    leaves the playlists out: listing them reads every saved file in full."""
    if request.get("sessions") is False:
        return {"ytmusicapi": bool(ytmusic.available())}
    sessions = []
    for _, path in heapq.nlargest(STATUS_LIMIT, recent_sessions(cancelled)):
        if cancelled():
            raise Cancelled()
        try:
            session = read_session(Path(path))
        except ERRORS:
            continue
        if session is None:
            continue
        sessions.append({"id": session["id"], "name": session["name"], "count": len(session["rows"]),
                         "matched": counts(session["rows"])["matched"], "updated": session["updated"]})
    sessions.sort(key=lambda item: item["updated"], reverse=True)
    return {"ytmusicapi": bool(ytmusic.available()), "sessions": sessions}


def import_(request, emit, cancelled):
    if request.get("own") is not True:
        raise ValueError("Confirm that this is your own playlist before importing")
    source = request["source"]
    kind, value = source["kind"], source["value"]
    if kind == "url":
        raise ValueError(LINK_SOURCE)
    if kind != "file":
        raise ValueError("Unknown source")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Choose an exported CSV or JSON file")
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError("Use an absolute path")
    data = spotify.read_file(path)  # does not follow a link in the last component
    path = path.resolve()            # stable identity across edits of the same file
    identity, value = f"file:{path}", str(path)
    tracks = [clean_track(track) for track in data["tracks"] if isinstance(track, dict)]
    tracks = [track for track in tracks if track["title"]]
    if not tracks:  # a failed or empty read never replaces a saved playlist
        raise ValueError("No tracks found. The saved playlist was left unchanged.")
    try:
        session_id = hashlib.sha256(identity.encode()).hexdigest()[:16]
    except UnicodeEncodeError:
        raise ValueError("The file's path is not valid UTF-8. Rename the file and import it again.") from None
    previous = read_session(session_path(session_id))
    old = {}
    for row in previous["rows"] if previous else []:
        old.setdefault(ytmusic.key(row["track"]), row["match"])
    lookup, found, rows, kept = matcher().lookup, {}, [], 0
    for track in tracks:
        key = ytmusic.key(track)
        if key in old:
            kept += 1
        match = old.get(key)
        if match is None:
            if key not in found:  # corrections and cache only, never the network
                found[key] = clean_match(lookup(track), key)
            match = found[key]
        rows.append({"track": track, "match": dict(match) if match else None})
    correct(rows)  # a correction made in any playlist applies here too
    session = {"version": VERSION, "id": session_id, "name": text(data.get("name"), 200) or "Playlist",
               "source": {"kind": kind, "value": value}, "updated": 0, "rows": rows}
    if cancelled():  # commit only a complete read that was not cancelled
        raise Cancelled()
    save(session)
    return {"session": session_id, "name": session["name"], "count": len(rows),
            "added": len(rows) - kept, "kept": kept}


def show(request, emit, cancelled):
    session = load(request)
    reconcile(session)
    info = {"session": session["id"], "name": session["name"]}
    rows = ({"index": index, "track": row["track"], "match": row["match"]}
            for index, row in enumerate(session["rows"]))
    if request.get("panel") is not True:
        return {**info, "rows": list(rows)}
    # Keep each newline-delimited message small even for metadata-heavy rows.
    batch, size = [], 0
    for row in rows:
        if cancelled():
            raise Cancelled()
        length = len(json.dumps(row, ensure_ascii=False).encode()) + 2
        if batch and (size + length > PANEL_LIMIT - 128 or len(batch) >= 100):
            emit({"event": "rows", "rows": batch})
            batch, size = [], 0
        batch.append(row)
        size += length
    if batch:
        emit({"event": "rows", "rows": batch})
    return {**info, "count": len(session["rows"])}


def match(request, emit, cancelled):
    session = load(request)
    if request.get("network") is not True:
        raise ValueError("Network access is not enabled. Allow it to search YouTube Music.")
    retry = request.get("retry") is True
    rows = session["rows"]
    keys = [ytmusic.key(row["track"]) for row in rows]
    for index in reconcile(session):  # corrections from other playlists, repeats left pending by an interruption
        emit({"event": "match", "index": index, "match": rows[index]["match"]})
    known = {}
    for key, row in zip(keys, rows):
        if row["match"] and not (retry and row["match"]["status"] in ("missing", "error")):
            known.setdefault(key, row["match"])
    pending = {index for index, key in enumerate(keys) if key not in known}
    total, lock, saved = len(pending), threading.Lock(), [0, time.monotonic()]

    def on_result(index, result):
        with lock:
            if index not in pending:
                return
            pending.discard(index)
            rows[index]["match"] = clean_match(result, keys[index])
            emit({"event": "match", "index": index, "match": rows[index]["match"]})
            emit({"event": "progress", "done": total - len(pending), "total": total})
            saved[0] += 1
            if saved[0] >= SAVE_EVERY or time.monotonic() - saved[1] >= SAVE_SECONDS:
                save(session)
                saved[:] = [0, time.monotonic()]

    try:
        if pending:
            matcher().match([row["track"] for row in rows], on_result, cancelled, known=known, retry=retry)
    finally:
        with lock:
            save(session)  # an interrupted or failed run resumes from here
    if cancelled():
        raise Cancelled(session=session["id"], done=total - len(pending), total=total, **counts(rows))
    return counts(rows)


def select(request, emit, cancelled):
    session = load(request)
    reconcile(session)
    rows, index, choice = session["rows"], request["index"], request["choice"]
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(rows):
        raise ValueError("Unknown row")
    key = ytmusic.key(rows[index]["track"])
    current = rows[index]["match"]
    candidates = current["candidates"] if current else []
    if choice is None:  # back to review: nothing selected, nothing exported for these rows
        updated = current and unselect(current)
    elif isinstance(choice, dict):
        picked = clean_candidate(ytmusic.parse_link(choice["link"]))
        if not picked["url"]:
            raise ValueError("Paste a YouTube Music or YouTube watch link")
        updated = choose(current, key, picked)
    elif isinstance(choice, int) and not isinstance(choice, bool) and 0 <= choice < len(candidates):
        updated = choose(current, key, candidates[choice])
    else:
        raise ValueError("Choose one of the listed candidates, paste a link or clear the selection")
    ytmusic.Store(state_dir() / "matches").set_correction(
        key, updated["candidates"][updated["selected"]] if choice is not None else None)
    indices = [at for at, row in enumerate(rows) if ytmusic.key(row["track"]) == key]
    for at in indices:
        rows[at]["match"] = updated and dict(updated)
    save(session)
    return {"index": index, "match": rows[index]["match"], "indices": indices}


def neutral(value):
    """One CSV cell that a spreadsheet will not evaluate as a formula."""
    raw = str(value)
    cell = CONTROL.sub(" ", raw).strip()
    return "'" + cell if raw[:1] in ("=", "+", "-", "@", "\t", "\r") or cell[:1] in ("=", "+", "-", "@") else cell


def records(rows):
    for position, row in enumerate(rows, 1):
        track, found = row["track"], row["match"]
        pick = chosen(found)
        seconds = track["duration_ms"] // 1000
        yield {"position": position, "title": track["title"], "artists": track["artists"],
               "duration": f"{seconds // 60}:{seconds % 60:02d}", "spotify_link": spotify.link(track["spotify_id"]),
               "status": found["status"] if found else "pending",
               "confidence": found["confidence"] if found else 0.0,
               "match_title": pick["title"] if pick else "", "match_artists": pick["artists"] if pick else [],
               "match_link": match_link(pick["video_id"]) if pick else ""}


def open_folder(folder):
    """Directory descriptor reached from / without following a symbolic link anywhere."""
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in filter(None, folder.split("/")):
            below = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = below
    except OSError:
        os.close(fd)
        raise ValueError("Choose an existing folder without symbolic links in its path") from None
    return fd


def write(fd, body):
    with open(fd, "wb") as target:
        target.write(body.encode("utf-8"))
        target.flush()
        os.fsync(target.fileno())


def export(request, emit, cancelled):
    session = load(request)
    reconcile(session)  # the same view of corrections as show and match
    form, dest = request["format"], request["dest"]
    if form not in ("csv", "json", "links"):
        raise ValueError("Choose CSV, JSON or links")
    if not isinstance(dest, str) or not os.path.isabs(dest) or "\0" in dest:
        raise ValueError("Use an absolute path")
    folder, name = os.path.split(os.path.normpath(dest))
    if not name or name.startswith((".", "-")) or CONTROL.search(name) or len(name.encode()) > 255:
        raise ValueError("Choose a plain file name")
    data = list(records(session["rows"]))
    skipped = 0
    if form == "json":
        body = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
    elif form == "links":
        links = [item["match_link"] for item in data if item["match_link"]]
        skipped = len(data) - len(links)
        data, body = links, "".join(link + "\n" for link in links)
    else:
        out = io.StringIO(newline="")
        writer = csv.writer(out, lineterminator="\r\n")
        writer.writerow(COLUMNS)
        for item in data:
            item = dict(item, artists="; ".join(item["artists"]), match_artists="; ".join(item["match_artists"]),
                        confidence=f"{item['confidence']:.2f}")
            writer.writerow([neutral(item[column]) for column in COLUMNS])
        body = out.getvalue()
    if cancelled():
        raise Cancelled()
    parent = open_folder(folder)
    temp = f".transfer-{os.urandom(6).hex()}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    try:
        try:
            write(os.open(temp, flags, 0o600, dir_fd=parent), body)
            os.link(temp, name, src_dir_fd=parent, dst_dir_fd=parent)  # publishes without overwriting
        except FileExistsError:
            raise ValueError("File exists") from None
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS):
                raise
            try:  # filesystem without hard links: exclusive create is still never an overwrite
                write(os.open(name, flags, 0o600, dir_fd=parent), body)
            except FileExistsError:
                raise ValueError("File exists") from None
        finally:
            try:
                os.unlink(temp, dir_fd=parent)
            except FileNotFoundError:
                pass
        os.fsync(parent)
    finally:
        os.close(parent)
    return {"path": os.path.join(folder, name), "format": form, "rows": len(data), "skipped": skipped}


def download_dir():
    """The desktop download directory: what main.default_dest() gets from `xdg-user-dir DOWNLOAD`,
    read from user-dirs.dirs directly so this module starts no other program."""
    home = Path.home()
    base = os.environ.get("XDG_CONFIG_HOME", "")
    config = (Path(base) if base else home / ".config") / "user-dirs.dirs"
    path = os.environ.get("XDG_DOWNLOAD_DIR", "")
    try:
        with open(config, "rb") as source:
            lines = source.read(EXPORT_PREFIX).decode("utf-8", "replace").splitlines()
    except OSError:
        lines = []
    for line in lines:  # like the shell, the last assignment wins
        found = USER_DIR.fullmatch(line.strip())
        if found:
            value = re.sub(r"\\(.)", r"\1", found.group(1))
            path = str(home) + value[5:] if value == "$HOME" or value.startswith("$HOME/") else value
    if os.path.isabs(path) and "\0" not in path and Path(path) != home:
        return path
    return str(home / "Downloads")


def recent_csv(folder, since, cancelled):
    """(mtime_ns, name) of the regular .csv files directly in the open folder; links are skipped."""
    with os.scandir(folder) as entries:
        for entry in entries:
            if cancelled():
                raise Cancelled()
            name = entry.name
            if (not name.lower().endswith(".csv") or name.startswith(".") or len(name.encode("utf-8", "replace")) > 255
                    or CONTROL.search(name) or not name.isprintable()):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode) and 0 < info.st_size <= spotify.MAX_FILE and info.st_mtime >= since:
                yield info.st_mtime_ns, name


def read_export(folder, name, room=None):
    """Track count and modification time of one playlist export, or None when it is not one.

    Only the first EXPORT_PREFIX bytes are read unless the header names a title and a
    Spotify ID column; the rest is then parsed exactly as an import would parse it.
    room is a one-item list of the bytes this listing may still read in full: a file
    that no longer fits is skipped, and one that is read is taken off it."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        return None
    try:
        with open(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > spotify.MAX_FILE:
                return None
            data = source.read(EXPORT_PREFIX)
            head = data.decode("utf-8-sig", "replace")
            if "\0" in head or not {"title", "spotify_id"} <= spotify.csv_fields(head):
                return None
            if room is not None:
                if info.st_size > room[0]:
                    return None
                room[0] -= info.st_size
            data += source.read(spotify.MAX_FILE + 1 - len(data))
        if len(data) > spotify.MAX_FILE:
            return None
        tracks = spotify.read_csv(data.decode("utf-8-sig"))[1]
    except ERRORS:
        return None
    if not any(track["spotify_id"] for track in tracks):  # a table with an "id" column is not a playlist
        return None
    return {"modified": int(info.st_mtime), "tracks": len(tracks)}


def scan_folders(request):
    """Real paths to list, in order and without repeats: the download folder, then the request's
    "folders". The download folder may be missing; a named folder has to be an existing directory."""
    extra = request.get("folders", [])
    if not isinstance(extra, list) or len(extra) > EXPORT_FOLDERS:
        raise ValueError(f"folders must be a list of at most {EXPORT_FOLDERS} absolute paths")
    paths = [os.path.realpath(download_dir())]
    for value in extra:
        if (not isinstance(value, str) or not os.path.isabs(value) or text(value, 4096) != value
                or ".." in value.split("/")):
            raise ValueError("Each folder must be an absolute path without \"..\"")
        path = os.path.realpath(value)
        if not os.path.isdir(path):
            raise ValueError(f"Not an existing folder: {value}")
        if path not in paths:
            paths.append(path)
    return paths


def folder_exports(path, since, cancelled):
    """Up to EXPORT_LIMIT (mtime_ns, entry) of one folder, newest first, within its own scan and byte bounds."""
    found = []
    room = [EXPORT_BYTES]
    try:
        folder = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return found  # no such folder (yet): nothing to list
    try:
        for modified, name in heapq.nlargest(EXPORT_SCAN, recent_csv(folder, since, cancelled)):
            if cancelled():
                raise Cancelled()
            full = os.path.join(path, name)
            entry = read_export(folder, name, room) if text(full, 4096) == full else None
            if entry:
                found.append((modified, {"path": full, "name": name, "folder": path, **entry}))
                if len(found) >= EXPORT_LIMIT:
                    break
    finally:
        os.close(folder)
    return found


def exports(request, emit, cancelled):
    """Playlist CSV exports at the top level of the download folder and of up to EXPORT_FOLDERS
    folders named in "folders", merged newest first. No network."""
    since = request.get("since", 0)
    if isinstance(since, bool) or not isinstance(since, (int, float)) or not 0 <= since < 1e12:
        raise ValueError("since must be a time in seconds")
    paths = scan_folders(request)
    found = [item for path in paths for item in folder_exports(path, since, cancelled)]
    found.sort(key=lambda item: item[0], reverse=True)  # stable: on a tie the download folder comes first
    return {"folder": text(paths[0], 4096), "folders": paths,
            "exports": [entry for _, entry in found[:EXPORT_LIMIT]]}


ACTIONS = {"status": status, "import": import_, "show": show, "match": match, "select": select, "export": export,
           "exports": exports}


# ---- protocol ------------------------------------------------------------------------

def plain(message):
    """Error text for one output line: no control characters, at most 400 characters."""
    return CONTROL.sub(" ", message)[:400]


def run(request, emit, cancelled=lambda: False):
    """Handle one request. Events go to emit; returns the process exit code."""
    try:
        if not isinstance(request, dict):
            raise ValueError("Invalid request")
        action = ACTIONS.get(request.get("action"))
        if not action:
            raise ValueError("Unknown action")
        emit({"event": "done", **action(request, emit, cancelled)})
        return 0
    except Cancelled as stop:
        emit({"event": "cancelled", **stop.details})
        return 0
    except KeyError as exc:
        emit({"event": "error", "error": plain(f"Missing field: {exc.args[0] if exc.args else ''}")})
    except ERRORS as exc:
        emit({"event": "error", "error": plain(str(exc) or type(exc).__name__)})
    return 1


def main():
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    lock = threading.Lock()

    def emit(event):
        with lock:
            line = json.dumps(event, ensure_ascii=False, allow_nan=False)
            # A path that is not valid UTF-8 leaves as a JSON escape, never as a crash or raw bytes.
            line = line.encode("utf-8", "backslashreplace").decode("utf-8")
            if isinstance(request, dict) and request.get("panel") is True and len(line.encode()) > PANEL_LIMIT:
                raise ValueError("Playlist response exceeds the panel limit.")
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    request = None
    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("Request too large")
        request = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        emit({"event": "error", "error": str(exc) if "large" in str(exc) else "Invalid request"})
        return 1
    return run(request, emit, stop.is_set)


if __name__ == "__main__":
    sys.exit(main())
