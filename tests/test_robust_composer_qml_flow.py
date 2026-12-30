"""Edge cases of the Spotify import controller, its card and the review page, run in Node.

The controller's three helper processes are stand-ins: a test reads the request
a helper was given, then lets it answer and exit (see test_robust_composer_qml).
"""
import unittest

from test_robust_composer_qml import NODE, run_qml


FLOW = r"""function spotify(extra = {}, on = {}) {
  // Quickshell's Process: `running` stays true until the program has really exited,
  // also after `running = false` asked it to stop.
  const proc = () => ({alive: false, stopped: false, starts: 0, stdinEnabled: false, payload: "", token: 0, ended: false,
    output: "", gotOutput: false, exited: false, settled: false, operation: "", extras: 0,
    get running() { return this.alive; },
    set running(on) {
      if (!on) this.stopped = this.alive;
      else if (!this.alive) { this.alive = true; this.stopped = false; this.starts++; }
    }});
  const transfer = proc(), queuer = proc(), scanner = proc();
  const flow = load("SpotifyFlow.qml", Object.assign({catalog: catalogOf("en"), home: "/home/u",
    options: {dest: "/home/u/Music"}, transfer, queuer, scanner}, extra),
    Object.assign({foldersEdited(folders) { flow.folders = folders; }}, on));
  const code = (id, name) => member(flow.source_, "id: " + id, name);
  const exited = {transfer: code("transfer", "onExited"), queuer: code("queuer", "onExited"), scanner: code("scanner", "onExited")};
  const finished = {queuer: code("queuer", "onStreamFinished"), scanner: code("scanner", "onStreamFinished")};
  const watch = member(flow.source_, "Timer {", "running");
  Object.assign(flow, {transfer, queuer, scanner});
  flow.request = () => JSON.parse(transfer.payload);
  // The transfer helper prints lines, then exits.
  flow.lines = (...events) => { for (const event of events) flow.handle(typeof event === "string" ? event : JSON.stringify(event)); flow.settle_(); };
  flow.exit = () => { transfer.alive = false; flow.exec_(exited.transfer); flush(); };
  flow.answer = (...events) => { assert.equal(transfer.running, true, "no transfer request is running"); flow.lines(...events); flow.exit(); };
  // The other two helpers answer once, at their end.
  const once = (process, name) => reply => {
    assert.equal(process.running, true, "no " + name + " request is running");
    process.alive = false;
    flow.exec_(finished[name], ["text"], [typeof reply === "string" ? reply : JSON.stringify(reply)]);
    flow.exec_(exited[name]);
    flush();
  };
  flow.listed = once(scanner, "scanner");
  flow.queuerSays = once(queuer, "queuer");
  flow.scan = () => JSON.parse(scanner.payload);
  flow.queueRequest = () => JSON.parse(queuer.payload);
  flow.timerRuns = () => flow.exec_("return " + watch);
  flow.failures = () => flow.said("failure").map(args => args[0]);
  return flow;
}
const SESSION = "0123456789abcdef";
const vid = n => ("v" + String(n).padStart(10, "0"));
const row = (n, status = "matched", more = {}) => ({track: {title: "Song " + n, artists: ["Artist"], duration_ms: 200000,
  spotify_id: "A".repeat(21) + (n % 10)}, match: status === null ? null : Object.assign({status, confidence: 0.9,
  selected: status === "matched" ? 0 : null, candidates: [{video_id: vid(n), title: "Song " + n, artists: ["Artist"],
  duration_s: 200, score: 0.9}]}, more)});
// "Use this file" up to the confirmation, with the rows the backend would show.
function imported(flow, rows, events = []) {
  flow.present(true);
  flow.start("/home/u/Downloads/list.csv");
  if (flow.transfer.running) flow.answer({event: "done", ytmusicapi: true});
  if (flow.scanner.running) flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
  flow.useFile("/home/u/Downloads/list.csv");
  flow.answer({event: "done", session: SESSION});
  for (let at = 0; at < rows.length; at += 100) flow.lines({event: "rows", rows: rows.slice(at, at + 100)});
  flow.answer({event: "done", session: SESSION, name: "My list", count: rows.length});
  flow.answer(...events, {event: "done"});
  return flow;
}
"""

