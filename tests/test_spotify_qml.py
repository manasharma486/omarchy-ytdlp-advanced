"""Static checks for the Spotify Import page; no Omarchy session needed."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "omarchy" / "Spotify.qml"
FRAGMENTS = ROOT / ".team" / "i18n42"
CATALOGS = ROOT / "omarchy" / "i18n"
LANGUAGES = ("en", "de", "es-MX", "fr", "hi", "pt-BR")
PLACEHOLDER = re.compile(r"%[0-9]+")


def table(language):
    """Strings for one language: the merged catalog, then the pending fragment."""
    merged = {}
    for path in (CATALOGS / f"{language}.json", FRAGMENTS / f"spotify.{language}.json"):
        if path.is_file():
            merged.update(json.loads(path.read_text()))
    return {key: value for key, value in merged.items() if key.startswith("spotify.")}


def code(source):
    """The source without comments and string contents, for structure checks."""
    source = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', source)
    source = re.sub(r"(?<=[(=:,&|!]) */(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*", " 0", source)
    return re.sub(r"//[^\n]*", "", source)


class SpotifyQml(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = SOURCE.read_text()
        cls.keys = set(re.findall(r'\bcatalog\.t\("(spotify\.[\w.-]+)"\)', cls.source))
        cls.tables = {language: table(language) for language in LANGUAGES}

    def test_every_key_is_translated(self):
        self.assertTrue(self.keys)
        for language, strings in self.tables.items():
            for key in sorted(self.keys):
                with self.subTest(language=language, key=key):
                    self.assertIn(key, strings)
                    self.assertTrue(strings[key].strip())

    def test_strings_come_from_literal_keys(self):
        # Every lookup is a literal spotify.* key, so the scan above is complete.
        calls = re.findall(r"\b(?:catalog\.)?t\(([^)]*)\)", self.source)
        self.assertEqual(len(calls), len(re.findall(r'\broot\.catalog\.t\("spotify\.[\w.-]+"\)', self.source)))
        self.assertNotRegex(self.source, r"\btr(?:Key|Option)?\(")

    def test_languages_agree(self):
        english = self.tables["en"]
        self.assertEqual(self.keys, set(english), "unused or missing keys")
        for language, strings in self.tables.items():
            with self.subTest(language=language):
                self.assertEqual(set(english), set(strings))
            for key in english.keys() & strings.keys():
                with self.subTest(language=language, key=key):
                    self.assertCountEqual(PLACEHOLDER.findall(english[key]), PLACEHOLDER.findall(strings[key]))

    def test_placeholders_are_all_filled(self):
        for key, text in self.tables["en"].items():
            wanted = len(set(PLACEHOLDER.findall(text)))
            for match in re.finditer(re.escape(f'catalog.t("{key}")') + r"((?:\s*\.arg\((?:[^()]|\([^()]*\))*\))*)", self.source):
                with self.subTest(key=key):
                    self.assertEqual(match.group(1).count(".arg("), wanted)

    def test_fragments_are_flat_strings(self):
        for language in LANGUAGES:
            path = FRAGMENTS / f"spotify.{language}.json"
            if not path.is_file():
                continue  # already merged into the catalogs
            for key, value in json.loads(path.read_text()).items():
                with self.subTest(language=language, key=key):
                    self.assertTrue(key.startswith("spotify."))
                    self.assertIsInstance(value, str)

    def test_nothing_retrieves_or_queues_recordings(self):
        for word in ("main.py", "toolbox.py", "jobs", "enqueue", '"add"', "yt-dlp", "ytdlp", "yt_dlp",
                     "download.py", "batch.py", "FolderField", "submitted"):
            with self.subTest(word=word):
                self.assertNotIn(word, self.source)
        self.assertEqual(re.findall(r"[\w.]+\.py\b", self.source), ["transfer.py"])
        actions = set(re.findall(r'\baction: "(\w+)"', self.source))
        self.assertEqual(actions, {"status", "import", "show", "match", "select", "export"})

    def test_brackets_balance(self):
        pairs = {")": "(", "]": "[", "}": "{"}
        stack = []
        for character in code(self.source):
            if character in "([{":
                stack.append(character)
            elif character in pairs:
                self.assertTrue(stack and stack.pop() == pairs[character], "unbalanced " + character)
        self.assertEqual(stack, [])

    def test_secret_is_masked_and_never_kept(self):
        source = self.source
        field = re.search(r"TextField\s*\{\s*id: clientSecret\b[^}]*\}", source)
        self.assertIsNotNone(field)
        self.assertIn("echoMode: TextInput.Password", field.group(0))
        # No storage of any kind in this component, and nothing is logged.
        for word in ("Settings", "PersistentProperties", "FileView", "JsonAdapter", "LocalStorage",
                     "console.", "print(", "Quickshell.env", "setText"):
            with self.subTest(word=word):
                self.assertNotIn(word, source)
        # The secret is read in exactly two places: the enabling check and the
        # stdin request; every assignment clears it.
        uses = re.findall(r"clientSecret\.text[^\n]*", source)
        self.assertEqual(len(uses), 5)
        cleared = re.findall(r"\bclientSecret\.text\s*=(?!=)\s*([^\n;}]*)", source)
        self.assertEqual([value.strip() for value in cleared], ['""', '""'])
        # Cleared as soon as the request is serialised, and again on hide.
        self.assertRegex(source, r'transfer\.payload = JSON\.stringify\(next\)\n\s*if \(online\) \{ clientId\.text = ""; clientSecret\.text = "" \}')
        self.assertEqual(source.count("client_secret"), 1)
        self.assertIn("next.credentials = {client_id: clientId.text.trim(), client_secret: clientSecret.text}", source)
        # The request leaves through stdin only and is dropped once written.
        self.assertIn('onStarted: { write(payload); payload = ""; stdinEnabled = false }', source)
        command = re.search(r"command: \[[^\n]*\]", source).group(0)
        self.assertNotIn("payload", command)
        self.assertNotIn("client", command)

    def test_network_and_ownership_are_opt_in(self):
        self.assertIn("property bool own: false", self.source)
        self.assertIn("property bool network: false", self.source)
        self.assertIn("own: root.own", self.source)
        self.assertRegex(self.source, r"enabled: !root\.busy && root\.own && ")

    def test_only_expected_links_open(self):
        opened = re.findall(r"Qt\.openUrlExternally\(([^\n]*)\)", self.source)
        self.assertEqual(len(opened), 2)
        self.assertIn('/^[A-Za-z0-9]{22}$/.test(id)) Qt.openUrlExternally("https://open.spotify.com/track/" + id)', self.source)
        self.assertIn('text.startsWith("https://music.youtube.com/watch?v=")', self.source)
        self.assertIn('text.startsWith("https://www.youtube.com/watch?v=")', self.source)
        self.assertIn("if (playable(url)) Qt.openUrlExternally(String(url))", self.source)

    def test_long_lists_are_bounded_views(self):
        self.assertEqual(self.source.count("ListView {"), 2)
        self.assertEqual(self.source.count("clip: true"), 2)
        self.assertEqual(len(re.findall(r"Layout\.preferredHeight: Math\.min\(contentHeight, ", self.source)), 2)
        self.assertNotRegex(self.source, r"\bText\s*\{")


if __name__ == "__main__":
    unittest.main()
