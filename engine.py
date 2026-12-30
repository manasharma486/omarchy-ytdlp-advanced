"""Manage isolated yt-dlp engines. The default system engine is never modified."""
import argparse
import base64
import contextlib
import fcntl
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

REPOS = {"stable": "yt-dlp", "nightly": "yt-dlp-nightly-builds", "master": "yt-dlp-master-builds"}
CHANNELS = ("system", *REPOS, "pinned", "custom")
VERSION = r"\d{4}\.\d{2}\.\d{2}(?:\.\d{1,9})?"
DIGEST = r"[0-9a-f]{64}"
MAX_SIZE = 32 * 1024 * 1024
MAX_SETTINGS = 128 * 1024
LOCK_TIMEOUT = 5

# Pin yt-dlp's release signing certificate from https://github.com/yt-dlp/yt-dlp/blob/master/public.key
# (OpenPGP public key packets without ASCII armor). Rotate only after reviewing the new identity.
SIGNER = "AC0CBBE6848D6A873464AF4E57CF65933B5A7581"
SIGNING_KEY = base64.b64decode(
    b"mQINBGP78C4BEAD0rF9zjGPAt0thlt5C1ebzccAVX7Nb1v+eqQjk+WEZdTETVCg3"
    b"WAM5ngArlHdm/fZqzUgO+pAYrB60GKeg7ffUDf+S0XFKEZdeRLYeAaqqKhSibVal"
    b"DjvOBOztu3W607HLETQAqA7wTPuIt2WqmpL60NIcyr27LxqmgdN3mNvZ2iLO+bP0"
    b"nKR/C+PgE9H4ytywDa12zMx6PmZCnVOOOu6XZEFmdUxxdQ9fFDqd9LcBKY2LDOcS"
    b"Yo1saY0YWiZWHtzVoZu1kOzjnS5Fjq/yBHJLImDH7pNxHm7s/PnaurpmQFtDFruk"
    b"t+2lhDnpKUmGr/I/3IHqH/X+9nPoS4uiqQ5HpblB8BK+4WfpaiEg75LnvuOPfZIP"
    b"KYyXa/0A7QojMwgOrD88ozT+VCkKkkJ+ijXZ7gHNjmcBaUdKK7fDIEOYI63Lyc6Q"
    b"WkGQTigFffSUXWHDCO9aXNhP3ejqFWgGMtCUsrbkcJkWuWY7q5ARy/05HbSM3K4D"
    b"U9eqtnxmiV1WQ8nXuI9JgJQRvh5PTkny5LtxqzcmqvWO9TjHBbrs14BPEO9fcXxK"
    b"L/CFBbzXDSvvAgArdqqlMoncQ/yicTlfL6qzJ8EKFiqW14QMTdAn6SuuZTodXCTi"
    b"InwoT7WjjuFPKKdvfH1GP4bnqdzTnzLxCSDIEtfyfPsIX+9GI7Jkk/zZjQARAQAB"
    b"tDdTaW1vbiBTYXdpY2tpICh5dC1kbHAgc2lnbmluZyBrZXkpIDxjb250YWN0QGdy"
    b"dWI0ay54eXo+iQJOBBMBCgA4FiEErAy75oSNaoc0ZK9OV89lkztadYEFAmP78C4C"
    b"GwMFCwkIBwIGFQoJCAsCBBYCAwECHgECF4AACgkQV89lkztadYEVqQ//cW7TxhXg"
    b"7Xbh2EZQzXml0egn6j8QaV9KzGragMiShrlvTO2zXfLXqyizrFP4AspgjSn/4NrI"
    b"8mluom+Yi+qr7DXT4BjQqIM9y3AjwZPdywe912Lxcw52NNoPZCm24I9T7ySc8lmR"
    b"FQvZC0w4H/VTNj/2lgJ1dwMflpwvNRiWa5YzcFGlCUeDIPskLx9++AJE+xwU3LYm"
    b"jQQsPBqpHHiTBEJzMLl+rfd9Fg4N+QNzpFkTDW3EPerLuvJniSBBwZthqxeAtw4M"
    b"UiAXh6JvCc2hJkKCoygRfM281MeolvmsGNyQm+axlB0vyldiPP6BnaRgZlx+l6MU"
    b"cPqgHblb7RW5j9lfr6OYL7SceBIHNv0CFrt1OnkGo/tVMwcs8LH3Ae4a7UJlIceL"
    b"V54aRxSsZU7w4iX+PB79BWkEsQzwKrUuJVOeL4UDwWajp75OFaUqbS/slDDVXvK5"
    b"OIeuth3mA/adjdvgjPxhRQjA3l69rRWIJDrqBSHldmRsnX6cvXTDy8wSXZgy51lP"
    b"m4IVLHnCy9m4SaGGoAsfTZS0cC9FgjUIyTyrq9M67wOMpUxnuB0aRZgJE1DsI23E"
    b"qdvcSNVlO+39xM/KPWUEh6b83wMn88QeW+DCVGWACQq5N3YdPnAJa50617fGbY6I"
    b"gXIoRHXkDqe23PZ/jURYCv0sjVtjPoVC+bg="
)


