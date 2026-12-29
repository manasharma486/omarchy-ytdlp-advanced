import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import spotify

FIXTURES = Path(__file__).parent / "fixtures"
PLAYLIST = "37i9dQZF1DXcBWIGoYBM5M"
URL = f"https://open.spotify.com/playlist/{PLAYLIST}"
TOKEN = {"token": "user-token-abc"}
CLIENT = {"client_id": "client-id-abc", "client_secret": "s3cr3t-value-xyz"}
KEYS = {"title", "artists", "duration_ms", "spotify_id"}
FORBIDDEN = ("album", "isrc", "external", "explicit", "type", "is_local", "images", "name,tracks")


def ident(number):
    return "Zx%020d" % number


def fixture(name):
    return (FIXTURES / name).read_bytes()


def page(rows, total=None, more=False, key="item"):
    items = [{key: row} for row in rows]
    return json.dumps({"total": len(rows) if total is None else total,
                       "next": "https://api.spotify.com/v1/more" if more else None, "items": items}).encode()


def song(number, title="Song", artist="Band"):
    return {"name": f"{title} {number}", "artists": [{"name": artist}], "duration_ms": 1000 * number, "id": ident(number)}


class Fake:
    """Stands in for spotify.request: checks every call and serves scripted responses."""

    def __init__(self, test, handler):
        self.test, self.handler, self.calls = test, handler, []

    def __call__(self, url, headers, data=None):
        parts = urlsplit(url)
        self.test.assertEqual(parts.scheme, "https")
        self.test.assertIn(parts.netloc, {"api.spotify.com", "accounts.spotify.com"})
        query = {key: value[0] for key, value in parse_qs(parts.query).items()}
        if parts.netloc == "api.spotify.com":
            self.test.assertTrue(headers["Authorization"].startswith("Bearer "))
            for word in FORBIDDEN:
                self.test.assertNotIn(word, parts.query)
        self.calls.append((parts.netloc, parts.path, query, headers, data))
        result = self.handler(parts.path, query, len(self.calls))
        return result if len(result) == 3 else (result[0], {}, result[1])

    def paths(self):
        return [(path.rsplit("/", 1)[-1], int(query.get("offset", -1))) for _, path, query, _, _ in self.calls]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"HOME": self.tmp.name, "XDG_STATE_HOME": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        for name in ("SPOTIFY_ACCESS_TOKEN", "SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET"):
            os.environ.pop(name, None)
        self.sleeps = []
        sleep = patch("spotify.time.sleep", side_effect=self.sleeps.append)
        sleep.start()
        self.addCleanup(sleep.stop)
        clock = patch("spotify.time.monotonic", side_effect=lambda: sum(self.sleeps))
        clock.start()
        self.addCleanup(clock.stop)

    def fake(self, handler):
        fake = Fake(self, handler)
        mock = patch("spotify.request", fake)
        mock.start()
        self.addCleanup(mock.stop)
        return fake

    def assertMinimal(self, result):
        for track in result["tracks"]:
            self.assertEqual(set(track), KEYS)
        self.assertEqual(result["total"], len(result["tracks"]))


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

    def test_link(self):
        self.assertEqual(spotify.link(ident(3)), f"https://open.spotify.com/track/{ident(3)}")
        for bad in ("", None, 5, "short", ident(3) + "x", ident(3)[:-1] + "/", "../" + ident(3)[3:]):
            self.assertEqual(spotify.link(bad), "")


