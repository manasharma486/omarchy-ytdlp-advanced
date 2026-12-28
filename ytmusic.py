"""Metadata-only song search: match playlist tracks to YouTube Music songs.

This module only looks up song metadata (id, title, artists, duration) so the
user can review matches and export links. It never fetches audio or streams,
never calls yt-dlp and never hands anything to the downloader.

Standard library only. ``ytmusicapi`` is an optional dependency that is
imported lazily, the first time a real search is needed; ``rank``,
``classify``, ``parse_link``, ``Store`` and ``Matcher.lookup`` work without it.

Track:     {"title": str, "artists": [str], "duration_ms": int, "spotify_id": str}
Candidate: {"video_id", "title", "artists", "duration_s", "score", "url"}
Result:    {"key", "status": "matched"|"uncertain"|"missing"|"error",
            "confidence", "candidates": [<=3 Candidate], "selected": int|None,
            "corrected": bool, "error": str (error only)}
"""

import collections
import contextlib
import datetime
import difflib
import email.utils
import hashlib
import importlib.util
import json
import os
import queue
import random
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.parse

WATCH = "https://music.youtube.com/watch?v="
INSTALL_HINT = (
    "YouTube Music search needs the optional ytmusicapi package. "
    "Install it with: sudo pacman -S python-ytmusicapi (or: pip install ytmusicapi)"
)

REQUEST_LIMIT = 3         # rows asked of the provider per search
RANK_POOL = 8             # if it returns more anyway, at most this many are ranked; the rest is dropped
TOP = 3                   # candidates kept per track
MAX_WORKERS = 4
MAX_TEXT = 512
MAX_ARTISTS = 8
MAX_KEY = 128
MAX_QUERY = 200

MIN_TITLE = 0.55          # below this title similarity a result is not a candidate
MIN_SCORE = 0.35
CLOSE_TITLE = 0.9         # below this title similarity a result needs manual review
MATCHED = 0.88            # top score needed for an automatic match
MARGIN = 0.08             # lead needed over a different-looking runner-up

POSITIVE_TTL = 30 * 86400
MISSING_TTL = 3600
ERROR_TTL = 300
MAX_CACHE_ROWS = 50000
MAX_CORRECTIONS = 50000
CACHE_BATCH = 25          # search results written to the cache per transaction...
CACHE_FLUSH = 0.5         # ...or at the latest after this many seconds
POLITE_DELAY = 0.0        # deliberate pause per worker between searches (none; backoff handles limits)

RETRIES = 4               # rate-limit retries per search
BACKOFF_BASE = 2.0
BACKOFF_MAX = 60.0
# The only error texts ever reported or stored; provider exception text is never kept.
RATE_LIMITED = "Search rate limited"
UNAVAILABLE = "Search unavailable"
FAILED = "Search failed"
_WAIT = re.compile(r"Search rate limited; retry after \d{1,6} s")

NO_MATCH = "none"         # set_correction(key, NO_MATCH): the user says there is no match

_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_SPOTIFY_ID = re.compile(r"[A-Za-z0-9]{22}")
_HOSTS = {"music.youtube.com", "www.youtube.com", "youtube.com", "m.youtube.com"}

# Versions the user most likely does not want unless the source title asks for them.
_MARKERS = {
    "live": r"live",
    "cover": r"cover(?:s|ed)?",
    "karaoke": r"karaoke",
    "remix": r"remix(?:ed|es)?|rmx",
    "instrumental": r"instrumental",
    "sped up": r"sped up|speed up|spedup",
    "slowed": r"slowed",
    "nightcore": r"nightcore",
    "8d": r"8d",
    "reverb": r"reverb",
    "tribute": r"tribute",
    "acoustic": r"acoustic",
    "demo": r"demo",
    "mashup": r"mashup",
    "parody": r"parody",
}
_MARKERS = {name: re.compile(r"(?<!\w)(?:%s)(?!\w)" % body) for name, body in _MARKERS.items()}
# A " - suffix" is a version note (dropped from the base title) when it has one of these words.
_SUFFIX = re.compile(
    r"(?<!\w)(?:remaster(?:ed)?|version|edit|mix|mono|stereo|bonus|deluxe|single|original|"
    r"explicit|clean|soundtrack|feat|ft|featuring|with|from|anniversary|edition|"
    + "|".join(m.pattern[len("(?<!\\w)(?:"):-len(")(?!\\w)")] for m in _MARKERS.values())
    + r")(?!\w)"
)
_BRACKETS = re.compile(r"\([^)]*\)|\[[^\]]*\]|\{[^}]*\}")
_FEAT = re.compile(r"(?<!\w)(?:feat|ft|featuring)(?!\w)\.?.*$", re.IGNORECASE)


