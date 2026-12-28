import builtins
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import ytmusic

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "ytmusic_search.json").read_text(encoding="utf-8"))
TRACKS = FIXTURE["tracks"]
RESULTS = FIXTURE["results"]
FIELDS = {"video_id", "title", "artists", "duration_s", "score", "url"}


def song(ident, title, artist="The Paper Lanterns", seconds=201):
    return {"resultType": "song", "videoId": ident, "title": title, "artists": [{"name": artist}],
            "duration_seconds": seconds, "thumbnails": [{"url": "https://example.invalid/x.jpg"}]}


class Search:
    """Offline stand-in for ytmusicapi: answers from the fixture and records queries."""

    def __init__(self):
        self.queries = []
        self.lock = threading.Lock()

    def __call__(self, query):
        with self.lock:
            self.queries.append(query)
        for name, track in TRACKS.items():
            if track["title"].split(" (")[0].split(" - ")[0] in query:
                return RESULTS["harbor" if name == "harbor_live" else name]
        return []


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        env = {"HOME": temp.name, "PATH": os.defpath, "XDG_STATE_HOME": str(self.home / "state")}
        environ = patch.dict(os.environ, env, clear=True)
        environ.start()
        self.addCleanup(environ.stop)
        self.dir = self.home / "state" / "madn.ytdlp" / "transfer"
        self.search = Search()

    def run_match(self, matcher, tracks, **options):
        seen = {}

        def note(index, result):
            self.assertNotIn(index, seen)
            seen[index] = result

        summary = matcher.match(tracks, note, **options)
        return seen, summary


class Ranking(unittest.TestCase):
    def test_prefers_studio_version(self):
        found = ytmusic.rank(TRACKS["harbor"], RESULTS["harbor"])
        self.assertEqual(found[0]["video_id"], "STUDIOaaaa4")
        self.assertEqual(found[0]["score"], 1.0)
        self.assertEqual(found[0]["url"], "https://music.youtube.com/watch?v=STUDIOaaaa4")
        self.assertEqual(ytmusic.classify(found)[0], "matched")
        for item in found[1:]:
            self.assertLess(item["score"], 0.8)

    def test_top_three_dedupe_and_only_contract_fields(self):
        found = ytmusic.rank(TRACKS["harbor"], RESULTS["harbor"])
        self.assertEqual(len(found), 3)
        ids = [item["video_id"] for item in found]
        self.assertEqual(len(set(ids)), 3)
        self.assertNotIn("OTHERaaaaa6", ids)
        for item in found:
            self.assertEqual(set(item), FIELDS)
        self.assertEqual([item["score"] for item in found], sorted((item["score"] for item in found), reverse=True))
        self.assertNotIn("thumbnail", json.dumps(found))
        self.assertNotIn("Low Tide", json.dumps(found))

    def test_marker_in_source_title_is_respected(self):
        found = ytmusic.rank(TRACKS["harbor_live"], RESULTS["harbor"])
        self.assertEqual(found[0]["video_id"], "LIVEaaaaaa1")
        self.assertEqual(ytmusic.classify(found)[0], "matched")
        studio = [item for item in found if item["video_id"] == "STUDIOaaaa4"]
        self.assertTrue(not studio or studio[0]["score"] < found[0]["score"])
        remix = dict(TRACKS["harbor"], title="Glass Harbor - Night Remix", duration_ms=203000)
        self.assertEqual(ytmusic.rank(remix, RESULTS["harbor"])[0]["video_id"], "REMIXaaaaa3")

    def test_feat_remaster_and_unicode_normalisation(self):
        found = ytmusic.rank(TRACKS["kites"], RESULTS["kites"])
        self.assertEqual(found[0]["video_id"], "KITESaaaaa1")
        self.assertEqual(ytmusic.classify(found)[0], "matched")
        self.assertEqual(ytmusic.rank(TRACKS["orchard"], RESULTS["orchard"])[0]["video_id"], "ORCHARDaaa1")
        neutral = ytmusic.rank(TRACKS["harbor"], [song("REMASTaaaa1", "Glass Harbor (2011 Remaster)")])
        self.assertEqual(neutral[0]["score"], 1.0)

    def test_duration_mismatch_lowers_confidence(self):
        exact = ytmusic.rank(TRACKS["harbor"], [song("EXACTaaaaa1", "Glass Harbor", seconds=201)])
        off = ytmusic.rank(TRACKS["harbor"], [song("OFFaaaaaaa1", "Glass Harbor", seconds=231)])
        self.assertGreater(exact[0]["score"], off[0]["score"])
        self.assertEqual(ytmusic.classify(exact), ("matched", 1.0))
        status, confidence = ytmusic.classify(off)
        self.assertEqual(status, "uncertain")
        self.assertLess(confidence, 0.88)
        status, _ = ytmusic.classify(ytmusic.rank(TRACKS["orchard"], RESULTS["orchard"]))
        self.assertEqual(status, "uncertain")

    def test_version_mismatch_is_never_auto_selected(self):
        plain = [song("PLAINaaaaa1", "Amber Wheel", "Mina Vale", 200)]
        for title in ("Amber Wheel (Live)", "Amber Wheel (Remix)", "Amber Wheel (Acoustic)", "Amber Wheel - Instrumental"):
            with self.subTest(title=title):
                track = {"title": title, "artists": ["Mina Vale"], "duration_ms": 200000, "spotify_id": ""}
                found = ytmusic.rank(track, plain)
                self.assertLess(found[0]["score"], ytmusic.MATCHED)
                self.assertEqual(ytmusic.classify(found)[0], "uncertain")
                wanted = ytmusic.rank(track, plain + [song("WANTEDaaaa1", title, "Mina Vale", 200)])
                self.assertEqual(wanted[0]["video_id"], "WANTEDaaaa1")
        track = {"title": "Amber Wheel", "artists": ["Mina Vale"], "duration_ms": 200000, "spotify_id": ""}
        for title in ("Amber Wheel (Live)", "Amber Wheel (Karaoke Version)", "Amber Wheel - Sped Up"):
            found = ytmusic.rank(track, [song("OTHERaaaaa1", title, "Mina Vale", 200)])
            self.assertLess(found[0]["score"], ytmusic.MATCHED)
            self.assertEqual(ytmusic.classify(found)[0], "uncertain")

    def test_wrong_artist_is_not_auto_matched(self):
        found = ytmusic.rank(TRACKS["harbor"], [song("WRONGaaaaa1", "Glass Harbor", artist="Someone Else")])
        self.assertEqual(ytmusic.classify(found)[0], "uncertain")

    def test_rank_tolerates_junk(self):
        self.assertEqual(ytmusic.rank(TRACKS["harbor"], None), [])
        self.assertEqual(ytmusic.rank({}, [None, 3, {"videoId": 7}, {"videoId": "x" * 12, "title": "Glass Harbor"}]), [])
        self.assertEqual(ytmusic.rank(TRACKS["nothing"], RESULTS["harbor"]), [])


