"""Source-level invariants of the batch card under the composer."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
WIDGET = ROOT / "omarchy"


def body(source, start):
    """The brace-balanced block that follows `start`."""
    at = source.index(start)
    opened = source.index("{", at)
    depth = 0
    for position in range(opened, len(source)):
        depth += {"{": 1, "}": -1}.get(source[position], 0)
        if depth == 0:
            return source[opened:position + 1]
    raise AssertionError(f"unbalanced block after {start!r}")


class BatchCardQml(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.card = (WIDGET / "BatchCard.qml").read_text()
        cls.code = "\n".join(line for line in cls.card.splitlines() if not line.lstrip().startswith("//"))

    def test_tools_page_is_gone(self):
        self.assertFalse((WIDGET / "Tools.qml").exists())
        for file in WIDGET.glob("*.qml"):
            with self.subTest(file=file.name):
                self.assertNotRegex(file.read_text(), r"\bTools\s*\{")

    def test_requests_travel_on_standard_input_only(self):
        helper = body(self.code, "Process {")
        command = re.search(r"command:\s*(\[.*\])\n", helper).group(1)
        # The command line is the interpreter and the helper's path: no link,
        # option, cookie file, header or proxy can appear in a process listing.
        self.assertEqual(command, '["python3", decodeURIComponent(String(Qt.resolvedUrl("../toolbox.py"))'
                                  '.replace(/^file:\\/\\//, ""))]')
        self.assertIn('onStarted: { write(payload); payload = ""; stdinEnabled = false }', helper)
        self.assertEqual(len(re.findall(r"\bProcess\s*\{", self.code)), 1)
        self.assertNotIn("execDetached", self.code)
        self.assertNotIn("environment", self.code)
        run = body(self.code, "function run(action)")
        self.assertIn("helper.payload = JSON.stringify(payload)", run)
        self.assertIn("helper.stdinEnabled = true", run)

    def test_only_the_previewed_batch_is_queued(self):
        run = body(self.code, "function run(action)")
        self.assertIn('if (action === "enqueue") payload.signature = result.signature', run)
        # The signature is never invented or reused from anywhere else.
        self.assertEqual(self.code.count("payload.signature"), 1)
        submit = body(self.code, "function submit()")
        self.assertIn("if (!canSubmit || helper.running) return", submit)
        self.assertEqual(self.code.count('run("enqueue")'), 1)
        self.assertIn('run("enqueue")', submit)
        # A preview result counts only for the exact request it answered.
        self.assertIn("readonly property bool current: result !== null && previewed === input", self.code)
        self.assertIn("readonly property int readyCount: current && result.dry_run === true ? result.accepted : 0", self.code)
        self.assertRegex(self.code, r"readonly property bool canSubmit: ready && active && !gated && readyCount > 0 && !!result\.signature")
        changed = body(self.code, "onInputChanged:")
        self.assertIn("result = null", changed)
        self.assertIn('previewed = ""', changed)
        received = body(self.code, "function received(text, operation, context)")
        self.assertIn("const stale = context !== input", received)
        self.assertLess(received.index("if (stale)"), received.index("result = data"))
        self.assertIn("previewed = context", received)

    def test_request_covers_everything_the_helper_signs(self):
        request = re.search(r"readonly property string input: JSON\.stringify\(\{(.*?)\}\)", self.code, re.S).group(1)
        keys = set(re.findall(r"(\w+):", request))
        self.assertEqual(keys, {"file", "links", "options", "minimum", "allowAuth", "duplicates"})
        helper = (ROOT / "toolbox.py").read_text()
        for key in keys:
            with self.subTest(key=key):
                self.assertRegex(helper, rf'data(\.get\(|\[)"{key}"')

    def test_signed_in_confirmation_is_explicit(self):
        self.assertIn("property bool allowAuth: false", self.code)
        # Only the user's click on the confirmation line may turn it on.
        writes = re.findall(r"\ballowAuth\s*=(?!=)\s*([^\n;}]+)", self.code)
        self.assertCountEqual([value.strip() for value in writes], ["false", "false", "!card.allowAuth"])
        self.assertNotRegex(self.code, r"\ballowAuth\s*:\s*true")
        self.assertNotRegex(self.code, r"\ballowAuth\s*=\s*true")
        self.assertIn("onOptionsKeyChanged: { allowAuth = false", self.code)
        self.assertIn("onSourceKeyChanged: { allowAuth = false", self.code)
        self.assertIn("readonly property bool gated: signedIn && !allowAuth", self.code)
        signed = re.search(r"readonly property bool signedIn:(.*?)\n  readonly", self.code, re.S).group(1)
        for key in ("browser", "cookies_file", "proxy", "referer", "headers"):
            with self.subTest(key=key):
                self.assertIn(f"options.{key}", signed)
        # No preview and no queueing while the confirmation is missing.
        self.assertRegex(self.code, r"readonly property bool wanted: active && ready && !gated\b")
        # The composer cannot switch it on from outside.
        for name in ("Composer", "Panel"):
            with self.subTest(file=name):
                self.assertNotIn("allowAuth", (WIDGET / f"{name}.qml").read_text())

    def test_composer_wires_the_card(self):
        composer = (WIDGET / "Composer.qml").read_text()
        wiring = body(composer, "BatchCard {")
        for line in ("links: composer.batchLinks", "file: composer.batchFile", "options: composer.options",
                     "ready: composer.ready", "active: visible"):
            with self.subTest(line=line):
                self.assertIn(line, wiring)
        for name in ("required property var links", "required property string file", "required property var options",
                     "signal submitted(int count)", "signal failure(string message)", "signal cancelled()",
                     "readonly property string primaryLabel", "readonly property bool busy"):
            with self.subTest(name=name):
                self.assertIn(name, self.code)

    def test_strings_exist_and_old_ones_are_gone(self):
        english = json.loads((WIDGET / "i18n" / "en.json").read_text())
        used = set(re.findall(r't\("(batch\.[\w.]+)"\)', self.code))
        self.assertTrue(used)
        self.assertEqual(used, {key for key in english if key.startswith("batch.")})
        self.assertNotRegex(self.code, r'(text|placeholderText):\s*"[A-Za-z]')
        for key in english:
            with self.subTest(key=key):
                self.assertFalse(key.startswith("hub."))
        for key in ("file", "paste", "list", "path", "minimum", "free", "disk", "skip", "repeat", "preview",
                    "queue", "auth", "authWarning", "summary", "added"):
            with self.subTest(key=key):
                self.assertNotIn("tools." + key, english)


if __name__ == "__main__":
    unittest.main()
