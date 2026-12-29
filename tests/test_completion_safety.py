"""Checks for work performed after the downloader exits."""
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import jobs


class CompletionSafety(unittest.TestCase):
    def test_history_reader_does_not_hold_lock_while_consumer_checks_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, XDG_STATE_HOME=tmp):
            with closing(jobs._connect(Path(tmp) / "madn.ytdlp")) as db:
                for i in range(70):
                    job = dict(id=str(i), status="completed")
                    db.execute("INSERT INTO jobs VALUES (?,?,?)", (str(i), i, json.dumps(job)))
                db.commit()
                db.execute("PRAGMA busy_timeout=100")
                with closing(jobs.iter_jobs()) as history:
                    self.assertEqual(next(history)["id"], "0")
                    with db:
                        db.execute("DELETE FROM jobs WHERE pos=10")
                    self.assertEqual(len(list(history)), 68)

    def test_folder_helper_rechecks_containment(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            dest = home / "dest"
            dest.mkdir()
            marker = home / "opened"
            opener = home / "xdg-open"
            opener.write_text(f"#!{sys.executable}\nimport sys\nfrom pathlib import Path\n"
                              "Path.home().joinpath('opened').write_text(sys.argv[1])\n")
            opener.chmod(0o700)
            env = dict(HOME=tmp, PATH=tmp)
            media = dest / "media.txt"
            media.touch()
            outside = home / "other.txt"
            outside.touch()
            (dest / "link.txt").symlink_to(outside)
            for path in (dest / "link.txt", media):
                subprocess.run([sys.executable, "-I", "-S", jobs.__file__, "--reveal", dest, path],
                               env=env, check=True, timeout=5)
                self.assertEqual(marker.exists(), path == media)
            self.assertEqual(marker.read_text(), str(dest))
