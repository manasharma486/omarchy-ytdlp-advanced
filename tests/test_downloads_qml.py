"""Source-level invariants of the download list (DownloadsView.qml and JobRow.qml).

These run on CI without an Omarchy session: they read the QML as text.
"""
import importlib.util
import json
from pathlib import Path
import re
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
WIDGET = ROOT / "omarchy"
FILES = ("DownloadsView", "JobRow")


def read(name):
    return (WIDGET / f"{name}.qml").read_text()


def code(source):
    """The source without its // comments."""
    return re.sub(r"(?m)^\s*//.*$|(?<=[\s;{])//[^\n\"]*$", "", source)


def block(source, start):
    """The braced block that follows `start`."""
    begin = source.index("{", source.index(start))
    depth = 0
    for at in range(begin, len(source)):
        depth += {"{": 1, "}": -1}.get(source[at], 0)
        if not depth:
            return source[begin:at + 1]
    raise AssertionError(f"unbalanced block after {start}")


def blocks(source, start):
    found, at = [], 0
    while True:
        at = source.find(start, at)
        if at < 0:
            return found
        body = block(source[at:], start)
        found.append(body)
        at += len(start) + len(body)


def commands():
    """Sub-commands of main.py, with the flags each accepts, read from its real parser."""
    spec = importlib.util.spec_from_file_location("madn_main_parser", ROOT / "main.py")
    module = importlib.util.module_from_spec(spec)
    path = list(sys.path)
    sys.path.insert(0, str(ROOT))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = path
    seen = {}
    original = module.Parser.add_subparsers

    def capture(self, *args, **kwargs):
        action = original(self, *args, **kwargs)
        seen["choices"] = action.choices
        return action

    module.Parser.add_subparsers = capture
    argv = sys.argv
    sys.argv = ["main.py", "stats"]
    try:
        module.parse_args()
    finally:
        sys.argv = argv
        module.Parser.add_subparsers = original
    return {name: {flag for action in parser._actions for flag in action.option_strings}
            for name, parser in seen["choices"].items()}


class Safety(unittest.TestCase):
    def test_remote_text_is_plain_text(self):
        # Titles, paths and errors come from remote media. Every text in the list goes through
        # Label (Text.PlainText); a raw Text must say so itself, and nothing asks for rich text.
        self.assertRegex((WIDGET / "Label.qml").read_text(), r"\btextFormat\s*:\s*Text\.PlainText\b")
        for name in FILES:
            source = read(name)
            for match in re.finditer(r"\bText\s*\{", source):
                line = source.count("\n", 0, match.start()) + 1
                with self.subTest(file=name, line=line):
                    self.assertRegex(source[match.end():].split("}", 1)[0], r"\btextFormat\s*:\s*Text\.PlainText\b")
            for banned in ("Text.RichText", "Text.StyledText", "Text.MarkdownText", "Text.AutoText",
                           "TextEdit", "TextArea", "Image {", "Qt.openUrlExternally", "Quickshell.Io"):
                with self.subTest(file=name, banned=banned):
                    self.assertNotIn(banned, source)

    def test_remote_text_has_bounded_lines(self):
        # A label that wraps must say how many lines it may take.
        for name in FILES:
            for body in blocks(code(read(name)), "Label {"):
                if re.search(r"\bwrapMode\s*:", body) and "Text.NoWrap" not in body.split("wrapMode", 1)[1].split("\n")[0]:
                    with self.subTest(file=name, label=" ".join(body.split())[:90]):
                        self.assertRegex(body, r"\bmaximumLineCount\s*:")
        row = code(read("JobRow"))
        for line in re.findall(r"maximumLineCount\s*:\s*([^\n]+)", row):
            with self.subTest(limit=line):
                self.assertLessEqual(max(int(n) for n in re.findall(r"\d+", line)), 12)
        # The failed row's error shows three lines until it is tapped.
        self.assertIn("maximumLineCount: row.expanded ? 12 : 3", row)

    def test_remote_text_never_reaches_a_tooltip(self):
        # Kit tooltips are not ours to make plain; only catalog strings go there.
        for name in FILES:
            for value in re.findall(r"\btooltipText\s*:\s*([^\n]+)", code(read(name))):
                with self.subTest(file=name, tooltip=value):
                    self.assertNotRegex(value, r"\bjob\b|\brule\b|\.title|\.url|\.error|\.path|\.message")
                    self.assertIn("catalog.t(", value)
            for body in blocks(code(read(name)), "PanelToolTip {"):
                with self.subTest(file=name, tooltip=body):
                    self.assertNotRegex(body, r"\bjob\b|\brule\b")


