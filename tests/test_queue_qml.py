"""Lightweight widget checks that also run on CI without an Omarchy session."""
from pathlib import Path
import re
import unittest


WIDGET = Path(__file__).resolve().parents[1] / "omarchy"


class QueueQml(unittest.TestCase):
    def test_download_text_is_never_rendered_as_markup(self):
        # Titles, paths and diagnostics may contain markup from remote media.
        # Raw Qt Text defaults to AutoText, which can load rich-text images.
        for file in WIDGET.glob("*.qml"):
            source = file.read_text()
            for match in re.finditer(r"\bText\s*\{", source):
                line = source.count("\n", 0, match.start()) + 1
                with self.subTest(file=file.name, line=line):
                    properties = source[match.end():].split("}", 1)[0]
                    self.assertRegex(properties, r"\btextFormat\s*:\s*Text\.PlainText\b")