def available():
    """True when ytmusicapi can be imported (without importing it)."""
    try:
        return importlib.util.find_spec("ytmusicapi") is not None
    except (ImportError, ValueError):
        return False


# ---------------------------------------------------------------- normalising

def _text(value, limit=MAX_TEXT):
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in value if ch >= " " and ch != "\x7f").strip()[:limit]


def _norm(text):
    """Case, accent and punctuation insensitive form. Accents are dropped from Latin
    letters only; marks in other scripts (Devanagari vowel signs...) carry meaning."""
    text = unicodedata.normalize("NFKD", _text(text).casefold().replace("&", " and "))
    kept, latin = [], False
    for ch in text:
        kind = unicodedata.category(ch)[0]
        if kind == "M":
            if not latin and kept and kept[-1] != " ":
                kept.append(ch)
        elif kind in "LN":
            kept.append(ch)
            latin = ch.isascii()
        else:
            kept.append(" ")
            latin = False
    return unicodedata.normalize("NFC", " ".join("".join(kept).split()))


def _ident(text):
    """_norm, or the casefolded NFKC original when nothing survives (emoji-only names)."""
    return _norm(text) or " ".join(unicodedata.normalize("NFKC", _text(text)).casefold().split())


def _base(title):
    """Normalised title without bracketed suffixes, version notes and feat. parts."""
    raw = _text(title)
    bare = _BRACKETS.sub(" ", raw)
    parts = re.split(r"\s+[-–—]\s+", bare)
    while len(parts) > 1 and _SUFFIX.search(_norm(parts[-1])):
        parts.pop()
    bare = _FEAT.sub(" ", " - ".join(parts))
    return _norm(bare) or _ident(raw)


def _markers(text):
    text = _norm(text)
    return {name: len(found) for name, pattern in _MARKERS.items() if (found := pattern.findall(text))}


def _names(value):
    """Artist names from ['a', ...], [{'name': 'a'}, ...] or 'a'."""
    if isinstance(value, str):
        value = [value]
    names = []
    for item in value if isinstance(value, (list, tuple)) else []:
        name = _text(item.get("name") if isinstance(item, dict) else item)
        if name and name not in names:
            names.append(name)
    return names[:MAX_ARTISTS]


def _seconds(value):
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)) and value == value and 0 < value < 360000:
        return int(round(value))
    if isinstance(value, str) and re.fullmatch(r"\d{1,3}(:\d{1,2}){0,2}", value.strip()):
        total = 0
        for part in value.strip().split(":"):
            total = total * 60 + int(part)
        return total if 0 < total < 360000 else 0
    return 0


def _track(track):
    track = track if isinstance(track, dict) else {}
    length = track.get("duration_ms")
    seconds = _seconds(length / 1000.0) if isinstance(length, (int, float)) and not isinstance(length, bool) else 0
    return _text(track.get("title")), _names(track.get("artists")), seconds


def key(track):
    """Stable identity: the Spotify id when valid, else artists + title + 5 s duration bucket."""
    ident = track.get("spotify_id") if isinstance(track, dict) else None
    if isinstance(ident, str) and _SPOTIFY_ID.fullmatch(ident):
        return "sp:" + ident
    title, artists, seconds = _track(track)
    plain = "\n".join(["|".join(sorted(_ident(a) for a in artists)), _ident(title), str(int(round(seconds / 5.0)))])
    return "tx:" + hashlib.sha256(plain.encode("utf-8")).hexdigest()[:40]


