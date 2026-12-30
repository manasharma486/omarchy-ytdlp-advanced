"""Edge cases of what arrives late, twice or out of order in the panel's back half.

Settings → Remembered sites and Statistics & backup (Preferences.qml), the reply routing of the
Schedules controller and a dropped row (JobRow.qml) run in Node around stand-in commands that
queue requests the way JsonCommand does (see test_robust_lists_qml.py for the harness).
"""
import json
import re
import unittest

import preferences
from test_robust_lists_qml import NODE, around, block, code, function, getters, read, run_js


def handler(body, name, extra=""):
    """A JsonCommand's onSuccess/onFailure as a JavaScript function of (request, argument)."""
    match = re.search(rf"^\s+on{name}: (?:function\((\w*)\) |(\w+) => )", body, re.M)
    if not match:
        raise AssertionError(f"no on{name} handler")
    rest = body[match.end():]
    text = block(rest, "{") if rest.startswith("{") else "{ " + rest.split("\n", 1)[0] + " }"
    return "(function(request, %s) { %s %s })" % (match.group(1) or match.group(2), extra, text)


# A JsonCommand: one request runs at a time, the rest wait, and `request` is the one being answered.
COMMAND = """
const command = (success, failure) => ({
  queue: [], sent: [], request: [],
  get running() { return this.queue.length > 0; },
  run(args) { this.sent.push(args.slice()); this.queue.push(args.slice()); this.request = this.queue[0]; return true; },
  answer(result) { assert.ok(this.queue.length, "nothing is running"); this.request = this.queue[0]; success(this.request, result); this.done(); },
  fail(message) { assert.ok(this.queue.length, "nothing is running"); this.request = this.queue[0]; failure(this.request, message); this.done(); },
  done() { this.queue.shift(); if (this.queue.length) this.request = this.queue[0]; },
});
"""


def prefs_script():
    """Preferences.qml's state and its four commands as a Node script."""
    source = code(read("Preferences"))
    derived = ("transferring", "reporting", "resolving", "saving", "hosts", "counts", "attempts", "peak")
    names = ("trKey", "number", "hostname", "portable", "applyCurrent", "lookup", "applySite", "remember",
             "forgetSite", "refresh", "setDays", "setTransferPath", "exportBackup", "previewBackup", "cancelImport",
             "importBackup")
    commands = []
    for name in ("library", "transfer", "stats", "overall"):
        body = around(source, f"id: {name}\n")
        commands.append("var %s = command(%s, %s);" % (name, handler(body, "Success"), handler(body, "Failure")))
    return COMMAND + """
    const prefs = globalThis;
    var link = "", options = {}, sites = {}, loaded = false, selectedHost = "", appliedHost = "", resolvedHost = "";
    var message = "", days = 7, report = {}, totals = null;
    var transferPath = "", confirming = false, digest = "", transferMessage = "";
    var applied = [], failures = [], presets = 0;
    function applyOptions(values) { applied.push(values); }
    function failure(text) { failures.push(text); }
    function presetsChanged() { presets++; }
    %s
    %s
    %s
    // The composer's link changes: SettingsView hands it to lookup().
    const open = url => { link = url; lookup(url); };
    """ % (getters(source, derived), "".join(function(source, name) for name in names), "\n".join(commands))


