import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import spotify

FIXTURES = Path(__file__).parent / "fixtures"
PLAYLIST = "37i9dQZF1DXcBWIGoYBM5M"
KEYS = {"title", "artists", "duration_ms", "spotify_id"}


def ident(number):
    return "Zx%020d" % number


def fixture(name):
    return (FIXTURES / name).read_bytes()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def assertMinimal(self, result):
        for track in result["tracks"]:
            self.assertEqual(set(track), KEYS)
        self.assertEqual(result["total"], len(result["tracks"]))


class Offline(unittest.TestCase):
    """The module reads files only: no network client, no credentials, no environment."""

    def test_no_network_or_credential_code(self):
        source = Path(spotify.__file__).read_text()
        for word in ("urllib.request", "urllib.error", "http.client", "socket", "requests", "subprocess",
                     "api.spotify.com", "accounts.spotify.com", "developer.spotify.com", "SPOTIFY_", "environ",
                     "Authorization", "Bearer", "client_secret", "access_token", "credentials", "base64"):
            self.assertNotIn(word, source)
        for name in ("fetch", "request", "authorize", "exchange", "credentials_from_env", "SetupError", "Cancelled",
                     "API", "TOKEN_URL", "HOSTS"):
            self.assertFalse(hasattr(spotify, name), name)

    def test_import_loads_no_network_module(self):
        import subprocess
        code = ("import sys; sys.path.insert(0, %r); import spotify; "
                "print(sorted(m for m in ('socket', 'ssl', 'http.client', 'urllib.request') if m in sys.modules))"
                % str(Path(spotify.__file__).parent))
        result = subprocess.run([sys.executable, "-S", "-c", code], capture_output=True, text=True, timeout=30)
        self.assertEqual((result.returncode, result.stdout.strip(), result.stderr), (0, "[]", ""))



class Links(unittest.TestCase):
    def test_accepts(self):
        track = ident(7)
        for url, expected in (
            (f"https://open.spotify.com/track/{track}", ("track", track)),
            (f"https://open.spotify.com/playlist/{PLAYLIST}?si=abc123&pt=1", ("playlist", PLAYLIST)),
            (f"https://open.spotify.com/intl-de/track/{track}?si=x", ("track", track)),
            (f"https://open.spotify.com/intl-pt-br/playlist/{PLAYLIST}/", ("playlist", PLAYLIST)),
            (f"  spotify:track:{track}\n", ("track", track)),
            (f"spotify:playlist:{PLAYLIST}", ("playlist", PLAYLIST)),
        ):
            self.assertEqual(spotify.parse_url(url), expected, url)

    def test_rejects(self):
        track = ident(7)
        for url, message in (
            ("", "Enter"), (None, "Enter"), (42, "Enter"),
            (f"http://open.spotify.com/track/{track}", "https"),
            (f"https://spotify.com/track/{track}", "open.spotify.com"),
            (f"https://open.spotify.com.evil.example/track/{track}", "open.spotify.com"),
            (f"https://user:pw@open.spotify.com/track/{track}", "open.spotify.com"),
            (f"https://open.spotify.com@evil.example/track/{track}", "open.spotify.com"),
            (f"https://open.spotify.com:8443/track/{track}", "open.spotify.com"),
            (f"https://open.spotify.com/album/{track}", "track and playlist"),
            (f"https://open.spotify.com/track/{track}/extra", "track and playlist"),
            ("https://open.spotify.com/track/short", "track and playlist"),
            (f"https://open.spotify.com/track/{track[:-1]}!", "track and playlist"),
            (f"https://open.spotify.com/track/{track}\x00", "invalid characters"),
            (f"https://open.spotify.com/track/{track}\r\nHost: x", "invalid characters"),
            (f"spotify:album:{track}", "https"),
            (f"spotify:track:{track}x", "https"),
            (f"file:///track/{track}", "https"),
        ):
            with self.assertRaisesRegex(ValueError, message, msg=repr(url)):
                spotify.parse_url(url)

    def test_ids_from_file_cells(self):
        track = ident(7)
        for value in (track, f"spotify:track:{track}", f"  spotify:track:{track} ",
                      f"https://open.spotify.com/track/{track}?si=abc", f"https://open.spotify.com/intl-de/track/{track}"):
            self.assertEqual(spotify.spotify_id(value), track, value)
        for value in ("", None, 17, "17", track[:-1], f"spotify:playlist:{PLAYLIST}", f"spotify:episode:{track}",
                      f"https://open.spotify.com/playlist/{PLAYLIST}", f"https://example.org/track/{track}"):
            self.assertEqual(spotify.spotify_id(value), "", value)

    def test_link(self):
        self.assertEqual(spotify.link(ident(3)), f"https://open.spotify.com/track/{ident(3)}")
        for bad in ("", None, 5, "short", ident(3) + "x", ident(3)[:-1] + "/", "../" + ident(3)[3:]):
            self.assertEqual(spotify.link(bad), "")


