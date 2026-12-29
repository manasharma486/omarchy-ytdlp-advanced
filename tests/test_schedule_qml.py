"""Source-level invariants of scheduling from the Download button (no Omarchy session needed)."""
import json
from pathlib import Path
import re
import unittest

import extras


ROOT = Path(__file__).resolve().parents[1]
WIDGET = ROOT / "omarchy"
ENGLISH = json.loads((WIDGET / "i18n" / "en.json").read_text())


def block(source, start):
    """The braced block that follows `start`."""
    begin = source.index("{", source.index(start))
    depth = 0
    for at in range(begin, len(source)):
        depth += {"{": 1, "}": -1}.get(source[at], 0)
        if not depth:
            return source[begin:at + 1]
    raise AssertionError(f"unbalanced block after {start}")


class Controller(unittest.TestCase):
    source = (WIDGET / "Schedules.qml").read_text()

    def test_is_not_visual_and_has_no_text(self):
        self.assertRegex(self.source, r"Item \{\s+id: schedules\s+visible: false")
        self.assertNotIn("Translations", self.source)
        self.assertNotRegex(self.source, r"\bText\s*\{|\bLabel\s*\{")

    def test_interface(self):
        for line in ("property bool polling: false", "property var rules: []", "property var service: null",
                     "readonly property bool timerNeeded", "readonly property string timerState",
                     "readonly property bool busy", "signal failure(string message)", "signal submitted()",
                     "signal created(var rule)", "signal rejected(string message)", "function refresh()",
                     "function create(kind, link, options, fields)", "function act(id, op)",
                     "function enableTimer()", "function disableTimer()", "function tick()"):
            with self.subTest(line=line):
                self.assertIn(line, self.source)

    def test_every_command_goes_through_the_bounded_wrapper(self):
        # JsonCommand enforces deadlines and reply size; nothing here starts a process itself.
        self.assertNotRegex(self.source, r"\bProcess\s*\{|execDetached|\bcommand\s*:")
        commands = re.findall(r"JsonCommand \{\s+id: (\w+)\s+script: \"([\w.]+)\"", self.source)
        self.assertEqual(commands, [("query", "extras.py"), ("timerQuery", "extras.py"), ("edit", "extras.py")])

    def test_commands_exist_in_the_backend(self):
        parser = extras.parser()
        for call in (["list"], ["tick"], ["timer", "status"], ["timer", "install"], ["timer", "remove"]):
            with self.subTest(call=call):
                parser.parse_args(call)
                self.assertIn(f"run({json.dumps(call)})", self.source)
        for op in ("run", "pause", "resume", "remove"):
            with self.subTest(op=op):
                self.assertEqual(parser.parse_args([op, "abc"]).id, "abc")
        self.assertIn('readonly property var operations: ["run", "pause", "resume", "remove"]', self.source)
        self.assertIn("edit.run([op, String(id)])", self.source)
        self.assertIn('readonly property var kinds: ["schedule", "record", "subscribe"]', self.source)

    def test_argument_construction_matches_the_parser(self):
        args = block(self.source, "function createArgs(")
        self.assertIn('[kind, link, "--options", JSON.stringify(options || {})]', args)
        # Values that could start with a dash are bound to their option.
        self.assertIn('args.push("--at=" + at)', args)
        self.assertIn('args.push("--network=" + network)', args)
        record = block(args, 'if (kind === "record")')
        self.assertIn('"--duration"', record)
        self.assertIn('"--reconnect"', record)
        self.assertEqual(args.count('"--duration"'), 1)
        self.assertRegex(args, r'if \(kind === "subscribe"\)\s+args\.push\("--minutes", [^\n]+, "--limit", [^\n]+\)')
        parser = extras.parser()
        parsed = parser.parse_args(["record", "https://example.org/x", "--options", "{}", "--at=2999-01-01T06:00",
                                    "--duration", "7200", "--reconnect", "3", "--network=-home"])
        self.assertEqual((parsed.at, parsed.duration, parsed.reconnect, parsed.network),
                         ("2999-01-01T06:00", 7200, 3, "-home"))
        parsed = parser.parse_args(["subscribe", "https://example.org/x", "--options", "{}",
                                    "--minutes", "360", "--limit", "10"])
        self.assertEqual((parsed.at, parsed.minutes, parsed.limit), (None, 360, 10))
        with self.assertRaises(ValueError):
            parser.parse_args(["schedule", "https://example.org/x", "--options", "{}"])

    def test_create_refuses_what_is_not_a_link_or_has_no_start(self):
        create = block(self.source, "function create(")
        self.assertIn("kinds.includes(kind)", create)
        self.assertIn(r"/^https?:\/\/\S+$/.test(url)", create)
        self.assertIn('kind === "schedule" && !String(fields?.at || "").trim()', create)
        self.assertLess(create.index("return false"), create.index("edit.run("))

    def test_row_actions_are_limited(self):
        act = block(self.source, "function act(")
        self.assertIn("operations.includes(op)", act)
        self.assertIn("/^[0-9a-f]{1,64}$/.test(String(id))", act)

    def test_timer_is_only_installed_on_request(self):
        self.assertEqual(self.source.count('"install"'), 1)
        self.assertIn('function enableTimer() { edit.run(["timer", "install"]) }', self.source)
        # Polling and refreshing only ever read.
        refresh = block(self.source, "function refresh()")
        self.assertIn('query.run(["list"])', refresh)
        self.assertIn('timerQuery.run(["timer", "status"])', refresh)
        self.assertNotIn("edit.", refresh)
        self.assertIn("readonly property bool timerNeeded: rules.length > 0 && !!service "
                      "&& !(service.installed && service.active)", self.source)

    def test_refusals_reach_the_card_or_the_panel(self):
        failure = block(self.source[self.source.index("id: edit"):], "onFailure: function(message)")
        # The card stops waiting inside `rejected`, so who shows the message is decided before it.
        self.assertLess(failure.index("const inline = creating && schedules.inlineErrors"),
                        failure.index("if (creating) schedules.rejected(message)"))
        self.assertIn("if (!inline) schedules.failure(message)", failure)
        success = block(self.source[self.source.index("id: edit"):], "onSuccess: function(result)")
        self.assertIn("if (creating) schedules.created(result)", success)
        self.assertIn("schedules.submitted()", success)
        self.assertIn("if (result?.error) schedules.failure(result.error)", success)


