"""Regression coverage for desktop JSON helper resource limits."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import json_command


ROOT = Path(__file__).resolve().parents[1]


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
        function failure(message) { rejected++; }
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
