"""Pack existing local media into a new ZIP. One JSON request on standard input, NDJSON events out.

Originals are only ever opened for reading. The archive is written to a hidden
temporary file next to the destination and published with a hard link, so an
existing file is never replaced and a cancelled run leaves nothing behind.
"""
import errno
import json
import os
import re
import secrets
import signal
import stat
import sys
import threading
import time
import zipfile

LIMIT = 1024 * 1024          # request size
CHUNK = 1024 * 1024          # bytes copied between cancellation checks
PROGRESS_INTERVAL = 0.2      # seconds between progress events
ZIP64_FROM = 1 << 31         # entries at least this large get ZIP64 headers
MAX_FILES = 100_000
MAX_VISITED = 500_000        # directory entries looked at, files or not
MAX_DEPTH = 64
MAX_REPORTED = 50            # skipped items listed in an event
MAX_ENTRIES = 200            # names listed by a scan
MARGIN = 1024 * 1024         # free space kept beyond the archive itself

FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

MEDIA = frozenset("""mp3 m4a m4b aac flac opus ogg oga wav wma aiff aif alac mka ac3 eac3 ape wv
    mp4 mkv webm mov avi m4v flv wmv mpg mpeg ts m2ts 3gp ogv""".split())
SUBTITLES = frozenset("srt vtt ass lrc".split())
IMAGES = frozenset("jpg jpeg png webp".split())
PLAYLISTS = frozenset("m3u m3u8 cue".split())
SIDECARS = SUBTITLES | IMAGES | PLAYLISTS | frozenset("json nfo txt description".split())
LANGUAGE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?\Z")
COVER = re.compile(r"(?:cover|folder|front|poster|thumb)\.(?:jpg|jpeg|png|webp)\Z", re.IGNORECASE)
UNSAFE = re.compile(r"[\x00-\x1f\x7f\\]")
DIGITS = re.compile(r"([0-9]+)")


class Cancelled(Exception):
    pass


def natural(name):
    """Sort key that reads digit runs as numbers, so "2 - b" precedes "10 - a"."""
    key = [(0, int(part), "") if index % 2 else (1, 0, part.casefold())
           for index, part in enumerate(DIGITS.split(name)) if part]
    return key, name


def extension(name):
    return name.rpartition(".")[2].lower() if "." in name[1:] else ""


def owners(name):
    """Media stems a sidecar name could belong to, longest first.

    "Song.srt", "Song.jpg", "Song.txt", "Song.nfo" and "Song.description" belong to
    "Song"; a subtitle may carry one language tag ("Song.pt-BR.vtt") and JSON only
    counts as "Song.info.json". Anything else is somebody's unrelated document.
    """
    base, _, kind = name.rpartition(".")
    kind = kind.lower()
    if kind == "json":
        return [base[:-5]] if base.endswith(".info") and len(base) > 5 else []
    if kind in PLAYLISTS or kind not in SIDECARS or not base:
        return []
    stem, dot, tag = base.rpartition(".")
    if kind in SUBTITLES and dot and stem and LANGUAGE.match(tag):
        return [base, stem]
    return [base]


def shown(name):
    """A name that is safe to print: no control characters, no undecodable bytes."""
    return UNSAFE.sub("?", name.encode("utf-8", "replace").decode("utf-8"))[:300]


