import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import extras
import preferences as prefs


class TestPreferences(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = str(self.root / "settings.json")
        mock = patch.dict(os.environ, XDG_STATE_HOME=str(self.root))
        mock.start()
        self.addCleanup(mock.stop)

    def test_site(self):
        expected = {"example.org": {"quality": "720", "speed": "balanced"}}
        self.assertEqual(prefs.sites("EXAMPLE.org.", expected["example.org"])["sites"], expected)
        self.assertNotIn("foo.example.org", prefs.sites()["sites"])
        for bad in ("*.example.org", "x/@example.org", "https://site", "host:443", "x..y", "__proto__"):
            with self.assertRaises(ValueError):
                prefs.sites(bad, {"mode": "audio"})
        self.assertEqual(prefs.sites("example.org")["sites"], {})

    def test_private_settings(self):
        for key in ("proxy", "browser", "dest", "overwrite", "completion", "cookies_file",
                    "playlist", "engine", "headers", "archive", "filename", "referer"):
            with self.assertRaises(ValueError):
                prefs.sites("site.com", {key: "hidden"})
        with extras.store() as data:
            data["presets"] = {"Mobile": {"mode": "audio", "cookies_file": "hidden"},
                               "Private": {"browser": "hidden"}}
            data["rules"]["hidden"] = {"url": "https://hidden"}
        self.assertEqual(prefs.export_to(self.path)["omitted"], 1)
        self.assertNotIn("hidden", Path(self.path).read_text())
        self.assertEqual(Path(self.path).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            prefs.export_to(self.path)

    def test_defaults_stay_local(self):
        self.assertEqual(prefs.export_to(self.path)["presets"], 0)
        doc = json.loads(Path(self.path).read_text())
        doc["presets"]["Private Songs"] = {"mode": "video"}
        Path(self.path).write_text(json.dumps(doc))
        for preview in (True, False):
            self.assertEqual(prefs.import_from(self.path, preview)["skipped"], 1)
        with extras.store() as data:
            self.assertEqual(data["presets"], {})

    def test_merge(self):
        with extras.store() as data:
            data["presets"]["P"] = {"quality": "720"}
        doc = {"schema": prefs.VERSION, "presets": {"P": {"quality": "1080"}},
               "sites": {"x.org": {"mode": "audio"}}}
        Path(self.path).write_text(json.dumps(doc))
        preview = prefs.import_from(self.path, True)
        self.assertEqual(preview["skipped"], 1)
        self.assertFalse(prefs.sites()["sites"])
        prefs.import_from(self.path, False, preview["digest"])
        with extras.store() as data:
            self.assertEqual(data["presets"]["P"]["quality"], "720")
            self.assertEqual(data["sites"], doc["sites"])
        Path(self.path).write_text(json.dumps(doc) + "\n")
        with self.assertRaises(ValueError):
            prefs.import_from(self.path, False, preview["digest"])

    def test_invalid_backup(self):
        doc = {"schema": prefs.VERSION, "presets": {"New": {"mode": "video"}},
               "sites": {"x.org": {"engine": "custom"}}}
        for text in (json.dumps(doc), " " * (prefs.LIMIT + 1), '{"a":1,"a":2}'):
            Path(self.path).write_text(text)
            with self.assertRaises(ValueError):
                prefs.import_from(self.path, False)
        with extras.store() as data:
            self.assertEqual(data["presets"], {})
        link = self.root / "alias.json"
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            prefs.import_from(str(link), False)

    def test_dashboard(self):
        self.assertEqual(prefs.report(7)["total"], 0)
        self.assertFalse((extras.state() / "jobs.db").exists())
        Path(self.path).write_bytes(b"12345")
        now = time.time()
        with sqlite3.connect(extras.state() / "jobs.db") as db:
            self.addCleanup(db.close)
            db.execute("CREATE TABLE jobs (data TEXT)")
            for status, ago in (("completed", 0), ("completed", 0), ("failed", 0),
                                ("running", 0), ("cancelled", 12 * 86400)):
                job = dict(status=status, finished=now-ago, started=now-ago-5,
                           options={"mode": "audio"}, paths=[self.path])
                db.execute("INSERT INTO jobs VALUES (?)", (json.dumps(job),))
        report = prefs.report(7)
        self.assertEqual(report["counts"], {"completed": 2, "failed": 1})
        self.assertEqual(report["bytes"], 5)
        self.assertEqual(report["average"], 5)
        self.assertEqual(report["daily"][-1], 2)
        self.assertEqual(report["modes"], [("audio", 2)])
        self.assertEqual(prefs.report(30)["total"], 4)