class Api(Base):
    def serve(self, route):
        def handler(path, query, number):
            self.assertEqual(path, f"/v1/playlists/{PLAYLIST}/{route}")
            self.assertEqual(query["limit"], "50")
            name = "item" if route == "items" else "track"
            self.assertEqual(query["fields"], f"total,next,items({name}(name,duration_ms,id,artists(name)))")
            return 200, fixture(f"spotify_api_{route}{1 if query['offset'] == '0' else 2}.json")
        return handler

    def check_fixture_playlist(self, result):
        self.assertEqual(result["kind"], "playlist")
        self.assertEqual(result["id"], PLAYLIST)
        self.assertEqual(result["name"], "Spotify playlist")
        self.assertEqual([t["title"] for t in result["tracks"]],
                         ["Paper Lanterns", "Glass Orchard", "Paper Lanterns", "Seven Kites"])
        self.assertEqual(result["tracks"][1], {"title": "Glass Orchard", "artists": ["Mina Vale", "Otto Reyes"],
                                               "duration_ms": 187500, "spotify_id": ident(2)})
        self.assertEqual(result["tracks"][0], result["tracks"][2])
        self.assertMinimal(result)
        self.assertNotIn("Low Tide", json.dumps(result))
        self.assertNotIn("QZAAA", json.dumps(result))

    def test_current_endpoint_pages_by_rows_received(self):
        fake = self.fake(self.serve("items"))
        progress = []
        result = spotify.fetch(URL + "?si=1", TOKEN, progress=lambda *a: progress.append(a))
        self.check_fixture_playlist(result)
        # page 1 holds three raw rows (one null), its `next` points at another host and is never followed
        self.assertEqual(fake.paths(), [("items", 0), ("items", 3)])
        self.assertEqual(progress, [(3, 6), (6, 6)])
        self.assertEqual(fake.calls[0][3]["Authorization"], "Bearer user-token-abc")

    def test_legacy_fallback_once(self):
        legacy = self.serve("tracks")

        def handler(path, query, number):
            return (404, b"{}") if path.endswith("/items") else legacy(path, query, number)
        fake = self.fake(handler)
        self.check_fixture_playlist(spotify.fetch(URL, TOKEN))
        self.assertEqual(fake.paths(), [("items", 0), ("tracks", 0), ("tracks", 3)])

    def test_no_fallback_on_auth_or_missing(self):
        for status, credentials, error, message in (
            (401, TOKEN, spotify.SetupError, "token is invalid or expired"),
            (401, CLIENT, spotify.SetupError, "app credentials"),
            (403, TOKEN, ValueError, "playlist-read-private"),
            (403, CLIENT, ValueError, "only read public playlists"),
        ):
            fake = self.fake(lambda path, query, n, status=status: (200, b'{"access_token":"app-token"}')
                             if path == "/api/token" else (status, b"{}"))
            with self.assertRaisesRegex(error, message):
                spotify.fetch(URL, credentials)
            self.assertEqual([path.rsplit("/", 1)[-1] for _, path, *_ in fake.calls if "playlists" in path], ["items"])
        fake = self.fake(lambda path, query, n: (404, b"{}"))
        with self.assertRaisesRegex(ValueError, "offline CSV/JSON") as caught:
            spotify.fetch(URL, TOKEN)
        self.assertNotIsInstance(caught.exception, spotify.SetupError)
        self.assertEqual(fake.paths(), [("items", 0), ("tracks", 0)])

    def test_short_page_keeps_repeat(self):
        pages = {0: page([song(1), song(2)], total=4, more=True), 2: page([None, song(1)], total=4)}
        fake = self.fake(lambda path, query, n: (200, pages[int(query["offset"])]))
        progress = []
        with patch("spotify.PAGE", 2):
            result = spotify.fetch(URL, TOKEN, progress=lambda *a: progress.append(a))
        self.assertEqual([t["spotify_id"] for t in result["tracks"]], [ident(1), ident(2), ident(1)])
        self.assertEqual(fake.paths(), [("items", 0), ("items", 2)])
        self.assertEqual(progress, [(2, 4), (4, 4)])

    def test_next_outranks_total(self):
        pages = {0: page([song(1), None], total=1, more=True), 2: page([song(2)], total=1)}
        fake = self.fake(lambda path, query, n: (200, pages[int(query["offset"])]))
        progress = []
        result = spotify.fetch(URL, TOKEN, progress=lambda *a: progress.append(a))
        self.assertEqual([t["spotify_id"] for t in result["tracks"]], [ident(1), ident(2)])
        self.assertEqual(fake.paths(), [("items", 0), ("items", 2)])
        self.assertEqual(progress, [(2, 3), (3, 3)])

    def test_incomplete_reads_fail(self):
        first = page([song(1)], total=2)
        for second, message in (
            (page([], total=2), "incomplete playlist; try again"),
            (page([], total=1, more=True), "incomplete playlist; try again"),
            (b'{"total": 2, "next": null}', "unexpected response"),
            (b'{"total": 2, "next": null, "items": {"0": 1}}', "unexpected response"),
        ):
            fake = self.fake(lambda path, query, n, second=second: (200, first if query["offset"] == "0" else second))
            with self.assertRaisesRegex(ValueError, message):
                spotify.fetch(URL, TOKEN)
            self.assertEqual(fake.paths(), [("items", 0), ("items", 1)])
        # page 1 advertises total=4 with one row and `next`; page 2 is empty and omits `total`
        for second in (b'{"items": []}', b'{"items": [], "total": 0, "next": null}'):
            fake = self.fake(lambda path, query, n, second=second:
                             (200, page([song(1)], total=4, more=True) if query["offset"] == "0" else second))
            with self.assertRaisesRegex(ValueError, "incomplete playlist; try again"):
                spotify.fetch(URL, TOKEN)
            self.assertEqual(fake.paths(), [("items", 0), ("items", 1)])
        # `next` on the previous page alone (total already reached) also forbids an empty follow-up
        fake = self.fake(lambda path, query, n:
                         (200, page([song(1)], total=1, more=True) if query["offset"] == "0" else b'{"items": []}'))
        with self.assertRaisesRegex(ValueError, "incomplete playlist; try again"):
            spotify.fetch(URL, TOKEN)
        # a later page that omits `total` does not lower the expected count
        pages = {0: page([song(1)], total=3, more=True), 1: b'{"items": [{"item": %s}]}' % json.dumps(song(2)).encode(),
                 2: page([song(3)], total=3)}
        fake = self.fake(lambda path, query, n: (200, pages[int(query["offset"])]))
        self.assertEqual(spotify.fetch(URL, TOKEN)["total"], 3)
        self.assertEqual(fake.paths(), [("items", 0), ("items", 1), ("items", 2)])
        self.fake(lambda path, query, n: (200, page([], total=3)))
        with self.assertRaisesRegex(ValueError, "incomplete playlist"):
            spotify.fetch(URL, TOKEN)

    def test_non_dict_rows_and_empty_playlists(self):
        body = json.dumps({"total": 4, "next": None, "items": [5, "x", [song(1)], {"item": song(2)}]}).encode()
        self.fake(lambda path, query, n: (200, body))
        self.assertEqual([t["spotify_id"] for t in spotify.fetch(URL, TOKEN)["tracks"]], [ident(2)])
        for body in (page([], total=0), page([None, {"name": "Episode"}]),
                     json.dumps({"total": 2, "next": None, "items": [None, 7]}).encode()):
            fake = self.fake(lambda path, query, n, body=body: (200, body))
            with self.assertRaisesRegex(ValueError, "No tracks found in this Spotify playlist"):
                spotify.fetch(URL, TOKEN)
            self.assertEqual(len(fake.calls), 1)

    def test_total_without_next_still_continues(self):
        pages = {0: page([song(1)], total=2), 1: page([song(2)], total=2)}
        self.fake(lambda path, query, n: (200, pages[int(query["offset"])]))
        self.assertEqual(spotify.fetch(URL, TOKEN)["total"], 2)

    def test_oversize_page_and_cap(self):
        self.fake(lambda path, query, n: (200, page([song(i) for i in range(1, 4)])))
        with patch("spotify.PAGE", 2), self.assertRaisesRegex(ValueError, "unexpected response"):
            spotify.fetch(URL, TOKEN)
        self.fake(lambda path, query, n: (200, page([song(1), song(2)], more=True)))
        with patch("spotify.MAX_TRACKS", 5), self.assertRaisesRegex(ValueError, "more than 5 tracks"):
            spotify.fetch(URL, TOKEN)

    def test_rows_without_title_or_artist_are_skipped(self):
        rows = [song(1), {"name": "Episode", "duration_ms": 5, "id": ident(9)}, {"name": "", "artists": [{"name": "X"}]},
                {"name": "Ctrl\x07 \x1b[31mTitle", "artists": [{"name": "A" * 600}, {"name": None}], "duration_ms": "9",
                 "id": "not-an-id", "album": {"name": "Hidden"}, "explicit": True, "external_ids": {"isrc": "Q1"}}]
        self.fake(lambda path, query, n: (200, page(rows)))
        result = spotify.fetch(URL, TOKEN)
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["tracks"][1], {"title": "Ctrl [31mTitle", "artists": ["A" * 512],
                                               "duration_ms": 0, "spotify_id": ""})
        self.assertMinimal(result)

    def test_single_track_discards_extras(self):
        fake = self.fake(lambda path, query, n: (200, fixture("spotify_api_track.json")))
        result = spotify.fetch(f"spotify:track:{ident(1)}", TOKEN)
        self.assertEqual(fake.calls[0][1:3], (f"/v1/tracks/{ident(1)}", {}))
        self.assertEqual(result, {"kind": "track", "id": ident(1), "name": "Paper Lanterns", "total": 1, "tracks": [
            {"title": "Paper Lanterns", "artists": ["The Quiet Harbors"], "duration_ms": 201000, "spotify_id": ident(1)}]})
        self.fake(lambda path, query, n: (404, b"{}"))
        with self.assertRaisesRegex(ValueError, "track not found"):
            spotify.fetch(f"spotify:track:{ident(1)}", TOKEN)

    def test_bad_body(self):
        for body in (b"<html>", b"[]", b"\xff"):
            self.fake(lambda path, query, n, body=body: (200, body))
            with self.assertRaisesRegex(ValueError, "unexpected response"):
                spotify.fetch(URL, TOKEN)

    def test_cancel_mid_pagination(self):
        fake = self.fake(lambda path, query, n: (200, page([song(n)], total=9, more=True)))
        with self.assertRaises(spotify.Cancelled):
            spotify.fetch(URL, TOKEN, cancelled=lambda: len(fake.calls) >= 2)
        self.assertEqual(len(fake.calls), 2)

    def test_invalid_url_makes_no_request(self):
        fake = self.fake(lambda *a: self.fail("no request expected"))
        with self.assertRaises(ValueError):
            spotify.fetch("https://open.spotify.com/album/" + ident(1), TOKEN)
        self.assertEqual(fake.calls, [])


