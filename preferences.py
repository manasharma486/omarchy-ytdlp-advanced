"""Portable media choices and retained queue statistics. This module never starts a job."""
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import extras

# Keep this in sync with the projection in Preferences.qml. Exclude local paths,
# authentication, callbacks, external services, background actions and bulk jobs.
SAFE = frozenset("""
mode quality audio_format audio_bitrate speed fragments connections rate max_filesize
codec container fps dynamic_range audio_language languages sub_format sub_source
write_subs embed_subs embed_metadata embed_thumbnail embed_chapters
""".split())
MODES = "video video-only audio subtitles transcript thumbnail metadata".split()
VERSION = "madn.ytdlp/presets-1"
LIMIT = 512 * 1024
MAX_ITEMS = 128
NAME = re.compile(r"[\w .-]{1,64}")
DOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def domain(host):
    if not isinstance(host, str) or len(host) > 253:
        raise ValueError("Invalid host")
    host = host.lower().removesuffix(".")
    if not all(DOMAIN.fullmatch(label) for label in host.split(".")):
        raise ValueError("Use an exact host name without a port or path")
    return host


def portable(options, strict=False):
    if not isinstance(options, dict) or (strict and not options.keys() <= SAFE):
        raise ValueError("Only portable media settings are allowed")
    result = {k: v for k, v in options.items() if k in SAFE}
    if not result:
        return {}
    # Never allow a hidden field (e.g. languages in video mode) to carry free text.
    for key, pattern in (("audio_language", r"[a-zA-Z0-9-]{1,32}"),
                         ("languages", r"[a-zA-Z0-9_]+(?:-[a-zA-Z0-9_]+)*(?:, *[a-zA-Z0-9_-]+)*")):
        if result.get(key) and not re.fullmatch(pattern, result[key]):
            raise ValueError("Invalid language selection")
    extras.validate("https://example.org/", result)
    return result


def items(group, values, strict=False):
    if not isinstance(values, dict) or len(values) > MAX_ITEMS:
        raise ValueError("Use up to 128 entries per section")
    result = {}
    for key, value in values.items():
        if group == "sites":
            key = domain(key)
        if (not NAME.fullmatch(key) and group != "sites") or not key.strip() or key in result:
            raise ValueError("Invalid or repeated preset name")
        if key in ("__proto__", "constructor", "prototype"):
            raise ValueError("Reserved name")
        clean = portable(value, strict)
        if clean:
            result[key] = clean
        elif strict:
            raise ValueError("Empty preset")
    return result


def backup(data):
    return {"schema": VERSION, **{key: items(key, data.get(key, {})) for key in ("sites", "presets")}}


def checked_path(value):
    path = Path(value)
    if not path.is_absolute() or path.suffix.lower() != ".json":
        raise ValueError("Choose an absolute JSON file path")
    return path


def export_to(value):
    path = checked_path(value)
    with extras.store() as data:
        payload = backup(data)
        omitted = sum(len(data.get(k, {})) - len(payload[k]) for k in ("sites", "presets"))
    raw = json.dumps(payload, allow_nan=False, indent=2).encode()
    if len(raw) > LIMIT:
        raise ValueError("Configuration exceeds 512 KiB")
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as output:
        output.write(raw)
    return dict(presets=len(payload["presets"]), sites=len(payload["sites"]), omitted=omitted)


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate setting")
    return obj


def import_from(value, preview, expected=None):
    path = checked_path(value)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Choose a regular file")
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("Configuration exceeds 512 KiB")
    digest = hashlib.sha256(raw).hexdigest()
    if expected and digest != expected:
        raise ValueError("File changed since preview. Review the file again.")
    payload = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(payload, dict) or set(payload) != {"schema", "sites", "presets"}
            or payload["schema"] != VERSION):
        raise ValueError("Unsupported configuration file")
    sections = {key: items(key, payload[key], strict=True) for key in ("sites", "presets")}
    result = {"skipped": 0, "digest": digest}
    with extras.store() as data:
        for key, values in sections.items():
            existing = data.get(key, {})
            occupied = extras.available_presets(data) if key == "presets" else existing
            new = {k: v for k, v in values.items() if k not in occupied}
            result[key] = len(new)
            result["skipped"] += len(values) - len(new)
            if len(existing) + len(new) > MAX_ITEMS:
                raise ValueError("Import exceeds 128 entries in a section")
            if not preview:
                data.setdefault(key, {}).update(new)
    return result


def sites(host=None, options=None):
    with extras.store() as data:
        current = items("sites", data.get("sites", {}), strict=True)
        if host:
            name = domain(host)
            if options is None:
                current.pop(name, None)
            else:
                current[name] = portable(options, strict=True)
            data["sites"] = items("sites", current, strict=True)
        return {"sites": current}


def history():
    db_path = extras.state() / "jobs.db"
    if not db_path.is_file():
        return []
    # Read only aggregate fields. Opening Preferences must not restart a worker.
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone():
            return []
        return db.execute("""
            SELECT json_extract(data,'$.status'),json_extract(data,'$.finished'),
                   json_extract(data,'$.started'),json_extract(data,'$.options.mode'),
                   json_extract(data,'$.path'),json_extract(data,'$.paths'),json_extract(data,'$.output_bytes')
            FROM jobs WHERE json_valid(data)
            AND json_extract(data,'$.status') IN ('completed','cancelled','failed')
            ORDER BY json_extract(data,'$.finished') DESC LIMIT 200
        """).fetchall()


def report(days):
    if days not in (7, 30, 90):
        raise ValueError("Use 7, 30 or 90 days")
    first = date.today() - timedelta(days=days - 1)
    daily = [0] * days
    counts, modes = Counter(), Counter()
    completed = []
    durations = []
    for status, finished, started, mode, path, paths, total in history():
        try:
            index = (datetime.fromtimestamp(finished).date() - first).days
        except (TypeError, OverflowError, OSError, ValueError):
            continue
        if not 0 <= index < days:
            continue
        counts[status] += 1
        if status != "completed":
            continue
        daily[index] += 1
        modes[mode if mode in MODES else "video"] += 1
        if isinstance(started, (int, float)) and 0 < started <= finished:
            durations.append(finished - started)
        completed.append(dict(status=status, created=finished, options={"mode": mode},
                              path=path, paths=json.loads(paths) if paths else [], output_bytes=total))
    size = extras.stats(completed)["output_bytes"]
    return {"daily": daily, "first": first.isoformat(), "last": date.today().isoformat(),
            "counts": counts, "total": sum(counts.values()), "modes": modes.most_common(),
            "average": sum(durations) / len(durations) if durations else 0, "bytes": size}


def run():
    parser = extras.Parser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    commands.add_parser("sites")
    commands.add_parser("report").add_argument("days", type=int)
    add = commands.add_parser("set")
    add.add_argument("host")
    add.add_argument("options")
    commands.add_parser("forget").add_argument("host")
    for cmd in ("export", "preview", "import"):
        sub = commands.add_parser(cmd)
        sub.add_argument("file")
        if cmd == "import":
            sub.add_argument("--expected")
    args = parser.parse_args()
    if args.cmd == "report":
        return report(args.days)
    if args.cmd == "export":
        return export_to(args.file)
    if args.cmd in ("preview", "import"):
        return import_from(args.file, preview=args.cmd == "preview", expected=getattr(args, "expected", None))
    if args.cmd == "set":
        return sites(args.host, extras.parse_options(args.options))
    return sites(getattr(args, "host", None))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(json.dumps(run(), allow_nan=False))
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError, OverflowError) as exc:
        print(json.dumps({"error": str(exc)[:256]}))
        sys.exit(1)
