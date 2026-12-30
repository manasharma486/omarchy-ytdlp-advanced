"""Typed, shell-free yt-dlp arguments shared by the queue and inspector."""
import datetime
import os
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit


def _text(value, key, limit=1024):
    if not isinstance(value, str) or len(value) > limit or re.search(r'[\x00-\x1f\x7f\ud800-\udfff]', value):
        raise ValueError(f"Invalid {key}")
    return value.strip()


def _url(url, schemes=("http", "https")):
    url = _text(url, "URL", 16384)
    try:
        p = urlsplit(url)
        valid = (p.scheme in schemes and p.hostname and p.username is None and
                 p.port != 0 and not re.search(r'[\s\\]', url))
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("Expected a valid URL without embedded credentials")
    return url


SPOTIFY_REFUSED = ("Spotify links cannot be downloaded. Paste one Spotify playlist or track link "
                   "on its own to import it with Exportify.")


def _refuse_spotify(url):
    """No request ever goes to Spotify, so its links never become downloader arguments."""
    text = url.strip().lower() if isinstance(url, str) else ""
    try:
        host = urlsplit(text).hostname or ""
    except ValueError:
        host = ""
    try:
        # The downloader sends the IDNA form: full-width letters and ideographic dots name the same host.
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    host = host.rstrip(".")
    if (text.startswith("spotify:") or host in ("spotify.com", "spotify.link")
            or host.endswith((".spotify.com", ".spotify.link"))):
        raise ValueError(SPOTIFY_REFUSED)


class Options(dict):
    def text(self, key, default="", limit=1024):
        return _text(self.get(key) or default, key, limit)

    def choice(self, key, choices):
        values = choices.split()
        v = self.text(key, values[0])
        if v not in values:
            raise ValueError(f"Invalid {key}")
        return v

    def match(self, key, pattern, default=""):
        value = self.text(key, default)
        if not re.fullmatch(pattern, value):
            raise ValueError(f"Invalid {key}")
        return value

    def number(self, key, low, high, default=None):
        val = self.get(key)
        val = default if val in (None, "") else val
        if not re.fullmatch(r'[0-9]{1,10}', str(val)) or not low <= int(val) <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
        return str(int(val))

    def path(self, key, default=""):
        path = self.text(key, default, 4096)
        if not os.path.isabs(path) or "$" in path:
            raise ValueError(f"Expected absolute {key} path without environment variables")
        return path


_BOOLEAN = frozenset("""
playlist live_from_start live reverse playlist_reverse normalize write_subs embed_subs
embed_metadata embed_thumbnail embed_chapters split_chapters auto_recover inhibit_sleep
""".split())
_NUMBER = frozenset("""
quality fps fragments audio_bitrate retries connections min_duration max_duration
duration wait_for_video max_downloads sleep sleep_max
""".split())
_FIELDS = _BOOLEAN | _NUMBER | frozenset("""
mode audio_format dest speed engine browser profile languages sub_format sub_source
playlist_items section codec container rate archive
format_id audio_language max_filesize cookies_file chunk_size throttled_rate
sponsorblock organize dynamic_range filename overwrite
dateafter datebefore title_contains proxy referer
user_agent headers completion
""".split())