class Card(unittest.TestCase):
    source = (WIDGET / "ScheduleCard.qml").read_text()

    def test_interface(self):
        self.assertRegex(self.source, r"\nCard \{\s+id: card\n")
        for line in ("required property var catalog", "required property string kind",
                     "required property string link", "required property var options",
                     "required property var controller", "property bool ready: true",
                     "readonly property bool busy", "signal submitted()", "signal cancelled()",
                     "function submit()"):
            with self.subTest(line=line):
                self.assertIn(line, self.source)
        # The panel draws sub-headers; a card never has one. It runs nothing itself.
        self.assertNotRegex(self.source, r"\bSubHeader\s*\{|JsonCommand|\bProcess\s*\{")

    def test_no_literal_text(self):
        self.assertNotRegex(self.source, r"\bText\s*\{")
        for prop in ("text", "placeholderText", "caption", "title", "tooltipText", "label"):
            for value in re.findall(rf'\b{prop}:\s*"([^"]*)"', self.source):
                with self.subTest(prop=prop, value=value):
                    self.assertEqual(value, "")

    def test_strings_exist_and_are_all_used(self):
        used = set(re.findall(r'"(schedule\.\w+)"', self.source))
        used |= {"schedule." + name for name in re.findall(r'\["\w+", "(\w+)"\]', self.source)}
        for key in sorted(used):
            with self.subTest(key=key):
                self.assertIn(key, ENGLISH)
        self.assertEqual(sorted(key for key in ENGLISH if key.startswith("schedule.")), sorted(used))

    def test_fields_per_kind(self):
        submit = block(self.source, "function submit()")
        self.assertIn("if (!canSubmit) return", submit)
        self.assertIn("if (!startsNow) fields.at = at", submit)
        record = block(submit, 'if (kind === "record")')
        self.assertIn("fields.duration", record)
        self.assertIn("fields.reconnect", record)
        subscribe = block(submit, 'if (kind === "subscribe")')
        self.assertIn("fields.minutes", subscribe)
        self.assertIn("fields.limit", subscribe)
        self.assertEqual(submit.count("fields.duration"), 1)
        self.assertEqual(submit.count("fields.minutes"), 1)
        self.assertIn("if (networkShown && networkField.text.trim()) fields.network", submit)
        self.assertIn("controller.create(kind, link, options, fields)", submit)
        # A recording whose length the options fix sends no duration (as before the redesign).
        self.assertIn("readonly property bool durationFixed: !!options?.live_from_start || !!options?.section || !!options?.duration",
                      self.source)
        self.assertIn("if (!durationFixed && duration !== \"\")", record)

    def test_a_download_is_never_scheduled_for_now(self):
        days = block(self.source, "function dayOptions()")
        self.assertIn('kind === "schedule" ? [] : [{value: "now"', days)
        start = block(self.source, "function resetStart()")
        self.assertIn('day = kind === "subscribe" ? "now" : next.getDate() === clock.getDate() ? "0" : "1"', start)
        # The default is the next full hour.
        self.assertIn("clock.getHours() + 1)", start)
        self.assertIn('timeField.text = pad(next.getHours()) + ":00"', start)

    def test_start_is_checked_before_and_after_sending(self):
        problem = block(self.source, "readonly property string problem:")
        for key in ("schedule.needLink", "schedule.badDate", "schedule.badTime", "schedule.past",
                    "schedule.badMinutes", "schedule.badLimit"):
            with self.subTest(key=key):
                self.assertIn(f'catalog.t("{key}")', problem)
        self.assertIn("startDate.getTime() <= clock.getTime()", problem)
        self.assertIn("readonly property bool canSubmit: ready && !waiting && problem === \"\"", self.source)
        self.assertRegex(self.source, r"Action \{\s+primary: true\s+enabled: card\.canSubmit")
        # The backend's own sentence is shown in the card.
        rejected = block(self.source, "function onRejected(message)")
        self.assertIn("card.error = message", rejected)
        self.assertIn("text: card.error !== \"\" ? card.error : card.problem !== \"\" ? card.problem : card.summary",
                      self.source)
        self.assertIn("onWaitingChanged: if (controller) controller.inlineErrors = waiting", self.source)

    def test_only_this_cards_rule_closes_it(self):
        created = block(self.source, "function onCreated(rule)")
        self.assertLess(created.index("if (!card.waiting) return"), created.index("card.submitted()"))
        self.assertNotIn("function onSubmitted", self.source)

    def test_stamp_is_what_the_backend_reads_as_local_time(self):
        stamp = block(self.source, "function stamp(date)")
        for part in ("getFullYear()", "getMonth() + 1", "getDate()", "getHours()", "getMinutes()"):
            self.assertIn(part, stamp)
        self.assertNotIn("toISOString", self.source)
        self.assertNotIn("UTC", self.source)
        # The shape the card sends parses, and the backend reports a passed time in words.
        args = extras.parser().parse_args(["schedule", "https://example.org/x", "--at=2001-02-03T04:05"])
        with self.assertRaisesRegex(ValueError, "Choose a future start time"):
            extras.make_rule(args, {}, 2_000_000_000)


