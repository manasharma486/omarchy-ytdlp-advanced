"""ZIP export: what goes in, in which order, and what can never happen to other files."""
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import archive

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "archive.py"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.src = self.tmp / "My Playlist"
        self.src.mkdir()
        self.events = []
        for name, value in (("PROGRESS_INTERVAL", 0),):
            mock = patch.object(archive, name, value)
            mock.start()
            self.addCleanup(mock.stop)

    def put(self, relative, data=b"x", base=None):
        path = (base or self.src) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def call(self, cancelled=lambda: False, **request):
        self.events = []
        code = archive.run(request, self.events.append, cancelled)
        last = self.events[-1]
        self.assertEqual(code, 1 if last["event"] == "error" else 0)
        return last

    def scan(self, source=None, sidecars=False):
        last = self.call(action="scan", source=str(source or self.src), sidecars=sidecars)
        self.assertEqual(last["event"], "done", last)
        return last

    def zip(self, dest="out.zip", source=None, sidecars=False, cancelled=lambda: False, **extra):
        request = dict(action="zip", source=str(source or self.src), dest=str(self.tmp / dest),
                       sidecars=sidecars, authorized=True)
        request.update(extra)
        return self.call(cancelled, **request)

    def names(self, dest="out.zip"):
        with zipfile.ZipFile(self.tmp / dest) as bundle:
            self.assertIsNone(bundle.testzip())
            return bundle.namelist()

    def leftovers(self, folder=None):
        return sorted(p.name for p in (folder or self.tmp).iterdir() if p.name.startswith("."))

    def skipped(self, event):
        return {item["path"]: item["reason"] for item in event["skipped"]}


