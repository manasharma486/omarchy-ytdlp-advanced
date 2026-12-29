"""Bound the short-lived JSON helpers before any output reaches Quickshell."""
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time


HELPERS = {"main.py", "preferences.py", "extras.py", "engine.py"}
MAX_OUTPUT = 4 * 1024 * 1024
DEADLINES = {
    ("engine.py", "install"): 360,
    ("engine.py", "check"): 180,
    ("extras.py", "tick"): 180,
    ("extras.py", "run"): 180,
    ("extras.py", "timer"): 180,
}


def collect(argv, timeout):
    """Use one wall-clock deadline, including an exit after closing stdout."""
    deadline = time.monotonic() + timeout
    response = bytearray()
    with selectors.DefaultSelector() as selector, subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        start_new_session=True,
    ) as child:
        try:
            selector.register(child.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    raise TimeoutError
                chunk = os.read(child.stdout.fileno(), min(65536, MAX_OUTPUT + 1 - len(response)))
                if not chunk:
                    break
                response.extend(chunk)
                if len(response) > MAX_OUTPUT:
                    raise ValueError("Helper response exceeded 4 MiB.")
            # Some helpers intentionally return structured JSON errors on nonzero exit.
            child.wait(timeout=max(0, deadline - time.monotonic()))
            return response
        finally:
            # On timeout or overflow stop inherited pipe writers too. Background
            # download workers start their own sessions and remain independent.
            if child.returncode is None:
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def main(script="", *args):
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