def _root():
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    if not base.is_absolute():
        raise ValueError("XDG_STATE_HOME must be absolute")
    return base / "madn.ytdlp" / "engines"


@contextlib.contextmanager
def _settings_dir(*, create=False):
    # Pin every directory, including both plugin-owned components. A renamed
    # folder must not redirect a write halfway through a transaction.
    path = _root()
    if ".." in path.parts:
        raise ValueError("Invalid engine settings path")
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    folder = os.open("/", flags)
    try:
        for name in path.parts[1:]:
            if create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(name, mode=0o700, dir_fd=folder)
            child = os.open(name, flags, dir_fd=folder)
            os.close(folder)
            folder = child
        info = os.fstat(folder)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise ValueError("Unsafe engine settings directory")
        yield folder
    finally:
        os.close(folder)


@contextlib.contextmanager
def _settings_file(folder, name, *, lock=False):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
    flags |= (os.O_CREAT | os.O_RDWR) if lock else os.O_RDONLY
    fd = os.open(name, flags, 0o600, dir_fd=folder)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or info.st_mode & 0o022):
            raise ValueError(f"Unsafe engine {name} file")
        if info.st_size > (0 if lock else MAX_SETTINGS):
            raise ValueError(f"Engine {name} file is too large")
        yield fd
    finally:
        os.close(fd)


def _state(folder=None):
    try:
        return _read_state(folder)
    except (ValueError, TypeError, RecursionError) as exc:
        path = _root() / "channels.json"
        raise ValueError(f"Invalid engine settings in {path}. Back up and move the file to reset. {exc}") from exc


def _read_state(folder=None):
    try:
        if folder is None:
            with _settings_dir() as directory:
                return _read_state(directory)
        with _settings_file(folder, "channels.json") as fd:
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_SETTINGS + 1)
    except FileNotFoundError:
        return {}
    if len(raw) > MAX_SETTINGS:
        raise ValueError("Engine settings are too large")
    data = json.loads(raw)
    if not isinstance(data, dict) or any(
        name not in CHANNELS or not isinstance(rec, dict) for name, rec in data.items()
    ):
        raise ValueError("Invalid engine settings")
    for name, record in data.items():
        if name == "custom" and not isinstance(record.get("path"), str):
            raise ValueError("Invalid custom executable path")
        if not isinstance(record.get("checked", 0), (float, int)):
            raise ValueError("Invalid engine settings")
        if not isinstance(record.get("auto", False), bool):
            raise ValueError("Invalid automatic update flag")
        for key in ("current", "previous"):
            item = record.get(key)
            if item is not None and (
                not isinstance(item, dict)
                or not isinstance(item.get("sha256"), str)
                or not re.fullmatch(DIGEST, item["sha256"])
                or not re.fullmatch(VERSION, str(item.get("version", "")))
                or item.get("source") not in (tuple(REPOS) if name == "pinned" else (name,))
            ):
                raise ValueError("Invalid engine channel record")
    return data