def _candidate(value):
    """A clean Candidate with only the contract fields, or None when the id is invalid."""
    if not isinstance(value, dict):
        return None
    ident = value.get("video_id")
    if not isinstance(ident, str) or not _ID.fullmatch(ident):
        return None
    score = value.get("score")
    score = float(score) if isinstance(score, (int, float)) and not isinstance(score, bool) and score == score else 0.0
    return {
        "video_id": ident,
        "title": _text(value.get("title")),
        "artists": _names(value.get("artists")),
        "duration_s": _seconds(value.get("duration_s")),
        "score": round(min(1.0, max(0.0, score)), 3),
        "url": WATCH + ident,
    }


def _candidates(values):
    clean, seen = [], set()
    for value in values if isinstance(values, (list, tuple)) else []:
        item = _candidate(value)
        if item and item["video_id"] not in seen:
            seen.add(item["video_id"])
            clean.append(item)
    return clean[:TOP]


# ------------------------------------------------------------------- scoring

def _similar(a, b):
    if not a or not b:
        return 0.0
    return 1.0 if a == b else difflib.SequenceMatcher(None, a, b).ratio()


def _within(needle, haystack):
    return bool(needle) and (" %s " % needle) in (" %s " % haystack)


def _closeness(a, b):
    if not a or not b:
        return 0.5
    return max(0.0, 1.0 - max(0, abs(a - b) - 3) / 12.0)


def rank(track, results):
    """Pure scoring of raw search results: the best three Candidates, best first.

    Score = 0.45 title similarity + 0.30 artist overlap + 0.25 duration closeness,
    minus penalties for versions (live, cover, remix, karaoke, sped up...) that the
    source title does not ask for, or asks for and the result lacks; such results
    always stay below the automatic-match threshold. Remasters, radio edits and
    the like are neutral.
    """
    title, artists, seconds = _track(track)
    base = _base(title)
    wanted = _markers(" ".join([title] + artists))
    mine = [_ident(a) for a in artists if _ident(a)]
    scored, seen = [], set()
    for order, raw in enumerate(results if isinstance(results, (list, tuple)) else []):
        if not isinstance(raw, dict) or raw.get("resultType") not in (None, "song", "video"):
            continue
        ident = raw.get("videoId", raw.get("video_id"))
        if not isinstance(ident, str) or not _ID.fullmatch(ident) or ident in seen:
            continue
        seen.add(ident)
        name = _text(raw.get("title"))
        people = _names(raw.get("artists"))
        length = _seconds(raw.get("duration_seconds")) or _seconds(raw.get("duration_s")) or _seconds(raw.get("duration"))
        likeness = _similar(base, _base(name))
        if likeness < MIN_TITLE:
            continue
        theirs = [_ident(p) for p in people if _ident(p)]
        context = " | ".join(theirs + [_norm(name)])
        if not mine or not theirs:
            overlap = 0.5
        else:
            hits = [any(a == p or _within(a, p) or _within(p, a) for p in theirs) or _within(a, _norm(name)) for a in mine]
            overlap = 0.7 * hits[0] + 0.3 * sum(hits) / len(hits)
        score = 0.45 * likeness + 0.30 * overlap + 0.25 * _closeness(seconds, length)
        found = _markers(context)
        unwanted = sum(1 for marker, count in found.items() if count > wanted.get(marker, 0))
        absent = sum(1 for marker, count in wanted.items() if count > found.get(marker, 0))
        if unwanted:
            score -= min(0.40, 0.25 + 0.05 * unwanted)
        if absent:
            score -= 0.12
        if unwanted or absent or likeness < CLOSE_TITLE:
            score = min(score, MATCHED - 0.01)   # another version or title is never selected automatically
        if raw.get("videoType") == "MUSIC_VIDEO_TYPE_UGC":
            score -= 0.10
        if score < MIN_SCORE:
            continue
        scored.append((-score, order, {
            "video_id": ident, "title": name, "artists": people, "duration_s": length,
            "score": round(min(1.0, max(0.0, score)), 3), "url": WATCH + ident,
        }))
    scored.sort(key=lambda item: item[:2])
    return [item[2] for item in scored[:TOP]]


