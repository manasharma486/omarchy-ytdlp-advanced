"""Bound the short-lived JSON helpers before any output reaches Quickshell."""
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit


HELPERS = {"main.py", "preferences.py", "extras.py", "engine.py"}
MAX_OUTPUT = 4 * 1024 * 1024
MAX_CLIPBOARD = 65536
# One more than a batch accepts, so the panel can say that links were left out.
MAX_LINKS = 501
PASTE_TIMEOUT = 3
DEADLINES = {
    ("main.py", "folders"): 5,
    ("main.py", "inspect"): 75,
    ("engine.py", "install"): 360,
    ("engine.py", "check"): 180,
    ("extras.py", "tick"): 180,
    ("extras.py", "run"): 180,
    ("extras.py", "timer"): 180,
}


def collect(argv, timeout, *, limit=None, require_success=False):
    """Use one wall-clock deadline, including an exit after closing stdout."""
    limit = MAX_OUTPUT if limit is None else limit
    deadline = time.monotonic() + timeout
    response = bytearray()
    # Popen.__exit__ waits indefinitely, even after SIGKILL if the child is
    # stuck in kernel I/O. Reap explicitly with a separate, short grace period.
    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        with child.stdout, selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError
                chunk = os.read(child.stdout.fileno(), min(65536, limit + 1 - len(response)))
                if not chunk:
                    break
                response.extend(chunk)
                if len(response) > limit:
                    raise ValueError(f"Helper response exceeded {limit} bytes.")
        # Some helpers intentionally return structured JSON errors on nonzero exit.
        code = child.wait(timeout=max(0, deadline - time.monotonic()))
        if code and require_success:
            raise ValueError("Clipboard unavailable")
        return response
    finally:
        # Kill inherited pipe writers on overflow or timeout. Download workers
        # start their own sessions and remain independent.
        if child.returncode is None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                pass


def paste():
    """Never forward raw clipboard data, diagnostics or partial selections to Qt."""
    try:
        raw = collect(["wl-paste", "--no-newline", "--type", "text"], PASTE_TIMEOUT,
                      limit=MAX_CLIPBOARD, require_success=True)
        text = raw.decode("utf-8")
        # Links may be separated by spaces, tabs and line breaks only.
        if "\\" in text or any(not c.isprintable() and c not in "\t\n\r" for c in text):
            return
        links = text.split()
        for link in links:
            # Counted as the panel counts it, in UTF-16 units.
            if len(link.encode("utf-16-le")) > 16384:
                return
            url = urlsplit(link)
            # One rejected entry rejects the whole selection, including entries past the cap.
            if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None or url.port == 0:
                return
        sys.stdout.buffer.write("\n".join(links[:MAX_LINKS]).encode("utf-8"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass


def main(script="", *args):
    if script == "--paste" and not args:
        return paste()
    try:
        if script not in HELPERS:
            raise ValueError("Unknown JSON helper.")
        timeout = DEADLINES.get((script, args[0] if args else ""), 30)
        result = collect([sys.executable, str(Path(__file__).with_name(script)), *args], timeout)
    except (TimeoutError, subprocess.TimeoutExpired):
        print(json.dumps({"error": "Helper timed out."}))
    except ValueError as error:
        print(json.dumps({"error": str(error)}))
    except OSError:
        print(json.dumps({"error": "Could not run helper."}))
    else:
        sys.stdout.buffer.write(result)


if __name__ == "__main__":
    main(*sys.argv[1:])
