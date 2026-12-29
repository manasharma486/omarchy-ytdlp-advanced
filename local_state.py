"""Private, single-owner queue and scheduler storage on Linux."""
from contextlib import contextmanager
import fcntl
import os
import stat
import time


def private_directory(path):
    """Pin each component before creating or adjusting the plugin directory."""
    if ".." in path.parts:
        raise ValueError("Unexpected parent reference in state path")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    folder = os.open("/", flags)
    try:
        parts = path.absolute().parts[1:]
        if not parts:
            raise ValueError("Invalid state directory")
        for name in parts:
            try:
                os.mkdir(name, 0o700, dir_fd=folder)
            except FileExistsError:
                pass
            child = os.open(name, flags, dir_fd=folder)
            os.close(folder)
            folder = child
        info = os.fstat(folder)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError("Unsafe state directory permissions")
        if stat.S_IMODE(info.st_mode) != 0o700:
            os.fchmod(folder, 0o700)
    finally:
        os.close(folder)


@contextmanager
def private_file(path, *, create=False):
    flags = os.O_RDWR | os.O_CREAT if create else os.O_RDONLY
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or info.st_mode & 0o022):
            raise ValueError(f"Unsafe state file: {path.name}")
        if create and stat.S_IMODE(info.st_mode) != 0o600:
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "r+b" if create else "rb", closefd=False) as handle:
            yield handle
    finally:
        os.close(fd)


def lock_with_timeout(handle, seconds=5):
    deadline = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise ValueError("Scheduler is busy. Retry later.") from None
            time.sleep(.05)