def _same_recording(a, b):
    """Two listings of one recording (album and single release) need no score margin."""
    if _base(a["title"]) != _base(b["title"]) or not a["duration_s"] or not b["duration_s"]:
        return False
    if abs(a["duration_s"] - b["duration_s"]) > 3:
        return False
    if _markers(" ".join([a["title"]] + a["artists"])) != _markers(" ".join([b["title"]] + b["artists"])):
        return False
    one, two = {_norm(x) for x in a["artists"]}, {_norm(x) for x in b["artists"]}
    return bool(one & two) or (not one and not two)


def classify(candidates):
    """(status, confidence): "matched" for a confident, clearly leading top score
    (the score already includes duration agreement), "uncertain" otherwise,
    ("missing", 0.0) without candidates."""
    items = _candidates(candidates)
    if not items:
        return "missing", 0.0
    top = items[0]["score"]
    lead = MARGIN
    for other in items[1:]:     # best runner-up that is not another listing of the same recording
        if not _same_recording(items[0], other):
            lead = top - other["score"]
            break
    if top >= MATCHED and lead >= MARGIN:
        return "matched", round(top, 3)
    confidence = top if lead >= MARGIN else top - (MARGIN - lead)
    return "uncertain", round(max(0.0, min(confidence, MATCHED - 0.001)), 3)


def parse_link(text):
    """Candidate (score 1.0, empty title/artists) from a pasted https watch link.

    Accepts music.youtube.com / www.youtube.com / youtube.com / m.youtube.com
    ``/watch?v=<id>`` and ``youtu.be/<id>``; anything else raises ValueError.
    """
    problem = ValueError("Paste a YouTube Music or YouTube watch link (https://music.youtube.com/watch?v=...)")
    if not isinstance(text, str) or len(text) > 2048:
        raise problem
    text = text.strip()
    if not text or any(ch.isspace() or ch < " " or ch in "\\\x7f" for ch in text):
        raise problem
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        raise problem from None
    host = parts.netloc.lower()
    ident = ""
    if parts.scheme != "https":
        raise problem
    if host in _HOSTS and parts.path == "/watch":
        try:
            values = urllib.parse.parse_qs(parts.query, strict_parsing=True).get("v", [])
        except ValueError:
            raise problem from None
        ident = values[0] if len(values) == 1 else ""
    elif host == "youtu.be":
        ident = parts.path[1:]
    if not _ID.fullmatch(ident):
        raise problem
    return {"video_id": ident, "title": "", "artists": [], "duration_s": 0, "score": 1.0, "url": WATCH + ident}


def _result(ident, candidates, corrected=False):
    items = _candidates(candidates)
    status, confidence = classify(items)
    return {"key": ident, "status": status, "confidence": confidence, "candidates": items,
            "selected": 0 if status == "matched" else None, "corrected": corrected}


def _error(message):
    """Only allowlisted error texts pass; anything else becomes the generic one."""
    if message in (RATE_LIMITED, UNAVAILABLE, FAILED) or (isinstance(message, str) and _WAIT.fullmatch(message)):
        return message
    return FAILED


def _failure(ident, message):
    return {"key": ident, "status": "error", "confidence": 0.0, "candidates": [], "selected": None,
            "corrected": False, "error": _error(message)}


def _rate_limited(error):
    for holder in (error, getattr(error, "response", None)):
        if getattr(holder, "status_code", None) == 429 or getattr(holder, "code", None) == 429:
            return True
    text = str(error)
    return "too many requests" in text.lower() or re.search(r"(?<!\d)429(?!\d)", text) is not None