class Files(Base):
    def copy(self, name, target=None):
        path = Path(self.tmp.name) / (target or name)
        path.write_bytes(fixture(name))
        return path

    def test_exportify_csv(self):
        result = spotify.read_file(str(self.copy("spotify_playlist.csv", "My Mix.csv")))
        self.assertEqual((result["kind"], result["name"], result["total"]), ("file", "My Mix", 4))
        self.assertEqual(result["tracks"], [
            {"title": "Paper Lanterns", "artists": ["The Quiet Harbors"], "duration_ms": 201000, "spotify_id": ident(1)},
            {"title": "Glass Orchard, Part Two", "artists": ["Mina Vale", "Otto Reyes"], "duration_ms": 187500, "spotify_id": ident(2)},
            {"title": "Home Demo", "artists": ["Me"], "duration_ms": 12000, "spotify_id": ""},
            {"title": "Paper Lanterns", "artists": ["The Quiet Harbors"], "duration_ms": 201000, "spotify_id": ident(1)},
        ])
        self.assertMinimal(result)
        self.assertNotIn("QZAAA", json.dumps(result))

    def test_csv_header_fields(self):
        exportify = '"Track URI","Track Name","Album Name","Artist Name(s)","Release Date","Duration (ms)"\n"x"'
        self.assertEqual(spotify.csv_fields(exportify), {"spotify_id", "title", "artists", "duration_ms"})
        self.assertEqual(spotify.csv_fields("Song;Artists;Length\r\nKite Song;A, B;3:30"), {"title", "artists", "duration"})
        self.assertEqual(spotify.csv_fields("title\tid\nA\tB"), {"title", "spotify_id"})
        for text in ("", "\n", "a,b,c\n1,2,3", '"Track Name\nTrack URI', "\0\0\0", "Track Name" * 9000):
            with self.subTest(text=text[:20]):
                self.assertFalse({"title", "spotify_id"} <= spotify.csv_fields(text))
        # The header the listing recognises is the header the importer reads.
        self.assertEqual(spotify.read_csv(exportify + ',"T","","A;B","","1000"\n')[1],
                         [{"title": "T", "artists": ["A", "B"], "duration_ms": 1000, "spotify_id": ""}])

    def test_simple_csv_durations(self):
        result = spotify.read_file(self.copy("spotify_simple.csv"))
        self.assertEqual([(t["title"], t["artists"], t["duration_ms"]) for t in result["tracks"]], [
            ("Seven Kites", ["Loomwork"], 240000), ("Glass Orchard", ["Mina Vale", "Otto Reyes"], 187000),
            ("Paper Lanterns", ["The Quiet Harbors"], 201000)])
        self.assertMinimal(result)
        self.assertEqual(spotify.parse_duration("1:02:03"), 3723000)
        for bad in ("", "abc", "-5", "1:-2", "nan", "inf", "1:2:3:4", "9" * 400):
            self.assertEqual(spotify.parse_duration(bad), 0, bad)

    def test_csv_variants(self):
        path = Path(self.tmp.name) / "semi.txt"
        path.write_text("Song;Artists;Length\nKite Song;A, B;3:30\n;Nobody;1:00\n", encoding="utf-8")
        self.assertEqual(spotify.read_file(path)["tracks"],
                         [{"title": "Kite Song", "artists": ["A", "B"], "duration_ms": 210000, "spotify_id": ""}])
        path.write_text("artist,album\nA,B\n")
        with self.assertRaisesRegex(ValueError, "title column"):
            spotify.read_file(path)
        for name, text in (("empty.csv", "title,artist\n"), ("blank.csv", "title,artist\n,Nobody\n"),
                           ("empty.json", "[]"), ("none.json", '{"name": "X", "tracks": [null, {"title": ""}, 3]}')):
            empty = Path(self.tmp.name) / name
            empty.write_text(text)
            with self.assertRaisesRegex(ValueError, f"No tracks found in {name}"):
                spotify.read_file(empty)
        path.write_text("title\n" + "x\n" * 4)
        with patch("spotify.MAX_TRACKS", 3), self.assertRaisesRegex(ValueError, "more than 3"):
            spotify.read_file(path)

    def test_json_shapes(self):
        result = spotify.read_file(self.copy("spotify_playlist.json"))
        self.assertEqual((result["name"], result["total"]), ("Evening Set", 3))
        self.assertEqual(result["tracks"], [
            {"title": "Paper Lanterns", "artists": ["The Quiet Harbors"], "duration_ms": 201000, "spotify_id": ident(1)},
            {"title": "Glass Orchard", "artists": ["Mina Vale", "Otto Reyes"], "duration_ms": 187500, "spotify_id": ident(2)},
            {"title": "Seven Kites", "artists": ["Loomwork"], "duration_ms": 240000, "spotify_id": ident(3)},
        ])
        self.assertMinimal(result)
        for name in ("spotify_api_items1.json", "spotify_api_tracks1.json"):
            raw = spotify.read_file(self.copy(name, "raw.json"))
            self.assertEqual([t["title"] for t in raw["tracks"]], ["Paper Lanterns", "Glass Orchard"])
            self.assertEqual(raw["name"], "Raw")
            self.assertMinimal(raw)
        # A file without a name of its own is called after the file, as a title.
        self.assertEqual(spotify.read_file(self.copy("spotify_api_items1.json", "evening_mix.json"))["name"], "Evening mix")
        path = Path(self.tmp.name) / "list"
        path.write_text('\ufeff [{"title": "Bare"}]', encoding="utf-8")
        self.assertEqual(spotify.read_file(path)["tracks"],
                         [{"title": "Bare", "artists": [], "duration_ms": 0, "spotify_id": ""}])
        for text, message in (('{"tracks": 5}', "list of tracks"), ("{oops", "not valid JSON"), ("[" * 100000, "not valid JSON")):
            path.write_text(text)
            with self.assertRaisesRegex(ValueError, message):
                spotify.read_file(path)

    def test_json_rows_that_are_not_tracks(self):
        for item in (None, 5, "x", [], {"name": ""}, {"title": "Local", "is_local": True}, {"name": "Show", "type": "episode"},
                     {"item": None}, {"track": 7}, {"is_local": True, "track": {"name": "Home Demo"}}):
            self.assertIsNone(spotify.track(item), item)
        self.assertEqual(spotify.track({"track": {"name": "Ctrl\x07 \x1b[31mTitle", "artists": [{"name": "A" * 600}, {"name": None}],
                                                  "duration_ms": "9", "id": "not-an-id", "album": {"name": "Hidden"}}}),
                         {"title": "Ctrl [31mTitle", "artists": ["A" * 512], "duration_ms": 0, "spotify_id": ""})
        self.assertEqual(spotify.track({"title": "Solo", "artist": "A; B", "duration": "1:05", "uri": f"spotify:track:{ident(4)}"}),
                         {"title": "Solo", "artists": ["A", "B"], "duration_ms": 65000, "spotify_id": ident(4)})

    def test_id_is_stable_across_edits(self):
        path = self.copy("spotify_simple.csv")
        first = spotify.read_file(path)["id"]
        path.write_text("title\nChanged\n")
        self.assertEqual(spotify.read_file(path)["id"], first)
        self.assertRegex(first, r"^[0-9a-f]{16}$")
        self.assertNotEqual(spotify.read_file(self.copy("spotify_simple.csv", "other.csv"))["id"], first)

    def test_rejects_unsafe_files(self):
        path = self.copy("spotify_simple.csv")
        link = Path(self.tmp.name) / "link.csv"
        link.symlink_to(path)
        fifo = Path(self.tmp.name) / "fifo.csv"
        os.mkfifo(fifo)
        binary = Path(self.tmp.name) / "binary.csv"
        binary.write_bytes(b"title\n\xff\xfe\n")
        for target, message in ((link, "links are not followed"), (fifo, "regular"), (Path(self.tmp.name), "regular"),
                                (Path(self.tmp.name) / "missing.csv", "readable"), ("relative.csv", "absolute"),
                                (None, "absolute"), (binary, "UTF-8"), (path.as_posix() + "\x00", "readable")):
            with self.assertRaisesRegex(ValueError, message, msg=str(target)):
                spotify.read_file(target)
        with patch("spotify.MAX_FILE", 10), self.assertRaisesRegex(ValueError, "up to 8 MiB"):
            spotify.read_file(path)


if __name__ == "__main__":
    unittest.main()