class Contents(Case):
    def test_nested_playlist_keeps_natural_order_and_repeats(self):
        for name in ("10 - a.mp3", "2 - b.mp3", "1 - c.mp3", "Disc 2/1 - c.mp3", "Disc 2/10 - a.mp3",
                     "Disc 2/9 - z.flac", "Disc 10/1 - c.mp3", "Disc 2/Bonus/1 - c.mp3", "Ünï/✓.m4a"):
            self.put(name, name.encode())
        done = self.zip()
        self.assertEqual(done["event"], "done", done)
        self.assertEqual(self.names(), [
            "My Playlist/1 - c.mp3", "My Playlist/2 - b.mp3", "My Playlist/10 - a.mp3",
            "My Playlist/Disc 2/1 - c.mp3", "My Playlist/Disc 2/9 - z.flac", "My Playlist/Disc 2/10 - a.mp3",
            "My Playlist/Disc 2/Bonus/1 - c.mp3", "My Playlist/Disc 10/1 - c.mp3", "My Playlist/Ünï/✓.m4a"])
        self.assertEqual(done["files"], 9)
        with zipfile.ZipFile(self.tmp / "out.zip") as bundle:
            self.assertEqual(bundle.read("My Playlist/Disc 2/Bonus/1 - c.mp3"), b"Disc 2/Bonus/1 - c.mp3")
            self.assertEqual(bundle.read("My Playlist/1 - c.mp3"), b"1 - c.mp3")
        self.assertEqual(self.scan()["entries"], self.names())

    def test_folder_sidecars_follow_their_media(self):
        for name in ("01.mp4", "01.srt", "01.en.srt", "01.info.json", "cover.jpg", "list.m3u8",
                     "secret.txt", "settings.json", "notes.txt", "other.srt", "01.backup.txt", "01.xx-yy-zz.srt"):
            self.put(name)
        found = self.scan(sidecars=True)
        self.assertEqual({Path(n).name for n in found["entries"]},
                         {"01.mp4", "01.srt", "01.en.srt", "01.info.json", "cover.jpg", "list.m3u8"})
        self.assertEqual(self.skipped(found), dict.fromkeys(
            ("secret.txt", "settings.json", "notes.txt", "other.srt", "01.backup.txt", "01.xx-yy-zz.srt"),
            "unrelated"))
        self.assertEqual(self.zip(sidecars=True)["files"], 6)
        self.assertEqual(len(self.names()), 6)
        self.assertEqual(self.zip("plain.zip")["files"], 1)
        self.assertEqual(self.names("plain.zip"), ["My Playlist/01.mp4"])

    def test_sidecars_are_decided_per_directory(self):
        for name in ("a/01.mp3", "a/01.pt-BR.vtt", "a/Folder.PNG", "a/02.lrc", "b/01.jpg", "b/cover.jpg",
                     "b/list.m3u", "c/deep/03.opus", "c/set.cue", "c/cover.jpg", "all.m3u", "01.txt"):
            self.put(name)
        found = self.scan(sidecars=True)
        self.assertEqual(found["entries"], [
            "My Playlist/a/01.mp3", "My Playlist/a/01.pt-BR.vtt", "My Playlist/a/Folder.PNG",
            "My Playlist/all.m3u", "My Playlist/c/deep/03.opus", "My Playlist/c/set.cue"])
        self.assertEqual(self.skipped(found), dict.fromkeys(
            ("01.txt", "a/02.lrc", "b/01.jpg", "b/cover.jpg", "b/list.m3u", "c/cover.jpg"), "unrelated"))

    def test_single_file(self):
        base = self.tmp / "loose"
        for name in ("Song.mp3", "Song.lrc", "Song.info.json", "Song.jpg", "Song.de.srt", "Song.mp4",
                     "Song 2.mp3", "Song 2.jpg", "Songbook.txt", "Song.live.mp3", "Song.live.srt",
                     "cover.jpg", "notes.txt", "Song.secret.json"):
            self.put(name, name.encode(), base)
        self.assertEqual(self.zip("one.zip", source=base / "Song.mp3")["files"], 1)
        self.assertEqual(self.names("one.zip"), ["Song.mp3"])
        done = self.zip("with.zip", source=base / "Song.mp3", sidecars=True)
        self.assertEqual(self.names("with.zip"),
                         ["Song.mp3", "Song.de.srt", "Song.info.json", "Song.jpg", "Song.lrc"])
        self.assertEqual(done["skipped"], [])
        found = self.scan(base / "Song.mp3", True)
        self.assertEqual((found["kind"], found["suggested"], found["files"]), ("file", "Song.zip", 5))
        self.assertEqual(self.call(action="scan", source=str(base / "notes.txt"), sidecars=False)["event"], "error")

    def test_links_and_special_files_are_skipped(self):
        outside = self.put("outside.mp3", b"private", self.tmp / "elsewhere")
        self.put("01.mp3")
        self.put(".hidden.mp3")
        self.put(".cache/02.mp3")
        self.put("clip.mp3.part")
        self.put("bad\\name.mp3")
        (self.src / "link.mp3").symlink_to(outside)
        (self.src / "linked").symlink_to(outside.parent, target_is_directory=True)
        (self.src / "loop").symlink_to(self.src, target_is_directory=True)
        os.mkfifo(self.src / "pipe.mp3")
        os.symlink(b"\xff.mp3", os.fsencode(self.src) + b"/\xff-link.mp3")
        Path(os.fsdecode(os.fsencode(self.src) + b"/\xfe.mp3")).write_bytes(b"x")
        done = self.zip()
        self.assertEqual(self.names(), ["My Playlist/01.mp3"])
        reasons = self.skipped(done)
        self.assertEqual(reasons.pop("?.mp3"), "name is not valid UTF-8")
        self.assertEqual(reasons.pop("?-link.mp3"), "symbolic link")
        self.assertEqual(reasons, {
            ".hidden.mp3": "hidden", ".cache": "hidden", "clip.mp3.part": "unsupported type",
            "bad?name.mp3": "unsafe name", "link.mp3": "symbolic link", "linked": "symbolic link",
            "loop": "symbolic link", "pipe.mp3": "not a regular file"})
        self.assertEqual(done["skipped_total"], 10)
        json.dumps(done).encode("utf-8")

    def test_names_stay_inside_the_top_folder(self):
        for name in ("a/b/c.mp3", "..x/1.mp3", "C:evil.mp3", "a/..b.mp3", " lead.mp3"):
            self.put(name)
        self.zip(sidecars=True)
        for name in self.names():
            parts = name.split("/")
            self.assertEqual(parts[0], "My Playlist")
            self.assertFalse(name.startswith("/") or "\\" in name or ".." in parts or "" in parts, name)
        with TemporaryDirectory(dir=self.tmp) as out:
            with zipfile.ZipFile(self.tmp / "out.zip") as bundle:
                bundle.extractall(out)
            self.assertEqual([p.name for p in Path(out).iterdir()], ["My Playlist"])

    def test_metadata(self):
        song = self.put("01.mp3", b"abc")
        text = self.put("01.txt", b"words " * 200)
        os.utime(song, (1_600_000_000, 1_600_000_000))
        os.utime(text, (100, 100))
        os.chmod(song, 0o600)
        self.zip(sidecars=True)
        with zipfile.ZipFile(self.tmp / "out.zip") as bundle:
            media, note = bundle.getinfo("My Playlist/01.mp3"), bundle.getinfo("My Playlist/01.txt")
            self.assertEqual(media.compress_type, zipfile.ZIP_STORED)
            self.assertEqual(note.compress_type, zipfile.ZIP_DEFLATED)
            self.assertEqual(media.external_attr >> 16, 0o100644)
            self.assertEqual(media.date_time, __import__("time").localtime(1_600_000_000)[:6])
            self.assertEqual(note.date_time, (1980, 1, 1, 0, 0, 0))
            self.assertEqual(bundle.read(note), b"words " * 200)


