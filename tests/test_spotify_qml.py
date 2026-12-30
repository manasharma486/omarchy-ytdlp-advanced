"""Static checks for the Spotify import (SpotifyFlow, SpotifyCard, ReviewPage); no Omarchy session needed."""
import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
QML = ROOT / "omarchy"
FILES = ("SpotifyFlow.qml", "SpotifyCard.qml", "ReviewPage.qml")
CATALOGS = QML / "i18n"
LANGUAGES = ("en", "de", "es-MX", "fr", "hi", "pt-BR")
PLACEHOLDER = re.compile(r"%[0-9]+")
PREFIXES = ("spotify.", "review.")


def uncommented(source):
    """The source without // comments (a "//" inside a link has no space before it)."""
    return re.sub(r"(?m)(^|[ \t])//[^\n]*", "", source)


def code(source):
    """The source without comments and string contents, for structure checks."""
    source = uncommented(source)
    source = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', source)
    return re.sub(r"(?<=[(=:,&|!]) */(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/[a-z]*", " 0", source)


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


def function(source, name):
    return block(source, source.index(f"function {name}("))


class Sources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = {name: (QML / name).read_text() for name in FILES}
        cls.flow, cls.card, cls.page = (uncommented(cls.raw[name]) for name in FILES)
        cls.all = "\n".join((cls.flow, cls.card, cls.page))
        cls.panel = (QML / "Panel.qml").read_text()
        cls.composer = (QML / "Composer.qml").read_text()
        cls.catalogs = {language: json.loads((CATALOGS / f"{language}.json").read_text()) for language in LANGUAGES}


class Strings(Sources):
    def test_old_page_is_gone(self):
        self.assertFalse((QML / "Spotify.qml").exists())
        for name in sorted(path.name for path in QML.glob("*.qml")):
            with self.subTest(file=name):
                self.assertNotRegex((QML / name).read_text(), r"\bSpotify \{")

    def test_strings_come_from_literal_keys(self):
        for name, source in zip(FILES, (self.flow, self.card, self.page)):
            with self.subTest(file=name):
                calls = re.findall(r"\bt\(([^)]*)\)", source)
                self.assertTrue(calls)
                for call in calls:
                    self.assertRegex(call, r'^"[\w.-]+"$')
                self.assertEqual(len(calls), len(re.findall(r'\bcatalog\.t\("[\w.-]+"\)', source)))
                self.assertNotRegex(source, r"\btr(?:Key|Option)?\(")
                # No user-visible literal text: every text comes from the catalog, data or a glyph.
                for literal in re.findall(r'\b(?:text|placeholderText|placeholder|tooltipText|title): "([^"]*)"', source):
                    self.assertRegex(literal, r"^(?:\\u\{F[0-9A-F]{4}\})?$")

    def test_every_key_is_translated_and_used(self):
        used = set(re.findall(r'\bcatalog\.t\("([\w.-]+)"\)', self.all))
        elsewhere = set(re.findall(r'\bt\("([\w.-]+)"\)', self.panel))
        english = self.catalogs["en"]
        for key in sorted(used):
            for language, strings in self.catalogs.items():
                with self.subTest(language=language, key=key):
                    self.assertIsInstance(strings.get(key), str)
                    self.assertTrue(strings[key].strip())
                    self.assertCountEqual(PLACEHOLDER.findall(english[key]), PLACEHOLDER.findall(strings[key]))
        owned = {key for key in english if key.startswith(PREFIXES)}
        self.assertEqual(owned - used - elsewhere, set(), "unused keys")
        self.assertTrue({key for key in used if key.startswith(PREFIXES)} <= owned)

    def test_placeholders_are_all_filled(self):
        for key, text in self.catalogs["en"].items():
            if isinstance(text, dict):  # a plural entry (read with tn()): its forms take the same arguments
                text = text["other"]
            wanted = len(set(PLACEHOLDER.findall(text)))
            for match in re.finditer(r"(fill\(\w+\.)?" + re.escape(f'catalog.t("{key}")')
                                     + r"((?:\s*\.arg\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))*)(,\s*\[[^\]]*\]\))?", self.all):
                with self.subTest(key=key):
                    if match.group(1):  # fill(template, [values]): one value per placeholder
                        self.assertEqual(match.group(2), "")
                        self.assertEqual(len(match.group(3).split(",")) - 1, wanted)
                    else:
                        self.assertEqual(match.group(2).count(".arg("), wanted)

    def test_names_from_files_are_filled_in_one_pass(self):
        # A file, playlist or path name may hold "%1": it is never the template of a second .arg().
        for source, owner in ((self.card, "card"), (self.page, "page")):
            self.assertIn('return String(template).replace(/%([1-9])/g, (whole, digit) => Number(digit) <= values.length '
                          '? String(values[Number(digit) - 1]) : whole)', function(source, "fill"))
        self.assertEqual(self.card.count('card.fill(card.catalog.t("spotify.alsoRow"), [card.shorten('), 2)
        self.assertIn('page.fill(page.catalog.t("review.exported"),', self.page)
        self.assertNotRegex(self.all, r"\.arg\([^\n]*(?:modelData\.name|\.path\b)[^\n]*\)\.arg\(")

    def test_plain_text_and_bounded_views(self):
        for name, source in zip(FILES, (self.flow, self.card, self.page)):
            with self.subTest(file=name):
                self.assertNotRegex(source, r"\bText\s*\{")
                self.assertNotIn("SubHeader", source)
                self.assertNotIn("Text.RichText", source)
                self.assertNotIn("Text.StyledText", source)
        self.assertEqual(self.page.count("ListView {"), 1)
        self.assertEqual(self.page.count("clip: true"), 1)
        self.assertEqual(len(re.findall(r"Layout\.preferredHeight: Math\.min\(contentHeight, ", self.page)), 1)
        # Only a few listed files and at most three candidates are ever laid out without a view.
        self.assertIn("files.filter(file => file.path !== chosenPath).slice(0, 4)", self.card)
        self.assertIn("match.candidates.slice(0, 3)", self.flow)
        # Not visual, and never shown.
        self.assertRegex(self.flow, r"Item \{\s*id: flow\s*visible: false")

    def test_brackets_balance(self):
        pairs = {")": "(", "]": "[", "}": "{"}
        for name in FILES:
            stack = []
            for character in code(self.raw[name]):
                if character in "([{":
                    stack.append(character)
                elif character in pairs:
                    self.assertTrue(stack and stack.pop() == pairs[character], f"unbalanced {character} in {name}")
            self.assertEqual(stack, [], name)