def _retry_after(error):
    """Seconds the server asked us to wait (Retry-After on the error or its response), else 0."""
    for holder in (error, getattr(error, "response", None)):
        headers = getattr(holder, "headers", None)
        try:
            value = headers.get("Retry-After") if headers is not None else None
        except Exception:
            value = None
        if value is None:
            continue
        value = str(value).strip()[:64]
        if re.fullmatch(r"\d{1,9}", value):
            return int(value)
        try:
            when = email.utils.parsedate_to_datetime(value)
            if when.tzinfo is None:
                when = when.replace(tzinfo=datetime.timezone.utc)
            return max(0, int((when - datetime.datetime.now(datetime.timezone.utc)).total_seconds() + 1))
        except (TypeError, ValueError, OverflowError):
            continue
    return 0


def _message(error):
    """Fixed text for an exception; the exception's own text is never used."""
    if isinstance(error, _Limited):
        return _error(str(error))
    if _rate_limited(error):
        return RATE_LIMITED
    if isinstance(error, (OSError, ImportError)):   # network down, timeouts, package broken
        return UNAVAILABLE
    return FAILED


class _Stop(Exception):
    pass


class _Limited(Exception):
    """Rate limit that will not be retried; carries one of the allowlisted messages."""


def queries(track):
    """(query, fallback or None): "<first artist> <title>", then a simplified form."""
    title, artists, _ = _track(track)
    first = artists[0] if artists else ""
    main = " ".join((first + " " + title).split())[:MAX_QUERY]
    plain = " ".join(_BRACKETS.sub(" ", title).split())
    plain = re.split(r"\s+[-–—]\s+", _FEAT.sub("", plain))[0].strip() or title
    spare = " ".join((first + " " + plain).split())[:MAX_QUERY]
    if spare.casefold() == main.casefold():
        spare = plain[:MAX_QUERY] if first else ""
    return main, (spare if spare and spare.casefold() != main.casefold() else None)


# --------------------------------------------------------------- persistence