class Auth(Base):
    def test_missing_credentials(self):
        fake = self.fake(lambda *a: self.fail("no request expected"))
        self.assertEqual(spotify.credentials_from_env(), {})
        for credentials in (None, {}, {"client_id": "only-id"}, {"client_id": "a", "client_secret": ""}):
            with self.assertRaisesRegex(spotify.SetupError, r"developer\.spotify\.com/dashboard.*SPOTIFY_CLIENT_ID.*CSV/JSON"):
                spotify.fetch(URL, credentials)
        with self.assertRaisesRegex(spotify.SetupError, "malformed"):
            spotify.fetch(URL, {"token": "a\r\nX-Evil: 1"})
        self.assertEqual(fake.calls, [])
        self.assertTrue(issubclass(spotify.SetupError, ValueError))

    def test_env(self):
        with patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": " id ", "SPOTIFY_CLIENT_SECRET": "secret"}):
            self.assertEqual(spotify.credentials_from_env(), {"client_id": "id", "client_secret": "secret"})
            with patch.dict(os.environ, {"SPOTIFY_ACCESS_TOKEN": "tok"}):
                self.assertEqual(spotify.credentials_from_env(), {"token": "tok"})
                fake = self.fake(lambda path, query, n: (200, page([song(1)])))
                spotify.fetch(URL)
                self.assertEqual(fake.calls[0][3]["Authorization"], "Bearer tok")
        with patch.dict(os.environ, {"SPOTIFY_CLIENT_ID": "id"}):
            self.assertEqual(spotify.credentials_from_env(), {})

    def test_client_credentials_grant(self):
        fake = self.fake(lambda path, query, n: (200, b'{"access_token":"app-token","expires_in":3600}')
                         if path == "/api/token" else (200, page([song(1)])))
        self.assertEqual(spotify.fetch(URL, CLIENT)["total"], 1)
        host, path, query, headers, data = fake.calls[0]
        self.assertEqual((host, path, query, data), ("accounts.spotify.com", "/api/token", {}, b"grant_type=client_credentials"))
        self.assertEqual(base64.b64decode(headers["Authorization"].split()[1]), b"client-id-abc:s3cr3t-value-xyz")
        self.assertEqual(fake.calls[1][0], "api.spotify.com")
        self.assertEqual(fake.calls[1][3]["Authorization"], "Bearer app-token")
        self.assertIsNone(fake.calls[1][4])
        self.assertFalse(list(Path(self.tmp.name).iterdir()))

    def test_errors_never_contain_secrets(self):
        secrets = (CLIENT["client_secret"], CLIENT["client_id"], TOKEN["token"], "app-token",
                   base64.b64encode(b"client-id-abc:s3cr3t-value-xyz").decode())
        echo = json.dumps({"error": "invalid_client", "echo": list(secrets)}).encode()
        cases = []
        for status in (400, 401, 403, 404, 418, 429, 500):
            cases.append((CLIENT, lambda path, query, n, status=status: (status, {"Retry-After": "99"}, echo)))
            cases.append((CLIENT, lambda path, query, n, status=status: (200, b'{"access_token":"app-token"}')
                          if path == "/api/token" else (status, {"Retry-After": "99"}, echo)))
            cases.append((TOKEN, lambda path, query, n, status=status: (status, {"Retry-After": "99"}, echo)))
        cases.append((CLIENT, lambda path, query, n: (200, b'{"access_token": 5}')))
        for credentials, handler in cases:
            self.fake(handler)
            with self.assertRaises(ValueError) as caught:
                spotify.fetch(URL, credentials)
            text = str(caught.exception) + repr(caught.exception.args)
            for secret in secrets:
                self.assertNotIn(secret, text)
            self.assertIsNone(caught.exception.__cause__)
        self.fake(lambda path, query, n: (401, b"{}"))
        with self.assertRaisesRegex(spotify.SetupError, "rejected the client ID or secret"):
            spotify.fetch(URL, CLIENT)


