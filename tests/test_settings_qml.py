"""Source-level invariants of the Settings page (SettingsView, Preferences, Health)."""
import json
from pathlib import Path
import re
import unittest

import toolbox

ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "omarchy"


def read(name):
    return (QML / f"{name}.qml").read_text()


def body(source, head):
    """The brace-balanced block that starts at `head`."""
    start = source.index(head)
    depth = 0
    for index in range(source.index("{", start), len(source)):
        depth += {"{": 1, "}": -1}.get(source[index], 0)
        if depth == 0:
            return source[start:index + 1]
    raise AssertionError(f"unbalanced block: {head}")


class PackageInstall(unittest.TestCase):
    """A package is installed only after its plan was shown and its own button clicked."""

    def setUp(self):
        self.health = read("Health")

    def test_the_command_is_never_built_in_qml(self):
        for name in ("Health", "SettingsView", "Preferences"):
            source = read(name)
            with self.subTest(file=name):
                for word in ("pkexec", "pacman", "sudo", "--noconfirm"):
                    self.assertNotIn(word, re.sub(r"//[^\n]*", "", source))
        # The only command lines in Health start the two local helpers (engine.py goes through JsonCommand).
        commands = re.findall(r"command: \[([^\n]*)", self.health)
        self.assertEqual(len(commands), 2)
        self.assertTrue(all(line.startswith('"python3", decodeURIComponent(String(Qt.resolvedUrl("../')
                            for line in commands))
        self.assertEqual(re.findall(r'resolvedUrl\("\.\./(\w+\.py)"\)', self.health), ["toolbox.py", "transfer.py"])
        # The backend builds it, from a fixed list of packages.
        self.assertEqual(toolbox.package_command("ffmpeg")[:2], ["/usr/bin/pkexec", "/usr/bin/pacman"])
        with self.assertRaises(ValueError):
            toolbox.package_command("ffmpeg; rm -rf ~")
        # Health also installs the one optional Python library Spotify matching needs.
        self.assertEqual(toolbox.LIBRARIES, {"python-ytmusicapi"})
        self.assertEqual(toolbox.package_command("python-ytmusicapi"),
                         ["/usr/bin/pkexec", "/usr/bin/pacman", "-S", "--needed", "--noconfirm", "--",
                          "python-ytmusicapi"])
        for other in ("python-requests", "python-ytmusicapi ", "ytmusicapi", ""):
            with self.subTest(package=other), self.assertRaises(ValueError):
                toolbox.package_command(other)

    def test_install_needs_a_shown_plan(self):
        run = body(self.health, "function run(action, packageName)")
        install = body(run, 'if (action === "install")')
        # No plan, no install; and the package is the plan's, never an argument.
        self.assertLess(install.index("if (!plan) return"), install.index("payload.package = plan.package"))
        self.assertNotIn("packageName", install)
        self.assertIn("payload.package = packageName", body(run, 'if (action === "plan")'))
        # A plan only becomes visible state while the section is on screen.
        self.assertIn("if (health.shown && health.expanded) health.plan = data", self.health)
        # Leaving the page or closing the section drops it.
        self.assertIn("plan = null", body(self.health, "onShownChanged:"))
        self.assertIn("if (!opened) plan = null", self.health)

    def test_install_has_one_explicit_button(self):
        self.assertEqual(len(re.findall(r'run\("install"\)', self.health)), 1)
        for name in ("SettingsView", "Preferences"):
            self.assertNotIn('"install"', read(name))
        card = body(self.health, "Card {\n    visible: !!health.plan")
        self.assertIn('onClicked: health.run("install")', card)
        button = body(card, "Action {\n        primary: true")
        self.assertIn('text: health.catalog.t("tools.authorize")', button)
        self.assertIn("enabled: !health.busy && !!health.plan", button)
        # The card shows what the backend said: package list and exact command.
        self.assertIn("health.plan?.packages", card)
        self.assertIn('text: health.plan?.command || ""', card)
        self.assertIn("onClicked: health.plan = null", card)
        # "Install" on a missing item and on the system engine only asks for the plan.
        self.assertEqual(len(re.findall(r'health\.run\("plan", ', self.health)), 2)
        # Nothing installs from a handler, a timer or a reply.
        handler = body(self.health, "onStreamFinished:")
        self.assertNotIn('run("install")', handler)
        self.assertNotIn('run("plan"', handler)

    def test_plan_text_is_plain(self):
        for name in ("Health", "SettingsView", "Preferences"):
            with self.subTest(file=name):
                self.assertNotRegex(read(name), r"\bText\s*\{")
                self.assertNotIn("Text.RichText", read(name))
                self.assertNotIn("Text.StyledText", read(name))


