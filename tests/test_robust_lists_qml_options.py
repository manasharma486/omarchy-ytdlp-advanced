"""Edge cases of the Options page and the schedule card.

Like test_robust_lists_qml.py: the QML's own JavaScript runs in Node around stand-ins, the backend
rules are called directly, and the rest reads sources and catalogs as text.
"""
import json
import re
import tempfile
import unittest

import download
from test_robust_lists_qml import LANGUAGES, NODE, binding, block, blocks, code, function, getters, read, run_js


def advanced_script():
    """Advanced.qml's logic as a Node script around two stand-in header fields."""
    source = code(read("Advanced")).replace("strings.t(", "catalog.t(")
    derived = ("captionsOnly", "groupNames", "groups", "groupOf", "fallbacks", "changedTotal", "needle", "anyMatch",
               "channel", "headerNames", "draftPending", "headerIssue", "validationError", "transferSummary",
               "mediaSummary", "captionsSummary", "playlistsSummary", "clipsSummary", "accessSummary",
               "networkSummary", "filtersSummary", "filesSummary")
    names = ("isSet", "changedIn", "hit", "titleHit", "shows", "matched", "trOption", "choice", "clearHeaderDraft",
             "addHeader", "removeHeader", "sum", "join", "named")
    filters = code(read("Filters"))
    return """
    const advanced = globalThis;
    var options = {}, query = "", changes = [];
    const field = () => ({text: "", clear() { this.text = ""; }});
    const headerName = field(), headerValue = field();
    // The panel's side of changed(): `undefined` removes the key.
    function changed(key, value) {
      changes.push([key, value]);
      const next = Object.assign({}, options);
      if (value === undefined) delete next[key]; else next[key] = value;
      options = next;
    }
    %s
    %s
    const summaries = () => [transferSummary, mediaSummary, captionsSummary, playlistsSummary, clipsSummary,
                             accessSummary, networkSummary, filtersSummary, filesSummary];
    // One Filters.qml instance, fed the way Advanced.qml feeds it.
    const rows = group => (function() {
      const root = {get needle() { return advanced.needle; }, get showAll() { return !!advanced.needle && titleHit(group); }};
      const needle = () => root.needle;
      %s
      return {keys: (%s)[group], shows};
    })();
    """ % (getters(source, derived), "".join(function(source, name) for name in names),
           "".join(function(filters, name) for name in ("label", "hit", "shows"))
           .replace("needle", "root.needle").replace("showAll", "root.showAll"),
           binding(filters, "keys"))