def _validate(o):
    for key, value in o.items():
        if key not in _FIELDS:
            raise ValueError("Unknown download option")
        if key in _BOOLEAN:
            if type(value) is not bool:
                raise ValueError(f"Expected boolean for {key}")
        elif key != "headers" and not (key in _NUMBER and type(value) is int):
            _text(value, key, 4096)
    for key, choices in {
        "engine": "system stable nightly master pinned custom",
        "completion": "none notify folder",
        "audio_format": "keep mp3 m4a aac opus flac wav vorbis alac",
        "sub_format": "srt vtt ass lrc best", "sub_source": "both manual auto",
        "codec": "auto best av1 av01 vp9 vp09 h264 avc h265 hevc",
        "container": "auto best keep mp4 mkv webm mov",
        "dynamic_range": "sdr hdr", "sponsorblock": "off mark remove"
    }.items():
        o.choice(key, choices)
    for key, lower, upper in [
        ("connections", 1, 16), ("duration", 1, 31536000), ("audio_bitrate", 8, 1024),
        ("wait_for_video", 1, 86400), ("max_downloads", 1, 100000),
        ("min_duration", 0, 31536000), ("max_duration", 0, 31536000)
    ]:
        if o.get(key, "") != "":
            o.number(key, lower, upper)
    if o.get("quality") not in (None, "", "best"):
        o.number("quality", 1, 16384)
    if o.get("fps") not in (None, "", "auto", "best"):
        o.number("fps", 1, 480)
    for key in ("languages", "playlist_items", "section"):
        if o.get(key):
            o[key] = ",".join(part.strip() for part in o[key].split(","))
    if o.get("mode") and o["mode"] != o["mode"].strip():
        raise ValueError("Invalid mode")
    if o.get("engine") and o["engine"] != o["engine"].strip():
        raise ValueError("Invalid engine")
    if o.get("profile") and not o.get("browser"):
        raise ValueError("Choose a browser before setting a profile")


def _runtime():
    for name in ("deno", "node"):
        binary = shutil.which(name)
        if not binary:
            shim = Path.home() / ".local/share/mise/shims" / name
            if shim.is_file() and os.access(shim, os.X_OK):
                binary = str(shim)
        if binary:
            return ["--js-runtimes", name + ":" + os.path.abspath(binary)]
    return []


def _common(url, options):
    if not isinstance(options, dict):
        raise ValueError("Options must be an object")
    o = Options(options)
    _validate(o)
    _refuse_spotify(url)
    url = _url(url)
    a = ["--ignore-config", "--no-plugin-dirs", "--no-colors", "--socket-timeout", "30"]
    a += _runtime()
    if o.get("browser") and o.get("cookies_file"):
        raise ValueError("Choose a browser or a cookies file, never both")
    if o.get("browser"):
        browser = o.choice("browser", "firefox chromium chrome brave edge opera vivaldi")
        if o.get("profile"):
            profile = o.match("profile", r'[\w][\w. -]{0,126}')
            browser += ":" + profile
        a += ["--cookies-from-browser", browser]
    if o.get("cookies_file"):
        path = o.path("cookies_file")
        if not os.path.isfile(path) or os.path.islink(path):
            raise ValueError("Missing cookie file")
        a += ["--cookies", path]
    if o.get("proxy"):
        a += ["--proxy", _url(o["proxy"], ("http", "https", "socks4", "socks5", "socks5h"))]
    if o.get("referer"):
        a += ["--referer", _url(o["referer"])]
    if o.get("user_agent"):
        a += ["--user-agent", o.match("user_agent", r'[^-].*')]
    headers = o.get("headers", {})
    if not isinstance(headers, dict) or len(headers) > 12:
        raise ValueError("Expected a small map of HTTP headers")
    for name, val in headers.items():
        if (name != _text(name, "header") or not re.fullmatch(r'[a-zA-Z][a-zA-Z0-9-]{0,62}', name) or
                name.lower() in {"host", "cookie", "authorization", "proxy-authorization",
                                 "content-length", "transfer-encoding", "connection"}):
            raise ValueError("Unsupported HTTP header")
        a += ["--add-headers", f"{name}:{_text(val, 'header value')}"]
    a += ["--yes-playlist" if o.get("playlist") else "--no-playlist"]
    return url, o, a


def inspect_args(url, options):
    url, o, a = _common(url, options)
    _download(o, [])
    return a + ["--dump-single-json", "--simulate", "--ignore-no-formats-error",
                "--playlist-items", "1", "--", url]


