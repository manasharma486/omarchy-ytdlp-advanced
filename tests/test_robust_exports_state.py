"""Edge cases of importing an export file and of the saved playlist files, and a runtime
proof that the whole path from listing to export opens no socket, starts no program and
reads no sign-in data. Offline, in a temporary HOME.
"""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_robust_exports import Case, HEADER, ROOT, ident, row  # noqa: E402

import spotify  # noqa: E402
import transfer  # noqa: E402


def strict(line):
    """One output line as JSON; NaN and Infinity are not JSON and fail."""
    def refuse(name):
        raise AssertionError(f"{name} in output")
    return json.loads(line, parse_constant=refuse)


class StateCase(Case):
    def file(self, name, body):
        folder = self.root / "lists"
        folder.mkdir(exist_ok=True)
        path = folder / name
        path.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
        return path

    def load(self, path):
        return self.done(action="import", own=True, source={"kind": "file", "value": str(path)})

    def sessions(self):
        return sorted(path.name for path in self.state.glob("*")) if self.state.exists() else []

    def write_session(self, key, data):
        self.state.mkdir(parents=True, exist_ok=True)
        path = self.state / f"{key}.json"
        if not isinstance(data, bytes):
            data = (data if isinstance(data, str) else json.dumps(data)).encode()
        path.write_bytes(data)
        return path