class Helpers(Sources):
    def test_only_the_controller_runs_programs(self):
        for name, source in (("SpotifyCard.qml", self.card), ("ReviewPage.qml", self.page)):
            for word in ("Process", "Quickshell.Io", "python3", ".py", "Timer", "openUrlExternally", "resolvedUrl",
                         "JSON.stringify", "XMLHttpRequest", "fetch("):
                with self.subTest(file=name, word=word):
                    self.assertNotIn(word, source)
        self.assertEqual(self.flow.count("Process {"), 3)
        self.assertNotIn("XMLHttpRequest", self.flow)
        self.assertNotIn("execDetached", self.all)

    def test_only_expected_helpers_and_actions(self):
        for word in ("main.py", "jobs", '"add"', "yt-dlp", "ytdlp", "yt_dlp", "download.py", "batch.py", "extras.py",
                     "json_command", "spotify.py", "ytmusic.py"):
            with self.subTest(word=word):
                self.assertNotIn(word, self.all)
        for word in ("install", "plan", "doctor", "disk"):
            with self.subTest(action=word):
                self.assertNotRegex(self.all, rf'"{word}"')
        self.assertEqual(set(re.findall(r"[\w.]+\.py\b", self.flow)), {"transfer.py", "toolbox.py"})
        commands = re.findall(r'Qt\.resolvedUrl\("\.\./([^"]+)"\)', self.flow)
        self.assertEqual(commands, ["transfer.py", "toolbox.py", "transfer.py"])  # requests, queueing, export listing

        transfer_actions = re.findall(r'\bqueue\(\{\s*action:\s*"(\w+)"', self.flow)
        self.assertEqual(sorted(transfer_actions), ["export", "import", "match", "match", "select", "show", "show",
                                                    "status", "status"])
        queue_ops = set(re.findall(r'\bqueuer\.operation\s*=\s*"(\w+)"', self.flow))
        queue_payload_actions = re.findall(r'const payload = \{\s*action:\s*"(\w+)"', self.flow)
        self.assertEqual(queue_ops, {"preview", "enqueue"})
        self.assertEqual(queue_payload_actions, ["preview", "enqueue"])
        # Folders are only ever listed; that request has one shape and one sender.
        listing = re.findall(r'const request = \{([^\n]*)\}', self.flow)
        self.assertEqual(listing, ['action: "exports", since: Math.floor(Date.now() / 1000) - 2592000, '
                                   'folders: extra, panel: true'])
        self.assertIn("const extra = plainScan ? [] : folders.filter(usableFolder).slice(-4)", function(self.flow, "scanExports"))
        all_actions = set(re.findall(r'\baction:\s*"(\w+)"', self.all))
        self.assertEqual(all_actions, set(transfer_actions) | queue_ops | {"exports"})
        # A request is one of the literal shapes above: nothing else reaches queue().
        calls = re.findall(r"(?<!function )\bqueue\(([^\n]*)", self.flow)
        self.assertEqual(len(calls), 9)
        for call in calls:
            self.assertTrue(call.startswith("{action: "), call)
        # The path completion is the shared folder field, in the card only.
        self.assertNotIn("FolderField", self.flow)
        self.assertNotIn("FolderField", self.page)
        self.assertEqual(self.card.count("FolderField {"), 2)

    def test_payloads_leave_through_stdin_only(self):
        self.assertEqual(self.flow.count('onStarted: { write(payload); payload = ""; stdinEnabled = false }'), 3)
        commands = re.findall(r"command: \[[^\n]*\]", self.flow)
        self.assertEqual(len(commands), 3)
        for command in commands:
            self.assertRegex(command, r'^command: \["python3", decodeURIComponent\(String\(Qt\.resolvedUrl\("\.\./'
                                      r'(?:transfer|toolbox)\.py"\)\)\.replace\(/\^file:\\/\\//, ""\)\)\]$')
        self.assertNotRegex(self.flow, r"\.command\s*=")
        self.assertNotIn("environment", self.flow)
        self.assertEqual(len(re.findall(r"\.payload = JSON\.stringify\(", self.flow)), 4)
        self.assertEqual(len(re.findall(r"\.payload = ", self.flow)), 4)
        self.assertEqual(len(re.findall(r"\bstdinEnabled = true\b", self.flow)), 3)

    def test_no_credentials_and_nothing_kept(self):
        for name in FILES:
            source = self.raw[name]  # comments included
            for word in ("credential", "secret", "password", "client_id", "clientId", "access_token", "SPOTIFY_",
                         "echoMode", "Authorization", "Bearer", "api.spotify.com", "accounts.spotify.com"):
                with self.subTest(file=name, word=word):
                    self.assertNotIn(word, source)
            # A request carries only what its literal shape names; the token is the request counter.
            self.assertNotRegex(source, r'kind: "url"')
            for word in ("PersistentProperties", "FileView", "JsonAdapter", "LocalStorage", "console.", "print(",
                         "Quickshell.env", "setText"):
                with self.subTest(file=name, word=word):
                    self.assertNotIn(word, source)
        self.assertEqual(re.findall(r'source: \{[^}]*\}', self.flow), ['source: {kind: "file", value: file}'])
        # The remembered folders are the panel's to save: the controller only reports them.
        self.assertEqual(len(re.findall(r"\bfoldersEdited\(", self.flow)), 3)  # signal, a folder added, a folder gone
        self.assertNotRegex(self.flow, r"(?<![.\w])folders = ")

    def test_stale_and_oversized_output_is_dropped(self):
        handle = function(self.flow, "handle")
        self.assertIn("if (transfer.token !== token || transfer.ended) return", handle)
        self.assertIn("data.rows.length > 100", handle)
        self.assertIn("incoming.length + data.rows.length > 10000", handle)
        self.assertIn("if (data.count !== incoming.length)", function(self.flow, "finish"))
        self.assertIn("if (finished !== queueToken || queuer.settled) return", function(self.flow, "settleQueue"))
        self.assertIn("if (pending.length >= 8)", function(self.flow, "queue"))
        self.assertRegex(function(self.flow, "finish"), r'if \(!/\^\[0-9a-f\]\{16\}\$/\.test\(id\)\)')
        stop = block(self.flow, self.flow.index("Component.onDestruction"))
        for name in ("transfer", "queuer", "scanner"):
            with self.subTest(process=name):
                self.assertIn(f"{name}.running = false", stop)


