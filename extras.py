#!/usr/bin/env python3
"""Local scheduling and history tools for the madn.ytdlp queue."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

from local_state import lock_with_timeout, private_directory, private_file

MAX_STATE_BYTES = 4 * 1024 * 1024
ROOT = Path(__file__).resolve().parent
UNIT = "madn-ytdlp-schedule"
UPDATES = "madn-ytdlp-update"


def available_presets(data):
    # Keep built-ins out of portable backups and leave existing user choices intact.
    common = dict(playlist=True, organize="playlist", speed="auto", overwrite="skip",
                  embed_metadata=True, filename="%(playlist_index)s - %(title)s [%(id)s].%(ext)s")
    songs = dict(common, mode="audio", audio_format="mp3", audio_bitrate=320)
    videos = dict(common, mode="video", quality="best")
    defaults = {"Songs": songs, "Videos": videos,
                "Private Songs": dict(songs, browser="chromium"),
                "Private Videos": dict(videos, browser="chromium")}
    hidden = data.get("hidden_presets", [])
    return {k: v for k, v in defaults.items() if k not in hidden} | data["presets"]


def state():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    target = base / "madn.ytdlp"
    private_directory(target)
    return target


def _read_store(path):
    try:
        with private_file(path) as stream:
            raw = stream.read(MAX_STATE_BYTES + 1)
    except FileNotFoundError:
        return None
    if len(raw) > MAX_STATE_BYTES:
        raise ValueError("Scheduler state exceeds 4 MiB")
    return raw.decode("utf-8")


def write_file(path, text):
    if len(text.encode("utf-8")) > MAX_STATE_BYTES:
        raise ValueError("Scheduler state exceeds 4 MiB")
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as f:
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


@contextmanager
def store():
    # Separate from the worker lock. Hold through enqueue to serialize manual and timer checks.
    path = state() / "automation.json"
    with private_file(path.parent / "automation.lock", create=True) as lock:
        lock_with_timeout(lock)
        try:
            source = _read_store(path)
            data = json.loads(source) if source is not None else {"presets": {}, "rules": {}}
            if not isinstance(data, dict) or any(not isinstance(data.get(k), dict)
                                                for k in ("presets", "rules")):
                raise ValueError
            if not isinstance(data.get("hidden_presets", []), list):
                raise ValueError
            # NaN and Infinity are read but cannot be written back. Refuse them here,
            # or every later command would fail on save with an unrelated message.
            json.dumps(data, allow_nan=False)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"Invalid scheduler state in {path}. Restore a backup or move this file aside.") from exc
        yield data
        payload = json.dumps(data, allow_nan=False)
        if _read_store(path) != payload:
            write_file(path, payload)


def queue(*args):
    result = subprocess.run([sys.executable, str(ROOT / "main.py"), *args],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ValueError("Queue command failed. Check download options and queue settings.")
    return json.loads(result.stdout)


def enqueue(url, options):
    return queue("add", url, "--options", json.dumps(options, allow_nan=False))


def validate(url, options):
    from download import build_args
    build_args(url, options.copy())


def parse_options(raw):
    if len(raw) > 32768:
        raise ValueError("Options too large")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON options object")
    json.dumps(value, allow_nan=False)
    return value


def make_rule(args, opts, now):
    rid = secrets.token_hex(8)
    due = now
    if args.at is not None:
        when = datetime.fromisoformat(args.at)
        if when.tzinfo is None:
            if datetime.fromtimestamp(when.timestamp()) != when:
                raise ValueError("This local time does not exist. Include an explicit UTC offset.")
            if when.timestamp() != when.replace(fold=1).timestamp():
                raise ValueError("Ambiguous local time. Include an explicit UTC offset.")
        due = int(when.timestamp())
        if due < now:
            raise ValueError("Choose a future start time")
    interval = None
    if args.action == "subscribe":
        if not 5 <= args.minutes <= 525600 or not 1 <= args.limit <= 1000:
            raise ValueError("Use 5–525600 minutes and 1–1000 playlist entries")
        interval = args.minutes * 60
        opts.update(playlist=True, playlist_items=f"1:{args.limit}",
                    archive=str(state() / f"archive-{rid}.txt"))
    elif args.action == "record":
        opts.update(live=True, playlist=False)
        # A recording is one stream. Playlist choices of the current options do not apply.
        for key in ("playlist_items", "playlist_reverse"):
            opts.pop(key, None)
        opts.setdefault("wait_for_video", 60)
        if args.duration is not None:
            if not 1 <= args.duration <= 31536000:
                raise ValueError("Invalid recording duration")
            opts["duration"] = args.duration
    if args.action == "record" and not 0 <= args.reconnect <= 10:
        raise ValueError("Use 0–10 reconnect attempts")
    if args.network is not None and not re.fullmatch(r"[^\x00-\x1f]{1,256}", args.network):
        raise ValueError("Invalid network name")
    validate(args.url, opts)
    return dict(id=rid, url=args.url, kind=args.action, options=opts, enabled=True,
                next=due, every=interval, last_job=None, error="", network=args.network,
                reconnect=getattr(args, "reconnect", 0))


def connected(name):
    # NetworkManager active connection name, not SSID. Fail closed if it is unavailable.
    try:
        out = subprocess.run(["nmcli", "--escape", "no", "-g", "NAME", "connection",
                              "show", "--active"], check=True, capture_output=True,
                             timeout=5, text=True)
        return name in out.stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return False


def save_state(data):
    write_file(state() / "automation.json", json.dumps(data, allow_nan=False))


def previous_job(rule):
    import jobs
    if rule["kind"] == "subscribe" and rule.get("recovering"):
        # An interrupted submission can have reached the queue without returning
        # its ID. Look up the private archive across all pages before resubmitting.
        archive = rule["options"]["archive"]
        with closing(jobs.iter_jobs()) as rows:
            for job in rows:
                if (job["status"] in ("queued", "running", "paused")
                        and job.get("options", {}).get("archive") == archive):
                    return job
    if rule["last_job"]:
        try:
            return jobs.dispatch("get", job_id=rule["last_job"])
        except ValueError as exc:
            if str(exc) != "No such job":
                raise
            # Completed jobs can leave history before the next scheduled check.
    return {}


def process(rule, now, data, force=False):
    enabled = rule["enabled"]
    original_next = rule["next"]
    if not force and (not enabled or original_next is None or original_next > now):
        return False
    if rule["network"] and not connected(rule["network"]):
        rule["error"] = "Waiting for selected network"
        return False
    opts = rule["options"]
    subscription = rule["kind"] == "subscribe"
    uncertain = False
    retry = False
    try:
        if rule["last_job"] or rule.get("recovering"):
            previous = previous_job(rule)
            if subscription and rule.get("recovering"):
                if previous:
                    rule["last_job"] = previous["id"]
                rule.pop("recovering", None)
            if previous.get("status") in ("queued", "running", "paused"):
                rule["error"] = "Previous job still active" if force or rule["every"] else ""
                return False
            if not force and rule["kind"] == "record":
                if previous.get("status") != "failed" or not rule.get("reconnect"):
                    rule.update(enabled=False, next=None, error="")
                    return False
                retry = True
                if opts.get("duration"):
                    start = min(previous.get("started") or previous.get("created") or now, now)
                    end = rule.setdefault("record_until", start + int(opts["duration"]))
                    # A job stamped by a clock that ran ahead must not lengthen the recording.
                    remaining = min(int(end - now), int(opts["duration"]))
                    if remaining <= 0:
                        rule.update(enabled=False, next=None, error="Recording window ended")
                        return False
                    opts = {**opts, "duration": remaining}

        # A subscription can reconcile the queue by its private archive after interruption.
        # One-shot rules are paused on ambiguous submissions to avoid duplicate work.
        if subscription:
            rule.update(recovering=True, error="Checking previous submission")
            if not force:
                rule["next"] = now + rule["every"]
        else:
            rule.update(enabled=False, error="Submission interrupted. Check queue before resuming.")
        save_state(data)
        uncertain = True
        if retry and not opts.get("duration"):
            job = queue("retry", rule["last_job"])
        else:
            job = enqueue(rule["url"], opts)
        rule.update(last_job=job["id"], error="", enabled=enabled)
        rule.pop("recovering", None)
        if retry:
            rule["reconnect"] -= 1
        else:
            rule.pop("record_until", None)
        if rule["every"]:
            rule["next"] = now + rule["every"]
        elif rule.get("reconnect"):
            rule["next"] = now + 60
        else:
            rule.update(enabled=False, next=None)
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error, subprocess.SubprocessError) as exc:
        ambiguous = uncertain and isinstance(exc, (subprocess.TimeoutExpired, json.JSONDecodeError,
                                                  KeyError, TypeError))
        if ambiguous and not subscription:
            rule.update(enabled=False, error="Unknown submission result. Check queue before resuming.")
        else:
            if uncertain and not ambiguous:
                rule.pop("recovering", None)
            rule.update(enabled=enabled, error="Queue request failed. Check queue settings and retry.")
        rule["next"] = original_next if force else now + (rule["every"] or 300)
    return True


def tick(data, now):
    results = []
    for rid, rule in data["rules"].items():
        try:
            if not isinstance(rule, dict) or rule["id"] != rid or rule["kind"] not in (
                    "schedule", "record", "subscribe") or not isinstance(rule["options"], dict):
                raise ValueError
            # A damaged interval below the allowed five minutes would submit on every check.
            if rule["every"] is not None and (not isinstance(rule["every"], int) or rule["every"] < 300):
                raise ValueError
            changed = process(rule, now, data)
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            # Keep damaged rules for inspection without blocking other work.
            results.append({"id": rid, "error": "Invalid rule in automation.json"})
            continue
        if changed:
            save_state(data)
            results.append({"id": rid, "error": rule["error"]})
    return results


def speed_bytes(value):
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?)(i?)B/s", str(value).strip())
    if not match:
        return 0
    amount, unit, binary = match.groups()
    return int(float(amount) * (1024 if binary else 1000) ** " KMGT".index(unit))


def stats(jobs):
    counts, days, modes = Counter(), Counter(), Counter()
    speed = size = 0
    seen = set()
    for job in jobs:
        counts[job["status"]] += 1
        days[datetime.fromtimestamp(job["created"]).date().isoformat()] += 1
        modes[job["options"].get("mode", "video")] += 1
        if job["status"] == "running":
            speed += int(job.get("speed_bps") or speed_bytes(job.get("speed", "")))
        if job["status"] != "completed":
            continue
        paths = job.get("paths") or [job.get("path")]
        if not job.get("paths") and job.get("output_bytes"):
            size += int(job["output_bytes"])
            continue
        for filename in paths:
            if not filename or filename in seen:
                continue
            path = Path(filename)
            try:
                if path.is_file():
                    size += path.stat().st_size
                    seen.add(filename)
            except OSError:
                pass
    return dict(total=sum(counts.values()), counts=counts, by_mode=modes, by_day=days,
                output_bytes=size, active_bytes_per_sec=speed)


def unit_files():
    # Escape systemd specifiers and environment expansion in executable arguments.
    def quote(value):
        return json.dumps(str(value), ensure_ascii=False).replace("%", "%%").replace("$", "$$")
    env = {
        "PATH": os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p)),
        "XDG_STATE_HOME": str(Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")),
    }
    environment = "Environment=" + " ".join(
        json.dumps(f"{name}={value}", ensure_ascii=False).replace("%", "%%")
        for name, value in env.items())
    service = f"""[Unit]
