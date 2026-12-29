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


class PanelStructure(unittest.TestCase):
    """The redesigned panel keeps its helpers alive while their page is hidden."""

    def read(self, name):
        return (WIDGET / f"{name}.qml").read_text()

    def test_shared_components_exist(self):
        for name in ("Label", "Action", "Chip", "IconAction", "Card", "Section", "SubHeader",
                     "EmptyState", "Badge", "Segmented", "PopMenu"):
            with self.subTest(component=name):
                self.assertTrue((WIDGET / f"{name}.qml").is_file())

    def test_navigation_state(self):
        panel = self.read("Panel")
        self.assertIn('property string page: "downloads"', panel)
        self.assertIn('property string view: "active"', panel)
        self.assertIn('property string sheet: ""', panel)
        # The backend's list sections keep their names.
        self.assertIn('readonly property string section: view === "done" ? "history" : "queue"', panel)
        self.assertIn('["list", "--section", section, "--offset", String(pageOffset), "--search=" + query]', panel)
        self.assertIn("Keys.onEscapePressed: root.back()", panel)
        back = panel[panel.index("function back()"):panel.index("function showTools()")]
        self.assertLess(back.index('sheet = ""'), back.index("toolsPane.goBack()"))
        self.assertLess(back.index("toolsPane.goBack()"), back.index("root.close()"))
        # A sheet that cannot be seen must not swallow the first Esc.
        changed = panel[panel.index("onPageChanged: {"):panel.index("onSheetChanged:")]
        self.assertIn('if (page !== "downloads") sheet = ""', changed)

    def test_hidden_areas_stay_instantiated(self):
        panel = self.read("Panel")
        # Site rules and option validation decide whether a download may start,
        # so their components are never behind a Loader.
        for name in ("Panel", "SettingsView", "OptionsSheet", "Section"):
            with self.subTest(file=name):
                self.assertNotRegex(self.read(name), r"\bLoader\s*\{")
        self.assertIn("settingsView.siteResolving || settingsView.siteLink !== link", panel)
        self.assertIn("readonly property bool ready: !resolving && !optionsSheet.validationError", panel)
        settings = self.read("SettingsView")
        self.assertRegex(settings, r"\bPreferences\s*\{")
        self.assertIn("preferences.lookup(link)", settings)
        sheet = self.read("OptionsSheet")
        self.assertRegex(sheet, r"\bAdvanced\s*\{")
        self.assertIn("readonly property string validationError: advanced.validationError", sheet)

    def test_studio_lives_in_tools(self):
        panel, tools = self.read("Panel"), self.read("Tools")
        self.assertNotRegex(panel, r"\bStudio\s*\{")
        self.assertRegex(tools, r"\bStudio\s*\{")
        self.assertIn('function openStudio(path) { page = "studio"; studio.openFile(path) }', tools)
        self.assertIn("readonly property bool choosing: studio.choosing", tools)
        self.assertIn("yielding: toolsPane.choosing", panel)
        self.assertIn("toolsPane.openStudio(path)", panel)
