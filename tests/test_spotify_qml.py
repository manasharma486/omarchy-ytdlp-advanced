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


def block(source, start):
    """Return the brace-delimited block beginning at the first '{' at or after start."""
    opening = source.index("{", start)
    depth = 0
    for pos, char in enumerate(source[opening:], start=opening):
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening:pos + 1]
    raise AssertionError("unbalanced block")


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

    def test_only_expected_helpers_and_actions(self):
        for word in ("main.py", "jobs", '"add"', "yt-dlp", "ytdlp", "yt_dlp",
                     "download.py", "batch.py", "FolderField", "submitted"):
            with self.subTest(word=word):
                self.assertNotIn(word, self.source)
        for word in ("install", "plan", "doctor", "disk"):
            with self.subTest(action=word):
                self.assertNotRegex(self.source, rf"\b{word}\b")
        self.assertEqual(set(re.findall(r"[\w.]+\.py\b", self.source)), {"transfer.py", "toolbox.py"})
        commands = re.findall(r'Qt\.resolvedUrl\("\.\./([^"]+)"\)', self.source)
        self.assertEqual(commands, ["transfer.py", "toolbox.py"])

        transfer_actions = set(re.findall(r'\b(?:send|queue)\(\{\s*action:\s*"(\w+)"', self.source))
        self.assertEqual(transfer_actions, {"status", "import", "show", "match", "select", "export"})
        queue_ops = set(re.findall(r'\bqueuer\.operation\s*=\s*"(\w+)"', self.source))
        queue_payload_actions = set(re.findall(r'const payload = \{\s*action:\s*"(\w+)"', self.source))
        self.assertEqual(queue_ops, {"preview", "enqueue"})
        self.assertEqual(queue_payload_actions, {"preview", "enqueue"})
        all_actions = set(re.findall(r'\baction:\s*"(\w+)"', self.source))
        self.assertEqual(all_actions, transfer_actions | queue_ops)

        # Auth-sensitive queue options are never enabled automatically.
        self.assertNotRegex(self.source, r"\ballowAuth:\s*true\b")
        calls = re.findall(r"\bbeginQueue\(((?:[^()]|\([^()]*\))*)\)", self.source)
        self.assertEqual(len(calls), 5)  # 1 definition + 4 call sites
        allow_calls = [call for call in calls if call.strip().endswith(", true")]
        self.assertEqual(allow_calls, ["root.pendingAuthUrls.slice(), true"])
        self.assertEqual(len([call for call in calls if call.strip().endswith(", false")]), 3)
        self.assertRegex(
            self.source,
            r'text: root\.catalog\.t\("spotify\.confirmQueue"\)\.arg\(root\.pendingAuthUrls\.length\)\s*'
            r'onClicked: root\.beginQueue\(root\.pendingAuthUrls\.slice\(\), true\)',
        )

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
        self.assertEqual(source.count('onStarted: { write(payload); payload = ""; stdinEnabled = false }'), 2)
        commands = re.findall(r"command: \[[^\n]*\]", source)
        self.assertEqual(len(commands), 2)
        for command in commands:
            self.assertNotIn("payload", command)
            self.assertNotIn("client", command)

    def test_network_and_ownership_are_opt_in(self):
        self.assertIn("property bool own: false", self.source)
        self.assertIn("own: root.own", self.source)
        self.assertRegex(self.source, r"enabled: !root\.busy && root\.own && ")
        self.assertIn("text: root.catalog.t(\"spotify.own\")", self.source)
        self.assertIn("onClicked: root.own = !root.own", self.source)
        self.assertIn("property bool network: true", self.source)
        self.assertIn("onClicked: root.network = !root.network", self.source)
        self.assertIn("own: root.own, network: root.fromFile ? root.network : true", self.source)
        # Signed-in or custom network options require explicit confirmation before queueing.
        signed_in = re.search(r"readonly property bool signedInOptions:[^\n]*\n[^\n]*", self.source)
        self.assertIsNotNone(signed_in)
        for field in ("browser", "cookies_file", "proxy", "referer", "headers"):
            with self.subTest(field=field):
                self.assertIn(field, signed_in.group(0))
        self.assertRegex(
            self.source,
            r"if \(root\.signedInOptions && !allowAuth\) \{\s*pendingAuthUrls = clean[\s\S]*?return\s*\}",
        )
        self.assertIn("visible: root.pendingAuthUrls.length > 0", self.source)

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