def _transfer(o, a):
    speed = o.choice("speed", "auto balanced fast turbo recovery")
    auth = bool(o.get("browser") or o.get("cookies_file"))
    n = int(o.number("fragments", 1, 16, dict(auto=4, balanced=4, fast=8, turbo=8, recovery=2)[speed]))
    retries = "infinite" if o.get("retries") == "infinite" else o.number("retries", 0, 100, 10)
    a += ["--continue", "-N", str(min(2, n) if auth else n),
          "--retries", retries, "--fragment-retries", retries, "--retry-sleep", "http:exp=1:20",
          "--retry-sleep", "fragment:exp=1:20", "--abort-on-unavailable-fragments"]
    for key, flag, fallback in (("rate", "--limit-rate", ""), ("max_filesize", "--max-filesize", ""),
                                ("chunk_size", "--http-chunk-size", "1M"),
                                ("throttled_rate", "--throttled-rate", "100K")):
        if o.get(key) or (fallback and speed == "recovery"):
            a += [flag, o.match(key, r'[1-9]\d{0,9}(?:\.\d{1,3})?[kKmMgGtT]?', fallback)]
    if (speed in {"auto", "turbo"} and not auth and not o.get("chunk_size")
            and not o.get("throttled_rate") and not o.get("live") and not o.get("live_from_start")
            and not o.get("duration") and not o.get("section") and shutil.which("aria2c")):
        connections = o.number("connections", 1, 16, 16 if speed == "turbo" else 4)
        a += ["--downloader", "http,https:aria2c", "--downloader", "dash,m3u8:native",
              "--downloader-args", f"aria2c:-x {connections} -s {connections} -j 1 -k 1M"]
    if auth or o.get("playlist") or o.get("sleep") or o.get("sleep_max"):
        low = max(5 if auth else 0, int(o.number("sleep", 0, 86400, 5)))
        high = o.number("sleep_max", low, 86400, max(low, 10))
        a += ["--sleep-requests", "0.75", "--sleep-subtitles", "5",
              "--sleep-interval", str(low), "--max-sleep-interval", high]


def _seconds(stamp):
    value = 0
    for i, part in enumerate(stamp.split(":")):
        if i and float(part) >= 60:
            raise ValueError("Time components after a colon must be under 60")
        value = value * 60 + float(part)
    return value


def _filters(o, a):
    # --no-playlist alone does not bound playlist-only links such as channel URLs.
    if not o.get("playlist"):
        a += ["--playlist-items", "1"]
    if o.get("playlist_items"):
        if not o.get("playlist"):
            raise ValueError("Enable playlist mode to choose items")
        item = r'[1-9]\d{0,8}(?:-[1-9]\d{0,8}|:[1-9]\d{0,8}(?::[1-9]\d{0,8})?)?'
        a += ["--playlist-items", o.match("playlist_items", f"{item}(?:,{item})*")]
    if o.get("archive"):
        archive = Path(o.path("archive"))
        if archive.is_symlink() or (archive.exists() and not archive.is_file()):
            raise ValueError("Archive must be a regular file")
        # User archives may contain a video without its subtitles. Subscriptions
        # have a private, per-rule archive created by extras.make_rule.
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "madn.ytdlp"
        rule_archive = archive.parent == state and re.fullmatch(r"archive-[0-9a-f]{16}\.txt", archive.name)
        if o.get("mode") not in ("subtitles", "transcript", "thumbnail", "metadata"):
            a += ["--download-archive", str(archive)]
        elif rule_archive:
            a += ["--download-archive", str(archive), "--force-write-archive"]
    if o.get("playlist_reverse") or o.get("reverse"):
        a += ["--playlist-reverse"]
    if o.get("max_downloads"):
        a += ["--max-downloads", o.number("max_downloads", 1, 100000)]
    if o.get("min_duration") and o.get("max_duration") and int(o["min_duration"]) > int(o["max_duration"]):
        raise ValueError("Minimum duration exceeds maximum duration")
    if o.get("datebefore") and o.get("dateafter") and o["datebefore"] < o["dateafter"]:
        raise ValueError("Start date follows end date")
    for key in ("dateafter", "datebefore"):
        if o.get(key):
            date = o.match(key, r'[0-9]{8}')
            datetime.datetime.strptime(date, "%Y%m%d")
            a += ["--" + key, date]
    conditions = []
    if o.get("title_contains"):
        if o.text("title_contains").endswith("\\"):
            raise ValueError("Title filter cannot end in a backslash")
        literal = o.text("title_contains").replace("&", r"\&").replace('"', r'\"')
        conditions.append(f'title*="{literal}"')
    for key, op in (("min_duration", ">="), ("max_duration", "<=")):
        if o.get(key):
            conditions.append("duration" + op + o.number(key, 0, 31536000))
    if conditions:
        a += ["--match-filters", " & ".join(conditions)]
    if o.get("live_from_start"):
        if o.get("section") or o.get("duration"):
            raise ValueError("Live from start cannot be combined with a duration or clip")
        a += ["--live-from-start"]
    if o.get("wait_for_video"):
        a += ["--wait-for-video", o.number("wait_for_video", 1, 86400)]
    if o.get("duration"):
        if o.get("section"):
            raise ValueError("Choose recording duration or time ranges")
        a += ["--download-sections", "*0-" + o.number("duration", 1, 31536000)]
    if o.get("section"):
        stamp = r'(?:\d{1,5}:){0,2}\d{1,8}(?:\.\d{1,3})?'
        for part in o.text("section").split(","):
            if not re.fullmatch(f"{stamp}-({stamp}|inf)", part, re.ASCII):
                raise ValueError("Use start-end time ranges")
            start, end = part.split("-")
            if _seconds(start) >= _seconds(end):
                raise ValueError("Each time range must end after its start")
            a += ["--download-sections", "*" + part]