class Classify(unittest.TestCase):
    def cand(self, ident, score, title="Glass Harbor", seconds=201, artists=("The Paper Lanterns",)):
        return {"video_id": ident, "title": title, "artists": list(artists), "duration_s": seconds,
                "score": score, "url": ytmusic.WATCH + ident}

    def test_thresholds(self):
        self.assertEqual(ytmusic.classify([]), ("missing", 0.0))
        self.assertEqual(ytmusic.classify(None), ("missing", 0.0))
        self.assertEqual(ytmusic.classify([{"video_id": "nope"}]), ("missing", 0.0))
        self.assertEqual(ytmusic.classify([self.cand("AAAAAAAAAA1", 0.88)]), ("matched", 0.88))
        self.assertEqual(ytmusic.classify([self.cand("AAAAAAAAAA1", 0.87)])[0], "uncertain")
        clear = [self.cand("AAAAAAAAAA1", 0.95), self.cand("AAAAAAAAAA2", 0.6, "Glass Harbor (Live)")]
        self.assertEqual(ytmusic.classify(clear), ("matched", 0.95))
        close = [self.cand("AAAAAAAAAA1", 0.95), self.cand("AAAAAAAAAA2", 0.93, "Glass Harbour Lights", 205)]
        status, confidence = ytmusic.classify(close)
        self.assertEqual(status, "uncertain")
        self.assertLess(confidence, 0.95)

    def test_margin_uses_the_best_distinct_runner_up(self):
        exact, twin = self.cand("AAAAAAAAAA1", 1.0), self.cand("AAAAAAAAAA2", 1.0)
        similar = self.cand("AAAAAAAAAA3", 0.98, "Glass Harbour Lights", 202)
        self.assertEqual(ytmusic.classify([exact, similar])[0], "uncertain")
        self.assertEqual(ytmusic.classify([exact, twin, similar])[0], "uncertain")
        self.assertEqual(ytmusic.classify([exact, twin, self.cand("AAAAAAAAAA3", 0.5, "Glass Harbor (Live)")]), ("matched", 1.0))

    def test_two_listings_of_one_recording_still_match(self):
        twins = [self.cand("AAAAAAAAAA1", 0.99), self.cand("AAAAAAAAAA2", 0.98, seconds=202)]
        self.assertEqual(ytmusic.classify(twins)[0], "matched")


class Links(unittest.TestCase):
    def test_accepts(self):
        for link in ("https://music.youtube.com/watch?v=STUDIOaaaa4",
                     "https://www.youtube.com/watch?v=STUDIOaaaa4&list=PLx&t=3",
                     "https://youtube.com/watch?v=STUDIOaaaa4",
                     "https://m.youtube.com/watch?feature=share&v=STUDIOaaaa4",
                     "  https://youtu.be/STUDIOaaaa4?si=abc \n",
                     "https://MUSIC.YouTube.com/watch?v=a_b-c_d-e_f"):
            with self.subTest(link=link):
                found = ytmusic.parse_link(link)
                self.assertEqual(set(found), FIELDS)
                self.assertEqual(found["url"], ytmusic.WATCH + found["video_id"])
                self.assertEqual((found["score"], found["title"], found["artists"]), (1.0, "", []))
                self.assertEqual(ytmusic.classify([found]), ("matched", 1.0))

    def test_rejects(self):
        for link in ("http://music.youtube.com/watch?v=STUDIOaaaa4",
                     "https://music.youtube.com.evil.example/watch?v=STUDIOaaaa4",
                     "https://evil.example/watch?v=STUDIOaaaa4",
                     "https://user@music.youtube.com/watch?v=STUDIOaaaa4",
                     "https://music.youtube.com:8443/watch?v=STUDIOaaaa4",
                     "https://music.youtube.com@evil.example/watch?v=STUDIOaaaa4",
                     "https://music.youtube.com/watch?v=short",
                     "https://music.youtube.com/watch?v=STUDIOaaaa4x",
                     "https://music.youtube.com/watch?v=STUDIO$aaa4",
                     "https://music.youtube.com/watch?v=STUDIOaaaa4&v=COVERaaaaa2",
                     "https://music.youtube.com/playlist?list=PLx",
                     "https://music.youtube.com/watch",
                     "https://youtu.be/",
                     "https://youtu.be/STUDIOaaaa4/extra",
                     "https://www.youtu.be/STUDIOaaaa4",
                     "https://music.youtube.com/watch?v=STUDIOaaaa4 extra",
                     "ftp://youtu.be/STUDIOaaaa4", "STUDIOaaaa4", "", None, 7,
                     "https://music.youtube.com/watch?v=" + "a" * 3000):
            with self.subTest(link=link):
                with self.assertRaises(ValueError):
                    ytmusic.parse_link(link)