class SpotifyIntegrationQml(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = (ROOT / "omarchy" / "Tools.qml").read_text()
        cls.panel = (ROOT / "omarchy" / "Panel.qml").read_text()
        cls.catalogs = {
            language: json.loads((CATALOGS / f"{language}.json").read_text())
            for language in LANGUAGES
        }

    def test_tools_bridges_spotify_component(self):
        self.assertIn("signal spotifyQueued(int added, int skipped, int reviewCount)", self.tools)
        self.assertIn("signal spotifyReviewNeeded(string sessionName, int queuedCount, int reviewCount)", self.tools)
        self.assertIn('function startSpotify(url) { page = "spotify"; spotifyPane.startFromUrl(url) }', self.tools)
        self.assertIn('function openSpotifyReview() { page = "spotify"; spotifyPane.showReview() }', self.tools)
        match = re.search(r"\bSpotify\s*\{", self.tools)
        self.assertIsNotNone(match)
        text = block(self.tools, match.start())
        self.assertIn("id: spotifyPane", text)
        self.assertIn("options: root.options", text)
        self.assertIn("root.submitted()", text)
        self.assertIn("root.spotifyQueued(added, skipped, reviewCount)", text)
        self.assertIn("root.spotifyReviewNeeded(sessionName, queuedCount, reviewCount)", text)

    def test_panel_routes_spotify_urls_and_translates_banner(self):
        self.assertRegex(self.panel, r"function isSpotifyUrl\(url\)\s*\{")
        self.assertIn("open\\.spotify\\.com", self.panel)
        self.assertIn("spotify:(?:track|playlist):[0-9A-Za-z]{22}", self.panel)
        self.assertRegex(
            self.panel,
            r"enabled: !!root\.link && root\.ready && !inspection\.running && !root\.isSpotifyUrl\(root\.link\)",
        )
        match = re.search(r"function submit\(inspect\)\s*\{", self.panel)
        self.assertIsNotNone(match)
        body = block(self.panel, match.start())
        self.assertIn("if (isSpotifyUrl(link))", body)
        self.assertIn("if (inspect || !link || !ready) return", body)
        self.assertIn("toolsPane.startSpotify(target)", body)
        self.assertLess(body.index("toolsPane.startSpotify(target)"), body.index('invoke(["add"'))
        self.assertIn("root.isSpotifyUrl(link)", block(self.panel, self.panel.index("id: clipboard")))
        self.assertIn("id: toolsPane", self.panel)
        self.assertIn("onSpotifyQueued:", self.panel)
        self.assertIn("onSpotifyReviewNeeded:", self.panel)

        expected = {
            "spotifyBannerQueued": 1,
            "spotifyBannerReview": 2,
            "spotifyReview": 0,
        }
        for key, wanted in expected.items():
            matches = list(re.finditer(
                re.escape(f'strings.t("{key}")') + r"((?:\s*\.arg\((?:[^()]|\([^()]*\))*\))*)",
                self.panel,
            ))
            self.assertTrue(matches, f"missing literal lookup for {key}")
            for match in matches:
                self.assertEqual(match.group(1).count(".arg("), wanted, key)
            english_placeholders = PLACEHOLDER.findall(self.catalogs["en"][key])
            self.assertEqual(len(set(english_placeholders)), wanted, key)
            for language, catalog in self.catalogs.items():
                with self.subTest(language=language, key=key):
                    self.assertIn(key, catalog)
                    self.assertTrue(catalog[key].strip())
                    self.assertCountEqual(PLACEHOLDER.findall(catalog[key]), english_placeholders)


if __name__ == "__main__":
    unittest.main()