class Store:
    """Cache and user corrections in ``<directory>/ytmusic.sqlite3`` (dir 0700, file 0600).

    Every call opens its own short-lived connection, so one Store may be used
    from several threads and several processes at once (sqlite locking with a
    busy timeout). Only keys and Candidate fields are stored.
    """

    def __init__(self, directory):
        self.directory = os.fspath(directory)
        os.makedirs(self.directory, mode=0o700, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(self.directory, 0o700)
        self.path = os.path.join(self.directory, "ytmusic.sqlite3")
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600))
        with contextlib.suppress(sqlite3.Error):    # fewer fsyncs, readers never block the writer
            db = sqlite3.connect(self.path, timeout=15)
            try:
                db.execute("PRAGMA journal_mode=WAL")
            finally:
                db.close()
        with self._open() as db:
            db.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, status TEXT NOT NULL, "
                       "payload TEXT NOT NULL, stored REAL NOT NULL, expires REAL NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS corrections (key TEXT PRIMARY KEY, payload TEXT NOT NULL, "
                       "stored REAL NOT NULL)")
            db.execute("DELETE FROM cache WHERE expires <= ?", (time.time(),))

    @contextlib.contextmanager
    def _open(self):
        db = sqlite3.connect(self.path, timeout=15)
        with contextlib.suppress(sqlite3.Error):
            db.execute("PRAGMA synchronous=NORMAL")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _key(ident):
        if not isinstance(ident, str) or not ident or len(ident) > MAX_KEY:
            raise ValueError("invalid track key")
        return ident

    def correction(self, ident):
        """The Candidate the user chose for this key, else None."""
        entry = self.corrected(ident)
        return entry["candidates"][0] if entry and entry["candidates"] else None

    def corrected(self, ident):
        """The user's decision as a Result (matched, or missing for NO_MATCH), else None."""
        entry = self.many([ident], negative=False).get(ident)
        if not entry or not entry["corrected"]:
            return None
        entry["candidates"] = entry["candidates"][:1]
        return entry

    def set_correction(self, ident, candidate):
        """Persist the user's choice (no expiry). None clears it; NO_MATCH records "no match"."""
        ident = self._key(ident)
        with self._open() as db:
            if candidate is None:
                db.execute("DELETE FROM corrections WHERE key = ?", (ident,))
                return
            if candidate == NO_MATCH:
                payload = None
            else:
                payload = _candidate(candidate)
                if payload is None:
                    raise ValueError("invalid candidate")
            db.execute("INSERT OR REPLACE INTO corrections VALUES (?, ?, ?)",
                       (ident, json.dumps(payload, ensure_ascii=False), time.time()))
            db.execute("DELETE FROM corrections WHERE key NOT IN "
                       "(SELECT key FROM corrections ORDER BY stored DESC LIMIT ?)", (MAX_CORRECTIONS,))

    def get(self, ident, negative=True):
        """Fresh cached Result or None, ignoring corrections; ``negative=False`` skips missing/error."""
        ident = self._key(ident)
        with self._open() as db:
            row = db.execute("SELECT status, payload FROM cache WHERE key = ? AND expires > ?",
                             (ident, time.time())).fetchone()
        if not row or (not negative and row[0] in ("missing", "error")):
            return None
        try:
            saved = json.loads(row[1])
        except ValueError:
            return None
        saved = saved if isinstance(saved, dict) else {}
        return _failure(ident, saved.get("error")) if row[0] == "error" else _result(ident, saved.get("candidates"))

    def many(self, idents, negative=True):
        """{key: Result} for the keys with a correction or a fresh cache entry, read in
        one connection. A correction wins; other cached candidates stay listed behind it."""
        idents = [self._key(ident) for ident in idents]
        found, cached, now = {}, {}, time.time()
        with self._open() as db:
            for start in range(0, len(idents), 500):
                part = idents[start:start + 500]
                marks = ",".join("?" * len(part))
                for ident, payload in db.execute("SELECT key, payload FROM corrections WHERE key IN (%s)" % marks, part):
                    found[ident] = payload
                for ident, status, payload in db.execute(
                        "SELECT key, status, payload FROM cache WHERE expires > ? AND key IN (%s)" % marks, [now] + part):
                    cached[ident] = (status, payload)
        results = {}
        for ident, (status, payload) in cached.items():
            if not negative and status in ("missing", "error"):
                continue
            try:
                saved = json.loads(payload)
            except ValueError:
                continue
            saved = saved if isinstance(saved, dict) else {}
            results[ident] = _failure(ident, saved.get("error")) if status == "error" else _result(ident, saved.get("candidates"))
        for ident, payload in found.items():
            try:
                item = _candidate(json.loads(payload))
            except ValueError:
                continue
            if item is None:
                results[ident] = {"key": ident, "status": "missing", "confidence": 0.0, "candidates": [],
                                  "selected": None, "corrected": True}
            else:
                extra = results.get(ident, {}).get("candidates", [])
                results[ident] = {"key": ident, "status": "matched", "confidence": 1.0,
                                  "candidates": _candidates([item] + extra), "selected": 0, "corrected": True}
        return results

    def put(self, ident, result):
        """Cache a Result: candidates for 30 days, missing for 1 hour, errors for 5 minutes."""
        self.put_many([(ident, result)])

    def put_many(self, pairs):
        """Cache several (key, Result) pairs in one transaction."""
        now, rows = time.time(), []
        for ident, result in pairs:
            status = result.get("status")
            if status == "error":
                payload, life = {"error": _error(result.get("error"))}, ERROR_TTL
            else:
                items = _candidates(result.get("candidates"))
                status = classify(items)[0]
                payload, life = {"candidates": items}, POSITIVE_TTL if items else MISSING_TTL
            rows.append((self._key(ident), status, json.dumps(payload, ensure_ascii=False), now, now + life))
        if not rows:
            return
        with self._open() as db:
            db.executemany("INSERT OR REPLACE INTO cache VALUES (?, ?, ?, ?, ?)", rows)
            if random.random() < 0.02 * len(rows):
                db.execute("DELETE FROM cache WHERE expires <= ?", (now,))
                db.execute("DELETE FROM cache WHERE key NOT IN "
                           "(SELECT key FROM cache ORDER BY stored DESC LIMIT ?)", (MAX_CACHE_ROWS,))


