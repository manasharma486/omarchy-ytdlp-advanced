"""The Options page keeps every download option the panel exposed before the redesign."""
import json
from pathlib import Path
import re
import unittest

import download


ROOT = Path(__file__).resolve().parents[1]
WIDGET = ROOT / "omarchy"

# Option keys the pre-redesign Advanced.qml and Filters.qml sent through
# changed(key, value). Keep this list: it is the checklist the redesign must meet.
BEFORE = """
engine speed auto_recover inhibit_sleep completion fragments rate retries max_filesize
codec container fps audio_language dynamic_range audio_bitrate embed_metadata embed_thumbnail
split_chapters sponsorblock
write_subs embed_subs sub_source sub_format languages
playlist playlist_reverse playlist_items organize overwrite archive
section live_from_start duration
browser profile cookies_file
connections chunk_size throttled_rate proxy referer user_agent headers
title_contains dateafter datebefore min_duration max_duration max_downloads
filename embed_chapters live wait_for_video sleep sleep_max
""".split()
# Brand and format names stay as they are in every language.
NAMES = {"HDR", "SDR", "Firefox", "Chrome", "Chromium", "Brave", "Edge", "Opera", "Vivaldi"}
GROUPS = ["transfer", "media", "captions", "playlists", "clips", "access", "network", "filters", "files"]


def read(name):
    return (WIDGET / f"{name}.qml").read_text()


def table(source, name):
    """The {group: [keys]} object literal assigned to property `name`."""
    body = re.search(rf"readonly property var {name}: \(\{{(.*?)\}}\)", source, re.S).group(1)
    return {group: re.findall(r'"(\w+)"', keys)
            for group, keys in re.findall(r"(\w+): \[(.*?)\]", body, re.S)}


