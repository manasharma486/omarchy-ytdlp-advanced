"""Regression coverage for desktop JSON helper resource limits."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import json_command


ROOT = Path(__file__).resolve().parents[1]


class PasteTests(unittest.TestCase):
    LINK = "https://example.invalid/clip?t=1&x=2"

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def paste(self, data):
        # Only this disposable executable is on PATH. Never ask the real compositor.
        if not isinstance(data, bytes):
            data = data.encode()
        (self.home / "clipboard").write_bytes(data)
        return self.run_stub("sys.stdout.buffer.write(open(os.path.dirname(sys.argv[0]) + '/clipboard', 'rb').read())")

    def run_stub(self, body):
        stub = self.home / "wl-paste"
        stub.write_text(f"#!{sys.executable}\nimport os, sys, time\n"
                        "assert sys.argv[1:] == ['--no-newline', '--type', 'text']\n" + body)
        stub.chmod(0o700)
        return subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "--paste"],
            env={"HOME": str(self.home), "PATH": str(self.home)}, timeout=8)

    def test_single_link_is_unchanged(self):
        for data in (self.LINK, f"  {self.LINK}\n", f"\r\n\t{self.LINK} \r\n"):
            with self.subTest(data=data):
                self.assertEqual(self.paste(data), self.LINK.encode())
        for data in ("", " \n\t ", "not a link", "example.invalid/clip", "https://", "file:///etc/passwd",
                     "javascript:alert(1)", "https://name:secret@example.invalid/", "https://name@example.invalid/",
                     "http://example.invalid:0", "http://example.invalid:99999", "http://example.invalid:x/",
                     "https://example.invalid/a\\b", "https://example.invalid/\x00", "https://example.invalid/\x1b[0m",
                     "https://example.invalid/\u00a0", "https://example.invalid/\u202e", "http://[::1",
                     "https://example.invalid/" + "x" * 8192, b"https://example.invalid/\xff"):
            with self.subTest(data=data):
                self.assertEqual(self.paste(data), b"")
        longest = "https://example.invalid/" + "x" * (8192 - 24)
        self.assertEqual(self.paste(longest), longest.encode())

    def test_several_links_are_printed_one_per_line(self):
        links = [self.LINK, "http://example.invalid:8080/b", "https://example.invalid/c#d",
                 "https://example.invalid/%E2%9C%93", "https://example.invalid/caf\u00e9"]
        expected = "\n".join(links).encode()
        for separator in ("\n", "\r\n", " ", "\t", " \n\n\t "):
            with self.subTest(separator=separator):
                self.assertEqual(self.paste(separator.join(links)), expected)
                self.assertEqual(self.paste("\n" + separator.join(links) + "\r\n"), expected)
        # Repeats are the duplicate checker's business, not the clipboard filter's.
        self.assertEqual(self.paste(f"{self.LINK}\n{self.LINK}"), f"{self.LINK}\n{self.LINK}".encode())

    def test_one_invalid_entry_rejects_the_whole_selection(self):
        good = [self.LINK, "https://example.invalid/b"]
        for bad in ("note:", "watch this", "ftp://example.invalid/a", "https://name:secret@example.invalid/a",
                    "https://token@example.invalid/a", "http://example.invalid:0/", "example.invalid/a",
                    "https://example.invalid/a\\b", "https://example.invalid/" + "x" * 8192,
                    "https:///missing-host", "- https://example.invalid/item", f"<{self.LINK}>"):
            for position in range(3):
                entries = good[:position] + [bad] + good[position:]
                with self.subTest(bad=bad, position=position):
                    self.assertEqual(self.paste("\n".join(entries)), b"")
        for separator in ("\x0b", "\x0c", "\x1c", "\x00", "\u00a0", "\u2028", "\u3000"):
            with self.subTest(separator=separator):
                self.assertEqual(self.paste(separator.join(good)), b"")
        # Punctuation is legal inside a link, so it never separates two of them.
        self.assertEqual(self.paste(",".join(good)), ",".join(good).encode())
        self.assertEqual(self.paste("\n".join(good).encode() + b"\n\xff"), b"")
        self.assertEqual(self.paste("\n".join(good).encode("utf-16")), b"")

    def test_link_count_and_clipboard_size_are_bounded(self):
        # A batch takes 500 links. One more comes back so the panel can say that some were left out.
        links = [f"https://example.invalid/v/{i}" for i in range(900)]
        self.assertEqual(self.paste("\n".join(links[:500])).decode().split("\n"), links[:500])
        result = self.paste("\n".join(links))
        self.assertEqual(result.decode().split("\n"), links[:501])
        self.assertLess(len(result), json_command.MAX_CLIPBOARD)
        # An entry past the cap is still validated.
        self.assertEqual(self.paste("\n".join(links + ["https://name:secret@example.invalid/"])), b"")
        self.assertEqual(self.paste("\n".join(links + ["trailing words"])), b"")
        # A selection that does not fit the clipboard budget is never truncated into fewer links.
        long = [f"https://example.invalid/{i:04}/" + "x" * 500 for i in range(200)]
        self.assertGreater(len("\n".join(long)), json_command.MAX_CLIPBOARD)
        self.assertEqual(self.paste("\n".join(long)), b"")
        fits = long[:json_command.MAX_CLIPBOARD // 530]
        self.assertEqual(self.paste("\n".join(fits)).decode().split("\n"), fits)
        self.assertEqual(self.paste(self.LINK + "\n" * json_command.MAX_CLIPBOARD), b"")
        self.assertEqual(self.paste((self.LINK + "\n") * 100000), b"")
        self.assertEqual(self.paste(b"x" * (8 * 1024 * 1024)), b"")

    def test_failed_stalled_or_endless_clipboard_yields_nothing(self):
        two = f"print('{self.LINK}'); print('{self.LINK}', flush=True)"
        self.assertEqual(self.run_stub(two), f"{self.LINK}\n{self.LINK}".encode())
        self.assertEqual(self.run_stub(two + "; sys.exit(1)"), b"")
        self.assertEqual(self.run_stub(two + "; time.sleep(20)"), b"")
        self.assertEqual(self.run_stub(f"while True: print('{self.LINK}', flush=True)"), b"")
        self.assertEqual(self.run_stub("sys.stderr.write('https://example.invalid/diagnostic')"), b"")
        (self.home / "wl-paste").unlink()
        self.assertEqual(subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "--paste"],
            env={"HOME": str(self.home), "PATH": str(self.home)}, timeout=8), b"")
        self.assertIn(b"error", subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "--paste", "extra"],
            env={"HOME": str(self.home), "PATH": str(self.home)}, timeout=8))


class JsonCommandTests(unittest.TestCase):
    def run_script(self, code, timeout=3):
        return json_command.collect([sys.executable, "-c", code], timeout)

    def test_preserves_structured_errors_and_discards_stderr(self):
        result = self.run_script(
            'import sys; sys.stderr.write("x" * 500000); print(\'{"error":"test"}\'); sys.exit(1)')
        self.assertEqual(json.loads(result), {"error": "test"})

    def test_exact_limit_and_oversize_without_trailing_newline(self):
        with patch.object(json_command, "MAX_OUTPUT", 65536):
            result = self.run_script('import sys; sys.stdout.write("x" * 65536)')
            self.assertEqual(len(result), 65536)
            with self.assertRaisesRegex(ValueError, "exceeded"):
                self.run_script('import sys; sys.stdout.write("x" * 65537)')

    def test_deadline_covers_idle_active_and_closed_pipes(self):
        for body in ("time.sleep(5)", "os.close(1); time.sleep(5)",
                     "while True: os.write(1, b'.'); time.sleep(.01)"):
            with self.subTest(body=body):
                start = time.monotonic()
                with self.assertRaises((TimeoutError, subprocess.TimeoutExpired)):
                    self.run_script("import os, time\n" + body, timeout=.25)
                self.assertLess(time.monotonic() - start, 3)

    def test_exit_with_descendant_holding_pipe(self):
        with self.assertRaises(TimeoutError):
            self.run_script("import subprocess, sys; subprocess.Popen([sys.executable, '-c', "
                            "'import time; time.sleep(5)'])", timeout=.25)

    def test_only_supported_script_names_are_accepted(self):
        result = subprocess.check_output(
            [sys.executable, "-I", "-S", ROOT / "json_command.py", "../main.py"])
        self.assertIn("error", json.loads(result))

    @unittest.skipUnless(shutil.which("node"), "Node is required to exercise QML JavaScript")
    def test_qml_queue_bounds_and_followup_during_callback(self):
        qml = (ROOT / "omarchy/JsonCommand.qml").read_text()
        self.assertIn('Qt.resolvedUrl("../json_command.py")', qml)
        self.assertIn("onExited: Qt.callLater(process.advance)", qml)
        logic = qml[qml.index("  function run("):qml.index("  stdout:")]
        logic += qml[qml.index("  function advance("):qml.index("  property Translations")]
        setup = """
        const assert = require("node:assert/strict");
        let running=false, active=false, pending=[], rejected=0, request=[], command=[];
        const script="main.py", Qt={resolvedUrl: path => path};
        const said=[], strings={t: key => key};
        function failure(message) { rejected++; said.push(message); }
        """
        checks = """
        run(["x".repeat(32769)]);
        run(Array(33).fill("x"));
        assert.equal(rejected, 2);
        assert.equal(running, false);
        for (let i=0; i<18; i++) run([String(i)]);
        assert.equal(request[0], "0");
        assert.equal(command[3], "../json_command.py");
        assert.equal(pending.length, 16);
        assert.equal(rejected, 3);
        // Refusals are catalog sentences, never literal text.
        assert.deepEqual(said, ["requestTooLarge", "requestTooLarge", "requestBusy"]);
        running=false;
        advance();
        running=false;
        run(["followup"]);
        assert.equal(request[0], "1");
        for (let i=2; i<=16; i++) {
            advance();
            assert.equal(request[0], String(i));
            running=false;
        }
        advance();
        assert.deepEqual(request, ["followup"]);
        assert.equal(pending.length, 0);
        """
        subprocess.run(["node", "-e", setup + logic + checks], check=True, timeout=10)