class Keys(unittest.TestCase):
    def test_key(self):
        self.assertEqual(ytmusic.key(TRACKS["harbor"]), "sp:Zx00000000000000000001")
        plain = ytmusic.key(TRACKS["orchard"])
        self.assertTrue(plain.startswith("tx:"))
        same = {"title": "  orchard   SENAL!", "artists": ["LOOMWORK"], "duration_ms": 241000, "spotify_id": "bad id"}
        self.assertEqual(ytmusic.key(same), plain)
        self.assertNotEqual(ytmusic.key(dict(same, duration_ms=300000)), plain)
        self.assertNotEqual(ytmusic.key(dict(same, artists=["Other"])), plain)
        self.assertLessEqual(len(ytmusic.key({})), ytmusic.MAX_KEY)

    def test_names_that_normalise_to_nothing_stay_distinct(self):
        def track(title, artist="Band"):
            return {"title": title, "artists": [artist], "duration_ms": 180000, "spotify_id": ""}

        self.assertNotEqual(ytmusic.key(track("\U0001F315")), ytmusic.key(track("\U0001F312")))
        self.assertNotEqual(ytmusic.key(track("Song", "\U0001F315")), ytmusic.key(track("Song", "\U0001F312")))
        self.assertEqual(ytmusic.key(track("\U0001F315")), ytmusic.key(track(" \U0001F315 ")))
        found = ytmusic.rank(track("\U0001F315"), [song("MOONaaaaaa1", "\U0001F315", "Band", 180), song("MOONaaaaaa2", "\U0001F312", "Band", 180)])
        self.assertEqual([c["video_id"] for c in found], ["MOONaaaaaa1"])

    def test_marks_in_other_scripts_are_kept(self):
        def track(title):
            return {"title": title, "artists": ["Band"], "duration_ms": 180000, "spotify_id": ""}

        for one, two in (("\u0915\u0932", "\u0915\u093e\u0932\u093e"), ("\u092e\u0928", "\u092e\u093e\u0928")):
            self.assertNotEqual(ytmusic.key(track(one)), ytmusic.key(track(two)))
            found = ytmusic.rank(track(one), [song("OTHERaaaaa1", two, "Band", 180)])
            self.assertNotEqual(ytmusic.classify(found)[0], "matched")
            self.assertEqual(ytmusic.classify(ytmusic.rank(track(one), [song("SAMEaaaaaa1", one, "Band", 180)])), ("matched", 1.0))
        self.assertEqual(ytmusic.key(track("Se\u00f1al \u00c9t\u00e9")), ytmusic.key(track("senal ete")))

    def test_queries(self):
        self.assertEqual(ytmusic.queries(TRACKS["harbor"]), ("The Paper Lanterns Glass Harbor", "Glass Harbor"))
        main, spare = ytmusic.queries(TRACKS["kites"])
        self.assertEqual(main, "Mina Vale Seven Kites (feat. Otto Reyes) - 2019 Remaster")
        self.assertEqual(spare, "Mina Vale Seven Kites")
        self.assertEqual(ytmusic.queries({"title": "Solo", "artists": []}), ("Solo", None))


class Storage(Base):
    def test_directory_and_file_are_private(self):
        store = ytmusic.Store(self.dir)
        self.assertEqual(stat.S_IMODE(os.stat(self.dir).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(store.path).st_mode), 0o600)

    def test_corrections_persist_clear_and_no_match(self):
        store = ytmusic.Store(self.dir)
        self.assertIsNone(store.correction("sp:a"))
        store.set_correction("sp:a", dict(ytmusic.parse_link("https://youtu.be/STUDIOaaaa4"), album="Low Tide", extra=1))
        again = ytmusic.Store(self.dir)
        found = again.correction("sp:a")
        self.assertEqual(found["video_id"], "STUDIOaaaa4")
        self.assertEqual(set(found), FIELDS)
        self.assertNotIn("Low Tide", Path(again.path).read_bytes().decode("latin-1"))
        again.set_correction("sp:a", ytmusic.NO_MATCH)
        self.assertIsNone(again.correction("sp:a"))
        entry = again.corrected("sp:a")
        self.assertEqual((entry["status"], entry["corrected"], entry["selected"]), ("missing", True, None))
        again.set_correction("sp:a", None)
        self.assertIsNone(again.corrected("sp:a"))
        for bad in ({"video_id": "nope"}, "text", 5):
            with self.assertRaises(ValueError):
                again.set_correction("sp:a", bad)
        for bad in ("", "k" * 500, None):
            with self.assertRaises(ValueError):
                again.set_correction(bad, None)

    def test_stored_sizes_are_bounded(self):
        store = ytmusic.Store(self.dir)
        huge = {"video_id": "STUDIOaaaa4", "title": "t" * 5000, "artists": ["a" * 5000] * 50, "duration_s": 1, "score": 9}
        store.put("sp:a", {"status": "matched", "candidates": [huge] + [dict(huge, video_id="AAAAAAAAAA%d" % n) for n in range(6)]})
        found = store.get("sp:a")
        self.assertEqual(len(found["candidates"]), 3)
        self.assertEqual(len(found["candidates"][0]["title"]), ytmusic.MAX_TEXT)
        self.assertEqual(len(found["candidates"][0]["artists"]), 1)
        self.assertEqual(found["candidates"][0]["score"], 1.0)

    def test_concurrent_processes(self):
        code = ("import sys, ytmusic\n"
                "s = ytmusic.Store(sys.argv[1])\n"
                "for n in range(40):\n"
                "    s.put('sp:%s-%d' % (sys.argv[2], n), {'status': 'missing', 'candidates': []})\n"
                "    s.set_correction('sp:shared', {'video_id': 'STUDIOaaaa4'})\n")
        root = str(Path(ytmusic.__file__).parent)
        jobs = [subprocess.Popen([sys.executable, "-c", code, str(self.dir), str(n)], cwd=root,
                                 env=dict(os.environ, PYTHONPATH=root), stderr=subprocess.PIPE) for n in range(4)]
        for job in jobs:
            _, err = job.communicate(timeout=60)
            self.assertEqual(job.returncode, 0, err.decode())
        store = ytmusic.Store(self.dir)
        self.assertEqual(store.get("sp:3-39")["status"], "missing")
        self.assertEqual(store.correction("sp:shared")["video_id"], "STUDIOaaaa4")