class OptionsQml(unittest.TestCase):
    def rows(self, source):
        return set(re.findall(r'\bkey: "(\w+)"', source))

    def test_every_old_option_is_still_exposed(self):
        advanced, filters = read("Advanced"), read("Filters")
        exposed = self.rows(advanced) | self.rows(filters)
        # Headers are edited through a name/value pair, not a keyed row.
        self.assertIn('changed("headers", next)', advanced)
        self.assertIn('changed("headers", Object.keys(next).length ? next : undefined)', advanced)
        exposed.add("headers")
        self.assertEqual(len(BEFORE), len(set(BEFORE)))
        for key in BEFORE:
            with self.subTest(key=key):
                self.assertIn(key, download._FIELDS)
                self.assertIn(key, exposed)
        # Nothing is drawn that the backend would refuse.
        self.assertLessEqual(exposed, download._FIELDS)

    def test_each_option_belongs_to_one_group(self):
        advanced, filters = read("Advanced"), read("Filters")
        groups = table(advanced, "groups")
        self.assertEqual(list(groups), GROUPS)
        listed = [key for keys in groups.values() for key in keys]
        self.assertCountEqual(listed, BEFORE)
        # The two groups Filters.qml draws hold the same keys in both files.
        own = table(filters, "keys")
        self.assertEqual(own, {name: groups[name] for name in ("filters", "files")})
        self.assertEqual(self.rows(filters), set(own["filters"]) | set(own["files"]))
        self.assertEqual(self.rows(advanced) | {"headers"},
                         set(listed) - set(own["filters"]) - set(own["files"]))
        # Nine collapsible groups, each with a live summary and a changed count.
        self.assertEqual(len(re.findall(r"^  Group \{", advanced, re.M)), 9)
        for name in GROUPS:
            with self.subTest(group=name):
                self.assertRegex(advanced, rf'Group \{{\s+id: {name}Group\s+name: "{name}"\s+summary: advanced\.{name}Summary')
                self.assertIn(f"readonly property string {name}Summary:", advanced)
        self.assertIn("count: advanced.changedIn(name)", advanced)
        self.assertRegex(advanced, r"component Group: Section \{")

    def test_values_are_sent_as_before(self):
        advanced, filters = read("Advanced"), read("Filters")
        for line in (
            'advanced.changed(key, !value ? undefined : key === "audio_bitrate" ? Number(value) : value)',
            "advanced.changed(field.key, !text ? undefined : field.numeric ? Number(text) : text)",
            "advanced.changed(key, !checked)",
            'if (key === "browser" && advanced.options.profile)',
            'advanced.changed("profile", undefined)',
            'advanced.changed("playlist_items", undefined)',
            'advanced.changed("playlist_reverse", undefined)',
        ):
            with self.subTest(line=line):
                self.assertIn(line, advanced)
        self.assertIn("root.changed(field.key, text || undefined)", filters)
        self.assertIn("root.changed(key, !checked)", filters)
        for key in ("fragments", "fps", "duration", "connections"):
            with self.subTest(numeric=key):
                self.assertRegex(advanced, rf'key: "{key}"[^}}]*numeric: true')
        self.assertEqual(len(re.findall(r"numeric: true", advanced)), 4)

    def test_search_matches_label_and_key(self):
        advanced, filters, sheet = read("Advanced"), read("Filters"), read("OptionsSheet")
        self.assertIn("query: search.text", sheet)
        for source, label in ((advanced, 'strings.t("advanced." + key)'), (filters, "label(key)")):
            hit = source[source.index("function hit(key)"):]
            hit = hit[:hit.index("\n  }")]
            self.assertIn("key.includes(needle)", hit)
            self.assertIn(label + ".toLowerCase().includes(needle)", hit)
        # Searching opens the matching groups and hides the others; clearing restores.
        self.assertIn("sections[name].expanded = matched(name)", advanced)
        self.assertIn("sections[name].expanded = remembered[name]", advanced)
        self.assertIn("visible: advanced.matched(name)", advanced)
        for component in ("Choice", "Field", "Flag"):
            with self.subTest(component=component):
                block = advanced[advanced.index(f"component {component}:"):]
                self.assertIn("visible: shown && advanced.shows(key)", block[:block.index("\n  }\n")])

    def test_validation_contract(self):
        advanced, sheet = read("Advanced"), read("OptionsSheet")
        self.assertIn("readonly property string validationError: advanced.validationError", sheet)
        self.assertIn("function clearHeaderDraft() { advanced.clearHeaderDraft() }", sheet)
        self.assertIn('readonly property string validationError: headerIssue || (draftPending ? trOption("pendingHeader") : "")',
                      advanced)
        for name in ("headersFull", "badHeader", "restrictedHeader", "duplicateHeader", "headerPair"):
            with self.subTest(message=name):
                self.assertIn(f'trOption("{name}")', advanced)
        # The message sits under the two header fields, and above the group while it is closed.
        fields = advanced.index("id: headerValue")
        self.assertLess(fields, advanced.index("text: advanced.validationError", fields))
        self.assertIn('strings.t("sheet.headerError").arg(advanced.validationError)', advanced)
        self.assertLess(advanced.index("sheet.headerError"), advanced.index("id: networkGroup"))

    def test_engine_choice_stays(self):
        advanced = read("Advanced")
        self.assertIn('script: "engine.py"', advanced)
        for args in ('["status"]', '["custom", customPath.text.trim()]', '["rollback", advanced.channel]',
                     '["install", advanced.channel]', '"--version", pinVersion.text.trim(), "--source", pinSource.value'):
            with self.subTest(args=args):
                self.assertIn(args, advanced)
        self.assertRegex(advanced, r'key: "engine"[^}]*"stable", "nightly", "master"')

    def test_sheet_interface(self):
        sheet = read("OptionsSheet")
        for signal in ("closed()", "changed(string key, var value)", "presetNameEdited(string text)",
                       "presetChosen(string name)", "saveRequested(string name)",
                       "forgetRequested(string name)", "resetRequested()"):
            with self.subTest(signal=signal):
                self.assertIn(f"signal {signal}", sheet)
        self.assertNotRegex(sheet, r"\bSubHeader\s*\{")
        self.assertIn("enabled: !!nameField.text.trim() && sheet.ready", sheet)

    def test_plain_text_and_catalog_strings(self):
        english = json.loads((WIDGET / "i18n" / "en.json").read_text())
        for name in ("OptionsSheet", "Advanced", "Filters"):
            source = read(name)
            with self.subTest(file=name):
                # Text is only drawn through Label (plain text) or with the format set.
                for match in re.finditer(r"(?<![\w.])Text\s*\{", source):
                    block = source[match.end():source.index("}", match.end())]
                    self.assertIn("textFormat: Text.PlainText", block)
                # No visible literal: text comes from the catalog or from data.
                for literal in re.findall(r'\b(?:text|title|label|tooltipText): "([^"]*)"', source):
                    if literal not in NAMES:
                        self.assertRegex(literal, r"^\\u\{F[0-9A-F]{4}\}$")
            for key in re.findall(r'\.t\("([\w.-]+)"\)', source):
                with self.subTest(file=name, key=key):
                    self.assertIn(key, english)
            for key in re.findall(r'\bsum\("(\w+)"\)', source):
                with self.subTest(file=name, key=key):
                    self.assertIn("sheet." + key, english)


if __name__ == "__main__":
    unittest.main()
