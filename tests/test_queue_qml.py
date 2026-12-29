"""Lightweight widget checks that also run on CI without an Omarchy session."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import unittest


WIDGET = Path(__file__).resolve().parents[1] / "omarchy"
NODE = shutil.which("node")


def run_js(script):
    """Run QML JavaScript lifted out of a component, in sloppy mode so bare names are globals."""
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=20)
    if done.returncode:
        raise AssertionError(done.stderr[-3000:])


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
        # "Remove from queue" sends the same command; only "Edit options" may refill the composer.
        self.assertIn("onEditRequested: id => root.editJob(id)", panel)
        self.assertIn('{value: "take", label: t("downloads.removeFromQueue")', self.read("JobRow"))
        # Only the confirmation's filled button clears the queue.
        self.assertEqual(view.count("pane.clearQueueRequested()"), 1)
        self.assertIn('onClicked: pane.confirming = "queue"', view)
        self.assertIn('if (pending === 0 && confirming === "queue") confirming = ""', view)
        self.assertIn('onVisibleChanged: if (!visible) confirming = ""', view)

    @unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
    def test_only_edit_options_refills_the_composer(self):
        panel = self.read("Panel")
        actions = panel[panel.index("    id: actions\n"):]
        success = self.body(actions, "onSuccess: function(result)")
        failed = self.body(actions, "onFailure: function(message)")
        edit = self.body(panel, "function editJob(id)")
        run_js("""
        const assert = require("node:assert/strict");
        var editingJob = "", link = "", queuedLink = "", failure = "", request = [], refused = false;
        var media = true, formatId = "", jobFormat = "";
        var sent = [], loaded = [], cleared = 0, shown = 0, refreshed = 0, busy = false;
        const root = globalThis;
        // JsonCommand.run(): false when it takes no more commands.
        function invoke(args) { if (busy) return false; sent.push(args); request = args; return true; }
        function showMain() { shown++; }
        function refresh() { refreshed++; }
        function refreshEarlier() {}
        const composer = {
          load(url, options) { loaded.push([url, options]); link = url; formatId = jobFormat = ""; },
          clearLink() { cleared++; },
        };
        function editJob(id) %s
        function onSuccess(result) %s
        function onFailure(message) %s
        const job = {url: "https://example.com/a", options: {mode: "audio"}};

        // "Remove from queue": the job goes, the composer keeps what the user typed.
        request = ["take", "j1"];
        onSuccess(job);
        assert.deepEqual(loaded, []);
        assert.equal(shown, 0);
        assert.equal(refreshed, 1);

        // "Edit options": the link and the options come back.
        editJob("j2");
        assert.deepEqual(sent, [["take", "j2"]]);
        assert.equal(editingJob, "j2");
        onSuccess(job);
        assert.deepEqual(loaded, [["https://example.com/a", {mode: "audio"}]]);
        assert.equal(shown, 1);
        assert.equal(editingJob, "");

        // The request is spent: removing that job or another one later loads nothing.
        onSuccess(job);
        request = ["take", "j3"];
        onSuccess(job);
        assert.equal(loaded.length, 1);

        // An edit only answers for its own job: a removal answered meanwhile
        // loads nothing and leaves the edit waiting.
        editJob("j4");
        request = ["take", "j5"];
        onSuccess(job);
        assert.equal(loaded.length, 1);
        assert.equal(editingJob, "j4");
        // One edit at a time: a second one is not even sent.
        editJob("j9");
        assert.deepEqual(sent.at(-1), ["take", "j4"]);
        assert.equal(editingJob, "j4");
        // The failure of another command leaves it waiting too.
        onFailure("no such job");
        assert.equal(editingJob, "j4");
        // A job with no options still loads, with none.
        request = ["take", "j4"];
        onSuccess({url: "https://example.com/b"});
        assert.deepEqual(loaded[1], ["https://example.com/b", {}]);
        assert.equal(editingJob, "");

        // A reply without a link loads nothing.
        editJob("j7");
        onSuccess({});
        assert.equal(loaded.length, 2);
        assert.equal(editingJob, "");

        // A failed edit does not leave the next removal looking like an edit.
        editJob("j8");
        onFailure("gone");
        assert.equal(editingJob, "");
        assert.equal(failure, "gone");
        request = ["take", "j8"];
        onSuccess(job);
        assert.equal(loaded.length, 2);

        // An edit that was never sent is not waited for.
        busy = true;
        editJob("j10");
        assert.equal(editingJob, "");
        busy = false;
        editJob("");
        assert.equal(editingJob, "");
        // A refusal reported while an edit runs says nothing about that edit.
        editJob("j11");
        refused = true;
        onFailure("busy");
        refused = false;
        assert.equal(editingJob, "j11");
        onSuccess(job);
        assert.equal(loaded.length, 3);

        // Other commands never load; "add" clears the field only for the link it queued.
        link = "https://example.com/c";
        request = ["add", "https://example.com/other"];
        onSuccess(job);
        assert.equal(cleared, 0);
        request = ["add", "https://example.com/c"];
        onSuccess(job);
        assert.equal(cleared, 1);
        assert.equal(queuedLink, "https://example.com/c");
        assert.equal(loaded.length, 3);
        """ % (edit, success, failed))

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

    def expression(self, source, name):
        """The binding of a one-line or wrapped property, up to the next comment or declaration."""
        match = re.search(rf"^  (?:readonly )?property \w+ {name}: (.+?)(?=^  (?://|readonly |property |signal |function ))",
                          source, re.S | re.M)
        self.assertIsNotNone(match, name)
        return match.group(1).strip()

    def composer_script(self):
        """Composer.qml's link logic as a Node script: its own bindings and functions around a stand-in field."""
        composer = self.read("Composer")
        self.assertIn("onTextChanged: composer.absorb()", composer)
        self.assertIn("onAccepted: composer.primary()", composer)
        self.assertIn("onClicked: composer.download()", composer)
        self.assertIn("spotifyLink: root.isSpotifyUrl(composer.source)", self.read("Panel"))
        strings = json.loads((WIDGET / "i18n/en.json").read_text())
        getters = "".join(
            'Object.defineProperty(globalThis, "%s", {get() { return %s }});\n' % (name, self.expression(composer, name))
            for name in ("source", "pathLike", "batchFile", "kind", "link", "maxLinkLength", "maxLinks", "card",
                         "batchLabel"))
        functions = "".join(
            "function %s(%s) %s\n" % (match.group(1), match.group(2), self.body(composer[match.start():], "function"))
            for match in re.finditer(r"^  function (\w+)\(([^)]*)\)", composer, re.M))
        return """
        const assert = require("node:assert/strict");
        // Qt's String.arg(): fills the lowest-numbered placeholder.
        String.prototype.arg = function(value) {
          const lowest = Math.min(...[...this.matchAll(/%%(\\d+)/g)].map(found => Number(found[1])));
          return this.replaceAll("%%" + lowest, String(value));
        };
        const strings = %s;
        const catalog = {t: key => strings[key]};
        const Commons = {I18n: {formatNumber: String}};
        var batchLinks = [], spotifyLink = false, lastText = "", scheduleKind = "";
        var failures = [], calls = [];
        function failure(message) { failures.push(message); }
        function submitted() { calls.push("single"); }
        function optionsLoaded() {}
        const batchCard = {submit: () => calls.push("batch")}, scheduleCard = {submit: () => calls.push("schedule")};
        // The field, as QML has it: it keeps at most maximumLength characters
        // and every change of the text runs absorb().
        const urlField = {
          value: "",
          maximumLength: %d,
          get text() { return this.value },
          set text(next) {
            next = String(next).slice(0, this.maximumLength);
            if (next !== this.value) { this.value = next; absorb(); }
          },
          clear() { this.text = "" },
          forceActiveFocus() {},
        };
        %s
        %s
        const a = "https://example.com/a", b = "http://example.org/b?x=1", c = "HTTPS://example.net/c";
        // A paste replaces the text at once; keys arrive one character at a time.
        function paste(text) { urlField.text = text; }
        function keys(text) { for (const key of text) urlField.text = urlField.text + key; }
        function reset() { clearLink(); spotifyLink = false; failures = []; calls = []; }
        function state() { return [kind, batchLinks.length, link, batchFile]; }
        """ % (json.dumps({key: strings[key] for key in ("composer.linksPasted", "composer.linksKept", "composer.linksCut")}),
               int(re.search(r"id: urlField\b.*?maximumLength: (\d+)", composer, re.S).group(1)), getters, functions)

    @unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
    def test_composer_tells_a_link_a_batch_and_a_file_apart(self):
        run_js(self.composer_script() + """
        // One link is a single download, however it arrives.
        for (const put of [setLink, paste, keys]) {
          reset();
          put(put === keys ? a : "  " + a + "\\n");
          assert.deepEqual(state(), ["single", 0, a, ""], put.name);
        }
        // Words around one link are not a batch either.
        reset(); paste("see " + a + " please");
        assert.equal(kind, "single");
        assert.equal(batchLinks.length, 0);

        // Two or more pasted links are a batch: separated by a space, a newline or a tab.
        for (const put of [setLink, paste]) for (const gap of [" ", "\\n", "\\r\\n", "\\t", "\\n\\n  "]) {
          reset();
          put(a + gap + b);
          assert.deepEqual(batchLinks, [a, b], put.name + JSON.stringify(gap));
          assert.deepEqual(state(), ["batch", 2, "", ""]);
          assert.equal(urlField.text, "2 links pasted");
          assert.equal(source, "");
          assert.equal(card, "batch");
        }
        // Only http(s) links count, in order; other text between them is dropped.
        reset(); setLink(["ftp://example.com/x", a, "note", c, "file:///etc/passwd", "javascript:alert(1)", b].join("\\n"));
        assert.deepEqual(batchLinks, [a, c, b]);
        assert.deepEqual(linksIn(null), []);
        assert.deepEqual(linksIn(a + "," + b), [a + "," + b]);
        // A link longer than one link may be is neither a batch entry nor the single link.
        const long = "https://example.com/" + "x".repeat(maxLinkLength);
        assert.deepEqual(linksIn([a, long, b].join(" ")), [a, b]);
        reset(); paste(long);
        assert.deepEqual(state(), ["single", 0, "", ""]);
        reset(); paste(long.slice(0, maxLinkLength));
        assert.equal(link.length, maxLinkLength);

        // The label is the batch. Editing it ends the batch and the label never stays as a link.
        reset(); setLink(a + " " + b);
        paste("2 links paste");
        assert.deepEqual(state(), ["single", 0, "", ""]);
        // Typing or pasting into the label keeps only what was put in.
        reset(); setLink(a + " " + b);
        keys("x");
        assert.deepEqual(state(), ["single", 0, "x", ""]);
        reset(); setLink(a + " " + b);
        paste("2 links pasted" + c);
        assert.deepEqual(state(), ["single", 0, c, ""]);
        // Several links pasted over the label are the new batch.
        reset(); setLink(a + " " + b);
        paste("2 links pasted " + b + " " + c + " " + a);
        assert.deepEqual(batchLinks, [b, c, a]);
        assert.equal(urlField.text, "3 links pasted");
        // Clearing the field, or putting one link in it, ends the batch.
        reset(); setLink(a + " " + b);
        clearLink();
        assert.deepEqual(state(), ["single", 0, "", ""]);
        setLink(a + " " + b); setLink(c);
        assert.deepEqual(state(), ["single", 0, c, ""]);
        assert.deepEqual(failures, []);

        // A path to a .csv is a Spotify export, a path to a .txt is a batch file.
        for (const put of [paste, keys]) {
          for (const path of ["~/a.csv", "/x/a.CSV", "  /home/u/My Lists/liked songs.csv  "]) {
            reset(); put(path);
            assert.deepEqual(state(), ["spotify", 0, "", ""], path);
            assert.equal(card, "spotify");
          }
          for (const path of ["~/a.txt", "/x/links.TXT", " /home/u/my links.txt "]) {
            reset(); put(path);
            assert.deepEqual(state(), ["batch", 0, "", path.trim()], path);
            assert.equal(card, "batch");
          }
          // Without a path in front, or with another ending, the text is left to the single flow.
          for (const text of ["a.csv", "a.txt", "./a.csv", "../a.txt", "~a.csv", "~/a.csv.bak", "~/a.txtx", "~/csv",
                              "~", "/", "https://example.com/list.csv", "https://example.com/list.txt"]) {
            reset(); put(text);
            assert.deepEqual(state(), ["single", 0, text, ""], text);
            assert.equal(card, "");
          }
        }

        // A Spotify link (the panel decides) opens the Spotify card.
        reset(); paste("https://open.spotify.com/playlist/x"); spotifyLink = true;
        assert.deepEqual(state(), ["spotify", 0, "", ""]);
        spotifyLink = false;
        assert.equal(kind, "single");
        // A schedule card only ever sits on a single link.
        scheduleKind = "record";
        assert.equal(card, "schedule");
        reset(); scheduleKind = "record"; paste("~/a.txt");
        assert.equal(card, "batch");
        """)

    @unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
    def test_composer_bounds_a_batch_and_waits_for_typed_links(self):
        # The composer keeps what the batch helper accepts.
        limit = int(re.search(r"1 <= len\(entries\) <= (\d+)", (WIDGET.parent / "batch.py").read_text()).group(1))
        run_js(self.composer_script() + """
        assert.equal(maxLinks, %d);
        const many = Array.from({length: maxLinks + 1}, (_, n) => "https://example.com/v/" + n);
        for (const put of [setLink, paste]) {
          reset();
          put(many.slice(0, maxLinks).join("\\n"));
          assert.equal(batchLinks.length, maxLinks);
          assert.deepEqual(failures, []);
          // One more: the first ones are kept and the user is told how many.
          reset();
          put(many.join("\\n"));
          assert.equal(batchLinks.length, maxLinks);
          assert.equal(batchLinks.at(-1), many[maxLinks - 1]);
          assert.equal(urlField.text, maxLinks + " links pasted");
          assert.deepEqual(failures, ["Only the first " + maxLinks + " of " + (maxLinks + 1) + " links were kept."]);
        }

        // A paste that filled the field may have cut its last link: that one is left out, and said so.
        reset();
        const room = urlField.maximumLength;
        urlField.maximumLength = (a + " " + b + " " + c).length - 4;
        paste(a + " " + b + " " + c);
        assert.deepEqual(batchLinks, [a, b]);
        assert.deepEqual(failures, [strings["composer.linksCut"]]);
        urlField.maximumLength = room;

        // Links typed by hand stay text: nothing changes under the cursor.
        reset(); keys(a + " " + b);
        assert.equal(urlField.text, a + " " + b);
        assert.equal(batchLinks.length, 0);
        assert.equal(kind, "single");
        // Enter turns them into a batch first; it does not start anything yet.
        primary();
        assert.deepEqual(batchLinks, [a, b]);
        assert.equal(kind, "batch");
        assert.deepEqual(calls, []);
        primary();
        assert.deepEqual(calls, ["batch"]);
        // The Download button does the same.
        reset(); keys(a + " " + b);
        download();
        assert.deepEqual([kind, batchLinks.length, calls.length], ["batch", 2, 0]);
        download();
        assert.deepEqual(calls, ["batch"]);
        // An open schedule card never takes two links as one (the batch card
        // queues nothing before its preview, so its submit() is not counted here).
        reset(); keys(a + " " + b); scheduleKind = "schedule";
        primary();
        assert.deepEqual([kind, batchLinks.length], ["batch", 2]);
        assert.ok(!calls.includes("schedule") && !calls.includes("single"));

        // One link: Enter and Download start it; with a schedule card open Enter is the card's.
        reset(); keys(a);
        primary(); download();
        assert.deepEqual(calls, ["single", "single"]);
        reset(); keys(a); scheduleKind = "schedule";
        primary();
        assert.deepEqual(calls, ["schedule"]);
        download();
        assert.deepEqual(calls, ["schedule", "single"]);
        // "Download now" from the menu closes the card and downloads; the others open one.
        pickDownload("now");
        assert.equal(scheduleKind, "");
        assert.equal(calls.length, 3);
        pickDownload("subscribe");
        assert.equal(scheduleKind, "subscribe");
        assert.equal(calls.length, 3);
        // A Spotify source is never downloaded from here.
        reset(); paste("~/a.csv");
        primary(); download(); pickDownload("schedule");
        assert.deepEqual(calls, []);
        assert.equal(scheduleKind, "");
        """ % limit)

    def test_composer_recognises_what_the_field_holds(self):
        composer = self.read("Composer")
        self.assertIn('? "batch"', composer)
        self.assertIn('? "spotify" : "single"', composer)
        self.assertIn('readonly property string link: kind === "single" && source.length <= maxLinkLength ? source : ""',
                      composer)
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
