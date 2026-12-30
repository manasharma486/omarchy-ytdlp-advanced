"""Options that name a file on disk, and the clipboard helper measured against the panel's own filter."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import download
from download import build_args, inspect_args


ROOT = Path(__file__).resolve().parents[1]
URL = "https://example.invalid/watch?v=1"


def following(args, flag):
    """Every value that follows the flag, in order."""
    return [args[i + 1] for i, item in enumerate(args) if item == flag]


class FilesNamedByOptions(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = self.home / "state"
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "XDG_STATE_HOME": str(self.state)}))
        self.enterContext(patch.object(download.shutil, "which", return_value=None))
        self.file = self.home / "real.txt"
        self.file.write_text("# Netscape HTTP Cookie File\n")
        self.folder = self.home / "folder"
        self.folder.mkdir()
        (self.home / "link").symlink_to(self.file)
        (self.home / "dangling").symlink_to(self.home / "gone")
        (self.home / "loop").symlink_to(self.home / "loop")
        (self.home / "folder-link").symlink_to(self.folder)
        os.mkfifo(self.home / "pipe")
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(str(self.home / "socket"))

    def test_cookie_file_is_one_existing_regular_file(self):
        for build in (build_args, inspect_args):
            args = build(URL, {"cookies_file": f" {self.file} "})
            self.assertEqual(following(args, "--cookies"), [str(self.file)])
            self.assertNotIn("--cookies-from-browser", args)
        # A cookie file signs the request in, so the transfer is as careful as with a browser.
        args = build_args(URL, {"cookies_file": str(self.file), "fragments": 16, "sleep": 0, "speed": "turbo"})
        self.assertEqual((following(args, "-N"), following(args, "--sleep-interval")), (["2"], ["5"]))
        self.assertNotIn("--downloader", args)
        # A file reached through a linked folder is still that one file.
        (self.folder / "inner.txt").write_text("")
        inner = str(self.home / "folder-link/inner.txt")
        self.assertEqual(following(build_args(URL, {"cookies_file": inner}), "--cookies"), [inner])
        for name in ("link", "dangling", "loop", "folder", "folder-link", "pipe", "socket", "missing.txt",
                     "real.txt/x"):
            for build in (build_args, inspect_args):
                with self.subTest(name=name, build=build.__name__), self.assertRaises(ValueError):
                    build(URL, {"cookies_file": str(self.home / name)})
        for value in (f"{self.file}/", "real.txt", "./real.txt", "~/real.txt", "$HOME/real.txt", "/dev/null", "/dev/stdin",
                      "/proc/self/environ/", f"file://{self.file}", f"{self.file}\n", f"{self.file}\x00", 1, True,
                      [str(self.file)], {"path": str(self.file)}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                build_args(URL, {"cookies_file": value})
        # One way to sign in at a time, and a profile only with its browser.
        for options in ({"browser": "firefox", "cookies_file": str(self.file)}, {"profile": "Work"},
                        {"profile": "Work", "cookies_file": str(self.file)}, {"browser": "", "profile": "Work"},
                        {"browser": "safari"}, {"browser": "firefox:Work"}, {"browser": "Firefox"}):
            for build in (build_args, inspect_args):
                with self.subTest(options=options, build=build.__name__), self.assertRaises(ValueError):
                    build(URL, options)
        args = build_args(URL, {"browser": "chrome", "profile": " Profile 1 "})
        self.assertEqual(following(args, "--cookies-from-browser"), ["chrome:Profile 1"])

    def test_archive_is_a_regular_file_or_not_there_yet(self):
        fresh = str(self.home / "archive.txt")
        for path in (fresh, str(self.file), str(self.home / "folder-link/archive.txt")):
            with self.subTest(path=path):
                self.assertEqual(following(build_args(URL, {"archive": path}), "--download-archive"), [path])
                # Looking at a link never records it.
                self.assertNotIn("--download-archive", inspect_args(URL, {"archive": path}))
        self.assertFalse(Path(fresh).exists())
        for name in ("link", "dangling", "loop", "folder", "folder-link", "pipe", "socket"):
            for build in (build_args, inspect_args):
                with self.subTest(name=name, build=build.__name__), self.assertRaises(ValueError):
                    build(URL, {"archive": str(self.home / name)})
        for value in ("archive.txt", "~/archive.txt", "$HOME/archive.txt", "/dev/null", "/", f"{fresh}\n", 1, True,
                      [fresh]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                build_args(URL, {"archive": value})

    def test_only_a_rule_archive_follows_a_job_without_media(self):
        root = self.state / "madn.ytdlp"
        root.mkdir(parents=True)
        rule = str(root / "archive-0123456789abcdef.txt")
        user = str(self.home / "archive.txt")
        for mode in ("subtitles", "transcript", "thumbnail", "metadata"):
            with self.subTest(mode=mode):
                # A user's archive would mark the video as done although only its subtitles were fetched.
                self.assertNotIn("--download-archive", build_args(URL, {"mode": mode, "archive": user}))
                args = build_args(URL, {"mode": mode, "archive": rule})
                self.assertEqual(following(args, "--download-archive"), [rule])
                self.assertIn("--force-write-archive", args)
        for mode in ("video", "video-only", "audio"):
            with self.subTest(mode=mode):
                for path in (user, rule):
                    args = build_args(URL, {"mode": mode, "archive": path})
                    self.assertEqual(following(args, "--download-archive"), [path])
                    self.assertNotIn("--force-write-archive", args)
        # Only the exact name inside the exact state folder is a rule archive.
        (root / "sub").mkdir()
        for path in (root / "archive-0123456789abcdeg.txt", root / "archive-0123456789abcde.txt",
                     root / "archive-0123456789ABCDEF.txt", root / "archive-0123456789abcdef.txt.bak",
                     root / "archive-0123456789abcdef0.txt", root / "sub/archive-0123456789abcdef.txt",
                     root / "sub/../archive-0123456789abcdef.txt",
                     self.home / "madn.ytdlp/archive-0123456789abcdef.txt",
                     self.home / ".local/state/madn.ytdlp/archive-0123456789abcdef.txt",
                     root / "archive-\uff10123456789abcdef.txt"):
            with self.subTest(path=str(path)):
                args = build_args(URL, {"mode": "subtitles", "archive": str(path)})
                self.assertNotIn("--download-archive", args)
                self.assertNotIn("--force-write-archive", args)
        # A rule archive that was replaced by a link is refused like any other.
        (root / "archive-fedcba9876543210.txt").symlink_to(self.file)
        with self.assertRaises(ValueError):
            build_args(URL, {"mode": "subtitles", "archive": str(root / "archive-fedcba9876543210.txt")})
        # Without a state folder of its own the plugin's is under the home folder.
        with patch.dict(os.environ, {"XDG_STATE_HOME": ""}):
            homed = str(self.home / ".local/state/madn.ytdlp/archive-0123456789abcdef.txt")
            self.assertIn("--force-write-archive", build_args(URL, {"mode": "transcript", "archive": homed}))
            self.assertNotIn("--download-archive", build_args(URL, {"mode": "transcript", "archive": rule}))


@unittest.skipUnless(shutil.which("node"), "Node is required to exercise QML JavaScript")
class HelperAndPanelAgree(unittest.TestCase):
    """What json_command.py --paste returns goes through a second filter in Panel.qml, which drops entries
    without a word. Whatever the helper returns must therefore come out of that filter unchanged."""
    LINK = "https://example.invalid/a?b=1&c=2"
    OTHER = "http://example.invalid/b#c"
    # Everything JavaScript's \\s and trim() or Python's split() and isspace() treat as white space.
    SPACES = ("\t\n\v\f\r \x1c\x1d\x1e\x1f\x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
              "\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff\u180e\u200b\u2060")

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        stub = self.home / "wl-paste"
        stub.write_text(f"#!{sys.executable}\nimport os, sys\n"
                        "sys.stdout.buffer.write(open(os.path.dirname(sys.argv[0]) + '/clipboard', 'rb').read())\n")
        stub.chmod(0o700)

    def helper(self, text):
        (self.home / "clipboard").write_bytes(text.encode())
        return subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "--paste"],
            env={"HOME": str(self.home), "PATH": str(self.home)}, timeout=8).decode()

    def panel(self, replies):
        """Run the panel's own statement over each helper reply."""
        qml = (ROOT / "omarchy/Panel.qml").read_text()
        spotify = qml[qml.index("  function isSpotifyUrl(url) {"):]
        spotify = spotify[:spotify.index("\n  }\n") + 5]
        start = qml.index("const links = text.split(")
        statement = qml[start:qml.index("\n", qml.index(".slice(0, ", start))]
        self.assertIn("root.isSpotifyUrl(link)", statement)
        script = (spotify + "\nconst root = {isSpotifyUrl};\n"
                  "const out = JSON.parse(require('node:fs').readFileSync(0, 'utf8')).map(text => {\n"
                  + statement + "\nreturn links;\n});\nprocess.stdout.write(JSON.stringify(out));\n")
        result = subprocess.run(["node", "-e", script], input=json.dumps(replies).encode(),
                                capture_output=True, check=True, timeout=10)
        return json.loads(result.stdout)

    def test_white_space_means_the_same_to_both(self):
        replies = {}
        for space in self.SPACES:
            with self.subTest(space=ascii(space)):
                reply = self.helper(space + self.LINK + space + self.OTHER + space)
                # Only the four plain separators divide links. Any other space refuses the selection:
                # it is neither part of a link nor a separator the panel would see the same way.
                self.assertEqual(reply, f"{self.LINK}\n{self.OTHER}" if space in "\t\n\r " else "")
                replies[space] = reply
        for space, links in zip(replies, self.panel(list(replies.values()))):
            with self.subTest(space=ascii(space)):
                self.assertEqual(links, replies[space].split("\n") if replies[space] else [])

    def test_nothing_the_helper_returns_is_dropped_by_the_panel(self):
        longest = "https://example.invalid/" + "\U0001f600" * 4084
        selections = [
            ["HTTPS://EXAMPLE.invalid/A", "hTtP://example.invalid", "https://example.invalid:/x", "http://[::1]:8080/x"],
            ["https://b\u00fccher.invalid/\u0939\u093f\u0928\u094d\u0926\u0940", "https://example.invalid/e\u0301/\u00e9"],
            ["https://example.invalid/'\"<>{}|^`[]", "https://example.invalid/$(id);`id`&x=--exec"],
            ["https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC", "https://example.invalid/after"],
            [self.LINK, longest, self.OTHER],
            [f"https://example.invalid/{i}" for i in range(700)],
            [self.LINK] * 3,
        ]
        replies = [self.helper("\r\n".join(links)) for links in selections]
        for links, reply in zip(selections, replies):
            self.assertEqual(reply.split("\n"), links[:501])
        for links, kept in zip(selections, self.panel(replies)):
            with self.subTest(first=links[0][:40]):
                self.assertEqual(kept, links[:501])
        # The panel's filter is the second line of defence. Fed directly, it still lets no other entry in.
        hostile = ["ftp://example.invalid/a", "file:///etc/passwd", "javascript:alert(1)", " ", "",
                   "https://", "https://example.invalid/a b", "x https://example.invalid/", longest + "\U0001f600",
                   "spotify:album:4uLU6hMCjMI75M1A2tKUQC", "https://example.invalid/\u2028x"]
        self.assertEqual(self.panel(["\n".join(hostile)]), [[]])


if __name__ == "__main__":
    unittest.main()