REVIEW = r"""function listModel() {
  return {items: [], ops: 0,
    get count() { return this.items.length; },
    get(at) { return this.items[at]; },
    insert(at, item) { assert.ok(at >= 0 && at <= this.items.length); this.items.splice(at, 0, item); this.ops++; },
    remove(at, n = 1) { assert.ok(at >= 0 && at + n <= this.items.length); this.items.splice(at, n); this.ops++; },
    move(from, to, n) { assert.ok(from >= 0 && from + n <= this.items.length && to >= 0 && to + n <= this.items.length);
      this.items.splice(to, 0, ...this.items.splice(from, n)); this.ops++; },
    rows() { return this.items.map(item => item.row); }};
}
const track = (index, outcome = "uncertain", more = {}) => Object.assign({index, title: "T" + index, artist: "A", duration: 100,
  outcome, score: 0.5, selected: outcome === "matched" ? "v" : "", chosen: "", corrected: false, skipped: false, queued: false,
  candidates: []}, more);
function review(tracks, extra = {}) {
  const rowsModel = listModel();
  const flow = {tracks, chosenCount: 0, searchAvailable: true, needsAuthConfirm: false, authConfirmed: false};
  const page = load("ReviewPage.qml", Object.assign({catalog: catalogOf("en"), flow, rowsModel, visible: true}, extra));
  page.model = rowsModel;
  // The controller publishes a new list.
  page.publish = next => { flow.tracks = next; page.settle_(); };
  page.sync();
  return page;
}
"""


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class ExportWatch(unittest.TestCase):
    def test_start_decides_the_phase_and_drops_the_import_before(self):
        run_qml(FLOW + """
        const flow = spotify();
        flow.present(true);
        for (const [source, phase, file] of [
          [`https://open.spotify.com/playlist/${ID}`, "intro", ""], [`spotify:track:${ID}`, "intro", ""],
          ["/data/My List.csv", "found", "/data/My List.csv"], ["  ~/Downloads/a.CSV ", "found", "/home/u/Downloads/a.CSV"],
          // Not a path: no file is selected from it.
          ["a.csv", "intro", ""], ["~other/a.csv", "intro", ""], ["https://example.invalid/a.csv", "intro", ""],
        ]) {
          flow.start(source);
          same([flow.phase, flow.selectedFile, flow.source], [phase, file, source.trim()], source);
          if (flow.transfer.running) flow.exit();
          if (flow.scanner.running) flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        }
        for (const nothing of ["", "   ", null, undefined]) {
          flow.start(nothing);
          same([flow.phase, flow.source], ["", ""]);
        }
        // No request is ever made for the link itself, and no program is opened by start().
        same(opened, []);
        assert.equal(flow.queuer.starts, 0);

        // Another link while an import is being matched: that work is stopped and its rows are gone.
        const busy = imported(spotify(), [row(1), row(2, "uncertain")]);
        busy.retryMissing();
        assert.equal(busy.matching, true);
        busy.start(`spotify:playlist:${ID}`);
        assert.equal(busy.transfer.stopped, true);
        same([busy.phase, busy.session, busy.tracks, busy.pending, busy.selectedFile], ["intro", null, [], [], ""]);
        // What the stopped helper still prints belongs to nothing.
        busy.lines({event: "match", index: 0, match: {status: "missing"}}, {event: "done"});
        busy.exit();
        same([busy.phase, busy.tracks, busy.failures()], ["intro", [], []]);
        """)

    def test_watch_runs_only_on_screen_and_ends_after_ten_minutes(self):
        run_qml(FLOW + """
        const flow = spotify();
        flow.start(`spotify:playlist:${ID}`);
        // Off screen: nothing is asked, listed or watched.
        same([flow.transfer.running, flow.scanner.running, flow.timerRuns()], [false, false, false]);
        flow.openExportify();
        same(opened, ["https://exportify.app/"]);
        same([flow.phase, flow.watching, flow.scanner.running, flow.timerRuns()], ["found", true, false, false]);
        flow.watchTick();
        assert.equal(flow.scanner.starts, 0);

        flow.present(true);
        same([flow.scanner.running, flow.timerRuns()], [true, true]);
        const asked = flow.scan();
        same([asked.action, asked.folders, asked.since], ["exports", [], Math.floor(clock.ms / 1000) - 30 * 86400]);
        // One listing at a time, however often the timer fires.
        for (let tick = 0; tick < 5; tick++) flow.watchTick();
        assert.equal(flow.scanner.starts, 1);
        flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});

        // 299 polls later it is still watching; the first tick past ten minutes ends it.
        clock.ms += 599000;
        flow.watchTick();
        assert.equal(flow.watching, true);
        flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        clock.ms += 2000;
        assert.equal(flow.timerRuns(), true);
        flow.watchTick();
        same([flow.watching, flow.timerRuns(), flow.watchNote], [false, false, strings("en")["spotify.exportifyTimeout"]]);
        flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        const starts = flow.scanner.starts;
        flow.watchTick();
        // The tick itself still lists once (a click does too), but no timer drives it any more.
        assert.equal(flow.timerRuns(), false);
        flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        assert.equal(flow.scanner.starts, starts + 1);

        // Hidden for longer than the ten minutes: showing the card again ends the watch at once.
        const away = spotify();
        away.present(true);
        away.start(`spotify:playlist:${ID}`);
        away.exit();
        away.openExportify();
        away.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        away.present(false);
        assert.equal(away.timerRuns(), false);
        clock.ms += 3600000;
        away.present(true);
        same([away.watching, away.timerRuns()], [false, false]);
        // Leaving the phase stops it as well.
        away.exit();
        away.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        away.openExportify();
        assert.equal(away.timerRuns(), true);
        away.cancel();
        same([away.watching, away.timerRuns(), away.phase], [false, false, ""]);
        """)

    def test_a_new_export_shows_after_two_unchanged_polls(self):
        run_qml(FLOW + """
        const file = (name, modified, tracks = 10) => ({path: "/home/u/Downloads/" + name, name, folder: "/home/u/Downloads",
          modified, tracks});
        const now = () => Math.floor(clock.ms / 1000);
        const flow = spotify();
        flow.present(true);
        flow.start(`spotify:playlist:${ID}`);
        flow.answer({event: "done", ytmusicapi: true});
        flow.openExportify();
        const clicked = now();
        const poll = exports => { clock.ms += 2000; if (!flow.scanner.running) flow.watchTick();
          flow.listed({event: "done", exports, folder: "/home/u/Downloads"}); };
        // The browser is still writing: the file grows between polls and is not offered.
        poll([file("old.csv", clicked - 9000), file("new.csv", clicked + 1, 3)]);
        same([flow.candidates.map(item => item.name), flow.selectedFile], [["old.csv"], ""]);
        poll([file("old.csv", clicked - 9000), file("new.csv", clicked + 3, 7)]);
        same([flow.candidates.map(item => item.name), flow.selectedFile], [["old.csv"], ""]);
        poll([file("old.csv", clicked - 9000), file("new.csv", clicked + 3, 7)]);
        same([flow.candidates.map(item => item.name), flow.selectedFile], [["old.csv", "new.csv"], "/home/u/Downloads/new.csv"]);
        // Selected is not imported: nothing was sent to the backend.
        same([flow.transfer.running, flow.pending, flow.phase], [false, [], "found"]);

        // The user's own choice is not replaced by a newer export.
        flow.selectFile("/home/u/Downloads/old.csv");
        poll([file("newest.csv", clicked + 9), file("old.csv", clicked - 9000), file("new.csv", clicked + 3, 7)]);
        poll([file("newest.csv", clicked + 9), file("old.csv", clicked - 9000), file("new.csv", clicked + 3, 7)]);
        assert.equal(flow.candidates.length, 3);
        assert.equal(flow.selectedFile, "/home/u/Downloads/old.csv");
        // A path that was not listed cannot be selected.
        flow.selectFile("/etc/passwd");
        flow.selectFile("");
        assert.equal(flow.selectedFile, "/home/u/Downloads/old.csv");
        // A file that vanished and came back starts over.
        poll([file("old.csv", clicked - 9000)]);
        poll([file("old.csv", clicked - 9000), file("new.csv", clicked + 3, 7)]);
        same(flow.candidates.map(item => item.name), ["old.csv"]);
        """)

    def test_a_listing_is_checked_before_it_is_shown(self):
        run_qml(FLOW + """
        const file = (name, folder = "/home/u/Downloads") => ({path: folder + "/" + name, name, folder, modified: 5, tracks: 2});
        const flow = spotify();
        flow.present(true);
        flow.start("~/Downloads/a.csv");
        flow.exit();
        flow.listed({event: "done", folder: "not/absolute", exports: [
          file("a.csv"), {path: "/etc/passwd", name: "export.csv", folder: "/home/u/Downloads"},
          {path: "/a/b/c.csv", name: "b/c.csv", folder: "/a"}, {path: "relative/x.csv", name: "x.csv", folder: "relative"}, null,
          // Only the first five entries are looked at.
          file("f.csv"), file("g.csv")]});
        same(flow.candidates, [{path: "/home/u/Downloads/a.csv", name: "a.csv", folder: "/home/u/Downloads", modified: 5, tracks: 2}]);
        assert.equal(flow.watchFolder, "");
        // Numbers that are no numbers, names and paths that are too long.
        flow.scanExports();
        flow.listed({event: "done", folder: "/home/u/Downloads", exports: [
          Object.assign(file("b.csv"), {modified: "soon", tracks: {}}), file("x".repeat(256) + ".csv"),
          file("c.csv", "/" + "d".repeat(4096)), {path: "/x/", name: "", folder: "/x"}, 7]});
        same(flow.candidates, [{path: "/home/u/Downloads/b.csv", name: "b.csv", folder: "/home/u/Downloads", modified: 0, tracks: 0}]);
        assert.equal(flow.watchFolder, "/home/u/Downloads");
        // Answers that are too large, cut, of another shape or empty change nothing.
        for (const reply of ["x".repeat(65536), "{\\"event\\": \\"done\\", \\"exports\\": [", "", "null", "[]",
                             JSON.stringify({event: "done", exports: {length: 1}}), JSON.stringify({event: "other", exports: []}),
                             JSON.stringify({event: "done", exports: [file("z.csv")]}) + " ".repeat(65536)]) {
          flow.scanExports();
          flow.listed(reply);
          assert.equal(flow.candidates[0].name, "b.csv", reply.slice(0, 30));
        }
        // An answer that arrives after the card left the phase is dropped.
        flow.scanExports();
        flow.cancel();
        flow.listed({event: "done", folder: "/home/u/Downloads", exports: [file("late.csv")]});
        same([flow.candidates, flow.phase], [[], ""]);
        """)

    def test_a_missing_folder_is_forgotten_and_a_refusal_is_not_repeated(self):
        run_qml(FLOW + """
        const flow = spotify({folders: ["/mnt/usb", "relative", "/x/../y", "/line\\nbreak", " /space", "/a", "/b", "/c", "/d"]});
        flow.present(true);
        flow.start("~/Downloads/a.csv");
        flow.exit();
        // Only folders the backend would accept are named, and no more than four.
        same(flow.scan().folders, ["/a", "/b", "/c", "/d"]);
        // The drive with /c is gone: that folder is forgotten and the rest is listed again.
        flow.listed({event: "error", error: "Not an existing folder: /c"});
        flush();
        same(flow.said("foldersEdited"), [[["/mnt/usb", "relative", "/x/../y", "/line\\nbreak", " /space", "/a", "/b", "/d"]]]);
        same(flow.scan().folders, ["/mnt/usb", "/a", "/b", "/d"]);
        // A folder that was never remembered cannot be "forgotten": the listing goes on without the extras.
        flow.listed({event: "error", error: "Not an existing folder: /etc"});
        flush();
        same([flow.said("foldersEdited").length, flow.plainScan, flow.scan().folders], [1, true, []]);
        // Refused even so: nothing is asked again until something changes.
        const starts = flow.scanner.starts;
        flow.listed({event: "error", error: "Permission denied"});
        flush();
        same([flow.scanner.running, flow.scanner.starts, later.length], [false, starts, 0]);
        // New folders from the panel get a new try.
        flow.folders = ["/e"];
        assert.equal(flow.plainScan, false);
        flow.scanExports();
        same(flow.scan().folders, ["/e"]);
        flow.listed({event: "done", folder: "/home/u/Downloads", exports: []});

        // Typed paths: "~" is the home folder; anything the backend refuses is not remembered.
        const typed = spotify({folders: ["/a", "/b", "/c", "/d"]});
        typed.present(true);
        typed.start("~/Downloads/a.csv");
        typed.exit();
        typed.listed({event: "done", folder: "/home/u/Downloads", exports: []});
        for (const bad of ["relative/x.csv", "/a/../etc/x.csv", "~other/x.csv", "/a/x.txt", "", "/a/\\u0000.csv", " "]) typed.pickFile(bad);
        for (const bad of ["relative", "/a/../etc", "", "~other", "/x\\ny"]) typed.addFolder(bad);
        same([typed.said("foldersEdited"), typed.selectedFile], [[], "/home/u/Downloads/a.csv"]);
        typed.pickFile("~/Music/Exports/list.JSON");
        same([typed.selectedFile, typed.folders], ["/home/u/Music/Exports/list.JSON", ["/b", "/c", "/d", "/home/u/Music/Exports"]]);
        // Picked again, a folder moves to the end instead of being listed twice.
        typed.addFolder("/c///");
        same(typed.folders, ["/b", "/d", "/home/u/Music/Exports", "/c"]);
        typed.addFolder("/c");
        assert.equal(typed.said("foldersEdited").length, 2);
        typed.pickFile("/top.csv");
        same(typed.folders, ["/d", "/home/u/Music/Exports", "/c", "/"]);
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class Requests(unittest.TestCase):
    def test_requests_run_one_at_a_time_and_the_queue_is_bounded(self):
        run_qml(FLOW + """
        const flow = spotify();
        flow.present(true);
        flow.start(`spotify:playlist:${ID}`);
        same(flow.request(), {action: "status", sessions: false, panel: true});
        for (let n = 0; n < 20; n++) flow.queue({action: "status", sessions: false});
        same([flow.pending.length, flow.transfer.starts], [8, 1]);
        // Each one past the bound is refused with the catalog's sentence.
        same(flow.failures(), Array(12).fill(strings("en")["spotify.working"]));
        // They leave in order, one per finished helper.
        for (let n = 0; n < 8; n++) {
          flow.answer({event: "done", ytmusicapi: true});
          same([flow.transfer.starts, flow.pending.length], [n + 2, 7 - n]);
        }
        flow.answer({event: "done", ytmusicapi: false});
        same([flow.transfer.running, flow.busy, flow.searchAvailable], [false, false, false]);
        // Opening the card again and again while a request runs adds nothing.
        flow.present(false); flow.present(true);
        flow.present(false); flow.present(true);
        same([flow.transfer.starts, flow.pending.length], [10, 0]);
        // Clicking "Earlier imports" over and over does not pile up readings of the saved playlists.
        flow.answer({event: "done", ytmusicapi: true});
        for (let click = 0; click < 6; click++) flow.listSessions();
        assert.equal(flow.pending.length, 1);
        same(flow.request(), {action: "status", sessions: true, panel: true});
        flow.answer({event: "done", ytmusicapi: true, sessions: []});
        assert.equal(flow.pending.length, 0);
        flow.answer({event: "done", ytmusicapi: true, sessions: [
          {id: SESSION, name: "N".repeat(500), count: "12", matched: null}, {id: "../../etc/passwd", name: "x"},
          {id: SESSION.toUpperCase()}, null, {id: "f".repeat(16)}, {id: "a".repeat(16)}, {id: "b".repeat(16)},
          {id: "c".repeat(16)}, {id: "d".repeat(16)}, {id: "e".repeat(16)}]});
        // Six entries are looked at; ids of another shape are not offered.
        same(flow.sessions.map(item => item.id), [SESSION, "f".repeat(16), "a".repeat(16)]);
        same([flow.sessions[0].name.length, flow.sessions[0].count, flow.sessions[0].matched, flow.sessions[1].name],
             [200, 12, 0, "f".repeat(16)]);
        // Only a listed shape of id is ever sent back.
        flow.showFiles();
        flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        for (const id of ["../x", SESSION.toUpperCase(), SESSION + "0", "", null]) flow.openSession(id);
        assert.equal(flow.transfer.running, false);
        flow.openSession(SESSION);
        same(flow.request(), {action: "show", session: SESSION, panel: true});
        """)

    def test_output_of_a_stopped_request_is_ignored(self):
        run_qml(FLOW + """
        const flow = imported(spotify(), [row(1), row(2, "uncertain"), row(3, "missing")]);
        flow.retryMissing();
        same(flow.request(), {action: "match", session: SESSION, network: true, retry: true, panel: true});
        flow.lines({event: "progress", done: 1, total: 2});
        flow.stopWork();
        // Stopping leaves the card where it was; the helper is told to stop.
        same([flow.phase, flow.transfer.stopped, flow.working], ["confirm", true, true]);
        // A click that lands while it is dying starts nothing.
        flow.choose(1, vid(2));
        flow.retryMissing();
        flow.confirm();
        same([flow.pending, flow.queuer.starts, flow.transfer.starts], [[], 0, 5]);
        // What it still prints is dropped, its end is not an error.
        flow.lines({event: "match", index: 2, match: row(3).match}, {event: "error", error: "Killed"}, {event: "done"});
        flow.exit();
        same([flow.tracks[2].outcome, flow.failures(), flow.working, flow.matching, flow.phase], ["missing", [], false, false, "confirm"]);
        // The next request is a new one: lines are taken again.
        flow.choose(1, vid(2));
        same(flow.request(), {action: "select", session: SESSION, index: 1, choice: 0, panel: true});
        flow.answer({event: "done", index: 1, match: Object.assign({}, row(2).match, {corrected: true})});
        same([flow.tracks[1].chosen, flow.chosenCount], [vid(2), 1]);
        // Lines that are no JSON objects, or events of another request, do nothing.
        flow.retryMissing();
        flow.lines("", "not json", "null", "[1, 2]", "7", "{\\"event\\": \\"match\\"", {event: "rows", rows: []}.event,
                   {event: "match", index: "length", match: {status: "matched"}}, {event: "match", index: 99, match: row(9).match},
                   {event: "match", index: -1, match: 5}, {event: "match", index: 0, match: "text"}, {event: "unknown"});
        same([flow.rows.length, flow.tracks.length, flow.transfer.stopped, flow.failures()], [3, 3, false, []]);
        flow.answer({event: "done"});
        // "text" was no match: that row counts as not searched, never as found.
        same(flow.tracks.map(item => item.outcome), ["none", "matched", "missing"]);
        """)

    def test_an_import_that_fails_returns_to_the_file_list(self):
        run_qml(FLOW + """
        const invalid = strings("en")["spotify.invalid"];
        function ready() {
          const flow = spotify();
          flow.present(true);
          flow.start("/home/u/Downloads/list.csv");
          flow.answer({event: "done", ytmusicapi: true});
          flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
          flow.useFile("/home/u/Downloads/list.csv");
          same([flow.phase, flow.request()], ["matching", {action: "import", source: {kind: "file", value: "/home/u/Downloads/list.csv"},
            own: true, panel: true}]);
          return flow;
        }
        const back = (flow, message, said) => same([flow.phase, flow.session, flow.tracks, flow.pending, flow.working, flow.failures()],
          ["found", null, [], [], false, [said]], message);
        // The helper dies without a last line.
        let flow = ready();
        flow.exit();
        back(flow, "died", invalid);
        // It reports an error, however long.
        flow = ready();
        flow.answer({event: "error", error: "E".repeat(5000)});
        back(flow, "error", "E".repeat(600));
        // It names a session that is no session id.
        for (const id of ["../../etc", "", null, 7, SESSION + "/x", SESSION.toUpperCase()]) {
          flow = ready();
          flow.answer({event: "done", session: id});
          back(flow, String(id), invalid);
        }
        // The rows arrive in pieces that are too large, or there are too many of them.
        flow = ready();
        flow.answer({event: "done", session: SESSION});
        flow.lines({event: "rows", rows: Array(101).fill(row(1))});
        assert.equal(flow.transfer.stopped, true);
        flow.lines({event: "rows", rows: [row(1)]}, {event: "done", session: SESSION, name: "N", count: 1});
        flow.exit();
        back(flow, "piece", invalid);
        flow = ready();
        flow.answer({event: "done", session: SESSION});
        for (let piece = 0; piece < 100; piece++) flow.lines({event: "rows", rows: Array(100).fill(row(1))});
        assert.equal(flow.transfer.stopped, false);
        flow.lines({event: "rows", rows: [row(1)]});
        assert.equal(flow.transfer.stopped, true);
        flow.exit();
        back(flow, "total", invalid);
        for (const rows of [{length: 1}, "rows", null]) {
          flow = ready();
          flow.answer({event: "done", session: SESSION});
          flow.lines({event: "rows", rows});
          flow.exit();
          back(flow, "shape", invalid);
        }
        // Fewer rows than announced: a cut listing is not shown as the playlist.
        flow = ready();
        flow.answer({event: "done", session: SESSION});
        flow.answer({event: "rows", rows: [row(1), row(2)]}, {event: "done", session: SESSION, name: "N", count: 3});
        back(flow, "count", invalid);
        // The file can be used again afterwards.
        flow.useFile("/home/u/Downloads/list.csv");
        assert.equal(flow.request().action, "import");

        // The search fails half-way: what was imported stays and can be searched again.
        flow = ready();
        flow.answer({event: "done", session: SESSION});
        flow.answer({event: "rows", rows: [row(1, null), row(2, null)]}, {event: "done", session: SESSION, name: "N", count: 2});
        flow.answer({event: "match", index: 0, match: row(1).match}, {event: "error", error: "Network is unreachable"});
        same([flow.phase, flow.matchedCount, flow.unsearchedCount, flow.missingCount, flow.failures(), flow.working],
             ["confirm", 1, 1, 0, ["Network is unreachable"], false]);
        // Without the search module nothing is imported at all.
        flow = spotify();
        flow.present(true);
        flow.start("/home/u/Downloads/list.csv");
        flow.answer({event: "done", ytmusicapi: false});
        flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        flow.useFile("/home/u/Downloads/list.csv");
        same([flow.phase, flow.transfer.running, flow.failures()], ["found", false, [strings("en")["spotify.searchMissing"]]]);
        // Nor a path the backend would refuse, nor anything outside the file phase.
        flow.searchAvailable = true;
        for (const path of ["relative.csv", "/a/../b.csv", "/a\\nb.csv", " /a.csv"]) flow.useFile(path);
        flow.phase = "intro";
        flow.useFile("/home/u/Downloads/list.csv");
        assert.equal(flow.transfer.running, false);
        """)

    def test_rows_are_data(self):
        run_qml(FLOW + """
        const flow = imported(spotify(), [
          {track: {title: {a: 1}, artists: "x", duration_ms: -5, spotify_id: "../../x"},
           match: {status: "matched", selected: 0, confidence: 7, candidates: [{video_id: "bad id!!!!!", url: "https://evil.invalid/"}]}},
          {track: {title: "<img src=x>", artists: [1, "A", null, "B"]}, match: {status: "matched", selected: "0", candidates: [{video_id: vid(1)}]}},
          {track: null, match: {status: "matched", selected: 5, candidates: [{video_id: vid(2)}]}},
          {match: {status: "weird", selected: 0, candidates: "none"}},
          {track: {title: "T"}, match: {status: "error", error: "E".repeat(5000), candidates: Array.from({length: 9},
            (unused, n) => ({video_id: vid(n), title: 5, score: -3, duration_s: "x", artists: {}, url: "javascript:alert(1)"}))}},
          {track: {title: "ok"}, match: {status: "matched", selected: 1, corrected: "true", confidence: "0.5",
            candidates: [null, {video_id: vid(7), score: 2, url: "https://evil.invalid/watch"}]}},
          "text", null, 7,
          {track: {title: "negative"}, match: {status: "matched", selected: -1, candidates: [{video_id: vid(8)}]}},
          {track: {title: "fraction"}, match: {status: "matched", selected: 0.5, candidates: [{video_id: vid(8)}]}},
          row(7), row(7),
        ]);
        same([flow.phase, flow.trackCount, flow.matchedCount, flow.downloadCount], ["confirm", 13, 3, 1]);
        const tracks = flow.tracks;
        // A match counts only with a well-formed id at the index it names.
        same(tracks.map(item => item.selected), ["", "", "", "", "", vid(7), "", "", "", "", "", vid(7), vid(7)]);
        same([tracks[0].title, tracks[0].artist, tracks[0].duration, tracks[0].score, tracks[0].spotifyId], ["[object Object]", "", 0, 1, ""]);
        same([tracks[1].title, tracks[1].artist], ["<img src=x>", "A, B"]);
        same([tracks[3].outcome, tracks[6].outcome, tracks[7].outcome, tracks[8].outcome], ["none", "none", "none", "none"]);
        same([tracks[4].error.length, tracks[4].candidates.length, tracks[4].candidates[0].score, tracks[4].candidates[0].duration],
             [400, 3, 0, 0]);
        same([tracks[5].score, tracks[5].corrected, tracks[5].candidates[1].score], [0.5, false, 1]);
        // Links are built from checked ids: an address that came with the data is nowhere.
        for (const item of tracks) for (const candidate of item.candidates)
          assert.ok(candidate.url === "" || candidate.url === "https://music.youtube.com/watch?v=" + candidate.id, candidate.url);
        assert.ok(!JSON.stringify(tracks).includes("evil.invalid") && !JSON.stringify(tracks).includes("javascript:"));
        flow.listen(0, "bad id!!!!!");
        flow.listen(4, vid(5));          // a candidate past the three that are shown is still one of that row
        flow.listen(4, vid(99));         // not a candidate of that row
        flow.listen(99, vid(1));
        flow.openTrack(0);
        flow.openTrack(11);
        same(opened, ["https://music.youtube.com/watch?v=" + vid(5), "https://open.spotify.com/track/" + "A".repeat(21) + "7"]);
        // A track that repeats is queued once.
        flow.confirm();
        assert.equal(flow.queueRequest().links, "https://music.youtube.com/watch?v=" + vid(7));
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class Queueing(unittest.TestCase):
    def test_links_are_previewed_and_queued_in_bounded_chunks(self):
        run_qml(FLOW + """
        const flow = imported(spotify(), Array.from({length: 1201}, (unused, n) => row(n % 1200)));
        same([flow.trackCount, flow.matchedCount, flow.downloadCount], [1201, 1201, 1200]);
        flow.confirm();
        const steps = [];
        for (let turn = 0; flow.queuer.running && turn < 20; turn++) {
          const asked = flow.queueRequest(), count = asked.links.split("\\n").length;
          steps.push([asked.action, count, asked.signature || ""]);
          same([asked.file, asked.duplicates, asked.allowAuth, asked.minimum, asked.options],
               ["", false, false, 0, {dest: "/home/u/Music/My list", mode: "audio"}]);
          // A second click meanwhile starts nothing.
          flow.confirm(); flow.queueChosen();
          flow.queuerSays(asked.action === "preview" ? {dry_run: true, accepted: count - 1, signature: "sig" + turn} : {accepted: count - 1});
        }
        // Every chunk is previewed, then queued with that preview's signature and the same links.
        same(steps, [["preview", 500, ""], ["enqueue", 500, "sig0"], ["preview", 500, ""], ["enqueue", 500, "sig2"],
                     ["preview", 200, ""], ["enqueue", 200, "sig4"]]);
        same([flow.said("queued"), flow.phase, flow.source, flow.queueing, flow.working], [[[1197, 0]], "", "", false, false]);
        assert.equal(flow.tracks.every(item => item.queued), true);
        // The import stays for the review page, and nothing of it can be queued twice.
        assert.equal(flow.session.id, SESSION);
        flow.queueChosen();
        flow.phase = "confirm";
        flow.confirm();
        assert.equal(flow.queuer.running, false);

        // Everything was in the queue already: said once, and the tracks are done with.
        const known = imported(spotify(), [row(1), row(2)]);
        known.confirm();
        known.queuerSays({dry_run: true, accepted: 0, signature: "s"});
        same([known.queuer.running, known.said("queued"), known.failures()], [false, [[0, 0]], [strings("en")["spotify.nothingNew"]]]);
        // Outside the confirmation the card's button does nothing.
        const early = imported(spotify(), [row(1)]);
        early.phase = "found";
        early.confirm();
        assert.equal(early.queuer.running, false);
        """)

    def test_queueing_stops_at_the_first_bad_answer(self):
        run_qml(FLOW + """
        const invalid = strings("en")["spotify.queueInvalid"];
        const rows = Array.from({length: 600}, (unused, n) => row(n));
        for (const [reply, said] of [[{error: "Queue is full " + "x".repeat(1000)}, ("Queue is full " + "x".repeat(1000)).slice(0, 600)],
                                    ["", invalid], ["not json", invalid], ["null", invalid], ["7", invalid],
                                    ["x".repeat(2097152), invalid]]) {
          const flow = imported(spotify(), rows);
          flow.confirm();
          flow.queuerSays({dry_run: true, accepted: 500, signature: "a"});
          flow.queuerSays({accepted: 500});
          assert.equal(flow.queueRequest().links.split("\\n").length, 100);
          flow.queuerSays(reply);
          same([flow.queuer.running, flow.queuePhase, flow.working, flow.phase, flow.failures(), flow.said("queued")],
               [false, "", false, "confirm", [said], []], String(reply).slice(0, 20));
          // Nothing is marked as queued on a guess; the button works again.
          assert.equal(flow.tracks.some(item => item.queued), false);
          flow.confirm();
          same([flow.queueRequest().action, flow.queueRequest().links.split("\\n").length], ["preview", 500]);
        }
        // The helper exits without any output: one failure, no hang, and a late answer changes nothing.
        const flow = imported(spotify(), rows);
        flow.confirm();
        flow.queuer.alive = false;
        flow.exec_(member(flow.source_, "id: queuer", "onExited"));
        flush();
        same([flow.queuePhase, flow.working, flow.failures()], ["", false, [invalid]]);
        flow.exec_(member(flow.source_, "id: queuer", "onStreamFinished"), ["text"],
                   [JSON.stringify({dry_run: true, accepted: 500, signature: "late"})]);
        flush();
        same([flow.queuePhase, flow.queuer.running, flow.failures().length], ["", false, 1]);
        """)

    def test_cancel_and_stop_during_queueing(self):
        run_qml(FLOW + """
        const rows = Array.from({length: 600}, (unused, n) => row(n, n < 599 ? "matched" : "uncertain"));
        // Esc while the first chunk is being previewed: nothing was queued, the import is dropped.
        let flow = imported(spotify(), rows);
        flow.confirm();
        flow.cancel();
        same([flow.phase, flow.queuePhase, flow.queuer.stopped, flow.session, flow.tracks], ["", "", true, null, []]);
        // The stopped helper's answer queues nothing more and reports nothing.
        flow.queuerSays({dry_run: true, accepted: 500, signature: "late"});
        same([flow.queuer.running, flow.said("queued"), flow.failures()], [false, [], []]);

        // "Cancel" on the review page while chosen tracks are being queued: the page keeps its tracks.
        flow = imported(spotify(), rows);
        flow.confirm();
        flow.queuerSays({dry_run: true, accepted: 500, signature: "a"});
        flow.queuerSays({accepted: 500});
        flow.queuerSays({dry_run: true, accepted: 99, signature: "b"});
        flow.queuerSays({accepted: 99});
        same([flow.said("queued"), flow.phase, flow.reviewTracks.map(item => item.index)], [[[599, 1]], "", [599]]);
        flow.choose(599, vid(599));
        flow.answer({event: "done", index: 599, match: Object.assign({}, row(599).match, {corrected: true})});
        assert.equal(flow.chosenCount, 1);
        flow.queueChosen();
        assert.equal(flow.queueRequest().links, "https://music.youtube.com/watch?v=" + vid(599));
        flow.stopWork();
        flow.queuerSays({dry_run: true, accepted: 1, signature: "c"});
        same([flow.queuer.running, flow.tracks[599].queued, flow.chosenCount, flow.session.id, flow.said("queued").length],
             [false, false, 1, SESSION, 1]);
        // A new link in the field ends the card but not an import that already queued something.
        flow.start(`spotify:playlist:${ID}`);
        same([flow.phase, flow.session.id, flow.tracks.length], ["intro", SESSION, 600]);
        // Using another file replaces it.
        flow.showFiles();
        flow.present(true);
        if (flow.transfer.running) flow.answer({event: "done", ytmusicapi: true});
        if (flow.scanner.running) flow.listed({event: "done", exports: [], folder: "/home/u/Downloads"});
        flow.useFile("/home/u/Downloads/other.csv");
        same([flow.session, flow.tracks, flow.anyQueued], [null, [], false]);
        """)

    def test_sign_in_options_are_confirmed_for_each_queueing(self):
        run_qml(FLOW + """
        for (const [key, value] of [["browser", "firefox"], ["cookies_file", "/c.txt"], ["proxy", "socks5://p.invalid"],
                                    ["referer", "https://r.invalid"], ["headers", {"X-A": "1"}]]) {
          const flow = imported(spotify({options: {dest: "/d", [key]: value}}), [row(1), row(2), row(3, "uncertain")]);
          assert.equal(flow.needsAuthConfirm, true, key);
          flow.confirm();
          assert.equal(flow.queuer.running, false, key);
          flow.authConfirmed = true;
          flow.confirm();
          same([flow.queueRequest().allowAuth, flow.queueRequest().options[key]], [true, value], key);
          // The options change while the helper runs: what was confirmed is what is queued.
          flow.options = {dest: "/elsewhere", [key]: value, quality: "low"};
          assert.equal(flow.authConfirmed, false, key);
          flow.queuerSays({dry_run: true, accepted: 2, signature: "s"});
          same(flow.queueRequest().options, {dest: "/d/My list", [key]: value, mode: "audio"}, key);
          flow.queuerSays({accepted: 2});
          same(flow.said("queued"), [[2, 1]], key);
          // The next queueing asks again.
          flow.choose(2, vid(3));
          flow.answer({event: "done", index: 2, match: Object.assign({}, row(3).match, {corrected: true})});
          flow.queueChosen();
          assert.equal(flow.queuer.running, false, key);
        }
        // Without such options nothing needs confirming and nothing is allowed.
        const plain = imported(spotify({options: {dest: "/d", headers: {}, browser: "", proxy: null}}), [row(1)]);
        assert.equal(plain.needsAuthConfirm, false);
        plain.confirm();
        assert.equal(plain.queueRequest().allowAuth, false);
        // An invalid option (the panel is not ready): nothing is queued.
        const waiting = imported(spotify({ready: false}), [row(1)]);
        waiting.confirm();
        assert.equal(waiting.queuer.running, false);
        """)

    def test_destination_stays_inside_the_download_folder(self):
        run_qml(FLOW + """
        const folder = name => {
          const flow = spotify({options: {dest: "/home/u/Music///"}});
          flow.session = {id: SESSION};
          flow.playlistName = name;
          return flow.destination;
        };
        for (const [name, wanted] of [["../../etc", "/home/u/Music/etc"], ["..", "/home/u/Music"], ["/abs/path", "/home/u/Music/abs path"],
                                     ["$HOME/x", "/home/u/Music/HOME x"], ["a\\u0000b\\nc", "/home/u/Music/a b c"],
                                     [".hidden", "/home/u/Music/hidden"], ["  -rf ", "/home/u/Music/rf"], ["", "/home/u/Music"],
                                     ["a/b\\\\c", "/home/u/Music/a b c"], [" . - . ", "/home/u/Music"]])
          assert.equal(folder(name), wanted, name);
        for (const name of ["x".repeat(300), "/".repeat(300) + "x", "\\u{1F3B5}".repeat(100), "../".repeat(50) + "etc/passwd"]) {
          const dest = folder(name), stem = dest.slice("/home/u/Music".length);
          assert.ok(stem === "" || /^\\/[^\\/]{1,80}$/.test(stem), dest);
          assert.ok(!dest.split("/").includes(".."), dest);
        }
        // No absolute folder: the name is not appended to something relative, and nothing is sent as a folder.
        const relative = spotify({options: {dest: "Music"}, defaultDest: ""});
        relative.session = {id: SESSION};
        relative.playlistName = "List";
        assert.equal(relative.destination, "Music");
        const none = imported(spotify({options: {}, defaultDest: ""}), [row(1)]);
        none.watchFolder = "";
        assert.equal(none.destination, "");
        none.confirm();
        same(none.queueRequest().options, {mode: "audio"});
        // The default folder stands in for an empty option.
        const standIn = spotify({options: {dest: ""}, defaultDest: "/home/u/Downloads/"});
        standIn.session = {id: SESSION};
        standIn.playlistName = "List";
        assert.equal(standIn.destination, "/home/u/Downloads/List");
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class Review(unittest.TestCase):
    def test_choices_are_checked_before_they_are_sent(self):
        run_qml(FLOW + """
        const flow = imported(spotify(), [row(1, "uncertain"), row(2), row(3, "missing", {candidates: []})]);
        // Not a candidate of that row, not a row, not a link, not the user's own choice: no request.
        flow.choose(0, "nope"); flow.choose(0, vid(9)); flow.choose(99, vid(1)); flow.choose("x", vid(1)); flow.choose(2, vid(3));
        flow.chooseLink(0, "   "); flow.chooseLink(0, "h".repeat(2049)); flow.chooseLink(99, "https://music.youtube.com/watch?v=x");
        flow.clearChoice(1); flow.clearChoice(2); flow.clearChoice(99);
        same([flow.transfer.running, flow.pending], [false, []]);
        // A pasted link goes to the backend's check as data, trimmed.
        flow.chooseLink(2, "  https://music.youtube.com/watch?v=" + vid(3) + " ");
        same(flow.request(), {action: "select", session: SESSION, index: 2, choice: {link: "https://music.youtube.com/watch?v=" + vid(3)}, panel: true});
        // While it runs, another choice is not queued behind it.
        flow.choose(0, vid(1)); flow.chooseLink(0, "https://music.youtube.com/watch?v=" + vid(1)); flow.exportList("csv", "~/x.csv");
        assert.equal(flow.pending.length, 0);
        // The answer names the rows it applies to; only the user's own choice counts as chosen.
        flow.answer({event: "done", index: 2, indices: [2, 77, "x"], match: {status: "matched", selected: 0, corrected: true,
          candidates: [{video_id: vid(3)}]}});
        same([flow.tracks[2].chosen, flow.tracks[2].corrected, flow.chosenCount, flow.reviewTracks.map(item => item.index)], [vid(3), true, 1, [0]]);
        flow.clearChoice(2);
        same(flow.request(), {action: "select", session: SESSION, index: 2, choice: null, panel: true});
        flow.answer({event: "done", index: 2, match: {status: "missing", candidates: []}});
        same([flow.tracks[2].chosen, flow.chosenCount, flow.reviewTracks.map(item => item.index)], ["", 0, [0, 2]]);
        // An answer whose match was not the user's choice is not "chosen".
        flow.choose(0, vid(1));
        flow.answer({event: "done", index: 0, match: row(1).match});
        same([flow.tracks[0].selected, flow.tracks[0].chosen, flow.chosenCount], [vid(1), "", 0]);

        // Skipping needs no backend; a skipped choice is not queued, and "again" puts it back.
        flow.choose(0, vid(1));
        flow.answer({event: "done", index: 0, match: Object.assign({}, row(1).match, {corrected: true})});
        flow.skip(0);
        same([flow.chosenCount, flow.tracks[0].skipped, flow.matchedCount], [0, true, 1]);
        flow.queueChosen();
        assert.equal(flow.queuer.running, false);
        flow.skip(0); flow.skip(42); flow.skip(-1);
        assert.equal(flow.chosenCount, 1);
        flow.queueChosen();
        assert.equal(flow.queueRequest().links, "https://music.youtube.com/watch?v=" + vid(1));
        flow.queuerSays({dry_run: true, accepted: 1, signature: "s"});
        flow.queuerSays({accepted: 1});
        // Only the chosen track went; the card's own matches wait for its button.
        same([flow.said("queued"), flow.tracks.map(item => item.queued), flow.phase], [[[1, 1]], [true, false, false], "confirm"]);
        // A queued row is settled: it cannot be skipped or cleared.
        flow.skip(0); flow.clearChoice(0);
        same([flow.tracks[0].skipped, flow.transfer.running], [false, false]);

        // The match list is written where the user says, in a known format only.
        for (const [format, path] of [["xml", "~/x.xml"], ["csv", "relative.csv"], ["csv", "/a/../b.csv"], ["csv", ""], ["", "/x"]])
          flow.exportList(format, path);
        assert.equal(flow.transfer.running, false);
        flow.exportList("links", "~/out.txt");
        same(flow.request(), {action: "export", session: SESSION, format: "links", dest: "/home/u/out.txt", panel: true});
        flow.answer({event: "done", path: "/home/u/out.txt" + "x".repeat(9000), rows: "3", skipped: null});
        same([flow.exported.path.length, flow.exported.rows, flow.exported.skipped], [4096, 3, 0]);
        """)

    def test_rows_of_the_page_follow_the_tracks(self):
        run_qml(REVIEW + """
        const page = review([track(0, "matched"), track(1), track(2, "missing"), track(3, "matched"), track(4, "error"), track(5, "none")]);
        same([page.model.rows(), page.expanded, page.canRetry], [[1, 2, 4, 5], -1, true]);
        page.visible = false;
        page.visible = true;
        assert.equal(page.expanded, 1);
        // The open track was chosen: it stays open and listed until it is queued, then the next one opens.
        let next = page.tracks.map(item => Object.assign({}, item));
        next[1].chosen = "v";
        page.publish(next);
        same([page.model.rows(), page.expanded], [[1, 2, 4, 5], 1]);
        next = next.map(item => Object.assign({}, item));
        next[1].queued = true;
        page.publish(next);
        same([page.model.rows(), page.expanded], [[2, 4, 5], 2]);
        // The tracks come in another order: the rows move, they are not made anew (an open row keeps its state).
        const shown = new Set(page.model.items);
        page.publish(next.slice().reverse());
        same(page.model.rows(), [5, 4, 2]);
        assert.ok(page.model.items.every(item => shown.has(item)));
        page.publish(next);
        // A queued track opened on purpose (from "All") is not closed by the next change.
        page.all = true;
        same(page.model.rows(), [0, 1, 2, 3, 4, 5]);
        page.expanded = 1;
        page.publish(next.map(item => Object.assign({}, item)));
        assert.equal(page.expanded, 1);
        page.all = false;
        same(page.model.rows(), [1, 2, 4, 5]);
        // The import is replaced by a shorter one: the open row is gone, the first that needs a decision opens.
        page.publish([track(0, "matched")]);
        same([page.model.rows(), page.expanded, page.canRetry], [[], -1, false]);
        page.publish([track(0, "matched"), track(1, "none"), track(2)]);
        same([page.model.rows(), page.expanded, page.canRetry], [[1, 2], 1, true]);
        page.publish([]);
        same([page.model.rows(), page.expanded], [[], -1]);

        // Any sequence of changes leaves exactly the wanted rows, in the order of the tracks.
        let seed = 7;
        const random = below => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) % below;
        for (let round = 0; round < 1500; round++) {
          const length = random(12);
          const list = Array.from({length}, (unused, index) => track(index, ["matched", "uncertain", "missing", "error", "none"][random(5)],
            {skipped: random(5) === 0, queued: random(6) === 0, chosen: random(7) === 0 ? "v" : ""}));
          if (random(3) === 0) list.reverse();
          if (random(4) === 0) page.all = !page.all;
          if (random(4) === 0 && length) page.expanded = random(length);
          page.publish(list);
          same(page.model.rows(), list.filter(item => page.all || page.needs(item) || item.index === page.expanded).map(item => item.index),
               "round " + round);
        }
        // One track of a long list changes: the list is not rebuilt.
        const long = review(Array.from({length: 2000}, (unused, index) => track(index)));
        assert.equal(long.model.count, 2000);
        long.model.ops = 0;
        next = long.tracks.map(item => Object.assign({}, item));
        next[1000].skipped = true;
        long.publish(next);
        same([long.model.ops, long.model.count, long.model.rows().includes(1000)], [1, 1999, false]);
        """)

    def test_names_and_numbers_from_files_are_shown_as_they_are(self):
        run_qml(FLOW + REVIEW + """
        const page = review([]);
        const flow = {now: 1000000, candidates: [], selectedFile: "", reviewTracks: [], picks: [], folders: [],
          pickFile(path) { this.picks.push(path); }, addFolder(path) { this.folders.push(path); }, present() {}};
        const card = load("SpotifyCard.qml", {catalog: catalogOf("en"), flow, options: {}, home: "/home/u"});
        // A "%1" or "%2" in a name or path is text, not a place for the next value.
        for (const fill of [page.fill, card.fill]) {
          assert.equal(fill("%1 · %2 tracks", ["100%2 hits %1", "12"]), "100%2 hits %1 · 12 tracks");
          assert.equal(fill("Saved %1 rows to %2", ["3", "/tmp/%1/%2 & <b>.csv"]), "Saved 3 rows to /tmp/%1/%2 & <b>.csv");
          assert.equal(fill("%1 %3 %2", ["a"]), "a %3 %2");
          assert.equal(fill("%1", [null]), "null");
        }
        for (const language of LANGUAGES) {
          const table = strings(language);
          assert.equal(card.fill(table["spotify.alsoRow"], ["%2.csv", "7"]).includes("%2.csv"), true, language);
          assert.equal(page.fill(table["review.exported"], ["7", "/x/%1.csv"]).includes("/x/%1.csv"), true, language);
        }
        // Long names are cut for the row; the home folder is written "~" and nothing else is.
        assert.equal(card.shorten("x".repeat(41)), "x".repeat(38) + "…");
        assert.equal(card.shorten("x".repeat(40)), "x".repeat(40));
        same([card.shorten(null), card.shorten(7)], ["", "7"]);
        same([card.tilde("/home/u"), card.tilde("/home/u/a.csv"), card.tilde("/home/user/a.csv"), card.tilde("/x/home/u/a"), card.tilde(null)],
             ["~", "~/a.csv", "/home/user/a.csv", "/x/home/u/a", ""]);
        card.home = "";
        assert.equal(card.tilde("/a.csv"), "/a.csv");
        // Ages: a clock that went backwards or a missing time never shows a negative or absurd age.
        const en = strings("en");
        const age = (modified, tracks = 5) => card.saved({modified, tracks});
        assert.equal(age(1000000), en["spotify.savedNow"].replace("%1", "5"));
        assert.equal(age(1000500), en["spotify.savedNow"].replace("%1", "5"));
        assert.equal(age(0), en["spotify.fileTracks"].replace("%1", "5"));
        assert.equal(age(undefined, "many"), en["spotify.fileTracks"].replace("%1", "0"));
        assert.equal(age(1000000 - 119), en["spotify.savedSeconds"].replace("%1", "5").replace("%2", "119"));
        assert.equal(age(1000000 - 120), en["spotify.savedMinutes"].replace("%1", "5").replace("%2", "2"));
        assert.equal(age(1000000 - 7200), en["spotify.savedHours"].replace("%1", "5").replace("%2", "2"));
        assert.equal(age(1000000 - 172800), en["spotify.savedDays"].replace("%1", "5").replace("%2", "2"));
        // Enter in the path field: a file is selected, anything else is a folder to list. Neither imports.
        for (const text of ["  ~/a.csv ", "/x/list.JSON", "/x/folder", "~/lists/", "   ", "", null]) card.picked(text);
        same([flow.picks, flow.folders], [["~/a.csv", "/x/list.JSON"], ["/x/folder", "~/lists/"]]);

        // Durations and scores from the data.
        same([page.clock(0), page.clock(59.4), page.clock(3599.6), page.clock(-5), page.clock("x"), page.clock(null)],
             ["0:00", "0:59", "60:00", "0:00", "0:00", "0:00"]);
        same([page.percent(0.555), page.percent(7), page.percent(-1), page.percent(NaN), page.percent("0.5"), page.percent(null)],
             ["56", "100", "0", "0", "50", "0"]);
        same([page.statusText(null), page.statusText(track(1, "weird")), page.statusText(track(1, "uncertain"), true)],
             ["", en["spotify.statusNone"], en["review.scored"].replace("%1", en["spotify.statusUncertain"]).replace("%2", "50")]);
        // What was done to a track says more than how it was matched.
        same([page.statusText(track(1, "matched", {queued: true, skipped: true, chosen: "v"})), page.statusText(track(1, "error", {skipped: true})),
              page.statusText(track(1, "missing", {chosen: "v"}))], [en["spotify.statusQueued"], en["spotify.statusSkipped"], en["review.chosen"]]);
        """)


if __name__ == "__main__":
    unittest.main()
