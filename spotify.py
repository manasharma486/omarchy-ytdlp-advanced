"""Spotify track lists from local files: an Exportify CSV or any CSV/JSON export of a playlist.

Nothing here contacts Spotify or any other host, and no sign-in data of any kind is read.
"""
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit

NESTED = ("item", "track")  # exports of Spotify API rows wrap the track in one of these
MAX_TRACKS = 10000
MAX_ROWS = 10 * MAX_TRACKS  # CSV rows read, with or without a title
MAX_COLUMNS = 1024          # header cells looked at
MAX_FILE = 8 * 1024 * 1024
MAX_TEXT = 512
MAX_ARTISTS = 20
MAX_DURATION = 24 * 3600 * 1000
ID = re.compile(r"[0-9A-Za-z]{22}")
URI = re.compile(r"spotify:(track|playlist):([0-9A-Za-z]{22})")
PATH = re.compile(r"/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(track|playlist)/([0-9A-Za-z]{22})/?")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]")  # and lone surrogates from JSON escapes
COLUMNS = {
    "title": ("trackname", "title", "name", "track", "song"),
    "artists": ("artistnames", "artistname", "artists", "artist"),
    "duration_ms": ("durationms", "trackdurationms"),
    "duration": ("duration", "length", "time"),
    "spotify_id": ("trackuri", "spotifyuri", "uri", "spotifyid", "trackid", "id"),
}


def clean(value):
    if not isinstance(value, str):
        return ""
    return " ".join(CONTROL.sub(" ", value).split())[:MAX_TEXT]


def link(spotify_id):
    valid = isinstance(spotify_id, str) and ID.fullmatch(spotify_id)
    return f"https://open.spotify.com/track/{spotify_id}" if valid else ""