Description=Check Omarchy yt-dlp subscriptions and schedules

[Service]
Type=oneshot
ExecStart={quote(sys.executable)} {quote(ROOT / 'extras.py')} tick
{environment}
UMask=0077
StandardOutput=null
# main.py spawns a detached worker which must outlive this short check.
KillMode=process
"""
    timer = """[Unit]
Description=Check Omarchy yt-dlp schedules every minute

[Timer]
OnCalendar=*-*-* *:*:00
AccuracySec=5s
Persistent=true

[Install]
WantedBy=timers.target
"""
    update = f"""[Unit]
Description=Check opted-in Omarchy yt-dlp engines

[Service]
Type=oneshot
ExecStart={quote(sys.executable)} {quote(ROOT / 'engine.py')} update-all
{environment}
UMask=0077
StandardOutput=null
TimeoutStartSec=15min
"""
    update_timer = """[Unit]
Description=Check opted-in Omarchy yt-dlp engines hourly

[Timer]
OnStartupSec=2min
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
"""
    return {UNIT + ".service": service, UNIT + ".timer": timer,
            UPDATES + ".service": update, UPDATES + ".timer": update_timer}


@contextmanager
def _unit_folder(root, create, shared=False):
    """Pin the configuration directory. Never traverse linked components.

    A change holds the folder alone and is refused while anything else holds it.
    A read shares it with other reads and waits for a change to finish, so two
    status requests made at the same moment both get an answer.
    """
    if not root.is_absolute() or ".." in root.parts:
        raise ValueError("Use an absolute XDG_CONFIG_HOME without '..'")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    current = os.open("/", flags)
    try:
        for part in root.parts[1:]:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=current)
                except FileExistsError:
                    pass
            try:
                child = os.open(part, flags, dir_fd=current)
            except FileNotFoundError:
                yield None
                return
            os.close(current)
            current = child
        info = os.fstat(current)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError("Expected a user-owned, private systemd unit directory")
        fcntl.flock(current, fcntl.LOCK_SH if shared else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield current
    finally:
        os.close(current)


def _marked(name, body):
    # Detect manual edits even when Python, PATH or the plugin location changed.
    digest = hashlib.sha256(body).hexdigest()
    return f"# Generated by madn.ytdlp for {name} {digest}\n".encode() + body


def _existing_unit(folder, name, expected):
    """Accept our unchanged generated files or a byte-exact legacy unit."""
    conflict = ValueError(f"Refusing to change {name}. Inspect it and move it aside before retrying.")
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=folder)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise conflict from error
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o022):
            raise conflict
        content = source.read(65537)
    body = content.partition(b"\n")[2]
    if len(content) > 65536 or (content != expected and content != _marked(name, body)):
        raise conflict
    return content


def _publish_unit(folder, name, body, previous):
    content = _marked(name, body)
    if content == previous:
        return
    temp = "." + name + "." + secrets.token_hex(16)
    fd = os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(fd)
        if previous is None:
            os.link(temp, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        else:
            if _existing_unit(folder, name, body) != previous:
                raise ValueError(f"{name} changed during setup")
            os.replace(temp, name, src_dir_fd=folder, dst_dir_fd=folder)
            temp = None
    finally:
        if temp:
            os.unlink(temp, dir_fd=folder)


def timer(action):
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user"

    def systemctl(*args, check=True):
        return subprocess.run(["systemctl", "--user", *args], timeout=20, check=check,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if not check else subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, text=True)

    name = UNIT + ".timer"
    with _unit_folder(root, action == "install", action == "status") as folder:
        if folder is None:
            return {"active": False, "installed": False, "status": "unavailable"}
        units = {k: v.encode() for k, v in unit_files().items()}
        if any(len(_marked(k, v)) > 65536 for k, v in units.items()):
            raise ValueError("Systemd unit exceeds 64 KiB. Check PATH and XDG settings.")
        # Validate the entire set before any writes, service actions or removal.
        previous = {k: _existing_unit(folder, k, v) for k, v in units.items()}
        if action == "install":
            for filename, body in units.items():
                _publish_unit(folder, filename, body, previous[filename])
            systemctl("daemon-reload")
            systemctl("enable", "--now", name, UPDATES + ".timer")
        if action == "remove":
            for timer_name in (name, UPDATES + ".timer"):
                if previous[timer_name] is not None:
                    systemctl("disable", "--now", timer_name)
            for filename, body in units.items():
                if previous[filename] is not None:
                    if _existing_unit(folder, filename, body) != previous[filename]:
                        raise ValueError(f"{filename} changed during removal")
                    os.unlink(filename, dir_fd=folder)
            systemctl("daemon-reload")
        check = systemctl("is-active", name, check=False)
        return {"active": check.returncode == 0, "installed": _existing_unit(folder, name, units[name]) is not None,
                "status": check.stdout.strip() or "unavailable"}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parser():
    p = Parser(description=__doc__, allow_abbrev=False)
    commands = p.add_subparsers(dest="action", required=True)
    for action in ("list", "tick", "stats", "presets"):
        commands.add_parser(action)
    commands.add_parser("timer").add_argument("operation", choices=("install", "remove", "status"))
    for action in ("remove", "pause", "resume", "run"):
        commands.add_parser(action).add_argument("id")
    commands.add_parser("forget").add_argument("name")
    save = commands.add_parser("save")
    save.add_argument("name")
    save.add_argument("--options", required=True)
    for action in ("add", "record", "subscribe", "schedule"):
        cmd = commands.add_parser(action)
        cmd.add_argument("url")
        cmd.add_argument("--options", default="{}")
        cmd.add_argument("--preset")
        if action != "add":
            cmd.add_argument("--at", required=action == "schedule", help="ISO 8601 start time")
            cmd.add_argument("--network", help="Require this NetworkManager connection")
        if action == "record":
            cmd.add_argument("--reconnect", type=int, default=0, help="Retry failed recordings 0–10 times")
            cmd.add_argument("--duration", type=int, help="Stop after this many seconds")
        if action == "subscribe":
            cmd.add_argument("--minutes", type=int, default=360)
            cmd.add_argument("--limit", type=int, default=10)
    return p


def execute(args):
    action = args.action
    if action == "stats":
        import jobs
        with closing(jobs.iter_jobs()) as rows:
            return stats(rows)
    if action == "timer":
        return timer(args.operation)
    if action == "add" and args.preset is None:
        return enqueue(args.url, parse_options(args.options))
    with store() as data:
        now = int(time.time())
        presets, rules = available_presets(data), data["rules"]
        if action in ("save", "forget", "presets"):
            if action == "save":
                if not re.fullmatch(r"[\w .-]{1,64}", args.name) or not args.name.strip():
                    raise ValueError("Invalid preset name")
                opts = parse_options(args.options)
                validate("https://example.org/", opts)
                data["presets"][args.name] = opts
            elif action == "forget":
                data["presets"].pop(args.name, None)
                if args.name in available_presets(data):
                    data.setdefault("hidden_presets", []).append(args.name)
            return available_presets(data)
        if action == "list":
            return list(rules.values())
        if action == "tick":
            return tick(data, now)
        if action in ("add", "record", "subscribe", "schedule"):
            if args.preset is not None and args.preset not in presets:
                raise ValueError("Unknown preset")
            opts = {**presets.get(args.preset, {}), **parse_options(args.options)}
            if action == "add":
                return enqueue(args.url, opts)
            rule = make_rule(args, opts, now)
            rules[rule["id"]] = rule
            process(rule, now, data)
            return rule
        if args.id not in rules:
            raise ValueError("Unknown rule")
        rule = rules[args.id]
        if action == "pause":
            rule["enabled"] = False
        elif action == "resume":
            if rule["next"] is None:
                raise ValueError("Already submitted. Use run to submit again.")
            rule["enabled"] = True
        elif action == "run":
            process(rule, now, data, force=True)
        elif action == "remove":
            del rules[args.id]
        return rule


def main(argv=None):
    os.umask(0o077)
    try:
        args = parser().parse_args(argv)
        result = execute(args)
        if args.action == "tick":
            for record in result:
                if record["error"]:
                    print(record["error"], file=sys.stderr)
        print(json.dumps(result, allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, OverflowError, sqlite3.Error, subprocess.SubprocessError) as exc:
        message = str(exc) if isinstance(exc, ValueError) else "Automation failed. Check settings and user service."
        if (sys.argv[1:] if argv is None else argv)[:1] == ["tick"]:
            print(message, file=sys.stderr)
        print(json.dumps({"error": message}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
