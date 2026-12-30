"""Private transfer folders under hostile, damaged and interrupted conditions.

In-process helpers plus the real launch and cleanup processes. No network, no user state.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

import jobs


def hexes():
    return uuid.uuid4().hex


class Folders(unittest.TestCase):
    """The folder helpers alone, driven with records a queue could hold after damage or tampering."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = str(self.home)
        self.enterContext(patch.dict(os.environ, HOME=root, PATH=root, XDG_STATE_HOME=root))
        self.dest = self.home / "dest"
        self.dest.mkdir()

    def job(self, **fields):
        return dict({"id": hexes(), "options": {"dest": str(self.dest)}}, **fields)

    def made(self, job, group="native", files=("clip.part",)):
        """A committed folder of an interrupted download."""
        path, identity = jobs._prepare_scratch(job, group)
        job.setdefault("scratch_identity", {})[group] = identity
        for name in files:
            (path / name).write_text("partial")
        return path, identity

    def hidden(self):
        return sorted(p.name for p in self.dest.iterdir() if p.name.startswith(".madn-"))

    def cleanup(self, request):
        process = jobs._helper("--cleanup", request, subprocess.PIPE)
        output, _ = process.communicate(timeout=10)
        return process.returncode, output.decode()

    def assert_fresh(self, job, path, identity):
        self.assertEqual(path.parent, self.dest)
        self.assertEqual(path.name, f".madn-{job['id']}-native-{identity['suffix']}")
        self.assertEqual(os.listdir(path), [".owner-" + identity["token"]])
        self.assertEqual(path.stat().st_mode & 0o777, 0o700)

    def test_damaged_identity_gets_a_fresh_folder_instead_of_blocking_every_retry(self):
        good = hexes()
        for damaged in ({"suffix": "../../outside", "token": good}, {"suffix": good}, {},
                        {"suffix": good, "token": good.upper()}, {"suffix": good, "token": good, "key": "none"},
                        {"suffix": good + "/x", "token": good, "key": [1, 2]}, "text", 5, [1], [1, 2, 3], True):
            with self.subTest(identity=damaged):
                job = self.job(scratch_identity={"native": damaged})
                path, identity = jobs._prepare_scratch(job, "native")
                self.assertIsNot(identity, damaged)
                self.assert_fresh(job, path, identity)
        self.assertFalse((self.home / "outside").exists())

    def test_damaged_record_of_all_folders_names_no_folder(self):
        for damaged in (None, [], "native", 7, [["native", 1]]):
            with self.subTest(record=damaged):
                job = self.job(scratch_identity=damaged)
                path, identity = jobs._prepare_scratch(job, "native")
                self.assert_fresh(job, path, identity)
                # Removal after a delete must not stop at this record either.
                jobs._clear_scratch(job, "native")
                jobs._clear_abandoned(dict(job, status="completed", path=str(self.dest / "a.mp4")), "native")
                self.assertTrue(path.exists())

    def test_folder_replaced_by_a_link_to_a_forged_folder_is_not_adopted(self):
        job = self.job()
        path, identity = self.made(job)
        kept = self.home / "moved"
        path.rename(kept)
        forged = self.home / "forged"
        forged.mkdir(mode=0o700)
        (forged / (".owner-" + identity["token"])).touch(mode=0o600)
        (forged / "victim.part").write_text("someone else's")
        path.symlink_to(forged, target_is_directory=True)
        again, fresh = jobs._prepare_scratch(job, "native")
        self.assertNotEqual(again, path)
        self.assertNotEqual(fresh["suffix"], identity["suffix"])
        # Neither removal path follows the link or trusts the copied marker.
        jobs._clear_scratch(job, "native")
        jobs._drop_unused_scratch(path, identity)
        self.assertEqual(self.cleanup(dict(job, group="native", path="", status="stopped"))[0], 0)
        self.assertTrue(path.is_symlink())
        self.assertEqual((forged / "victim.part").read_text(), "someone else's")
        self.assertTrue((forged / (".owner-" + identity["token"])).exists())
        self.assertEqual((kept / "clip.part").read_text(), "partial")

    def test_folder_that_stopped_being_private_is_neither_reused_nor_emptied(self):
        def loosen(path, marker):
            path.chmod(0o750)

        def marker_link(path, marker):
            marker.unlink()
            marker.symlink_to(self.home / "elsewhere")
            (self.home / "elsewhere").touch()

        def marker_written(path, marker):
            marker.write_text("x")

        def marker_shared(path, marker):
            os.link(marker, self.home / ("copy-" + hexes()))

        def marker_readable(path, marker):
            marker.chmod(0o644)

        def marker_folder(path, marker):
            marker.unlink()
            marker.mkdir(mode=0o700)

        for change in (loosen, marker_link, marker_written, marker_shared, marker_readable, marker_folder):
            with self.subTest(change=change.__name__):
                job = self.job()
                path, identity = self.made(job)
                change(path, path / (".owner-" + identity["token"]))
                again, fresh = jobs._prepare_scratch(job, "native")
                self.assertNotEqual(again, path)
                self.assert_fresh(job, again, fresh)
                jobs._clear_scratch(job, "native")
                self.cleanup(dict(job, group="native", path="", status="stopped"))
                self.assertEqual((path / "clip.part").read_text(), "partial")

    @unittest.skipIf(os.geteuid() == 0, "root opens any folder")
    def test_unreadable_old_folder_does_not_fail_the_retry(self):
        job = self.job()
        path, identity = self.made(job)
        path.chmod(0)
        self.addCleanup(path.chmod, 0o700)
        again, fresh = jobs._prepare_scratch(job, "native")
        self.assertNotEqual(again, path)
        self.assert_fresh(job, again, fresh)
        jobs._clear_scratch(job, "native")
        path.chmod(0o700)
        self.assertEqual((path / "clip.part").read_text(), "partial")

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_destination_that_cannot_hold_a_folder_leaves_nothing_behind(self):
        blocked = self.home / "file"
        blocked.write_text("a file, not a folder")
        locked = self.home / "locked"
        locked.mkdir(mode=0o500)
        self.addCleanup(locked.chmod, 0o700)
        for dest in (blocked, blocked / "below", locked, locked / "below"):
            with self.subTest(dest=dest.relative_to(self.home)):
                job = {"id": hexes(), "options": {"dest": str(dest)}}
                made = []
                with self.assertRaises(OSError):
                    jobs._prepare_scratch(job, "native", made)
                (path, identity), = made
                self.assertFalse(path.exists())
                jobs._drop_unused_scratch(path, identity)  # As the launcher does on its way out.
        self.assertEqual(blocked.read_text(), "a file, not a folder")
        self.assertEqual(os.listdir(locked), [])

    def test_missing_destination_is_created_and_the_folder_is_private_under_any_umask(self):
        previous = os.umask(0)
        self.addCleanup(os.umask, previous)
        job = {"id": hexes(), "options": {"dest": str(self.home / "new" / "deeper")}}
        path, identity = jobs._prepare_scratch(job, "native")
        self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertEqual((path / (".owner-" + identity["token"])).stat().st_mode & 0o777, 0o600)
        # The folders made on the way belong to the user's own tree and follow the umask.
        self.assertEqual((self.home / "new").stat().st_mode & 0o777, 0o777)

    def test_taking_back_never_removes_a_replacement_or_follows_a_link(self):
        job = self.job()
        path, identity = jobs._prepare_scratch(job, "native")
        moved = self.home / "moved"
        path.rename(moved)
        path.mkdir(mode=0o700)
        marker = ".owner-" + identity["token"]
        (path / marker).touch(mode=0o600)
        jobs._drop_unused_scratch(path, identity)
        self.assertEqual(os.listdir(path), [marker])  # Another inode under the recorded name.
        self.assertEqual(os.listdir(moved), [marker])
        shutil.rmtree(path)
        path.symlink_to(moved, target_is_directory=True)
        jobs._drop_unused_scratch(path, identity)
        self.assertTrue(path.is_symlink())
        self.assertEqual(os.listdir(moved), [marker])
        path.unlink()
        # A name recorded before the folder existed: nothing there, nothing to do.
        jobs._drop_unused_scratch(path, {"suffix": identity["suffix"], "token": identity["token"]})
        moved.rename(path)
        jobs._drop_unused_scratch(path, identity)
        self.assertEqual(self.hidden(), [])

    def test_folder_recorded_by_an_earlier_release_is_resumed_and_removed_when_empty(self):
        job = self.job()
        legacy = self.dest / f".madn-{job['id']}-native"
        legacy.mkdir(mode=0o700)
        (legacy / "clip.part").write_text("partial")
        job["scratch_identity"] = {"native": jobs._scratch_key(legacy.stat())}
        path, identity = jobs._prepare_scratch(job, "native")
        self.assertEqual(path, legacy)
        self.assertEqual(identity, job["scratch_identity"]["native"])
        self.assertEqual(os.listdir(legacy), ["clip.part"])
        request = dict(job, group="native", path=str(self.dest / "clip.mp4"), status="completed")
        self.assertEqual(self.cleanup(request)[0], 0)
        self.assertEqual(os.listdir(legacy), ["clip.part"])  # Its own folder is never emptied.
        (legacy / "clip.part").unlink()
        self.assertEqual(self.cleanup(request)[0], 0)
        self.assertFalse(legacy.exists())
        # The same name with another inode was made by somebody else. The recorded
        # folder is kept alive under another name, so its inode number cannot be reused.
        legacy.mkdir(mode=0o700)
        job["scratch_identity"] = {"native": jobs._scratch_key(legacy.stat())}
        legacy.rename(self.dest / "moved-aside")
        legacy.mkdir(mode=0o700)
        (legacy / "other.part").write_text("unrelated")
        path, identity = jobs._prepare_scratch(job, "native")
        self.assertNotEqual(path, legacy)
        jobs._clear_scratch(job, "native")
        self.assertEqual((legacy / "other.part").read_text(), "unrelated")

    def test_only_recognised_partial_files_are_removed(self):
        job = self.job()
        path, identity = self.made(job, files=())
        outside = self.home / "outside.part"
        outside.write_text("linked")
        gone = ["a.mp4.part", "a.part-Frag12", "a.mp4.ytdl", "a.f137.mp4", "a.f251-9.webm", "a.mp4.aria2",
                "UPPER.PART", "b.f140.m4a", "deep/er/c.part", "deep/d.f18.mp4"]
        kept = ["a.mp4", "notes.txt", "a.part.txt", "a.part-Frag", "a.f137.mp4.jpg", "part", "a.webp",
                "a.en.vtt", "deep/keep/e.mkv", "a.aria2c"]
        for name in gone + kept:
            (path / name).parent.mkdir(parents=True, exist_ok=True)
            (path / name).write_text("x")
        os.mkfifo(path / "pipe.part")
        (path / "folder.part").mkdir()
        (path / "folder.part" / "inner.txt").write_text("x")
        (path / "empty.part").mkdir()
        os.link(outside, path / "hard.part")
        (path / "soft.part").symlink_to(outside)
        with open(os.path.join(os.fsencode(path), b"bad-\xff-name.part"), "w"):
            pass
        jobs._clear_scratch(job, "native")
        left = sorted(str(p.relative_to(path)) for p in path.rglob("*") if not p.is_dir() or p.is_symlink())
        self.assertEqual(left, sorted(kept + ["pipe.part", "soft.part", "folder.part/inner.txt",
                                             ".owner-" + identity["token"]]))
        self.assertEqual(outside.read_text(), "linked")
        self.assertEqual(sorted(p.name for p in path.iterdir() if p.is_dir() and not p.is_symlink()),
                         ["deep", "folder.part"])
        self.assertEqual(os.listdir(path / "deep"), ["keep"])
        # Once only the marker is left, the folder goes too.
        for name in kept + ["pipe.part", "soft.part", "folder.part/inner.txt"]:
            (path / name).unlink()
        jobs._clear_scratch(job, "native")
        self.assertEqual(self.hidden(), [])

    def test_cleanup_after_completion_keeps_what_it_must(self):
        job = self.job()
        other, _ = self.made(job, "aria2", ("clip.mp4.aria2", "clip.part"))
        current, identity = self.made(job, "native", ())
        (current / "Channel" / "empty").mkdir(parents=True)
        (current / "Channel" / "kept").mkdir()
        (current / "Channel" / "kept" / "left.txt").write_text("x")
        target = self.home / "target"
        (target / "inner").mkdir(parents=True)
        (current / "link").symlink_to(target, target_is_directory=True)
        request = dict(job, group="native", status="completed", path=str(self.dest / "clip.mp4"))

        def partial():
            return sorted(name for name in os.listdir(other) if not name.startswith(".owner-"))

        # Only a completed download gives up the other downloader's partial data.
        for status, path in (("failed", request["path"]), ("stopped", request["path"]), ("completed", ""),
                             ("completed", str(other / "clip.mp4")), ("completed", str(other / "sub" / ".." / "x"))):
            with self.subTest(status=status, path=path):
                self.assertEqual(self.cleanup(dict(request, status=status, path=path))[0], 0)
                self.assertEqual(partial(), ["clip.mp4.aria2", "clip.part"])
        self.assertFalse((current / "Channel" / "empty").exists())
        self.assertEqual((current / "Channel" / "kept" / "left.txt").read_text(), "x")
        self.assertTrue((target / "inner").is_dir())  # The walk never leaves the folder.
        self.assertTrue((current / "link").is_symlink())

        # Requests that name no folder of this job end quietly and touch nothing.
        for change in ({"group": "../native"}, {"group": "other"}, {"id": "../" + job["id"]}, {"id": job["id"].upper()}):
            with self.subTest(change=change):
                code, output = self.cleanup(dict(request, **change))
                self.assertEqual((code, output), (0, ""))
        self.assertEqual(partial(), ["clip.mp4.aria2", "clip.part"])

        # A folder that is no longer private keeps even its empty subfolders.
        (current / "again").mkdir()
        current.chmod(0o755)
        self.assertEqual(self.cleanup(request)[0], 0)
        self.assertTrue((current / "again").is_dir())
        self.assertFalse(other.exists())  # That one passed its own check, so it was cleared.

    def test_discard_survives_damaged_records_and_spares_unverified_processes(self):
        job = self.job()
        path, _ = self.made(job, "native", ("clip.part", "clip.f137.mp4"))
        inside = self.job()
        holding, _ = self.made(inside, "native", ("clip.part", "final.mp4"))
        bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        identity = job["scratch_identity"]
        records = [
            None, 5, "text", [job], {}, {"id": 7}, {"id": None, "scratch_identity": identity},
            {"id": job["id"]}, {"id": job["id"], "scratch_identity": []},
            {"id": job["id"], "scratch_identity": {"native": {"suffix": 1, "token": []}}, "options": 3},
            {"id": "../" + job["id"], "options": job["options"], "scratch_identity": identity},
            dict(job, path=7), dict(job, path="bad\0name"), dict(job, options={"dest": 9}),
            dict(job, options={"dest": str(self.home / "missing")}),
            # A recorded PID that another process now holds, a reboot ago, and PIDs nobody may signal.
            dict(job, options={"dest": str(self.home / "missing")}, boot=jobs.BOOT, pid=bystander.pid, start_ticks="-1"),
            dict(job, options={"dest": str(self.home / "missing")}, boot="another-boot", pid=bystander.pid,
                 start_ticks=jobs._identity(bystander.pid)),
            dict(job, options={"dest": str(self.home / "missing")}, boot=jobs.BOOT, pid=str(bystander.pid),
                 start_ticks=jobs._identity(bystander.pid)),
            dict(job, options={"dest": str(self.home / "missing")}, boot=jobs.BOOT, pid=1, start_ticks="1"),
            dict(job, options={"dest": str(self.home / "missing")}, boot=jobs.BOOT, pid=-1, start_ticks="1"),
            dict(job, options={"dest": str(self.home / "missing")}, boot=jobs.BOOT, pid=True, start_ticks="1"),
            # The finished file of this record lies inside its own folder: keep everything.
            dict(inside, path=str(holding / "final.mp4")),
            dict(job, path=""),
        ]
        started = time.monotonic()
        process = jobs._helper("--discard", records, subprocess.PIPE)
        output, _ = process.communicate(timeout=10)
        self.assertEqual((process.returncode, output.decode()), (0, ""))
        self.assertLess(time.monotonic() - started, 3)  # Nothing verified was alive to wait for.
        self.assertFalse(path.exists())
        self.assertEqual(sorted(p.name for p in holding.iterdir() if not p.name.startswith(".owner-")),
                         ["clip.part", "final.mp4"])
        self.assertIsNone(bystander.poll())
        self.assertFalse((self.home / "missing").exists())
        self.assertFalse((self.home / "Downloads").exists())


