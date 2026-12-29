import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from download import build_args, inspect_args


URL = "https://example.org/watch?id=1&title=$HOME"


def flag(args, key):
    return args[args.index(key) + 1]


class DownloadOptions(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        env = patch.dict(os.environ, {"HOME": home.name, **{
            f"XDG_{name}_HOME": home.name for name in ("STATE", "CONFIG", "CACHE", "DATA")}})
        env.start()
        self.addCleanup(env.stop)

    def test_defaults_and_inspection(self):
        for builder in (build_args, inspect_args):
            args = builder(URL, {})
            self.assertIn("--ignore-config", args)
            self.assertIn("--no-plugin-dirs", args)
            self.assertIn("--no-playlist", args)
            self.assertEqual(args[-2:], ["--", URL])
        args = inspect_args(URL, {"playlist": True})
        self.assertIn("--simulate", args)
        self.assertIn("--dump-single-json", args)
        self.assertNotIn("--paths", args)
        self.assertEqual(flag(args, "--playlist-items"), "1")

    def test_bad_url(self):
        for value in ["file:///etc/passwd", "--exec", "http://", "http://a:65536",
                      "https://user:pass@example.org", "https://a\r b", "http://bad\\host", None]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                build_args(value, {})

    def test_spotify_sources_never_become_downloader_arguments(self):
        for url in ("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M",
                    "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC?si=1",
                    "https://open.spotify.com/album/1", "https://open.spotify.com/intl-de/artist/1",
                    "http://OPEN.Spotify.com./episode/1", "https://spotify.link/abc", "https://spotify.com/x",
                    "https://podcasters.spotify.com/pod/show/x", "spotify:track:4uLU6hMCjMI75M1A2tKUQC",
                    " Spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"):
            for build in (build_args, inspect_args):
                with self.subTest(url=url, build=build.__name__):
                    with self.assertRaisesRegex(ValueError, "Spotify links cannot be downloaded.*Exportify"):
                        build(url, {"mode": "audio"})
        # Only the host decides. A mention elsewhere in a link is no reason to refuse it.
        for url in ("https://example.org/open.spotify.com/track/1", "https://notspotify.com/a",
                    "https://example.org/?from=https://open.spotify.com/track/1"):
            self.assertEqual(build_args(url, {})[-1], url)

    def test_invalid_options(self):
        for options in [
            {"mode": "shell"}, {"quality": 50000}, {"fps": "3.5"}, {"fragments": 17},
            {"retries": "-1"}, {"rate": "1M\n"}, {"playlist": "true"}, {"raw_args": "--exec"},
            {"headers": {"Cookie": "bad"}}, {"headers": {"X-Test": "ok\r\nHost: other"}},
            {"dest": "../foo"}, {"archive": "file"}, {"filename": "../bad.%(ext)s"},
            {"browser": "chrome", "profile": "work::all"}, {"browser": "chrome:bad"},
            {"section": "15-10"}, {"section": "2:80-5:00"}, {"playlist": True, "playlist_items": "1-4:2"},
            {"section": "0-10", "duration": 5}, {"playlist": True, "playlist_items": "*"},
            {"mode": "subtitles", "languages": "(a+)+"}, {"duration": -1}, {"engine": "/bin/sh"},
            {"url": "ignored"}, {"speed": ["turbo"]}, {"cookies_file": str(self.root)}
        ]:
            for builder in (build_args, inspect_args):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    builder(URL, options)

    @patch("download.shutil.which", return_value=None)
    def test_fallback_recovery(self, which):
        args = build_args(URL, {"speed": "turbo"})
        self.assertNotIn("--downloader", args)
        self.assertEqual(flag(args, "-N"), "8")
        args = build_args(URL, {"speed": "recovery", "retries": "infinite"})
        self.assertEqual(flag(args, "--http-chunk-size"), "1M")
        self.assertEqual(flag(args, "--throttled-rate"), "100K")
        self.assertEqual(flag(args, "--fragment-retries"), "infinite")
        self.assertIn("--continue", args)

    @patch("download.shutil.which", side_effect=lambda n: None if n == "deno" else "/bin/" + n)
    def test_acceleration_and_auth(self, which):
        args = build_args(URL, {"speed": "turbo"})
        self.assertIn("http,https:aria2c", args)
        self.assertIn("dash,m3u8:native", args)
        self.assertIn("-x 16", flag(args, "--downloader-args"))
        self.assertEqual(flag(args, "--js-runtimes"), "node:/bin/node")
        args = build_args(URL, {"speed": "turbo", "browser": "chrome", "profile": "Profile 2"})
        self.assertNotIn("--downloader", args)
        self.assertEqual(flag(args, "-N"), "2")
        self.assertEqual(flag(args, "--cookies-from-browser"), "chrome:Profile 2")
        self.assertEqual(flag(args, "--sleep-interval"), "5")

    def test_captions(self):
        for mode in ("subtitles", "transcript"):
            args = build_args(URL, {"mode": mode, "languages": "en, hi", "sub_format": "ass"})
            self.assertIn("--skip-download", args)
            self.assertIn("--write-subs", args)
            self.assertIn("--write-auto-subs", args)
            self.assertEqual(flag(args, "--sub-langs"), "en,hi")
            self.assertEqual(flag(args, "--convert-subs"), "vtt" if mode == "transcript" else "ass")
        args = build_args(URL, {"mode": "subtitles", "sub_source": "manual", "languages": "all"})
        self.assertNotIn("--write-auto-subs", args)
        self.assertEqual(flag(args, "--sub-langs"), "all,-live_chat")

    def test_media_and_time_ranges(self):
        args = build_args(URL, {"quality": "720", "container": "mkv", "codec": "av1", "fps": 60,
                                 "section": "0-10,02:10-inf", "embed_subs": True})
        self.assertIn("height<=?720", flag(args, "-f"))
        self.assertEqual(flag(args, "-S"), "vcodec:av1,fps:60")
        self.assertIn("*02:10-inf", args)
        self.assertIn("--embed-subs", args)
        args = build_args(URL, {"mode": "audio", "audio_format": "mp3", "audio_bitrate": 320})
        self.assertEqual(flag(args, "--audio-quality"), "320K")
        self.assertIn("-x", args)
        args = build_args(URL, {"live": True, "wait_for_video": 90, "duration": 3600})
        self.assertEqual(flag(args, "--download-sections"), "*0-3600")

    def test_supplementary_subscription(self):
        path = self.root / "madn.ytdlp" / "archive-12345678abcdef09.txt"
        for mode in ("subtitles", "transcript", "metadata", "thumbnail"):
            args = build_args(URL, {"mode": mode, "playlist": True, "archive": str(path)})
            self.assertEqual(flag(args, "--download-archive"), str(path))
            self.assertIn("--force-write-archive", args)

    def test_subscription(self):
        args = build_args(URL, {"playlist": True, "playlist_items": "1:30", "min_duration": 60,
                                 "archive": "/tmp/seen", "title_contains": "A&B", "dateafter": "20250101"})
        self.assertEqual(flag(args, "--download-archive"), "/tmp/seen")
        self.assertEqual(flag(args, "--match-filters"), r'title*="A\&B" & duration>=60')
        self.assertEqual(flag(args, "--playlist-items"), "1:30")

    def test_media_guardrails(self):
        for opts in ({"mode": "audio", "normalize": True},
                     {"mode": "audio", "audio_format": "wav", "embed_thumbnail": True},
                     {"container": "webm", "embed_thumbnail": True},
                     {"container": "webm", "codec": "h264"}, {"container": "mov", "codec": "av1"},
                     {"title_contains": "test\\"}, {"live_from_start": True, "duration": 120},
                     {"live_from_start": True, "section": "1-2"}):
            with self.subTest(options=opts), self.assertRaises(ValueError):
                build_args(URL, opts)
        args = build_args(URL, {"embed_subs": True, "dynamic_range": "hdr"})
        self.assertEqual(flag(args, "--remux-video"), "mkv")
        self.assertEqual(flag(args, "-S"), "hdr:dv")
        webm = build_args(URL, {"embed_subs": True, "container": "webm"})
        self.assertEqual(flag(webm, "--convert-subs"), "vtt")
        self.assertIn("opus", flag(webm, "-f"))
        for opts in ({"duration": 15}, {"section":"0-5,6-10","filename":"%(id)s.%(ext)s"}):
            self.assertIn("%(section_start)s", flag(build_args(URL, opts), "--output"))
        for mode in ("subtitles", "transcript", "thumbnail", "metadata"):
            self.assertNotIn("--download-archive", build_args(URL, {"mode": mode, "archive": "/tmp/a"}))

    @unittest.skipUnless(shutil.which("yt-dlp"), "yt-dlp unavailable")
    def test_organized_folder_stays_inside_destination(self):
        info = self.root / "example.json"
        info.write_text(json.dumps({"id": "abc", "ext": "mp4", "title": "Example", "url": URL,
                                    "webpage_url": URL, "extractor": "generic", "channel": "..",
                                    "uploader": "..", "playlist_title": ".."}))
        for organize in ("channel", "playlist"):
            flags = build_args(URL, {"dest": str(self.root), "organize": organize})[:-2]
            process = subprocess.run(["yt-dlp", *flags, "--load-info-json", str(info),
                                      "--simulate", "--print", "filename"],
                                     capture_output=True, timeout=20, text=True)
            self.assertEqual(process.returncode, 0, process.stderr)
            output = Path(process.stdout.strip()).resolve()
            self.assertEqual(output.parent.parent, self.root)

    @unittest.skipUnless(shutil.which("yt-dlp"), "yt-dlp unavailable")
    def test_offline_format_selection(self):
        info = self.root / "example.json"
        info.write_text(json.dumps({"id": "stub", "title": "Stub", "extractor": "generic",
            "webpage_url": URL, "formats": [
                dict(format_id="137", url=URL, ext="mp4", height=1080, vcodec="avc1", acodec="none"),
                dict(format_id="140", url=URL, ext="m4a", vcodec="none", acodec="aac"),
                dict(format_id="22", url=URL, ext="mp4", height=720, vcodec="avc1", acodec="aac")
            ]}))
        for opts, expected in [({"format_id":"137"}, "137+140"), ({"quality":"720"}, "22"), ({"audio_language":"hi"}, "137+140"), ({"container":"mov"}, "137+140")]:
            flags = build_args(URL, opts)[:-2]
            process = subprocess.run(["yt-dlp", *flags, "--load-info-json", str(info),
                                      "--simulate", "--print", "format_id"],
                                     capture_output=True, timeout=20, text=True)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(process.stdout.strip(), expected)
