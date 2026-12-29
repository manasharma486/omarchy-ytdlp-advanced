"""Bulk queue input, local history search and speed monitoring."""
from collections import deque
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import time

import download
import jobs
from main import Parser, default_dest


def read_urls(stream):
    data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError("Input exceeds 1 MiB")
    entries = []
    for number, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        url = line.strip()
        if url and not url.startswith("#"):
            entries.append((number, url))
    if not 1 <= len(entries) <= 500:
        raise ValueError("Provide 1 to 500 URLs, one per line")
    return entries


def disk(dest=None):
    path = Path(dest or default_dest()).expanduser().resolve()
    existing = path
    while not existing.exists():
        existing = existing.parent
    if not existing.is_dir():
        raise ValueError("Destination must be a directory")
    usage = shutil.disk_usage(existing)
    return {"destination": str(path), "free_bytes": usage.free, "total_bytes": usage.total}


def enqueue(entries, options, dry_run=False, duplicates=False, min_free_mib=0):
    options = {"dest": default_dest(), **options} if "dest" not in options else options
    if min_free_mib < 0:
        raise ValueError("Minimum free space must be nonnegative")
    for number, url in entries:
        try:
            download.build_args(url, options)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Line {number}: {exc}") from exc
    info = disk((options.get("dest") or "").strip())
    if info["free_bytes"] < max(1, min_free_mib * 1024 * 1024):
        raise ValueError("Insufficient free space in destination")
    seen = set()
    if not duplicates:
        # All incoming URLs share the same options. Retain only relevant
        # matches, never all stored options or paths from a legacy queue.
        incoming = {url for _, url in entries}
        signature = json.dumps(options, sort_keys=True, allow_nan=False)
        for job in jobs.iter_jobs():
            if (job["status"] in {"queued", "running", "paused", "completed"}
                    and job["url"] in incoming
                    and json.dumps(job["options"], sort_keys=True, allow_nan=False) == signature):
                seen.add(job["url"])
    selected, skipped, ids = [], [], []
    for number, url in entries:
        if not duplicates and url in seen:
            skipped.append(number)
            continue
        seen.add(url)
        selected.append((number, url))
    if not dry_run and selected:
        ids = jobs.dispatch("add_batch", urls=[url for _, url in selected], options=options)
    return dict(info, dry_run=dry_run, accepted=len(selected), skipped_lines=skipped, ids=ids)


def search(query="", status=None):
    term = query.casefold()
    matches = []
    for job in jobs.iter_jobs():
        if job["status"] not in jobs.TERMINAL or (status and status != job["status"]):
            continue
        if any(term in str(job.get(k, "")).casefold() for k in ("id", "title", "url", "path")):
            matches.append({k: job.get(k) for k in ("id", "title", "status", "path", "finished")})
    return matches


def watch(interval=1, count=0):
    if not 0.5 <= interval <= 60 or count < 0:
        raise ValueError("Choose an interval of 0.5 to 60 seconds and a nonnegative count")
    rates = deque(maxlen=40)
    samples = 0
    while True:
        active = speed = 0
        for job in jobs.iter_jobs():
            if job["status"] == "running":
                active += 1
                speed += max(0, job.get("speed_bps") or 0)
        rates.append(speed)
        peak = max(1, max(rates))
        bars = "".join("▁▂▃▄▅▆▇█"[round(7 * (n / peak))] for n in rates)
        print(f"{active} active  {rates[-1] / 1048576:.2f} MiB/s  {bars}", flush=True)
        samples += 1
        if samples == count:
            return
        time.sleep(interval)


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="cmd", required=True)
    queue = commands.add_parser("import")
    queue.add_argument("file", nargs="?", default="-")
    queue.add_argument("--options", default="{}")
    queue.add_argument("--dry-run", action="store_true")
    queue.add_argument("--duplicates", action="store_true")
    queue.add_argument("--min-free-mib", type=int, default=0)
    history = commands.add_parser("search")
    history.add_argument("query", nargs="?", default="")
    history.add_argument("--status", choices=jobs.TERMINAL)
    commands.add_parser("disk").add_argument("dest", nargs="?")
    monitor = commands.add_parser("watch")
    monitor.add_argument("--interval", type=float, default=1)
    monitor.add_argument("--count", type=int, default=0)
    args = parser.parse_args()
    if args.cmd == "watch":
        return watch(args.interval, args.count)
    if args.cmd == "search":
        result = search(args.query, args.status)
    elif args.cmd == "disk":
        result = disk(args.dest)
    else:
        if args.file == "-":
            entries = read_urls(sys.stdin.buffer)
        else:
            with open(args.file, "rb") as stream:
                entries = read_urls(stream)
        result = enqueue(entries, json.loads(args.options), args.dry_run, args.duplicates, args.min_free_mib)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError, TypeError, OSError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}))
        sys.exit(1)