def _write(path, payload, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def _edit():
    with _settings_dir(create=True) as folder, _settings_file(folder, "lock", lock=True) as lock:
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Engine settings are busy. Try again shortly.") from None
                time.sleep(.05)
        data = _state(folder)
        yield data
        payload = json.dumps(data).encode()
        if len(payload) > MAX_SETTINGS:
            raise ValueError("Engine settings are too large")
        # Both temporary file creation and rename stay in the pinned directory.
        _write(Path(f"/proc/self/fd/{folder}/channels.json"), payload, 0o600)


def _executable(path):
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError("Expected an absolute path to an executable file")
    return path


def _verified(entry):
    if not isinstance(entry, dict) or not re.fullmatch(DIGEST, str(entry.get("sha256", ""))):
        raise ValueError("Missing or invalid engine, install it first")
    if entry.get("signer") != SIGNER:
        raise ValueError("Legacy engine lacks a trusted signature. Reinstall this channel.")
    return _checked_binary(entry["sha256"])


def _checked_binary(digest):
    path = _root() / digest / "yt-dlp"
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("Unexpected engine symlink")
    _executable(path)
    with path.open("rb") as reader:
        payload = reader.read(MAX_SIZE + 1)
        if len(payload) > MAX_SIZE or hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError("Engine integrity check failed, reinstall this channel")
    return path


def resolve(channel="system"):
    """Return an executable path. Never silently change the user's selected channel."""
    if channel not in CHANNELS:
        raise ValueError("Unknown engine channel")
    if channel == "system":
        found = shutil.which("yt-dlp")
        if not found:
            raise ValueError("Install yt-dlp or select a managed engine")
        return str(_executable(Path(found).absolute()))
    entry = _state().get(channel, {})
    if channel == "custom":
        return str(_executable(Path(entry.get("path", ""))))
    return str(_verified(entry.get("current")))


def _allow(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in {
        "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"
    }:
        raise ValueError("Unexpected release host")


class _ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _allow(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url, limit):
    _allow(url)
    with urllib.request.build_opener(_ReleaseRedirect()).open(url, timeout=20) as response:
        deadline = time.monotonic() + 90
        blob = bytearray()
        while len(blob) <= limit:
            if time.monotonic() >= deadline:
                raise TimeoutError("Release download exceeded its deadline")
            chunk = response.read1(min(65536, limit + 1 - len(blob)))
            if not chunk:
                break
            blob.extend(chunk)
    if not blob or len(blob) > limit:
        raise ValueError("Release asset is empty or too large")
    return bytes(blob)


def _verify_signature(sums, signature):
    # gpgv trusts every key in its keyring. Give it only our pinned certificate,
    # in an empty home, with no access to the user's GnuPG settings or keyring.
    with tempfile.TemporaryDirectory(prefix="yt-dlp-signature-") as directory:
        home = Path(directory).absolute()
        keyring, sig, data = home / "release.gpg", home / "sums.sig", home / "sums"
        keyring.write_bytes(SIGNING_KEY)
        sig.write_bytes(signature)
        data.write_bytes(sums)
        try:
            result = subprocess.run(
                ["/usr/bin/gpgv", "--homedir", str(home), "--keyring", str(keyring),
                 "--status-fd", "1", str(sig), str(data)],
                env={"HOME": str(home), "GNUPGHOME": str(home), "LC_ALL": "C"},
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                timeout=10, check=False)
        except OSError as exc:
            raise ValueError("Cannot run /usr/bin/gpgv. Install gnupg to verify yt-dlp releases.") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValueError("yt-dlp signature verification timed out") from exc
    valid = [line.split() for line in result.stdout.splitlines() if line.startswith(b"[GNUPG:] VALIDSIG ")]
    # Require one binary-document signature using SHA-256, SHA-384 or SHA-512.
    if (result.returncode or len(valid) != 1 or len(valid[0]) < 11 or valid[0][2] != SIGNER.encode()
            or valid[0][9] not in (b"8", b"9", b"10") or valid[0][10] != b"00"):
        raise ValueError("Untrusted yt-dlp release signature. Check the release or update this plugin.")


def _authenticate_sums(url, sums):
    _verify_signature(sums, _fetch(url + ".sig", 16 * 1024))


def _release(source, version=None):
    if source not in REPOS or (version is not None and not re.fullmatch(VERSION, version)):
        raise ValueError("Invalid release channel or version")
    base = f"https://github.com/yt-dlp/{REPOS[source]}/releases/"
    path = "latest/download/" if version is None else f"download/{version}/"
    url = base + path + "SHA2-256SUMS"
    raw = _fetch(url, 256 * 1024)
    _authenticate_sums(url, raw)
    sums = raw.decode("ascii")
    matches = re.findall(rf"^({DIGEST})[ \t]+\*?yt-dlp\r?$", sums, re.M)
    if len(matches) != 1:
        raise ValueError("Missing or ambiguous upstream SHA256 for yt-dlp")
    return {"sha256": matches[0], "url": base + path + "yt-dlp",
            "notes": base + ("latest" if version is None else "tag/" + version)}


def _metadata(blob):
    # Read as data. Checking or installing a release must not execute the download.
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        with archive.open("yt_dlp/version.py") as stream:
            info = stream.read(4096).decode("utf-8")
    version = re.search(rf"""^__version__\s*=\s*['"]({VERSION})['"]""", info, re.M)
    channel = re.search(r"""^CHANNEL\s*=\s*['"](stable|nightly|master)['"]""", info, re.M)
    if not version or not channel:
        raise ValueError("Malformed release metadata")
    return version[1], channel[1]


def check(channel):
    release = _release(channel)
    current = _state().get(channel, {}).get("current", {})
    try:
        _verified(current)
        damaged = False
    except (OSError, ValueError):
        damaged = True
    return {"channel": channel, "version": current.get("version"),
            "available": damaged or release["sha256"] != current.get("sha256"),
            "notes": release["notes"]}


def _prune():
    # A one-week grace period protects jobs that resolved paths before a switch.
    # Only remove our own verified, inactive executables from digest directories.
    with _edit() as state:
        keep = {entry["sha256"] for record in state.values() for key in ("current", "previous")
                if (entry := record.get(key))}
        if "custom" in state:
            keep.add(Path(state["custom"]["path"]).resolve().parent.name)
        for directory in _root().iterdir():
            if directory.name in keep or not re.fullmatch(DIGEST, directory.name):
                continue
            try:
                binary = directory / "yt-dlp"
                if binary.stat().st_mtime >= time.time() - 7 * 86400:
                    continue
                _checked_binary(directory.name).unlink()
                directory.rmdir()
            except (OSError, ValueError):
                continue


def install(channel, *, version=None, source=None, sha256=None, _expected=None):
    if channel == "pinned":
        if not version:
            raise ValueError("Use install pinned --version YYYY.MM.DD [--source nightly]")
        source = source or "stable"
    elif channel in REPOS and version is None and source is None:
        source = channel
    else:
        raise ValueError("Use pinned for a specific version or source")
    if sha256 is not None and not re.fullmatch(DIGEST, sha256):
        raise ValueError("Expected a lowercase SHA256 hex digest")
    expected = _state().get(channel, {}) if _expected is None else _expected
    release = _release(source, version)
    digest = release["sha256"]
    if sha256 and digest != sha256:
        raise ValueError("Upstream checksum differs from your supplied SHA256")
    blob = _fetch(release["url"], MAX_SIZE)
    if hashlib.sha256(blob).hexdigest() != digest:
        raise ValueError("Release checksum mismatch. Try again after the upstream release settles.")
    actual, actual_source = _metadata(blob)
    if actual_source != source or (version and actual != version):
        raise ValueError("Release does not match selected channel or version")
    entry = {"sha256": digest, "version": actual, "source": source, "signer": SIGNER}
    with _edit() as state:
        if state.get(channel, {}) != expected:
            raise ValueError("Channel changed during update, skipped")
        directory = _root() / digest
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink():
            raise ValueError("Unexpected engine directory symlink")
        _write(directory / "yt-dlp", blob, 0o700)
        record = state.setdefault(channel, {})
        if record.get("current") != entry:
            previous = record.get("current") or {}
            record["previous"] = previous if previous.get("signer") == SIGNER else None
            record["current"] = entry
    with contextlib.suppress(OSError, ValueError, RuntimeError):
        _prune()
    return {"channel": channel, **entry, "notes": release["notes"]}


def rollback(channel):
    if channel not in (*REPOS, "pinned"):
        raise ValueError("Rollback is for managed engines only")
    with _edit() as state:
        record = state.get(channel, {})
        if not record.get("previous"):
            raise ValueError("No previous version available")
        _verified(record["previous"])
        record["current"], record["previous"] = record["previous"], record["current"]
        record["auto"] = False
    return {"channel": channel, **record["current"], "auto": False}


def custom(path):
    executable = _executable(Path(path).expanduser())
    with _edit() as state:
        state["custom"] = {"path": str(executable)}
    return {"channel": "custom", "path": str(executable)}


def auto(channel, enabled):
    if channel not in REPOS:
        raise ValueError("Only stable, nightly and master can auto-update")
    with _edit() as state:
        record = state.setdefault(channel, {})
        if enabled:
            _verified(record.get("current"))
        record.update(auto=enabled, checked=0)
    return {"channel": channel, "auto": enabled}


def update_all():
    updates = {}
    for channel, record in _state().items():
        if channel not in REPOS or not record.get("auto"):
            continue
        with _edit() as state:
            rec = state[channel]
            # A check time in the future comes from a clock that ran ahead. Do not wait for it.
            if not rec.get("auto") or 0 <= time.time() - rec.get("checked", 0) < 86400:
                continue
            rec["checked"] = time.time()
        try:
            info = check(channel)
            if info["available"]:
                info = install(channel, _expected=rec)
            updates[channel] = info
        except ERRORS as exc:
            updates[channel] = {"error": str(exc)}
    return {"updates": updates, "ok": all("error" not in result for result in updates.values())}


def status():
    hints = []
    try:
        state = _state()
    except (OSError, ValueError) as exc:
        hints.append(str(exc))
        state = {}
    engines = {}
    for channel in CHANNELS:
        record = state.get(channel, {})
        current = record.get("current") or {}
        detail = {"version": current.get("version"), "auto": bool(record.get("auto")),
                  "rollback": (record.get("previous") or {}).get("signer") == SIGNER}
        try:
            path = resolve(channel)
            detail.update(installed=True, path=path)
            if channel == "system":
                try:
                    version = subprocess.check_output([path, "--ignore-config", "--version"],
                                                      stderr=subprocess.DEVNULL, timeout=4)
                    detail["version"] = version[:100].decode("utf8", "replace").strip()
                except (subprocess.SubprocessError, OSError):
                    detail["error"] = "System engine version probe failed"
        except (ValueError, OSError) as exc:
            detail.update(installed=False, error=str(exc))
        engines[channel] = detail
    deps = {name: shutil.which(name) for name in ("ffmpeg", "ffprobe", "aria2c", "node", "deno")}
    if not (deps["ffmpeg"] and deps["ffprobe"]):
        hints.append("Install ffmpeg for merging, conversion and probing.")
    if not deps["aria2c"]:
        hints.append("Install aria2 for multi-connection HTTP transfers.")
    if not deps["deno"] and not deps["node"]:
        hints.append("Install deno or nodejs for YouTube JavaScript challenges.")
    elif not deps["deno"]:
        hints.append("Node requires explicit --js-runtimes node in yt-dlp.")
    return {"engines": engines, "dependencies": deps, "hints": hints}


def doctor():
    result = status()
    system = result["engines"]["system"]
    if system["installed"]:
        cmd = [system["path"], "--ignore-config", "--no-plugin-dirs", "--verbose"]
        if result["dependencies"]["node"] and not result["dependencies"]["deno"]:
            cmd.extend(["--js-runtimes", "node"])
        try:
            # No URL is supplied, so yt-dlp reports capabilities and exits nonzero.
            probe = subprocess.run(cmd, capture_output=True, timeout=8)
            log = probe.stderr.decode("utf8", "replace")
            ejs = re.search(r"yt_dlp_ejs-([.\d]+)", log)
            js = re.search(r"JS runtimes: ([a-zA-Z0-9,. -]+)", log)
            system["ejs"] = ejs[1] if ejs else None
            system["javascript"] = js[1] if js else None
            if not ejs:
                result["hints"].append("Check yt-dlp-ejs availability for YouTube challenges.")
        except (OSError, subprocess.TimeoutExpired):
            result["hints"].append("System runtime probe failed.")
    return result


ERRORS = (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, EOFError,
          RuntimeError, http.client.HTTPException)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({"ok": False, "error": message}))
        raise SystemExit(1)


def main():
    parser = _Parser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for cmd in ("status", "doctor", "update-all"):
        commands.add_parser(cmd)
    commands.add_parser("custom").add_argument("path")
    for cmd in ("install", "rollback", "auto", "check"):
        sub = commands.add_parser(cmd)
        sub.add_argument("channel", choices=tuple(REPOS) + (("pinned",) if cmd in ("install", "rollback") else ()))
        if cmd == "install":
            sub.add_argument("--source", choices=REPOS)
            sub.add_argument("--version")
            sub.add_argument("--sha256")
        if cmd == "auto":
            sub.add_argument("enabled", choices=("on", "off"))
    args = vars(parser.parse_args())
    fn = {"status": status, "doctor": doctor, "update-all": update_all, "install": install,
          "custom": custom, "rollback": rollback, "check": check, "auto": auto}[args.pop("action")]
    if "enabled" in args:
        args["enabled"] = args["enabled"] == "on"
    try:
        result = {"ok": True, **fn(**args)}
    except ERRORS as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