def schedules_script():
    """Schedules.qml's three commands and what they report."""
    source = code(read("Schedules"))
    edit = around(source, "id: edit\n")
    creating = re.search(r"readonly property bool creating: ([^\n]+\n\s+\|\|[^\n]+)", edit).group(1)
    extra = "const active = true, creating = %s;" % creating
    commands = ["var query = command(%s, %s);" % (handler(around(source, "id: query\n"), "Success"),
                                                  handler(around(source, "id: query\n"), "Failure")),
                "var timerQuery = command(%s, %s);" % (handler(around(source, "id: timerQuery\n"), "Success"),
                                                       handler(around(source, "id: timerQuery\n"), "Failure")),
                "var edit = command(%s, %s);" % (handler(edit, "Success", extra), handler(edit, "Failure", extra))]
    return COMMAND + """
    const schedules = globalThis;
    var rules = [], service = null, loaded = false, sending = false, inlineErrors = false;
    var events = [];
    function failure(text) { events.push(["failure", text]); }
    function submitted() { events.push(["submitted"]); }
    function created(rule) { events.push(["created", rule]); }
    function rejected(text) { events.push(["rejected", text]); }
    %s
    %s
    %s
    edit.pending = [];
    const took = () => { const seen = events.map(event => event[0]); events = []; return seen; };
    """ % (getters(source, ("timerState", "timerNeeded", "kinds", "operations")),
           "".join(function(source, name) for name in ("refresh", "createArgs", "create", "act", "enableTimer",
                                                        "disableTimer", "tick")), "\n".join(commands))


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class BackupImport(unittest.TestCase):
    """Importing a backup is two steps, and the second only exists for the file that was previewed."""

    def test_nothing_is_imported_without_a_preview_of_this_file(self):
        run_js(prefs_script() + """
        // No file named: no button does anything.
        exportBackup(); previewBackup(); importBackup();
        setTransferPath("   ");
        exportBackup(); previewBackup(); importBackup();
        assert.deepEqual(transfer.sent, []);
        setTransferPath("  /tmp/backup.json  ");
        importBackup();
        assert.deepEqual(transfer.sent, []);
        // A double click on Import… asks for one preview, and nothing can be applied before it answers.
        previewBackup(); previewBackup();
        importBackup();
        assert.deepEqual(transfer.sent, [["preview", "/tmp/backup.json"]]);
        assert.equal(transferring, true);
        transfer.answer({digest: "abc123", presets: 2, sites: 1, skipped: 4});
        assert.equal(confirming, true);
        // The sentence carries the three numbers of the answer and no unfilled placeholder.
        assert.equal(transferMessage, strings["prefs.preview"].arg(2).arg(1).arg(4));
        assert.doesNotMatch(transferMessage, /%\\d/);
        // Apply, pressed three times: one import, of exactly what was previewed.
        importBackup(); importBackup(); importBackup();
        assert.deepEqual(transfer.sent.slice(1), [["import", "/tmp/backup.json", "--expected", "abc123"]]);
        transfer.answer({presets: 2, sites: 1});
        assert.deepEqual([confirming, digest, presets, library.sent], [false, "", 1, [["sites"]]]);
        assert.doesNotMatch(transferMessage, /%\\d|undefined|NaN/);
        // The same file again needs a new preview.
        importBackup();
        assert.equal(transfer.sent.length, 2);
        """)

    def test_the_question_does_not_survive_another_file_or_a_cancel(self):
        run_js(prefs_script() + """
        const previewed = (path, reply) => { setTransferPath(path); previewBackup(); transfer.answer(reply); transfer.sent = []; };
        previewed("/tmp/a.json", {digest: "aaa", presets: 1, sites: 0, skipped: 0});
        // Another name in the field: the preview was of another file.
        setTransferPath("/tmp/b.json");
        assert.deepEqual([confirming, transferMessage], [false, ""]);
        importBackup();
        // Typing the old name back does not bring the old answer back either.
        setTransferPath("/tmp/a.json");
        importBackup();
        assert.deepEqual(transfer.sent, []);
        previewed("/tmp/a.json", {digest: "aaa", presets: 1, sites: 0, skipped: 0});
        cancelImport();
        importBackup();
        assert.deepEqual([transfer.sent, confirming, transferMessage], [[], false, ""]);
        // An export in between ends the question: its answer is not a preview.
        previewed("/tmp/a.json", {digest: "aaa", presets: 1, sites: 0, skipped: 0});
        exportBackup();
        transfer.answer({presets: 3, sites: 2, omitted: 1});
        assert.equal(transferMessage, strings["prefs.exported"].arg(3).arg(2).arg(1));
        assert.doesNotMatch(transferMessage, /%\\d/);
        importBackup();
        assert.deepEqual(transfer.sent, [["export", "/tmp/a.json"]]);
        assert.equal(presets, 0);
        // A preview without a fingerprint cannot be applied.
        for (const reply of [{presets: 1, sites: 1, skipped: 0}, {digest: "", presets: 1, sites: 1, skipped: 0},
                             {digest: null, presets: 1, sites: 1, skipped: 0}]) {
          previewed("/tmp/a.json", reply);
          importBackup();
          assert.deepEqual(transfer.sent, []);
        }
        """)

    def test_a_refused_or_late_answer_never_opens_the_question(self):
        run_js(prefs_script() + """
        setTransferPath("/tmp/a.json");
        previewBackup();
        transfer.fail("Not a backup file");
        assert.deepEqual([confirming, failures, transferring], [false, ["Not a backup file"], false]);
        importBackup();
        assert.equal(transfer.sent.length, 1);
        // The answer is for a file that is no longer the one named: it is dropped whole.
        previewBackup();
        transferPath = "/tmp/other.json";
        transfer.answer({digest: "aaa", presets: 9, sites: 9, skipped: 0});
        assert.deepEqual([confirming, digest, transferMessage], [false, "", ""]);
        importBackup();
        assert.equal(transfer.sent.length, 2);
        // A failed import closes the question; the list is not reloaded for nothing.
        setTransferPath("/tmp/a.json");
        previewBackup();
        transfer.answer({digest: "aaa", presets: 1, sites: 1, skipped: 0});
        importBackup();
        transfer.fail("The file changed since the preview");
        assert.deepEqual([confirming, presets, library.sent], [false, 0, []]);
        importBackup();
        assert.equal(transfer.sent.length, 4);
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class SiteLookup(unittest.TestCase):
    def test_only_an_exact_host_is_a_site(self):
        accepted = json.loads(run_js(prefs_script() + """
        const cases = [["https://Example.ORG/watch?v=1", "example.org"], ["http://a.b-c.example:8080/x", "a.b-c.example"],
                       ["https://example.org.", "example.org"], ["https://example.org?x=1", "example.org"],
                       ["https://example.org#top", "example.org"], ["https://example.org:65535", "example.org"],
                       ["https://constructor/", "constructor"], ["https://xn--bcher-kva.example/", "xn--bcher-kva.example"],
                       ["https://" + "a".repeat(63) + ".example/", "a".repeat(63) + ".example"]];
        for (const [url, host] of cases) assert.equal(hostname(url), host, url);
        // Credentials, another host hidden behind an @ or a backslash, odd ports and odd names.
        for (const url of ["https://user:pw@example.org/", "https://example.org@evil.test/", "https://example.org\\\\@evil.test/",
                           "https://evil.test\\\\.example.org/", "https://exa mple.org/", "https://example.org/a b",
                           "https://example.org/\\n", "ftp://example.org/", "example.org", "//example.org/", "https:example.org",
                           "https://-a.example/", "https://a-.example/", "https://a..example/", "https://.example.org/",
                           "https://a_b.example/", "https://example.org:0/", "https://example.org:65536/",
                           "https://example.org:99999/", "https://example.org:/", "https://example.org:80x/",
                           "https://example.org:-1/", "https://bücher.example/", "https://[::1]/", "https://%65xample.org/",
                           "https://" + "a".repeat(64) + ".example/", "https://" + "a.".repeat(127) + "toolong/",
                           "https://example.org/" + "x".repeat(8192), "https://", "", " https://example.org/",
                           null, undefined, 5, {}, ["https://example.org/"]])
          assert.equal(hostname(url), "", String(url).slice(0, 60));
        console.log(JSON.stringify(cases.map(entry => entry[1])));
        """))
        # Whatever the panel takes for a site, preferences.py stores under the same name.
        for host in accepted:
            with self.subTest(host=host):
                self.assertEqual(preferences.domain(host), host)

    def test_a_link_gets_its_own_site_and_nothing_else(self):
        run_js(prefs_script() + """
        const saved = {"a.example": {mode: "audio", audio_format: "opus"}, "b.example": {mode: "video", quality: "720"}};
        open("https://a.example/1");
        open("https://a.example/2");
        // One read of the list however often the link changes meanwhile, and the panel is told to wait.
        assert.deepEqual([library.sent, resolving], [[["sites"]], true]);
        // The link is another site's by the time the list arrives: that site's settings apply.
        open("https://b.example/1");
        library.answer({sites: saved});
        assert.deepEqual([applied, appliedHost, resolving], [[{mode: "video", quality: "720"}], "b.example", false]);
        // What is handed out is a copy: editing the options does not edit the remembered site.
        applied[0].quality = "2160";
        assert.equal(sites["b.example"].quality, "720");
        // A site with nothing remembered takes the remembered settings off again, once.
        applied = [];
        open("https://c.example/1");
        open("https://c.example/2");
        assert.deepEqual([applied, appliedHost, library.sent.length], [[{}], "", 1]);
        // Not a link, and a host named like something every object has: no site.
        applied = [];
        for (const url of ["just text", "https://constructor/x", "https://user@a.example/"]) open(url);
        assert.deepEqual([applied, appliedHost], [[], ""]);
        applySite("constructor"); applySite("nowhere.example"); applySite("");
        assert.deepEqual(applied, []);
        // Apply now on a row, then that site is forgotten: back to what the link's own site says.
        open("https://a.example/3");
        applySite("b.example");
        assert.equal(appliedHost, "b.example");
        applied = [];
        forgetSite("b.example"); forgetSite("b.example");
        assert.deepEqual(library.sent.slice(1), [["forget", "b.example"]]);
        library.answer({sites: {"a.example": saved["a.example"]}});
        assert.deepEqual([applied, appliedHost, hosts], [[saved["a.example"]], "a.example", ["a.example"]]);
        assert.equal(message, strings["prefs.removed"].arg("b.example"));
        """)

    def test_a_failed_read_does_not_leave_the_panel_waiting(self):
        run_js(prefs_script() + """
        open("https://a.example/1");
        assert.equal(resolving, true);
        library.fail("Could not read the settings");
        assert.deepEqual([resolving, loaded, applied, failures], [false, false, [], ["Could not read the settings"]]);
        // The next link asks again instead of trusting a list that never arrived.
        open("https://a.example/2");
        assert.equal(library.sent.length, 2);
        library.answer({sites: {}});
        assert.deepEqual([loaded, resolving, applied], [true, false, []]);
        // The list arrives for a link the field no longer holds (its lookup has not run yet):
        // the old site's settings are not put on the new link.
        const saved = {"a.example": {mode: "audio"}};
        forgetSite("zzz.example");
        link = "https://b.example/1";
        library.answer({sites: saved});
        assert.deepEqual([applied, appliedHost], [[], ""]);
        lookup(link);
        assert.deepEqual([applied, appliedHost, selectedHost], [[], "", "b.example"]);
        open("https://a.example/3");
        assert.deepEqual([applied, appliedHost], [[{mode: "audio"}], "a.example"]);
        """)

    def test_remembering_takes_only_portable_settings(self):
        run_js(prefs_script() + """
        options = {mode: "audio", audio_format: "opus", write_subs: false, fragments: 0, browser: "firefox",
                   cookies_file: "/home/u/cookies.txt", proxy: "socks5://user:pw@h:1", headers: {"X-A": "1"},
                   dest: "/home/u/Music", engine: "nightly", completion: "poweroff", filename: "%(id)s", profile: "Work",
                   section: "*0:10-0:20", quality: undefined};
        // No link, no site to remember for.
        remember();
        assert.deepEqual(library.sent, []);
        open("https://a.example/1");
        library.answer({sites: {}});
        remember(); remember();
        assert.deepEqual(library.sent.slice(1).map(args => args.slice(0, 2)), [["set", "a.example"]]);
        const stored = JSON.parse(library.sent[1][2]);
        // Values that are set, also `false` and 0, and nothing that names a person, a place or a login.
        assert.deepEqual(Object.keys(stored).sort(), ["audio_format", "fragments", "mode", "write_subs"]);
        library.answer({sites: {"a.example": stored}});
        assert.equal(message, strings["prefs.saved"].arg("a.example"));
        """)

    def test_a_report_for_another_period_is_dropped(self):
        run_js(prefs_script() + """
        // 30 days, then 90 before the first answer: both are asked, only the chosen one is shown.
        setDays(30); setDays(90);
        assert.deepEqual(stats.sent, [["report", "30"], ["report", "90"]]);
        stats.answer({counts: {completed: 30, failed: 1}, daily: [1, 2, 3]});
        assert.deepEqual(report, {});
        stats.answer({counts: {completed: 4}, daily: [0, 7, 2]});
        assert.deepEqual([attempts, peak, reporting], [4, 7, false]);
        // An empty or partial report draws as zeros, never as NaN or -Infinity.
        for (const reply of [{}, {counts: {}}, {daily: []}, {counts: {failed: 2}, daily: [0, 0]}]) {
          report = reply;
          assert.ok(Number.isInteger(attempts) && attempts >= 0, JSON.stringify(reply));
          assert.ok(Number.isInteger(peak) && peak >= 0, JSON.stringify(reply));
        }
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class ScheduleReplies(unittest.TestCase):
    def test_a_card_only_hears_about_its_own_request(self):
        run_js(schedules_script() + """
        inlineErrors = true;       // a card is waiting for its create()
        // Someone presses "Run now" on a rule meanwhile and it fails: that is not the card's answer.
        act("0f3a", "run");
        edit.fail("Rule not found");
        assert.deepEqual(took(), ["failure"]);
        for (const start of [enableTimer, disableTimer, tick]) {
          start();
          edit.fail("systemd is not available");
          assert.deepEqual(took(), ["failure"]);
        }
        // The card's own request refused: it shows the sentence itself, once.
        assert.equal(create("subscribe", "https://example.org/c", {}, {}), true);
        edit.fail("Already subscribed");
        assert.deepEqual(took(), ["rejected"]);
        // No card listening (the rule came from somewhere else): the panel reports it too.
        inlineErrors = false;
        create("record", "https://example.org/live", {}, {});
        edit.fail("Not a live stream");
        assert.deepEqual(took(), ["rejected", "failure"]);
        // Accepted: created first, then the list is told there may be new jobs.
        create("schedule", "https://example.org/x", {}, {at: "2999-01-01T06:00"});
        edit.answer({id: "ab12", kind: "schedule"});
        assert.deepEqual(took(), ["created", "submitted"]);
        // A rule that was written but reports a problem is still created, and the problem is said.
        create("subscribe", "https://example.org/c", {}, {});
        edit.answer({id: "ab13", error: "The timer is not installed"});
        assert.deepEqual(took(), ["created", "submitted", "failure"]);
        // Pausing or running a rule creates nothing.
        for (const op of operations) {
          act("ab12", op);
          edit.answer({id: "ab12"});
          assert.deepEqual(took(), ["submitted"], op);
        }
        """)

    def test_replies_of_the_wrong_shape_do_not_break_the_section(self):
        run_js(schedules_script() + """
        assert.deepEqual([timerState, timerNeeded, loaded], ["unknown", false, false]);
        for (const reply of [null, "", 0, "none", {rules: []}, 7]) {
          rules = [{id: "a1"}];
          query.run(["list"]);
          query.answer(reply);
          assert.deepEqual([rules, loaded], [[], true], JSON.stringify(reply));
        }
        query.run(["list"]);
        query.answer([{id: "a1"}, {id: "b2"}]);
        assert.equal(rules.length, 2);
        // Rules without an answer about the timer yet: nothing is claimed either way.
        assert.equal(timerNeeded, false);
        for (const [reply, state, needed] of [[{installed: true, active: true}, "on", false],
                                              [{installed: true, active: false}, "off", true],
                                              [{installed: false, active: true}, "off", true], [{}, "off", true],
                                              [null, "unknown", false], ["active", "unknown", false], [0, "unknown", false]]) {
          timerQuery.run(["timer", "status"]);
          timerQuery.answer(reply);
          assert.deepEqual([timerState, timerNeeded], [state, needed], JSON.stringify(reply));
        }
        // Installing answers with the new state; an answer that is no state leaves the last one known.
        enableTimer();
        edit.answer({installed: true, active: true});
        assert.equal(timerState, "on");
        disableTimer();
        edit.answer(null);
        assert.equal(timerState, "on");
        // Another command's object is not the timer's state.
        act("a1", "pause");
        edit.answer({installed: false, active: false, id: "a1"});
        assert.equal(timerState, "on");
        // Every change reads the list again, but never twice at once.
        query.answer([]);
        const before = query.sent.length;
        tick(); edit.answer({});
        tick(); edit.answer({});
        assert.equal(query.sent.length, before + 1);
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class DroppedRow(unittest.TestCase):
    def script(self):
        row = code(read("JobRow"))
        area = around(row, "id: target\n")
        return """
        const row = {job: {id: "t1", status: "queued"}, queueIndex: 2, sent: [],
                     get queued() { return this.job.status === "queued"; },
                     get movable() { return this.queued && this.queueIndex >= 0; },
                     action(args) { this.sent.push(args); }};
        const entered = %s, dropped = %s;
        const other = (status, id) => ({job: {id: id || "s1", status}, queued: status === "queued"});
        const drop = source => { const event = {source, taken: 0, accept(action) { this.taken = action; }}; dropped([], event); return event.taken; };
        const enter = source => { const event = {source, accepted: true}; entered([], event); return !!event.accepted; };
        """ % (handler(area, "Entered"), handler(area, "Dropped"))

    def test_a_drop_moves_one_queued_job_to_the_place_of_another(self):
        run_js(self.script() + """
        assert.equal(enter(other("queued")), true);
        assert.equal(drop(other("queued")), Qt.MoveAction);
        // The place travels as text, the way the menu's moves do.
        assert.deepEqual(row.sent, [["move", "s1", "2"]]);
        row.queueIndex = 0;
        drop(other("queued", "s2"));
        assert.deepEqual(row.sent[1], ["move", "s2", "0"]);
        row.sent = [];
        // Onto itself, from nowhere, or a row that is not waiting any more (it started while it was dragged).
        for (const source of [row, null, undefined, other("running"), other("paused"), other("completed"), {}])
          assert.equal(drop(source), 0);
        // Its own grip, or something that is not a row, is not even shown as a place to drop.
        for (const source of [row, null, undefined]) assert.equal(enter(source), false);
        // Onto a row that is not a place in the queue: one that runs, one that finished, one without a rank.
        for (const [status, index] of [["running", 0], ["completed", 3], ["queued", -1], ["failed", 1]]) {
          row.job = {id: "t1", status};
          row.queueIndex = index;
          assert.equal(enter(other("queued")), false, status);
          assert.equal(drop(other("queued")), 0, status);
        }
        assert.deepEqual(row.sent, []);
        """)


if __name__ == "__main__":
    unittest.main()