class Supervisor(unittest.TestCase):
    """The worker's side of one launch, without a queue."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        root = str(self.home)
        self.enterContext(patch.dict(os.environ, HOME=root, PATH=root, XDG_STATE_HOME=root))

    def job(self, **options):
        return {"id": hexes(), "url": "https://example.invalid/a", "options": dict(dest=str(self.home), **options)}

    def bare(self, job, scratch=True):
        child = jobs.Download.__new__(jobs.Download)
        child.job = job
        job.update(phase="starting", paths=[], path="", title="")
        child.setup = child.external = child.aria2 = False
        child.scratch = scratch
        child.sleep_max = child.last_change = 0
        child.error = child.protocol = ""
        child.paths = []
        child.writes = None
        return child

    @staticmethod
    def setup_line(identity, external=False):
        return "MADN_SETUP:" + json.dumps({"external": external, "sleep": 0, "aria2": False, "identity": identity})

    def test_only_the_first_setup_record_can_name_a_folder(self):
        mine = {"suffix": hexes(), "token": hexes(), "key": [1, 2]}
        forged = {"suffix": hexes(), "token": hexes(), "key": [3, 4]}
        job = self.job()
        child = self.bare(job)
        child._line(self.setup_line(mine))
        # Everything after the first record comes from the downloader and its extractors.
        child._line(self.setup_line(forged))
        child._line(self.setup_line(forged, external=True))
        child._line("MADN_SETUP:not json")
        child._line("MADN_SETUP")
        self.assertEqual(job["scratch_identity"], {"native": mine})
        self.assertFalse(child.external)
        self.assertTrue(child.scratch)
        self.assertEqual(job["phase"], "starting")

    def test_setup_without_a_folder_turns_private_handling_off_and_keeps_older_records(self):
        earlier = {"suffix": hexes(), "token": hexes(), "key": [1, 2]}
        job = self.job()
        job["scratch_identity"] = {"native": earlier}
        child = self.bare(job)
        child._line(self.setup_line(None))
        self.assertFalse(child.scratch)
        self.assertEqual(job["scratch_identity"], {"native": earlier})
        # A job that asked for no folder never records one, whatever the launcher reports.
        job = self.job(live=True)
        child = self.bare(job, scratch=False)
        child._line(self.setup_line(earlier))
        self.assertNotIn("scratch_identity", job)

    def test_setup_replaces_a_damaged_record_of_folders(self):
        mine = {"suffix": hexes(), "token": hexes(), "key": [1, 2]}
        for damaged in (None, [], "native", 3):
            with self.subTest(record=damaged):
                job = self.job()
                job["scratch_identity"] = damaged
                child = self.bare(job)
                child._line(self.setup_line(mine, external=True))
                self.assertEqual(job["scratch_identity"], {"aria2": mine})
                json.dumps(job)

    def test_tidy_asks_only_for_a_folder_this_attempt_recorded(self):
        identity = {"suffix": hexes(), "token": hexes(), "key": [1, 2]}
        requests = []

        def helper(action, request, output, **_):
            requests.append((action, request))

        with patch.object(jobs, "_helper", side_effect=helper):
            for record in ({}, {"aria2": identity}, None, [], "native", {"native": None}):
                job = self.job()
                if record != {}:
                    job["scratch_identity"] = record
                child = self.bare(job)
                child.tidy()  # Setup never reported.
                child.setup = True
                child.tidy()  # Another downloader's folder, or a damaged record.
            self.assertEqual(requests, [])
            job = self.job()
            job["scratch_identity"] = {"aria2": identity, "native": dict(identity, suffix=hexes())}
            job.update(path="/somewhere/done.mp4", status="failed")
            child = self.bare(job)
            child.setup = child.external = True
            child.tidy()
        (action, request), = requests
        self.assertEqual(action, "--cleanup")
        self.assertEqual(request["group"], "aria2")
        # Never a request that lets cleanup clear the other downloader's partial data.
        self.assertEqual((request["path"], request["status"]), ("", "stopped"))
        self.assertEqual(request["options"], {"dest": str(self.home)})
        with patch.object(jobs, "_helper", side_effect=OSError("no more processes")):
            child.tidy()  # The worker loop must survive a failed spawn.

    def launched(self, job, fail=None):
        requests = []

        def helper(action, request, output, *, pass_fds=()):
            requests.append((dict(request), pass_fds))
            if fail:
                raise fail
            return subprocess.Popen([sys.executable, "-c", "pass"], stdout=output, start_new_session=True)

        with patch.object(jobs, "_helper", side_effect=helper):
            child = jobs.Download(job)
        return child, requests

    def test_which_downloads_get_a_private_folder_and_a_commit_gate(self):
        cases = [
            ({}, True, False), ({"mode": "audio"}, True, False), ({"mode": "video-only"}, True, False),
            ({"auto_recover": True}, True, True), ({"auto_recover": True, "playlist": True}, True, False),
            ({"auto_recover": True, "section": "0:10-0:20"}, True, False),
            ({"auto_recover": True, "duration": 30}, True, False),
            ({"live": True, "auto_recover": True}, False, False), ({"live_from_start": True}, False, False),
            ({"wait_for_video": 60}, False, False), ({"mode": "subtitles", "auto_recover": True}, False, False),
            ({"mode": "transcript"}, False, False), ({"mode": "thumbnail"}, False, False),
            ({"mode": "metadata"}, False, False),
        ]
        for options, scratch, recoverable in cases:
            with self.subTest(options=options):
                child, ((request, fds),) = self.launched(self.job(**options))
                try:
                    self.assertEqual((request["scratch"], request["recoverable"]), (scratch, recoverable))
                    # Without a gate nothing would hold the downloader back until the folder is recorded.
                    self.assertEqual("ack_fd" in request, scratch)
                    self.assertEqual(fds, ((request["ack_fd"],) if scratch else ()))
                    self.assertEqual(child.ack_fd is not None, scratch)
                finally:
                    child.proc.wait()
                    child.proc.stdout.close()
                    child.release()

    def test_launch_keeps_no_descriptor_of_the_commit_gate(self):
        def descriptors():
            return sorted(os.listdir("/proc/self/fd"))

        before = descriptors()
        child, _ = self.launched(self.job())
        child.proc.wait()
        # The worker holds the only writer and no reader: a launcher that is gone is noticed.
        with self.assertRaises(BrokenPipeError):
            os.write(child.ack_fd, b"1")
        child.acknowledge_setup()  # Must not raise for a launcher that already exited.
        self.assertIsNone(child.ack_fd)
        child.acknowledge_setup()
        child.release()
        child.proc.stdout.close()
        self.assertEqual(descriptors(), before)

        job = self.job()
        with self.assertRaisesRegex(OSError, "no more processes"):
            self.launched(job, fail=OSError("no more processes"))
        self.assertEqual(descriptors(), before)

        child, _ = self.launched(self.job())
        child.release()  # A launch that is given up before setup.
        child.release()
        child.proc.wait()
        child.proc.stdout.close()
        self.assertEqual(descriptors(), before)


if __name__ == "__main__":
    unittest.main()