class ImportEdges(StateCase):
    def test_file_name_that_is_not_utf8_ends_in_one_plain_error(self):
        folder = self.root / "lists"
        folder.mkdir()
        odd = os.fsdecode(os.fsencode(folder) + b"/mix-\xff\xfe.csv")
        try:
            Path(odd).write_text("title\n\n")
        except OSError:
            self.skipTest("filesystem takes only UTF-8 names")
        request = {"action": "import", "own": True, "source": {"kind": "file", "value": odd}}
        for body, message in (("title\n\n", "No tracks found in mix-"), (HEADER + row("Alpha"), "not valid UTF-8")):
            Path(odd).write_text(body)
            for locale in ({"LC_ALL": "C.UTF-8"}, {"LC_ALL": "C"}):
                with self.subTest(message=message, locale=locale):
                    result = self.cli(request, **locale)
                    self.assertEqual((result.returncode, result.stderr), (1, b""))  # an event, not a traceback
                    lines = result.stdout.decode("utf-8").splitlines()
                    self.assertEqual(len(lines), 1)
                    self.assertEqual(strict(lines[0])["event"], "error")
                    self.assertIn(message, strict(lines[0])["error"])
                    self.assertNotIn("codec", lines[0])
        self.assertEqual([name for name in self.sessions() if name != "matches"], [])

    def test_lone_surrogates_from_json_escapes_never_reach_storage_or_output(self):
        path = self.file("odd.json", json.dumps({
            "name": "Mix \ud83d", "tracks": [
                {"title": "Half \ud800 pair", "artists": ["A\udfffnn", {"name": "\udc80"}], "id": ident(1)},
                {"title": "\ud800\udbff", "id": ident(2)},                 # nothing but surrogates: no title
                {"title": "Whole \ud83c\udfb5 pair", "artists": "B\udc00ob", "uri": f"spotify:track:{ident(3)}"}]}))
        self.assertIn("\\ud800", path.read_text())
        done = self.load(path)
        self.assertEqual((done["name"], done["count"]), ("Mix", 2))
        result = self.cli({"action": "show", "session": done["session"], "panel": True})
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        events = [strict(line) for line in result.stdout.decode("utf-8").splitlines()]
        tracks = [item["track"] for event in events if event["event"] == "rows" for item in event["rows"]]
        self.assertEqual(tracks, [
            {"title": "Half pair", "artists": ["A nn"], "duration_ms": 0, "spotify_id": ident(1)},
            {"title": "Whole \U0001f3b5 pair", "artists": ["B ob"], "duration_ms": 0, "spotify_id": ident(3)}])
        (self.state / f"{done['session']}.json").read_bytes().decode("utf-8")
        self.assertEqual(spotify.clean("a\ud800b\udfff"), "a b")
        self.assertEqual(transfer.text("\udcffa\ud800"), "a")
        with self.assertRaisesRegex(ValueError, "invalid characters"):
            spotify.parse_url(f"https://open.spotify.com/track/{ident(1)}?si=\udcff")

    def test_same_file_through_a_linked_folder_is_one_playlist(self):
        path = self.file("list.csv", HEADER + row("Alpha") + row("Beta", 2))
        (self.root / "alias").symlink_to(path.parent, target_is_directory=True)
        os.symlink(self.root / "home", self.root / "home2")
        first = self.load(path)
        again = self.load(self.root / "alias" / "list.csv")
        dotted = self.load(f"{path.parent}/./../lists//list.csv")
        self.assertEqual({first["session"], again["session"], dotted["session"]}, {first["session"]})
        self.assertEqual((again["added"], again["kept"], dotted["kept"]), (0, 2, 2))
        self.assertEqual([name for name in self.sessions() if name != "matches"], [f"{first['session']}.json"])
        stored = json.loads((self.state / f"{first['session']}.json").read_text())
        self.assertEqual(stored["source"], {"kind": "file", "value": str(path)})
        # "~" is the temporary HOME here; the last component itself is never followed.
        self.put("home.csv", folder=self.root / "home")
        home = self.load("~/home.csv")
        self.assertNotEqual(home["session"], first["session"])
        (path.parent / "link.csv").symlink_to(path)
        self.assertIn("links are not followed", self.error(
            action="import", own=True, source={"kind": "file", "value": str(self.root / "alias" / "link.csv")}))

    def test_hostile_cell_values_stay_inert_text_from_import_to_export(self):
        marker = self.root / "marker"
        titles = ["=cmd|' /C calc'!A0", "+1+1", "-2+3", "@SUM(1)", "\t=HYPERLINK(\"http://x\",\"y\")",
                  "<img src=x onerror=alert(1)>", "../../../etc/passwd", "/etc/shadow", f"$(touch {marker})",
                  f"`touch {marker}`", "\"; DROP TABLE corrections;--", "%s%n%x", "\x1b[2J\x07bell", "{{7*7}}",
                  "a\x00b", "two\nlines", "L" * 5000]
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow(["Track Name", "Artist Name(s)", "Duration (ms)", "Track URI"])
        for index, title in enumerate(titles):
            writer.writerow([title, "=Ann;+Bob;@Cy", "1000", f"spotify:track:{ident(index)}"])
        path = self.file("A\nB =1 " + "n" * 230 + ".csv", out.getvalue())
        done = self.load(path)
        self.assertEqual(done["count"], len(titles))
        self.assertLessEqual(len(done["name"]), 200)
        self.assertNotRegex(done["name"], r"[\x00-\x1f\x7f]")
        rows = self.done(action="show", session=done["session"])["rows"]
        expected = [spotify.clean(title) for title in titles]
        self.assertEqual([item["track"]["title"] for item in rows], expected)
        self.assertEqual(expected[-5:], ["[2J bell", "{{7*7}}", "a b", "two lines", "L" * 512])
        self.assertEqual(rows[0]["track"]["artists"], ["=Ann", "+Bob", "@Cy"])
        # A pasted link on the SQL-looking row is stored and found again: the text was only ever a value.
        at = titles.index("\"; DROP TABLE corrections;--")
        link = "https://music.youtube.com/watch?v=aaaaaaaaaa1"
        self.assertEqual(self.done(action="select", session=done["session"], index=at,
                                   choice={"link": link})["match"]["candidates"][0]["url"], link)
        (self.root / "out").mkdir()
        dest = self.root / "out" / "list.csv"
        self.done(action="export", session=done["session"], format="csv", dest=str(dest))
        table = list(csv.reader(io.StringIO(dest.read_text(encoding="utf-8"), newline="")))
        self.assertEqual(len(table), len(titles) + 1)
        for line, title in zip(table[1:], expected):
            self.assertEqual(len(line), len(transfer.COLUMNS))
            for cell in line:
                self.assertNotRegex(cell, r"^[=+\-@\t\r]|[\x00-\x1f\x7f]")
            self.assertEqual(line[1].lstrip("'") if title[:1] in "=+-@" else line[1], title)
            self.assertEqual(line[2], "'=Ann; +Bob; @Cy")
        self.assertEqual(table[at + 1][9], link)
        self.assertFalse(marker.exists())
        self.assertEqual(sorted(item.name for item in self.root.iterdir()), ["home", "lists", "out", "state"])
        self.assertEqual([item.name for item in (self.root / "out").iterdir()], ["list.csv"])

    def test_unreadable_table_never_replaces_the_saved_playlist(self):
        path = self.file("list.csv", HEADER + row("Alpha") + row("Beta", 2))
        session = self.load(path)["session"]
        saved = self.state / f"{session}.json"
        before = saved.read_bytes()
        uri = f"spotify:track:{ident(1)}"
        for body, message in (
                (HEADER + f'"Alpha,Ann,1,{uri}\n' + "x" * 200000 + "\n", "not a readable CSV"),  # one endless cell
                (HEADER + "x" * 140000 + f",Ann,1,{uri}\n", "not a readable CSV"),
                ((HEADER + row("Alpha")).encode("utf-16"), "UTF-8"),
                ((HEADER + row("Alpha")).encode() + b"Caf\xe9,Ann,1,\n", "UTF-8"),
                ((HEADER + row("Alpha")).encode()[:-3] + "€".encode()[:2], "UTF-8"),   # cut inside a character
                (b"\x00" * 4096, "title column"),
                (HEADER + ",Ann,1," + uri + "\n" * 3, "No tracks found in list.csv"),
                ("Track Name|Track URI\nAlpha|" + uri + "\n", "title column"),
                ("\n" + HEADER + row("Alpha"), "title column")):
            path.write_bytes(body if isinstance(body, bytes) else body.encode())
            with self.subTest(message=message, body=body[:30]):
                self.assertIn(message, self.error(action="import", own=True,
                                                  source={"kind": "file", "value": str(path)}))
                self.assertEqual(saved.read_bytes(), before)
        self.assertEqual([name for name in self.sessions() if name != "matches"], [saved.name])
        # A quote that is never closed but stays small is one long title, cut to a line of 512 characters.
        path.write_text(HEADER + f'"Alpha,Ann,1,{uri}\n' + row("Beta") * 40)
        self.assertEqual(self.load(path)["count"], 1)
        title = self.done(action="show", session=session)["rows"][0]["track"]["title"]
        self.assertEqual((len(title), "\n" in title, title[:10]), (512, False, "Alpha,Ann,"))

    def test_file_that_grows_while_it_is_read_is_refused(self):
        path = self.file("list.csv", HEADER + row("Alpha") * 50)
        size = path.stat().st_size
        real = os.fstat

        def earlier(descriptor):  # the size as it was before the writer added the rest
            info = real(descriptor)
            return os.stat_result((info.st_mode, info.st_ino, info.st_dev, info.st_nlink, info.st_uid, info.st_gid,
                                   10, info.st_atime, info.st_mtime, info.st_ctime))

        with mock.patch.object(spotify, "MAX_FILE", size - 1), mock.patch.object(os, "fstat", earlier):
            with self.assertRaisesRegex(ValueError, "up to 8 MiB"):
                spotify.read_file(path)
        with mock.patch.object(spotify, "MAX_FILE", size), mock.patch.object(os, "fstat", earlier):
            self.assertEqual(spotify.read_file(path)["total"], 50)

    def test_json_values_of_the_wrong_kind_are_dropped_not_trusted(self):
        deep = {"title": "Deep"}
        for _ in range(50):
            deep = {"title": deep}
        items = [
            {"title": 5, "name": ["x"]}, {"title": {"a": 1}}, {"title": True}, deep, {"title": " \t\n "},
            {"title": "Types", "artists": {"name": "Ann"}, "duration_ms": "215000", "id": 5},
            {"title": "Numbers", "artists": [1, None, ["Ann"], {"name": 7}, {"nom": "x"}, " Bob "],
             "duration_ms": 1e308, "id": [ident(1)]},
            {"title": "Many", "artists": [f"A{index}" for index in range(60)], "duration_ms": True},
            {"title": "Clock", "duration": {"ms": 1}, "uri": f"spotify:album:{ident(1)}"},
            {"title": "Negative", "duration_ms": -5, "duration": "3:00", "spotify_id": ident(2), "id": "ignored"},
            {"name": "Wrapped", "type": "track", "track": "a plain string, not a wrapper", "duration": 185},
            {"item": {"track": {"name": "Twice wrapped"}}},
            {"title": "Typed", "type": ["track"]}, {"title": "Local", "is_local": "yes"},
        ]
        path = self.file("types.json", json.dumps({"name": {"x": 1}, "items": {"items": items}}))
        read = spotify.read_file(path)
        self.assertEqual(read["name"], "Types")  # the file's own name when the JSON carries no usable one
        self.assertEqual([(t["title"], t["artists"][:3], t["duration_ms"], t["spotify_id"]) for t in read["tracks"]], [
            ("Types", [], 0, ""), ("Numbers", ["Bob"], 0, ""), ("Many", ["A0", "A1", "A2"], 0, ""),
            ("Clock", [], 0, ""), ("Negative", [], 0, ident(2)), ("Wrapped", [], 185000, "")])
        self.assertEqual(len(read["tracks"][2]["artists"]), spotify.MAX_ARTISTS)
        for body, message in (('[{"title": "A", "duration_ms": NaN}, {"title": "B", "duration_ms": Infinity}]', None),
                              ('[{"title": "A", "duration_ms": 1' + "0" * 5000 + "}]", "not valid JSON"),
                              ('{"tracks": {"items": {"0": {"title": "A"}}}}', "list of tracks"),
                              ('"title,id"', "list of tracks"), ("null", "list of tracks"),
                              (json.dumps([{"title": "x"}] * (spotify.MAX_TRACKS + 1)), "more than 10000")):
            path.write_text(body)
            with self.subTest(body=body[:40]):
                if message is None:
                    self.assertEqual([t["duration_ms"] for t in spotify.read_file(path)["tracks"]], [0, 0])
                else:
                    with self.assertRaisesRegex(ValueError, message):
                        spotify.read_file(path)
        path.write_text(json.dumps([{"title": "x"}] * spotify.MAX_TRACKS))
        self.assertEqual(spotify.read_file(path)["total"], spotify.MAX_TRACKS)

    def test_commands_running_at_the_same_time_leave_one_whole_playlist(self):
        path = self.file("list.csv", HEADER + "".join(row(f"Song {index}", index) for index in range(300)))
        self.put("list.csv")
        env = {**self.env, "PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"}
        requests = [{"action": "import", "own": True, "source": {"kind": "file", "value": str(path)}},
                    {"action": "exports", "folders": [str(path.parent)]}, {"action": "status"}] * 4
        running = []
        for request in requests:
            process = subprocess.Popen([sys.executable, str(ROOT / "transfer.py")], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
            process.stdin.write(json.dumps(request).encode())
            process.stdin.close()
            running.append(process)
        ids = set()
        for request, process in zip(requests, running):
            code = process.wait(timeout=60)
            output, problems = process.stdout.read(), process.stderr.read()
            process.stdout.close()
            process.stderr.close()
            self.assertEqual((code, problems), (0, b""), output)
            event = strict(output.decode().splitlines()[-1])
            self.assertEqual(event["event"], "done")
            if request["action"] == "import":
                self.assertEqual(event["count"], 300)
                ids.add(event["session"])
            elif request["action"] == "exports":
                self.assertEqual([item["tracks"] for item in event["exports"]], [300, 2])
            else:  # a half-written playlist is never listed
                self.assertLessEqual({item["count"] for item in event["sessions"]}, {300})
        self.assertEqual(len(ids), 1)
        self.assertEqual([name for name in self.sessions() if name != "matches"], [f"{ids.pop()}.json"])


class SessionFiles(StateCase):
    def test_numbers_that_are_not_numbers_do_not_lock_a_saved_playlist(self):
        nan, inf = float("nan"), float("inf")
        track = {"title": "Alpha", "artists": ["Ann"], "duration_ms": nan, "spotify_id": ident(1)}
        candidate = {"video_id": "aaaaaaaaaa1", "title": "Alpha", "artists": ["Ann"], "duration_s": nan, "score": nan}
        raw = json.dumps({"version": 1, "id": "ab" * 8, "name": "List", "updated": nan, "rows": [
            {"track": track, "match": {"status": "matched", "confidence": nan, "selected": 0,
                                       "candidates": [candidate, dict(candidate, video_id="aaaaaaaaaa2", score=inf,
                                                                      duration_s=inf)]}},
            {"track": dict(track, title="Beta", duration_ms=inf),
             "match": {"status": "uncertain", "confidence": -inf, "selected": nan, "candidates": [candidate]}}]})
        self.assertIn("NaN", raw)
        self.write_session("ab" * 8, raw)
        result = self.cli({"action": "show", "session": "ab" * 8})
        self.assertEqual((result.returncode, result.stderr), (0, b""), result.stdout)
        shown = strict(result.stdout.decode())
        self.assertEqual([item["track"]["duration_ms"] for item in shown["rows"]], [0, 0])
        first, second = (item["match"] for item in shown["rows"])
        self.assertEqual((first["confidence"], first["selected"], second["confidence"], second["selected"]),
                         (0.0, 0, 0.0, None))
        self.assertEqual([(item["score"], item["duration_s"]) for item in first["candidates"]], [(0.0, 0), (1.0, 0)])
        status = strict(self.cli({"action": "status"}).stdout.decode())
        self.assertEqual([(item["id"], item["count"], item["updated"]) for item in status["sessions"]],
                         [("ab" * 8, 2, 0)])
        (self.root / "out").mkdir()
        for form in ("json", "csv", "links"):
            self.done(action="export", session="ab" * 8, format=form, dest=str(self.root / "out" / f"list.{form}"))
        strict((self.root / "out" / "list.json").read_text())
        self.assertEqual((transfer.number(nan, float), transfer.number(nan), transfer.number(inf, float),
                          transfer.number(-inf, float), transfer.number(inf), transfer.number("7.9", float),
                          transfer.number(-3), transfer.number(10**400, float)), (0.0, 0, inf, 0.0, 0, 7.9, 0, 0.0))

    def test_damaged_saved_playlists_are_skipped_in_the_list_and_refused_one_by_one(self):
        good = self.load(self.file("list.csv", HEADER + row("Alpha")))["session"]
        keys = iter(f"{number:016x}" for number in range(1, 99))
        whole = (self.state / f"{good}.json").read_bytes()
        damaged = [self.write_session(next(keys), body) for body in (
            b"", whole[:-20], whole + b"}", b"[" + whole + b"]", b"null", b'"rows"', b"\xff\xfe" + whole,
            b"[" * 200000, b'{"rows": {"0": {}}}', b'{"rows": "x"}',
            b'{"rows": [5]}', b'{"rows": [null]}', b'{"rows": [{}]}', b'{"rows": [{"track": "Alpha"}]}',
            b'{"rows": [{"track": ["Alpha"]}]}', b'{"rows": [{"track": null, "match": null}]}',
            b'{"rows": [{"track": {"title": "A"}, "match": {"candidates": {"a": 1}}}]}',
            b'{"rows": [{"track": {"title": "A"}, "match": {"candidates": 5}}]}')]
        for make in (lambda path: path.symlink_to(self.state / f"{good}.json"),
                     lambda path: path.symlink_to(path), lambda path: os.mkfifo(path), lambda path: path.mkdir()):
            path = self.state / f"{next(keys)}.json"
            make(path)
            damaged.append(path)
        with mock.patch.object(spotify, "MAX_TRACKS", 3):
            crowded = self.write_session(next(keys), {"rows": [{"track": {"title": "A"}}] * 4})
            self.assertIn("not readable", self.error(action="show", session=crowded.stem))
            self.assertEqual([item["id"] for item in self.done(action="status")["sessions"]], [good])
        crowded.unlink()
        for name in ("notes.json", "0" * 15 + ".json", "0" * 16 + ".JSON", "0" * 16 + ".json.bak", "G" * 16 + ".json"):
            (self.state / name).write_bytes(whole)  # not named like a saved playlist: never read
        status = self.done(action="status")
        self.assertEqual([(item["id"], item["count"]) for item in status["sessions"]], [(good, 1)])
        for path in damaged:
            with self.subTest(file=path.name):
                events, code = self.call(action="show", session=path.stem)
                self.assertEqual((code, [event["event"] for event in events]), (1, ["error"]))
                self.assertLessEqual(len(events[0]["error"]), 400)
                self.assertNotRegex(events[0]["error"], r"[\x00-\x1f]|Traceback")
                for action in ({"action": "match", "network": True}, {"action": "select", "index": 0, "choice": None},
                               {"action": "export", "format": "links", "dest": str(self.root / "out.txt")}):
                    self.error(session=path.stem, **action)
        self.assertFalse((self.root / "out.txt").exists())
        self.assertEqual((self.state / f"{good}.json").read_bytes(), whole)

    def test_everything_read_from_a_saved_playlist_is_cut_to_its_bounds(self):
        candidate = {"video_id": "aaaaaaaaaa1", "title": "C" * 5000, "artists": ["x" * 5000] * 90, "duration_s": 10**30,
                     "score": 55, "url": "https://evil.example/watch?v=aaaaaaaaaa1", "cookie": "SECRET-1"}
        row_ = {"track": {"title": "\x1b[31m" + "T" * 5000, "artists": ["a"] * 90 + [5, None, "", "\x00"],
                          "duration_ms": -5, "spotify_id": "../" * 200, "album": "SECRET-2", "isrc": "SECRET-3"},
                "match": {"status": "<script>", "confidence": 7, "selected": 99, "corrected": "yes",
                          "error": "e" * 5000, "token": "SECRET-4", "candidates": [
                              dict(candidate, video_id="../../../etc"), candidate,
                              dict(candidate, video_id="bbbbbbbbbb1x"), dict(candidate, video_id="ccccccccccc"),
                              "junk", None]},
                "note": "SECRET-5"}
        self.write_session("cd" * 8, {"version": 99, "id": "ef" * 8, "name": "N\n" * 500, "updated": "12",
                                      "source": {"kind": "k" * 99, "value": "v" * 9999, "auth": "SECRET-6"},
                                      "credentials": "SECRET-7", "rows": [row_, {"track": {"title": "Other"}, "match": "junk"}]})
        shown = self.done(action="show", session="cd" * 8)
        text = json.dumps(shown)
        self.assertNotIn("SECRET", text)
        self.assertNotIn("evil.example", text)
        self.assertEqual((shown["session"], len(shown["name"]), "\n" in shown["name"]), ("cd" * 8, 200, False))
        track, match = shown["rows"][0]["track"], shown["rows"][0]["match"]
        self.assertEqual(sorted(track), sorted(transfer.TRACK_FIELDS))
        self.assertEqual((track["title"][:6], len(track["title"]), len(track["artists"]), track["duration_ms"],
                          len(track["spotify_id"])), ("[31mTT", 512, 32, 0, 64))
        self.assertEqual(sorted(match), ["candidates", "confidence", "corrected", "key", "selected", "status"])
        self.assertEqual((match["status"], match["confidence"], match["selected"], match["corrected"]),
                         ("missing", 1.0, None, False))
        self.assertEqual([item["url"] for item in match["candidates"]],
                         ["https://music.youtube.com/watch?v=aaaaaaaaaa1"])  # of the first three, the one valid ID
        for item in match["candidates"]:
            self.assertEqual(sorted(item), sorted(transfer.CANDIDATE_FIELDS))
            self.assertEqual((len(item["title"]), len(item["artists"]), len(item["artists"][0]), item["score"]),
                             (512, 32, 512, 1.0))
        self.assertIsNone(shown["rows"][1]["match"])
        status = self.done(action="status")["sessions"]
        self.assertEqual([(item["id"], item["count"], item["matched"], item["updated"]) for item in status],
                         [("cd" * 8, 2, 0, 12)])
        # An export of it carries no link built from the stored Spotify ID or from a stored URL.
        (self.root / "out").mkdir()
        self.done(action="export", session="cd" * 8, format="json", dest=str(self.root / "out" / "list.json"))
        exported = json.loads((self.root / "out" / "list.json").read_text())
        self.assertEqual([(item["spotify_link"], item["match_link"], item["status"]) for item in exported],
                         [("", "", "missing"), ("", "", "pending")])
        self.assertNotIn("SECRET", json.dumps(exported))


DRIVER = textwrap.dedent("""
    import json, os, sys
    network, files, results = [], [], []
    WATCHED = ("socket.", "ssl.", "http.", "urllib.", "ftplib.", "smtplib.", "imaplib.", "poplib.", "telnetlib.",
               "webbrowser.", "subprocess.", "os.exec", "os.posix_spawn", "os.spawn", "os.system", "os.fork",
               "os.forkpty", "pty.spawn")

    def hook(event, args):
        if event.startswith(WATCHED):
            network.append([event, repr(args)[:200]])
        elif event in ("open", "os.scandir", "os.listdir") and args and isinstance(args[0], (str, bytes)):
            files.append(os.fsdecode(args[0]))

    root, lists, out, repo = sys.argv[1:5]
    sys.path.insert(0, repo)
    sys.addaudithook(hook)
    import transfer

    def run(**request):
        events = []
        code = transfer.run(request, events.append)
        results.append([request["action"], code, events[-1]])
        return events[-1]

    listed = run(action="exports", folders=[lists], network=True, credentials={"token": "TOKEN-IN-REQUEST"})
    for item in listed["exports"]:
        run(action="import", own=True, network=True, source={"kind": "file", "value": item["path"]})
    done = run(action="import", own=True, source={"kind": "file", "value": os.path.join(lists, "list.json")})
    session = done["session"]
    run(action="status")
    run(action="show", session=session)
    run(action="show", session=session, panel=True)
    run(action="select", session=session, index=0, choice={"link": "https://music.youtube.com/watch?v=aaaaaaaaaa1"})
    run(action="select", session=session, index=0, choice=None)
    for form in ("csv", "json", "links"):
        run(action="export", session=session, format=form, dest=os.path.join(out, "list." + form))
    run(action="import", own=True, network=True, source={"kind": "url", "value": "spotify:playlist:" + "P" * 22})
    run(action="import", own=True, network=True,
        source={"kind": "url", "value": "https://open.spotify.com/playlist/" + "P" * 22})
    run(action="match", session=session)
    # Not "socket" or "base64": before Python 3.14 email.utils (for HTTP dates) loads both
    # unused, and the audit hook above already reports any socket that is really made.
    loaded = sorted(name for name in ("ssl", "http.client", "urllib.request", "subprocess", "ytmusicapi",
                                      "requests", "netrc", "getpass", "keyring", "spotipy")
                    if name in sys.modules)
    print(json.dumps({"network": network, "files": files, "results": results, "loaded": loaded}))
""")


class Offline(StateCase):
    def test_listing_import_review_and_export_open_no_socket_and_read_no_sign_in_data(self):
        secret = "SIGN-IN-0123456789-SECRET"
        home = self.root / "home"
        decoys = [".netrc", ".spotify_token", ".cache-user", ".config/spotify/prefs", ".config/spotify/Users/me/user",
                  ".cache/spotify/credentials.json", ".config/spotifyd/spotifyd.conf", ".config/ncspot/credentials.toml",
                  ".config/spotify-tui/client.yml", ".config/spotify-player/credentials.json", ".cache/spotipy/token",
                  ".config/madn.ytdlp/spotify.json", ".local/share/keyrings/login.keyring",
                  ".mozilla/firefox/profile/cookies.sqlite", ".config/chromium/Default/Cookies",
                  "Downloads/credentials.json", "Downloads/.spotify.csv", "Downloads/cookies.txt"]
        for name in decoys:
            path = home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"client_id = {secret}\nclient_secret = {secret}\ntoken = {secret}\n")
        (home / ".config" / "user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/Downloads"\n')
        self.put("download.csv")
        lists, out = self.root / "lists", self.root / "out"
        out.mkdir()
        self.file("extra.csv", HEADER + row("Gamma", 3))
        self.file("list.json", json.dumps({"name": "Mine", "tracks": [{"title": "Alpha", "id": ident(1)},
                                                                      {"title": "Beta", "id": ident(2)}]}))
        (self.root / "tool").mkdir()  # Python lists the folder a script is started from
        driver = self.root / "tool" / "driver.py"
        driver.write_text(DRIVER)
        env = {**self.env, "PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C.UTF-8",
               "SPOTIFY_CLIENT_ID": secret, "SPOTIFY_CLIENT_SECRET": secret, "SPOTIFY_ACCESS_TOKEN": secret,
               "SPOTIFY_REFRESH_TOKEN": secret, "SPOTIPY_CLIENT_ID": secret, "SPOTIPY_CLIENT_SECRET": secret,
               "SPOTIPY_REDIRECT_URI": "http://127.0.0.1:9/" + secret,
               "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9"}
        result = subprocess.run([sys.executable, str(driver), str(self.root), str(lists), str(out), str(ROOT)],
                                capture_output=True, env=env, timeout=60)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        report = json.loads(result.stdout)
        self.assertEqual(report["network"], [])   # no socket, no resolver, no child process, no browser
        self.assertEqual(report["loaded"], [])    # no network client and no credential helper was even imported
        outcome = [(action, code, event["event"]) for action, code, event in report["results"]]
        self.assertEqual(outcome, [
            ("exports", 0, "done"), ("import", 0, "done"), ("import", 0, "done"), ("import", 0, "done"),
            ("status", 0, "done"), ("show", 0, "done"), ("show", 0, "done"), ("select", 0, "done"),
            ("select", 0, "done"), ("export", 0, "done"), ("export", 0, "done"), ("export", 0, "done"),
            ("import", 1, "error"), ("import", 1, "error"), ("match", 1, "error")])
        self.assertEqual([item["name"] for item in report["results"][0][2]["exports"]], ["extra.csv", "download.csv"])
        self.assertEqual(report["results"][-2][2]["error"], transfer.LINK_SOURCE)
        self.assertIn("Network access is not enabled", report["results"][-1][2]["error"])
        # Every file or folder that was opened by name is one this feature owns or was pointed at.
        allowed = (str(self.root / "state"), str(self.folder), str(lists), str(out), str(self.root / "tool"),
                   str(home / ".config" / "user-dirs.dirs"))
        inside = [name for name in report["files"] if name.startswith(str(self.root))]
        self.assertTrue(inside)
        for name in inside:
            self.assertTrue(name.startswith(allowed), name)
        touched = {os.path.basename(name) for name in report["files"]}
        self.assertEqual(touched & {os.path.basename(name) for name in decoys}, set())
        self.assertFalse({"spotify", "spotifyd", "ncspot", ".mozilla", "chromium", "keyrings"} & touched)
        # And nothing of it, nor of the request or the environment, was written anywhere or sent back.
        written = b"".join(path.read_bytes() for folder in (self.root / "state", out)
                           for path in folder.rglob("*") if path.is_file())
        for word in (secret, "TOKEN-IN-REQUEST", "127.0.0.1"):
            self.assertNotIn(word.encode(), written + result.stdout)
        self.assertIn(b"Alpha", written)

    def test_no_request_field_can_turn_a_listing_or_an_import_towards_the_network(self):
        path = self.file("list.csv", HEADER + row("Alpha"))
        self.put("list.csv")
        extras = {"network": True, "url": "https://api.spotify.com/v1/me", "token": "t", "credentials": {"a": "b"},
                  "client_id": "x", "client_secret": "y", "cookies": "z", "proxy": "http://127.0.0.1:9",
                  "source_url": "https://open.spotify.com/playlist/" + "P" * 22, "match": True, "retry": True}
        blocked = AssertionError("network")
        with mock.patch("socket.socket", side_effect=blocked), mock.patch("socket.getaddrinfo", side_effect=blocked), \
                mock.patch("socket.create_connection", side_effect=blocked), \
                mock.patch("subprocess.Popen", side_effect=blocked), mock.patch("os.system", side_effect=blocked):
            listed = self.done(action="exports", folders=[str(path.parent)], **extras)
            self.assertEqual(sorted(listed), ["event", "exports", "folder", "folders"])
            done = self.done(action="import", own=True, source={"kind": "file", "value": str(path), **extras}, **extras)
            self.assertEqual(sorted(done), ["added", "count", "event", "kept", "name", "session"])
            shown = self.done(action="show", session=done["session"], **extras)
            self.assertEqual(shown["rows"], [{"index": 0, "track": {"title": "Alpha", "artists": ["Ann"],
                                                                    "duration_ms": 200000, "spotify_id": ident(1)},
                                              "match": None}])
            for kind in ("url", "uri", "link", "spotify", "api", "playlist", "http", "", None, 5, ["file"]):
                with self.subTest(kind=kind):
                    events, code = self.call(action="import", own=True, network=True,
                                             source={"kind": kind, "value": "spotify:playlist:" + "P" * 22})
                    self.assertEqual((code, events[-1]["event"]), (1, "error"))
        stored = (self.state / f"{done['session']}.json").read_text()
        self.assertEqual(json.loads(stored)["source"], {"kind": "file", "value": str(path)})
        for word in ("api.spotify.com", "127.0.0.1", "client_secret", "cookies"):
            self.assertNotIn(word, stored)


if __name__ == "__main__":
    unittest.main()