class Processes(unittest.TestCase):
    """Nothing runs until the panel opens (engine status) or the page shows."""

    def test_nothing_starts_at_load(self):
        for name in ("Health", "SettingsView", "Preferences"):
            source = read(name)
            with self.subTest(file=name):
                self.assertNotIn("Component.onCompleted", source)
                self.assertNotRegex(source, r"\brunning: true")
                self.assertNotRegex(source, r"\bTimer\s*\{")
                self.assertNotRegex(source, r"\bLoader\s*\{")
                self.assertNotRegex(source, r"\bSubHeader\s*\{")

    def test_what_starts_when(self):
        health, settings, prefs = read("Health"), read("SettingsView"), read("Preferences")
        self.assertIn('onActiveChanged: if (active && !engineKnown && !engine.running) engine.run(["status"])', health)
        self.assertIn("if (shown) scan()", body(health, "onShownChanged:"))
        self.assertIn("shown: root.visible", settings)
        self.assertIn("onVisibleChanged: if (visible) preferences.refresh()", settings)
        self.assertNotIn("onVisibleChanged", prefs)
        # Network actions on the engine are buttons.
        for action in ("install", "check", "rollback", "auto"):
            with self.subTest(action=action):
                calls = re.findall(r'[^\n]*engine\.run\(\["%s"[^\n]*' % action, health)
                self.assertEqual(len(calls), 1)
                self.assertIn("onClicked:", calls[0])

    def test_background_timer_is_reachable_without_a_schedule(self):
        health = read("Health")
        # Reading the state is part of the scan; changing it is a button each.
        self.assertIn('background.run(["timer", "status"])', body(health, "function scan()"))
        for action in ("install", "remove"):
            with self.subTest(action=action):
                calls = re.findall(r'[^\n]*background\.run\(\["timer", "%s"[^\n]*' % action, health)
                self.assertEqual(len(calls), 1)
                self.assertIn("onClicked:", calls[0])
        # The row sits in "Change engine", after the Auto-update toggle, and needs no rule.
        card = body(health, "Card {\n    visible: health.changing")
        self.assertLess(card.index('engine.run(["auto"'), card.index('background.run(["timer", "install"]'))
        self.assertIn("visible: !!health.service && (health.managed || !!health.service.installed)", card)
        self.assertNotIn("rules", health)

    def test_each_javascript_runtime_has_its_own_line(self):
        health = read("Health")
        programs = body(health, "readonly property var programs:")
        self.assertIn('"deno")', programs)
        self.assertIn('"nodejs")', programs)
        for package in ("deno", "nodejs"):
            self.assertEqual(toolbox.package_command(package)[-1], package)
        # The runtime that is not needed is listed but is not an issue.
        self.assertIn("missing.filter(item => !item.spare).length", health)

    def test_release_notes_open_only_a_web_address(self):
        health = read("Health")
        self.assertEqual(health.count("Qt.openUrlExternally"), 1)
        action = body(health, "Action {\n        // Only a web address")
        self.assertIn(r"visible: /^https:\/\/[^\s]+$/.test(health.check?.notes", action)


class Page(unittest.TestCase):
    def test_sections(self):
        settings = read("SettingsView")
        order = ['"settings.general"', "Preferences {", "Health {", '"settings.stats"', '"settings.about"']
        places = [settings.index(mark) for mark in order]
        self.assertEqual(places, sorted(places))
        for key in ("settings.clipboardOpen", "settings.notify", "settings.parallel"):
            self.assertIn(f'root.catalog.t("{key}")', settings)
        self.assertIn('root.optionChanged("completion", checked ? undefined : "notify")', settings)
        self.assertIn('checked: root.options.completion === "notify"', settings)

    def test_site_lookup_contract(self):
        settings, prefs = read("SettingsView"), read("Preferences")
        for line in ("readonly property string siteLink: preferences.link",
                     "readonly property string siteHost: preferences.selectedHost",
                     "readonly property bool siteLoaded: preferences.loaded",
                     "readonly property bool siteResolving: preferences.resolving",
                     "preferences.lookup(link)", "root.siteLookupStarted()"):
            self.assertIn(line, settings)
        self.assertIn("readonly property bool resolving: !!selectedHost && !loaded && library.running", prefs)
        # Remembering never includes sign-in details, folders or the engine.
        portable = body(prefs, "function portable()")
        for key in ("browser", "cookies", "proxy", "headers", "dest", "engine", "completion"):
            self.assertNotIn(f'"{key}', portable)

    def test_applied_site_follows_what_is_applied(self):
        settings, prefs = read("SettingsView"), read("Preferences")
        # A site-list reply re-applies only for a link host not answered yet, so
        # "Apply now" on another site survives reopening Settings.
        reply = body(prefs, "onSuccess: function(result) {\n      const changed")
        self.assertIn("if (changed || prefs.resolvedHost !== prefs.selectedHost) prefs.applyCurrent()", reply)
        self.assertNotIn("prefs.appliedHost !== prefs.selectedHost", reply)
        self.assertIn("resolvedHost = selectedHost", body(prefs, "function applyCurrent(fromLookup)"))
        self.assertNotIn("resolvedHost", body(prefs, "function applySite(host)"))
        # The badge is dropped when the panel drops the site settings.
        self.assertIn('onPatchAppliedChanged: if (!patchApplied) appliedHost = ""', prefs)
        self.assertIn("patchApplied: root.siteApplied", settings)

    def test_import_is_previewed_first(self):
        prefs = read("Preferences")
        apply = body(prefs, "function importBackup()")
        self.assertIn("confirming && digest", apply)
        self.assertIn('["import", transferPath, "--expected", digest]', apply)
        self.assertEqual(prefs.count('.run(["import"'), 1)
        self.assertIn("confirming = false", body(prefs, "function setTransferPath(text)"))

    def test_health_dot(self):
        health, settings = read("Health"), read("SettingsView")
        self.assertIn("readonly property bool needsAttention: engineMissing || programMissing", health)
        self.assertIn("readonly property bool needsAttention: health.needsAttention", settings)
        self.assertIn('"python-ytmusicapi"', health)
        self.assertIn("health.attentionOne", health)
        self.assertIn("health.attentionMany", health)

    def test_version_comes_from_the_manifest(self):
        settings = read("SettingsView")
        self.assertIn('Qt.resolvedUrl("../manifest.json")', settings)
        version = json.loads((ROOT / "manifest.json").read_text())["version"]
        self.assertNotIn(version, settings)
        self.assertIn("#readme", settings)


if __name__ == "__main__":
    unittest.main()