class Links(Sources):
    def test_only_expected_links_open(self):
        opened = re.findall(r"Qt\.openUrlExternally\(([^\n]*)\)", self.flow)
        self.assertEqual(opened, ['"https://exportify.app/"', "url", '"https://open.spotify.com/track/" + id'])
        self.assertEqual(self.all.count("exportify.app"), 1)  # one fixed HTTPS address, nothing appended
        self.assertEqual(sorted(set(re.findall(r'https?://[^"\s]*', self.all))),
                         ["https://exportify.app/", "https://music.youtube.com/watch?v=", "https://open.spotify.com/track/"])
        self.assertLess(self.flow.index('Qt.openUrlExternally("https://exportify.app/")'),
                        self.flow.index("function showFiles()"))
        self.assertIn('Qt.openUrlExternally("https://exportify.app/")', function(self.flow, "openExportify"))
        # Candidate and track links are built here from a checked id.
        self.assertIn('return /^[A-Za-z0-9_-]{11}$/.test(id) ? id : ""', function(self.flow, "videoId"))
        self.assertIn('function watchUrl(id) { return videoId(id) ? "https://music.youtube.com/watch?v=" + videoId(id) : "" }',
                      self.flow)
        listen = function(self.flow, "listen")
        self.assertIn("const url = watchUrl(candidateId)", listen)
        self.assertIn('if (url !== "") Qt.openUrlExternally(url)', listen)
        self.assertIn("candidates.some(candidate => candidate?.video_id === candidateId)", listen)
        self.assertIn('if (/^[A-Za-z0-9]{22}$/.test(id)) Qt.openUrlExternally("https://open.spotify.com/track/" + id)',
                      function(self.flow, "openTrack"))

    def test_links_from_the_data_are_never_used(self):
        # `url` is only ever the controller's own value; a candidate's "url" field is not read.
        self.assertEqual(set(re.findall(r"[\w)\]?]+\.url\b", self.all)), {"item.url"})
        ready = function(self.flow, "readyItems")
        self.assertIn("const url = watchUrl(selectedId(item.match))", ready)
        self.assertIn('if (url !== "") items.push({index: item.index, url: url})', ready)
        calls = re.findall(r"(?<!function )\bbeginQueue\(([^\n]*)\)", self.flow)
        self.assertEqual(calls, ["readyItems(false), true", "readyItems(true), false"])
        self.assertNotIn("beginQueue", self.card + self.page)
        # The pasted link goes to the backend's own check as data of a select request.
        self.assertIn("select(index, {link: link})", function(self.flow, "chooseLink"))
        self.assertIn('if (link === "" || link.length > 2048) return', function(self.flow, "chooseLink"))