class Confirmations(unittest.TestCase):
    def test_clearing_needs_the_confirmation_button(self):
        view = code(read("DownloadsView"))
        cards = blocks(view[view.index("component JobItem"):], "Confirmation {")
        self.assertEqual(len(cards), 2)
        queue, history = cards
        # Each destructive list-wide command is emitted once, from `onConfirmed` of its card.
        for card, emit, state in ((queue, "pane.clearQueueRequested()", '"queue"'),
                                  (history, 'pane.action(["clear"])', '"history"')):
            with self.subTest(emit=emit):
                self.assertEqual(view.count(emit), 1)
                self.assertIn(emit, block(card, "onConfirmed:"))
                self.assertIn(f"visible: pane.confirming === {state}", card)
                self.assertIn('onKept: pane.confirming = ""', card)
                self.assertNotIn(emit, card.replace(block(card, "onConfirmed:"), ""))
        # The link and the menu item only ask.
        self.assertIn('onClicked: pane.confirming = "queue"', view)
        self.assertIn('onChosen: pane.confirming = "history"', view)
        # Keep is quiet and the acting button is the filled one.
        card = block(view, "component Confirmation:")
        self.assertIn("onClicked: ask.kept()", card)
        confirm = [body for body in blocks(card, "Action {") if "ask.confirmed()" in body]
        self.assertEqual(len(confirm), 1)
        self.assertIn("primary: true", confirm[0])
        self.assertEqual(card.count("ask.confirmed()"), 1)

    def test_confirmations_go_away_on_their_own(self):
        view = code(read("DownloadsView"))
        self.assertIn('onVisibleChanged: if (!visible) confirming = ""', view)
        self.assertIn('if (pending === 0 && confirming === "queue") confirming = ""', view)
        self.assertIn('if (historyCount === 0 && confirming === "history") confirming = ""', view)
        dismiss = block(view, "function dismiss()")
        self.assertIn('confirming = ""', dismiss)
        self.assertIn("return true", dismiss)

    def test_a_row_cannot_clear_anything(self):
        row = code(read("JobRow"))
        for word in ('"clear"', "clear-queue", "clearQueueRequested"):
            with self.subTest(word=word):
                self.assertNotIn(word, row)


