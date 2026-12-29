"""Minimal Spotify track list input: official Web API metadata or an offline CSV/JSON export."""
import base64
import csv
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import stat
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

API = "https://api.spotify.com/v1"
TOKEN_URL = "https://accounts.spotify.com/api/token"
HOSTS = {"api.spotify.com", "accounts.spotify.com"}
FIELDS = "total,next,items({}(name,duration_ms,id,artists(name)))"
ROUTES = {"items": "item", "tracks": "track"}  # current endpoint, then the legacy one
PAGE = 50
MAX_TRACKS = 10000
MAX_RESPONSE = 4 * 1024 * 1024
MAX_FILE = 8 * 1024 * 1024
MAX_TEXT = 512
MAX_ARTISTS = 20
MAX_DURATION = 24 * 3600 * 1000
TIMEOUT = 20
RETRIES = 5
MAX_WAIT = 30
ID = re.compile(r"[0-9A-Za-z]{22}")
URI = re.compile(r"spotify:(track|playlist):([0-9A-Za-z]{22})")
PATH = re.compile(r"/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(track|playlist)/([0-9A-Za-z]{22})/?")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
SETUP = ("Spotify access is not set up. Create an app at https://developer.spotify.com/dashboard, "
         "then export SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET (or SPOTIFY_ACCESS_TOKEN), "
         "or import an offline CSV/JSON export of the playlist instead.")
PRIVATE = ("Spotify did not return this playlist. App credentials only read public playlists; "
           "for a private one set SPOTIFY_ACCESS_TOKEN to a user access token or import an offline CSV/JSON export.")
COLUMNS = {
    "title": ("trackname", "title", "name", "track", "song"),
    "artists": ("artistnames", "artistname", "artists", "artist"),
    "duration_ms": ("durationms", "trackdurationms"),
    "duration": ("duration", "length", "time"),
    "spotify_id": ("trackuri", "spotifyuri", "uri", "spotifyid", "trackid", "id"),
}


class SetupError(ValueError):
    """Credentials are missing or rejected; the message says what to set up."""


class Cancelled(ValueError):
    """Raised when cancelled() turns true during a fetch."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def clean(value):
    if not isinstance(value, str):
        return ""
    return " ".join(CONTROL.sub(" ", value).split())[:MAX_TEXT]


def link(spotify_id):
    valid = isinstance(spotify_id, str) and ID.fullmatch(spotify_id)
    return f"https://open.spotify.com/track/{spotify_id}" if valid else ""


def parse_url(url):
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


def credentials_from_env():
    token = os.environ.get("SPOTIFY_ACCESS_TOKEN", "").strip()
    if token:
        return {"token": token}
    client = os.environ.get("SPOTIFY_CLIENT_ID", "").strip()
    secret = os.environ.get("SPOTIFY_CLIENT_SECRET", "").strip()
    return {"client_id": client, "client_secret": secret} if client and secret else {}


def request(url, headers, data=None):
    """One HTTPS exchange with Spotify: (status, headers, body). Redirects are never followed."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in HOSTS:
        raise ValueError("Refusing a request outside the Spotify API")
    opener = urllib.request.build_opener(_NoRedirect)
    query = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        try:
            response = opener.open(query, timeout=TIMEOUT)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            body = response.read(MAX_RESPONSE + 1)
            status, received = response.status, dict(response.headers.items())
    except (OSError, ValueError, http.client.HTTPException) as exc:
        reason = getattr(exc, "reason", None)
        raise ValueError(f"Spotify is unreachable ({type(reason or exc).__name__})") from None
    if len(body) > MAX_RESPONSE:
        raise ValueError("Spotify response is too large")
    return status, received, body


def wait(seconds, cancelled):
    end = time.monotonic() + seconds
    while True:
        if cancelled():
            raise Cancelled("Cancelled")
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(0.25, left))


def secret_text(value):
    return isinstance(value, str) and 0 < len(value) <= 4096 and not CONTROL.search(value) and " " not in value


def exchange(url, headers, cancelled, data=None):
    """request() with bounded retries: Retry-After on 429 and a short backoff on 5xx."""
    limited = failed = 0
    while True:
        if cancelled():
            raise Cancelled("Cancelled")
        status, received, body = request(url, headers, data)
        if status == 429:
            retry = {str(k).lower(): v for k, v in dict(received or {}).items()}.get("retry-after")
            try:
                seconds = max(1, float(retry))
            except (TypeError, ValueError):
                seconds = 1
            if not seconds <= MAX_WAIT:
                shown = f"{seconds:.0f} s" if seconds < 1e6 else "a long time"
                raise ValueError(f"Spotify is rate limiting requests and asks to wait {shown}. Try again after that.")
            if limited == RETRIES:
                raise ValueError("Spotify is rate limiting requests. Try again in a few minutes.")
            limited += 1
            wait(seconds, cancelled)
        elif 500 <= status < 600 and failed < 3:
            failed += 1
            wait(2 ** (failed - 1), cancelled)
        else:
            return status, body


