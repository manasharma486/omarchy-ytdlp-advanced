"""Edge cases of one row of the download list: actions per job state, the meta line, scheduled rules.

JobRow.qml, the rule row of DownloadsView.qml and Schedules.qml run in Node around stand-ins
(see test_robust_lists_qml.py for the harness).
"""
import json
import unittest

import jobs
from test_robust_lists_qml import LANGUAGES, NODE, code, commands, function, getters, read, row_script, run_js, view_script


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class RowActions(unittest.TestCase):
    def test_buttons_and_menu_per_state(self):
        run_js(row_script() + """
        const cases = [
          [{status: "running", phase: "downloading", progress: 40}, ["pause", "cancel"], []],
          [{status: "paused"}, ["resume", "cancel"], []],
          [{status: "queued"}, [], ["pause", "edit", "take"]],
          [{status: "completed", path: "/v/a.mp4"}, ["open", "folder"], ["speech", "retry", "remove"]],
          [{status: "completed", path: "/v/a.MP3"}, ["open", "folder"], ["speech", "normalize", "retry", "remove"]],
          [{status: "completed", path: "/v/a.en.VTT"}, ["open", "folder"], ["editor", "retry", "remove"]],
          [{status: "completed", path: "/v/a.json"}, ["open", "folder"], ["retry", "remove"]],
          // Finished without a file on record: nothing to open and nothing for Studio.
          [{status: "completed", path: ""}, ["folder"], ["retry", "remove"]],
          [{status: "completed"}, ["folder"], ["retry", "remove"]],
          [{status: "failed", error: "HTTP Error 500"}, ["retry"], ["remove"]],
          [{status: "failed", access: "unlisted"}, ["retry"], ["remove"]],
          [{status: "failed", access: "login", drm: true}, ["retry"], ["remove"]],
          [{status: "cancelled"}, ["retry"], ["remove"]],
          // A cancelled job keeps what the site said, but signing in is only offered for a failure.
          [{status: "cancelled", access: "login"}, ["retry"], ["remove"]],
        ];
        for (const [fields, pressed, listed] of cases) {
          job = Object.assign({id: "j1"}, fields);
          queueIndex = -1;
          assert.deepEqual(press(), pressed, JSON.stringify(fields));
          assert.deepEqual(values(), listed, JSON.stringify(fields));
          for (const args of sent) assert.equal(args[1], "j1");
        }
        // A queued row that knows its place can also be moved.
        job = {id: "j1", status: "queued"};
        queueIndex = 0;
        assert.deepEqual(values(), ["top", "up", "down", "pause", "edit", "take"]);
        assert.deepEqual(menuOptions.filter(option => option.enabled === false).map(option => option.value), ["top", "up"]);
        queueIndex = 4;
        assert.equal(menuOptions.some(option => option.enabled === false), false);
        // A place only counts for a queued row: a running one cannot be dragged or moved.
        job = {id: "j1", status: "running"};
        assert.equal(movable, false);
        """)

    def test_a_failure_that_signing_in_can_fix(self):
        run_js(row_script() + """
        for (const access of ["login", "members", "private", "premium"]) {
          job = {id: "j1", status: "failed", access};
          assert.deepEqual(values(), ["retry", "remove"], access);
          // No browser chosen in Options: the button asks which one and sends nothing yet.
          browser = "";
          browserMenu.close();
          assert.deepEqual(press(), [], access);
          assert.equal(browserMenu.opened, true);
          assert.deepEqual(press(), []);
          assert.equal(browserMenu.opened, false);
          // With one chosen the same button retries signed in, and drops a cookies file.
          browser = "brave";
          assert.deepEqual(press(), ["retry"]);
          assert.deepEqual(sent, [["retry", "j1", "--options", '{"browser":"brave","cookies_file":null}']]);
          assert.equal(browserMenu.opened, false);
        }
        // DRM is not an access problem a browser solves.
        job = {id: "j1", status: "failed", access: "premium", drm: true};
        assert.equal(accessProblem, false);
        """)

    def test_retry_with_a_browser_only_takes_a_listed_browser(self):
        run_js(row_script() + """
        job = {id: "j1", status: "failed", access: "login"};
        sent = [];
        for (const name of ["", "Firefox", "firefox ", "safari", "--exec", "firefox --profile x", "__proto__",
                            "constructor", "length", 0, null, undefined, {value: "firefox"}, ["firefox"]])
          retryWith(name);
        assert.deepEqual(sent, []);
        for (const entry of browsers) retryWith(entry.value);
        assert.equal(sent.length, browsers.length);
        for (const args of sent) {
          assert.equal(args.length, 4);
          assert.deepEqual(Object.keys(JSON.parse(args[3])).sort(), ["browser", "cookies_file"]);
        }
        // A setting that is no longer a listed browser falls back to nothing being sent.
        browser = "safari";
        assert.deepEqual(press(), []);
        """)

    def test_a_row_without_an_id_sends_nothing_from_its_menu(self):
        run_js(row_script() + """
        // The stand-in the list uses while a listing is replaced, and a row whose id was lost.
        for (const fields of [{status: "queued"}, {status: "completed", path: "/v/a.srt"}, {status: "failed", access: "login"},
                              {id: "", status: "cancelled"}, {id: null, status: "queued"}]) {
          job = fields;
          queueIndex = 2;
          sent = []; studio = []; edits = [];
          for (const value of ["top", "up", "down", "pause", "edit", "take", "editor", "speech", "normalize", "retry", "remove"])
            choose(value);
          retryWith("firefox");
          assert.deepEqual([sent, studio, edits], [[], [], []], JSON.stringify(fields));
        }
        """)

    def test_menu_choices_send_one_known_command_each(self):
        parser = commands()
        run_js(row_script() + """
        const known = %s;
        job = {id: "ab12", status: "queued"};
        queueIndex = 3;
        const expected = {top: ["move", "ab12", "0"], up: ["move", "ab12", "up"], down: ["move", "ab12", "down"],
                          pause: ["pause", "ab12"], take: ["take", "ab12"]};
        for (const value of values()) {
          sent = []; edits = [];
          choose(value);
          if (value === "edit") { assert.deepEqual([sent, edits], [[], ["ab12"]]); continue; }
          assert.deepEqual(sent, [expected[value]]);
        }
        // Nothing but the listed values does anything: no command name can be passed through.
        sent = []; studio = []; edits = [];
        for (const value of ["clear", "clear-queue", "cancel", "resume", "open", "folder", "move", "worker", "", "TOP",
                             "__proto__", "toString", undefined, null, 0])
          choose(value);
        assert.deepEqual([sent, studio, edits], [[], [], []]);
        // Studio is only asked for a finished file, with the path as the listing gave it.
        job = {id: "ab12", status: "completed", path: "/v/It's <b>a</b> $(file).srt"};
        choose("editor");
        assert.deepEqual(studio, [["/v/It's <b>a</b> $(file).srt", "editor"]]);
        job = {id: "ab12", status: "failed", path: "/v/a.srt"};
        studio = [];
        choose("editor"); choose("speech"); choose("normalize");
        assert.deepEqual(studio, []);
        // Every command a row can send exists in main.py.
        const verbs = new Set();
        for (const fields of [{status: "running"}, {status: "paused"}, {status: "completed", path: "/v/a.mp4"},
                              {status: "failed"}, {status: "cancelled"}, {status: "queued"}]) {
          job = Object.assign({id: "ab12"}, fields);
          press().forEach(verb => verbs.add(verb));
          for (const value of values()) { sent = []; choose(value); sent.forEach(args => verbs.add(args[0])); }
        }
        assert.deepEqual([...verbs].sort(), ["cancel", "folder", "move", "open", "pause", "remove", "resume", "retry", "take"]);
        for (const verb of verbs) assert.ok(known.includes(verb), verb);
        """ % json.dumps(sorted(parser)))

    def test_destructive_actions_are_marked(self):
        run_js(row_script() + """
        // Cancel is the only direct button that ends something; it says so, and so do the menu's removals.
        for (const status of ["running", "paused"]) {
          job = {id: "j1", status};
          const ending = buttons.filter(button => button.shown() && button.destructive);
          assert.equal(ending.length, 1);
          sent = [];
          ending[0].click();
          assert.deepEqual(sent, [["cancel", "j1"]]);
        }
        for (const fields of [{status: "queued"}, {status: "completed", path: "/v/a.mp4"}, {status: "failed"},
                              {status: "failed", access: "login"}, {status: "cancelled"}]) {
          job = Object.assign({id: "j1"}, fields);
          const last = menuOptions[menuOptions.length - 1];
          assert.deepEqual([["take", "remove"].includes(last.value), last.destructive], [true, true]);
          assert.equal(menuOptions.filter(option => option.destructive).length, 1);
        }
        """)

    def test_file_kind_reads_only_the_extension(self):
        run_js(row_script() + """
        const kind = path => { job = {id: "j1", status: "completed", path}; return fileKind; };
        assert.equal(kind("/v/show.SRT"), "captions");
        assert.equal(kind("/v/a.b.c.opus"), "audio");
        assert.equal(kind("/v/clip.webm"), "video");
        // A folder or a name that merely contains an extension is not that kind of file.
        for (const path of ["/v/album.mp3/cover.jpg", "/v/notes.srt.txt", "/v/mp4", "/v/a.mp4.part", "/v/a.mp4 ",
                            "/v/.srt/", "/v/a.info.json", ""])
          assert.equal(kind(path), "", path);
        // Not completed: no kind, whatever the path says.
        job = {id: "j1", status: "failed", path: "/v/a.mp4"};
        assert.equal(fileKind, "");
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class RowText(unittest.TestCase):
    def test_meta_line_survives_missing_and_hostile_fields(self):
        run_js(row_script() + """
        const meta_of = fields => { job = Object.assign({id: "j1"}, fields); return meta; };
        // Remote strings are cut, never the whole line the site sent.
        const long = "9".repeat(5000);
        const line = meta_of({status: "running", phase: "downloading", progress: 12.4, speed: long, eta: long,
                              item: 2, count: 5});
        assert.ok(line.length < 120, line.length);
        assert.ok(line.includes("12%"));
        assert.ok(line.includes("2 of 5"));
        // Progress that is not a positive number reads as starting, and never as "NaN%".
        for (const progress of [undefined, null, 0, -5, NaN, "abc", {}])
          assert.equal(meta_of({status: "running", phase: "downloading", progress}), strings["starting"], String(progress));
        assert.equal(meta_of({status: "running", phase: "processing", progress: 100}), strings["processing"]);
        // Half a playlist position is no position.
        assert.ok(!meta_of({status: "running", progress: 5, item: 3, count: 0}).includes("of"));
        // Options may be missing, null or not an object at all.
        for (const options of [undefined, null, "audio", 7, []])
          assert.equal(meta_of({status: "queued", options}), strings["queued"] + " · " + strings["composer.video"]);
        assert.equal(meta_of({status: "paused", options: {mode: "audio"}}), strings["paused"] + " · " + strings["composer.audio"]);
        // An unknown mode falls back to Video instead of showing a raw key.
        assert.ok(meta_of({status: "queued", options: {mode: "hologram"}}).endsWith(strings["composer.video"]));
        for (const text of [meta_of({status: "completed", options: {mode: "__proto__"}}), meta_of({status: "failed"}),
                            meta_of({status: "cancelled"}), meta_of({})])
          assert.doesNotMatch(text, /undefined|null|NaN|\\[object|access\\.|downloads\\./, text);
        """)

    def test_access_reasons_have_text_for_every_value_the_backend_reports(self):
        # jobs.access_error() decides the label; the row turns it into a catalog key.
        labels = set()
        for message in ("This video is DRM protected", "Premium only content", "Join this channel to get access",
                        "This video is private.", "Sign in to confirm your age", "HTTP Error 403: Forbidden", ""):
            labels.add(jobs.access_error(message)["access"])
        self.assertEqual(labels, {"drm", "premium", "members", "private", "login", "unknown"})
        for language in LANGUAGES:
            with self.subTest(language=language):
                run_js(row_script() + """
                for (const access of %s) {
                  job = {id: "j1", status: "failed", access, drm: access === "drm", finished: 0, created: 0};
                  const expected = access === "unknown" ? strings["failed"] : strings["access." + access];
                  assert.equal(meta, expected, access);
                }
                // "public" and "unlisted" come from inspecting a link: the first is no reason for a failure.
                job = {id: "j1", status: "failed", access: "public"};
                assert.equal(meta, strings["failed"]);
                job = {id: "j1", status: "failed", access: "unlisted"};
                assert.equal(meta, strings["access.unlisted"]);
                """ % json.dumps(sorted(labels)), language)

    def test_today_and_yesterday_across_midnight_and_a_clock_change(self):
        run_js(row_script() + """
        const at = (...parts) => new RealDate(...parts).getTime() / 1000;
        const finished = seconds => { job = {id: "j1", status: "cancelled", finished: seconds}; return meta.split(" · ")[0]; };
        NOW = new RealDate(2026, 5, 15, 0, 0, 30).getTime();          // half a minute after midnight
        assert.equal(finished(at(2026, 5, 15, 0, 0, 5)), "Today 00:00");
        assert.equal(finished(at(2026, 5, 14, 23, 59, 59)), "Yesterday 23:59");
        assert.equal(finished(at(2026, 5, 13, 23, 59, 59)), "2026-06-13 23:59");
        // 29 March 2026 has 23 hours in this zone, 25 October has 25: a day is still a day.
        NOW = new RealDate(2026, 2, 29, 12, 0).getTime();
        assert.equal(finished(at(2026, 2, 28, 0, 30)), "Yesterday 00:30");
        assert.equal(finished(at(2026, 2, 29, 3, 30)), "Today 03:30");
        NOW = new RealDate(2026, 9, 26, 0, 30).getTime();
        assert.equal(finished(at(2026, 9, 25, 0, 10)), "Yesterday 00:10");
        assert.equal(finished(at(2026, 9, 24, 23, 50)), "2026-10-24 23:50");
        // A finish time ahead of the clock (the clock was set back) is a date, not "Yesterday".
        assert.equal(finished(at(2026, 9, 27, 8, 0)), "2026-10-27 08:00");
        // No usable time: the line starts with the state instead of an empty part.
        for (const seconds of [0, -1, NaN, null, undefined, "soon"]) {
          job = {id: "j1", status: "cancelled", finished: seconds, created: seconds};
          assert.equal(meta, strings["cancelled"], String(seconds));
        }
        // Without a finish time the creation time stands in.
        job = {id: "j1", status: "failed", finished: 0, created: at(2026, 9, 26, 0, 5)};
        assert.equal(meta, "Today 00:05 · " + strings["failed"]);
        """)

    def test_sizes_and_the_progress_bar_stay_in_range(self):
        run_js(row_script() + """
        assert.equal(size(0), ""); assert.equal(size(-1), ""); assert.equal(size(NaN), ""); assert.equal(size("x"), "");
        assert.equal(size(undefined), "");
        assert.equal(size(1), "0.0 MiB");
        assert.equal(size(5.5 * 1048576), "5.5 MiB");
        assert.equal(size(412 * 1048576), "412 MiB");
        assert.equal(size(1024 * 1048576), "1.0 GiB");
        assert.equal(size(1.5 * 1024 * 1048576), "1.5 GiB");
        // Just under a gibibyte must not read as "1024 MiB".
        assert.equal(size(1024 * 1048576 - 1), "1.0 GiB");
        assert.equal(size(1023.4 * 1048576), "1023 MiB");
        // The size only shows for a finished file.
        job = {id: "j1", status: "completed", bytes: 3 * 1048576, options: {mode: "audio"}};
        assert.ok(meta.endsWith(strings["composer.audio"] + " · 3.0 MiB"));
        job = {id: "j1", status: "failed", bytes: 3 * 1048576};
        assert.ok(!meta.includes("MiB"));
        // The bar never leaves its track.
        for (const [progress, share] of [[0, 0], [-20, 0], [50, 0.5], [100, 1], [250, 1], [Infinity, 1]]) {
          job = {id: "j1", status: "running", progress};
          assert.equal(barShare(), share, String(progress));
        }
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class ScheduledRows(unittest.TestCase):
    def test_rule_menu_follows_the_rule_state(self):
        run_js(view_script() + """
        const listed = fields => { rule = fields; return ruleMenu().map(option => option.value); };
        assert.deepEqual(listed({kind: "subscribe", next: 1800000000, enabled: true}), ["run", "pause", "remove"]);
        assert.deepEqual(listed({kind: "subscribe", next: 1800000000, enabled: false}), ["run", "resume", "remove"]);
        // A rule that has run for the last time can neither be paused nor resumed.
        for (const next of [null, undefined, 0])
          assert.deepEqual(listed({kind: "schedule", next, enabled: true}), ["run", "remove"]);
        const options = ruleMenu();
        assert.deepEqual(options.filter(option => option.destructive).map(option => option.value), ["remove"]);
        assert.equal(options[options.length - 1].value, "remove");
        """)

    def test_rule_line_states_and_spans(self):
        run_js(view_script() + """
        const at = (...parts) => new RealDate(...parts).getTime() / 1000;
        NOW = new RealDate(2026, 2, 28, 22, 0).getTime();   // the evening before the clocks change
        const line = fields => { rule = fields; return ruleMeta(); };
        assert.equal(line({kind: "schedule", enabled: true, next: at(2026, 2, 28, 23, 30)}), "Schedule · Today 23:30");
        assert.equal(line({kind: "schedule", enabled: true, next: at(2026, 2, 29, 23, 30)}), "Schedule · Tomorrow 23:30");
        assert.equal(line({kind: "schedule", enabled: true, next: at(2026, 2, 30, 0, 30)}), "Schedule · 2026-03-30 00:30");
        // Overdue (the timer has not come round yet) is a date, never "Tomorrow".
        assert.equal(line({kind: "schedule", enabled: true, next: at(2026, 2, 27, 23, 30)}), "Schedule · 2026-03-27 23:30");
        assert.equal(line({kind: "record", enabled: false, next: at(2026, 2, 29, 6, 0), options: {duration: 5400}}),
                     [strings["record"], strings["downloads.rulePausedState"], "90 min"].join(" · "));
        assert.equal(line({kind: "subscribe", enabled: true, next: null, every: 21600}),
                     [strings["subscribe"], strings["downloads.ruleDone"], "Every 6 h"].join(" · "));
        // A kind this version does not know is listed as a plain schedule; options may be missing.
        assert.equal(line({kind: "mystery", next: null}), strings["schedule"] + " · " + strings["downloads.ruleDone"]);
        assert.equal(line({kind: "record", next: null, options: null}), strings["record"] + " · " + strings["downloads.ruleDone"]);
        // A length only belongs to a recording, an interval only to a subscription.
        assert.ok(!line({kind: "schedule", next: null, every: 3600, options: {duration: 600}}).includes("min"));

        const length = seconds => span(seconds, "downloads.hours", "downloads.minutes");
        for (const none of [0, -60, NaN, null, undefined, "", "soon", {}]) assert.equal(length(none), "", String(none));
        assert.equal(length(1), "1 min");
        assert.equal(length(89), "1 min");
        assert.equal(length(3600), "1 h");
        assert.equal(length(5400), "90 min");
        assert.equal(length(600 * 60), "10 h");
        assert.equal(length(601 * 60), "10.0 h");
        assert.equal(length(31536000), "8760 h");
        assert.equal(span(300, "downloads.everyHours", "downloads.everyMinutes"), "Every 5 min");
        """)

    def test_schedules_only_sends_a_listed_operation_for_a_plain_id(self):
        source = code(read("Schedules"))
        run_js("""
        var ran = [];
        const edit = {run(args) { ran.push(args); return true; }};
        %s
        %s
        %s
        for (const id of ["", "--help", "-1", "abc; rm -rf ~", "ABCDEF", "a b", "a\\n", "g1", "../x", "a".repeat(65),
                          null, undefined, {}, ["a1", "b2"], 1.5, -3])
          for (const op of operations) act(id, op);
        for (const op of ["delete", "tick", "timer", "", "RUN", "run ", "__proto__", undefined, null, ["run"]])
          act("a1", op);
        assert.deepEqual(ran, []);
        act("0f3a", "pause"); act(42, "remove"); act("a".repeat(64), "run");
        assert.deepEqual(ran, [["pause", "0f3a"], ["remove", "42"], ["run", "a".repeat(64)]]);
        """ % (getters(source, ("operations", "kinds")), function(source, "act"), function(source, "createArgs")))

    def test_create_refuses_bad_links_and_passes_only_whole_numbers(self):
        source = code(read("Schedules"))
        run_js("""
        var ran = [], sending = false;
        const edit = {run(args) { ran.push(args); return true; }};
        %s
        %s
        %s
        const at = {at: "2999-01-01T06:00"};
        for (const link of ["", "   ", "example.org/x", "ftp://example.org/x", "--at=now", "javascript:alert(1)",
                            "https://example.org/a b", "https://example.org/a\\nhttps://example.org/b", "https://",
                            null, undefined, 5, {}])
          for (const kind of kinds) assert.equal(create(kind, link, {}, at), false, String(link));
        for (const kind of ["", "timer", "tick", "run", "remove", "list", "Schedule", "__proto__", "constructor", null])
          assert.equal(create(kind, "https://example.org/x", {}, at), false, String(kind));
        // A scheduled download needs a start; blanks are none.
        for (const fields of [undefined, null, {}, {at: ""}, {at: "   "}, {at: null}])
          assert.equal(create("schedule", "https://example.org/x", {}, fields), false);
        assert.deepEqual([ran, sending], [[], false]);

        // Surrounding blanks go, and the options travel as one JSON argument.
        assert.equal(create("schedule", "  https://example.org/x  ", {mode: "audio", filename: "--exec x"}, at), true);
        assert.deepEqual(ran.pop(), ["schedule", "https://example.org/x", "--options",
                                     '{"mode":"audio","filename":"--exec x"}', "--at=2999-01-01T06:00"]);
        assert.equal(sending, false);
        assert.deepEqual(createArgs("record", "https://example.org/x", null, null).slice(2), ["--options", "{}"]);

        // Numbers: only plain whole ones reach the command line, each bound to its flag.
        const record = fields => createArgs("record", "https://e.org/x", {}, fields).slice(4);
        assert.deepEqual(record({duration: 7200, reconnect: 3}), ["--duration", "7200", "--reconnect", "3"]);
        assert.deepEqual(record({duration: "0600", reconnect: "010"}), ["--duration", "600", "--reconnect", "10"]);
        for (const bad of [0, -5, 1.5, "1e3", "0x10", " 60", "60s", "--help", NaN, Infinity, null, undefined, "", true,
                           "9999999999", [], {}])
          assert.deepEqual(record({duration: bad, reconnect: bad}), [], String(bad));
        // The recording fields never leak into the other kinds.
        assert.deepEqual(createArgs("schedule", "https://e.org/x", {}, {at: "x", duration: 60, reconnect: 3, minutes: 5, limit: 1}).slice(4),
                         ["--at=x"]);
        const subscribe = fields => createArgs("subscribe", "https://e.org/x", {}, fields).slice(4);
        assert.deepEqual(subscribe({}), ["--minutes", "360", "--limit", "10"]);
        assert.deepEqual(subscribe({minutes: "--help", limit: -1}), ["--minutes", "360", "--limit", "10"]);
        assert.deepEqual(subscribe({minutes: 5, limit: 1000, duration: 60}), ["--minutes", "5", "--limit", "1000"]);
        // A value that could start with a dash is glued to its flag.
        assert.deepEqual(subscribe({at: " -1 ", network: " --all "}).slice(0, 1), ["--at=-1"]);
        assert.deepEqual(subscribe({network: " --all "}).slice(-1), ["--network=--all"]);
        assert.ok(!subscribe({network: "   "}).some(arg => arg.startsWith("--network")));
        """ % (getters(source, ("operations", "kinds")), function(source, "createArgs"), function(source, "create")))


if __name__ == "__main__":
    unittest.main()