class Consent(Sources):
    def test_own_is_sent_from_the_explicit_handler_only(self):
        self.assertEqual(len(re.findall(r"\bown\b", self.all)), 1)
        use = function(self.flow, "useFile")
        self.assertIn('queue({action: "import", source: {kind: "file", value: file}, own: true})', use)
        self.assertEqual(self.all.count('action: "import"'), 1)
        # The import is sent by useFile alone, and useFile is called by one button alone.
        self.assertEqual(len(re.findall(r"\buseFile\(", self.flow)), 1)   # the definition
        self.assertEqual(len(re.findall(r"\buseFile\(", self.page)), 0)
        self.assertEqual(len(re.findall(r"\buseFile\(", self.card)), 1)
        self.assertRegex(self.card, r'text: card\.catalog\.t\("spotify\.useFile"\)\s*'
                                    r"onClicked: card\.flow\.useFile\(card\.chosenPath\)")
        self.assertEqual(len(re.findall(r"\buseFile\(", self.panel + self.composer)), 0)
        # It checks before it sends.
        self.assertLess(use.index('if (working || phase !== "found" || !usableFolder(file)) return'), use.index("queue("))
        self.assertLess(use.index("if (!searchAvailable)"), use.index("queue("))
        # Finding, listing, selecting and typing a file never import it.
        for name in ("present", "start", "openExportify", "showFiles", "stopWatching", "watchExpired", "watchTick",
                     "scanExports", "scanned", "selectFile", "remember", "pickFile", "addFolder"):
            body = function(self.flow, name)
            with self.subTest(function=name):
                self.assertNotIn("import", body)
                self.assertNotIn("useFile", body)
                self.assertNotIn("beginQueue", body)
                self.assertNotIn("pipeline = true", body)
        self.assertEqual(self.flow.count("pipeline = true"), 1)
        self.assertIn("pipeline = true", use)
        # Enter in the path field selects or lists; it has no way to the import.
        picked = function(self.card, "picked")
        self.assertRegex(picked, r"card\.flow\.pickFile\(text\)\s*else card\.flow\.addFolder\(text\)")
        self.assertIn("onCommitted: path => card.picked(path)", self.card)

    def test_network_is_named_only_for_the_search(self):
        self.assertEqual(re.findall(r"queue\(\{action: \"(\w+)\"[^\n]*network: true", self.flow), ["match", "match"])
        self.assertEqual(len(re.findall(r"\bnetwork\b", self.all)), 2)
        # The search is started by the import the user asked for, or by "Search again".
        self.assertIn('queue({action: "match", session: id, network: true})', function(self.flow, "finish"))
        self.assertIn('queue({action: "match", session: session.id, network: true, retry: true})',
                      function(self.flow, "retryMissing"))
        # From the review page, or from the card's "Search YouTube Music" when tracks were not searched.
        self.assertEqual(len(re.findall(r"\bretryMissing\(", self.all)), 3)
        self.assertRegex(self.card, r'text: card\.catalog\.t\("spotify\.searchNow"\)\s*onClicked: card\.flow\.retryMissing\(\)')
        # The card says what matching sends, above the button that starts it, whenever that button shows.
        hint = self.card.index('text: card.catalog.t("spotify.networkHint")')
        self.assertLess(hint, self.card.index('text: card.catalog.t("spotify.useFile")'))
        self.assertRegex(self.card, r'Label \{\s*visible: card\.flow\.searchAvailable\s*text: card\.catalog\.t\("spotify\.networkHint"\)')
        self.assertIn("YouTube Music", self.catalogs["en"]["spotify.networkHint"])

    def test_earlier_imports_open_without_import_or_search(self):
        for name in ("listSessions", "openSession", "exportList", "clearChoice"):
            body = function(self.flow, name)
            with self.subTest(function=name):
                for word in ("import", "own", "network", "match\"", "pipeline = true", "beginQueue"):
                    self.assertNotIn(word, body)
        self.assertIn('queue({action: "status", sessions: true})', function(self.flow, "listSessions"))
        opening = function(self.flow, "openSession")
        self.assertLess(opening.index('if (working || phase !== "found" || !/^[0-9a-f]{16}$/.test(name)) return'),
                        opening.index('queue({action: "show", session: name})'))
        # The saved playlists are read only after the click on "Earlier imports…".
        self.assertEqual(len(re.findall(r"\blistSessions\(", self.all)), 2)
        self.assertRegex(self.card, r'text: card\.catalog\.t\("spotify\.earlier"\)\s*onClicked: \{\s*card\.earlier = true\s*'
                                    r"card\.flow\.listSessions\(\)")
        self.assertIn("data.sessions.slice(0, 6)", function(self.flow, "finish"))

    def test_search_failures_are_not_counted_as_not_found(self):
        publish = function(self.flow, "publish")
        self.assertIn('else if (track.outcome === "missing") missing += 1', publish)
        self.assertIn("else unsearched += 1", publish)
        self.assertIn("downloadCount = distinct.size", publish)  # a repeated track is queued once
        done = function(self.flow, "finish")
        self.assertIn('track.outcome === "error"', done)
        self.assertIn('fail(catalog.t("spotify.searchFailed").arg(Commons.I18n.formatNumber(failed)))', done)
        self.assertRegex(self.card, r"card\.flow\.downloadCount === 1 \? card\.catalog\.t\(\"spotify\.downloadOne\"\)")

    def test_review_page_export_and_clear(self):
        export = function(self.flow, "exportList")
        self.assertLess(export.index('!["csv", "json", "links"].includes(format) || !usableFolder(dest)'), export.index("queue("))
        self.assertIn('queue({action: "export", session: session.id, format: format, dest: dest})', export)
        self.assertRegex(self.page, r"onClicked: page\.flow\.exportList\(page\.format, target\.text\.trim\(\)\)")
        clear = function(self.flow, "clearChoice")
        self.assertIn("select(index, null)", clear)
        self.assertRegex(self.page, r'text: page\.catalog\.t\("review\.clear"\)\s*onClicked: page\.flow\.clearChoice\(line\.row\)')
        # Only the user's own choice counts as chosen, so a cleared row is not offered for download.
        self.assertIn("if (selectedId(data.match) && data.match.corrected === true) next[index] = true", function(self.flow, "finish"))
        # The track that was just queued gives way to the next one that needs a decision.
        self.assertIn("if (expanded >= 0 && !openQueued && isQueued(expanded) && visible) openFirst()", self.page)
        self.assertRegex(self.page, r'text: page\.catalog\.t\("review\.retry"\)\s*onClicked: page\.flow\.retryMissing\(\)')

    def test_search_missing_is_handled(self):
        self.assertIn("searchAvailable = data.ytmusicapi === true", function(self.flow, "finish"))
        self.assertRegex(self.card, r"visible: card\.flow\.searchAvailable\s*primary: true\s*"
                                    r'enabled: card\.chosenPath !== "" && !card\.flow\.working\s*'
                                    r'text: card\.catalog\.t\("spotify\.useFile"\)')
        self.assertRegex(self.card, r"visible: !card\.flow\.searchAvailable\s*primary: true\s*"
                                    r'text: card\.catalog\.t\("spotify\.openSettings"\)\s*'
                                    r"onClicked: card\.settingsRequested\(\)")

    def test_signed_in_options_need_the_explicit_confirmation(self):
        signed_in = re.search(r"readonly property bool needsAuthConfirm:[^\n]*\n[^\n]*", self.flow)
        self.assertIsNotNone(signed_in)
        for field in ("browser", "cookies_file", "proxy", "referer", "headers"):
            with self.subTest(field=field):
                self.assertIn(field, signed_in.group(0))
        self.assertNotRegex(self.all, r"\ballowAuth:\s*true\b")
        self.assertEqual(set(re.findall(r"\ballowAuth: (\w+)", self.flow)), {"queueAllowAuth"})
        self.assertEqual(re.findall(r"\bqueueAllowAuth = ([^\n]*)", self.flow), ["false", "needsAuthConfirm && authConfirmed"])
        begin = function(self.flow, "beginQueue")
        self.assertIn("if (working || !ready || !items.length) return", begin)
        self.assertLess(begin.index("if (needsAuthConfirm && !authConfirmed) return"), begin.index("queueChunks = "))
        # The controller never agrees on its own; each view has one explicit control that does.
        self.assertNotRegex(self.flow, r"authConfirmed = true")
        self.assertEqual(sorted(re.findall(r"authConfirmed = ([^\n]*)", self.flow)), ["false"] * 3)
        self.assertIn("onOptionsChanged: authConfirmed = false", self.flow)
        for name, source, owner in (("card", self.card, "card"), ("page", self.page, "page")):
            with self.subTest(view=name):
                self.assertEqual(len(re.findall(r"authConfirmed = ", source)), 1)
                self.assertRegex(source, rf'text: {owner}\.catalog\.t\("spotify\.authConfirm"\)\s*'
                                         rf"onClicked: {owner}\.flow\.authConfirmed = true")
                self.assertIn(f'{owner}.catalog.t("spotify.authQueueHint")', source)
                self.assertIn(f"readonly property bool gated: !!flow?.needsAuthConfirm && !flow.authConfirmed", source)
        self.assertRegex(self.card, r"enabled: card\.ready && !card\.gated && !card\.flow\.working")
        self.assertRegex(self.page, r"enabled: page\.chosen > 0 && !page\.gated && !page\.flow\.working && page\.flow\.ready")

    def test_queueing_is_previewed_then_signed(self):
        settle = function(self.flow, "settleQueue")
        self.assertIn('if (op === "preview" && Number(data.accepted) > 0 && data.signature) {', settle)
        self.assertIn("queueSignature = String(data.signature)", settle)
        pump = function(self.flow, "pumpQueue")
        self.assertIn("signature: queueSignature", pump)
        self.assertEqual(pump.count("links: queueCurrentLinks"), 2)  # what was previewed is what is queued
        self.assertEqual(pump.count("options: queueOptions"), 2)
        self.assertIn("chunks.push(links.slice(at, at + 500))", function(self.flow, "beginQueue"))
        # Each button queues through the controller's two entry points only.
        self.assertEqual(len(re.findall(r"\.confirm\(\)", self.card)), 1)
        self.assertEqual(len(re.findall(r"\.queueChosen\(\)", self.page)), 1)
        self.assertNotRegex(self.card, r"queueChosen")
        self.assertNotRegex(self.page, r"\.confirm\(\)")
        self.assertIn('if (phase !== "confirm") return', function(self.flow, "confirm"))