def authorize(credentials, cancelled=lambda: False):
    """Return (bearer token, is_user_token). App tokens stay in memory only."""
    credentials = credentials or credentials_from_env()
    if not isinstance(credentials, dict) or not credentials:
        raise SetupError(SETUP)
    token = credentials.get("token")
    if token:
        if not secret_text(token):
            raise SetupError("The Spotify access token is malformed. Set SPOTIFY_ACCESS_TOKEN again.")
        return token, True
    client, secret = credentials.get("client_id"), credentials.get("client_secret")
    if not secret_text(client) or not secret_text(secret):
        raise SetupError(SETUP)
    basic = base64.b64encode(f"{client}:{secret}".encode()).decode()
    status, body = exchange(TOKEN_URL, {"Authorization": f"Basic {basic}",
                                        "Content-Type": "application/x-www-form-urlencoded"},
                            cancelled, b"grant_type=client_credentials")
    if status in (400, 401, 403):
        raise SetupError("Spotify rejected the client ID or secret. Check SPOTIFY_CLIENT_ID and "
                         "SPOTIFY_CLIENT_SECRET against your app at https://developer.spotify.com/dashboard.")
    if status != 200:
        raise ValueError(f"Spotify sign-in failed (HTTP {status})")
    token = decode(body).get("access_token")
    if not secret_text(token):
        raise ValueError("Spotify sign-in returned no access token")
    return token, False


def decode(body):
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        raise ValueError("Spotify returned an unexpected response")
    return data


def get(path, auth, cancelled, playlist=False, unsupported=()):
    """Decoded API object; None when the status is in `unsupported` (endpoint fallback)."""
    token, user = auth
    status, body = exchange(API + path, {"Authorization": f"Bearer {token}", "Accept": "application/json"}, cancelled)
    if status == 200:
        return decode(body)
    if status in unsupported:
        return None
    if status == 401 and user:
        raise SetupError("The Spotify access token is invalid or expired. Set a fresh SPOTIFY_ACCESS_TOKEN, "
                         "or use SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET for public playlists.")
    if status == 401:
        raise SetupError("Spotify rejected the app credentials. Check SPOTIFY_CLIENT_ID and "
                         "SPOTIFY_CLIENT_SECRET at https://developer.spotify.com/dashboard.")
    if status == 403 and playlist and user:
        raise ValueError("This access token may not read the playlist. Use a token with the "
                         "playlist-read-private scope or import an offline CSV/JSON export.")
    if status in (403, 404) and playlist:
        raise ValueError(PRIVATE)
    if status == 404:
        raise ValueError("Spotify track not found")
    raise ValueError(f"Spotify request failed (HTTP {status})")


def duration(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return 0
    return int(value) if 0 < value <= MAX_DURATION else 0


def track(item, strict=False):
    """Reduce an API or file object to the minimal Track, or None when it is not a usable track.
    strict (API rows) also requires an artist, which excludes episodes and removed entries."""
    if not isinstance(item, dict):
        return None
    for nested in ROUTES.values():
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
    names = [name for name in names if name]
    if strict and not names:
        return None
    return {"title": title, "artists": names, "duration_ms": duration(length),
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


def fetch(url, credentials=None, cancelled=lambda: False, progress=None):
    kind, ident = parse_url(url)
    auth = authorize(credentials, cancelled)
    if kind == "track":
        found = track(get(f"/tracks/{ident}", auth, cancelled), strict=True)
        if not found:
            raise ValueError("This Spotify link is not a music track")
        if progress:
            progress(1, 1)
        return {"kind": kind, "id": ident, "name": found["title"], "total": 1, "tracks": [found]}
    tracks, offset, known, more, route = [], 0, 0, False, "items"
    while True:
        query = f"/playlists/{ident}/{route}?limit={PAGE}&offset={offset}&fields={FIELDS.format(ROUTES[route])}"
        fallback = (400, 404) if route == "items" and not offset else ()
        page = get(query, auth, cancelled, playlist=True, unsupported=fallback)
        if page is None:
            route = "tracks"
            continue
        rows, known = page.get("items"), max(known, count(page.get("total")))  # largest total seen so far
        if not isinstance(rows, list) or len(rows) > PAGE:
            raise ValueError("Spotify returned an unexpected response")
        if not rows and (more or page.get("next") or offset < known):
            raise ValueError("Spotify returned an incomplete playlist; try again")
        offset += len(rows)  # rows received, including unavailable ones, so nothing is skipped
        if offset > MAX_TRACKS:
            raise ValueError(f"Playlist has more than {MAX_TRACKS} tracks; split it or import a file")
        tracks += [found for found in (track(row, strict=True) for row in rows) if found]
        more = bool(rows) and (bool(page.get("next")) or offset < known)
        total = max(known, offset + 1) if more else offset
        if progress:
            progress(offset, total)
        if not more:
            break
    if not tracks:
        raise ValueError("No tracks found in this Spotify playlist")
    return {"kind": kind, "id": ident, "name": "Spotify playlist", "total": len(tracks), "tracks": tracks}


def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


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
    return [part for part in (clean(p) for p in text.split(";" if ";" in text else ",")) if part]


def delimiter(text):
    first = text.split("\n", 1)[0]
    return max(",;\t", key=first.count)


def columns(cells):
    """Map the Track fields to the columns of a CSV header row, by the names in COLUMNS."""
    header = [re.sub(r"[^a-z0-9]", "", cell.lower()) for cell in cells]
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
        for row in rows:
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
    return {"kind": "file", "id": ident, "name": name or clean(path.stem) or "Imported playlist",
            "total": len(tracks), "tracks": tracks}