def _subtitles(o, a, mode):
    source = o.choice("sub_source", "both manual auto")
    if source != "auto":
        a += ["--write-subs"]
    if source != "manual":
        a += ["--write-auto-subs"]
    langs = o.match("languages", r'[a-zA-Z0-9_-]+(?:,[a-zA-Z0-9_-]+)*', "en")
    if langs.startswith("-"):
        raise ValueError("Expected subtitle languages")
    a += ["--sub-langs", "all,-live_chat" if langs == "all" else langs]
    fmt = "vtt" if mode == "transcript" else o.choice("sub_format", "srt vtt ass lrc best")
    if mode in ("video", "video-only") and o.get("embed_subs") and o.text("container") == "webm":
        fmt = "vtt"
    if fmt != "best":
        a += ["--sub-format", fmt + "/best", "--convert-subs", fmt]
    if o.get("embed_subs") and mode in ("video", "video-only"):
        a += ["--embed-subs"]


def _container(o, mode):
    if mode == "audio":
        return ""
    target = o.text("container")
    if target in ("", "auto", "best", "keep"):
        return "mkv" if o.get("embed_subs") or o.get("embed_thumbnail") else ""
    codec = o.text("codec")
    if target == "webm" and codec in ("avc", "h264", "h265", "hevc"):
        raise ValueError("WebM requires VP8, VP9 or AV1 video")
    if target == "mov" and codec in ("vp9", "vp09", "av1", "av01"):
        raise ValueError("Choose H.264 or H.265 for MOV")
    if target == "webm" and o.get("embed_thumbnail"):
        raise ValueError("Choose MKV or MP4 to embed cover art")
    return target


def _selector(o, mode, container):
    # Constrain both halves of a merge as well as single-file fallbacks.
    video, audio = {
        "webm": ("[vcodec~='^(?:vp0?[89]|av0?1)']", "[acodec~='^(?:opus|vorbis)']"),
        "mov": ("[vcodec~='^(?:avc|h26[45]|hevc|hev1|hvc1)']", "[acodec~='^(?:aac|mp4a|alac|mp3|pcm)']"),
    }.get(container, ("", ""))
    if o.get("format_id"):
        if o.get("audio_language"):
            raise ValueError("Select a format ID or audio language")
        selected = o.match("format_id", r'[\w][\w.-]*(?:\+[\w][\w.-]*)?')
        if "+" in selected:
            left, right = selected.split("+")
            return f"{left}{video}+{right}{audio}"
        if mode == "video":
            return f"{selected}{video}[acodec=none]+ba{audio}/{selected}{video}{audio}"
        return selected + video
    if o.get("quality") not in (None, "", "best"):
        video += "[height<=?%s]" % o.number("quality", 1, 16384)
    if mode == "video-only":
        return "bv" + video
    if o.get("audio_language"):
        lang = o.match("audio_language", r'[a-zA-Z0-9-]{1,32}')
        audio += f"[language^=?{lang}]"
    if mode == "audio":
        return f"ba{audio}/b{audio}"
    preferred = "bv" if audio else "bv*"
    return f"{preferred}{video}+ba{audio}/b{video}{audio}"