class Watch(Sources):
    def test_export_watch_is_bounded_and_idle_when_hidden(self):
        timers = [block(self.all, match.start()) for match in re.finditer(r"\bTimer \{", self.all)]
        self.assertEqual(len(timers), 1)
        self.assertIn("interval: 2000", timers[0])
        self.assertIn('running: flow.watching && flow.shown && flow.phase === "found"', timers[0])
        self.assertIn("onTriggered: flow.watchTick()", timers[0])
        self.assertIn("property bool watching: false", self.flow)
        self.assertIn("property bool shown: false", self.flow)
        scan = function(self.flow, "scanExports")
        guard = 'if (scanner.running || !shown || phase !== "found") return'
        self.assertIn(guard, scan)
        self.assertLess(scan.index(guard), scan.index("watchExpired()"))
        self.assertLess(scan.index("watchExpired()"), scan.index("scanner.running = true"))
        self.assertEqual(len(re.findall(r"\bscanner\.running = true\b", self.flow)), 1)
        # Listings start from the card appearing, the two clicks, the two-second timer, Stop
        # watching, a typed path and a forgotten folder only.
        self.assertEqual(len(re.findall(r"\bscanExports\b", self.flow)), 9)
        # Only the card says that it is on screen, and it follows its own visibility.
        self.assertEqual(re.findall(r"\bshown = [^\n]*", self.flow), ["shown = !!on"])
        self.assertEqual(len(re.findall(r"\bpresent\(", self.flow)), 2)  # definition, start() while shown
        self.assertEqual(re.findall(r"flow\.present\(([^)]*)\)", self.card), ["visible", "visible", "false"])
        self.assertIn("onVisibleChanged: if (flow) flow.present(visible)", self.card)
        present = function(self.flow, "present")
        self.assertLess(present.index('if (!shown || phase === "") return'), present.index("queue("))
        self.assertLess(present.index('if (!shown || phase === "") return'), present.index("scanExports()"))
        # The card asks only whether the search is installed; the saved playlists are not read for it.
        self.assertIn('queue({action: "status", sessions: false})', present)
        self.assertEqual(self.all.count('action: "status"'), 2)
        # Ten minutes from the click, on every path that lists.
        opening = function(self.flow, "openExportify")
        self.assertIn("watchSince = Math.floor(Date.now() / 1000)", opening)
        self.assertIn("watchUntil = Date.now() + 600000", opening)
        self.assertEqual(len(re.findall(r"\bwatchUntil = ", self.flow)), 1)
        self.assertEqual(len(re.findall(r"\bwatching = true\b", self.flow)), 1)
        self.assertIn("watching = true", opening)
        expired = function(self.flow, "watchExpired")
        self.assertIn("if (!watching || Date.now() <= watchUntil) return false", expired)
        self.assertIn("watching = false", expired)
        tick = function(self.flow, "watchTick")
        self.assertRegex(tick, r"^\{\s*watchExpired\(\)\s*scanExports\(\)\s*\}$")
        self.assertEqual(len(re.findall(r"\bwatchExpired\(\)", self.flow)), 5)  # definition, card shown, tick, listing, result
        stop = function(self.flow, "stopWatching")
        self.assertIn("watching = false", stop)
        self.assertRegex(self.card, r'text: card\.catalog\.t\("spotify\.exportifyStop"\)\s*onClicked: card\.flow\.stopWatching\(\)')
        for name in ("cancel", "useFile"):
            with self.subTest(function=name):
                self.assertIn("watching = false", function(self.flow, name))

    def test_a_new_export_must_be_stable_across_two_polls(self):
        landed = function(self.flow, "scanned")
        self.assertIn("if (finished !== scanToken || !scanner.exited || !scanner.gotOutput) return", landed)
        self.assertIn('if (!shown || phase !== "found") return', landed)
        self.assertIn('const mark = file.modified + ":" + file.tracks', landed)
        self.assertIn("seen[file.path] = mark", landed)
        self.assertIn("if (watchSeen[file.path] !== mark) continue", landed)
        self.assertLess(landed.index("if (watchSeen[file.path] !== mark) continue"), landed.index("listed.push(file)"))
        self.assertIn("watchSeen = seen", landed)
        # A listing may select a file; it never takes it.
        self.assertIn('if (fresh.length && (selectedFile === "" || autoPicked)) {', landed)
        for word in ("openUrlExternally", "queue(", "useFile", "transfer."):
            with self.subTest(word=word):
                self.assertNotIn(word, landed)
        # Listed paths are data: checked for shape and never opened or run from the panel.
        self.assertIn("raw.length < 65536", landed)
        self.assertIn("data.exports.slice(0, 5)", landed)
        self.assertIn('path.charAt(0) !== "/" || path.length > 4096', landed)
        self.assertIn('path !== folder + "/" + name', landed)
        usable = function(self.flow, "usableFolder")
        for check in ('text.charAt(0) === "/"', "text.length <= 4096", '!text.split("/").includes("..")'):
            with self.subTest(check=check):
                self.assertIn(check, usable)
        self.assertIn("text === text.trim()", usable)  # what the backend refuses is never sent
        # As many folders are kept as one listing looks at; one picked again moves to the end.
        remember = function(self.flow, "remember")
        self.assertIn("const next = folders.filter(item => item !== folder).concat([folder]).slice(-4)", remember)
        self.assertIn("foldersEdited(next)", remember)
        # A remembered folder that is gone is dropped instead of failing every listing, and a
        # listing refused for another reason is repeated for the download folder alone.
        self.assertIn("/^Not an existing folder: (.+)$/.exec(", landed)
        self.assertIn("foldersEdited(folders.filter(folder => folder !== lost[0]))", landed)
        self.assertIn("if (scanner.extras === 0) return", landed)
        self.assertIn("else plainScan = true", landed)
        self.assertIn("onFoldersChanged: plainScan = false", self.flow)

    def test_cancel_keeps_a_queued_import_for_review(self):
        cancel = function(self.flow, "cancel")
        self.assertIn("if (!anyQueued) dropSession()", cancel)
        self.assertLess(cancel.index("stopWork()"), cancel.index('phase = ""'))
        self.assertEqual(re.findall(r"\banyQueued = ([^\n]*)", self.flow), ["false", "false", "true"])
        self.assertIn("anyQueued = true", function(self.flow, "finishQueue"))
        done = function(self.flow, "finishQueue")
        self.assertLess(done.index('source = ""'), done.index("queued(added, reviewTracks.length)"))
        self.assertLess(done.index('phase = ""'), done.index("queued(added, reviewTracks.length)"))