def unusable(name):
    """Why a file name cannot become part of an archive path, or None."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return "name is not valid UTF-8"
    if name in ("", ".", "..") or "/" in name or UNSAFE.search(name):
        return "unsafe name"
    return None


def absolute(value, label):
    if not isinstance(value, str) or not value.startswith("/") or "\0" in value or len(value) > 4096:
        raise ValueError(f"{label}: use an absolute path")
    if ".." in value.split("/"):
        raise ValueError(f"{label}: use a path without '..'")
    return value.rstrip("/") or "/"


def why(exc):
    """An OSError without the path it carries."""
    return (exc.strerror or "file operation failed")[:80]


def size_text(count):
    return f"{count / 1048576:.1f} MiB"


def open_folder(path, label):
    """Open a directory by walking down from / without following a single link."""
    current = os.open("/", FOLDER)
    try:
        for part in path.split("/"):
            if not part:
                continue
            try:
                below = os.open(part, FOLDER, dir_fd=current)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise ValueError(f"{label}: every folder in the path must be a real folder, "
                                     "not a symbolic link") from None
                raise ValueError(f"{label}: {why(exc)}") from None
            os.close(current)
            current = below
        return current
    except BaseException:
        os.close(current)
        raise


class Scan:
    """The files an export would contain, in archive order.

    Holds one directory descriptor, `root`, that every file is later opened
    below, so nothing is ever reached through a path that could be redirected.
    """

    def __init__(self, source, sidecars, cancelled=lambda: False, exclude=None):
        if not isinstance(sidecars, bool):
            raise ValueError("sidecars must be true or false")
        source = absolute(source, "Source")
        if source == "/":
            raise ValueError("Choose a folder below the filesystem root")
        parent, name = os.path.split(source)
        self.sidecars = sidecars
        self.cancelled = cancelled
        self.exclude = exclude   # ((st_dev, st_ino) of a directory, names to ignore in it)
        self.files = []          # (arcname, folders below root, name, size, mtime_ns, dev, ino)
        self.bytes = 0
        self.skipped = []
        self.skipped_total = 0
        self.visited = 0
        self.root = open_folder(parent, "Source")
        try:
            try:
                info = os.lstat(name, dir_fd=self.root)
            except OSError as exc:
                raise ValueError(f"Source: {why(exc)}") from None
            if stat.S_ISLNK(info.st_mode):
                raise ValueError("Source is a symbolic link. Choose the real folder or file.")
            if unusable(name):
                raise ValueError("The source name cannot be used inside an archive")
            if stat.S_ISDIR(info.st_mode):
                self.kind, self.name = "folder", name
                try:
                    inside = os.open(name, FOLDER, dir_fd=self.root)
                except OSError as exc:
                    raise ValueError(f"Source: {why(exc)}") from None
                os.close(self.root)
                self.root = inside
                rows = self.listing(inside)
                if rows is None:
                    raise ValueError("Source folder cannot be read")
                for item in self.folder(inside, rows, name, (), len(name) + 1)[0]:
                    self.add(*item)
            elif stat.S_ISREG(info.st_mode):
                if extension(name) not in MEDIA:
                    raise ValueError("Choose a folder or one media file")
                self.kind, self.name = "file", name.rpartition(".")[0]
                self.single(name, info)
            else:
                raise ValueError("Source must be a folder or a regular file")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.root is not None:
            os.close(self.root)
            self.root = None

    def skip(self, name, reason):
        self.skipped_total += 1
        if len(self.skipped) < MAX_REPORTED:
            self.skipped.append({"path": shown(name), "reason": reason})

    def add(self, arcname, folders, name, info):
        if len(self.files) >= MAX_FILES:
            raise ValueError(f"Too many files: the limit is {MAX_FILES}. Export a smaller folder.")
        self.files.append((arcname, folders, name, info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino))
        self.bytes += info.st_size

    def listing(self, folder):
        """(name, verdict, lstat) for a directory in natural order, or None when unreadable.

        The verdict is "file", "dir" or the reason the entry is skipped.
        """
        rows = []
        try:
            place = os.fstat(folder)
            ignored = self.exclude[1] if self.exclude and self.exclude[0] == (place.st_dev, place.st_ino) else ()
            with os.scandir(folder) as entries:
                for entry in entries:
                    self.visited += 1
                    if self.visited > MAX_VISITED:
                        raise ValueError("The folder is too large to scan. Export a smaller folder.")
                    if self.visited % 256 == 0 and self.cancelled():
                        raise Cancelled()
                    if entry.name not in ignored:
                        rows.append((entry.name, *self.classify(entry)))
        except OSError:
            return None
        return sorted(rows, key=lambda row: natural(row[0]))

    @staticmethod
    def classify(entry):
        name = entry.name
        try:
            if entry.is_symlink():
                return "symbolic link", None
            info = entry.stat(follow_symlinks=False)
        except OSError:
            return "unreadable", None
        if name.startswith("."):
            return "hidden", info
        if stat.S_ISDIR(info.st_mode):
            return unusable(name) or "dir", info
        if not stat.S_ISREG(info.st_mode):
            return "not a regular file", info
        return unusable(name) or "file", info

    def folder(self, descriptor, rows, prefix, folders, cut):
        """Files of one directory and its subfolders in order, and how many are media.

        Sidecars are decided per directory: a file rides along only with media of
        the same stem beside it, cover art only next to media, and playlist files
        only where the folder or its subfolders hold media.
        """
        if self.cancelled():
            raise Cancelled()
        direct = [name for name, verdict, _ in rows if verdict == "file" and extension(name) in MEDIA]
        stems = {name.rpartition(".")[0] for name in direct}
        items, lists, media = [], [], len(direct)
        for name, verdict, info in rows:
            relative = f"{prefix}/{name}"
            kind = extension(name)
            if verdict == "dir":
                reason = "nested too deeply" if len(folders) + 1 >= MAX_DEPTH else "unreadable"
                inner = None
                if reason == "unreadable":
                    try:
                        below = os.open(name, FOLDER, dir_fd=descriptor)
                    except OSError:
                        below = None
                    if below is not None:
                        try:
                            inner = self.listing(below)
                            if inner is not None:
                                found, count = self.folder(below, inner, relative, folders + (name,), cut)
                                items += found
                                media += count
                        finally:
                            os.close(below)
                if inner is None:
                    self.skip(relative[cut:], reason)
            elif verdict != "file":
                self.skip(relative[cut:], verdict)
            elif kind in MEDIA:
                items.append((relative, folders, name, info))
            elif kind not in SIDECARS:
                self.skip(relative[cut:], "unsupported type")
            elif not self.sidecars:
                continue
            elif kind in PLAYLISTS:
                lists.append(len(items))
                items.append((relative, folders, name, info))
            elif (stems and COVER.match(name)) or any(stem in stems for stem in owners(name)):
                items.append((relative, folders, name, info))
            else:
                self.skip(relative[cut:], "unrelated")
        if not media:
            for index in reversed(lists):
                self.skip(items.pop(index)[0][cut:], "unrelated")
        return items, media

    def single(self, chosen, info):
        """One media file and, on request, the sidecars that carry its exact stem."""
        self.add(chosen, (), chosen, info)
        if not self.sidecars:
            return
        stem = chosen.rpartition(".")[0]
        rows = self.listing(self.root) or []
        # "Song.en.srt" belongs to "Song.en.mp4" when that exists, not to "Song.mp4".
        longer = {name.rpartition(".")[0] for name, _, _ in rows if extension(name) in MEDIA} - {stem}
        for name, verdict, found in rows:
            mine = owners(name)
            if stem not in mine or any(other in longer for other in mine):
                continue
            if verdict == "file":
                self.add(name, (), name, found)
            else:
                self.skip(name, verdict)

    def report(self):
        return {"skipped": self.skipped, "skipped_total": self.skipped_total}


class Reader:
    """Opens scanned files below the scan root, one directory step at a time."""

    def __init__(self, root):
        self.root = root
        self.folders = None
        self.descriptor = None

    def open(self, folders, name):
        if folders != self.folders:
            self.close()
            current = os.dup(self.root)
            try:
                for part in folders:
                    below = os.open(part, FOLDER, dir_fd=current)
                    os.close(current)
                    current = below
            except BaseException:
                os.close(current)
                raise
            self.descriptor, self.folders = current, folders
        return os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                       dir_fd=self.descriptor)

    def close(self):
        if self.descriptor is not None:
            os.close(self.descriptor)
        self.descriptor = self.folders = None


def scan(request, emit, cancelled):
    found = Scan(request.get("source"), request.get("sidecars", False), cancelled)
    found.close()
    if cancelled():
        raise Cancelled()
    return {"kind": found.kind, "suggested": found.name + ".zip", "files": len(found.files),
            "bytes": found.bytes, "entries": [shown(item[0]) for item in found.files[:MAX_ENTRIES]],
            **found.report()}


def destination(value):
    """Validate the output path. Returns (parent, name)."""
    parent, name = os.path.split(absolute(value, "Destination"))
    if not value.lower().endswith(".zip") or len(name) < 5:
        raise ValueError("Destination must be a file name ending in .zip")
    if unusable(name) or len(os.fsencode(name)) > 255:
        raise ValueError("Destination file name is not usable")
    return parent, name


def exists(name, folder):
    try:
        os.lstat(name, dir_fd=folder)
    except FileNotFoundError:
        return False
    return True


def publish(temp, name, folder):
    """Give the finished file its name. A hard link never replaces anything."""
    try:
        os.link(temp, name, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
    except FileExistsError:
        raise ValueError("File exists") from None
    except OSError as exc:
        if exc.errno in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EMLINK):
            raise ValueError("This folder cannot take a new file without the risk of replacing one "
                             "(no hard links). Choose a destination on another disk.") from None
        raise


def discard(temp, folder, own):
    """Remove the temporary file, but only if it is still the one made here."""
    try:
        now = os.lstat(temp, dir_fd=folder)
        if (now.st_dev, now.st_ino) == own:
            os.unlink(temp, dir_fd=folder)
    except OSError:
        pass


def entry_for(arcname, mtime_ns, size):
    try:
        moment = time.localtime(mtime_ns // 1_000_000_000)[:6]
    except (OverflowError, OSError, ValueError):
        moment = (0,)
    if moment[0] < 1980:
        moment = (1980, 1, 1, 0, 0, 0)
    elif moment[0] > 2107:
        moment = (2107, 12, 31, 23, 59, 58)
    info = zipfile.ZipInfo(arcname, moment)
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | 0o644) << 16
    info.file_size = size
    text = extension(arcname) in SIDECARS - IMAGES
    info.compress_type = zipfile.ZIP_DEFLATED if text and zipfile.zlib else zipfile.ZIP_STORED
    return info


def drop(archive, info):
    """Take back an entry that could not be read completely."""
    archive.filelist.remove(info)
    del archive.NameToInfo[info.filename]
    archive.fp.seek(info.header_offset)
    archive.fp.truncate()
    archive.start_dir = info.header_offset


def copy(archive, reader, item, own, tick, cancelled):
    """Add one file. Returns None on success or the reason it was left out."""
    arcname, folders, name, size, mtime_ns, dev, ino = item
    try:
        source = reader.open(folders, name)
    except OSError as exc:
        return "vanished" if exc.errno == errno.ENOENT else f"unreadable ({why(exc)})"
    try:
        now = os.fstat(source)
        if (now.st_dev, now.st_ino) == own:
            return "is the archive itself"
        if not stat.S_ISREG(now.st_mode) or (now.st_dev, now.st_ino) != (dev, ino):
            return "replaced during export"
        if now.st_size != size or now.st_mtime_ns != mtime_ns:
            return "changed during export"
        info = entry_for(arcname, mtime_ns, size)
        problem = None
        with archive.open(info, "w", force_zip64=size >= ZIP64_FROM) as target:
            left = size
            while left:
                if cancelled():
                    raise Cancelled()
                try:
                    block = os.read(source, min(CHUNK, left))
                except OSError as exc:
                    problem = f"unreadable ({why(exc)})"
                    break
                if not block:
                    problem = "changed during export"
                    break
                target.write(block)
                left -= len(block)
                tick(len(block), arcname)
        if problem:
            drop(archive, info)
        return problem
    finally:
        os.close(source)


def pack(request, emit, cancelled):
    if request.get("authorized") is not True:
        raise ValueError("Confirm that these files are yours or that you are allowed to share them")
    parent, name = destination(request.get("dest"))
    absolute(request.get("source"), "Source")
    temp = f".{name[:40]}.{secrets.token_hex(6)}.part"
    folder = open_folder(parent, "Destination")
    found = reader = output = own = None
    try:
        if exists(name, folder):
            raise ValueError("File exists")
        place = os.fstat(folder)
        found = Scan(request.get("source"), request.get("sidecars", False), cancelled,
                     exclude=((place.st_dev, place.st_ino), (name, temp)))
        if not found.files:
            raise ValueError("No media files found to export")
        space = os.fstatvfs(folder)
        needed = found.bytes + 512 * len(found.files) + MARGIN
        if space.f_bavail * space.f_frsize < needed:
            raise ValueError(f"Not enough free space: {size_text(needed)} needed, "
                             f"{size_text(space.f_bavail * space.f_frsize)} available")
        try:
            output = os.open(temp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                             0o600, dir_fd=folder)
        except OSError as exc:
            raise ValueError(f"Cannot write to the destination folder: {why(exc)}") from None
        own = os.fstat(output)
        own = (own.st_dev, own.st_ino)
        reader = Reader(found.root)
        state = {"files": 0, "bytes": 0, "stamp": 0.0}
        total = len(found.files)

        def progress(label, force=False):
            now = time.monotonic()
            if force or now - state["stamp"] >= PROGRESS_INTERVAL:
                state["stamp"] = now
                emit({"event": "progress", "files": state["files"], "total_files": total,
                      "bytes": state["bytes"], "total_bytes": found.bytes, "name": shown(label)})

        def tick(count, label):
            state["bytes"] += count
            progress(label)

        packed = packed_bytes = 0
        progress(found.files[0][0], force=True)
        with os.fdopen(output, "w+b", closefd=False) as stream:
            archive = zipfile.ZipFile(stream, "w", zipfile.ZIP_STORED, allowZip64=True)
            complete = False
            try:
                for index, item in enumerate(found.files):
                    if cancelled():
                        raise Cancelled()
                    before = state["bytes"]
                    problem = copy(archive, reader, item, own, tick, cancelled)
                    if problem:
                        found.skip(item[0], problem)
                    else:
                        packed += 1
                        packed_bytes += item[3]
                    state["files"] = index + 1
                    state["bytes"] = before + item[3]
                    progress(item[0], force=index + 1 == total)
                complete = True
            finally:
                try:
                    archive.close()
                except (OSError, ValueError):
                    if complete:   # otherwise the first failure is the one to report
                        raise
        if not packed:
            raise ValueError("No file could be read. Nothing was exported.")
        os.fsync(output)
        if cancelled():   # last chance: once the name exists the export is done
            raise Cancelled()
        try:
            current = os.lstat(temp, dir_fd=folder)
        except OSError:
            current = None
        if not current or not stat.S_ISREG(current.st_mode) or (current.st_dev, current.st_ino) != own:
            raise ValueError("The temporary file was replaced during the export. Nothing was published.")
        publish(temp, name, folder)
        return {"path": os.path.join(parent, name), "files": packed, "bytes": packed_bytes, **found.report()}
    finally:
        if reader:
            reader.close()
        if found:
            found.close()
        if output is not None:
            os.close(output)
            discard(temp, folder, own)
        os.close(folder)


ACTIONS = {"scan": scan, "zip": pack}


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
    except Cancelled:
        emit({"event": "cancelled"})
        return 0
    except OSError as exc:
        emit({"event": "error", "error": why(exc)})
    except (ValueError, TypeError, RuntimeError, zipfile.BadZipFile, OverflowError) as exc:
        emit({"event": "error", "error": (str(exc) or type(exc).__name__)[:400]})
    except Exception as exc:  # the last line is always an event
        emit({"event": "error", "error": f"Unexpected problem ({type(exc).__name__})"})
    return 1


def main():
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())

    def emit(event):
        try:
            sys.stdout.write(json.dumps(event) + "\n")
            sys.stdout.flush()
        except BrokenPipeError:   # the reader is gone: stop and clean up
            stop.set()
            if event["event"] == "progress":
                raise Cancelled() from None

    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("Request too large")
        request = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        emit({"event": "error", "error": "Request too large" if "large" in str(exc) else "Invalid request"})
        return 1
    code = run(request, emit, stop.is_set)
    try:
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return code


if __name__ == "__main__":
    sys.exit(main())
