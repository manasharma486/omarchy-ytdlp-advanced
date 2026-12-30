"""Edge cases of the playlist export listing and of the CSV/JSON readers behind it.

Everything runs offline in a temporary HOME: hostile, damaged, half-written and oddly
encoded files in Downloads-like folders, and the bounds the listing promises.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import spotify  # noqa: E402
import transfer  # noqa: E402

HEADER = "Track Name,Artist Name(s),Duration (ms),Track URI\n"


def ident(number):
    return "Zx%020d" % number


def row(title, number=1, artist="Ann", length=200000):
    return f"{title},{artist},{length},spotify:track:{ident(number)}\n"


def no_search(query):
    raise AssertionError(f"search started for {query!r}")


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "home" / "Downloads"
        self.folder.mkdir(parents=True)
        self.env = {"HOME": str(self.root / "home"), "XDG_STATE_HOME": str(self.root / "state")}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("XDG_CONFIG_HOME", "XDG_DOWNLOAD_DIR"):
            os.environ.pop(name, None)
        hook = mock.patch.object(transfer, "SEARCH", no_search)
        hook.start()
        self.addCleanup(hook.stop)
        self.state = self.root / "state" / "madn.ytdlp" / "transfer"
        self.clock = 1_700_000_000

    def put(self, name, body=None, age=0, folder=None):
        path = (folder or self.folder) / name
        data = HEADER + row("Alpha", 1) + row("Beta", 2) if body is None else body
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        os.utime(path, (self.clock - age, self.clock - age))
        return path

    def call(self, **request):
        events = []
        code = transfer.run(request, events.append)
        return events, code

    def done(self, **request):
        events, code = self.call(**request)
        self.assertEqual((events[-1]["event"], code, len(events)), ("done", 0, 1), events[-1])
        return events[-1]

    def error(self, **request):
        events, code = self.call(**request)
        self.assertEqual((events[-1]["event"], code, len(events)), ("error", 1, 1), events)
        return events[-1]["error"]

    def listing(self, **request):
        return {item["name"]: item["tracks"] for item in self.done(action="exports", **request)["exports"]}

    def cli(self, request, **env):
        base = {**self.env, "PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1", **env}
        payload = request if isinstance(request, bytes) else json.dumps(request).encode()
        return subprocess.run([sys.executable, str(ROOT / "transfer.py")], input=payload, capture_output=True,
                              env=base, timeout=30)


class ListingContent(Case):
    def test_listed_count_is_the_count_an_import_reads(self):
        uri = f"spotify:track:{ident(1)}"
        bodies = {
            "bom-crlf.csv": "\ufeff" + (HEADER + row("Alpha") + row("Beta", 2)).replace("\n", "\r\n"),
            "classic-mac.csv": (HEADER + row("Alpha") + row("Beta", 2)).replace("\n", "\r"),
            "semicolon.csv": f'"Track URI";"Track Name"\n"{uri}";"Alpha, the song"\n"{uri}";"Beta"\n',
            "tab.csv": f"title\tid\nAlpha, live\t{ident(1)}\nBeta\t{ident(2)}\n",
            "repeats.csv": HEADER + row("Alpha") * 3 + row("ALPHA"),
            "quoted-breaks.csv": HEADER + f'"Two\nlines",Ann,1,{uri}\n"Three\r\n\r\nlines",Bob,2,{uri}\n',
            "blank-titles.csv": HEADER + row("Alpha") + row("") + row("   ") + row("\t") + "\n\n" + row("Beta", 2),
            "no-final-newline.csv": HEADER + row("Alpha") + "Beta,Bob,1," + uri,
            "short-rows.csv": HEADER + row("Alpha") + "Beta\nGamma,Cy\n",
            "long-rows.csv": HEADER + row("Alpha").rstrip("\n") + ",x" * 400 + "\n",
            "some-without-id.csv": HEADER + row("Alpha") + "Local,Me,1,\nOdd,Me,1,spotify:local:x\n",
        }
        expected = {"bom-crlf.csv": 2, "classic-mac.csv": 2, "semicolon.csv": 2, "tab.csv": 2, "repeats.csv": 4,
                    "quoted-breaks.csv": 2, "blank-titles.csv": 2, "no-final-newline.csv": 2, "short-rows.csv": 3,
                    "long-rows.csv": 1, "some-without-id.csv": 3}
        for name, body in bodies.items():
            path = self.put(name, body)
            with self.subTest(name=name):
                with mock.patch.object(transfer, "EXPORT_LIMIT", 1), mock.patch.object(
                        transfer, "recent_csv", lambda *_, name=name: iter([(1, name)])):
                    self.assertEqual(self.listing(), {name: expected[name]})
                read = spotify.read_file(path)
                self.assertEqual(read["total"], expected[name])
                for track in read["tracks"]:  # a title is one clean line, however the cell was written
                    self.assertNotRegex(track["title"], r"[\r\n\t]|^ | $|  ")

    def test_classic_mac_line_ends_do_not_change_the_delimiter(self):
        # Without "\n" the whole file used to count as the header line: enough commas in the
        # titles then beat the semicolons and the header was read as one unknown column.
        uri = f"spotify:track:{ident(3)}"
        body = "Track Name;Artist Name(s);Track URI\r" + "".join(
            f"One, two, three, four {index};Ann, Bob;{uri}\r" for index in range(30))
        self.assertEqual(spotify.delimiter(body), ";")
        tracks = spotify.read_csv(body)[1]
        self.assertEqual(len(tracks), 30)
        self.assertEqual(tracks[0], {"title": "One, two, three, four 0", "artists": ["Ann", "Bob"],
                                     "duration_ms": 0, "spotify_id": ident(3)})
        self.put("mac.csv", body)
        self.assertEqual(self.listing(), {"mac.csv": 30})
        self.assertEqual(spotify.delimiter("a;b;c\r\n1,2,3,4,5,6\r\n"), ";")
        self.assertEqual(spotify.delimiter("a\tb\n1,2,3;4;5;6\n"), "\t")

    def test_delimiter_is_chosen_from_the_header_line_only(self):
        for text, expected in (("", ","), ("title", ","), ("title\n1;2;3;4", ","), ("a;b,c;d", ";"),
                               ("a,b;c", ","), ("a\tb,c\td", "\t"), ("a,b\tc", ","), ("a|b|c|d", ",")):
            with self.subTest(text=text):
                self.assertEqual(spotify.delimiter(text), expected)
        # Body cells full of the other separators never re-split a row.
        text = "Track Name\tArtist Name(s)\tTrack URI\n" + f"a,b;c,d;e\tAnn;Bob\tspotify:track:{ident(1)}\n" * 3
        self.assertEqual(spotify.csv_fields(text), {"title", "artists", "spotify_id"})
        self.assertEqual(spotify.read_csv(text)[1][0], {"title": "a,b;c,d;e", "artists": ["Ann", "Bob"],
                                                        "duration_ms": 0, "spotify_id": ident(1)})
        # The listing recognises a header exactly when the importer finds its title column.
        for header, fields in (('"Track URI";"Track Name";"Artist Name(s)"', {"spotify_id", "title", "artists"}),
                               ("TRACK_NAME, track-uri ,x", {"title", "spotify_id"}), ("Song\tID", {"title", "spotify_id"}),
                               ("\ufeffname,id", {"title", "spotify_id"}), ("Track Name,Artist Name(s)", {"title", "artists"}),
                               ("Album Name,Artist Name(s),Track URI", {"artists", "spotify_id"}),
                               ("Track Name;Track URI,x", set()), ("Track Name;Track URI;x,y", {"title", "spotify_id"}),
                               ("a,b", set()), ("", set())):
            with self.subTest(header=header):
                self.assertEqual(spotify.csv_fields(header + "\nAlpha;Beta,Gamma\tDelta"), fields)
                if "title" in fields:
                    self.assertEqual(len(spotify.read_csv(header + "\nAlpha,Alpha;Alpha\tAlpha")[1]), 1)
                else:
                    with self.assertRaisesRegex(ValueError, "title column"):
                        spotify.read_csv(header + "\nAlpha")

    def test_lookalike_columns_of_a_full_exportify_header_are_not_mistaken(self):
        header = ('"Track URI","Track Name","Album Name","Artist Name(s)","Album Artist Name(s)","Release Date",'
                  '"Duration (ms)","Popularity","Explicit","Added By","Added At","Genres","Record Label",'
                  '"Danceability","Energy","Key","Loudness","Mode","Tempo","Time Signature","Playlist Name"')
        cells = [cell.strip('"') for cell in header.split('","')]
        index = spotify.columns(cells)
        self.assertEqual({field: cells[at].strip('"') for field, at in index.items()},
                         {"title": "Track Name", "artists": "Artist Name(s)", "duration_ms": "Duration (ms)",
                          "spotify_id": "Track URI"})
        line = (f'"spotify:track:{ident(5)}","Real Title","Album Title","Ann;Bob","Album Artist","2020-01-01",'
                '"185000","50","false","user","2024-01-01T00:00:00Z","pop","Label","0.5","0.5","1","-5","1",'
                '"120","4","My List"\n')
        self.assertEqual(spotify.read_csv(header + "\n" + line)[1],
                         [{"title": "Real Title", "artists": ["Ann", "Bob"], "duration_ms": 185000,
                           "spotify_id": ident(5)}])
        # The named columns win over the generic ones wherever they stand; a repeated name means the first.
        self.assertEqual(spotify.columns(["Name", "ID", "Track Name", "Track URI", "Track Name"]),
                         {"title": 2, "spotify_id": 3})
        # Both a millisecond and a clock column: milliseconds count unless that cell is empty or unusable.
        text = "title,duration,Duration (ms)\nA,3:00,1000\nB,3:00,\nC,3:00,soon\nD,,\n"
        self.assertEqual([track["duration_ms"] for track in spotify.read_csv(text)[1]], [1000, 180000, 0, 0])

    def test_duration_cells_never_carry_impossible_values(self):
        day = spotify.MAX_DURATION
        for cell, expected in (("215000", 215000), (" 215000 ", 215000), ("215000.9", 215000), ("1e3", 1000),
                               (str(day), day), (str(day + 1), 0), ("0", 0), ("-1", 0), ("nan", 0), ("inf", 0),
                               ("-inf", 0), ("1e400", 0), ("9" * 5000, 0), ("0x10", 0), ("12:34", 0), ("ms", 0),
                               ("=1+1", 0), ("١٢٣٤٥", 12345)):
            with self.subTest(cell=cell[:12]):
                tracks = spotify.read_csv(f"title,Duration (ms)\nA,{cell}\n")[1]
                self.assertEqual(tracks[0]["duration_ms"], expected)
                self.assertIs(type(tracks[0]["duration_ms"]), int)
        for cell, expected in (("3:05", 185000), ("1:00:00", 3600000), ("24:00:00", day), ("24:00:01", 0),
                               ("90", 90000), ("9999", 9999000), ("10000", 10000), (":30", 0), ("1::2", 0),
                               ("1:2:3:4", 0), ("nan:1", 0), ("1e308:1e308", 0), ("-1:30", 0), ("3,05", 0)):
            with self.subTest(clock=cell):
                self.assertEqual(spotify.parse_duration(cell), expected)

    def test_id_columns_that_name_no_track_do_not_make_a_playlist(self):
        track = ident(9)
        hostile = (f"spotify:playlist:{track}", f"spotify:album:{track}", f"https://open.spotify.com/album/{track}",
                   f"http://open.spotify.com/track/{track}", f"https://open.spotify.com.evil.example/track/{track}",
                   f"https://open.spotify.com@evil.example/track/{track}", f"https://evil.example/track/{track}",
                   f"//open.spotify.com/track/{track}", f"javascript:alert('{track}')", f"file:///track/{track}",
                   f"https://open.spotify.com/track/{track}/../../playlist/{track}", f"../../track/{track}",
                   f"spotify:track:{track}x", f"spotify:track:{track[:-1]}-", f"spotify:track:{track}\x00",
                   "é" * 22, "１" * 22)
        for value in hostile:
            with self.subTest(value=value):
                self.assertEqual(spotify.spotify_id(value), "")
        self.put("lookalike.csv", "Track Name;Track URI\n" + "".join(f"Song;{value}\n" for value in hostile
                                                                      if "\x00" not in value))
        self.put("real.csv", f'Track Name;Track URI\nSong;" https://open.spotify.com/track/{track}?si=1&x=../.. "\n')
        self.assertEqual(self.listing(), {"real.csv": 1})
        self.assertEqual(spotify.read_file(self.folder / "lookalike.csv")["tracks"][0]["spotify_id"], "")

    def test_json_content_and_other_tables_are_not_listed(self):
        tracks = json.dumps([{"title": "Alpha", "id": ident(1)}])
        self.put("json-inside.csv", tracks)
        self.put("object-inside.csv", json.dumps({"name": "X", "tracks": [{"title": "Alpha", "id": ident(1)}]}))
        self.put("html.csv", "<html><body>Track Name,Track URI</body></html>\n" + row("Alpha"))
        self.put("pipes.csv", f"Track Name|Track URI\nAlpha|spotify:track:{ident(1)}\n")
        self.put("blank-first-line.csv", "\n" + HEADER + row("Alpha"))
        self.put("excel-hint.csv", "sep=,\n" + HEADER + row("Alpha"))
        self.put("utf16.csv", (HEADER + row("Alpha")).encode("utf-16"))
        self.put("utf16-be.csv", (HEADER + row("Alpha")).encode("utf-16-be"))
        self.put("gzip.csv", b"\x1f\x8b\x08\x00" + bytes(reversed(range(256))) * 8)
        self.put("good.csv")
        self.assertEqual(self.listing(), {"good.csv": 2})
        # The suffix decides how an import reads the file, so JSON under a .csv name is not a playlist either.
        self.assertIn("title column", self.error(action="import", own=True,
                                                 source={"kind": "file", "value": str(self.folder / "json-inside.csv")}))
        self.assertFalse(list(self.state.glob("*.json")))


class ListingBounds(Case):
    def test_exactly_the_file_size_limit_is_listed_and_one_byte_more_is_not(self):
        limit = spotify.MAX_FILE
        pad = "x" * 700
        body = (HEADER.rstrip("\n") + ",Album Name\n"
                + "".join(f"Song {index},Ann,1000,spotify:track:{ident(index)},{pad}\n" for index in range(9990)))
        self.assertLess(len(body), limit)
        last = f"Last,Ann,1000,spotify:track:{ident(1)},"
        room = limit - len(body) - len(last) - 1
        body += last + (("y" * 999 + ",") * (room // 1000 + 1))[:room] + "\n"  # cells well under csv's field limit
        edge = self.put("edge.csv", body, age=5)
        self.assertEqual(edge.stat().st_size, limit)
        self.assertEqual(self.listing(), {"edge.csv": 9991})
        self.assertEqual(spotify.read_file(edge)["total"], 9991)
        over = self.put("over.csv", body + "\n")
        self.assertEqual(over.stat().st_size, limit + 1)
        with mock.patch.object(transfer, "read_export", wraps=transfer.read_export) as read:
            self.assertEqual(self.listing(), {"edge.csv": 9991})
        self.assertEqual([call.args[1] for call in read.call_args_list], ["edge.csv"])  # never opened
        with self.assertRaisesRegex(ValueError, "up to 8 MiB"):
            spotify.read_file(over)

    def test_track_limit_applies_to_the_listing_as_to_an_import(self):
        rows = [f"Song {index},Ann,1000,spotify:track:{ident(index)}\n" for index in range(spotify.MAX_TRACKS + 1)]
        full = self.put("full.csv", HEADER + "".join(rows[:-1]), age=5)
        more = self.put("more.csv", HEADER + "".join(rows))
        self.assertEqual(self.listing(), {"full.csv": spotify.MAX_TRACKS})
        read = spotify.read_file(full)
        self.assertEqual((read["total"], read["tracks"][-1]["title"]), (spotify.MAX_TRACKS, "Song 9999"))
        with self.assertRaisesRegex(ValueError, "more than 10000 tracks"):
            spotify.read_file(more)
        # Rows without a title do not count towards the limit.
        self.put("padded.csv", HEADER + "".join(rows[:-1]) + ",Nobody,1,\n" * 500)
        self.assertEqual(self.listing()["padded.csv"], spotify.MAX_TRACKS)

    def test_header_has_to_fit_in_the_prefix_and_a_split_character_is_harmless(self):
        prefix = transfer.EXPORT_PREFIX
        # The two columns are named only after the prefix: an import reads them, the listing does not look that far.
        wide = ",".join(f"extra{index:070d}" for index in range(900)) + ",Track Name,Track URI\n"
        self.assertGreater(len(wide), prefix)
        self.assertLess(900, spotify.MAX_COLUMNS)
        self.put("wide-header.csv", wide + "," * 900 + f"Alpha,spotify:track:{ident(1)}\n")
        self.assertEqual(spotify.read_file(self.folder / "wide-header.csv")["tracks"][0]["spotify_id"], ident(1))
        # A three-byte character straddles the end of the prefix: recognising the header must not
        # depend on decoding that cut, and the full text is still decoded strictly.
        head = HEADER + "Alpha,Ann,1,spotify:track:" + ident(1) + "\n"
        filler = "Filler,Ann,1,\n"
        body = head + filler * ((prefix - len(head)) // len(filler))
        body += "T" * (prefix - len(body.encode()) - 1) + "€uro,Ann,1,\n"
        self.assertEqual(body.encode()[prefix - 1:prefix + 2], "€".encode())
        self.put("split.csv", body)
        listed = self.listing()
        self.assertEqual(sorted(listed), ["split.csv"])
        self.assertEqual(listed["split.csv"], spotify.read_file(self.folder / "split.csv")["total"])
        # Damage beyond the prefix is found by the full read: the file is left out, never half counted.
        raw = bytearray(body.encode())
        raw[prefix + 5000:prefix + 5000] = b"\xff\xfe"
        self.put("late-damage.csv", bytes(raw))
        self.assertNotIn("late-damage.csv", self.listing())
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            spotify.read_file(self.folder / "late-damage.csv")

    def test_file_cut_in_the_middle_of_a_write_is_listed_only_when_it_decodes(self):
        whole = (HEADER + row("Alpha") + "Ünïcödé €,Ann,1,spotify:track:" + ident(2) + "\n").encode()
        counts = {}
        for cut in range(len(HEADER), len(whole) + 1):
            self.put("partial.csv", whole[:cut])
            counts[cut] = self.listing().get("partial.csv")
            try:
                read = spotify.read_file(self.folder / "partial.csv")["total"]
            except ValueError:
                read = None
            listed = counts[cut]
            if listed is not None:  # whatever is listed can be imported, with the same number of tracks
                self.assertEqual(read, listed, cut)
        self.assertIsNone(counts[len(HEADER)])           # header only
        self.assertEqual(counts[len(whole)], 2)
        self.assertEqual(counts[len(HEADER) + len(row("Alpha"))], 1)
        self.assertIn(None, list(counts.values())[5:])   # a cut inside a multi-byte character
        self.assertLessEqual(set(counts.values()), {None, 1, 2})

    def test_file_replaced_after_the_folder_was_read(self):
        outside = self.root / "elsewhere"
        outside.mkdir()
        secret = self.put("secret.csv", folder=outside)
        for name in ("link.csv", "pipe.csv", "gone.csv", "folder.csv", "emptied.csv", "other.csv", "stays.csv"):
            self.put(name)
        scan = transfer.recent_csv

        def swapping(folder, since, cancelled):
            found = list(scan(folder, since, cancelled))
            for name in ("link.csv", "pipe.csv", "gone.csv", "folder.csv"):
                (self.folder / name).unlink()
            (self.folder / "link.csv").symlink_to(secret)
            os.mkfifo(self.folder / "pipe.csv")   # opening it must not wait for a writer
            (self.folder / "folder.csv").mkdir()
            (self.folder / "emptied.csv").write_bytes(b"")
            (self.folder / "other.csv").write_text("a,b\n1,2\n")
            yield from found

        with mock.patch.object(transfer, "recent_csv", swapping):
            result = self.done(action="exports")
        self.assertEqual([item["name"] for item in result["exports"]], ["stays.csv"])
        self.assertNotIn("elsewhere", json.dumps(result))

    def test_folders_that_cannot_be_read(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any folder")
        locked = self.root / "locked"
        locked.mkdir()
        self.put("hidden.csv", folder=locked)
        listable = self.root / "listable"
        listable.mkdir()
        self.put("named.csv", folder=listable)
        self.put("good.csv")
        locked.chmod(0)
        listable.chmod(0o400)  # names can be listed, but no file in it can be opened or examined
        self.addCleanup(locked.chmod, 0o700)
        self.addCleanup(listable.chmod, 0o700)
        result = self.done(action="exports", folders=[str(locked), str(listable)])
        self.assertEqual(result["folders"], [str(self.folder), str(locked), str(listable)])
        self.assertEqual([item["name"] for item in result["exports"]], ["good.csv"])
        # The download folder itself: a file in its place, a link to a folder, a link to nowhere.
        target = self.root / "real-downloads"
        target.mkdir()
        self.put("via-link.csv", folder=target)
        for make, expected in ((lambda path: path.write_text(HEADER + row("Alpha")), []),
                               (lambda path: path.symlink_to(target, target_is_directory=True), ["via-link.csv"]),
                               (lambda path: path.symlink_to(self.root / "nowhere"), [])):
            place = self.root / "home" / "dl"
            if place.is_symlink() or place.exists():
                place.unlink()
            make(place)
            with self.subTest(expected=expected), mock.patch.dict(os.environ, {"XDG_DOWNLOAD_DIR": str(place)}):
                result = self.done(action="exports")
                self.assertEqual([item["name"] for item in result["exports"]], expected)
                for item in result["exports"]:  # the path handed out is the real one, importable as it is
                    self.assertEqual(item["path"], str(target / item["name"]))
                    self.assertEqual(spotify.read_file(item["path"])["total"], 2)

    def test_hostile_user_dirs_file_never_runs_or_breaks_anything(self):
        self.put("default.csv")
        config = self.root / "home" / ".config"
        config.mkdir()
        target = config / "user-dirs.dirs"
        marker = self.root / "marker"
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.put("elsewhere.csv", folder=elsewhere)
        late = b"#" * transfer.EXPORT_PREFIX + f'\nXDG_DOWNLOAD_DIR="{elsewhere}"\n'.encode()
        for content in (f'XDG_DOWNLOAD_DIR="$(touch {marker})"\n'.encode(), f'XDG_DOWNLOAD_DIR="`touch {marker}`"\n'.encode(),
                        f'XDG_DOWNLOAD_DIR="$HOME"; touch {marker}\n'.encode(), b'XDG_DOWNLOAD_DIR="$HOMEDIR/x"\n',
                        b'XDG_DOWNLOAD_DIR="${HOME}/x"\n', b'XDG_DOWNLOAD_DIR=""\n', b'XDG_DOWNLOAD_DIR="\n',
                        b'XDG_DOWNLOAD_DIR="/x\x00y"\n', b"\xff\xfe\x00garbage\x00" * 500, bytes(range(256)) * 300,
                        b"XDG_DOWNLOAD_DIR=" + b'"' * 70000, late):
            target.write_bytes(content)
            with self.subTest(content=content[:40]):
                result = self.done(action="exports")
                self.assertEqual((result["folder"], [item["name"] for item in result["exports"]]),
                                 (str(self.folder), ["default.csv"]))
        self.assertFalse(marker.exists())
        # The last assignment wins, and ".." in the setting is resolved before anything is listed.
        target.write_text(f'XDG_DOWNLOAD_DIR="/nonexistent"\nXDG_DOWNLOAD_DIR="$HOME/Downloads/../../elsewhere"\n')
        result = self.done(action="exports")
        self.assertEqual((result["folder"], result["folders"], [item["path"] for item in result["exports"]]),
                         (str(elsewhere), [str(elsewhere)], [str(elsewhere / "elsewhere.csv")]))
        # The settings file being a folder, a link loop or unreadable is the same as having none.
        target.unlink()
        for make in (target.mkdir, lambda: target.symlink_to(target)):
            make()
            self.assertEqual(self.listing(), {"default.csv": 2})
            target.rmdir() if target.is_dir() and not target.is_symlink() else target.unlink()

    def test_since_rejects_values_that_are_not_a_time(self):
        self.put("list.csv")
        for bad in (float("nan"), float("-inf"), -0.001, 10**12, 10**400, "0", {}, [], False):
            with self.subTest(since=bad):
                self.assertIn("since", self.error(action="exports", since=bad))
        result = self.cli(b'{"action": "exports", "since": NaN}')
        self.assertEqual((result.returncode, result.stderr), (1, b""))
        self.assertIn("since", json.loads(result.stdout)["error"])
        # A time in the future lists nothing; a file dated in the future is still listed, with a whole second.
        os.utime(self.folder / "list.csv", (self.clock + 0.75, self.clock + 0.75))
        self.assertEqual(self.done(action="exports", since=self.clock + 0.5)["exports"][0]["modified"], self.clock)
        self.assertEqual(self.listing(since=self.clock + 1), {})
        self.assertEqual(self.listing(since=10**12 - 1), {})


class ListingNames(Case):
    def test_names_that_cannot_be_shown_safely_are_skipped(self):
        good = ["Ünï cödé – ✓.csv", "日本語 🎵.csv", "it's \"quoted\" & <b>bold<b>.csv", "$(touch x);`id`.csv",
                "-rf.csv", "~.csv", "%s%n.csv", "a.csv.csv", "x" * 251 + ".csv", "UPPER.CSV", "Mixed.cSv"]
        for index, name in enumerate(good):
            self.put(name, age=index)
        for name in ("rtl\u202eoverride.csv", "zero\u200bwidth.csv", "del\x7f.csv", "tab\t.csv", "esc\x1b[31m.csv",
                     "c1\x85.csv", "bom\ufeff.csv", "private\ue000.csv", "line\u2028sep.csv"):
            self.put(name)
        try:
            (Path(os.fsdecode(os.fsencode(self.folder) + b"/latin-\xe9.csv"))).write_text(HEADER + row("Alpha"))
            (Path(os.fsdecode(os.fsencode(self.folder) + b"/\xff\xfe.csv"))).write_text(HEADER + row("Alpha"))
        except OSError:
            pass  # a filesystem that takes only UTF-8 names
        with mock.patch.object(transfer, "EXPORT_LIMIT", 50):
            result = self.done(action="exports")
        self.assertEqual([item["name"] for item in result["exports"]], good)
        line = json.dumps(result, ensure_ascii=False)
        line.encode("utf-8")  # nothing that cannot leave as UTF-8
        self.assertTrue(line.isprintable())
        for item in result["exports"]:
            self.assertEqual(item["path"], str(self.folder / item["name"]))
            self.assertEqual(spotify.read_file(item["path"])["total"], 2)
        self.assertEqual(sorted(path.name for path in self.root.iterdir()), ["home"])  # no name was ever run

    def test_folder_with_a_name_that_is_not_utf8(self):
        odd = os.fsdecode(os.fsencode(self.root) + b"/dl-\xff\xfe")
        try:
            os.mkdir(odd)
            Path(odd, "list.csv").write_text(HEADER + row("Alpha"))
        except OSError:
            self.skipTest("filesystem takes only UTF-8 names")
        self.put("good.csv")
        # Named in a request: refused with a plain message, before anything is listed.
        self.assertIn("absolute path", self.error(action="exports", folders=[odd]))
        for locale in ({"LC_ALL": "C.UTF-8"}, {"LC_ALL": "C"}, {"LC_ALL": "POSIX", "PYTHONIOENCODING": "utf-8"}):
            with self.subTest(locale=locale):
                result = self.cli({"action": "exports", "folders": [odd]}, **locale)
                self.assertEqual((result.returncode, result.stderr), (1, b""))
                self.assertIn("absolute path", json.loads(result.stdout.decode("utf-8"))["error"])
                # As the desktop's download folder: one valid UTF-8 line, no traceback, no raw bytes;
                # its files are left out because their paths could not be handed back intact.
                result = self.cli({"action": "exports", "folders": [str(self.folder)]}, XDG_DOWNLOAD_DIR=odd, **locale)
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                lines = result.stdout.decode("utf-8").splitlines()
                self.assertEqual(len(lines), 1)
                self.assertTrue(lines[0].isascii() or lines[0].isprintable())
                done = json.loads(lines[0])
                self.assertEqual([item["name"] for item in done["exports"]], ["good.csv"])
                self.assertEqual(os.fsencode(done["folders"][0]), os.fsencode(odd))  # the escape round-trips
                self.assertEqual(done["folders"][1], str(self.folder))


class ReadingCost(Case):
    """Files inside the size limit whose shape alone makes them costly. The panel asks for the
    listing every two seconds, so the work per file is bounded by rows, columns and tracks."""

    def test_rows_without_a_title_are_limited_like_tracks(self):
        limit = spotify.MAX_ROWS
        head = HEADER + row("Alpha")
        self.put("edge.csv", head + "\n" * (limit - 1), age=5)  # the track and the blank rows: exactly the limit
        self.assertEqual(self.listing(), {"edge.csv": 1})
        self.assertEqual(spotify.read_file(self.folder / "edge.csv")["total"], 1)
        over = self.put("over.csv", head + "\n" * limit)
        self.assertEqual(self.listing(), {"edge.csv": 1})
        with self.assertRaisesRegex(ValueError, f"more than {limit} rows"):
            spotify.read_file(over)
        over.unlink()
        # A full playlist with an empty line after every track is still one playlist.
        spaced = "".join(f"Song {index},Ann,1000,spotify:track:{ident(index)}\n\n" for index in range(spotify.MAX_TRACKS))
        self.put("spaced.csv", HEADER + spaced)
        self.assertEqual(self.listing()["spaced.csv"], spotify.MAX_TRACKS)

    def test_file_filled_to_the_size_limit_with_rows_that_are_no_tracks(self):
        head = HEADER + row("Alpha")
        self.put("good.csv", age=5)
        saved = None
        for filler in ("\n", "\r", "\x01,\x01;\x01,1:00,spotify:track:x\n"):
            body = head + filler * ((spotify.MAX_FILE - len(head)) // len(filler))
            path = self.put("filled.csv", body)
            with self.subTest(filler=filler):
                self.assertGreater(path.stat().st_size, spotify.MAX_FILE - 64)
                self.assertEqual(self.listing(), {"good.csv": 2})
                if saved is None:  # an earlier import of the same path stays as it was
                    path.write_text(head)
                    done = self.done(action="import", own=True, source={"kind": "file", "value": str(path)})
                    saved = (self.state / f"{done['session']}.json").read_bytes()
                    self.put("filled.csv", body)
                self.assertIn("rows", self.error(action="import", own=True, source={"kind": "file", "value": str(path)}))
                self.assertEqual([item.read_bytes() for item in self.state.glob("*.json")], [saved])

    def test_only_the_first_columns_of_a_header_are_looked_at(self):
        last = spotify.MAX_COLUMNS
        pad = [f"x{index}" for index in range(last - 2)]
        cells = "," * (last - 2)
        uri = f"spotify:track:{ident(1)}"
        self.put("inside.csv", ",".join(pad + ["Track Name", "Track URI"]) + f"\n{cells}Alpha,{uri}\n")
        self.put("id-outside.csv", ",".join(pad + ["x", "Track Name", "Track URI"]) + f"\n{cells},Alpha,{uri}\n")
        self.put("outside.csv", ",".join(pad + ["x", "y", "Track Name", "Track URI"]) + f"\n{cells},,Alpha,{uri}\n")
        self.assertLess(len(",".join(pad)), transfer.EXPORT_PREFIX - 64)  # all three headers fit in the prefix
        self.assertEqual(self.listing(), {"inside.csv": 1})
        self.assertEqual(spotify.read_file(self.folder / "inside.csv")["tracks"][0]["spotify_id"], ident(1))
        self.assertEqual(spotify.read_file(self.folder / "id-outside.csv")["tracks"],
                         [{"title": "Alpha", "artists": [], "duration_ms": 0, "spotify_id": ""}])
        with self.assertRaisesRegex(ValueError, "title column"):
            spotify.read_file(self.folder / "outside.csv")
        # One header line of millions of empty cells after the two names: still that one playlist.
        head = "Track Name,Track URI"
        self.put("commas.csv", head + "," * (spotify.MAX_FILE - len(head) - 64) + f"\nAlpha,{uri}\n")
        self.assertEqual(self.listing()["commas.csv"], 1)

    def test_work_grows_with_rows_and_tracks_not_with_bytes(self):
        most = 4 * spotify.MAX_ARTISTS  # separated parts of one artist cell that are looked at
        cases = (
            ("Ann;Bob", ["Ann", "Bob"]), ("Ann;;; ;Bob;", ["Ann", "Bob"]), ("Ann, Bob", ["Ann", "Bob"]),
            (";".join(f"A{index}" for index in range(50)), [f"A{index}" for index in range(spotify.MAX_ARTISTS)]),
            ("\x01;" * (most - 1) + "Ann;Bob", ["Ann"]),       # the last part that is still looked at
            (";" * 3000 + "Zed", []), ("\x01;" * 3000, []), ("," * 3000 + "Zed", []), ("a;" * 3000, ["a"] * 20))
        for cell, expected in cases:
            with self.subTest(cell=cell[:20]), mock.patch.object(spotify, "clean", wraps=spotify.clean) as clean:
                tracks = spotify.read_csv("Track Name\tArtist Name(s)\n" + f"Song\t{cell}\n" * 20)[1]
                self.assertEqual([track["artists"] for track in tracks], [expected] * 20)
                self.assertLessEqual(clean.call_count, 20 * (most + 1))
                clean.reset_mock()
                found = spotify.read_json(json.dumps([{"title": "Song", "artists": cell}]))[1]
                self.assertEqual(found[0]["artists"], expected)
                self.assertLessEqual(clean.call_count, most + spotify.MAX_ARTISTS + 2)
        # Rows that are no tracks: one look at the title cell each, and never past the row limit.
        with mock.patch.object(spotify, "clean", wraps=spotify.clean) as clean, mock.patch.object(spotify, "MAX_ROWS", 3000):
            with self.assertRaisesRegex(ValueError, "more than 3000 rows"):
                spotify.read_csv(HEADER + "\x01,\x01;\x01;\x01,1:1:1,x\n" * 9000)
            self.assertLessEqual(clean.call_count, 3000)


class OwnOutput(Case):
    def session(self):
        self.put("mix.csv", age=60)
        done = self.done(action="import", own=True, source={"kind": "file", "value": str(self.folder / "mix.csv")})
        self.done(action="select", session=done["session"], index=0,
                  choice={"link": "https://music.youtube.com/watch?v=aaaaaaaaaa1"})
        return done["session"]

    def test_link_lists_written_into_the_download_folder_are_not_offered_as_exports(self):
        session = self.session()
        for form, name in (("csv", "mix links.csv"), ("json", "mix.json"), ("links", "mix.txt"),
                           ("json", "json-named.csv"), ("links", "links-named.csv"), ("csv", "MIX.CSV")):
            written = self.done(action="export", session=session, format=form, dest=str(self.folder / name))
            self.assertEqual(written["rows"], 1 if form == "links" else 2)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()),
                         ["MIX.CSV", "json-named.csv", "links-named.csv", "mix links.csv", "mix.csv", "mix.json", "mix.txt"])
        self.assertEqual(self.listing(), {"mix.csv": 2})  # only what Spotify's side exported, however often it is polled
        self.assertEqual(self.listing(folders=[str(self.folder)]), {"mix.csv": 2})
        # The written table can be read back as a track list: same titles, artists and lengths, in order.
        read = spotify.read_file(self.folder / "mix links.csv")
        self.assertEqual([(track["title"], track["artists"], track["duration_ms"]) for track in read["tracks"]],
                         [("Alpha", ["Ann"], 200000), ("Beta", ["Ann"], 200000)])

    def test_destination_with_a_name_that_is_not_utf8(self):
        session = self.session()
        out = self.root / "out"
        out.mkdir()
        odd = os.fsdecode(os.fsencode(out) + b"/list-\xff\xfe.csv")
        message = self.error(action="export", session=session, format="csv", dest=odd)
        self.assertEqual(message, "Choose a plain file name")  # not the codec's own words
        self.assertEqual(list(out.iterdir()), [])
        # A folder with such a name is a place like any other; the answer still leaves as one JSON line.
        folder = os.fsdecode(os.fsencode(out) + b"/dir-\xff")
        try:
            os.mkdir(folder)
        except OSError:
            self.skipTest("filesystem takes only UTF-8 names")
        request = {"action": "export", "session": session, "format": "links", "dest": folder + "/list.txt"}
        for locale in ({"LC_ALL": "C.UTF-8"}, {"LC_ALL": "C"}):
            with self.subTest(locale=locale):
                Path(folder, "list.txt").unlink(missing_ok=True)
                result = self.cli(request, **locale)
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                lines = result.stdout.decode("utf-8").splitlines()
                self.assertEqual(len(lines), 1)
                done = json.loads(lines[0])
                self.assertEqual((done["event"], os.fsencode(done["path"])), ("done", os.fsencode(folder) + b"/list.txt"))
                self.assertEqual(Path(folder, "list.txt").read_text(), "https://music.youtube.com/watch?v=aaaaaaaaaa1\n")


if __name__ == "__main__":
    unittest.main()
