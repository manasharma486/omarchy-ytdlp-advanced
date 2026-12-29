import csv
import io
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import textwrap
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import spotify  # noqa: E402
import transfer  # noqa: E402
import ytmusic  # noqa: E402

HEADER = "Track Name,Artist Name(s),Duration (ms),Track URI,Album Name,ISRC\n"
SONGS = {  # title -> (artist, duration_ms, spotify id, video id)
    "Alpha": ("Ann", 200000, "A" * 22, "aaaaaaaaaa1"),
    "Beta": ("Bob", 180000, "B" * 22, "bbbbbbbbbb1"),
    "Gamma": ("Cy", 240000, "C" * 22, "ccccccccccc"),
    "Delta": ("Dee", 150000, "D" * 22, "ddddddddddd"),
    "Echo": ("Eve", 210000, "E" * 22, "eeeeeeeeeee"),
}


def line(title):
    artist, length, ident, _ = SONGS[title]
    return f"{title},{artist},{length},spotify:track:{ident},Secret Album,USABC1234567\n"


def song(title, artist, seconds, video):
    return {"resultType": "song", "videoId": video, "title": title, "artists": [{"name": artist, "id": "x"}],
            "album": {"name": "Secret Album"}, "duration": f"{seconds // 60}:{seconds % 60:02d}",
            "duration_seconds": seconds, "isExplicit": True}