class Limits(Base):
    def test_retry_after_is_honoured(self):
        def handler(path, query, number):
            return (429, {"retry-after": "3"}, b"") if number == 1 else (200, page([song(1)]))
        fake = self.fake(handler)
        self.assertEqual(spotify.fetch(URL, TOKEN)["total"], 1)
        self.assertEqual(len(fake.calls), 2)
        self.assertAlmostEqual(sum(self.sleeps), 3)
        self.assertLessEqual(max(self.sleeps), 0.25)

    def test_long_retry_after_stops_without_early_retry(self):
        fake = self.fake(lambda path, query, n: (429, {"Retry-After": "121"}, b""))
        with self.assertRaisesRegex(ValueError, "wait 121 s"):
            spotify.fetch(URL, TOKEN)
        self.assertEqual((len(fake.calls), self.sleeps), (1, []))
        fake = self.fake(lambda path, query, n: (429, {"Retry-After": "121"}, b""))
        with self.assertRaisesRegex(ValueError, "wait 121 s") as caught:
            spotify.fetch(URL, CLIENT)
        self.assertNotIsInstance(caught.exception, spotify.SetupError)
        self.assertEqual(([call[1] for call in fake.calls], self.sleeps), (["/api/token"], []))

    def test_token_endpoint_backs_off(self):
        def handler(path, query, number):
            if path == "/api/token":
                return (429, {"Retry-After": "2"}, b"") if number == 1 else (200, b'{"access_token":"app-token"}')
            return 200, page([song(1)])
        fake = self.fake(handler)
        self.assertEqual(spotify.fetch(URL, CLIENT)["total"], 1)
        self.assertEqual([call[1].rsplit("/", 1)[-1] for call in fake.calls], ["token", "token", "items"])
        self.assertAlmostEqual(sum(self.sleeps), 2)

    def test_retries_are_bounded(self):
        fake = self.fake(lambda path, query, n: (429, {"Retry-After": "garbage"}, b""))
        with self.assertRaisesRegex(ValueError, "rate limiting"):
            spotify.fetch(URL, TOKEN)
        self.assertEqual(len(fake.calls), 6)
        self.assertAlmostEqual(sum(self.sleeps), 5)
        self.sleeps.clear()
        fake = self.fake(lambda path, query, n: (503, b""))
        with self.assertRaisesRegex(ValueError, "HTTP 503"):
            spotify.fetch(URL, TOKEN)
        self.assertEqual(len(fake.calls), 4)
        self.assertAlmostEqual(sum(self.sleeps), 7)

    def test_cancel_during_backoff(self):
        fake = self.fake(lambda path, query, n: (429, {"Retry-After": "30"}, b""))
        with self.assertRaises(spotify.Cancelled):
            spotify.fetch(URL, TOKEN, cancelled=lambda: len(self.sleeps) >= 3)
        self.assertEqual((len(fake.calls), len(self.sleeps)), (1, 3))