def parse_url(url):
    """(kind, id) named by a Spotify link or URI. The link is only taken apart, never opened."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Enter a Spotify track or playlist link")
    url = url.strip()
    if len(url) > 2048 or CONTROL.search(url) or any(char.isspace() for char in url):
        raise ValueError("Spotify link contains invalid characters")
    match = URI.fullmatch(url)
    if match:
        return match.group(1), match.group(2)
    try:
        parts = urlsplit(url)
    except ValueError:
        raise ValueError("Not a valid Spotify link") from None
    if parts.scheme != "https":
        raise ValueError("Use an https://open.spotify.com link or a spotify: URI")
    if parts.netloc.lower() != "open.spotify.com":
        raise ValueError("Only open.spotify.com links are supported")
    match = PATH.fullmatch(parts.path)
    if not match:
        raise ValueError("Only Spotify track and playlist links are supported")
    return match.group(1), match.group(2)


def duration(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return 0
    return int(value) if 0 < value <= MAX_DURATION else 0


def track(item):
    """Reduce an object from a JSON file to the minimal Track, or None when it is not a usable track."""
    if not isinstance(item, dict):
        return None
    for nested in NESTED:
        if nested in item and not isinstance(item[nested], str):
            if item.get("is_local") or not isinstance(item[nested], dict):
                return None
            item = item[nested]
            break
    if item.get("is_local") or item.get("type", "track") != "track":
        return None
    title = clean(item.get("title") or item.get("name"))
    if not title:
        return None
    artists = item.get("artists", item.get("artist", []))
    if isinstance(artists, str):
        artists = split_artists(artists)
    elif not isinstance(artists, list):
        artists = []
    names = [clean(a.get("name") if isinstance(a, dict) else a) for a in artists[:MAX_ARTISTS]]
    length = item.get("duration_ms")
    if length is None and "duration" in item:
        length = parse_duration(str(item["duration"]))
    return {"title": title, "artists": [name for name in names if name], "duration_ms": duration(length),
            "spotify_id": spotify_id(item.get("spotify_id") or item.get("id") or item.get("uri"))}


def spotify_id(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    match = re.fullmatch(r"spotify:track:([0-9A-Za-z]{22})", value)
    if match:
        return match.group(1)
    if ID.fullmatch(value):
        return value
    try:
        kind, found = parse_url(value)
    except ValueError:
        return ""
    return found if kind == "track" else ""


def parse_duration(text):
    """Milliseconds from '215000', '215' (seconds) or 'm:ss' / 'h:mm:ss'."""
    text = text.strip()
    try:
        if ":" in text:
            parts = [float(part) for part in text.split(":")]
            if len(parts) > 3 or any(part < 0 for part in parts):
                return 0
            seconds = 0
            for part in parts:
                seconds = seconds * 60 + part
            return duration(seconds * 1000)
        number = float(text)
    except (ValueError, OverflowError):
        return 0
    return duration(number if number >= 10000 else number * 1000)


def split_artists(text):
    parts = text.split(";" if ";" in text else ",", 4 * MAX_ARTISTS)[:4 * MAX_ARTISTS]  # bounded work per cell
    return [part for part in (clean(p) for p in parts) if part]


def delimiter(text):
    first = re.split(r"[\r\n]", text, maxsplit=1)[0]  # the header line, whatever ends it
    return max(",;\t", key=first.count)


def columns(cells):
    """Map the Track fields to the columns of a CSV header row, by the names in COLUMNS."""
    header = [re.sub(r"[^a-z0-9]", "", cell.lower()) for cell in cells[:MAX_COLUMNS]]
    index = {}
    for field, names in COLUMNS.items():
        found = next((header.index(name) for name in names if name in header), None)
        if found is not None:
            index[field] = found
    return index


def csv_fields(text):
    """The Track fields named by the first line of CSV text; empty when it is not a header."""
    first = text.split("\n", 1)[0]
    try:
        return set(columns(next(csv.reader(io.StringIO(first, newline=""), delimiter=delimiter(first)), [])))
    except csv.Error:
        return set()


def read_csv(text):
    rows = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter(text))
    try:
        index = columns(next(rows, []))
        if "title" not in index:
            raise ValueError("CSV needs a title column such as \"Track Name\" or \"title\"")
        tracks = []
        for count, row in enumerate(rows):
            if count >= MAX_ROWS:  # a file of empty rows costs as much to read as one of tracks
                raise ValueError(f"File has more than {MAX_ROWS} rows")
            cell = {field: row[at] if at < len(row) else "" for field, at in index.items()}
            title = clean(cell["title"])
            if not title:
                continue
            length = parse_duration(cell.get("duration", ""))
            if cell.get("duration_ms", "").strip():
                try:
                    length = duration(float(cell["duration_ms"]))
                except (ValueError, OverflowError):
                    length = 0
            tracks.append({"title": title, "artists": split_artists(cell.get("artists", ""))[:MAX_ARTISTS],
                           "duration_ms": length, "spotify_id": spotify_id(cell.get("spotify_id", ""))})
            if len(tracks) > MAX_TRACKS:
                raise ValueError(f"File has more than {MAX_TRACKS} tracks")
    except csv.Error:
        raise ValueError("File is not a readable CSV") from None
    return "", tracks


def read_json(text):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError("File is not valid JSON") from None
    name = ""
    if isinstance(data, dict):
        name = clean(data.get("name"))
        data = data.get("tracks", data.get("items"))
        if isinstance(data, dict):
            data = data.get("items")
    if not isinstance(data, list):
        raise ValueError("JSON must be a list of tracks or an object with a \"tracks\" list")
    if len(data) > MAX_TRACKS:
        raise ValueError(f"File has more than {MAX_TRACKS} tracks")
    return name, [found for found in map(track, data) if found]


def read_file(path):
    if not isinstance(path, (str, os.PathLike)) or not os.path.isabs(path):
        raise ValueError("Use an absolute path")
    path = Path(path)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except (OSError, ValueError):
        raise ValueError("Choose a readable regular CSV or JSON file (links are not followed)") from None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
            raise ValueError("Choose a regular CSV or JSON file up to 8 MiB")
        data = b""
        while len(data) <= MAX_FILE:
            chunk = os.read(descriptor, MAX_FILE + 1 - len(data))
            if not chunk:
                break
            data += chunk
    except OSError:
        raise ValueError("Choose a readable regular CSV or JSON file (links are not followed)") from None
    finally:
        os.close(descriptor)
    if len(data) > MAX_FILE:
        raise ValueError("Choose a regular CSV or JSON file up to 8 MiB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("File must be UTF-8 text") from None
    as_json = path.suffix.lower() == ".json" or (path.suffix.lower() != ".csv" and text.lstrip()[:1] in ("[", "{"))
    name, tracks = (read_json if as_json else read_csv)(text)
    if not tracks:
        raise ValueError(f"No tracks found in {clean(path.name) or 'the file'}")
    ident = hashlib.sha256(os.fsencode(path.resolve())).hexdigest()[:16]
    # A file that carries no name is called after itself: "evening_mix.csv" is "Evening mix".
    stem = clean(path.stem.replace("_", " "))
    return {"kind": "file", "id": ident, "name": name or stem[:1].upper() + stem[1:] or "Imported playlist",
            "total": len(tracks), "tracks": tracks}
