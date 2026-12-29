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
    """The single-screen panel: one main page, sub-pages, and helpers that stay alive."""

    def read(self, name):
        return (WIDGET / f"{name}.qml").read_text()

    def body(self, source, start):
        """The braced block that follows `start`."""
        begin = source.index("{", source.index(start))
        depth = 0
        for at in range(begin, len(source)):
            depth += {"{": 1, "}": -1}.get(source[at], 0)
            if not depth:
                return source[begin:at + 1]
        self.fail(f"unbalanced block after {start}")

    def test_shared_components_exist(self):
        for name in ("Label", "Action", "Chip", "IconAction", "Card", "Section", "SubHeader",
                     "EmptyState", "Badge", "Segmented", "PopMenu"):
            with self.subTest(component=name):
                self.assertTrue((WIDGET / f"{name}.qml").is_file())

    def test_pages_and_escape_order(self):
        panel = self.read("Panel")
        self.assertIn('property string page: "main"', panel)
        for gone in ("property string view", "property string sheet", "showDownload", "toolsPane"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, panel)
        self.assertIn("Keys.onEscapePressed: root.back()", panel)
        # Esc: confirmation, then a composer card, then the sub-page, then the panel.
        back = self.body(panel, "function back()")
        self.assertLess(back.index('page !== "main"'), back.index("root.close()"))
        self.assertLess(back.index("downloadsView.dismiss()"), back.index("composer.dismiss()"))
        self.assertLess(back.index("composer.dismiss()"), back.index("root.close()"))
        for page in ("options", "settings", "studio", "review"):
            with self.subTest(page=page):
                self.assertIn(f'root.page === "{page}"', panel)
        # Every sub-page starts with the panel's one SubHeader.
        self.assertEqual(len(re.findall(r"\bSubHeader\s*\{", panel)), 1)
        for name in ("OptionsSheet", "ReviewPage", "SettingsView", "Studio"):
            with self.subTest(file=name):
                self.assertNotRegex(self.read(name), r"\bSubHeader\s*\{")

    def test_the_list_is_two_listings(self):
        panel = self.read("Panel")
        # The backend's list sections keep their names.
        self.assertIn('["list", "--section", "queue", "--offset", String(queueOffset), "--search="]', panel)
        self.assertIn('["list", "--section", "history", "--offset", String(pageOffset), "--search=" + query]', panel)
        self.assertIn("listing.run(queueArgs)", panel)
        self.assertIn("history.run(listArgs)", panel)
        # A drag in the queue stops both from replacing the rows under the pointer.
        for name in ("refresh", "refreshEarlier"):
            with self.subTest(function=name):
                self.assertIn("if (reordering) return", self.body(panel, f"function {name}()"))
        self.assertIn("interval: root.busy ? 1000 : root.opened ? 4000 : 20000", panel)
        # History is read again when the queue reply says it changed, never while closed.
        self.assertIn("if (changed && root.opened) root.refreshEarlier()", panel)

    def test_new_queue_commands_are_wired(self):
        panel, view = self.read("Panel"), self.read("DownloadsView")
        self.assertIn('onClearQueueRequested: root.invoke(["clear-queue"])', panel)
        self.assertIn('invoke(["take", id])', panel)
        self.assertIn("composer.load(result.url, result.options || {})", panel)
        # Only the confirmation's filled button clears the queue.
        self.assertEqual(view.count("pane.clearQueueRequested()"), 1)
        self.assertIn('onClicked: pane.confirming = "queue"', view)
        self.assertIn('if (pending === 0 && confirming === "queue") confirming = ""', view)
        self.assertIn('onVisibleChanged: if (!visible) confirming = ""', view)

    def test_hidden_areas_stay_instantiated(self):
        panel = self.read("Panel")
        # Site rules and option validation decide whether a download may start,
        # so their components are never behind a Loader.
        for name in ("Panel", "SettingsView", "OptionsSheet", "Section", "Composer"):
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

    def test_studio_is_a_page_of_the_panel(self):
        panel = self.read("Panel")
        self.assertRegex(panel, r"\bStudio\s*\{")
        self.assertIn("yielding: studio.choosing", panel)
        opened = self.body(panel, "function openStudio(path, mode)")
        self.assertIn('page = "studio"', opened)
        self.assertIn("studio.openFile(path, mode", opened)
        self.assertIn("onStudioRequested: (path, mode) => root.openStudio(path, mode)", panel)

    def test_removed_areas_are_not_instantiated(self):
        for name in ("Panel", "Composer", "DownloadsView"):
            source = self.read(name)
            for gone in ("Tools", "Spotify", "Automation", "Archive", "ClipboardMonitor"):
                with self.subTest(file=name, component=gone):
                    self.assertNotRegex(source, rf"\b{gone}\s*\{{")
        self.assertFalse((WIDGET / "ClipboardMonitor.qml").exists())

    def test_clipboard_is_read_once_on_open(self):
        panel = self.read("Panel")
        # No watcher: nothing in the widget follows the clipboard while the panel is closed.
        for file in WIDGET.glob("*.qml"):
            with self.subTest(file=file.name):
                self.assertNotIn("--watch", file.read_text())
        opened = self.body(panel, "onOpenedChanged:")
        self.assertIn("if (watchClipboard && !composer.linkText) paste(true)", opened)
        reader = self.body(panel, "id: clipboard")
        self.assertIn("links.length === 1", reader)
        self.assertIn("!composer.linkText", reader)
        self.assertIn('setting("watchClipboard", false)', panel)

    def test_composer_recognises_what_the_field_holds(self):
        composer = self.read("Composer")
        self.assertIn('? "batch"', composer)
        self.assertIn('? "spotify" : "single"', composer)
        self.assertIn('readonly property string link: kind === "single" ? source : ""', composer)
        for card in ("SpotifyCard", "BatchCard", "ScheduleCard"):
            with self.subTest(card=card):
                self.assertRegex(composer, rf"\b{card}\s*\{{")
        for value in ("now", "schedule", "record", "subscribe"):
            with self.subTest(menu=value):
                self.assertIn(f'value: "{value}"', composer)
        self.assertIn("function load(link, options)", composer)
        # The Spotify flow never starts from a button: it follows the field.
        sync = self.body(composer, "function syncSpotify()")
        self.assertIn("spotifyFlow.start(source)", sync)
        self.assertIn("spotifyFlow.cancel()", sync)

    def test_stub_interfaces(self):
        expected = {
            "SpotifyFlow": ["property string phase", "property var candidates", "property string selectedFile",
                            "property var session", "function start(linkOrPath)", "function openExportify()",
                            "function useFile(path)", "function pickFile(path)", "function cancel()",
                            "function confirm()", "signal queued(int added, int reviewCount)",
                            "signal failure(string message)"],
            "SpotifyCard": ["required property var flow", "required property var catalog",
                            "required property var options", "signal reviewRequested()"],
            "ReviewPage": ["required property var flow", "signal closed()"],
            "BatchCard": ["required property var links", "required property string file",
                          "readonly property int readyCount", "readonly property string primaryLabel",
                          "function submit()", "signal submitted(int count)", "signal failure(string message)",
                          "signal cancelled()"],
            "Schedules": ["property var rules", "property var service", "function refresh()",
                          "function create(kind, link, options, fields)", "function act(id, op)",
                          "function enableTimer()", "signal failure(string message)", "signal submitted()"],
            "ScheduleCard": ["required property string kind", "required property string link",
                             "required property var controller", "signal submitted()", "signal cancelled()"],
        }
        for name, members in expected.items():
            source = self.read(name)
            for member in members:
                with self.subTest(file=name, member=member):
                    self.assertIn(member, source)

    def test_menu_stays_inside_the_panel(self):
        menu = self.read("PopMenu")
        self.assertIn("onAboutToShow: place()", menu)
        self.assertIn("flipped ? -height - gap : parent.height + gap", menu)
        self.assertIn("Math.max(0, Math.min(wanted, areaWidth - width))", menu)
