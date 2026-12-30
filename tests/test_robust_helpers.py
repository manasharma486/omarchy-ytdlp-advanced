"""Edge cases of the bounded helpers: clipboard links, CLI arguments, downloader flags, site settings."""
import concurrent.futures
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import download
from download import build_args, inspect_args
import extras
import json_command
import main
import preferences as prefs


ROOT = Path(__file__).resolve().parents[1]
URL = "https://example.invalid/watch?v=1"

# Every flag download.py may emit. A value follows the first group, never the second.
VALUE_FLAGS = frozenset("""
--socket-timeout --js-runtimes --cookies-from-browser --cookies --proxy --referer --user-agent
--add-headers --paths --output -N --retries --fragment-retries --retry-sleep --limit-rate
--max-filesize --http-chunk-size --throttled-rate --downloader --downloader-args --sleep-requests
--sleep-subtitles --sleep-interval --max-sleep-interval --playlist-items --download-archive
--max-downloads --dateafter --datebefore --match-filters --wait-for-video --download-sections
--sub-langs --sub-format --convert-subs -f --audio-format --audio-quality -S --merge-output-format
--remux-video --sponsorblock-mark --sponsorblock-remove
""".split())
PLAIN_FLAGS = frozenset("""
--ignore-config --no-plugin-dirs --no-colors --yes-playlist --no-playlist --no-overwrites
--force-overwrites --continue --abort-on-unavailable-fragments --force-write-archive
--playlist-reverse --live-from-start --write-subs --write-auto-subs --embed-subs --skip-download
--ignore-no-formats-error --write-thumbnail --write-info-json --clean-info-json -x
--embed-metadata --embed-thumbnail --embed-chapters --split-chapters --dump-single-json --simulate
""".split())