def _media(o, a, mode):
    if mode in ("subtitles", "transcript", "thumbnail", "metadata"):
        a += ["--skip-download", "--ignore-no-formats-error"]
        if mode == "thumbnail":
            a += ["--write-thumbnail"]
        elif mode == "metadata":
            a += ["--write-info-json", "--clean-info-json"]
        else:
            _subtitles(o, a, mode)
        return
    container = _container(o, mode)
    a += ["-f", _selector(o, mode, container)]
    if mode == "audio":
        fmt = o.choice("audio_format", "keep mp3 m4a aac opus flac wav vorbis alac")
        a += ["-x", "--audio-format", "best" if fmt == "keep" else fmt]
        if o.get("audio_bitrate"):
            a += ["--audio-quality", o.number("audio_bitrate", 8, 1024) + "K"]
        if o.get("normalize"):
            raise ValueError("Normalization requires a separate FFmpeg re-encode")
        if fmt == "wav" and o.get("embed_thumbnail"):
            raise ValueError("Choose an audio format that supports embedded cover art")
    else:
        sort = []
        if o.get("codec") not in (None, "", "auto", "best"):
            codec = o.choice("codec", "av1 av01 vp9 vp09 h264 avc h265 hevc")
            sort.append("vcodec:" + {"av01":"av1", "vp09":"vp9", "avc":"h264", "hevc":"h265"}.get(codec, codec))
        if o.get("fps") not in (None, "", "auto", "best"):
            sort.append("fps:" + o.number("fps", 1, 480))
        if o.get("dynamic_range"):
            sort.append("hdr:dv" if o.text("dynamic_range") == "hdr" else "hdr:sdr")
        if sort:
            a += ["-S", ",".join(sort)]
        if container:
            a += ["--merge-output-format", container, "--remux-video", container]
        if o.get("write_subs") or o.get("embed_subs"):
            _subtitles(o, a, mode)
    for key in ("embed_metadata", "embed_thumbnail", "embed_chapters", "split_chapters"):
        if o.get(key):
            a += ["--" + key.replace("_", "-")]
    sponsor = o.choice("sponsorblock", "off mark remove")
    if sponsor != "off":
        a += ["--sponsorblock-" + sponsor, "sponsor"]


def build_args(url, options):
    url, o, a = _common(url, options)
    _download(o, a)
    return a + ["--", url]


def _download(o, a):
    mode = o.choice("mode", "video video-only audio subtitles transcript thumbnail metadata")
    dest = o.path("dest", str(Path.home() / "Downloads"))
    organize = o.choice("organize", "none channel site date playlist")
    prefix = {"none":"", "channel":"%(channel,uploader)s/", "site":"%(extractor_key)s/",
              "date":"%(upload_date)s/", "playlist":"%(playlist_title)s/"}[organize]
    # The sanitizer may preserve a literal "." or ".." in metadata.
    if prefix:
        prefix = organize.title() + " - " + prefix
    name = "%(title).150B [%(id)s].%(ext)s"
    if o.get("filename"):
        name = o.match("filename", r'(?:[\w .()\[\]-]|%\((?:title|id|channel|uploader|upload_date|playlist_index|playlist_title|ext)\)s)+')
        if name.startswith((".", "-")) or not name.endswith(".%(ext)s"):
            raise ValueError("Use a visible filename ending in .%(ext)s")
    if o.get("section") or o.get("duration"):
        name = name.removesuffix(".%(ext)s") + " [%(section_start)s-%(section_end)s].%(ext)s"
    a += ["--paths", dest, "--output", prefix + name]
    overwrite = o.choice("overwrite", "default skip replace")
    if overwrite != "default":
        a += ["--no-overwrites" if overwrite == "skip" else "--force-overwrites"]
    _transfer(o, a)
    _filters(o, a)
    _media(o, a, mode)