class Search:
    """Offline stand-in for the YouTube Music song search."""

    def __init__(self, missing=("Gamma",), failing=()):
        self.calls, self.missing, self.failing, self.lock = [], set(missing), set(failing), threading.Lock()

    def __call__(self, query):
        title = next(name for name in SONGS if name.lower() in query.lower())
        with self.lock:
            self.calls.append(title)
        if title in self.failing:
            raise OSError("search backend down")
        if title in self.missing:
            return []
        artist, length, _, video = SONGS[title]
        results = [song(title, artist, length // 1000, video)]
        if title == "Beta":
            results += [song("Beta (Live)", artist, 260, "bbbbbbbbbb2"), song("Beta", "Other Band", 181, "bbbbbbbbbb3")]
        return results


class TransferCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "home").mkdir()
        (self.root / "out").mkdir()
        self.env = {"HOME": str(self.root / "home"), "XDG_STATE_HOME": str(self.root / "state")}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.search = Search()
        hook = mock.patch.object(transfer, "SEARCH", self.search)
        hook.start()
        self.addCleanup(hook.stop)
        self.state = self.root / "state" / "madn.ytdlp" / "transfer"
        self.csv = self.root / "list.csv"

    def call(self, cancelled=lambda: False, **request):
        events = []
        code = transfer.run(request, events.append, cancelled)
        json.dumps(events)  # every event must be serialisable
        return events, code

    def done(self, **request):
        events, code = self.call(**request)
        self.assertEqual((events[-1]["event"], code), ("done", 0), events[-1])
        return events[-1]

    def expect_error(self, **request):
        events, code = self.call(**request)
        self.assertEqual((events[-1]["event"], code, len(events)), ("error", 1, 1), events)
        self.assertLessEqual(len(events[-1]["error"]), 400)
        return events[-1]["error"]

    def load(self, *titles):
        self.csv.write_text(HEADER + "".join(map(line, titles)), encoding="utf-8")
        return self.done(action="import", own=True, source={"kind": "file", "value": str(self.csv)})

    def rows(self, session):
        return self.done(action="show", session=session)["rows"]

    def export(self, session, form, name=None):
        dest = self.root / "out" / (name or f"list.{form}")
        result = self.done(action="export", session=session, format=form, dest=str(dest))
        self.assertEqual(result["path"], str(dest))
        return result, dest.read_text(encoding="utf-8")


class ImportTests(TransferCase):
    def test_import_requires_ownership_confirmation(self):
        self.csv.write_text(HEADER + line("Alpha"))
        for own in (None, False, "yes", 1):
            request = {"action": "import", "source": {"kind": "file", "value": str(self.csv)}}
            if own is not None:
                request["own"] = own
            self.assertIn("own playlist", self.expect_error(**request))
        self.assertEqual(list(self.state.glob("*.json")), [])

    def test_link_source_is_refused_and_points_to_a_csv_export(self):
        links = ("spotify:playlist:" + "P" * 22, "https://open.spotify.com/playlist/" + "P" * 22 + "?si=x",
                 "https://open.spotify.com/track/" + "A" * 22, "", None, str(self.csv))
        self.csv.write_text(HEADER + line("Alpha"))
        with mock.patch("socket.socket", side_effect=AssertionError("network")), \
                mock.patch("socket.getaddrinfo", side_effect=AssertionError("network")):
            for value in links:
                for extra in ({}, {"network": True}, {"network": True, "credentials": {"token": "abc-token-value"}}):
                    with self.subTest(value=value, extra=extra):
                        error = self.expect_error(action="import", own=True, source={"kind": "url", "value": value}, **extra)
                        self.assertEqual(error, transfer.LINK_SOURCE)
        self.assertIn("CSV file", transfer.LINK_SOURCE)
        self.assertIn("Exportify", transfer.LINK_SOURCE)
        self.assertEqual(self.search.calls, [])
        self.assertEqual(list(self.state.glob("*.json")), [])
        # The consent gate comes first, whatever the source.
        self.assertIn("own playlist", self.expect_error(action="import", source={"kind": "url", "value": links[0]}))

    def test_request_values_and_the_environment_never_reach_a_file_import(self):
        self.csv.write_text(HEADER + line("Alpha"))
        secret = "s3cr3t-token-value-0123456789"
        with mock.patch.dict(os.environ, {"SPOTIFY_ACCESS_TOKEN": secret, "SPOTIFY_CLIENT_ID": secret,
                                          "SPOTIFY_CLIENT_SECRET": secret}):
            events, code = self.call(action="import", own=True, network=True, credentials={"token": secret},
                                     source={"kind": "file", "value": str(self.csv)})
            status = self.done(action="status")
        self.assertEqual((code, [event["event"] for event in events]), (0, ["done"]))
        self.assertEqual(sorted(events[0]), ["added", "count", "event", "kept", "name", "session"])
        self.assertEqual(sorted(status), ["event", "sessions", "ytmusicapi"])
        stored = (self.state / f"{events[0]['session']}.json").read_text()
        self.assertNotIn(secret, stored + json.dumps(events) + json.dumps(status))
        self.assertEqual(sorted(json.loads(stored)), ["id", "name", "rows", "source", "updated", "version"])
        self.assertEqual(json.loads(stored)["source"], {"kind": "file", "value": str(self.csv)})

    def test_cancelled_file_import_saves_nothing(self):
        self.csv.write_text(HEADER + line("Alpha"))
        events, code = self.call(lambda: True, action="import", own=True, source={"kind": "file", "value": str(self.csv)})
        self.assertEqual((events, code), ([{"event": "cancelled"}], 0))
        self.assertEqual(list(self.state.glob("*.json")), [])

    def test_symlinked_file_is_not_imported(self):
        self.csv.write_text(HEADER + line("Alpha"))
        alias = self.root / "alias.csv"
        alias.symlink_to(self.csv)
        self.expect_error(action="import", own=True, source={"kind": "file", "value": str(alias)})
        self.assertEqual(list(self.state.glob("*.json")), [])

    def test_empty_or_failed_reimport_keeps_the_saved_session(self):
        session = self.load("Alpha", "Beta")["session"]
        self.done(action="match", session=session, network=True)
        before = (self.state / f"{session}.json").read_bytes()
        for content in (HEADER + ",,,\n", HEADER, "", "Album\nx\n", "\xff\xfe"):
            self.csv.write_bytes(content.encode("latin-1"))
            self.expect_error(action="import", own=True, source={"kind": "file", "value": str(self.csv)})
            self.assertEqual((self.state / f"{session}.json").read_bytes(), before)
        self.assertEqual([p.name for p in self.state.glob("*.json")], [f"{session}.json"])

    def test_file_import_then_show_keeps_only_track_fields(self):
        done = self.load("Alpha", "Beta", "Alpha")
        self.assertEqual((done["name"], done["count"], done["added"], done["kept"]), ("List", 3, 3, 0))
        rows = self.rows(done["session"])
        self.assertEqual([row["index"] for row in rows], [0, 1, 2])
        self.assertEqual(rows[0]["track"], {"title": "Alpha", "artists": ["Ann"], "duration_ms": 200000,
                                            "spotify_id": "A" * 22})
        self.assertEqual([row["match"] for row in rows], [None, None, None])
        path = self.state / f"{done['session']}.json"
        self.assertNotIn("Secret Album", path.read_text())
        self.assertNotIn("USABC", path.read_text())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
        self.assertEqual([p.name for p in self.state.iterdir() if p.name.endswith(".tmp")], [])
        status = self.done(action="status")
        self.assertEqual(sorted(status), ["event", "sessions", "ytmusicapi"])
        self.assertIsInstance(status["ytmusicapi"], bool)
        self.assertEqual([(s["id"], s["name"], s["count"], s["matched"]) for s in status["sessions"]],
                         [(done["session"], "List", 3, 0)])
        # The panel asks without the saved playlists: none is read for that answer.
        with mock.patch.object(transfer, "read_session", side_effect=AssertionError("read")):
            self.assertEqual(self.done(action="status", sessions=False),
                             {"event": "done", "ytmusicapi": status["ytmusicapi"]})

    def test_file_source_must_be_absolute_and_known_kind(self):
        self.assertIn("absolute", self.expect_error(action="import", own=True, source={"kind": "file", "value": "list.csv"}))
        self.assertEqual(self.expect_error(action="import", own=True, source={"kind": "ftp", "value": "x"}), "Unknown source")
        for value in ("", "  ", None, 5):
            self.assertIn("Choose an exported", self.expect_error(action="import", own=True,
                                                                  source={"kind": "file", "value": value}))
        self.expect_error(action="import", own=True, source="list.csv")
        self.assertIn("source", self.expect_error(action="import", own=True))

    def test_relative_state_home_falls_back_to_home(self):
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": "relative/state"}):
            self.load("Alpha")
        self.assertTrue(list((self.root / "home/.local/state/madn.ytdlp/transfer").glob("*.json")))

    def test_reimport_after_append_and_reorder_keeps_matches(self):
        session = self.load("Alpha", "Beta", "Gamma")["session"]
        self.done(action="match", session=session, network=True)
        before = {row["track"]["title"]: row["match"] for row in self.rows(session)}
        searched = list(self.search.calls)
        again = self.load("Gamma", "Echo", "Beta", "Alpha", "Beta")
        self.assertEqual((again["session"], again["count"], again["added"], again["kept"]), (session, 5, 1, 4))
        rows = self.rows(session)
        self.assertEqual([row["track"]["title"] for row in rows], ["Gamma", "Echo", "Beta", "Alpha", "Beta"])
        self.assertEqual([row["match"] for row in rows],
                         [before["Gamma"], None, before["Beta"], before["Alpha"], before["Beta"]])
        self.assertEqual(self.search.calls, searched)  # import never searches
        self.done(action="match", session=session, network=True)
        self.assertEqual(self.search.calls, searched + ["Echo"])


class MatchTests(TransferCase):
    def test_match_requires_network(self):
        session = self.load("Alpha")["session"]
        self.assertIn("Network", self.expect_error(action="match", session=session))
        self.assertEqual(self.search.calls, [])
        self.assertIn("session", self.expect_error(action="match", network=True))
        self.assertIn("Unknown session", self.expect_error(action="match", network=True, session="0" * 16))
        self.assertIn("Unknown session", self.expect_error(action="show", session="../../etc/passwd"))

    def test_match_emits_progressive_events_and_summary(self):
        session = self.load("Alpha", "Beta", "Gamma", "Alpha")["session"]
        events, code = self.call(action="match", session=session, network=True)
        self.assertEqual(code, 0)
        matches = {e["index"]: e["match"] for e in events if e["event"] == "match"}
        self.assertEqual(sorted(matches), [0, 1, 2, 3])
        progress = [(e["done"], e["total"]) for e in events if e["event"] == "progress"]
        self.assertEqual(progress, [(1, 4), (2, 4), (3, 4), (4, 4)])
        self.assertEqual(events[-1], {"event": "done", "matched": 3, "uncertain": 0, "missing": 1, "errors": 0})
        self.assertEqual(sorted(set(self.search.calls)), ["Alpha", "Beta", "Gamma"])
        self.assertEqual(self.search.calls.count("Alpha"), 1)  # the repeat is searched once
        self.assertEqual(matches[0], matches[3])
        first = matches[0]
        self.assertEqual((first["status"], first["selected"], first["corrected"]), ("matched", 0, False))
        self.assertEqual(first["candidates"][0]["url"], "https://music.youtube.com/watch?v=aaaaaaaaaa1")
        self.assertEqual(sorted(first["candidates"][0]), ["artists", "duration_s", "score", "title", "url", "video_id"])
        self.assertLessEqual(len(matches[1]["candidates"]), 3)
        self.assertEqual((matches[2]["status"], matches[2]["candidates"], matches[2]["selected"]), ("missing", [], None))
        self.assertEqual([row["match"] for row in self.rows(session)], [matches[i] for i in range(4)])
        stored = (self.state / f"{session}.json").read_text()
        self.assertNotIn("Secret Album", stored + json.dumps(events))
        self.assertEqual(self.done(action="status")["sessions"][0]["matched"], 3)

    def test_match_resumes_after_cancel_without_searching_again(self):
        session = self.load("Alpha", "Beta", "Delta", "Echo", "Alpha")["session"]
        with mock.patch.object(transfer, "SAVE_EVERY", 1):
            events, code = self.call(lambda: len(self.search.calls) >= 2, action="match", session=session, network=True)
        self.assertEqual((events[-1]["event"], code), ("cancelled", 0))
        self.assertEqual(events[-1]["session"], session)
        saved = [row for row in self.rows(session) if row["match"]]
        self.assertEqual(len(saved), len([e for e in events if e["event"] == "match"]))
        self.assertEqual(events[-1]["done"], len(saved))
        events, code = self.call(action="match", session=session, network=True)
        self.assertEqual(events[-1], {"event": "done", "matched": 5, "uncertain": 0, "missing": 0, "errors": 0})
        self.assertEqual(sorted(self.search.calls), ["Alpha", "Beta", "Delta", "Echo"])  # each exactly once overall
        self.assertEqual({e["index"] for e in events if e["event"] == "match"} & {row["index"] for row in saved}, set())
        before = list(self.search.calls)
        events, _ = self.call(action="match", session=session, network=True)
        self.assertEqual(events, [{"event": "done", "matched": 5, "uncertain": 0, "missing": 0, "errors": 0}])
        self.assertEqual(self.search.calls, before)

    def test_retry_only_redoes_missing_and_error(self):
        self.search.failing = {"Delta"}
        session = self.load("Alpha", "Gamma", "Delta")["session"]
        done = self.done(action="match", session=session, network=True)
        self.assertEqual(done, {"event": "done", "matched": 1, "uncertain": 0, "missing": 1, "errors": 1})
        failed = self.rows(session)[2]["match"]
        self.assertEqual(failed["status"], "error")
        self.assertTrue(failed["error"])
        self.search.calls.clear()
        self.done(action="match", session=session, network=True)
        self.assertEqual(self.search.calls, [])  # without retry nothing is searched again
        self.search.missing, self.search.failing = set(), set()
        events, _ = self.call(action="match", session=session, network=True, retry=True)
        self.assertEqual(sorted(self.search.calls), ["Delta", "Gamma"])
        self.assertEqual(sorted(e["index"] for e in events if e["event"] == "match"), [1, 2])
        self.assertEqual(events[-1], {"event": "done", "matched": 3, "uncertain": 0, "missing": 0, "errors": 0})
        self.assertNotIn("error", self.rows(session)[2]["match"])


    def test_interrupted_repeat_is_filled_from_its_twin(self):
        session = self.load("Alpha", "Beta", "Alpha")["session"]
        self.done(action="match", session=session, network=True)
        path = self.state / f"{session}.json"
        data = json.loads(path.read_text())
        data["rows"][2]["match"] = None  # interrupted between the two callbacks of one search
        path.write_text(json.dumps(data))
        self.search.calls.clear()
        events, _ = self.call(action="match", session=session, network=True)
        self.assertEqual([e["index"] for e in events if e["event"] == "match"], [2])
        self.assertEqual(events[-1], {"event": "done", "matched": 3, "uncertain": 0, "missing": 0, "errors": 0})
        rows = self.rows(session)
        self.assertEqual(rows[2]["match"], rows[0]["match"])
        self.assertEqual(self.search.calls, [])


class SelectTests(TransferCase):
    def matched(self, *titles):
        session = self.load(*titles)["session"]
        self.done(action="match", session=session, network=True)
        return session

    def test_select_by_index_updates_repeats_and_persists(self):
        session = self.matched("Beta", "Alpha", "Beta")
        candidates = self.rows(session)[0]["match"]["candidates"]
        self.assertGreaterEqual(len(candidates), 2)
        done = self.done(action="select", session=session, index=2, choice=1)
        self.assertEqual((done["index"], done["indices"]), (2, [0, 2]))
        self.assertEqual(done["match"]["confidence"], candidates[1]["score"])
        self.assertLess(candidates[1]["score"], candidates[0]["score"])
        self.assertEqual((done["match"]["selected"], done["match"]["corrected"], done["match"]["status"]),
                         (1, True, "matched"))
        rows = self.rows(session)
        self.assertEqual(rows[0]["match"], rows[2]["match"])
        self.assertEqual(rows[0]["match"], done["match"])
        self.assertFalse(rows[1]["match"]["corrected"])
        _, links = self.export(session, "links")
        self.assertEqual(links.splitlines(), [candidates[1]["url"], "https://music.youtube.com/watch?v=aaaaaaaaaa1",
                                              candidates[1]["url"]])
        for bad in (3, -1, True, "0", 1.0):
            self.expect_error(action="select", session=session, index=0, choice=bad)
        self.expect_error(action="select", session=session, index=9, choice=0)
        self.assertIn("choice", self.expect_error(action="select", session=session, index=0))

    def test_select_by_link_and_null(self):
        session = self.matched("Gamma", "Alpha")
        done = self.done(action="select", session=session, index=0,
                         choice={"link": "https://www.youtube.com/watch?v=zzzzzzzzzzz&list=PL123"})
        chosen = done["match"]
        self.assertEqual((chosen["status"], chosen["selected"], chosen["corrected"], chosen["confidence"]),
                         ("matched", 0, True, 1.0))
        self.assertEqual(chosen["candidates"][0]["url"], "https://music.youtube.com/watch?v=zzzzzzzzzzz")
        # a link to an already listed candidate selects it instead of duplicating it
        done = self.done(action="select", session=session, index=1, choice={"link": "https://youtu.be/aaaaaaaaaa1"})
        self.assertEqual((done["match"]["selected"], len(done["match"]["candidates"])), (0, 1))
        self.assertEqual(done["match"]["candidates"][0]["title"], "Alpha")
        for link in ("https://example.org/watch?v=zzzzzzzzzzz", "javascript:alert(1)", "", 5):
            self.expect_error(action="select", session=session, index=0, choice={"link": link})
        cleared = self.done(action="select", session=session, index=1, choice=None)["match"]
        self.assertEqual((cleared["selected"], cleared["corrected"], cleared["status"]), (None, False, "uncertain"))
        result, links = self.export(session, "links")
        self.assertEqual(links, "https://music.youtube.com/watch?v=zzzzzzzzzzz\n")
        self.assertEqual((result["rows"], result["skipped"]), (1, 1))

    def test_manual_link_before_any_search_updates_every_repeat(self):
        session = self.load("Alpha", "Beta", "Alpha", "Echo")["session"]
        self.assertIsNone(self.done(action="select", session=session, index=1, choice=None)["match"])
        done = self.done(action="select", session=session, index=2, choice={"link": "https://youtu.be/zzzzzzzzzzz?t=5"})
        self.assertEqual(done["indices"], [0, 2])
        match = done["match"]
        self.assertEqual((match["status"], match["confidence"], match["corrected"], match["selected"]),
                         ("matched", 1.0, True, 0))
        self.expect_error(action="select", session=session, index=1, choice=0)  # no candidates to pick from yet
        rows = self.rows(session)
        self.assertEqual([bool(row["match"]) for row in rows], [True, False, True, False])
        self.assertEqual(rows[0]["match"], rows[2]["match"])
        events, _ = self.call(action="match", session=session, network=True)
        self.assertEqual(sorted(e["index"] for e in events if e["event"] == "match"), [1, 3])
        self.assertNotIn("Alpha", self.search.calls)
        _, links = self.export(session, "links")
        self.assertEqual(links.splitlines()[0::2], ["https://music.youtube.com/watch?v=zzzzzzzzzzz"] * 2)

    def test_correction_in_one_playlist_replaces_stale_match_in_another(self):
        first = self.load("Alpha", "Beta")["session"]
        self.done(action="match", session=first, network=True)
        other = self.root / "other.csv"
        other.write_text(HEADER + line("Echo") + line("Alpha"))
        second = self.done(action="import", own=True, source={"kind": "file", "value": str(other)})["session"]
        self.done(action="match", session=second, network=True)
        self.done(action="select", session=first, index=0, choice={"link": "https://youtu.be/zzzzzzzzzzz"})
        self.search.calls.clear()
        for step in ("show", "import", "match"):
            if step == "import":
                done = self.done(action="import", own=True, source={"kind": "file", "value": str(other)})
                self.assertEqual((done["session"], done["kept"]), (second, 2))
            elif step == "match":
                events, _ = self.call(action="match", session=second, network=True)
                self.assertEqual(events[-1]["matched"], 2)
            match = self.rows(second)[1]["match"]
            self.assertEqual((match["candidates"][match["selected"]]["video_id"], match["corrected"], match["confidence"]),
                             ("zzzzzzzzzzz", True, 1.0), step)
            self.assertEqual(match["candidates"][1]["video_id"], "aaaaaaaaaa1")  # the automatic match stays listed
        self.assertEqual(self.search.calls, [])
        _, links = self.export(second, "links")
        self.assertEqual(links.splitlines()[1], "https://music.youtube.com/watch?v=zzzzzzzzzzz")

    def test_cleared_correction_is_dropped_in_other_playlists(self):
        first = self.load("Alpha", "Gamma")["session"]
        self.done(action="match", session=first, network=True)
        other = self.root / "other.csv"
        other.write_text(HEADER + line("Gamma") + line("Alpha") + line("Alpha"))
        second = self.done(action="import", own=True, source={"kind": "file", "value": str(other)})["session"]
        for index in (0, 1):
            self.done(action="select", session=first, index=index, choice={"link": "https://youtu.be/zzzzzzzzzzz"})
        self.assertEqual([row["match"]["corrected"] for row in self.rows(second)], [True] * 3)
        for index in (0, 1):
            cleared = self.done(action="select", session=first, index=index, choice=None)["match"]
            self.assertEqual((cleared["selected"], cleared["corrected"]), (None, False))
        self.search.calls.clear()
        for step in ("show", "import"):
            if step == "import":
                self.done(action="import", own=True, source={"kind": "file", "value": str(other)})
            gamma, alpha, repeat = (row["match"] for row in self.rows(second))
            # no cached result: nothing selected; cached automatic result: back to it
            self.assertEqual((gamma["corrected"], gamma["selected"], gamma["status"]), (False, None, "uncertain"), step)
            self.assertEqual((alpha["corrected"], alpha["selected"], alpha["status"]), (False, 0, "matched"), step)
            self.assertEqual(alpha["candidates"][0]["video_id"], "aaaaaaaaaa1")
            self.assertEqual(alpha, repeat)
        self.assertEqual(self.search.calls, [])
        _, links = self.export(second, "links")
        self.assertEqual(links, "https://music.youtube.com/watch?v=aaaaaaaaaa1\n" * 2)

    def test_correction_survives_a_new_import(self):
        session = self.matched("Gamma", "Beta")
        self.done(action="select", session=session, index=0, choice={"link": "https://music.youtube.com/watch?v=zzzzzzzzzzz"})
        self.done(action="select", session=session, index=1, choice=1)
        picked = self.rows(session)[1]["match"]["candidates"][1]["video_id"]
        other = self.root / "other.csv"  # a different file is a different session
        other.write_text(HEADER + line("Beta") + line("Gamma") + line("Echo"))
        self.search.calls.clear()
        done = self.done(action="import", own=True, source={"kind": "file", "value": str(other)})
        self.assertNotEqual(done["session"], session)
        self.assertEqual((done["added"], done["kept"]), (3, 0))
        rows = self.rows(done["session"])
        videos = [row["match"] and row["match"]["candidates"][row["match"]["selected"]]["video_id"] for row in rows]
        self.assertEqual(videos, [picked, "zzzzzzzzzzz", None])
        self.assertTrue(rows[0]["match"]["corrected"] and rows[1]["match"]["corrected"])
        self.assertEqual(self.search.calls, [])
        self.assertEqual({s["count"] for s in self.done(action="status")["sessions"]}, {2, 3})


class ExportTests(TransferCase):
    def prepared(self):
        self.csv.write_text(HEADER + line("Beta") + '"=HYPERLINK(""http://x"",""y"")","+Ann;@Bob",1000,\n'
                            + line("Gamma") + line("Beta") + '"-1+1\tx",\tTabby,61000,' + "Z" * 22 + "\n")
        session = self.done(action="import", own=True, source={"kind": "file", "value": str(self.csv)})["session"]
        search = self.search

        def lenient(query):
            return search(query) if any(name.lower() in query.lower() for name in SONGS) else []

        with mock.patch.object(transfer, "SEARCH", lenient):
            self.done(action="match", session=session, network=True)
        return session

    def test_csv_order_repeats_and_formula_cells(self):
        session = self.prepared()
        result, text = self.export(session, "csv")
        self.assertEqual((result["rows"], result["format"]), (5, "csv"))
        rows = list(csv.reader(io.StringIO(text, newline="")))
        self.assertEqual(rows[0], list(transfer.COLUMNS))
        self.assertEqual(rows[0], ["position", "title", "artists", "duration", "spotify_link", "status", "confidence",
                                   "match_title", "match_artists", "match_link"])
        body = rows[1:]
        self.assertEqual([row[0] for row in body], ["1", "2", "3", "4", "5"])
        self.assertEqual([row[1] for row in body],
                         ["Beta", "'=HYPERLINK(\"http://x\",\"y\")", "Gamma", "Beta", "'-1+1 x"])
        self.assertEqual(body[1][2], "'+Ann; @Bob")
        self.assertEqual(body[0][3:6], ["3:00", "https://open.spotify.com/track/" + "B" * 22, "matched"])
        self.assertEqual(body[0][9], "https://music.youtube.com/watch?v=bbbbbbbbbb1")
        self.assertEqual(body[0], body[3][:0] + ["1"] + body[3][1:])
        self.assertEqual(body[1][4], "")  # no Spotify id, no link
        self.assertEqual((body[2][5], body[2][7], body[2][8], body[2][9]), ("missing", "", "", ""))
        self.assertEqual(body[4][3:5], ["1:01", "https://open.spotify.com/track/" + "Z" * 22])
        for row in body:
            for cell in row:
                self.assertNotIn(cell[:1], ("=", "+", "-", "@", "\t", "\r"), row)
                self.assertFalse(any(ord(char) < 32 for char in cell), row)
        for word in (str(self.root), "Secret Album", "USABC"):
            self.assertNotIn(word, text)

    def test_json_and_links_formats(self):
        session = self.prepared()
        result, text = self.export(session, "json")
        data = json.loads(text)
        self.assertEqual(result["rows"], 5)
        self.assertEqual([item["position"] for item in data], [1, 2, 3, 4, 5])
        self.assertEqual([tuple(item) for item in data], [transfer.COLUMNS] * 5)
        self.assertEqual(data[1]["title"], '=HYPERLINK("http://x","y")')
        self.assertEqual((data[0]["artists"], data[0]["match_artists"]), (["Bob"], ["Bob"]))
        self.assertEqual(data[3]["match_link"], "https://music.youtube.com/watch?v=bbbbbbbbbb1")
        self.assertNotIn(str(self.root), text)
        result, text = self.export(session, "links", "links.txt")
        self.assertEqual(text, "https://music.youtube.com/watch?v=bbbbbbbbbb1\n" * 2)
        self.assertEqual((result["rows"], result["skipped"]), (2, 3))

    def test_direct_export_applies_and_drops_corrections_from_another_playlist(self):
        first = self.load("Alpha", "Beta")["session"]
        other = self.root / "other.csv"
        other.write_text(HEADER + line("Alpha") + line("Echo") + line("Alpha"))
        second = self.done(action="import", own=True, source={"kind": "file", "value": str(other)})["session"]
        self.done(action="select", session=first, index=0, choice={"link": "https://youtu.be/zzzzzzzzzzz"})
        result, text = self.export(second, "links", "corrected.txt")  # no show or match in between
        self.assertEqual((result["rows"], result["skipped"]), (2, 1))
        self.assertEqual(text, "https://music.youtube.com/watch?v=zzzzzzzzzzz\n" * 2)
        _, text = self.export(second, "csv", "corrected.csv")
        self.assertEqual([row[5] for row in csv.reader(io.StringIO(text))][1:], ["matched", "pending", "matched"])
        self.done(action="select", session=first, index=0, choice=None)
        result, text = self.export(second, "links", "cleared.txt")
        self.assertEqual((result["rows"], result["skipped"], text), (0, 3, ""))
        self.assertEqual([row["match"] and row["match"]["corrected"] for row in self.rows(second)], [False, None, False])
        self.assertEqual(self.search.calls, [])

    def test_unmatched_session_exports_pending_rows_and_no_links(self):
        session = self.load("Alpha", "Beta")["session"]
        _, text = self.export(session, "csv")
        self.assertEqual([row[5] for row in csv.reader(io.StringIO(text))][1:], ["pending", "pending"])
        result, text = self.export(session, "links")
        self.assertEqual((text, result["rows"], result["skipped"]), ("", 0, 2))

    def test_export_never_overwrites_or_follows_links(self):
        session = self.load("Alpha")["session"]
        out = self.root / "out"
        request = {"action": "export", "session": session, "format": "csv"}
        _, text = self.export(session, "csv", "a.csv")
        self.assertEqual(stat.S_IMODE((out / "a.csv").stat().st_mode), 0o600)
        self.assertEqual([p.name for p in out.iterdir()], ["a.csv"])  # no temporary file left behind
        self.assertEqual(self.expect_error(dest=str(out / "a.csv"), **request), "File exists")
        self.assertEqual((out / "a.csv").read_text(), text)
        target = self.root / "target.txt"
        target.write_text("keep")
        (out / "link.csv").symlink_to(target)
        (out / "dangling.csv").symlink_to(self.root / "nowhere.csv")
        self.expect_error(dest=str(out / "link.csv"), **request)
        self.expect_error(dest=str(out / "dangling.csv"), **request)
        self.assertEqual(target.read_text(), "keep")
        self.assertFalse((self.root / "nowhere.csv").exists())
        (self.root / "alias").symlink_to(out, target_is_directory=True)
        self.assertIn("folder", self.expect_error(dest=str(self.root / "alias" / "b.csv"), **request))
        (out / "child").mkdir()  # a symbolic link anywhere above the folder is refused too
        self.assertIn("folder", self.expect_error(dest=str(self.root / "alias" / "child" / "b.csv"), **request))
        self.assertIn("folder", self.expect_error(dest=str(out / "child" / ".." / ".." / "alias" / "b.csv"), **request))
        events, code = self.call(lambda: True, dest=str(out / "child" / "c.csv"), **request)
        self.assertEqual((events, code), ([{"event": "cancelled"}], 0))
        self.assertEqual(list((out / "child").iterdir()), [])
        self.assertIn("folder", self.expect_error(dest=str(self.root / "missing" / "b.csv"), **request))
        self.assertIn("folder", self.expect_error(dest=str(out / "a.csv" / "b.csv"), **request))
        self.assertIn("absolute", self.expect_error(dest="out/b.csv", **request))
        self.assertIn("absolute", self.expect_error(dest="b.csv", **request))
        for name in (".hidden", "-rf", "bad\nname.csv", "x" * 300):
            self.assertIn("file name", self.expect_error(dest=str(out / name), **request))
        self.expect_error(dest=str(out) + "/", **request)
        self.expect_error(dest=str(out / "b.xml"), session=session, action="export", format="xml")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["a.csv", "child", "dangling.csv", "link.csv"])