class Retired(unittest.TestCase):
    def test_automation_page_is_gone(self):
        self.assertFalse((WIDGET / "Automation.qml").exists())
        for file in WIDGET.glob("*.qml"):
            with self.subTest(file=file.name):
                self.assertNotRegex(file.read_text(), r"\bAutomation\s*\{")

    def test_its_strings_are_gone(self):
        for key in ("create", "when", "optionalWhen", "minutes", "limit", "duration", "network", "timerOn",
                    "timerOff", "tick", "disableTimer", "enableTimer", "submitted", "run", "reconnectOn",
                    "reconnectOff"):
            with self.subTest(key=key):
                self.assertNotIn(key, ENGLISH)

    def test_composer_and_panel_wiring(self):
        composer = (WIDGET / "Composer.qml").read_text()
        card = block(composer, "ScheduleCard {")
        for line in ("kind: composer.scheduleKind", "controller: composer.schedules", "options: composer.submission",
                     "onCancelled: composer.scheduleKind = \"\""):
            with self.subTest(line=line):
                self.assertIn(line, card)
        panel = (WIDGET / "Panel.qml").read_text()
        self.assertRegex(panel, r"Schedules \{\s+id: schedules")
        self.assertIn("schedules.enableTimer()", panel)
        self.assertIn("timerNeeded: schedules.timerNeeded", panel)


if __name__ == "__main__":
    unittest.main()