class Matching(Base):
    def test_repeats_search_once_and_every_index_reported(self):
        tracks = [TRACKS["harbor"], TRACKS["kites"], TRACKS["harbor"], TRACKS["nothing"], TRACKS["harbor"]]
        seen, summary = self.run_match(ytmusic.Matcher(self.dir, self.search), tracks)
        self.assertEqual(sorted(seen), [0, 1, 2, 3, 4])
        self.assertEqual(summary, {"total": 5, "done": 5, "searched": 3, "cancelled": False})
        self.assertEqual(self.search.queries.count("The Paper Lanterns Glass Harbor"), 1)
        self.assertEqual(seen[0], seen[2])
        self.assertEqual(seen[0], seen[4])
        self.assertEqual((seen[0]["status"], seen[0]["selected"], seen[0]["corrected"]), ("matched", 0, False))
        self.assertEqual(seen[0]["key"], ytmusic.key(TRACKS["harbor"]))
        self.assertEqual(seen[0]["candidates"][0]["video_id"], "STUDIOaaaa4")
        self.assertLessEqual(len(seen[0]["candidates"]), 3)
        self.assertEqual(seen[1]["candidates"][0]["video_id"], "KITESaaaaa1")
        self.assertEqual((seen[3]["status"], seen[3]["candidates"], seen[3]["selected"]), ("missing", [], None))
        self.assertNotIn("error", seen[0])
        # one search per found track, exactly one fallback for the track nothing scored for
        self.assertEqual(len(self.search.queries), 4)
        self.assertEqual(sorted(q for q in self.search.queries if "Unfindable" in q),
                         ["Nobody Known Unfindable Tune", "Unfindable Tune"])

    def test_uncertain_has_no_selection(self):
        seen, _ = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["orchard"]])
        self.assertEqual((seen[0]["status"], seen[0]["selected"]), ("uncertain", None))
        self.assertEqual(len(seen[0]["candidates"]), 1)

    def test_positive_cache_avoids_search_in_second_matcher(self):
        first, _ = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["harbor"]])
        other = Search()
        matcher = ytmusic.Matcher(self.dir, other)
        second, summary = self.run_match(matcher, [TRACKS["harbor"]])
        self.assertEqual(other.queries, [])
        self.assertEqual(summary["searched"], 0)
        self.assertEqual(first, second)
        self.assertEqual(matcher.lookup(TRACKS["harbor"]), first[0])
        self.assertIsNone(matcher.lookup(TRACKS["kites"]))
        raw = Path(matcher.store.path).read_bytes().decode("latin-1")
        self.assertNotIn("thumbnail", raw)
        self.assertNotIn("Low Tide", raw)

    def test_negative_cache_expiry_and_retry_bypass(self):
        matcher = ytmusic.Matcher(self.dir, self.search)
        self.run_match(matcher, [TRACKS["nothing"]])
        count = len(self.search.queries)
        seen, _ = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["nothing"]])
        self.assertEqual(seen[0]["status"], "missing")
        self.assertEqual(len(self.search.queries), count)
        RESULTS_BACKUP = RESULTS["nothing"]
        RESULTS["nothing"] = [song("FOUNDaaaaa1", "Unfindable Tune", "Nobody Known", 100)]
        self.addCleanup(RESULTS.__setitem__, "nothing", RESULTS_BACKUP)
        stale = {ytmusic.key(TRACKS["nothing"]): seen[0]}
        seen, _ = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["nothing"]], known=stale, retry=True)
        self.assertEqual(seen[0]["status"], "matched")
        self.assertGreater(len(self.search.queries), count)
        self.assertEqual(matcher.lookup(TRACKS["nothing"])["status"], "matched")

    def test_negative_cache_expires(self):
        matcher = ytmusic.Matcher(self.dir, self.search)
        self.run_match(matcher, [TRACKS["nothing"], TRACKS["harbor"]])
        count = len(self.search.queries)
        real = time.time
        with patch("ytmusic.time.time", lambda: real() + ytmusic.MISSING_TTL + 5):
            self.assertIsNone(matcher.lookup(TRACKS["nothing"]))
            self.assertEqual(matcher.lookup(TRACKS["harbor"])["status"], "matched")
            self.run_match(matcher, [TRACKS["nothing"], TRACKS["harbor"]])
        self.assertEqual(len(self.search.queries), count + 2)
        with patch("ytmusic.time.time", lambda: real() + ytmusic.POSITIVE_TTL + 5):
            self.assertIsNone(matcher.lookup(TRACKS["harbor"]))

    def test_errors_are_short_lived_sanitised_and_retryable(self):
        def broken(query):
            raise OSError("boom at https://example.invalid/secret?token=abc\nTraceback detail")

        matcher = ytmusic.Matcher(self.dir, broken)
        seen, _ = self.run_match(matcher, [TRACKS["harbor"], TRACKS["harbor"]])
        self.assertEqual(seen[0]["status"], "error")
        self.assertEqual(seen[0], seen[1])
        self.assertEqual((seen[0]["candidates"], seen[0]["selected"]), ([], None))
        self.assertEqual(seen[0]["error"], ytmusic.UNAVAILABLE)
        self.assertEqual(matcher.lookup(TRACKS["harbor"])["status"], "error")
        seen, _ = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["harbor"]])
        self.assertEqual(seen[0]["status"], "error")           # cached for a few minutes
        self.assertEqual(self.search.queries, [])
        real = time.time
        with patch("ytmusic.time.time", lambda: real() + ytmusic.ERROR_TTL + 5):
            self.assertIsNone(matcher.lookup(TRACKS["harbor"]))
        seen, _ = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["harbor"]], retry=True)
        self.assertEqual(seen[0]["status"], "matched")

    def test_corrections_persist_and_win_over_cache_and_known(self):
        matcher = ytmusic.Matcher(self.dir, self.search)
        first, _ = self.run_match(matcher, [TRACKS["harbor"]])
        ident = ytmusic.key(TRACKS["harbor"])
        matcher.store.set_correction(ident, ytmusic.parse_link("https://youtu.be/LIVEaaaaaa1"))
        other = Search()
        again = ytmusic.Matcher(self.dir, other)
        seen, _ = self.run_match(again, [TRACKS["harbor"], TRACKS["harbor"]], known={ident: first[0]}, retry=True)
        self.assertEqual(other.queries, [])
        for index in (0, 1):
            self.assertEqual(seen[index]["candidates"][0]["video_id"], "LIVEaaaaaa1")
            self.assertEqual((seen[index]["status"], seen[index]["selected"], seen[index]["corrected"],
                              seen[index]["confidence"]), ("matched", 0, True, 1.0))
            ids = [c["video_id"] for c in seen[index]["candidates"]]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertLessEqual(len(ids), 3)
            self.assertIn("STUDIOaaaa4", ids)       # cached alternatives stay reviewable
        self.assertEqual(again.lookup(TRACKS["harbor"]), seen[0])
        again.store.set_correction(ident, ytmusic.NO_MATCH)
        seen, _ = self.run_match(again, [TRACKS["harbor"]])
        self.assertEqual((seen[0]["status"], seen[0]["corrected"], seen[0]["candidates"]), ("missing", True, []))
        again.store.set_correction(ident, None)
        seen, _ = self.run_match(again, [TRACKS["harbor"]])
        self.assertEqual((seen[0]["status"], seen[0]["corrected"]), ("matched", False))
        self.assertEqual(seen[0]["candidates"][0]["video_id"], "STUDIOaaaa4")
        self.assertEqual(other.queries, [])

    def test_correction_for_uncached_track_needs_no_search(self):
        matcher = ytmusic.Matcher(self.dir, self.search)
        matcher.store.set_correction(ytmusic.key(TRACKS["kites"]), ytmusic.parse_link("https://youtu.be/KITESaaaaa2"))
        seen, _ = self.run_match(matcher, [TRACKS["kites"]])
        self.assertEqual(self.search.queries, [])
        self.assertEqual(seen[0]["candidates"][0]["video_id"], "KITESaaaaa2")

    def test_known_skips_work(self):
        ident = ytmusic.key(TRACKS["kites"])
        given = {"key": ident, "status": "uncertain", "confidence": 0.5, "candidates": [], "selected": None, "corrected": False}
        seen, summary = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["kites"], TRACKS["harbor"]], known={ident: given})
        self.assertEqual(seen[0], given)
        self.assertEqual(summary["searched"], 1)
        self.assertEqual(self.search.queries, ["The Paper Lanterns Glass Harbor"])

    def test_rate_limit_backoff_recovers(self):
        calls, pauses = [], []

        def flaky(query):
            calls.append(query)
            if len(calls) <= 2:
                raise RuntimeError("Server returned HTTP 429: Too Many Requests.")
            return self.search(query)

        with patch("ytmusic.time.sleep", pauses.append), patch("ytmusic.random.uniform", lambda a, b: 0.1):
            seen, _ = self.run_match(ytmusic.Matcher(self.dir, flaky, workers=1), [TRACKS["harbor"], TRACKS["kites"]])
        self.assertEqual(seen[0]["status"], "matched")
        self.assertEqual(seen[1]["status"], "matched")
        self.assertEqual(len(calls), 4)
        self.assertAlmostEqual(sum(pauses), (2 + 4) * 1.1, delta=0.5)   # exponential, with jitter
        self.assertLessEqual(max(pauses), 0.2)                          # sliced so cancel is noticed

    def test_rate_limit_gives_up_with_bounded_retries(self):
        calls, pauses = [], []

        class Limited(Exception):
            status_code = 429

        def limited(query):
            calls.append(query)
            raise Limited("https://music.youtube.com/youtubei/v1/search?key=SECRETKEY")

        tracks = [TRACKS["harbor"], TRACKS["kites"], TRACKS["orchard"], TRACKS["nothing"]]
        with patch("ytmusic.time.sleep", pauses.append):
            seen, summary = self.run_match(ytmusic.Matcher(self.dir, limited, workers=1), tracks)
        self.assertEqual(sorted(seen), [0, 1, 2, 3])
        self.assertEqual(len(calls), ytmusic.RETRIES + 1)       # later tracks fail fast, no hammering
        self.assertLessEqual(sum(pauses), (2 + 4 + 8 + 16) * 1.25 + 1)
        for result in seen.values():
            self.assertEqual((result["status"], result["error"]), ("error", ytmusic.RATE_LIMITED))
            self.assertNotIn("SECRETKEY", json.dumps(result))
        self.assertFalse(summary["cancelled"])

    def test_rate_limit_with_parallel_workers(self):
        lock, state = threading.Lock(), {"calls": 0}

        def flaky(query):
            with lock:
                state["calls"] += 1
                fail = state["calls"] <= 3
            if fail:
                raise RuntimeError("429 Too Many Requests")
            return self.search(query)

        tracks = [TRACKS[name] for name in ("harbor", "kites", "orchard", "harbor_live")]
        with patch("ytmusic.time.sleep", lambda seconds: None):
            seen, _ = self.run_match(ytmusic.Matcher(self.dir, flaky, workers=9), tracks)
        self.assertEqual(sorted(seen), [0, 1, 2, 3])
        self.assertNotIn("error", {result["status"] for result in seen.values()})

    def test_provider_error_text_is_never_reported_or_stored(self):
        def broken(query):
            raise ValueError("private-error-secret")

        matcher = ytmusic.Matcher(self.dir, broken)
        seen, _ = self.run_match(matcher, [TRACKS["harbor"]])
        self.assertEqual((seen[0]["status"], seen[0]["error"]), ("error", ytmusic.FAILED))
        self.assertEqual(matcher.lookup(TRACKS["harbor"])["error"], ytmusic.FAILED)
        for path in self.dir.iterdir():
            self.assertNotIn(b"private-error-secret", path.read_bytes())
        # a foreign error text handed to the store is replaced as well
        matcher.store.put("sp:x", {"status": "error", "error": "token=abc"})
        self.assertEqual(matcher.store.get("sp:x")["error"], ytmusic.FAILED)
        for path in self.dir.iterdir():
            self.assertNotIn(b"token=abc", path.read_bytes())
        self.assertEqual(ytmusic._message(TimeoutError("x")), ytmusic.UNAVAILABLE)

    def test_retry_after_is_honoured(self):
        calls, pauses = [], []

        class Limited(Exception):
            code = 429
            headers = {"Retry-After": "30"}

        def flaky(query):
            calls.append(query)
            if len(calls) == 1:
                raise Limited("secret")
            return self.search(query)

        with patch("ytmusic.time.sleep", pauses.append):
            seen, _ = self.run_match(ytmusic.Matcher(self.dir, flaky, workers=1), [TRACKS["harbor"]])
        self.assertEqual(seen[0]["status"], "matched")
        self.assertGreaterEqual(sum(pauses), 30 - 0.001)      # never sooner than requested
        self.assertLess(sum(pauses), 31)

    def test_long_retry_after_stops_with_the_wait(self):
        calls, pauses = [], []

        class Response:
            status_code = 429
            headers = {"Retry-After": "121"}

        class Limited(Exception):
            response = Response()

        def limited(query):
            calls.append(query)
            raise Limited("secret detail")

        tracks = [TRACKS["harbor"], TRACKS["kites"], TRACKS["orchard"]]
        with patch("ytmusic.time.sleep", pauses.append):
            matcher = ytmusic.Matcher(self.dir, limited, workers=1)
            seen, _ = self.run_match(matcher, tracks)
        self.assertEqual((len(calls), pauses), (1, []))
        for result in seen.values():
            self.assertEqual((result["status"], result["error"]), ("error", "Search rate limited; retry after 121 s"))
        self.assertEqual(matcher.lookup(TRACKS["kites"])["error"], "Search rate limited; retry after 121 s")
        self.assertEqual(ytmusic._retry_after(Limited()), 121)
        Response.headers = {"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}
        self.assertEqual(ytmusic._retry_after(Limited()), 0)
        Response.headers = {"Retry-After": "soon; token=abc"}
        self.assertEqual(ytmusic._retry_after(Limited()), 0)

    def test_rank_pool_finds_studio_entry_behind_variants(self):
        calls = []

        def search(query):
            calls.append(query)
            return RESULTS["harbor_deep"]

        seen, _ = self.run_match(ytmusic.Matcher(self.dir, search), [TRACKS["harbor"]])
        self.assertEqual((seen[0]["status"], seen[0]["selected"]), ("matched", 0))
        self.assertEqual(seen[0]["candidates"][0]["video_id"], "STUDIOaaaa4")      # was 4th of the raw rows
        self.assertEqual(len(seen[0]["candidates"]), 3)
        self.assertEqual(len(calls), 1)                         # something scored: no fallback query

    def test_rows_beyond_the_rank_pool_are_dropped(self):
        rows = [song("LIVEaaaaa%02d" % n, "Glass Harbor (Live %d)" % n) for n in range(8)] + [song("STUDIOaaaa4", "Glass Harbor")]
        seen, _ = self.run_match(ytmusic.Matcher(self.dir, lambda query: rows), [TRACKS["harbor"]])
        self.assertEqual((seen[0]["status"], seen[0]["selected"]), ("uncertain", None))    # variants only: review
        self.assertNotIn("STUDIOaaaa4", [c["video_id"] for c in seen[0]["candidates"]])

    def test_cancelled_at_entry_does_no_work(self):
        tracks = [{"title": "Song %d" % n, "artists": ["Band"], "duration_ms": 1000, "spotify_id": ""} for n in range(3000)]
        matcher = ytmusic.Matcher(self.dir, self.search)
        with patch.object(matcher.store, "many", side_effect=AssertionError("store read after cancel")), \
                patch("ytmusic.key", side_effect=AssertionError("work after cancel")):
            started = time.monotonic()
            seen, summary = self.run_match(matcher, tracks, cancelled=lambda: True)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual((seen, summary["searched"], summary["cancelled"], self.search.queries), ({}, 0, True, []))
        # cancelled after the cache pass, before workers start
        answers = iter([False, True])
        seen, summary = self.run_match(matcher, tracks[:5], cancelled=lambda: next(answers, True))
        self.assertEqual((seen, summary["searched"], summary["cancelled"], self.search.queries), ({}, 0, True, []))

    def test_workers_are_bounded(self):
        self.assertEqual(ytmusic.Matcher(self.dir, self.search, workers=50).workers, 4)
        self.assertEqual(ytmusic.Matcher(self.dir, self.search, workers=0).workers, 1)
        lock, state = threading.Lock(), {"now": 0, "peak": 0}

        def slow(query):
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.02)
            with lock:
                state["now"] -= 1
            return []

        tracks = [{"title": "Song %d" % n, "artists": ["Band"], "duration_ms": 1000 * n, "spotify_id": ""} for n in range(1, 25)]
        seen, _ = self.run_match(ytmusic.Matcher(self.dir, slow, workers=2), tracks)
        self.assertEqual(len(seen), 24)
        self.assertLessEqual(state["peak"], 2)

    def test_throughput_and_peak_concurrency(self):
        lock, state = threading.Lock(), {"now": 0, "peak": 0, "calls": 0}

        def search(query):
            with lock:
                state["now"] += 1
                state["calls"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.02)
            with lock:
                state["now"] -= 1
            title = query.split("Band ", 1)[1]
            return [song("A%010d" % int(title.rsplit(" ", 1)[1]), title, "Band", 200)]

        tracks = [{"title": "Song %d" % n, "artists": ["Band"], "duration_ms": 200000, "spotify_id": ""} for n in range(60)]
        matcher = ytmusic.Matcher(self.dir, search, workers=3)
        started = time.monotonic()
        seen, summary = self.run_match(matcher, tracks)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.5)                       # 60 x 20 ms over 3 workers is about 0.4 s
        self.assertEqual((len(seen), state["calls"], summary["searched"]), (60, 60, 60))
        self.assertLessEqual(state["peak"], 3)
        self.assertGreaterEqual(state["peak"], 2)
        self.assertEqual({result["status"] for result in seen.values()}, {"matched"})
        self.assertLessEqual(ytmusic.POLITE_DELAY, 0.2)
        self.assertEqual(matcher.lookup(tracks[59]), seen[59])   # batched cache writes are flushed

    def test_cancel_mid_run_then_resume_with_known(self):
        tracks = [{"title": "Glass Harbor %d" % n, "artists": ["The Paper Lanterns"], "duration_ms": 201000,
                   "spotify_id": "Zy%020d" % n} for n in range(12)]
        calls = []

        def search(query):
            calls.append(query)
            time.sleep(0.02)
            return [song("STUDIOaaa%02d" % int(query.rsplit(" ", 1)[1]), query.split("Lanterns ", 1)[1])]

        seen = {}
        matcher = ytmusic.Matcher(self.dir, search, workers=1)
        started = time.monotonic()
        summary = matcher.match(tracks, seen.__setitem__, cancelled=lambda: len(seen) >= 3)
        self.assertLess(time.monotonic() - started, 5)
        self.assertTrue(summary["cancelled"])
        self.assertGreaterEqual(len(seen), 3)
        self.assertLess(len(seen), len(tracks))
        self.assertEqual(summary["done"], len(seen))
        for index, result in seen.items():
            self.assertEqual(result["status"], "matched")
            self.assertEqual(matcher.lookup(tracks[index]), result)     # finished work is cached
        done = len(calls)
        known = {result["key"]: result for result in seen.values()}
        rest, summary = self.run_match(ytmusic.Matcher(self.dir, search), tracks, known=known)
        self.assertEqual(sorted(rest), list(range(12)))
        self.assertFalse(summary["cancelled"])
        self.assertLessEqual(len(calls), 12)
        self.assertGreater(len(calls), done - 1)
        for index, result in seen.items():
            self.assertEqual(rest[index], result)

    def test_cancel_during_backoff_is_quick(self):
        def limited(query):
            raise RuntimeError("HTTP 429")

        seen = {}
        flag = threading.Event()
        timer = threading.Timer(0.3, flag.set)
        timer.start()
        self.addCleanup(timer.cancel)
        started = time.monotonic()
        summary = ytmusic.Matcher(self.dir, limited).match([TRACKS["harbor"], TRACKS["kites"]], seen.__setitem__, cancelled=flag.is_set)
        self.assertLess(time.monotonic() - started, 4)
        self.assertTrue(summary["cancelled"])
        self.assertEqual(seen, {})
        self.assertIsNone(ytmusic.Matcher(self.dir, self.search).lookup(TRACKS["harbor"]))

    def test_cancelled_before_start_reports_nothing(self):
        seen, summary = self.run_match(ytmusic.Matcher(self.dir, self.search), [TRACKS["harbor"]], cancelled=lambda: True)
        self.assertEqual((seen, summary["cancelled"], self.search.queries), ({}, True, []))

    def test_callback_failure_propagates_and_stops(self):
        def explode(index, result):
            raise KeyError("stop")

        with self.assertRaises(KeyError):
            ytmusic.Matcher(self.dir, self.search).match([TRACKS["harbor"], TRACKS["kites"]], explode)

    def test_empty_playlist(self):
        seen, summary = self.run_match(ytmusic.Matcher(self.dir), [])
        self.assertEqual((seen, summary["total"]), ({}, 0))