# ------------------------------------------------------------------ matching

class Matcher:
    """Matches tracks using corrections, then the cache, then one search per distinct key."""

    def __init__(self, directory, search=None, workers=3):
        self.store = Store(directory)
        self._search = search          # search(query) -> raw ytmusicapi-like song dicts
        self.workers = max(1, min(MAX_WORKERS, int(workers)))
        self._local = threading.local()
        self._gate = threading.Lock()  # held by the worker that is backing off: pauses all searches
        self._state = threading.Lock()
        self._level = 0                # consecutive rate-limit hits, drives the backoff
        self._tripped = ""             # set once a rate limit is given up on: the rest fails fast

    def lookup(self, track):
        """Correction or fresh cache entry for this track; never searches."""
        ident = key(track)
        return self.store.many([ident]).get(ident)

    def _default(self, query):
        client = getattr(self._local, "client", None)
        if client is None:
            from ytmusicapi import YTMusic  # optional dependency, imported on first search only
            client = self._local.client = YTMusic()  # unauthenticated
        return client.search(query, filter="songs", limit=REQUEST_LIMIT)

    def _pause(self, seconds, stop):
        while seconds > 0:
            if stop.is_set():
                raise _Stop()
            time.sleep(min(0.2, seconds))
            seconds -= 0.2

    def _enter(self, stop):
        while not self._gate.acquire(timeout=0.2):
            if stop.is_set():
                raise _Stop()

    def _fetch(self, query, stop):
        """One search with shared rate-limit backoff; returns at most RANK_POOL raw rows."""
        search = self._search or self._default
        attempt = 0
        while True:
            self._enter(stop)       # wait while another worker is backing off
            self._gate.release()
            if stop.is_set():
                raise _Stop()
            if self._tripped:
                raise _Limited(self._tripped)
            try:
                rows = search(query)
            except Exception as error:
                if not _rate_limited(error):
                    raise
                asked = _retry_after(error)
                if asked > BACKOFF_MAX:     # too long to sit out: stop and tell the user how long
                    self._tripped = "Search rate limited; retry after %d s" % min(asked, 999999)
                elif attempt >= RETRIES:
                    self._tripped = self._tripped or RATE_LIMITED
                if self._tripped:
                    raise _Limited(self._tripped) from None
                attempt += 1
                with self._state:
                    self._level += 1
                    delay = min(BACKOFF_MAX, BACKOFF_BASE * 2 ** (self._level - 1))
                delay = max(delay * (1 + random.uniform(0, 0.25)), float(asked))   # never sooner than asked
                self._enter(stop)
                try:
                    self._pause(delay, stop)
                finally:
                    self._gate.release()
                continue
            with self._state:
                self._level = 0
            return list(rows)[:RANK_POOL] if isinstance(rows, (list, tuple)) else []

    def _resolve(self, ident, track, stop):
        try:
            first, second = queries(track)
            found = rank(track, self._fetch(first, stop)) if first else []
            if not found and second:
                found = rank(track, self._fetch(second, stop))
            result = _result(ident, found)
        except _Stop:
            raise
        except Exception as error:
            result = _failure(ident, _message(error))
        return result

    def match(self, tracks, on_result, cancelled=lambda: False, known=None, retry=False):
        """Resolve every track and call ``on_result(index, Result)`` exactly once per index.

        ``on_result`` is always called from the calling thread (never from a
        worker), in completion order. Order of resolution per distinct key:
        user correction, ``known[key]``, cache, then one search shared by all
        repeats. ``retry=True`` ignores known/cached missing and error entries.
        When ``cancelled()`` turns true the run stops quickly; finished results
        stay reported and cached, so calling again (with ``known``) resumes.
        Raises ValueError before any work when searches are needed but
        ytmusicapi is not installed and no ``search`` was injected.
        Returns {"total", "done", "searched", "cancelled"}.
        """
        tracks = list(tracks)
        known = known if isinstance(known, dict) else {}
        summary = {"total": len(tracks), "done": 0, "searched": 0, "cancelled": False}
        groups = collections.OrderedDict()
        for index, track in enumerate(tracks):
            if index % 256 == 0 and cancelled():
                summary["cancelled"] = True
                return summary
            groups.setdefault(key(track), []).append(index)
        if cancelled():
            summary["cancelled"] = True
            return summary
        stored = self.store.many(list(groups), negative=not retry)
        ready, pending = [], collections.deque()
        for ident, indexes in groups.items():
            found = stored.get(ident)
            if not (found and found["corrected"]) and isinstance(known.get(ident), dict):
                if not (retry and known[ident].get("status") in ("missing", "error")):
                    found = dict(known[ident])
            if found:
                ready.append((ident, found))
            else:
                pending.append((ident, tracks[indexes[0]]))
        if pending and self._search is None and not available():
            raise ValueError(INSTALL_HINT)

        def report(ident, result):
            for index in groups[ident]:
                on_result(index, dict(result, candidates=[dict(c) for c in result.get("candidates", [])]))
                summary["done"] += 1

        for ident, result in ready:
            if cancelled():
                summary["cancelled"] = True
                return summary
            report(ident, result)
        if not pending:
            return summary
        if cancelled():                      # never start a search after cancellation
            summary["cancelled"] = True
            return summary

        stop = threading.Event()
        finished = queue.Queue()
        feed = threading.Lock()
        self._tripped = ""
        self._level = 0

        unsaved, saved_at = [], [time.monotonic()]

        def save(force=False):
            # Cache writes are batched on the calling thread: workers never touch the database.
            if unsaved and (force or len(unsaved) >= CACHE_BATCH or time.monotonic() - saved_at[0] >= CACHE_FLUSH):
                batch = list(unsaved)
                del unsaved[:]
                saved_at[0] = time.monotonic()
                with contextlib.suppress(sqlite3.Error, OSError):
                    self.store.put_many(batch)

        def work():
            while not stop.is_set():
                if POLITE_DELAY and stop.wait(POLITE_DELAY):
                    return
                with feed:
                    if not pending:
                        return
                    ident, track = pending.popleft()
                try:
                    finished.put((ident, self._resolve(ident, track, stop)))
                except _Stop:
                    return
                except BaseException as error:  # never leave an index unreported
                    finished.put((ident, _failure(ident, _message(error))))

        total = len(pending)
        crew = [threading.Thread(target=work, name="ytmusic-search", daemon=True)
                for _ in range(min(self.workers, total))]
        for thread in crew:
            thread.start()
        try:
            while summary["searched"] < total:
                if cancelled():
                    summary["cancelled"] = True
                    break
                try:
                    ident, result = finished.get(timeout=0.1)
                except queue.Empty:
                    save()
                    if not any(thread.is_alive() for thread in crew) and finished.empty():
                        break
                    continue
                summary["searched"] += 1
                unsaved.append((ident, result))
                report(ident, result)
                save()
        finally:
            stop.set()
            save(True)
            limit = time.monotonic() + 2.0   # a search already on the wire is not waited for longer
            for thread in crew:
                thread.join(max(0.0, limit - time.monotonic()))
        try:
            while True:                      # results that finished while stopping: cache and report them
                try:
                    ident, result = finished.get_nowait()
                except queue.Empty:
                    break
                summary["searched"] += 1
                unsaved.append((ident, result))
                report(ident, result)
        finally:
            save(True)
        return summary