class Safety(Case):
    def setUp(self):
        super().setUp()
        self.song = self.put("01.mp3", b"song")

    def error(self, **options):
        last = self.zip(**options)
        self.assertEqual(last["event"], "error", last)
        self.assertLessEqual(len(last["error"]), 400)
        self.assertNotIn(str(self.tmp), last["error"])
        self.assertEqual(self.leftovers(), [])
        return last["error"]

    def test_requires_authorization(self):
        for value in (None, False, "true", 1):
            with self.subTest(value=value):
                self.assertIn("allowed to share", self.error(authorized=value))
        last = self.call(action="zip", source=str(self.src), dest=str(self.tmp / "out.zip"), sidecars=False)
        self.assertIn("allowed to share", last["error"])
        self.assertFalse((self.tmp / "out.zip").exists())

    def test_never_overwrites(self):
        existing = self.tmp / "out.zip"
        existing.write_bytes(b"keep me")
        self.assertEqual(self.error(), "File exists")
        self.assertEqual(existing.read_bytes(), b"keep me")
        (self.tmp / "dangling.zip").symlink_to(self.tmp / "nowhere.zip")
        self.assertEqual(self.error(dest="dangling.zip"), "File exists")
        self.assertFalse((self.tmp / "nowhere.zip").exists())

    def test_destination_appearing_during_the_run_is_kept(self):
        target = self.tmp / "out.zip"
        real = archive.publish

        def late(*args):
            target.write_bytes(b"someone else")
            return real(*args)
        with patch.object(archive, "publish", late):
            self.assertEqual(self.error(), "File exists")
        self.assertEqual(target.read_bytes(), b"someone else")

    def test_no_hard_links_means_no_publish(self):
        with patch.object(os, "link", side_effect=PermissionError(1, "Operation not permitted")):
            self.assertIn("hard links", self.error())
        self.assertFalse((self.tmp / "out.zip").exists())

    def test_temp_file_of_another_owner_is_not_removed(self):
        def replace(temp, name, folder):
            os.unlink(temp, dir_fd=folder)
            os.close(os.open(temp, os.O_CREAT | os.O_WRONLY, dir_fd=folder))
            raise ValueError("stop")
        with patch.object(archive, "publish", replace):
            self.assertEqual(self.zip()["error"], "stop")
        self.assertEqual(len(self.leftovers()), 1)

    def test_bad_destinations(self):
        (self.tmp / "file").write_bytes(b"")
        for dest, message in (("out.tar", ".zip"), (".zip", ".zip"),
                              ("missing/out.zip", "Destination"), ("file/out.zip", "real folder"),
                              ("a/../out.zip", "'..'"), ("bad\nname.zip", "not usable")):
            with self.subTest(dest=dest):
                self.assertIn(message, self.error(dest=dest))
        for dest in ("out.zip", "./out.zip", "~/out.zip", "", None, 5, str(self.tmp / "out.zip") + "/"):
            with self.subTest(dest=dest):
                last = self.call(action="zip", source=str(self.src), dest=dest, sidecars=False, authorized=True)
                self.assertEqual(last["event"], "error")
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["My Playlist", "file"])

    def test_bad_sources(self):
        (self.tmp / "alias").symlink_to(self.src, target_is_directory=True)
        (self.tmp / "song-link.mp3").symlink_to(self.song)
        os.mkfifo(self.tmp / "pipe.mp3")
        for source, message in ((self.tmp / "alias", "symbolic link"), (self.tmp / "song-link.mp3", "symbolic link"),
                                (self.tmp / "alias" / "01.mp3", "symbolic link"), (self.tmp / "none", "Source"),
                                (self.tmp / "pipe.mp3", "regular file"), ("/", "root"), ("relative/dir", "absolute"),
                                (str(self.src) + "/../My Playlist", "'..'"), (None, "absolute")):
            with self.subTest(source=source):
                last = self.call(action="zip", source=source and str(source), dest=str(self.tmp / "out.zip"),
                                 sidecars=False, authorized=True)
                self.assertIn(message, last.get("error", ""))
                scan = self.call(action="scan", source=source and str(source), sidecars=False)
                self.assertIn(message, scan.get("error", ""))
        self.assertFalse((self.tmp / "out.zip").exists())

    def test_symlinked_ancestors_are_rejected(self):
        (self.tmp / "real" / "sub").mkdir(parents=True)
        (self.tmp / "alias").symlink_to(self.tmp / "real", target_is_directory=True)
        self.assertIn("symbolic link", self.error(dest="alias/sub/out.zip"))
        self.assertIn("symbolic link", self.error(dest="alias/out.zip"))
        self.assertEqual(list((self.tmp / "real" / "sub").iterdir()), [])
        self.put("02.mp3", b"two", self.tmp / "real" / "sub")
        self.assertIn("symbolic link", self.error(source=self.tmp / "alias" / "sub"))

    def test_folder_swapped_for_a_link_after_the_scan(self):
        self.put("sub/02.mp3", b"two")
        private = self.put("02.mp3", b"private", self.tmp / "private")
        real = archive.Reader.open

        def swap(reader, folders, name):
            if folders and (self.src / "sub").is_dir() and not (self.src / "sub").is_symlink():
                (self.src / "sub").rename(self.tmp / "moved")
                (self.src / "sub").symlink_to(private.parent, target_is_directory=True)
            return real(reader, folders, name)
        with patch.object(archive.Reader, "open", swap):
            done = self.zip()
        self.assertEqual(self.names(), ["My Playlist/01.mp3"])
        self.assertEqual(done["skipped"][0]["path"], "My Playlist/sub/02.mp3")

    def test_destination_inside_source_is_not_packed(self):
        self.put("old.zip", b"not media")
        seen = []
        real = archive.Scan.listing

        def spy(scan, folder):
            seen.extend(os.listdir(folder))
            return real(scan, folder)
        for name in ("inner.zip", "inner.mp3.zip"):
            with patch.object(archive.Scan, "listing", spy):
                done = self.zip(f"My Playlist/{name}")
            self.assertEqual(done["event"], "done", done)
            self.assertEqual(self.names(f"My Playlist/{name}"), ["My Playlist/01.mp3"])
            self.assertEqual(self.leftovers(self.src), [])
        self.assertFalse(any(name.endswith(".part") for name in seen))
        # Even a scan that sees the temporary file must not add it: same inode as the output.
        scan = archive.Scan

        def include_output(*args, **kwargs):
            found = scan(*args, **kwargs)
            place = os.open(self.src, os.O_RDONLY)
            found.extra = place
            return found
        original = archive.copy

        def copy(bundle, reader, item, own, tick, cancelled):
            temp = [n for n in os.listdir(self.src) if n.endswith(".part")][0]
            info = os.stat(self.src / temp)
            fake = ("My Playlist/x.mp3", (), temp, info.st_size, info.st_mtime_ns, info.st_dev, info.st_ino)
            self.assertEqual(original(bundle, reader, fake, own, tick, cancelled), "is the archive itself")
            return original(bundle, reader, item, own, tick, cancelled)
        with patch.object(archive, "copy", copy):
            self.assertEqual(self.zip("My Playlist/again.zip")["files"], 1)

    def test_originals_are_untouched(self):
        self.put("sub/02.flac", os.urandom(5000))
        self.put("01.jpg", b"art")
        os.utime(self.song, ns=(1_500_000_000_123_456_789, 1_500_000_000_123_456_789))
        before = {p: (digest(p), p.stat().st_mtime_ns, p.stat().st_mode, p.stat().st_ino)
                  for p in self.src.rglob("*") if p.is_file()}
        self.assertEqual(self.zip(sidecars=True)["files"], 3)
        after = {p: (digest(p), p.stat().st_mtime_ns, p.stat().st_mode, p.stat().st_ino)
                 for p in self.src.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_files_that_vanish_or_change_are_reported(self):
        gone = self.put("02.mp3", b"gone")
        grown = self.put("03.mp3", b"grow")
        short = self.put("04.mp3", b"s" * 5000)
        self.put("05.mp3", b"last")
        real = archive.Reader.open

        def meddle(reader, folders, name):
            if name == "02.mp3":
                gone.unlink()
            if name == "03.mp3":
                grown.write_bytes(b"grown since the scan")
            return real(reader, folders, name)
        read = os.read

        def truncated(fd, count):
            if os.fstat(fd).st_size == 5000 and os.lseek(fd, 0, os.SEEK_CUR) >= 2000:
                return b""
            return read(fd, count)
        with patch.object(archive.Reader, "open", meddle), patch.object(archive, "CHUNK", 1000), \
                patch.object(os, "read", truncated):
            done = self.zip()
        self.assertEqual(done["event"], "done", done)
        self.assertEqual(self.names(), ["My Playlist/01.mp3", "My Playlist/05.mp3"])
        self.assertEqual((done["files"], done["bytes"]), (2, 8))
        self.assertEqual(self.skipped(done), {"My Playlist/02.mp3": "vanished",
                                              "My Playlist/03.mp3": "changed during export",
                                              "My Playlist/04.mp3": "changed during export"})
        self.assertEqual(self.events[-2]["bytes"], self.events[-2]["total_bytes"])
        self.assertEqual(short.stat().st_size, 5000)

    def test_failed_archive_is_not_published(self):
        with patch.object(zipfile.ZipFile, "_write_end_record", side_effect=OSError("simulated")):
            self.error()
        self.assertFalse((self.tmp / "out.zip").exists())

    def test_limits(self):
        self.put("02.mp3")
        self.put("03.mp3")
        with patch.object(archive, "MAX_FILES", 2):
            self.assertIn("Too many files", self.error())
        with patch.object(archive, "MAX_VISITED", 2):
            self.assertIn("too large", self.error())
        with patch.object(archive, "MAX_DEPTH", 2):
            self.put("a/b/c/deep.mp3")
            self.assertEqual(self.skipped(self.scan()), {"a/b": "nested too deeply"})
        with patch.object(archive, "MARGIN", 1 << 62):
            self.assertIn("Not enough free space", self.error())
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertIn("No media files", self.error(source=empty))
        self.assertEqual(self.scan(empty)["files"], 0)
        for request in (None, [], {}, {"action": "delete"}, {"action": "scan", "source": str(self.src), "sidecars": "yes"}):
            events = []
            self.assertEqual(archive.run(request, events.append), 1)
            self.assertEqual(events[-1]["event"], "error")


class Streaming(Case):
    def test_large_file_round_trip_and_progress(self):
        data = os.urandom(300_000)
        self.put("01.mp3", data)
        self.put("02.mp3", b"tiny")
        self.put("03.mp3", b"")
        with patch.object(archive, "CHUNK", 4096):
            done = self.zip()
        with zipfile.ZipFile(self.tmp / "out.zip") as bundle:
            self.assertEqual(hashlib.sha256(bundle.read("My Playlist/01.mp3")).hexdigest(),
                             hashlib.sha256(data).hexdigest())
            self.assertEqual(bundle.read("My Playlist/03.mp3"), b"")
        progress = [e for e in self.events if e["event"] == "progress"]
        self.assertGreater(len(progress), 70)
        self.assertEqual(self.events[-1], done)
        for earlier, later in zip(progress, progress[1:]):
            self.assertLessEqual(earlier["bytes"], later["bytes"])
            self.assertLessEqual(earlier["files"], later["files"])
        self.assertTrue(all(e["total_files"] == 3 and e["total_bytes"] == 300_004 for e in progress))
        self.assertEqual((progress[0]["files"], progress[0]["bytes"]), (0, 0))
        self.assertEqual((progress[-1]["files"], progress[-1]["bytes"]), (3, 300_004))
        self.assertEqual((done["files"], done["bytes"], done["path"]), (3, 300_004, str(self.tmp / "out.zip")))
        # A private source stays private in a shared destination folder.
        self.assertEqual(stat.S_IMODE(os.stat(self.tmp / "out.zip").st_mode) & 0o077, 0)

    def test_progress_is_throttled(self):
        self.put("01.mp3", b"z" * 200_000)
        with patch.object(archive, "CHUNK", 1024), patch.object(archive, "PROGRESS_INTERVAL", 3600):
            self.zip()
        self.assertEqual([(e["event"], e.get("files")) for e in self.events],
                         [("progress", 0), ("progress", 1), ("done", 1)])

    def test_zip64_entries(self):
        self.put("01.mp3", b"sixty-four")
        with patch.object(archive, "ZIP64_FROM", 0):
            self.zip()
        raw = (self.tmp / "out.zip").read_bytes()
        self.assertEqual(raw[4:6], (45).to_bytes(2, "little"))       # version needed: ZIP64
        self.assertIn(b"\x01\x00\x10\x00", raw[:80])                 # ZIP64 extra field in the local header
        with zipfile.ZipFile(self.tmp / "out.zip") as bundle:
            self.assertEqual(bundle.read("My Playlist/01.mp3"), b"sixty-four")
        self.zip("plain.zip")
        self.assertEqual((self.tmp / "plain.zip").read_bytes()[4:6], (20).to_bytes(2, "little"))

    def test_cancel_mid_file(self):
        song = self.put("01.mp3", os.urandom(100_000))
        before = (digest(song), song.stat().st_mtime_ns)
        calls = []

        def cancelled():
            calls.append(1)
            return len(calls) > 12
        with patch.object(archive, "CHUNK", 4096):
            last = self.zip(cancelled=cancelled)
        self.assertEqual(last, {"event": "cancelled"})
        self.assertLess(self.events[-2]["bytes"], 100_000)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["My Playlist"])
        self.assertEqual(before, (digest(song), song.stat().st_mtime_ns))

    def test_cancel_points(self):
        self.put("01.mp3")
        self.assertEqual(self.call(lambda: True, action="scan", source=str(self.src), sidecars=False),
                         {"event": "cancelled"})
        self.assertEqual(self.zip(cancelled=lambda: True), {"event": "cancelled"})
        synced = []
        with patch.object(os, "fsync", side_effect=synced.append):
            self.assertEqual(self.zip(cancelled=lambda: bool(synced)), {"event": "cancelled"})
        self.assertTrue(synced)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["My Playlist"])