class Integration(Sources):
    def test_panel_owns_the_flow_and_recognises_links(self):
        self.assertRegex(self.panel, r"function isSpotifyUrl\(url\)\s*\{")
        self.assertIn("open\\.spotify\\.com", self.panel)
        self.assertIn("spotify:(?:track|playlist):[0-9A-Za-z]{22}", self.panel)
        self.assertEqual(len(re.findall(r"\bSpotifyFlow \{", self.panel)), 1)
        flow = block(self.panel, self.panel.index("SpotifyFlow {"))
        for line in ("id: spotifyFlow", "catalog: strings", "options: root.options", "folders: root.spotifyFolders",
                     "ready: root.ready", "onFailure:", "onFoldersEdited:", "onQueued:"):
            with self.subTest(line=line):
                self.assertIn(line, flow)
        self.assertIn("spotifyFolders: root.spotifyFolders", self.panel)  # saved with the plugin settings
        page = block(self.panel, self.panel.index("ReviewPage {"))
        self.assertIn("flow: spotifyFlow", page)
        card = block(self.composer, self.composer.index("SpotifyCard {"))
        self.assertIn("flow: composer.spotifyFlow", card)
        self.assertIn('visible: composer.kind === "spotify"', card)
        # A Spotify link is never submitted as a download or inspected.
        self.assertRegex(self.panel, r"!root\.isSpotifyUrl\(root\.link\)")
        for source in (self.panel, self.composer):
            self.assertNotIn("api.spotify.com", source)
            self.assertNotIn('kind: "url"', source)

    def test_banner_strings(self):
        expected = {"spotifyBannerQueued": 1, "spotifyBannerReview": 1, "spotifyBannerQueuedOne": 0,
                    "spotifyBannerReviewOne": 0, "spotifyReview": 0, "review.title": 0, "review.left": 2}
        for key, wanted in expected.items():
            matches = list(re.finditer(
                re.escape(f'strings.t("{key}")') + r"((?:\s*\.arg\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\))*)", self.panel))
            self.assertTrue(matches, f"missing literal lookup for {key}")
            for match in matches:
                self.assertEqual(match.group(1).count(".arg("), wanted, key)
            english_placeholders = PLACEHOLDER.findall(self.catalogs["en"][key])
            self.assertEqual(len(set(english_placeholders)), wanted, key)
            for language, catalog in self.catalogs.items():
                with self.subTest(language=language, key=key):
                    self.assertTrue(catalog.get(key, "").strip())
                    self.assertCountEqual(PLACEHOLDER.findall(catalog[key]), english_placeholders)


if __name__ == "__main__":
    unittest.main()