class ExportsTests(TransferCase):
    def setUp(self):
        super().setUp()
        for name in ("XDG_CONFIG_HOME", "XDG_DOWNLOAD_DIR"):
            os.environ.pop(name, None)
        self.folder = self.root / "home" / "Downloads"
        self.folder.mkdir()
        self.clock = 1_700_000_000

    def put(self, name, body=None, age=0, folder=None):
        path = (folder or self.folder) / name
        data = HEADER + line("Alpha") + line("Beta") if body is None else body
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        os.utime(path, (self.clock - age, self.clock - age))
        return path

    def names(self, **request):
        return [item["name"] for item in self.done(action="exports", **request)["exports"]]

    def test_lists_playlist_exports_newest_first(self):
        self.put("old.csv", age=500)
        new = self.put("new.CSV", "\ufeff" + HEADER + line("Alpha") + ",Nobody,1,\n", age=5)
        self.put("middle.csv", '"Track URI";"Track Name"\n"spotify:track:' + "A" * 22 + '";"Alpha"\n', age=50)
        result = self.done(action="exports")
        folder = str(self.folder)
        self.assertEqual((result["folder"], result["folders"]), (folder, [folder]))
        self.assertEqual(result["exports"], [
            {"path": str(new), "name": "new.CSV", "folder": folder, "modified": self.clock - 5, "tracks": 1},
            {"path": str(self.folder / "middle.csv"), "name": "middle.csv", "folder": folder,
             "modified": self.clock - 50, "tracks": 1},
            {"path": str(self.folder / "old.csv"), "name": "old.csv", "folder": folder,
             "modified": self.clock - 500, "tracks": 2},
        ])
        self.assertFalse(self.state.exists())  # listing needs and creates no state
        # A listed path is accepted by the importer as it is.
        self.assertEqual(self.done(action="import", own=True, source={"kind": "file", "value": str(new)})["count"], 1)

    def test_since_filter(self):
        self.put("old.csv", age=500)
        self.put("edge.csv", age=100)
        self.put("new.csv", age=5)
        self.assertEqual(self.names(since=self.clock - 100), ["new.csv", "edge.csv"])
        self.assertEqual(self.names(since=self.clock - 99.5), ["new.csv"])
        self.assertEqual(self.names(since=self.clock + 1), [])
        self.assertEqual(self.names(since=0), ["new.csv", "edge.csv", "old.csv"])
        for bad in ("1", None, True, -1, [1], float("inf"), 1e12):
            with self.subTest(since=bad):
                self.assertIn("since", self.expect_error(action="exports", since=bad))

    def test_only_regular_csv_files_at_the_top_level(self):
        real = self.put("real.csv")
        (self.folder / "link.csv").symlink_to(real)
        (self.folder / "dangling.csv").symlink_to(self.folder / "absent.csv")
        (self.folder / "folder.csv").mkdir()
        self.put("inside.csv", folder=self.folder / "folder.csv")
        (self.folder / "deep").mkdir()
        self.put("nested.csv", folder=self.folder / "deep")
        os.mkfifo(self.folder / "pipe.csv")
        self.put("list.txt")
        self.put("list.csv.part")
        self.put("list.json", '[{"title": "Alpha", "id": "' + "A" * 22 + '"}]')
        self.put(".hidden.csv")
        self.put("line\nbreak.csv")
        self.put("outside.csv", folder=self.root / "home")
        self.assertEqual(self.names(), ["real.csv"])

    def test_wrong_headers_and_garbage_are_skipped_silently(self):
        self.put("good.csv")
        self.put("no-id.csv", "Track Name,Artist Name(s)\nAlpha,Ann\n")
        self.put("no-title.csv", "Track URI,Artist Name(s)\nspotify:track:" + "A" * 22 + ",Ann\n")
        self.put("contacts.csv", "Name,ID\nAnn,17\nBob,18\n")  # the right columns, but no Spotify ID in them
        self.put("header-only.csv", HEADER)
        self.put("empty.csv", "")
        self.put("binary.csv", bytes(range(256)) * 40)
        self.put("nul.csv", HEADER.encode() + b"\0" + line("Alpha").encode())
        self.put("latin.csv", HEADER.encode() + "Caf\xe9,Ann,1,spotify:track:".encode("latin-1") + b"A" * 22 + b"\n")
        self.put("quote.csv", HEADER + '"Alpha,Ann,1,spotify:track:' + "A" * 22 + "\n" + "x" * 200000 + "\n")
        self.put("unreadable.csv").chmod(0)
        events, code = self.call(action="exports")
        self.assertEqual((code, len(events)), (0, 1))
        self.assertEqual([item["name"] for item in events[0]["exports"]], ["good.csv"])

    def test_oversized_files_are_never_opened(self):
        self.put("good.csv", age=10)
        big = self.put("big.csv", HEADER + line("Alpha") * 40)
        with mock.patch.object(spotify, "MAX_FILE", big.stat().st_size - 1):
            self.assertEqual(self.names(), ["good.csv"])
        with mock.patch.object(spotify, "MAX_FILE", big.stat().st_size):
            self.assertEqual(self.names(), ["big.csv", "good.csv"])
        # Growing after the directory listing is caught by the bounded read as well.
        with mock.patch.object(spotify, "MAX_FILE", big.stat().st_size), mock.patch.object(os, "fstat") as check:
            check.return_value.st_size, check.return_value.st_mode = 1, big.stat().st_mode
            check.return_value.st_mtime = self.clock
            big.write_bytes(big.read_bytes() + line("Beta").encode())
            os.utime(self.folder / "good.csv", (self.clock, self.clock))
            self.assertEqual(self.names(), ["good.csv"])

    def test_only_a_prefix_of_other_csv_files_is_read(self):
        self.put("table.csv", "a,b\n" + "1,2\n" * 100000)
        sizes = []
        real = open

        def spy(file, *args, **kwargs):
            handle = real(file, *args, **kwargs)
            if isinstance(file, int):
                read = handle.read
                handle = mock.Mock(wraps=handle, **{"read.side_effect": lambda size: sizes.append(size) or read(size),
                                                    "fileno.side_effect": handle.fileno})
                handle.__enter__ = lambda this: this
                handle.__exit__ = lambda this, *exc: this.close()
            return handle

        with mock.patch("builtins.open", spy):
            self.assertEqual(self.names(), [])
        self.assertEqual(sizes, [transfer.EXPORT_PREFIX])

    def test_caps_on_examined_and_returned_files(self):
        for index in range(8):
            self.put(f"list{index}.csv", age=index)
        self.assertEqual(self.names(), [f"list{index}.csv" for index in range(transfer.EXPORT_LIMIT)])
        self.assertEqual(transfer.EXPORT_LIMIT, 5)
        self.assertEqual(transfer.EXPORT_SCAN, 50)
        for index in range(4):
            self.put(f"table{index}.csv", "a,b\n1,2\n", age=-1 - index)
        with mock.patch.object(transfer, "EXPORT_SCAN", 5), mock.patch.object(
                transfer, "read_export", wraps=transfer.read_export) as read:
            self.assertEqual(self.names(), ["list0.csv"])  # four newer tables use up the scan
        self.assertEqual(read.call_count, 5)

    def test_full_reads_share_one_budget_per_listing(self):
        self.assertEqual(transfer.EXPORT_BYTES, 4 * transfer.spotify.MAX_FILE)
        for index in range(4):
            self.put(f"list{index}.csv", age=index)
        size = (self.folder / "list0.csv").stat().st_size
        with mock.patch.object(transfer, "EXPORT_BYTES", 2 * size):
            self.assertEqual(self.names(), ["list0.csv", "list1.csv"])  # the third no longer fits
        # A recognised header without one Spotify ID is read in full, so it counts as well.
        self.put("newest.csv", HEADER + "local,none\n", age=-1)
        with mock.patch.object(transfer, "EXPORT_BYTES", 2 * size):
            self.assertEqual(self.names(), ["list0.csv"])

    def test_download_folder_follows_the_desktop_setting(self):
        self.put("default.csv")
        other = self.root / "home" / "Mine \"x\""
        other.mkdir()
        self.put("other.csv", folder=other)
        config = self.root / "home" / ".config"
        config.mkdir()
        (config / "user-dirs.dirs").write_text('# comment\nXDG_MUSIC_DIR="$HOME/Music"\nXDG_DOWNLOAD_DIR="$HOME/Mine \\"x\\""\n')
        self.assertEqual(self.done(action="exports")["folder"], str(other))
        self.assertEqual(self.names(), ["other.csv"])
        elsewhere = self.root / "conf"
        elsewhere.mkdir()
        (elsewhere / "user-dirs.dirs").write_text(f'XDG_DOWNLOAD_DIR="{self.root}/out"\n')
        self.put("out.csv", folder=self.root / "out")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(elsewhere)}):
            self.assertEqual(self.names(), ["out.csv"])
        # The home folder itself, a relative value or no folder at all: ~/Downloads, or an empty list.
        for value in ('"$HOME"', '"$HOME/"', '"relative"', "unquoted"):
            (config / "user-dirs.dirs").write_text(f"XDG_DOWNLOAD_DIR={value}\n")
            with self.subTest(value=value):
                self.assertEqual(self.names(), ["default.csv"])
        (config / "user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/absent"\n')
        absent = str(self.root / "home" / "absent")
        self.assertEqual(self.done(action="exports"), {"event": "done", "folder": absent, "folders": [absent],
                                                       "exports": []})
        # A missing download folder does not hide the extra folders.
        result = self.done(action="exports", folders=[str(other)])
        self.assertEqual((result["folder"], result["folders"]), (absent, [absent, str(other)]))
        self.assertEqual([(item["name"], item["folder"]) for item in result["exports"]], [("other.csv", str(other))])

    def extra(self, name):
        folder = self.root / name
        folder.mkdir()
        return folder

    def test_extra_folders_are_merged_newest_first(self):
        music, lists = self.extra("music"), self.extra("lists")
        self.put("d-old.csv", age=400)
        self.put("d-new.csv", age=10)
        self.put("m-mid.csv", age=100, folder=music)
        self.put("m-newest.csv", age=1, folder=music)
        self.put("l-mid.csv", age=200, folder=lists)
        self.put("l-tie.csv", age=10, folder=lists)  # same second as d-new.csv: the download folder goes first
        os.utime(lists / "l-tie.csv", ns=((self.clock - 10) * 10**9,) * 2)
        os.utime(self.folder / "d-new.csv", ns=((self.clock - 10) * 10**9,) * 2)
        (music / "deep").mkdir()
        self.put("nested.csv", folder=music / "deep")
        self.put("notes.csv", "a,b\n1,2\n", folder=lists)
        result = self.done(action="exports", folders=[str(music), str(lists)])
        self.assertEqual(result["folder"], str(self.folder))
        self.assertEqual(result["folders"], [str(self.folder), str(music), str(lists)])
        self.assertEqual([(item["name"], item["folder"]) for item in result["exports"]], [
            ("m-newest.csv", str(music)), ("d-new.csv", str(self.folder)), ("l-tie.csv", str(lists)),
            ("m-mid.csv", str(music)), ("l-mid.csv", str(lists))])  # d-old.csv is the sixth
        for item in result["exports"]:
            self.assertEqual(item["path"], os.path.join(item["folder"], item["name"]))
            self.assertEqual(sorted(item), ["folder", "modified", "name", "path", "tracks"])
        self.assertEqual(len(result["exports"]), transfer.EXPORT_LIMIT)
        self.assertEqual(self.names(folders=[str(music), str(lists)], since=self.clock - 10),
                         ["m-newest.csv", "d-new.csv", "l-tie.csv"])
        self.assertEqual(self.names(folders=[]), ["d-new.csv", "d-old.csv"])
        self.assertFalse(self.state.exists())
        # A listed path from an extra folder is accepted by the importer as it is.
        picked = result["exports"][0]["path"]
        self.assertEqual(self.done(action="import", own=True, source={"kind": "file", "value": picked})["count"], 2)

    def test_extra_folders_repeat_and_symlink_resolve_to_one_scan(self):
        music = self.extra("music")
        self.put("m.csv", folder=music)
        self.put("d.csv", age=5)
        (self.root / "alias").symlink_to(music, target_is_directory=True)
        with mock.patch.object(transfer, "folder_exports", wraps=transfer.folder_exports) as scan:
            result = self.done(action="exports", folders=[str(music), str(music) + "/", str(self.root / "alias"),
                                                          str(self.folder)])
        self.assertEqual(scan.call_count, 2)
        self.assertEqual(result["folders"], [str(self.folder), str(music)])
        self.assertEqual([(item["name"], item["folder"]) for item in result["exports"]],
                         [("m.csv", str(music)), ("d.csv", str(self.folder))])

    def test_extra_folders_are_validated_before_anything_is_listed(self):
        self.put("d.csv")
        music = self.extra("music")
        (music / "file.csv").write_text(HEADER + line("Alpha"))
        (self.root / "dangling").symlink_to(self.root / "nowhere")
        more = [str(self.extra(f"extra{index}")) for index in range(transfer.EXPORT_FOLDERS + 1)]
        self.assertEqual(transfer.EXPORT_FOLDERS, 4)
        self.assertEqual(self.names(folders=more[:4]), ["d.csv"])
        with mock.patch.object(transfer, "folder_exports", wraps=transfer.folder_exports) as scan:
            for bad, message in (
                (more, "at most 4"), (str(music), "must be a list"), ({"a": str(music)}, "must be a list"),
                (None, "must be a list"), (True, "must be a list"),
                (["music"], "absolute path"), (["~/music"], "absolute path"), ([""], "absolute path"),
                ([5], "absolute path"), ([None], "absolute path"), ([[str(music)]], "absolute path"),
                ([str(music) + "/../music"], "absolute path"), ([str(music / "..")], "absolute path"),
                (["/.."], "absolute path"), ([str(music) + "\0"], "absolute path"),
                ([str(music) + "\n"], "absolute path"), (["/" + "x" * 5000], "absolute path"),
                ([str(self.root / "nowhere")], "Not an existing folder"),
                ([str(self.root / "dangling")], "Not an existing folder"),
                ([str(music / "file.csv")], "Not an existing folder"),
                ([str(music), str(self.root / "nowhere")], "Not an existing folder"),
            ):
                with self.subTest(folders=bad):
                    self.assertIn(message, self.expect_error(action="exports", folders=bad))
            self.assertEqual(scan.call_count, 0)

    def test_scan_and_byte_bounds_apply_to_each_folder(self):
        music = self.extra("music")
        for index in range(3):
            self.put(f"d{index}.csv", age=10 + index)
            self.put(f"m{index}.csv", age=20 + index, folder=music)
        size = (self.folder / "d0.csv").stat().st_size
        with mock.patch.object(transfer, "EXPORT_BYTES", 2 * size):  # two full reads in each folder, not two in all
            self.assertEqual(self.names(folders=[str(music)]), ["d0.csv", "d1.csv", "m0.csv", "m1.csv"])
        for index in range(4):  # newer tables that are not playlists use up a folder's scan
            self.put(f"table{index}.csv", "a,b\n1,2\n", age=-1 - index)
        with mock.patch.object(transfer, "EXPORT_SCAN", 5), mock.patch.object(
                transfer, "read_export", wraps=transfer.read_export) as read:
            self.assertEqual(self.names(folders=[str(music)]), ["d0.csv", "m0.csv", "m1.csv", "m2.csv"])
        self.assertEqual(read.call_count, 5 + 3)
        for index in range(8):  # one folder alone can fill the list, and never more than the limit is returned
            self.put(f"n{index}.csv", age=index, folder=music)
        self.assertEqual(self.names(folders=[str(music)]), [f"n{index}.csv" for index in range(5)])

    def test_cancel_and_cli(self):
        self.put("list.csv")
        events, code = self.call(cancelled=lambda: True, action="exports")
        self.assertEqual((events, code), ([{"event": "cancelled"}], 0))
        env = {"HOME": self.env["HOME"], "XDG_STATE_HOME": self.env["XDG_STATE_HOME"], "PATH": os.defpath,
               "PYTHONDONTWRITEBYTECODE": "1"}
        request = json.dumps({"action": "exports", "since": self.clock, "panel": True,
                              "folders": [str(self.root / "out")]}).encode()
        result = subprocess.run([sys.executable, str(ROOT / "transfer.py")], input=request, capture_output=True,
                                env=env, timeout=30)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        lines = result.stdout.decode().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual([item["name"] for item in json.loads(lines[0])["exports"]], ["list.csv"])


class ProtocolTests(TransferCase):
    def test_bad_requests(self):
        self.assertEqual(self.expect_error(action="download"), "Unknown action")
        events = []
        self.assertEqual(transfer.run(["status"], events.append), 1)
        self.assertEqual(events, [{"event": "error", "error": "Invalid request"}])

    def test_module_stays_metadata_only(self):
        source = (ROOT / "transfer.py").read_text()
        for word in ("import jobs", "import batch", "import download", "import engine", "subprocess", "yt_dlp",
                     "yt-dlp", "enqueue"):
            self.assertNotIn(word, source)
        self.assertEqual(set(transfer.ACTIONS), {"status", "import", "show", "match", "select", "export", "exports"})
        # Nothing contacts Spotify or takes sign-in data: the only network use is the opt-in search in ytmusic.
        for word in ("spotify.fetch", "spotify.request", "SPOTIFY_", "credential", "token", "secret", "urllib",
                     "socket", "http.client", "api.spotify.com", "accounts.spotify.com"):
            self.assertNotIn(word, source)
        for name in ("scrub", "secrets"):
            self.assertFalse(hasattr(transfer, name), name)
        # Listing exports reads local files only: nothing in it reaches the search.
        listing = source[source.index("def download_dir():"):source.index("ACTIONS = {")]
        for word in ("matcher(", "ytmusic", "save(", "state_dir("):
            self.assertNotIn(word, listing)
        self.assertEqual(listing.count("os.O_NOFOLLOW"), 1)
        self.assertIn("follow_symlinks=False", listing)

    def cli(self, payload, script=str(ROOT / "transfer.py")):
        env = {**os.environ, **self.env, "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run([sys.executable, script], input=payload, capture_output=True, env=env, timeout=30)

    def test_cli_status_and_error_exit_code(self):
        session = self.load("Alpha")["session"]
        result = self.cli(json.dumps({"action": "status"}).encode())
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        lines = result.stdout.decode().splitlines()
        self.assertEqual(len(lines), 1)
        status = json.loads(lines[0])
        self.assertEqual((status["event"], status["sessions"][0]["id"]), ("done", session))
        self.assertEqual(sorted(status), ["event", "sessions", "ytmusicapi"])
        result = self.cli(json.dumps({"action": "show", "session": "f" * 16}).encode())
        self.assertEqual((result.returncode, result.stderr), (1, b""))
        self.assertEqual(json.loads(result.stdout)["event"], "error")
        link = {"action": "import", "own": True, "network": True, "source": {"kind": "url", "value": "spotify:playlist:" + "P" * 22}}
        result = self.cli(json.dumps(link).encode())
        self.assertEqual((result.returncode, result.stderr), (1, b""))
        self.assertEqual(json.loads(result.stdout), {"event": "error", "error": transfer.LINK_SOURCE})
        for payload in (b"not json", b"", b"[1]", b" " * (transfer.LIMIT + 1)):
            result = self.cli(payload)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout.decode().splitlines()[-1])["event"], "error")

    def test_sigterm_during_slow_match_ends_with_cancelled(self):
        titles = ["Tune" + chr(65 + i) * 3 for i in range(12)]
        self.csv.write_text("title,artist\n" + "".join(f"{title},Art\n" for title in titles))
        session = self.done(action="import", own=True, source={"kind": "file", "value": str(self.csv)})["session"]
        helper = self.root / "slow.py"  # the real CLI with a slow offline search plugged into the hook
        helper.write_text(textwrap.dedent(f"""
            import sys, time
            sys.path.insert(0, {str(ROOT)!r})
            import transfer

            def search(query):
                time.sleep(0.3)
                return []

            transfer.SEARCH = search
            transfer.SAVE_EVERY = 1
            sys.exit(transfer.main())
        """))
        env = {**os.environ, **self.env, "PYTHONDONTWRITEBYTECODE": "1"}
        proc = subprocess.Popen([sys.executable, str(helper)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, text=True)
        self.addCleanup(proc.kill)
        proc.stdin.write(json.dumps({"action": "match", "session": session, "network": True}))
        proc.stdin.close()
        lines = [proc.stdout.readline()]  # each event is flushed as it happens
        self.assertEqual(json.loads(lines[0])["event"], "match")
        proc.send_signal(signal.SIGTERM)
        lines += proc.stdout.read().splitlines()
        self.assertEqual(proc.wait(timeout=20), 0, proc.stderr.read())
        proc.stdout.close()
        proc.stderr.close()
        events = [json.loads(item) for item in lines if item.strip()]
        self.assertEqual(events[-1]["event"], "cancelled")
        self.assertEqual(events[-1]["session"], session)
        matched = [e["index"] for e in events if e["event"] == "match"]
        self.assertLess(len(matched), len(titles))
        self.assertEqual(events[-1]["done"], len(matched))
        saved = [row["index"] for row in self.rows(session) if row["match"]]
        self.assertEqual(sorted(saved), sorted(matched))  # state was saved before the last line
        asked = []
        with mock.patch.object(transfer, "SEARCH", lambda query: asked.append(query) or []):
            done = self.done(action="match", session=session, network=True)
        self.assertEqual(done["missing"], len(titles))
        self.assertTrue(asked)
        self.assertFalse([query for query in asked if any(titles[i] in query for i in saved)])


if __name__ == "__main__":
    unittest.main()