class CommandLine(Case):
    def run_cli(self, request, raw=None):
        env = {"PATH": os.defpath, "HOME": str(self.tmp / "home"), "XDG_STATE_HOME": str(self.tmp / "state"),
               "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}
        proc = subprocess.run([sys.executable, str(SCRIPT)], input=raw or json.dumps(request).encode(),
                              capture_output=True, env=env, cwd=self.tmp, timeout=30)
        self.assertEqual(proc.stderr, b"")
        return proc.returncode, [json.loads(line) for line in proc.stdout.decode().splitlines()]

    def test_scan(self):
        self.put("2.mp3", b"ab")
        self.put("10.mp3", b"abc")
        self.put("ü/1.mp3")
        code, events = self.run_cli({"action": "scan", "source": str(self.src), "sidecars": False})
        self.assertEqual(code, 0)
        self.assertEqual(events, [{"event": "done", "kind": "folder", "suggested": "My Playlist.zip", "files": 3,
                                   "bytes": 6, "skipped": [], "skipped_total": 0, "entries": [
                                       "My Playlist/2.mp3", "My Playlist/10.mp3", "My Playlist/ü/1.mp3"]}])
        self.assertFalse((self.tmp / "home").exists() or (self.tmp / "state").exists())

    def test_errors_exit_with_one(self):
        self.put("1.mp3")
        request = {"action": "zip", "source": str(self.src), "dest": str(self.tmp / "o.zip"), "sidecars": False}
        code, events = self.run_cli(request)
        self.assertEqual((code, events[-1]["event"]), (1, "error"))
        self.assertEqual(self.run_cli(None, b"{not json")[1], [{"event": "error", "error": "Invalid request"}])
        code, events = self.run_cli(None, b" " * (archive.LIMIT + 1))
        self.assertEqual((code, events), (1, [{"event": "error", "error": "Request too large"}]))
        code, events = self.run_cli(dict(request, authorized=True))
        self.assertEqual((code, events[-1]["event"], events[-1]["path"]), (0, "done", str(self.tmp / "o.zip")))

    def test_sigterm_cancels(self):
        big = self.src / "big.mkv"
        with big.open("wb") as handle:
            handle.truncate(48 * 1024 * 1024)
        helper = self.tmp / "slow.py"
        helper.write_text("import sys, time\n"
                          f"sys.path.insert(0, {str(REPO)!r})\n"
                          "import archive\n"
                          "archive.CHUNK = 4096\n"
                          "archive.PROGRESS_INTERVAL = 0\n"
                          "read = archive.os.read\n"
                          "def slow(fd, count):\n"
                          "    time.sleep(0.002)\n"
                          "    return read(fd, count)\n"
                          "archive.os.read = slow\n"
                          "sys.exit(archive.main())\n")
        env = {"PATH": os.defpath, "HOME": str(self.tmp / "home"), "PYTHONDONTWRITEBYTECODE": "1"}
        proc = subprocess.Popen([sys.executable, str(helper)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, cwd=self.tmp)
        self.addCleanup(proc.kill)
        proc.stdin.write(json.dumps({"action": "zip", "source": str(self.src), "dest": str(self.tmp / "o.zip"),
                                     "sidecars": False, "authorized": True}).encode())
        proc.stdin.close()
        lines = []
        for line in proc.stdout:
            lines.append(json.loads(line))
            if lines[-1].get("bytes", 0) > 0 and proc.poll() is None and len(lines) < 1000:
                if not any(n.endswith(".part") for n in os.listdir(self.tmp)):
                    self.fail("no temporary file while writing")
                proc.send_signal(signal.SIGTERM)
                break
        lines += [json.loads(line) for line in proc.stdout]
        self.assertEqual(proc.wait(timeout=20), 0)
        self.assertEqual(proc.stderr.read(), b"")
        proc.stdout.close()
        proc.stderr.close()
        self.assertEqual(lines[-1], {"event": "cancelled"})
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["My Playlist", "slow.py"])
        self.assertEqual(big.stat().st_size, 48 * 1024 * 1024)


class Interface(unittest.TestCase):
    """Archive.qml only uses catalog keys that every language provides."""
    LANGUAGES = ("en", "de", "es-MX", "fr", "hi", "pt-BR")

    def table(self, language):
        return json.loads((REPO / "omarchy" / "i18n" / f"{language}.json").read_text(encoding="utf-8"))

    def test_keys(self):
        source = (REPO / "omarchy" / "Archive.qml").read_text(encoding="utf-8")
        self.assertTrue(source.startswith("pragma ComponentBehavior: Bound"))
        self.assertNotRegex(source, r"\bText \{")
        self.assertEqual(re.findall(r"\bt\((?!\"[\w.-]+\"\))", source), [])
        used = set(re.findall(r'\bt\("([\w.-]+)"\)', source))
        self.assertTrue(all(key.startswith("zip.") or key == "cancel" for key in used), used)
        placeholders = re.compile(r"%[0-9]+")
        english = {k: v for k, v in self.table("en").items() if k.startswith("zip.")}
        self.assertEqual({key for key in used if key.startswith("zip.")}, set(english))
        for language in self.LANGUAGES:
            table = self.table(language)
            with self.subTest(language=language):
                self.assertEqual(used - set(table), set())
                self.assertEqual({k for k in table if k.startswith("zip.")}, set(english))
                for key, text in english.items():
                    self.assertTrue(table[key].strip())
                    self.assertCountEqual(placeholders.findall(text), placeholders.findall(table[key]), key)


if __name__ == "__main__":
    unittest.main()
