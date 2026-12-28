#!/usr/bin/env python3
"""Local scheduling and history tools for the madn.ytdlp queue."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
UNIT = "madn-ytdlp-schedule"


def state():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    target = base / "madn.ytdlp"
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    target.chmod(0o700)
    return target


def write_file(path, text):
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
    with (state() / "automation.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        original = path.read_text() if path.exists() else ""
        data = json.loads(original) if original else {"presets": {}, "rules": {}}
        yield data
        payload = json.dumps(data, allow_nan=False)
        if not path.exists() or path.read_text() != payload:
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


def process(rule, now, data, force=False):
    if not force and (not rule["enabled"] or rule["next"] is None or rule["next"] > now):
        return False
    if rule["network"] and not connected(rule["network"]):
        rule["error"] = "Waiting for selected network"
        return False
    retry = False
    enabled = rule["enabled"]
    try:
        if rule["last_job"]:
            previous = next((job for job in queue("list") if job["id"] == rule["last_job"]), {})
            if previous.get("status") in ("queued", "running", "paused"):
                rule["error"] = "Previous job still active" if force or rule["every"] else ""
                return False
            if not force and rule["kind"] == "record":
                if previous.get("status") != "failed" or not rule.get("reconnect"):
                    rule.update(enabled=False, next=None, error="")
                    return False
                retry = True

        # Queue and scheduler state are separate. Leave an explicit, disabled
        # checkpoint if the process dies after submission but before saving the ID.
        rule.update(enabled=False, error="Submission interrupted. Check queue before resuming.")
        write_file(state() / "automation.json", json.dumps(data, allow_nan=False))
        if retry:
            job = queue("retry", rule["last_job"])
            rule["reconnect"] -= 1
        else:
            job = enqueue(rule["url"], rule["options"])
        rule.update(last_job=job["id"], error="", enabled=enabled)
        if rule["every"]:
            rule["next"] = now + rule["every"]
        elif rule.get("reconnect"):
            rule["next"] = now + 60
        else:
            rule.update(enabled=False, next=None)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, KeyError):
        rule.update(enabled=False, error="Unknown submission result. Check queue before resuming.")
    except (ValueError, OSError, subprocess.SubprocessError):
        # Never put URLs, cookie values or child stderr into journal diagnostics.
        rule.update(enabled=enabled, error="Queue submission failed. Check queue settings and retry.")
        rule["next"] = now + (rule["every"] or 300)
    return True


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
        if job["status"] == "completed" and job.get("path") and job["path"] not in seen:
            path = Path(job["path"])
            try:
                if path.is_file():
                    size += path.stat().st_size
                    seen.add(job["path"])
            except OSError:
                pass
    return dict(total=len(jobs), counts=counts, by_mode=modes, by_day=days,
                output_bytes=size, active_bytes_per_sec=speed)


def unit_files():
    # Escape systemd specifiers and environment expansion in executable arguments.
    def quote(value):
        return json.dumps(str(value), ensure_ascii=False).replace("%", "%%").replace("$", "$$")
    service = f"""[Unit]
Description=Check Omarchy yt-dlp subscriptions and schedules

[Service]
Type=oneshot
ExecStart={quote(sys.executable)} {quote(ROOT / 'extras.py')} tick
ExecStart={quote(sys.executable)} {quote(ROOT / 'engine.py')} update-all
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
    return {UNIT + ".service": service, UNIT + ".timer": timer}


def timer(action):
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user"

    def systemctl(*args, check=True):
        return subprocess.run(["systemctl", "--user", *args], timeout=20, check=check,
                              capture_output=True, text=True)

    name = UNIT + ".timer"
    if action == "install":
        root.mkdir(parents=True, exist_ok=True)
        for filename, body in unit_files().items():
            write_file(root / filename, body)
        systemctl("daemon-reload")
        systemctl("enable", "--now", name)
    if action == "remove":
        if (root / name).exists():
            systemctl("disable", "--now", name)
        for filename in unit_files():
            (root / filename).unlink(missing_ok=True)
        systemctl("daemon-reload")
    check = systemctl("is-active", name, check=False)
    return {"active": check.returncode == 0, "installed": (root / name).is_file(),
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
        return stats(queue("list"))
    if action == "timer":
        return timer(args.operation)
    with store() as data:
        now = int(time.time())
        presets, rules = data["presets"], data["rules"]
        if action in ("save", "forget", "presets"):
            if action == "save":
                if not re.fullmatch(r"[\w .-]{1,64}", args.name) or not args.name.strip():
                    raise ValueError("Invalid preset name")
                opts = parse_options(args.options)
                validate("https://example.org/", opts)
                presets[args.name] = opts
            elif action == "forget":
                presets.pop(args.name, None)
            return presets
        if action == "list":
            return list(rules.values())
        if action == "tick":
            return [{"id": r["id"], "error": r["error"]} for r in rules.values() if process(r, now, data)]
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
        print(json.dumps(execute(parser().parse_args(argv)), allow_nan=False))
    except (ValueError, OSError, KeyError, TypeError, OverflowError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc) if isinstance(exc, ValueError) else "Automation failed. Check settings and user service."}))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
