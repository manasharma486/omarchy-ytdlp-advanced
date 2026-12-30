"""Keep translated text and Qt substitutions synchronized with the source UI."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1] / "omarchy"
I18N = ROOT / "i18n"


class Catalogs(unittest.TestCase):
    def test_complete_catalogs(self):
        english = json.loads((I18N / "en.json").read_text())
        placeholders = re.compile(r"%[0-9]+|%\(\w+\)s")
        for path in sorted(I18N.glob("*.json")):
            table = json.loads(path.read_text())
            with self.subTest(language=path.stem):
                self.assertEqual(set(english), set(table))
            for key in english.keys() & table.keys():
                with self.subTest(language=path.stem, key=key):
                    # A sentence that counts is an object of plural forms, read with tn().
                    plural = isinstance(english[key], dict)
                    self.assertIsInstance(table[key], dict if plural else str)
                    reference = english[key]["other"] if plural else english[key]
                    for text in (table[key].values() if plural else [table[key]]):
                        self.assertIsInstance(text, str)
                        self.assertTrue(text.strip())
                        self.assertCountEqual(placeholders.findall(reference), placeholders.findall(text))
                    if plural:
                        self.assertLessEqual({"one", "other"}, set(table[key]))

    def test_static_keys(self):
        english = json.loads((I18N / "en.json").read_text())
        for file in sorted(ROOT.glob("*.qml")):
            source = file.read_text()
            for helper, key in re.findall(r'\b(t|trKey|trOption)\("([\w.-]+)"\)', source):
                if helper == "trOption":
                    key = "advanced." + key
                elif helper == "trKey":
                    key = ("tools." if file.stem == "Tools" else "prefs.") + key
                elif file.stem == "Studio" and key[0].isupper():
                    key = "studio" + key
                with self.subTest(widget=file.name, key=key):
                    self.assertIn(key, english.keys())