def card_script():
    """ScheduleCard.qml's fields and checks as a Node script; `created` holds what reached the controller."""
    source = code(read("ScheduleCard"))
    derived = ("busy", "startsNow", "durationFixed", "time", "startDate", "at", "problem", "canSubmit", "summary")
    names = ("pad", "stamp", "parseTime", "parseDate", "minutes", "dayOptions", "resetStart", "reset", "submit")
    return """
    const card = globalThis;
    var kind = "schedule", link = "https://example.org/x", options = {}, ready = true;
    var waiting = false, error = "", day = "0", duration = "", reconnect = "3", interval = "360", networkShown = false;
    var clock = new Date();
    const locale = "en";
    const entry = () => ({text: ""});
    const timeField = entry(), dateField = entry(), durationField = entry(), intervalField = entry(),
          limitField = entry(), networkField = entry();
    var created = [], accept = true;
    const controller = {create(...args) { created.push(args); return accept; }};
    %s
    %s
    reset();
    """ % (getters(source, derived), "".join(function(source, name) for name in names))


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class OptionsSearch(unittest.TestCase):
    def test_every_option_is_found_by_its_label_and_its_key_in_every_language(self):
        for language in LANGUAGES:
            with self.subTest(language=language):
                run_js(advanced_script() + """
                const all = groupNames.flatMap(name => groups[name]);
                assert.equal(new Set(all).size, all.length);
                for (const key of all) {
                  const label = strings["advanced." + key];
                  assert.ok(label && label.trim(), key);
                  // Typed as shown, shouted, with blanks around it, as the key and as the key in words.
                  // (German ß has no capital that folds back, so that label is not shouted.)
                  const shouted = label.toUpperCase().toLowerCase() === label.toLowerCase() ? label.toUpperCase() : label;
                  for (const typed of [label, shouted, "  " + label + " ", key, key.replace(/_/g, " ")]) {
                    query = typed;
                    assert.ok(shows(key), typed);
                    assert.ok(matched(groupOf[key]), typed);
                    assert.equal(anyMatch, true);
                  }
                }
                // The two groups drawn by Filters.qml hide and show the same rows as the group header expects.
                for (const group of ["filters", "files"]) {
                  const drawn = rows(group);
                  assert.deepEqual(drawn.keys, groups[group]);
                  for (const typed of ["", ...all, ...all.map(key => strings["advanced." + key]), strings["advanced." + group],
                                       "zzz-nothing"]) {
                    query = typed;
                    for (const key of drawn.keys) assert.equal(drawn.shows(key), shows(key), typed + " / " + key);
                    // A group that stays on screen has at least one row to show.
                    if (matched(group)) assert.ok(drawn.keys.some(key => drawn.shows(key)), typed);
                  }
                }
                """, language)

    def test_search_text_is_literal_and_blank_text_is_no_search(self):
        run_js(advanced_script() + """
        const all = groupNames.flatMap(name => groups[name]);
        for (const blank of ["", " ", "\\t  "]) {
          query = blank;
          assert.equal(needle, "");
          assert.ok(all.every(shows) && groupNames.every(matched));
        }
        // Characters that mean something in a pattern are just characters here.
        for (const typed of [".*", "(?:", "[a-z]+", "\\\\", "^", "$", "a|b", "?", "%1", "<b>", "__proto__", "constructor",
                             "x".repeat(64)]) {
          query = typed;
          assert.equal(anyMatch, false, typed);
          assert.ok(!all.some(shows), typed);
        }
        // What is shown for "no match" repeats the query as plain text, trimmed.
        query = "  <b>%1</b>  ";
        assert.equal(catalog.t("sheet.noMatch").arg(query.trim()), "No option matches “<b>%1</b>”.");
        // A row match shows that row and not its neighbours; a title match shows the whole group.
        query = "proxy";
        assert.deepEqual(all.filter(shows), ["proxy"]);
        assert.deepEqual(groupNames.filter(matched), ["network"]);
        query = strings["advanced.network"];
        assert.deepEqual(groupNames.filter(matched).includes("network"), true);
        assert.ok(groups.network.every(shows));
        // An option key is searched in words too: "max filesize" finds max_filesize.
        query = "MAX FILESIZE";
        assert.deepEqual(all.filter(shows), ["max_filesize"]);
        """)

    def test_groups_reopen_as_the_user_left_them(self):
        source = code(read("Advanced"))
        run_js("""
        var needle = "", remembered = null;
        const groupNames = ["transfer", "media", "network"];
        const sections = {transfer: {expanded: true}, media: {expanded: false}, network: {expanded: false}};
        const hits = {pro: ["network"], zzz: [], p: ["transfer", "network"]};
        function matched(name) { return !needle || hits[needle].includes(name); }
        function onNeedleChanged() %s
        const type = text => { needle = text; onNeedleChanged(); };
        const state = () => groupNames.map(name => sections[name].expanded);
        type("p"); type("pro");
        assert.deepEqual(state(), [false, false, true]);
        // The user opens another group while searching; that does not become the remembered layout.
        sections.media.expanded = true;
        type("zzz");
        assert.deepEqual(state(), [false, false, false]);
        type("");
        assert.deepEqual(state(), [true, false, false]);
        assert.equal(remembered, null);
        // Clearing an empty search changes nothing.
        sections.network.expanded = true;
        type("");
        assert.deepEqual(state(), [true, false, true]);
        """ % block(source, "onNeedleChanged:"))
        sheet = code(read("OptionsSheet"))
        # Leaving the page or pressing Esc ends the search, so the page never reopens filtered.
        self.assertIn("search.clear()", block(sheet, "onVisibleChanged:"))
        dismiss = block(sheet, "function dismiss()")
        self.assertLess(dismiss.index("naming"), dismiss.index("search.clear()"))
        self.assertIn("return false", dismiss)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class ChangedCounts(unittest.TestCase):
    def test_resting_values_are_not_counted_as_changes(self):
        run_js(advanced_script() + """
        options = {};
        assert.equal(changedTotal, 0);
        // What Reset, an untouched dropdown or a cleared field leave behind.
        options = {speed: "auto", engine: "system", completion: "none", sponsorblock: "off", sub_source: "both",
                   sub_format: "srt", organize: "none", overwrite: "default", playlist: false, rate: "", proxy: null,
                   headers: {}, filename: undefined, write_subs: false};
        assert.equal(changedTotal, 0);
        assert.ok(groupNames.every(name => changedIn(name) === 0));
        options = {speed: "turbo", headers: {"X-A": "1"}, write_subs: true, title_contains: "x", live: true,
                   mode: "audio", quality: "720"};
        // Mode and quality belong to the composer, not to a group.
        assert.deepEqual(groupNames.map(changedIn), [1, 0, 1, 0, 0, 0, 1, 1, 1]);
        assert.equal(changedTotal, 5);
        // A stored value of the wrong shape must not break the page.
        for (const headers of [null, undefined, "", 0, [], "abc", 7, true]) {
          options = {headers};
          assert.doesNotThrow(() => [changedTotal, headerNames, networkSummary, ...summaries()]);
        }
        """)

    def test_summaries_never_show_a_raw_key_or_an_empty_value(self):
        source = code(read("Advanced"))
        # Every value a dropdown of the page can store.
        stored = {}
        for body in blocks(source, r"(?m)^\s+Choice \{"):
            key = re.search(r'key: "(\w+)"', body).group(1)
            listed = body[body.index("choices:"):]
            stored[key] = sorted(set(re.findall(r'choice\("([\w-]*)"', listed) + re.findall(r'value: "(\w+)"', listed)
                                     + re.findall(r'(?<![(\w])"([\w-]+)"(?=[,\]])', listed)) - {""})
        self.assertLessEqual({"speed", "engine", "codec", "container", "sub_source", "organize", "overwrite", "browser",
                              "completion", "sponsorblock", "dynamic_range", "sub_format", "audio_bitrate"}, set(stored))
        for language in LANGUAGES:
            with self.subTest(language=language):
                run_js(advanced_script() + """
                const stored = %s;
                const check = label => {
                  for (const text of summaries()) {
                    assert.equal(typeof text, "string");
                    assert.ok(text.trim(), label);
                    assert.doesNotMatch(text, /undefined|null|NaN|\\[object|advanced\\.|sheet\\.|%%\\d/, label + ": " + text);
                    // A header line has room for three facts.
                    assert.ok(text.split(" · ").length <= 3, text);
                  }
                };
                check("defaults");
                for (const [key, values] of Object.entries(stored))
                  for (const value of values)
                    for (const mode of ["video", "audio", "subtitles", "transcript", "video-only", undefined]) {
                      options = {mode, [key]: value};
                      check(key + "=" + value + " " + mode);
                    }
                // Everything at once, and values of an unexpected type from an old preset.
                options = {mode: "video", quality: "1080", speed: "turbo", auto_recover: true, engine: "nightly", rate: "2M",
                           codec: "av1", container: "mkv", dynamic_range: "hdr", sponsorblock: "remove", write_subs: true,
                           embed_subs: true, languages: "en,de", playlist: true, organize: "playlist", overwrite: "replace",
                           archive: true, section: "*1:00-2:00", browser: "firefox", profile: "Work", proxy: "socks5://h:1",
                           headers: {A: "1", B: "2"}, title_contains: "x", max_downloads: "3", filename: "%%(id)s", live: true};
                check("everything");
                options = {mode: "audio", audio_format: 7, quality: {}, codec: 1, container: [], dynamic_range: 2,
                           languages: 5, section: 9, duration: "90", rate: 3, browser: 4, profile: 6, organize: "date"};
                check("odd types");
                options = {duration: 90};
                assert.equal(clipsSummary, catalog.t("sheet.sumSeconds").arg("90"));
                """ % json.dumps(stored), language)

    def test_codec_and_container_choices_only_offer_pairs_the_backend_builds(self):
        source = code(read("Advanced"))
        choices = {}
        for key in ("codec", "container"):
            body = [found for found in blocks(source, r"(?m)^\s+Choice \{") if f'key: "{key}"' in found][0]
            listed = body[body.index("choices: ") + 9:]
            choices[key] = listed[:listed.rindex("}")].strip()
        out = run_js(advanced_script() + """
        const offered = (key, others) => { options = others; return (%s).map(entry => typeof entry === "string" ? entry : entry.value); };
        const containers = offered("container", {}), pairs = [];
        const codecsOf = container => { options = {container}; return (%s).map(entry => typeof entry === "string" ? entry : entry.value); };
        for (const container of containers)
          for (const codec of codecsOf(container)) {
            // The pair must be reachable from either dropdown, or one of them shows a value it does not list.
            assert.ok(offered("container", {codec}).includes(container), container + "/" + codec);
            pairs.push([container, codec]);
          }
        assert.ok(pairs.length >= 12);
        // What the page refuses to offer together.
        assert.ok(!codecsOf("webm").includes("h264") && !codecsOf("mov").includes("vp9"));
        console.log(JSON.stringify(pairs));
        """ % (choices["container"], choices["codec"]))
        for container, codec in json.loads(out):
            with self.subTest(container=container, codec=codec):
                picked = {key: value for key, value in (("container", container), ("codec", codec)) if value}
                with tempfile.TemporaryDirectory() as folder:
                    args = download.build_args("https://example.org/watch?v=1", {"mode": "video", "dest": folder, **picked})
                self.assertIn("https://example.org/watch?v=1", args)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class HeaderDraft(unittest.TestCase):
    ACCEPTED = (("Accept-Language", "en-GB,en;q=0.8"), ("X-Requested-With", "XMLHttpRequest"), ("x", "1"),
                ("DNT", "1"), ("Origin", "https://example.org"), ("A" + "b" * 62, "v"), ("toString", "1"),
                ("valueOf", "x"), ("hasOwnProperty", "y"), ("X-Forwarded-For", "203.0.113.4"))

    def test_draft_rules(self):
        run_js(advanced_script() + """
        const issue = (name, value, headers) => {
          options = {headers: headers || {}};
          headerName.text = name; headerValue.text = value;
          return headerIssue;
        };
        const bad = strings["advanced.badHeader"], restricted = strings["advanced.restrictedHeader"];
        assert.equal(issue("", ""), "");
        assert.equal(validationError, "");
        // Half a pair is not a header yet, and it blocks a download until it is finished or cleared.
        for (const [name, value] of [["X-A", ""], ["", "1"], ["X-A", "   "], ["  ", "1"]]) {
          assert.equal(issue(name, value), strings["advanced.headerPair"]);
          assert.notEqual(validationError, "");
        }
        for (const name of ["1x", "-x", "x_y", "x y", "x:y", "X-É", "x\\ty", "__proto__", "x.y", "a".repeat(64), "x/y", "(x)"])
          assert.equal(issue(name, "1"), bad, name);
        for (const name of ["Host", "COOKIE", "authorization", "Proxy-Authorization", "content-length", "Transfer-Encoding",
                            "Connection", "constructor", "Prototype", "X-Api-Key", "x-auth-token", "Token", "X-Secret",
                            "X-CSRF-Token", "Set-Cookie", "X-Password-Hint", "ApiKey", "X-Access-Token"])
          assert.equal(issue(name, "1"), restricted, name);
        // Words that merely contain such a part are fine.
        for (const name of ["X-Author", "X-Tokenizer", "Secretary", "X-Cookies-Policy"]) assert.equal(issue(name, "1"), "", name);
        // A credential in the value, or a control character.
        for (const value of ["Bearer abc", "basic dXNlcjpwYXNz", "BEARER\\tabc", "a\\u0000b", "a\\u007fb", "a\\u001bb"])
          assert.equal(issue("X-A", value), restricted, JSON.stringify(value));
        assert.equal(issue("X-A", "bearerless"), "");
        // The same name in another case is the same header.
        assert.equal(issue("x-a", "2", {"X-A": "1"}), strings["advanced.duplicateHeader"]);
        // Twelve is the limit, whatever is typed.
        const full = Object.fromEntries(Array.from({length: 12}, (unused, at) => ["H" + String.fromCharCode(97 + at), "1"]));
        assert.equal(issue("X-New", "1", full), strings["advanced.headersFull"]);
        assert.equal(issue("X-New", "1", Object.fromEntries(Object.entries(full).slice(1))), "");
        """)

    def test_adding_and_removing(self):
        run_js(advanced_script() + """
        options = {headers: {"X-A": "1"}};
        // Nothing typed, or something refused: the button does nothing.
        addHeader();
        headerName.text = "Cookie"; headerValue.text = "a=b";
        addHeader();
        headerName.text = "x-a"; headerValue.text = "2";
        addHeader();
        assert.deepEqual([changes, options], [[], {headers: {"X-A": "1"}}]);
        assert.equal(headerName.text, "x-a");
        // Accepted: stored trimmed, the fields empty again, the earlier headers kept.
        headerName.text = "  Accept-Language "; headerValue.text = "  de  ";
        const before = options.headers;
        addHeader();
        assert.deepEqual(options.headers, {"X-A": "1", "Accept-Language": "de"});
        assert.deepEqual(before, {"X-A": "1"});            // the stored map is replaced, not edited in place
        assert.deepEqual([headerName.text, headerValue.text, validationError], ["", "", ""]);
        // A double click adds once.
        addHeader();
        assert.equal(changes.length, 1);
        // Names that exist on every object are still only the user's own headers.
        headerName.text = "toString"; headerValue.text = "1";
        assert.equal(headerIssue, "");
        addHeader();
        assert.deepEqual(headerNames, ["X-A", "Accept-Language", "toString"]);
        removeHeader("toString"); removeHeader("X-A");
        assert.deepEqual(options.headers, {"Accept-Language": "de"});
        // Removing something that is not there changes nothing that is.
        removeHeader("Missing");
        assert.deepEqual(options.headers, {"Accept-Language": "de"});
        // The last one takes the key with it, so the group stops counting a change.
        removeHeader("Accept-Language");
        assert.equal("headers" in options, false);
        assert.equal(changedIn("network"), 0);
        """)

    def test_what_the_sheet_accepts_the_downloader_accepts(self):
        names = json.loads(run_js(advanced_script() + """
        const taken = [];
        for (const [name, value] of %s) {
          options = {headers: {}};
          headerName.text = name; headerValue.text = value;
          assert.equal(headerIssue, "", name);
          addHeader();
          taken.push(options.headers);
        }
        console.log(JSON.stringify(taken));
        """ % json.dumps(self.ACCEPTED)))
        self.assertEqual(len(names), len(self.ACCEPTED))
        for headers in names:
            with self.subTest(headers=headers), tempfile.TemporaryDirectory() as folder:
                args = download.build_args("https://example.org/watch?v=1", {"dest": folder, "headers": headers})
                (name, value), = headers.items()
                self.assertEqual(args[args.index("--add-headers") + 1], f"{name}:{value}")
        # The other way round: what the downloader refuses outright, the sheet never lets through.
        for name in ("Host", "Cookie", "Authorization", "Proxy-Authorization", "Content-Length", "Transfer-Encoding",
                     "Connection", "x y", "1x", ""):
            with self.subTest(refused=name), tempfile.TemporaryDirectory() as folder:
                with self.assertRaises(ValueError):
                    download.build_args("https://example.org/watch?v=1", {"dest": folder, "headers": {name: "1"}})
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                download.build_args("https://example.org/watch?v=1",
                                    {"dest": folder, "headers": {f"H{at}": "1" for at in range(13)}})


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class ScheduleCardFields(unittest.TestCase):
    def test_times_and_dates_as_typed(self):
        run_js(card_script() + """
        for (const [typed, expected] of [["6", [6, 0]], ["06:00", [6, 0]], ["6.30", [6, 30]], ["0630", [6, 30]], ["630", [6, 30]],
                                     [" 23:59 ", [23, 59]], ["0", [0, 0]], ["00:00", [0, 0]], ["1234", [12, 34]]])
          assert.deepEqual(parseTime(typed), expected, typed);
        for (const typed of ["", " ", "24", "24:00", "23:60", "7:5", "12:345", "-1", "1e1", "6pm", "06:00:00", "6 30",
                             "٠٦:٠٠", "６:００", "0x10", "12:", ":30", null, undefined])
          assert.equal(parseTime(typed), null, String(typed));
        const read = text => { const date = parseDate(text); return date && stamp(date).slice(0, 10); };
        assert.equal(read("2028-02-29"), "2028-02-29");
        assert.equal(read(" 2026-7-4 "), "2026-07-04");
        for (const typed of ["2027-02-29", "2026-02-30", "2026-13-01", "2026-00-10", "2026-04-31", "2026-01-00", "26-01-01",
                             "2026/01/01", "01-02-2026", "2026-01-01T06:00", "0000-01-01", "0099-12-31", "", "tomorrow", null])
          assert.equal(read(typed), null, String(typed));
        // Counts: digits only, inside the range, else nothing.
        assert.equal(minutes("5", 5, 525600), 5);
        assert.equal(minutes(" 0010 ", 1, 1000), 10);
        assert.equal(minutes("525600", 5, 525600), 525600);
        for (const typed of ["4", "525601", "1000000", "", "-5", "5.5", "1e2", "0x20", "5m", null, undefined])
          assert.equal(minutes(typed, 5, 525600), 0, String(typed));
        """)

    def test_a_start_in_the_past_or_unreadable_sends_nothing(self):
        run_js(card_script() + """
        NOW = new RealDate(2026, 5, 15, 12, 0, 30).getTime();
        clock = new Date();
        const attempt = (chosen, time, date) => {
          day = chosen; timeField.text = time; if (date !== undefined) dateField.text = date;
          created = [];
          submit();
          waiting = false;
          return created.length ? created[0][3].at : null;
        };
        assert.equal(attempt("0", "12:01"), "2026-06-15T12:01");
        // This very minute has already begun: it is the past.
        assert.equal(attempt("0", "12:00"), null);
        assert.equal(problem, strings["schedule.past"]);
        assert.equal(attempt("0", "11:59"), null);
        assert.equal(attempt("1", "00:00"), "2026-06-16T00:00");
        assert.equal(attempt("0", "25:00"), null);
        assert.equal(problem, strings["schedule.badTime"]);
        assert.equal(attempt("date", "06:00", "2026-06-14"), null);
        assert.equal(attempt("date", "06:00", "2026-02-30"), null);
        assert.ok(problem.includes("2026-06-15"));      // the example date is today's
        assert.equal(attempt("date", "06:00", "2027-01-01"), "2027-01-01T06:00");
        // The card was filled in a while ago: the clock is read again when it is sent.
        day = "0"; timeField.text = "12:05";
        assert.equal(canSubmit, true);
        NOW += 10 * 60000;
        created = [];
        submit();
        assert.deepEqual([created, waiting], [[], false]);
        // A scheduled download has no "now", so without a link or a start nothing leaves.
        link = "";
        assert.equal(attempt("1", "08:00"), null);
        assert.equal(problem, strings["schedule.needLink"]);
        """)

    def test_days_roll_over_months_and_the_clock_change(self):
        run_js(card_script() + """
        NOW = new RealDate(2026, 0, 31, 23, 30).getTime();
        reset();
        // The next full hour is tomorrow, which is next month.
        assert.deepEqual([day, timeField.text, at], ["1", "00:00", "2026-02-01T00:00"]);
        assert.equal(dateField.text, "2026-02-01");
        day = "6";
        assert.equal(at, "2026-02-06T00:00");
        assert.equal(dayOptions().length, 8);
        assert.equal(dayOptions().some(option => option.value === "now"), false);
        // 02:30 does not exist on 29 March 2026 here: what is sent is the time the summary names.
        NOW = new RealDate(2026, 2, 28, 12, 0).getTime();
        reset();
        day = "1"; timeField.text = "02:30";
        assert.equal(at, "2026-03-29T03:30");
        assert.ok(summary.includes("03:30"));
        assert.equal(problem, "");
        // New Year's Eve.
        NOW = new RealDate(2026, 11, 31, 23, 59).getTime();
        reset();
        assert.equal(at, "2027-01-01T00:00");
        """)

    def test_only_the_fields_of_the_kind_are_sent_and_one_request_at_a_time(self):
        run_js(card_script() + """
        NOW = new RealDate(2026, 5, 15, 12, 0).getTime();
        const send = () => { created = []; submit(); const sent = created[0]; waiting = false; return sent && sent[3]; };
        kind = "record"; reset();
        day = "now";
        assert.deepEqual(send(), {reconnect: 3});
        duration = "3600"; reconnect = "0";
        assert.deepEqual(send(), {duration: 3600, reconnect: 0});
        duration = "custom"; durationField.text = "90";
        assert.deepEqual(send(), {duration: 5400, reconnect: 0});
        for (const typed of ["", "0", "525601", "abc", "1.5"]) {
          durationField.text = typed;
          assert.equal(send(), undefined, typed);
          assert.ok(problem.includes("525600"));
        }
        // Options already fix the length: the card's own choice is not sent, typed or not.
        durationField.text = "abc";
        for (const fixed of [{duration: 60}, {section: "*0:10-0:20"}, {live_from_start: true}]) {
          options = fixed;
          assert.deepEqual(send(), {reconnect: 0}, JSON.stringify(fixed));
        }
        options = {};
        // A network name only travels while its field is open.
        duration = ""; networkField.text = "  Home WiFi  ";
        assert.deepEqual(send(), {reconnect: 0});
        networkShown = true;
        assert.deepEqual(send(), {reconnect: 0, network: "Home WiFi"});

        kind = "subscribe"; reset();
        assert.equal(day, "now");
        assert.deepEqual(send(), {minutes: 360, limit: 10});
        interval = "custom";
        for (const [typed, ok] of [["4", false], ["5", true], ["525600", true], ["525601", false], ["", false]]) {
          intervalField.text = typed;
          assert.equal(!!send(), ok, typed);
        }
        intervalField.text = "45";
        for (const [typed, ok] of [["0", false], ["1", true], ["1000", true], ["1001", false], ["ten", false]]) {
          limitField.text = typed;
          assert.equal(!!send(), ok, typed);
        }
        limitField.text = "7";
        assert.deepEqual(send(), {minutes: 45, limit: 7});

        // Enter pressed twice, or the button double-clicked: one rule.
        created = [];
        submit(); submit(); submit();
        assert.equal(created.length, 1);
        assert.equal(waiting, true);
        // The controller did not take it (too many requests): the card is usable again at once.
        waiting = false; accept = false; created = [];
        submit();
        assert.deepEqual([created.length, waiting, canSubmit], [1, false, true]);
        // Not ready (site settings still loading): nothing leaves.
        accept = true; ready = false; created = [];
        submit();
        assert.deepEqual(created, []);
        """)


if __name__ == "__main__":
    unittest.main()
