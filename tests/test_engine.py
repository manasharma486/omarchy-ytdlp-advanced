"""Network-free engine fixtures. No releases are installed outside the temp home."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import engine

fetch_release = engine._fetch


def build(version, channel):
    buf = io.BytesIO()
    buf.write(b"#!/usr/bin/env python3\n")
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("yt_dlp/version.py", f"__version__ = '{version}'\nCHANNEL = '{channel}'\n")
    blob = buf.getvalue()
    return hashlib.sha256(blob).hexdigest(), blob


class EngineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        env = patch.dict(os.environ, HOME=tmp.name, XDG_STATE_HOME=tmp.name, PATH=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        # These synthetic archives exercise state transitions. Real signature
        # verification and rejection paths are covered by test_engine_trust.py.
        authentication = patch("engine._authenticate_sums")
        authentication.start()
        self.addCleanup(authentication.stop)
        network = patch("engine._fetch")
        self.fetch = network.start()
        self.addCleanup(network.stop)

    def release(self, version="2026.01.01", channel="nightly"):
        digest, blob = build(version, channel)
        self.fetch.side_effect = [f"{digest}  yt-dlp\n".encode(), blob]
        return digest

    def test_absent_engines_do_not_silently_fallback(self):
        for channel in (*engine.CHANNELS, "../foo", "main", None):
            with self.subTest(channel=channel), self.assertRaises(ValueError):
                engine.resolve(channel)
        self.assertEqual(engine.update_all(), {"updates": {}, "ok": True})
        self.fetch.assert_not_called()
        self.assertFalse(engine._root().exists())

    def test_switch_rollback_and_integrity(self):
        self.release()
        engine.install("nightly")
        first = Path(engine.resolve("nightly"))
        self.assertEqual(first.stat().st_mode & 0o777, 0o700)
        self.release("2026.01.02")
        engine.install("nightly")
        second = Path(engine.resolve("nightly"))
        self.assertNotEqual(first, second)
        engine.auto("nightly", True)
        self.assertFalse(engine.rollback("nightly")["auto"])
        self.assertEqual(Path(engine.resolve("nightly")), first)
        second.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "integrity"):
            engine.rollback("nightly")
        self.assertEqual(Path(engine.resolve("nightly")), first)
        first.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "integrity"):
            engine.resolve("nightly")

    def test_pinned_channel_and_hash(self):
        digest = self.release(channel="stable")
        result = engine.install("pinned", version="2026.01.01", sha256=digest)
        self.assertEqual(result["version"], "2026.01.01")
        self.assertIn("/download/2026.01.01/", self.fetch.call_args.args[0])
        self.assertTrue(engine.resolve("pinned").endswith("/yt-dlp"))
        with self.assertRaises(ValueError):
            engine.auto("pinned", True)
        self.release(channel="stable")
        with self.assertRaisesRegex(ValueError, "supplied SHA256"):
            engine.install("pinned", version="2026.01.01", sha256="0" * 64)
        self.release(channel="stable")
        with self.assertRaisesRegex(ValueError, "does not match"):
            engine.install("pinned", version="2026.02.02")

    def test_reject_malformed_sources(self):
        for source in ("dev", "../fork", "https://example.com"):
            with self.assertRaises(ValueError):
                engine.install("pinned", version="2026.01.01", source=source)
        for value in (None, "../stable", "2026.01.01?test"):
            with self.assertRaises(ValueError):
                engine.install("pinned", version=value)
        for value in ("file:///tmp/example", "http://github.com", "https://github.com@example.org"):
            with self.assertRaises(ValueError):
                engine._allow(value)
        self.fetch.assert_not_called()

    def test_no_changes_after_bad_checksum(self):
        self.release(channel="master")
        engine.install("master")
        before = engine.resolve("master")
        self.fetch.side_effect = [b"0" * 64 + b" *yt-dlp\n", b"corrupted"]
        with self.assertRaisesRegex(ValueError, "checksum mismatch"):
            engine.install("master")
        self.assertEqual(engine.resolve("master"), before)
        self.fetch.side_effect = [(b"0" * 64 + b" *yt-dlp\n") * 2]
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            engine.install("master")
        self.assertEqual(engine.resolve("master"), before)

    def test_scheduled_update_and_backoff(self):
        self.release()
        engine.install("nightly")
        self.fetch.reset_mock()
        engine.update_all()
        self.fetch.assert_not_called()
        engine.auto("nightly", True)
        self.fetch.side_effect = [TimeoutError("temporarily down")]
        self.assertFalse(engine.update_all()["ok"])
        self.assertEqual(engine.update_all()["updates"], {})
        self.assertEqual(self.fetch.call_count, 1)
        with patch("engine.time.time", return_value=engine.time.time() + 90000):
            digest = self.release("2026.01.02")
            self.fetch.side_effect = [f"{digest}  yt-dlp\n".encode()] + list(self.fetch.side_effect)
            result = engine.update_all()["updates"]["nightly"]
            self.assertEqual(result["version"], "2026.01.02")

    def test_system_and_custom(self):
        executable = self.home / "yt-dlp"
        executable.write_text("#!/bin/sh\necho 2026.01.01\n")
        executable.chmod(0o700)
        self.assertEqual(engine.resolve(), str(executable))
        shim = self.home / "shim"
        shim.symlink_to(executable)
        engine.custom(str(shim))
        self.assertEqual(engine.resolve("custom"), str(shim))
        with self.assertRaises(ValueError):
            engine.custom("relative/path")
        self.assertEqual(engine.status()["engines"]["system"]["version"], "2026.01.01")
        self.fetch.assert_not_called()

    def test_corrupt_state_is_rejected(self):
        self.release()
        engine.install("nightly")
        state = engine._state()
        state["nightly"]["current"]["sha256"] = "../custom"
        (engine._root() / "channels.json").write_text(json.dumps(state))
        with self.assertRaisesRegex(ValueError, "Invalid engine"):
            engine.resolve("nightly")

        self.assertIn("channels.json", engine.status()["hints"][0])
        self.assertIn("system", engine.status()["engines"])

    def test_check_detects_missing_engine(self):
        digest = self.release()
        engine.install("nightly")
        Path(engine.resolve("nightly")).unlink()
        self.fetch.side_effect = [f"{digest}  yt-dlp\n".encode()]
        self.assertTrue(engine.check("nightly")["available"])

    def test_fetch_size_and_deadline(self):
        url = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
        with patch("engine.urllib.request.build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read1.side_effect = [b"1234"]
            with self.assertRaisesRegex(ValueError, "too large"):
                fetch_release(url, 3)
            response.read1.side_effect = [b"1", b"2"]
            with patch("engine.time.monotonic", side_effect=[0, 1, 91]):
                with self.assertRaises(TimeoutError):
                    fetch_release(url, 8)

    def test_concurrent_install_preserves_newer_state(self):
        digest, blob = build("2026.01.01", "nightly")
        def concurrent(url, limit):
            if url.endswith("SUMS"):
                with engine._edit() as state:
                    state["nightly"] = {"auto": False}
                return f"{digest}  yt-dlp\n".encode()
            return blob
        self.fetch.side_effect = concurrent
        with self.assertRaisesRegex(ValueError, "changed during update"):
            engine.install("nightly")
        self.assertEqual(engine._state()["nightly"], {"auto": False})

    def test_prune_preserves_rollback(self):
        versions = []
        for version in ("2026.01.01", "2026.01.02", "2026.01.03"):
            self.release(version)
            engine.install("nightly")
            binary = Path(engine.resolve("nightly"))
            versions.append(binary)
            os.utime(binary, (1, 1))
        self.assertFalse(versions[0].exists())
        self.assertTrue(versions[1].exists())
        self.assertTrue(versions[2].exists())

    def test_cli_json(self):
        for action, expected in ((["status"], 0), (["rollback", "master"], 1), (["check", "../"], 1)):
            command = [sys.executable, engine.__file__, *action]
            proc = subprocess.run(command, capture_output=True, timeout=5)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["ok"], expected == 0)
