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

    def test_invalid_options(self):
        for options in [
            {"mode": "shell"}, {"quality": 50000}, {"fps": "3.5"}, {"fragments": 17},
            {"retries": "-1"}, {"rate": "1M\n"}, {"playlist": "true"}, {"raw_args": "--exec"},
            {"headers": {"Cookie": "bad"}}, {"headers": {"X-Test": "ok\r\nHost: other"}},
            {"dest": "../foo"}, {"archive": "file"}, {"filename": "../bad.%(ext)s"},
            {"browser": "chrome", "profile": "work::all"}, {"browser": "chrome:bad"},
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
            args = build_args(URL, {"mode": mode, "languages": "en,hi", "sub_format": "ass"})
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

    def test_subscription(self):
        args = build_args(URL, {"playlist": True, "playlist_items": "1:30", "min_duration": 60,
                                 "archive": "/tmp/seen", "title_contains": "A&B", "dateafter": "20250101"})
        self.assertEqual(flag(args, "--download-archive"), "/tmp/seen")
        self.assertEqual(flag(args, "--match-filters"), r'title*="A\&B" & duration>=60')
        self.assertEqual(flag(args, "--playlist-items"), "1:30")

    @unittest.skipUnless(shutil.which("yt-dlp"), "yt-dlp unavailable")
    def test_offline_format_selection(self):
        info = self.root / "example.json"
        info.write_text(json.dumps({"id": "stub", "title": "Stub", "extractor": "generic",
            "webpage_url": URL, "formats": [
                dict(format_id="137", url=URL, ext="mp4", height=1080, vcodec="avc1", acodec="none"),
                dict(format_id="140", url=URL, ext="m4a", vcodec="none", acodec="aac"),
                dict(format_id="22", url=URL, ext="mp4", height=720, vcodec="avc1", acodec="aac")
            ]}))
        for opts, expected in [({"format_id":"137"}, "137+140"), ({"quality":"720"}, "22")]:
            flags = build_args(URL, opts)[:-2]
            process = subprocess.run(["yt-dlp", *flags, "--load-info-json", str(info),
                                      "--simulate", "--print", "format_id"],
                                     capture_output=True, timeout=20, text=True)
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertEqual(process.stdout.strip(), expected)