class Transport(unittest.TestCase):
    def test_refuses_other_targets_before_any_network(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("network")):
            for url in ("http://api.spotify.com/v1/tracks/x", "https://example.com/v1", "https://api.spotify.com.evil.example/",
                        "https://api.spotify.com@evil.example/", "https://evil.example@api.spotify.com/",
                        "https://api.spotify.com:444/", "file:///etc/passwd", "https://open.spotify.com/track/x"):
                with self.assertRaisesRegex(ValueError, "outside the Spotify API", msg=url):
                    spotify.request(url, {"Authorization": "Bearer secret-token"})

    def test_redirects_are_not_followed(self):
        self.assertIsNone(spotify._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://evil.example/"))

    def test_network_failure_hides_details(self):
        with patch("urllib.request.OpenerDirector.open", side_effect=OSError("boom secret-token")):
            with self.assertRaisesRegex(ValueError, "unreachable") as caught:
                spotify.request("https://api.spotify.com/v1/tracks/x", {"Authorization": "Bearer secret-token"})
        self.assertNotIn("secret-token", str(caught.exception))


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
            self.assertEqual(raw["name"], "raw")
            self.assertMinimal(raw)
        path = Path(self.tmp.name) / "list"
        path.write_text('\ufeff [{"title": "Bare"}]', encoding="utf-8")
        self.assertEqual(spotify.read_file(path)["tracks"],
                         [{"title": "Bare", "artists": [], "duration_ms": 0, "spotify_id": ""}])
        for text, message in (('{"tracks": 5}', "list of tracks"), ("{oops", "not valid JSON"), ("[" * 100000, "not valid JSON")):
            path.write_text(text)
            with self.assertRaisesRegex(ValueError, message):
                spotify.read_file(path)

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