class Commands(unittest.TestCase):
    def test_every_command_exists_in_the_backend(self):
        parser = commands()
        used = set()
        for name in FILES:
            source = code(read(name))
            used |= set(re.findall(r'\baction\(\["([\w-]+)"', source))
        # Commands a row sends by value from its menu.
        row = code(read("JobRow"))
        listed = re.search(r'\[((?:"[\w-]+",?\s*)+)\]\.includes\(value\)\)\s*action\(\[value, jobId\]\)', row)
        self.assertIsNotNone(listed)
        used |= set(re.findall(r'"([\w-]+)"', listed.group(1)))
        self.assertLessEqual({"pause", "resume", "cancel", "move", "retry", "remove", "open", "folder", "clear"}, used)
        for command in sorted(used):
            with self.subTest(command=command):
                self.assertIn(command, parser)
        # Commands the panel runs for the list's other signals.
        for command in ("clear-queue", "take"):
            with self.subTest(command=command):
                self.assertIn(command, parser)
        self.assertIn("--options", parser["retry"])
        self.assertIn('action(["retry", jobId, "--options", JSON.stringify(', row)

    def test_menu_values_are_all_handled(self):
        row = code(read("JobRow"))
        options = block(row, "readonly property var menuOptions:")
        choose = block(row, "function choose(value)")
        values = set(re.findall(r'value:\s*"([\w-]+)"', options))
        self.assertEqual(values, {"top", "up", "down", "pause", "edit", "take", "editor", "speech",
                                  "normalize", "retry", "remove"})
        for value in sorted(values):
            with self.subTest(value=value):
                self.assertIn(f'"{value}"', choose)
        # Move to top is `move <id> 0`; Edit options hands the job back through the panel.
        self.assertIn('action(["move", jobId, "0"])', choose)
        self.assertIn("editRequested(jobId)", choose)
        self.assertIn("studioRequested(job.path, value)", choose)
        # Removing is marked destructive in every menu that has it.
        removing = re.findall(r'[^\n]*value:\s*"(?:take|remove)"[^\n]*', options)
        self.assertEqual(len(removing), 3)
        for line in removing:
            with self.subTest(option=line):
                self.assertIn("destructive: true", line)

    def test_browser_retry_only_sends_a_known_browser(self):
        row = code(read("JobRow"))
        retry = block(row, "function retryWith(name)")
        self.assertIn("browsers.some(entry => entry.value === name)) return", retry)
        listed = row[row.index("readonly property var browsers:"):row.index("readonly property var menuOptions:")]
        browsers = set(re.findall(r'value:\s*"(\w+)"', listed))
        allowed = re.search(r'o\.choice\("browser",\s*"([^"]+)"\)', (ROOT / "download.py").read_text())
        self.assertEqual(browsers, set(allowed.group(1).split()))
        self.assertIn('if (row.browser !== "") row.retryWith(row.browser)', row)
        self.assertIn("onChosen: value => row.retryWith(value)", row)

    def test_rows_report_through_the_view(self):
        view, row = code(read("DownloadsView")), code(read("JobRow"))
        for signal in ("signal action(var args)", "signal studioRequested(string path, string mode)",
                       "signal editRequested(string id)", "signal reorderStarted()", "signal reorderEnded()"):
            with self.subTest(signal=signal):
                self.assertIn(signal, row)
                self.assertIn(signal, view)
        item = block(view, "component JobItem:")
        for wiring in ("onAction: args => pane.action(args)", "onReorderStarted: pane.reorderStarted()",
                       "onReorderEnded: pane.reorderEnded()", "browser: pane.browser",
                       "onStudioRequested: (path, mode) => pane.studioRequested(path, mode)",
                       "onEditRequested: id => pane.editRequested(id)"):
            with self.subTest(wiring=wiring):
                self.assertIn(wiring, item)
        # A row has no process of its own.
        for name in FILES:
            for banned in ("Process {", "JsonCommand {", "execDetached", "import Quickshell"):
                with self.subTest(file=name, banned=banned):
                    self.assertNotIn(banned, read(name))

    def test_an_open_menu_never_acts_on_another_job(self):
        row = code(read("JobRow"))
        for handler in ("onJobIdChanged:", "onStatusChanged:"):
            with self.subTest(handler=handler):
                body = block(row, handler)
                self.assertIn("menu.close()", body)
                self.assertIn("browserMenu.close()", body)

    def test_drag_reorder_is_kept(self):
        row = code(read("JobRow"))
        self.assertIn('keys: ["madn.ytdlp.job"]', row)
        self.assertIn('Drag.keys: ["madn.ytdlp.job"]', row)
        self.assertIn('row.action(["move", drop.source.job.id, String(row.queueIndex)])', row)
        pressed = block(row, "onPressed:")
        self.assertIn("row.reorderStarted()", pressed)
        for handler in ("onReleased:", "onCanceled:"):
            with self.subTest(handler=handler):
                self.assertIn("row.reorderEnded()", block(row, handler))


class Strings(unittest.TestCase):
    def test_no_literal_text_and_known_keys(self):
        english = json.loads((WIDGET / "i18n" / "en.json").read_text())
        brands = {"Firefox", "Chrome", "Chromium", "Brave", "Edge", "Opera", "Vivaldi"}
        for name in FILES:
            source = code(read(name))
            for key in re.findall(r'\bt\("([\w.-]+)"\)', source):
                with self.subTest(file=name, key=key):
                    self.assertIn(key, english)
            # Keys passed by name to a helper.
            for key in re.findall(r'"(downloads\.[\w.-]+)"', source):
                with self.subTest(file=name, key=key):
                    self.assertIn(key, english)
            for literal in re.findall(r'\b(?:text|label|title|tooltipText|placeholderText)\s*:\s*"([^"\\]*[A-Za-z]{2}[^"]*)"', source):
                with self.subTest(file=name, literal=literal):
                    self.assertIn(literal, brands)
        for access in ("login", "members", "private", "premium", "drm", "unlisted"):
            with self.subTest(access=access):
                self.assertIn("access." + access, english)


if __name__ == "__main__":
    unittest.main()