class Dependency(Base):
    def test_missing_dependency_is_a_clear_error_before_any_work(self):
        seen = {}
        with patch("ytmusic.available", lambda: False):
            matcher = ytmusic.Matcher(self.dir)
            with self.assertRaises(ValueError) as caught:
                matcher.match([TRACKS["harbor"]], seen.__setitem__)
            self.assertIn("python-ytmusicapi", str(caught.exception))
            self.assertIn("pip install ytmusicapi", str(caught.exception))
            self.assertEqual(seen, {})
            # corrections and cache still work without the package
            matcher.store.set_correction(ytmusic.key(TRACKS["harbor"]), ytmusic.parse_link("https://youtu.be/STUDIOaaaa4"))
            matcher.match([TRACKS["harbor"]], seen.__setitem__)
            self.assertEqual(seen[0]["candidates"][0]["video_id"], "STUDIOaaaa4")

    def test_default_search_is_lazy_small_and_unauthenticated(self):
        made = []

        class Fake:
            def __init__(self, *args, **options):
                made.append((args, options))

            def search(self, query, **options):
                made.append((query, options))
                return RESULTS["harbor"]

        module = type(sys)("ytmusicapi")
        module.YTMusic = Fake
        with patch.dict(sys.modules, {"ytmusicapi": module}), patch("ytmusic.available", lambda: True):
            seen, _ = self.run_match(ytmusic.Matcher(self.dir, workers=1), [TRACKS["harbor"]])
        self.assertEqual(seen[0]["candidates"][0]["video_id"], "STUDIOaaaa4")
        self.assertEqual(made[0], ((), {}))
        self.assertEqual(made[1], ("The Paper Lanterns Glass Harbor", {"filter": "songs", "limit": ytmusic.REQUEST_LIMIT}))
        self.assertEqual((ytmusic.REQUEST_LIMIT, ytmusic.RANK_POOL), (3, 8))
        self.assertEqual(len(made), 2)

    def test_module_works_when_import_is_blocked(self):
        code = (
            "import builtins, sys, tempfile\n"
            "real = builtins.__import__\n"
            "def guard(name, *a, **k):\n"
            "    if name.split('.')[0] in ('ytmusicapi', 'requests', 'yt_dlp', 'jobs', 'batch', 'download'):\n"
            "        raise ImportError('blocked ' + name)\n"
            "    return real(name, *a, **k)\n"
            "builtins.__import__ = guard\n"
            "import ytmusic\n"
            "assert 'ytmusicapi' not in sys.modules\n"
            "t = {'title': 'Glass Harbor', 'artists': ['The Paper Lanterns'], 'duration_ms': 201000, 'spotify_id': ''}\n"
            "r = [{'videoId': 'STUDIOaaaa4', 'title': 'Glass Harbor', 'artists': [{'name': 'The Paper Lanterns'}], 'duration_seconds': 201}]\n"
            "assert ytmusic.classify(ytmusic.rank(t, r)) == ('matched', 1.0)\n"
            "d = tempfile.mkdtemp(dir=sys.argv[1])\n"
            "m = ytmusic.Matcher(d, search=lambda q: r)\n"
            "out = {}\n"
            "m.match([t], out.__setitem__)\n"
            "assert out[0]['status'] == 'matched' and m.lookup(t) == out[0]\n"
            "assert ytmusic.Store(d).correction(out[0]['key']) is None\n"
            "broken = ytmusic.Matcher(tempfile.mkdtemp(dir=sys.argv[1]))\n"            "ytmusic.available = lambda: False\n"
            "try:\n"
            "    broken.match([t], out.__setitem__)\n"
            "    raise SystemExit('no install hint')\n"
            "except ValueError as error:\n"
            "    assert 'python-ytmusicapi' in str(error)\n"

            "ytmusic.available = lambda: True\n"
            "broken.match([t], out.__setitem__)\n"
            "print(out[0]['status'], out[0].get('error'))\n"
            "assert 'ytmusicapi' not in sys.modules\n"
        )
        root = str(Path(ytmusic.__file__).parent)
        done = subprocess.run([sys.executable, "-c", code, str(self.home)], cwd=root, capture_output=True, text=True,
                              timeout=60, env=dict(os.environ, PYTHONPATH=root))
        self.assertEqual(done.returncode, 0, done.stderr)
        # installed but unimportable: a fixed per-track error, no network
        self.assertEqual(done.stdout.strip(), "error Search unavailable")

    def test_source_never_touches_the_downloader(self):
        source = Path(ytmusic.__file__).read_text(encoding="utf-8")
        for word in ("import jobs", "import batch", "import download", "import engine", "yt_dlp", "subprocess", "urlopen"):
            self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
