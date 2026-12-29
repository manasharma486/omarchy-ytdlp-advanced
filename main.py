"""JSON command interface for the madn.ytdlp panel and integrations."""

import argparse
import heapq
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parse_args():
    parser = Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("--offset", type=int, default=0)
    listing.add_argument("--limit", type=int, default=20)
    listing.add_argument("--section", choices=("all", "queue", "history"), default="all")
    listing.add_argument("--search", default="")
    for name in ("worker", "stats", "clear", "clear-queue", "default-dest"):
        commands.add_parser(name)
    for name in ("pause", "resume", "retry", "cancel", "remove", "take", "open", "folder", "move"):
        action = commands.add_parser(name, allow_abbrev=False)
        action.add_argument("job_id")
        if name == "move":
            action.add_argument("direction", help="up, down or zero-based queued index")
        if name == "retry":
            action.add_argument("--options", help="JSON object merged into the stored options; null removes")
    for name in ("add", "inspect", "settings"):
        action = commands.add_parser(name, allow_abbrev=False)
        if name != "settings":
            action.add_argument("url")
        action.add_argument("--options", default="{}")
    commands.add_parser("folders").add_argument("prefix")
    args = vars(parser.parse_args())
    if args.get("options") is not None:
        options = json.loads(args["options"])
        if not isinstance(options, dict):
            raise ValueError("Options must be a JSON object")
        args["options"] = options
    if "url" in args:
        url = args["url"]
        parsed = urlsplit(url)
        if (parsed.scheme not in ("https", "http") or not parsed.hostname
                or any(c.isspace() or ord(c) < 32 for c in url)):
            raise ValueError("Enter a valid HTTP or HTTPS URL")
    return args


def folders(prefix):
    if len(os.fsencode(prefix)) >= 4096:
        return []
    if prefix == "~":
        prefix = "~/"
    path = os.path.expanduser(prefix)
    if not os.path.isabs(path):
        path = os.path.join(Path.home(), path)
    parent, name = os.path.split(path)
    try:
        with os.scandir(parent) as entries:
            # Keep a fixed-size heap even for directories with millions of entries.
            return heapq.nsmallest(256, (entry.path + "/" for entry in entries
                                         if entry.name.startswith(name)
                                         and (name.startswith(".") or not entry.name.startswith("."))
                                         and len(os.fsencode(entry.path)) < 4095 and entry.is_dir()))
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return []


def probe(argv):
    """Read one bounded JSON response while draining diagnostics separately."""
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as process:
        deadline = time.monotonic() + 60
        output, diagnostics = bytearray(), bytearray()
        try:
            with selectors.DefaultSelector() as streams:
                streams.register(process.stdout, selectors.EVENT_READ, output)
                streams.register(process.stderr, selectors.EVENT_READ, diagnostics)
                while streams.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Format inspection timed out")
                    for key, _ in streams.select(remaining):
                        data = os.read(key.fd, 65536)
                        if not data:
                            streams.unregister(key.fd)
                            continue
                        key.data.extend(data)
                        del diagnostics[:-2048]
                        if len(output) > 16 * 1024 * 1024:
                            raise ValueError("Format data exceeds 16 MiB")
            if process.wait(timeout=max(0, deadline - time.monotonic())):
                raise ValueError(diagnostics.decode(errors="replace").strip() or "Inspection failed")
        finally:
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    return json.loads(output)


def inspect(url, options):
    import download
    import engine

    flags = download.inspect_args(url, options)
    data = probe([engine.resolve(options.get("engine", "system")), *flags])
    if data.get("entries") is not None:
        data = next((entry for entry in data["entries"] if entry), {})
    availability = data.get("availability")
    access = {"subscriber_only": "members", "needs_auth": "login", "premium_only": "premium",
              "public": "public", "private": "private", "unlisted": "unlisted"}.get(availability, "unknown")
    # yt-dlp sets _has_drm when it filtered encrypted formats during extraction.
    drm = (data.get("_has_drm") is True or data.get("has_drm") is True or
           any(f.get("has_drm") is True for f in data.get("formats") or []))
    formats = []
    for item in reversed(data.get("formats") or []):
        if not item.get("format_id") or item.get("has_drm") is True or item.get("ext") == "mhtml":
            continue
        height = item.get("height")
        resolution = item.get("resolution") or (f"{height}p" if height else "audio only")
        size = item.get("filesize") or item.get("filesize_approx") or 0
        formats.append({
            "format_id": str(item["format_id"])[:128],
            "ext": str(item.get("ext") or "")[:20],
            "resolution": str(resolution)[:40],
            "note": str(item.get("format_note") or "")[:80],
            "size": int(size),
            "video_only": item.get("acodec") == "none",
        })
        if len(formats) == 500:
            break
    if not formats:
        if drm:
            raise ValueError("DRM protected. No accessible media formats. Use the official player.")
        if access in ("private", "login", "premium", "members"):
            label = {"members": "Members-only", "private": "Private video",
                     "login": "Login required", "premium": "Premium only"}[access]
            raise ValueError(f"{label}. No accessible formats in this session.")
        raise ValueError("No downloadable formats found")
    return {"title": str(data.get("title") or "")[:512], "formats": formats,
            "access": access, "drm": drm, "mixed_drm": drm and bool(formats)}


def default_dest():
    """Use the desktop download directory for every new job, including automation."""
    try:
        path = subprocess.check_output(["xdg-user-dir", "DOWNLOAD"], text=True,
                                       stderr=subprocess.DEVNULL, timeout=2).strip()
        if os.path.isabs(path) and Path(path) != Path.home():
            return path
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    return str(Path.home() / "Downloads")


def run(command, **kwargs):
    if command == "default-dest":
        return {"dest": default_dest()}
    if command == "add" and kwargs["options"].get("dest", "") == "":
        kwargs["options"]["dest"] = default_dest()
    if command == "retry":
        if kwargs.get("options") is None:
            kwargs.pop("options", None)
        elif kwargs["options"].get("dest", None) == "":
            kwargs["options"]["dest"] = default_dest()
    if command == "folders":
        return folders(**kwargs)
    if command == "inspect":
        return inspect(**kwargs)
    from jobs import dispatch

    if command in ("open", "folder"):
        job = dispatch("get", job_id=kwargs["job_id"])
        target = Path(job.get("path") or "")
        if command == "folder":
            target = target.parent if target.is_absolute() else Path(
                job["options"].get("dest") or default_dest())
            if not target.is_absolute() or not target.is_dir():
                raise ValueError("Folder not found")
        elif job["status"] != "completed" or not target.is_absolute() or not target.is_file():
            raise ValueError("No completed file found")
        subprocess.Popen(["xdg-open", str(target)], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"path": str(target)}
    result = dispatch(command, **kwargs)
    if command == "take":
        # The composer needs the exact link and options, never a summary.
        return result if len(json.dumps(result)) <= 128 * 1024 else dict(result, paths=[])
    if isinstance(result, dict) and "id" in result and len(json.dumps(result)) > 128 * 1024:
        from jobs import _summary
        return dict(_summary(result), summary=True)
    return result


if __name__ == "__main__":
    try:
        args = parse_args()
        print(json.dumps(run(**args), allow_nan=False))
    except Exception as error:
        reply = {"error": str(error) or type(error).__name__}
        if "args" in globals() and args["command"] == "inspect":
            from jobs import access_error
            reply.update(access_error(reply["error"]))
        print(json.dumps(reply))
        sys.exit(1)
