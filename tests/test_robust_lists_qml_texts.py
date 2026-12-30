"""Texts of the panel's back half: plain-text sinks for remote data, and catalog keys built at run time."""
import json
import re
import tempfile
import unittest

import download
import preferences
from test_robust_lists_qml import AREA, LANGUAGES, binding, block, blocks, catalog, code, forms, read

# The modes download.py builds a command for.
MODES = ("video", "audio", "subtitles", "video-only", "transcript", "thumbnail", "metadata")


class TextSinks(unittest.TestCase):
    """Titles, paths, hosts and backend messages are only ever drawn as plain, bounded text."""

    REMOTE = r"\b(?:job|rule|modelData|message|error|problem|note|saved|path|url|title|host|result|report|plan)\b"

    def test_no_rich_text_anywhere_in_the_back_half(self):
        self.assertRegex(read("Label"), r"\btextFormat\s*:\s*Text\.PlainText\b")
        for name in AREA:
            source = code(read(name))
            for match in re.finditer(r"(?<![A-Za-z.])Text\s*\{", source):
                with self.subTest(file=name, line=source.count("\n", 0, match.start()) + 1):
                    self.assertRegex(block(source[match.start():], "{"), r"\btextFormat\s*:\s*Text\.PlainText\b")
            for banned in ("Text.RichText", "Text.StyledText", "Text.MarkdownText", "Text.AutoText", "TextEdit {",
                           "TextArea {", "linkActivated", "onLinkActivated", "<a href", "<b>", "<br"):
                with self.subTest(file=name, banned=banned):
                    self.assertNotIn(banned, source)
            # Nothing overrides the plain format a Label starts with.
            for body in blocks(source, r"(?<![A-Za-z])Label \{"):
                with self.subTest(file=name, label=" ".join(body.split())[:60]):
                    self.assertNotIn("textFormat", body)

    def test_remote_text_reaches_kit_controls_only_through_plain_labels(self):
        # Buttons, chips, badges and tooltips are drawn by the kit. What they show is catalog text,
        # a number, an icon, or one of the few values checked below.
        allowed = {
            ("DownloadsView", "ask.confirmLabel"),                       # set from the catalog by both cards
            ("Preferences", 'prefs.trKey("forgetSite").arg(site.modelData)'),   # a host preferences.py validated
            ("Section", "Commons.I18n.formatNumber(section.count)"),
            ("Studio", "root.t(modelData[1])"),                         # the four tab names, a literal list
            ("SubHeader", "header.backLabel"),
        }
        seen = set()
        for name in AREA:
            source = code(read(name))
            for match in re.finditer(r"(?<![A-Za-z])(Action|EngineButton|Chip|Badge|IconAction|PanelToolTip) \{", source):
                body = block(source[match.start():], "{")
                # Only the control's own lines: a menu or tooltip nested in it is matched on its own.
                own = re.sub(r"(?s)\n\s+\w+ \{.*?\n\s+\}(?=\n)", "", body)
                for prop, value in re.findall(r"^\s+(text|tooltipText|iconText): ([^\n]+)$", own, re.M):
                    value = value.strip()
                    with self.subTest(file=name, control=match.group(1), text=value):
                        if (name, value) in allowed:
                            seen.add((name, value))
                            continue
                        self.assertNotRegex(re.sub(r'"[^"]*"', '""', value), self.REMOTE)
                        self.assertRegex(value, r'\bt\(|trKey\(|trOption\(|^"\\u\{F[0-9A-F]{4}\}"$|\? "\\u\{|^""$')
        self.assertEqual(seen, allowed)
        view = code(read("DownloadsView"))
        self.assertEqual(re.findall(r"confirmLabel: ([^\n]+)", view)[1:],
                         ['pane.catalog.t("downloads.clearConfirm")'] * 2)
        # The one host that reaches a tooltip cannot carry markup: preferences.py only stores exact host names.
        for host in ("<b>x</b>.example", "a b.example", "exa_mple.org", "example.org/x", "<img src=x>", "a&b.example"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                preferences.domain(host)

    def test_backend_messages_are_drawn_with_a_line_limit(self):
        # A message from a helper or a site can be long. Where one is shown inside the list or a
        # card, the label that wraps it says how many lines it may take.
        expected = {"DownloadsView": ["ruleRow.rule.error"], "JobRow": ["row.job.error", "row.job.message"],
                    "ScheduleCard": ["card.error"]}
        for name, sources in expected.items():
            labels = blocks(code(read(name)), r"(?<![A-Za-z])Label \{")
            for wanted in sources:
                found = [body for body in labels if re.search(r"\btext: [^\n]*" + re.escape(wanted), body)]
                with self.subTest(file=name, text=wanted):
                    self.assertTrue(found)
                    for body in found:
                        self.assertRegex(body, r"maximumLineCount: (?:[1-9]|1[0-2])\b|maximumLineCount: row\.expanded \? 12 : [23]\b")
        # Titles and hosts stay on one line and are cut with an ellipsis (Label's default).
        label = read("Label")
        self.assertIn("elide: Text.ElideRight", label)
        self.assertNotIn("wrapMode", label)
        for name, wanted in (("DownloadsView", "ruleRow.rule.title || ruleRow.rule.url"), ("Preferences", "site.modelData"),
                             ("Advanced", "savedHeader.modelData")):
            found = [body for body in blocks(code(read(name)), r"(?<![A-Za-z])Label \{")
                     if re.search(r"\btext: [^\n]*" + re.escape(wanted), body)]
            with self.subTest(file=name, text=wanted):
                self.assertTrue(found)
                for body in found:
                    self.assertNotIn("wrapMode", body)
                    self.assertNotIn("ElideNone", body)

    def test_paths_and_ids_leave_the_list_as_single_arguments(self):
        # A row never builds a command line: path and id travel as array elements, unquoted.
        for name in ("DownloadsView", "JobRow"):
            source = code(read(name))
            for banned in ("execDetached", "Process {", "Qt.openUrlExternally", ".join(\" \")", "sh -c", "xdg-open", "file://"):
                with self.subTest(file=name, banned=banned):
                    self.assertNotIn(banned, source)
        row = code(read("JobRow"))
        # Every action() argument list is a literal array whose first element is a fixed command.
        calls = re.findall(r"\baction\((\[[^\]]*\])", row)
        self.assertGreaterEqual(len(calls), 10)
        for call in calls:
            with self.subTest(call=call):
                self.assertRegex(call, r'^\[(?:"[a-z-]+"|value), ')
        self.assertIn('["pause", "take", "retry", "remove"].includes(value)) action([value, jobId])', row)
        # The file itself is opened by the backend from the job's id; the path only goes to Studio.
        self.assertNotRegex(row, r"action\(\[[^\]]*path")


class CatalogKeys(unittest.TestCase):
    """Keys the back half builds at run time exist in every language, with the arguments the code gives."""

    PLACEHOLDERS = re.compile(r"%[0-9]+")

    def tables(self):
        return {language: catalog(language) for language in LANGUAGES}

    def literals(self, expression):
        """String literals of a key expression, without the ones it only compares against."""
        expression = re.sub(r'[!=]==\s*"[^"]*"|\.includes\("[^"]*"\)', "", expression)
        return re.findall(r'"([^"]*)"', expression)

    def calls(self, source, helper):
        """The argument text of every call of `helper` in `source`."""
        found = []
        for match in re.finditer(r"(?<![\w.])(?:[\w.]+\.)?%s\(" % helper, source):
            depth, at = 1, match.end()
            while depth:
                depth += {"(": 1, ")": -1}.get(source[at], 0)
                at += 1
            found.append(source[match.end():at - 1])
        return found

    def test_keys_chosen_by_a_condition(self):
        tables = self.tables()
        wanted = set()
        prefixes = {"DownloadsView": [("t", "")], "JobRow": [("t", "")], "ScheduleCard": [("t", "")],
                    "OptionsSheet": [("t", "")], "SettingsView": [("t", "")], "Health": [("t", "")],
                    "Filters": [("t", "")], "Schedules": [("t", "")],
                    "Advanced": [("t", ""), ("trOption", "advanced."), ("sum", "sheet."), ("choice", "advanced.")],
                    "Preferences": [("t", ""), ("trKey", "prefs.")],
                    "Studio": [("t", "studio")]}
        for name, helpers in prefixes.items():
            source = code(read(name))
            for helper, prefix in helpers:
                for argument in self.calls(source, helper):
                    if helper == "choice":
                        # choice(value) is labelled by its value, choice(value, key) by the key.
                        found = re.findall(r'"([^"]*)"', argument)
                        keys = found[-1:] if found else []
                    else:
                        keys = [key for key in self.literals(argument.split(",")[0] if helper == "tn" else argument)]
                    for key in keys:
                        if name == "Studio":
                            if not key[:1].isupper():
                                continue
                        elif key.endswith(".") or key == "ed" or not re.fullmatch(r"[\w.-]+", key):
                            continue                      # a part completed at run time: checked below
                        wanted.add((name, prefix + key))
        self.assertGreater(len(wanted), 250)
        for name, key in sorted(wanted):
            for language, table in tables.items():
                with self.subTest(file=name, key=key, language=language):
                    self.assertIn(key, table)
                    self.assertTrue(all(form.strip() for form in forms(table[key])))

    def test_keys_completed_at_run_time(self):
        tables = self.tables()
        wanted = set()
        card = code(read("ScheduleCard"))
        # Dropdown rows of the schedule card: [value, key suffix].
        lists = re.findall(r'((?:\["\w+", "\w+"\],?\s*)+)\]\.map\(o => \(\{value: o\[0\], label: card\.catalog\.t\("schedule\." \+ o\[1\]\)',
                           card)
        self.assertEqual(len(lists), 2)
        for listed in lists:
            wanted |= {"schedule." + suffix for suffix in re.findall(r'\["\w+", "(\w+)"\]', listed)}
        # Options: every group, every option key, and both filter groups.
        advanced = code(read("Advanced"))
        names = re.findall(r'"(\w+)"', binding(advanced, "groupNames"))
        keys = re.findall(r'"(\w+)"', binding(advanced, "groups"))
        self.assertEqual(len(names), 9)
        self.assertGreater(len(keys), 50)
        wanted |= {"advanced." + key for key in names + keys}
        # Modes: the row's label, the statistics table and a remembered site all read a mode as a key.
        row = code(read("JobRow"))
        wanted |= set(re.findall(r'catalog\.t\("([\w.-]+)"\)', block(row, "function modeLabel(mode)")))
        modes = sorted(json.loads(json.dumps(MODES)))
        wanted |= set(modes)
        # Engine channels named by Health, and what a backup reports.
        health = code(read("Health"))
        channels = re.search(r'\[((?:"\w+",?\s*)+)\]\.includes\(name\) \? catalog\.t\("advanced\." \+ name\)', health)
        wanted |= {"advanced." + name for name in re.findall(r'"(\w+)"', channels.group(1))}
        wanted |= {"prefs.exported", "prefs.imported", "prefs.preview"}
        # Spans of a rule.
        view = code(read("DownloadsView"))
        spans = set(re.findall(r'pane\.span\([^,]+, "([\w.]+)", "([\w.]+)"\)', view))
        self.assertEqual(len(spans), 2)
        wanted |= {key for pair in spans for key in pair}
        for key in sorted(wanted):
            for language, table in tables.items():
                with self.subTest(key=key, language=language):
                    self.assertIn(key, table)
        # Each span sentence takes exactly the one number it is given.
        for pair in spans:
            for key in pair:
                for language, table in tables.items():
                    with self.subTest(key=key, language=language):
                        self.assertEqual(self.PLACEHOLDERS.findall(table[key]), ["%1"])

    def test_every_mode_the_backend_accepts_has_a_label(self):
        row = code(read("JobRow"))
        label = block(row, "function modeLabel(mode)")
        cases = set(re.findall(r'case "([\w-]+)":', label))
        # Video is the fallback; every other mode needs its own case or it would read "Video".
        self.assertEqual(cases | {"video"}, set(MODES))
        with tempfile.TemporaryDirectory() as folder:
            for mode in MODES:
                with self.subTest(mode=mode):
                    download.build_args("https://example.org/watch?v=1", {"mode": mode, "dest": folder})
            with self.assertRaises(ValueError):
                download.build_args("https://example.org/watch?v=1", {"mode": "hologram", "dest": folder})

    def test_arguments_match_the_placeholders_at_every_call(self):
        english = catalog()
        prefixes = {"trKey": "prefs.", "trOption": "advanced.", "sum": "sheet."}
        # Sentences whose arguments are given further down in the same function.
        later = {("Preferences", "prefs.saved"): 1, ("Preferences", "prefs.removed"): 1}
        checked = 0
        for name in AREA:
            source = code(read(name))
            for match in re.finditer(r'\b(t|tn|trKey|trOption|sum)\("([\w.-]+)"(?:,[^)]*)?\)', source):
                helper, key = match.groups()
                key = prefixes.get(helper, "") + key
                if name == "Studio" and helper == "t" and key[0].isupper():
                    key = "studio" + key
                if key not in english:
                    continue                                # an option value, not a key: checked elsewhere
                given, at = 0, match.end()
                while True:
                    chained = re.match(r"\s*\.arg\(", source[at:])
                    if not chained:
                        break
                    depth, at = 1, at + chained.end()
                    while depth:
                        depth += {"(": 1, ")": -1}.get(source[at], 0)
                        at += 1
                    given += 1
                wanted = {len(set(self.PLACEHOLDERS.findall(form))) for form in forms(english[key])}
                with self.subTest(file=name, key=key):
                    self.assertEqual(len(wanted), 1)
                    if given or (name, key) in later:
                        self.assertEqual(given or later[(name, key)], wanted.pop())
                        checked += 1
                    elif wanted != {0}:
                        # Chosen first, filled afterwards: the arguments follow the closing bracket.
                        tail = source[match.end():match.end() + 400]
                        self.assertRegex(tail, r"\)\s*\.arg\(|\n\s*\.arg\(")
        self.assertGreater(checked, 40)

    def test_translations_keep_icons_out_and_numbers_in(self):
        # A translated sentence is plain text: no markup, no private-use icon, no stray format code.
        for language, table in self.tables().items():
            for key, value in table.items():
                for form in forms(value):
                    with self.subTest(language=language, key=key):
                        self.assertNotRegex(form, r"<[a-zA-Z/][^>]*>|&(?:amp|lt|gt|nbsp);|\{\d+\}|%[sd]\b|[\U000F0000-\U000FFFFF]")
                        self.assertEqual(form, form.strip())


if __name__ == "__main__":
    unittest.main()