def values(args):
    """Check the argument grammar and return {flag: [values]}. Anything else is an injected argument."""
    if args[-2] != "--":
        raise AssertionError(f"The link is not the only positional argument: {args[-3:]}")
    found, rest = {}, iter(args[:-2])
    for item in rest:
        if item in VALUE_FLAGS:
            value = next(rest)
            # The downloader would swallow it as the value, but one typo in a flag name later it is a flag.
            if value.startswith("-"):
                raise AssertionError(f"{item} got the flag-like value {value!r}")
            found.setdefault(item, []).append(value)
        elif item not in PLAIN_FLAGS:
            raise AssertionError(f"Unexpected downloader argument {item!r}")
    return found


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def wait_dead(*pids):
    deadline = time.monotonic() + 4
    while any(alive(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(.02)
    return not any(alive(pid) for pid in pids)


class PasteEdges(unittest.TestCase):
    LINK = "https://example.invalid/clip?t=1&x=2"

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home)}))

    def run_stub(self, body):
        # Only this disposable executable is on PATH. Never ask the real compositor.
        stub = self.home / "wl-paste"
        stub.write_text(f"#!{sys.executable}\nimport os, signal, sys, time\n"
                        "assert sys.argv[1:] == ['--no-newline', '--type', 'text']\n" + body)
        stub.chmod(0o700)
        return subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "--paste"],
            env={"HOME": str(self.home), "PATH": str(self.home)}, timeout=8)

    def paste(self, data):
        if not isinstance(data, bytes):
            data = data.encode()
        (self.home / "clipboard").write_bytes(data)
        return self.run_stub("sys.stdout.buffer.write(open(os.path.dirname(sys.argv[0]) + '/clipboard', 'rb').read())")

    def test_clipboard_budget_is_exact(self):
        links = [f"https://example.invalid/{i:04}" for i in range(40)]
        text = "\n".join(links)
        fits = text + " " * (json_command.MAX_CLIPBOARD - len(text))
        self.assertEqual(len(fits.encode()), json_command.MAX_CLIPBOARD)
        self.assertEqual(self.paste(fits).decode().split("\n"), links)
        # One byte more is a selection that was cut off somewhere. Nothing of it is used.
        self.assertEqual(self.paste(fits + " "), b"")
        self.assertEqual(self.paste(" " + fits), b"")

    def test_character_split_across_reads_is_put_together(self):
        links = ["https://example.invalid/caf\u00e9", "https://example.invalid/\u2713/\U0001f600"]
        (self.home / "clipboard").write_bytes("\r\n".join(links).encode())
        result = self.run_stub(
            "for byte in open(os.path.dirname(sys.argv[0]) + '/clipboard', 'rb').read():\n"
            "    os.write(1, bytes([byte])); time.sleep(.001)\n")
        self.assertEqual(result.decode().split("\n"), links)

    def test_clipboard_tool_ended_by_a_signal_yields_nothing(self):
        for body in ("os.kill(os.getpid(), signal.SIGKILL)", "os.kill(os.getpid(), signal.SIGTERM)",
                     "os.close(1); sys.exit(3)"):
            with self.subTest(body=body):
                self.assertEqual(self.run_stub(f"print('{self.LINK}', flush=True); {body}"), b"")

    def test_link_length_is_counted_as_the_panel_counts_it(self):
        # The panel drops a link above 8192 UTF-16 units. A selection with one is refused whole here,
        # or a batch would lose that link without a word.
        fits = "https://example.invalid/" + "\U0001f600" * 4084
        long = fits + "\U0001f600"
        self.assertEqual(len(fits.encode("utf-16-le")) // 2, 8192)
        self.assertLess(len(long), 8192)
        self.assertEqual(self.paste(fits), fits.encode())
        self.assertEqual(self.paste(f"{self.LINK}\n{fits}\n{self.LINK}").decode().split("\n"),
                         [self.LINK, fits, self.LINK])
        self.assertEqual(self.paste(long), b"")
        self.assertEqual(self.paste(f"{self.LINK}\n{long}\n{self.LINK}"), b"")

    def test_every_returned_link_is_one_the_queue_accepts(self):
        accepted = ["HTTPS://EXAMPLE.invalid/A", "https://example.invalid:/x", "http://[::1]:8080/x",
                    "https://example.invalid:65535/", "https://-x.invalid/", "https://%65xample.invalid/",
                    "https://example.invalid/a;b,c|d", "https://example.invalid/$HOME/`id`/$(id)",
                    "https://example.invalid/--exec", "https://b\u00fccher.invalid/\u0939\u093f"]
        result = self.paste("\n".join(accepted)).decode().split("\n")
        self.assertEqual(result, accepted)
        for link in result:
            with self.subTest(link=link):
                with patch.object(sys, "argv", ["main.py", "add", link]):
                    self.assertEqual(main.parse_args()["url"], link)
                self.assertEqual(values(build_args(link, {}))["--paths"], [str(Path.home() / "Downloads")])
                self.assertEqual(build_args(link, {})[-1], link)
        # Invisible characters, other digits and other schemes never get through, and take the list with them.
        for bad in ("https://example.invalid\u200b/", "https://exa\u00admple.invalid/", "https://example.invalid/\u2066a",
                    "https://example.invalid:\u0663/", "https://example.invalid:+80/", "https://example.invalid:-1/",
                    "https://example.invalid:65536/", "https://?x", "https://#x", "https://:80/",
                    "http:/example.invalid/a", "https:example.invalid", "spotify:track:4uLU6hMCjMI75M1A2tKUQC",
                    "--exec", "-", "data:text/plain,https://example.invalid/", b"https://example.invalid/\xed\xa0\x80",
                    b"https://example.invalid/\xc0\xaf", b"https://example.invalid/\xe2\x82"):
            with self.subTest(bad=bad):
                raw = bad if isinstance(bad, bytes) else bad.encode()
                self.assertEqual(self.paste(self.LINK.encode() + b"\n" + raw + b"\n" + self.LINK.encode()), b"")

    def test_separators_repeats_and_cap_together(self):
        other = self.LINK + "#b"
        self.assertEqual(self.paste(f"\r{self.LINK}\r{other}\r\r\n\t {self.LINK}\r"),
                         f"{self.LINK}\n{other}\n{self.LINK}".encode())
        # The cap counts repeats too: removing them is the batch's work, with its own message.
        batch = int(re.search(r"readonly property int maxLinks: (\d+)", (ROOT / "omarchy/Composer.qml").read_text()).group(1))
        self.assertEqual(self.paste("\r\n".join([self.LINK] * 700)).count(self.LINK.encode()), batch + 1)
        # Exactly what a batch takes is passed whole: the panel then has nothing to announce.
        self.assertEqual(self.paste(" ".join([self.LINK] * batch)).count(self.LINK.encode()), batch)
        # A literal "\n" typed into a link is a backslash, never a separator.
        self.assertEqual(self.paste(self.LINK + "\\n" + other), b"")


class HelperSupervision(unittest.TestCase):
    """json_command.py runs the helper next to it. Here that is a stand-in in a disposable folder."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copy(ROOT / "json_command.py", self.home / "json_command.py")

    def helper(self, body, name="main.py"):
        (self.home / name).write_text("import os, subprocess, sys, time\n"
                                      "here = os.path.dirname(os.path.abspath(__file__))\n" + body)

    def command(self, *args, deadlines=None, **kwargs):
        code = ("import sys, json_command\n"
                f"json_command.DEADLINES.update({deadlines or {}!r})\n"
                "json_command.main(*sys.argv[1:])\n")
        return subprocess.run([sys.executable, "-I", "-S", "-c",
                               f"import sys; sys.path.insert(0, {str(self.home)!r})\n" + code, *args],
                              env={"HOME": str(self.home), "PATH": str(self.home)},
                              capture_output=True, timeout=20, **kwargs)

    def test_flooding_helper_gives_one_error_and_is_killed(self):
        self.helper("open(here + '/pid', 'w').write(str(os.getpid()))\n"
                    "while True: os.write(1, b'[1,2,3]' * 8192)\n")
        result = self.command("main.py", "list")
        self.assertEqual(json.loads(result.stdout), {"error": f"Helper response exceeded {json_command.MAX_OUTPUT} bytes."})
        self.assertEqual(result.stdout.count(b"\n"), 1)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertTrue(wait_dead(int((self.home / "pid").read_text())))

    def test_deadline_drops_partial_output_and_kills_the_whole_group(self):
        self.helper("child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                    "open(here + '/pids', 'w').write(f'{os.getpid()} {child.pid}')\n"
                    "sys.stdout.write('{\"dest\": \"/partial'); sys.stdout.flush()\n"
                    "if sys.argv[1] == 'folders': time.sleep(60)\n"
                    "print('\"}')\n")
        for command in ("folders", "list"):
            # "list" answers in full and exits, but its descendant keeps the pipe open until the deadline.
            with self.subTest(command=command):
                (self.home / "pids").unlink(missing_ok=True)
                start = time.monotonic()
                result = self.command("main.py", command, "x", deadlines={("main.py", command): .6})
                self.assertLess(time.monotonic() - start, 5)
                self.assertEqual(result.stdout, b'{"error": "Helper timed out."}\n')
                self.assertTrue(wait_dead(*map(int, (self.home / "pids").read_text().split())))

    def test_short_deadline_belongs_to_one_command_of_one_helper(self):
        self.helper("time.sleep(.5)\nprint('{\"ok\": true}')\n", "extras.py")
        # Only the first argument names the command. A later one, or the same word for another helper,
        # must not bring its short deadline along: this reply takes longer than that deadline.
        result = self.command("extras.py", "list", "tick",
                              deadlines={("extras.py", "tick"): .2, ("main.py", "list"): .2})
        self.assertEqual(result.stdout, b'{"ok": true}\n')
        result = self.command("extras.py", "tick", "list", deadlines={("extras.py", "tick"): .2})
        self.assertEqual(result.stdout, b'{"error": "Helper timed out."}\n')

    def test_reply_is_forwarded_byte_for_byte_and_the_helper_gets_no_input(self):
        payload = b'{"error": "caf\xc3\xa9 \xff\xfe"}\r\n\x00tail without newline'
        (self.home / "payload").write_bytes(payload)
        self.helper("assert sys.stdin.read() == ''\n"
                    "assert sys.argv[1:] == ['set', '--', '-x', ''], sys.argv\n"
                    "sys.stderr.write('diagnostic ' * 100000)\n"
                    "sys.stdout.buffer.write(open(here + '/payload', 'rb').read())\n"
                    "sys.exit(3)\n", "preferences.py")
        # The caller has text on its input. The helper must see an empty one, never that text.
        result = self.command("preferences.py", "set", "--", "-x", "", input=b"typed by the caller\n")
        self.assertEqual((result.stdout, result.stderr, result.returncode), (payload, b"", 0))

    def test_only_the_four_helpers_by_exact_name(self):
        self.helper("open(here + '/ran', 'w').write('x')\nprint('{}')\n", "evil.py")
        (self.home / "sub").mkdir()
        for name in ("main.py", "extras.py"):
            self.helper("open(here + '/ran', 'w').write('x')\nprint('{}')\n", name)
        for args in ([], [""], ["evil.py"], ["./main.py"], ["sub/../main.py"], [str(self.home / "main.py")],
                     ["Main.py"], ["main.py "], ["main.py\n"], ["main"], ["main.py/"], ["-c"], ["--paste", "x"],
                     ["--paste", "--paste"], ["json_command.py", "main.py"]):
            with self.subTest(args=args):
                result = self.command(*args)
                self.assertEqual(json.loads(result.stdout), {"error": "Unknown JSON helper."})
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                self.assertFalse((self.home / "ran").exists())
        self.assertEqual(self.command("extras.py").stdout, b"{}\n")
        self.assertTrue((self.home / "ran").exists())
        # A listed helper that is missing gives an empty reply. It is never searched for elsewhere.
        result = self.command("engine.py", "check")
        self.assertEqual((result.stdout, result.returncode), (b"", 0))


class CliArguments(unittest.TestCase):
    """main.py as the panel starts it, with a private state folder and a downloader that only leaves a mark."""

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bin = self.home / "bin"
        self.bin.mkdir()
        for name in ("yt-dlp", "xdg-open"):
            (self.bin / name).write_text(f"#!/bin/sh\necho ran >> '{self.home}/started'\nexit 1\n")
            (self.bin / name).chmod(0o700)
        self.env = {"HOME": str(self.home), "XDG_STATE_HOME": str(self.home / "state"), "PATH": str(self.bin)}

    def cli(self, *args):
        result = subprocess.run([sys.executable, ROOT / "main.py", *args], env=self.env,
                                capture_output=True, timeout=20)
        # One JSON line and no traceback, whatever was sent.
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout.count(b"\n"), 1)
        return result.returncode, json.loads(result.stdout)

    def assert_untouched(self):
        self.assertEqual(self.cli("stats")[1]["total"], 0)
        self.assertFalse((self.home / "started").exists())

    def test_hostile_options_text_is_one_json_error(self):
        payloads = ("[" * 100000, '{"a":' * 25000, '{"quality": ' + "9" * 5000 + "}", '{"quality": NaN}',
                    '{"duration": Infinity}', '{"mode": "audio", "mode": "shell"}', '{"dest": null}',
                    '{"dest": ["/tmp"]}', '{"headers": "X-A: 1"}', '{"headers": {"X-A": {"b": 1}}}', '"{}"', "null",
                    "{}{}", '{"playlist": 1}', '{"fps": 60.0}', '{"quality": true}', '{"--exec": "id"}', "")
        for number, raw in enumerate(payloads):
            for command in (["add", URL], ["inspect", URL])[:2 if number % 4 == 0 else 1]:
                with self.subTest(raw=raw[:40], command=command[0]):
                    code, reply = self.cli(*command, "--options", raw)
                    self.assertEqual(code, 1)
                    self.assertEqual(set(reply) - {"access", "drm"}, {"error"})
                    self.assertTrue(reply["error"])
        self.assert_untouched()

    def test_spotify_links_stop_before_the_queue_and_the_downloader(self):
        # Every other spelling is checked on the builders below; here it is the whole command.
        for link in ("https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC", "https://spotify.link/abc",
                     "https://OPEN.\uff33POTIFY\u3002COM./album/1"):
            for command in ("add", "inspect"):
                with self.subTest(link=ascii(link), command=command):
                    code, reply = self.cli(command, link)
                    self.assertEqual(code, 1)
                    self.assertEqual(reply["error"], download.SPOTIFY_REFUSED)
        self.assert_untouched()

    def test_link_or_folder_that_is_not_text_is_refused_at_once(self):
        # Before, such a job was queued and failed in the worker with a codec message.
        for args in ([b"add", b"https://example.invalid/\xff"], [b"add", b"https://example.invalid/\xed\xa0\x80"],
                     [b"add", URL.encode(), b"--options", b'{"dest": "/tmp/\xff"}'],
                     [b"add", URL.encode(), b"--options", b'{"dest": "/tmp/\\ud800"}'],
                     [b"add", URL.encode(), b"--options", b'{"user_agent": "\\udfff"}'],
                     [b"inspect", b"https://example.invalid/\xfe"]):
            with self.subTest(args=args):
                code, reply = self.cli(*args)
                self.assertEqual(code, 1)
                self.assertRegex(reply["error"], r"^(Invalid (URL|dest|user_agent)|Enter a valid HTTP or HTTPS URL)$")
        self.assert_untouched()

    def test_flags_are_exact_and_links_hold_no_hidden_space(self):
        cases = [["add", URL, "--opt", "{}"], ["add", URL, "--option", "{}"], ["inspect", URL, "--o", "{}"],
                 ["settings", "--opt", "{}"], ["add", "--", "--exec"], ["add", "--options", "{}", "--", "-https://x"],
                 ["add", URL, URL], ["add", URL, "--exec", "id"], ["add", URL, "--options"], ["add"],
                 ["take", "--options", "{}"], ["retry", "a", "--opt", "{}"], ["retry", "a", "--options"], ["clear-queue", "--all"], ["clear-queue", "x"], ["retry", "a", "b"],
                 ["list", "--section", "que"], ["list", "--limit", "1e1"]]
        cases += [["add", link] for link in (
            "https://example.invalid/a\u00a0b", "https://example.invalid/a\u2028b", "https://example.invalid/\t",
            "https://example.invalid/\n", " " + URL, URL + "\r", "https://\u3000example.invalid/", "https://",
            "https:///path", "ftp://example.invalid/", "HTTPS:example.invalid", "")]
        for argv in cases:
            with self.subTest(argv=argv), patch.object(sys, "argv", ["main.py", *argv]):
                with self.assertRaises(ValueError):
                    main.parse_args()
        # An explicit empty patch and no patch are different requests.
        with patch.object(sys, "argv", ["main.py", "retry", "a", "--options", "{}"]):
            self.assertEqual(main.parse_args()["options"], {})
        with patch.object(sys, "argv", ["main.py", "retry", "a", "--options={\"dest\":\"\"}"]):
            self.assertEqual(main.parse_args()["options"], {"dest": ""})

    def test_default_folder_survives_a_broken_desktop_tool(self):
        fallback = str(self.home / "Downloads")
        tool = self.bin / "xdg-user-dir"

        def answer(script):
            tool.write_text(f"#!{sys.executable}\nimport os, sys, time\n"
                            "assert sys.argv[1:] == ['DOWNLOAD']\n" + script)
            tool.chmod(0o700)
            with patch.dict(os.environ, self.env, clear=True):
                return main.default_dest()

        self.assertEqual(answer(f"print({str(self.home / 'Got')!r})"), str(self.home / "Got"))
        self.assertEqual(answer(f"print({str(self.home / 'With space')!r} + '\\n')"), str(self.home / "With space"))
        for script in (f"print({str(self.home)!r})", f"print({str(self.home) + '/'!r})", "print('Downloads')",
                       "print('~/Downloads')", "print('')", "sys.exit(0)", "print('/tmp/x'); sys.exit(1)",
                       "os.write(1, b'/tmp/\\xff\\n')", "sys.stderr.write('/tmp/diagnostic')",
                       "os.kill(os.getpid(), 9)"):
            with self.subTest(script=script):
                self.assertEqual(answer(script), fallback)
        tool.unlink()
        with patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(main.default_dest(), fallback)
            # A tool that never answers costs two seconds once, never the request.
            with patch.object(main.subprocess, "check_output",
                              side_effect=subprocess.TimeoutExpired("xdg-user-dir", 2)) as called:
                self.assertEqual(main.default_dest(), fallback)
            self.assertEqual(called.call_args.kwargs["timeout"], 2)
            # An empty folder is the default one, for a new job and for a retry with a patch. A given one stays.
            with patch("jobs.dispatch") as dispatch:
                main.run("add", url=URL, options={"dest": "", "mode": "audio"})
                self.assertEqual(dispatch.call_args.kwargs["options"], {"dest": fallback, "mode": "audio"})
                main.run("add", url=URL, options={})
                self.assertEqual(dispatch.call_args.kwargs["options"], {"dest": fallback})
                main.run("add", url=URL, options={"dest": "/srv/media"})
                self.assertEqual(dispatch.call_args.kwargs["options"], {"dest": "/srv/media"})
                main.run("retry", job_id="a", options={"quality": None})
                self.assertEqual(dispatch.call_args.kwargs, {"job_id": "a", "options": {"quality": None}})
                main.run("retry", job_id="a", options={"dest": "", "quality": None})
                self.assertEqual(dispatch.call_args.kwargs, {"job_id": "a", "options": {"dest": fallback, "quality": None}})
                main.run("retry", job_id="a", options=None)
                self.assertEqual(dispatch.call_args.kwargs, {"job_id": "a"})


class DownloaderArguments(unittest.TestCase):
    HOSTILE = ("--exec", "-o", "--exec=touch /tmp/x", "x --exec id", "x;id", "$(id)", "`id`", "${HOME}", "a|b",
               "../../x", "%(title)s", "a:b::c", "\u2212\u2212exec", "\u2028--exec", "1 --exec", "best --exec",
               "en,--exec", "0-10 --exec", "1M --exec", "20250101 --exec", "/tmp/--exec", "/tmp/a b;c/%(id)s",
               "/tmp/$HOME", "https://example.invalid/ --exec", "https://example.invalid/--exec")
    CONTROL = ("ok\n--exec", "ok\r", "ok\x00", "ok\x1b[0m", "\x7fok", "ok\tx", "\ud800", "ok\udcff")
    # The only options whose text may show up in the arguments at all, and the one flag whose value holds it.
    WHERE = {"dest": "--paths", "archive": "--download-archive", "user_agent": "--user-agent",
             "title_contains": "--match-filters", "proxy": "--proxy", "referer": "--referer",
             "profile": "--cookies-from-browser", "audio_language": "-f", "languages": "--sub-langs"}
    NEEDS = {"profile": {"browser": "chrome"}, "playlist_items": {"playlist": True}}

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), **{
            f"XDG_{name}_HOME": str(self.home) for name in ("STATE", "CONFIG", "CACHE", "DATA")}}))
        # The accelerated branch adds the most arguments. Take it without looking at this machine.
        self.enterContext(patch.object(download.shutil, "which", side_effect=lambda name: "/usr/bin/" + name))

    def test_no_option_value_becomes_an_argument_of_its_own(self):
        keys = sorted(download._FIELDS - download._BOOLEAN - {"headers"})
        self.assertGreater(len(keys), 40)
        seen = set()
        for key in keys:
            for value in self.HOSTILE + self.CONTROL:
                for mode in ("video", "audio", "subtitles"):
                    for build in (build_args, inspect_args):
                        options = {"mode": mode, **self.NEEDS.get(key, {}), key: value}
                        try:
                            # Raises for any argument that is neither a known flag nor the value of one.
                            found = values(build(URL, options))
                        except ValueError:
                            continue
                        with self.subTest(key=key, value=value, mode=mode, build=build.__name__):
                            # An option the mode does not use may be kept unchecked, but never with control characters.
                            self.assertNotIn(value, self.CONTROL)
                            holders = {flag for flag, held in found.items() if any(value.strip() in item for item in held)}
                            self.assertLessEqual(holders, {self.WHERE.get(key)})
                            for flag in holders:
                                self.assertEqual(len(found[flag]), 1)
                            seen |= {key} if holders else set()
        # The check above means something only while these options still reach the arguments.
        self.assertEqual(seen, set(self.WHERE))

    def test_header_limits_names_and_values(self):
        twelve = {f"X-H{i}": f"v{i}" for i in range(12)}
        found = values(build_args(URL, {"headers": twelve}))
        self.assertEqual(found["--add-headers"], [f"X-H{i}:v{i}" for i in range(12)])
        self.assertEqual(values(inspect_args(URL, {"headers": {"A" * 63: "v" * 1024}}))["--add-headers"],
                         ["A" * 63 + ":" + "v" * 1024])
        self.assertEqual(values(build_args(URL, {"headers": {"X-A": "--exec"}}))["--add-headers"], ["X-A:--exec"])
        for headers in (dict(twelve, **{"X-H12": "v"}), {"A" * 64: "v"}, {"X-A": "v" * 1025}, {"": "v"}, {"-X": "v"},
                        {"1X": "v"}, {"X A": "v"}, {"X:A": "v"}, {"X-A ": "v"}, {" X-A": "v"}, {"\uff38-A": "v"},
                        {"X-A": None}, {"X-A": 1}, {"X-A": ["v"]}, {"X-A": "v\nHost: other"}, {"X-A": "v\x00"},
                        {"hOsT": "v"}, {"COOKIE": "v"}, {"Authorization": "v"}, {"proxy-AUTHORIZATION": "v"},
                        {"Content-Length": "1"}, {"Transfer-Encoding": "chunked"}, {"Connection": "close"},
                        [], ["X-A: v"], "X-A: v", None, 0, True):
            for build in (build_args, inspect_args):
                with self.subTest(headers=str(headers)[:40]), self.assertRaises(ValueError):
                    build(URL, {"headers": headers})

    def test_numbers_are_whole_typed_and_inside_their_range(self):
        bounds = {"connections": (1, 16), "fragments": (1, 16), "fps": (1, 480), "quality": (1, 16384),
                  "audio_bitrate": (8, 1024), "duration": (1, 31536000), "wait_for_video": (1, 86400),
                  "max_downloads": (1, 100000), "min_duration": (0, 31536000), "max_duration": (0, 31536000),
                  "retries": (0, 100), "sleep": (0, 86400), "sleep_max": (5, 86400)}
        self.assertEqual(set(bounds), set(download._NUMBER))
        for key, (low, high) in bounds.items():
            for value in (low, high, str(low), str(high)):
                with self.subTest(key=key, value=value):
                    values(build_args(URL, {"mode": "audio", key: value}))
            bad = [high + 1, str(high + 1), -1, "-1", 1.0, "1.0", "1e1", " 5", "5 ", "+5", "0x5", "5\n", True, False,
                   [5], {"a": 5}, "\u0665", "\uff15", 10 ** 30, "9" * 11, "5 --exec", "--5"]
            if low:
                bad += [low - 1, str(low - 1)]
            for value in bad:
                for build in (build_args, inspect_args):
                    with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                        build(URL, {"mode": "audio", "sleep": 5, key: value})
        found = values(build_args(URL, {"speed": "turbo", "connections": "016", "fragments": "08", "retries": "007",
                                         "sleep": "03", "sleep_max": 4}))
        self.assertEqual((found["-N"], found["--retries"], found["--fragment-retries"]), (["8"], ["7"], ["7"]))
        self.assertEqual(found["--downloader-args"], ["aria2c:-x 16 -s 16 -j 1 -k 1M"])
        self.assertEqual((found["--sleep-interval"], found["--max-sleep-interval"]), (["3"], ["4"]))
        self.assertEqual(values(build_args(URL, {"retries": "infinite"}))["--retries"], ["infinite"])
        for options in ({"sleep": 10, "sleep_max": 9}, {"retries": "Infinite"}, {"retries": "infinite "},
                        {"min_duration": 9, "max_duration": "8"}, {"browser": "firefox", "sleep_max": 4}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                build_args(URL, options)
        # Signed in, requests are never faster than five seconds apart, whatever was asked.
        found = values(build_args(URL, {"browser": "firefox", "sleep": 0, "fragments": 16}))
        self.assertEqual((found["--sleep-interval"], found["-N"]), (["5"], ["2"]))

    def test_destination_is_one_literal_absolute_folder(self):
        self.assertEqual(values(build_args(URL, {}))["--paths"], [str(self.home / "Downloads")])
        self.assertEqual(values(build_args(URL, {"dest": ""}))["--paths"], [str(self.home / "Downloads")])
        for dest in ("/", "/tmp/-rf", "/tmp/--exec", "/tmp/a b/c", "/tmp/caf\u00e9/\u0939\u093f\u0928\u094d\u0926\u0940",
                     "/tmp/%(title)s", "/tmp/~", "/tmp/a;b|c&d", "/tmp/a'b\"c", "/" + "a" * 4095):
            with self.subTest(dest=dest[:40]):
                found = values(build_args(URL, {"dest": dest, "organize": "channel"}))
                self.assertEqual(found["--paths"], [dest])
                # The folder is never part of the name template, where % and / mean something.
                self.assertEqual(found["--output"], ["Channel - %(channel,uploader)s/%(title).150B [%(id)s].%(ext)s"])
                self.assertNotIn("--paths", inspect_args(URL, {"dest": dest}))
        for dest in ("~", "~/Videos", "Videos", "./Videos", "../Videos", "$HOME/Videos", "/tmp/$HOME", "/tmp/${X}",
                     "/tmp/a$", "   ", " \u00a0 ", "/" + "a" * 4096, "/tmp/a\nb", "/tmp/a\x00", "/tmp/\udcff",
                     "file:///tmp", "-/tmp", 5, None, ["/tmp"], {"path": "/tmp"}, True):
            for build in (build_args, inspect_args):
                with self.subTest(dest=str(dest)[:40]), self.assertRaises(ValueError):
                    build(URL, {"dest": dest})

    def test_filename_template_stays_inside_the_destination(self):
        for name in ("%(title)s.%(ext)s", "%(playlist_index)s - %(title)s [%(id)s].%(ext)s",
                     "Gr\u00f6\u00dfe \u0967 %(title)s.%(ext)s", "a..b (1) [x].%(ext)s", " %(id)s.%(ext)s "):
            with self.subTest(name=name):
                self.assertEqual(values(build_args(URL, {"filename": name}))["--output"], [name.strip()])
        for name in ("../%(title)s.%(ext)s", "%(title)s/../../x.%(ext)s", "/etc/%(title)s.%(ext)s", "a\\b.%(ext)s",
                     ".hidden.%(ext)s", "..%(ext)s", "-o.%(ext)s", "--exec.%(ext)s", " .%(ext)s", "%(title)s",
                     "%(title)s.mp4", "%(ext)s", "%(title)s.%(ext)s\n", "%(title)", "%s.%(ext)s",
                     "%(filepath)s.%(ext)s", "%(title)r.%(ext)s", "%(title).5000s.%(ext)s", "%(title,id)s.%(ext)s",
                     "%(title|../../x)s.%(ext)s", "%(title&--exec)s.%(ext)s", "50%.%(ext)s", "a\u2215b.%(ext)s",
                     "a\u202eb.%(ext)s", "a$HOME.%(ext)s", "a~b.%(ext)s", "x" * 1020 + ".%(ext)s"):
            for build in (build_args, inspect_args):
                with self.subTest(name=name[:40]), self.assertRaises(ValueError):
                    build(URL, {"filename": name})
        # A clip adds its range before the extension, once.
        found = values(build_args(URL, {"filename": "%(title)s.%(ext)s", "section": "0-5"}))
        self.assertEqual(found["--output"], ["%(title)s [%(section_start)s-%(section_end)s].%(ext)s"])

    def test_spotify_host_in_other_spellings_is_still_spotify(self):
        # The downloader sends the IDNA form of a host, so these all reach Spotify.
        for url in ("https://open.\uff53potify.com/track/1", "https://open.spotify\u3002com/track/1",
                    "https://open.spotify\uff0ecom/track/1", "https://open\uff61spotify.com/track/1",
                    "https://\uff33\uff30\uff2f\uff34\uff29\uff26\uff39.com/x", "https://open.spotify.com\u200b/track/1",
                    "https://open.spo\u00adtify.com/track/1", "https://spotify\u3002link/abc",
                    "https://open.spotify.com.:443/track/1", "https://OPEN.SPOTIFY.COM../x",
                    "\thttps://open.spotify.com/track/1\n", "spotify:\u3000track:1", "SPOTIFY:album:1"):
            for build in (build_args, inspect_args):
                with self.subTest(url=ascii(url)), self.assertRaisesRegex(ValueError, "^Spotify links cannot"):
                    build(url, {})
        # Other hosts are untouched, including ones the IDNA step cannot convert.
        for url in ("https://spotify.com.example.org/track/1", "https://myspotify.com/a", "https://spotify.example/a",
                    "https://xn--spotify-.com/", "https://b\u00fccher.example/spotify.com", "https://[::1]/spotify.link",
                    "https://" + "a" * 64 + ".example/", "https://a..example/", "https://example.org/#spotify:track:1",
                    "https://example.org/?u=open.spotify.com"):
            with self.subTest(url=url):
                self.assertEqual(build_args(url, {})[-1], url)
        for url in ("https://user@open.spotify.com/x", "https://open.spotify.com\\@example.org/", None, 5, ["spotify:x"]):
            with self.subTest(url=url), self.assertRaises(ValueError):
                build_args(url, {})

    def test_time_ranges_and_dates_use_plain_digits(self):
        # The downloader rejects other digits, so the job would fail after it was queued.
        for options in ({"section": "\uff11-\uff12"}, {"section": "0-\u0661\u0660"}, {"section": "1:\u0663\u0660-2:00"},
                        {"section": "0-1.\uff15"}, {"dateafter": "\uff12\uff10\uff12\uff15\uff10\uff11\uff10\uff11"},
                        {"datebefore": "2025010\u0661"}, {"dateafter": "2025-1-1"}, {"dateafter": "20250230"},
                        {"dateafter": "00000101"}, {"dateafter": "202501011"}, {"dateafter": "today"},
                        {"dateafter": "20250102", "datebefore": "20250101"}, {"section": "0-10,"}, {"section": ",0-10"},
                        {"section": "-10"}, {"section": "inf-inf"}, {"section": "0-INF"}, {"section": "5-5"},
                        {"section": "0:60-2:00"}, {"section": "1:2:3:4-9:9:9:9"}, {"section": "*0-10"},
                        {"section": "0-10", "live_from_start": True}, {"section": "1e1-2e1"}, {"section": "0--5"}):
            for build in (build_args, inspect_args):
                with self.subTest(options=ascii(options)), self.assertRaises(ValueError):
                    build(URL, options)
        # A date in other digits is refused by the option's own check, not by a library message further on.
        for key in ("dateafter", "datebefore"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, f"^Invalid {key}$"):
                build_args(URL, {key: "\uff12\uff10\uff12\uff15\uff10\uff11\uff10\uff11"})
        found = values(build_args(URL, {"section": " 0-10 , 1:02:03.5-inf,90-1:31", "dateafter": "20240229",
                                         "datebefore": "20240229"}))
        self.assertEqual(found["--download-sections"], ["*0-10", "*1:02:03.5-inf", "*90-1:31"])
        self.assertEqual((found["--dateafter"], found["--datebefore"]), (["20240229"], ["20240229"]))


class SiteSettingsAndOptionsPage(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.root), "XDG_STATE_HOME": str(self.root / "state")}))

    def stored(self):
        with extras.store() as data:
            return json.loads(json.dumps(data.get("sites", {})))

    def test_remembered_keys_are_the_ones_the_helper_takes(self):
        source = (ROOT / "omarchy/Preferences.qml").read_text()
        body = source[source.index("function portable()"):]
        keys = re.findall(r'"(\w+)"', body[body.index("const keys = ["):body.index("]")])
        # One key more in the page and "Remember for this site" fails as a whole.
        self.assertEqual(sorted(keys), sorted(prefs.SAFE))
        self.assertEqual(len(keys), len(set(keys)))
        self.assertLessEqual(prefs.SAFE, download._FIELDS)
        panel = (ROOT / "omarchy/Panel.qml").read_text()
        private = re.findall(r'"(\w+)"', re.search(r"property var privateKeys: \[(.*?)\]", panel).group(1))
        self.assertEqual(set(private) & prefs.SAFE, set())
        self.assertGreaterEqual(len(private), 5)

    def test_values_as_the_options_page_sends_them_are_kept_and_usable(self):
        # Numeric fields arrive as numbers, the rest as text, switches as booleans.
        sent = {"mode": "video", "quality": "1080", "speed": "turbo", "fragments": 16, "connections": 16,
                "rate": "2.5M", "max_filesize": "4G", "codec": "av1", "container": "mkv", "fps": 60,
                "dynamic_range": "hdr", "audio_language": "pt-BR", "languages": "en, pt-BR,hi", "sub_format": "srt",
                "sub_source": "manual", "write_subs": True, "embed_subs": True, "embed_metadata": True,
                "embed_thumbnail": False, "embed_chapters": True, "audio_format": "opus", "audio_bitrate": 320}
        self.assertEqual(set(sent), prefs.SAFE)
        self.assertEqual(prefs.sites("Example.ORG.", dict(sent))["sites"], {"example.org": sent})
        self.assertEqual(self.stored(), {"example.org": sent})
        # What was remembered is merged into a job with a folder and still builds.
        found = values(build_args(URL, dict(self.stored()["example.org"], dest="/srv/media")))
        self.assertEqual((found["-N"], found["--limit-rate"], found["--sub-langs"]), (["16"], ["2.5M"], ["en,pt-BR,hi"]))
        # Remembering again replaces the entry as a whole: a switched-off option does not linger.
        self.assertEqual(prefs.sites("example.org", {"mode": "audio"})["sites"], {"example.org": {"mode": "audio"}})
        # Nothing chosen is nothing to remember, and says so.
        with self.assertRaises(ValueError):
            prefs.sites("example.org", {})
        self.assertEqual(self.stored(), {"example.org": {"mode": "audio"}})

    def test_hostile_or_mistyped_site_values_change_nothing(self):
        prefs.sites("keep.example", {"quality": "720"})
        for options in ({"rate": "1M --exec"}, {"rate": "--exec"}, {"languages": "en --exec"}, {"languages": "-x"},
                        {"languages": "en,\u2028"}, {"languages": ["en"]}, {"languages": 5}, {"audio_language": "en_US"},
                        {"audio_language": "en;id"}, {"audio_language": {"a": 1}}, {"quality": "720;id"},
                        {"quality": True}, {"fps": 60.5}, {"fragments": "17"}, {"connections": 0},
                        {"codec": "h264 --exec"}, {"container": "webm", "codec": "h264"}, {"mode": "shell"},
                        {"mode": " audio"}, {"write_subs": "true"}, {"embed_subs": 1}, {"max_filesize": "1 G"},
                        {"audio_bitrate": "320K"}, {"mode": "audio", "audio_format": "wav", "embed_thumbnail": True},
                        {"quality": "720", "dest": "/tmp"}, {"quality": "720", "proxy": "http://127.0.0.1:1"},
                        {"quality": "720", "__proto__": {}}, {"QUALITY": "720"}, {"quality": None}, [], "{}", None):
            with self.subTest(options=str(options)[:50]):
                with self.assertRaises((ValueError, TypeError)):
                    prefs.sites("new.example", options) if options is not None else prefs.portable(options, True)
                self.assertEqual(self.stored(), {"keep.example": {"quality": "720"}})
        for host in ("", ".", "a..b", "-a.example", "a-.example", "a" * 64 + ".example", "a." * 127 + "b",
                     "ex ample.org", "example.org/", "example.org:443", "user@example.org", "[::1]", "*.example.org",
                     "b\u00fccher.example", "\uff45xample.org", "example\u3002org", "example.org\n", "constructor",
                     "__proto__", "prototype", 5, ["example.org"]):
            with self.subTest(host=str(host)[:30]):
                with self.assertRaises(ValueError):
                    prefs.sites(host, {"mode": "audio"}) if host else prefs.domain(host)
                self.assertEqual(self.stored(), {"keep.example": {"quality": "720"}})

    def test_site_limit_holds_and_a_full_list_can_still_be_edited(self):
        with extras.store() as data:
            data["sites"] = {f"s{i}.example": {"mode": "audio"} for i in range(prefs.MAX_ITEMS)}
        with self.assertRaisesRegex(ValueError, "128"):
            prefs.sites("one-more.example", {"mode": "video"})
        self.assertEqual(len(self.stored()), prefs.MAX_ITEMS)
        self.assertNotIn("one-more.example", self.stored())
        # Changing and removing an entry of a full list works, and frees exactly one place.
        self.assertEqual(prefs.sites("S5.Example.", {"quality": "480"})["sites"]["s5.example"], {"quality": "480"})
        self.assertEqual(len(prefs.sites("s6.example")["sites"]), prefs.MAX_ITEMS - 1)
        self.assertEqual(len(prefs.sites("never-there.example")["sites"]), prefs.MAX_ITEMS - 1)
        self.assertEqual(len(prefs.sites("one-more.example", {"mode": "video"})["sites"]), prefs.MAX_ITEMS)
        with self.assertRaises(ValueError):
            prefs.sites("two-more.example", {"mode": "video"})

    def test_sites_remembered_at_the_same_moment_are_all_kept(self):
        def remember(i):
            return subprocess.run(
                [sys.executable, ROOT / "preferences.py", "set", f"host{i}.example",
                 json.dumps({"quality": str(100 + i), "fps": 30 + i})],
                env={"HOME": str(self.root), "XDG_STATE_HOME": str(self.root / "state"), "PATH": "/nonexistent"},
                capture_output=True, timeout=30)

        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            results = list(pool.map(remember, range(8)))
        for result in results:
            self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(self.stored(), {f"host{i}.example": {"quality": str(100 + i), "fps": 30 + i} for i in range(8)})
        # Options that are not a JSON object, or too large, are an error line and change nothing.
        for raw in ("[]", "null", "{", '{"quality": NaN}', '{"quality":"720","quality":"x;id"}',
                    json.dumps({"languages": "en," * 12000 + "en"})):
            with self.subTest(raw=raw[:30]):
                result = subprocess.run([sys.executable, ROOT / "preferences.py", "set", "late.example", raw],
                                        env={"HOME": str(self.root), "XDG_STATE_HOME": str(self.root / "state"),
                                             "PATH": "/nonexistent"}, capture_output=True, timeout=30)
                self.assertEqual((result.returncode, result.stderr), (1, b""))
                self.assertEqual(list(json.loads(result.stdout)), ["error"])
        self.assertNotIn("late.example", self.stored())


if __name__ == "__main__":
    unittest.main()
