"""Edge cases of the download list: confirmations, row actions per state, counts and bounds.

The logic of DownloadsView.qml, JobRow.qml and Schedules.qml is lifted out of the QML and run in
Node around stand-ins for the kit, so these tests exercise what the user can actually trigger.
The rest reads the QML and the catalogs as text and runs on CI without an Omarchy session.
"""
import importlib.util
import json
from pathlib import Path
import os
import re
import shutil
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
WIDGET = ROOT / "omarchy"
I18N = WIDGET / "i18n"
NODE = shutil.which("node")
LANGUAGES = ("en", "de", "es-MX", "fr", "hi", "pt-BR")
# The back half of the panel: lists, schedules, options, settings, Studio and what they share.
AREA = ("DownloadsView", "JobRow", "Schedules", "ScheduleCard", "OptionsSheet", "Advanced", "Filters",
        "SettingsView", "Preferences", "Health", "Studio", "Chip", "IconAction", "Card", "Section",
        "PopMenu", "FolderField", "Badge", "EmptyState", "Action", "Segmented", "SubHeader")


def read(name):
    return (WIDGET / f"{name}.qml").read_text()


def code(source):
    """The source without its // comments."""
    return re.sub(r"(?m)^\s*//.*$|(?<=[\s;{])//[^\n\"]*$", "", source)


def block(source, start):
    """The braced block that follows `start`."""
    begin = source.index("{", source.index(start))
    depth = 0
    for at in range(begin, len(source)):
        depth += {"{": 1, "}": -1}.get(source[at], 0)
        if not depth:
            return source[begin:at + 1]
    raise AssertionError(f"unbalanced block after {start}")


def blocks(source, pattern):
    """Every braced block that follows a match of the regular expression `pattern`."""
    found = []
    for match in re.finditer(pattern, source):
        found.append(block(source[match.start():], "{"))
    return found


def around(source, marker):
    """The braced block that holds `marker` (an `id:` line, say)."""
    depth, at = 0, source.index(marker)
    while at >= 0:
        depth += {"}": 1, "{": -1}.get(source[at], 0)
        if depth < 0:
            return block(source[at:], "{")
        at -= 1
    raise AssertionError(f"{marker} is not inside a block")


def binding(source, name, indent="  "):
    """A property's binding as a JavaScript expression (a `{ }` binding becomes a called function)."""
    match = re.search(rf"^{indent}(?:readonly )?property \w+ {name}: ", source, re.M)
    if not match:
        raise AssertionError(f"no property {name}")
    rest = source[match.end():]
    if rest.startswith("{"):
        return "(function() " + block(rest, "{") + ")()"
    lines = rest.split("\n")
    kept = [lines[0]]
    for line in lines[1:]:
        own = line.startswith(indent) and not line.startswith(indent + " ")
        if not line.strip() or (own and line.strip()[0] not in ")}]"):
            break
        kept.append(line)
        if own:
            break
    return "(" + "\n".join(kept) + ")"


def function(source, name, indent="  "):
    match = re.search(rf"^{indent}function {name}\(([^)]*)\)", source, re.M)
    if not match:
        raise AssertionError(f"no function {name}")
    return "function %s(%s) %s\n" % (name, match.group(1), block(source[match.start():], "{"))


def getters(source, names, indent="  "):
    return "".join('Object.defineProperty(globalThis, "%s", {configurable: true, get() { return %s }});\n'
                   % (name, binding(source, name, indent)) for name in names)


def catalog(language="en"):
    return json.loads((I18N / f"{language}.json").read_text())


def forms(value):
    """Every text a catalog entry can produce: the string itself, or each of its plural forms."""
    return list(value.values()) if isinstance(value, dict) else [value]


def commands():
    """Sub-commands of main.py, read from its real parser."""
    spec = importlib.util.spec_from_file_location("madn_main_parser_lists", ROOT / "main.py")
    module = importlib.util.module_from_spec(spec)
    path = list(sys.path)
    sys.path.insert(0, str(ROOT))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = path
    seen = {}
    original = module.Parser.add_subparsers

    def capture(self, *args, **kwargs):
        action = original(self, *args, **kwargs)
        seen["choices"] = action.choices
        return action

    module.Parser.add_subparsers = capture
    argv = sys.argv
    sys.argv = ["main.py", "stats"]
    try:
        module.parse_args()
    finally:
        sys.argv = argv
        module.Parser.add_subparsers = original
    return seen["choices"]


# Stand-ins for Qt and the kit. The clock is fixed and the zone has a daylight-saving change, so
# "today" and "yesterday" are decided the same way on every machine.
PRELUDE = r"""
const assert = require("node:assert/strict");
// Qt's String.arg(): fills the lowest-numbered placeholder.
String.prototype.arg = function(value) {
  const found = [...this.matchAll(/%(\d+)/g)].map(match => Number(match[1]));
  return found.length ? this.replaceAll("%" + Math.min(...found), String(value)) : String(this);
};
const RealDate = Date;
var NOW = new RealDate(2026, 5, 15, 12, 0).getTime();
const two = number => String(number).padStart(2, "0");
globalThis.Date = class extends RealDate {
  constructor(...args) { if (args.length) super(...args); else super(NOW); }
  static now() { return NOW; }
  toLocaleTimeString() { return two(this.getHours()) + ":" + two(this.getMinutes()); }
  toLocaleDateString() { return this.getFullYear() + "-" + two(this.getMonth() + 1) + "-" + two(this.getDate()); }
  toLocaleString() { return this.toLocaleDateString() + " " + this.toLocaleTimeString(); }
};
const Qt = {locale: () => "en", alpha: color => color, MoveAction: 2};
const Locale = {ShortFormat: 1, LongFormat: 0};
const Commons = {I18n: {formatLocale: "en", rightToLeft: false,
                        formatNumber: (value, decimals) => Number(value).toFixed(decimals || 0)}};
const strings = STRINGS;
const LANGUAGE = "LANG";
// CLDR categories of the six shipped languages, as the shell's Plural.js has them.
function category(count) {
  const n = Math.abs(Math.trunc(Number(count) || 0));
  if (LANGUAGE === "fr" || LANGUAGE === "pt-BR" || LANGUAGE === "hi") return n <= 1 ? "one" : "other";
  return n === 1 ? "one" : "other";
}
// Commons.Translations: a key that is missing comes back as the key, which the tests treat as an error.
var catalog = {
  t(key) {
    if (!(key in strings)) throw new Error("no catalog key " + key);
    return typeof strings[key] === "object" ? strings[key].other : strings[key];
  },
  tn(key, count) {
    if (!(key in strings)) throw new Error("no catalog key " + key);
    const entry = strings[key];
    return typeof entry === "object" ? entry[category(count)] || entry.other : entry;
  },
};
"""


def run_js(script, language="en"):
    """Run QML JavaScript lifted out of a component, in sloppy mode so bare names are globals."""
    prelude = PRELUDE.replace("STRINGS", json.dumps(catalog(language))).replace('"LANG"', json.dumps(language))
    done = subprocess.run([NODE, "-e", prelude + script], capture_output=True, text=True, timeout=20,
                          env={**os.environ, "TZ": "Europe/Berlin"})
    if done.returncode:
        raise AssertionError(done.stderr[-3000:])
    return done.stdout


def row_script():
    """JobRow.qml as a Node script: its bindings and functions, and every button with its condition."""
    row = code(read("JobRow"))
    derived = ("jobId", "status", "queued", "running", "paused", "finished", "completed", "failed", "hasOutput",
               "movable", "access", "accessProblem", "fileKind", "browsers", "menuOptions", "meta")
    functions = "".join(function(row, name) for name in ("choose", "retryWith", "modeLabel", "statusLabel",
                                                         "when", "size"))
    buttons = []
    for body in blocks(row, r"(?<![A-Za-z])(?:IconAction|Action) \{"):
        visible = re.search(r"^\s+visible: ([^\n]+)$", body, re.M)
        clicked = re.search(r"^\s+onClicked: ", body, re.M)
        if not visible or not clicked:
            raise AssertionError("a row button without a condition or a handler: " + body[:80])
        rest = body[clicked.end():]
        handler = block(rest, "{") if rest.startswith("{") else "{ " + rest.split("\n", 1)[0] + " }"
        buttons.append("{shown: () => !!(%s), destructive: %s, click() %s}" % (
            visible.group(1), "true" if re.search(r"^\s+destructive: true$", body, re.M) else "false", handler))
    bar = re.search(r"width: parent\.width \* ([^\n]+)", row).group(1)
    return """
    const row = globalThis;
    var job = {}, queueIndex = -1, browser = "", expanded = false;
    var sent = [], studio = [], edits = [];
    function action(args) { sent.push(args); }
    function studioRequested(path, mode) { studio.push([path, mode]); }
    function editRequested(id) { edits.push(id); }
    const popup = () => ({opened: false, open() { this.opened = true; }, close() { this.opened = false; }});
    const menu = popup(), browserMenu = popup();
    %s
    %s
    const buttons = [%s];
    const barShare = () => %s;
    // What the user can press on this row, as the commands it sends.
    function press() {
      sent = [];
      for (const button of buttons) if (button.shown()) button.click();
      return sent.map(args => args[0]);
    }
    const values = () => menuOptions.map(option => option.value);
    """ % (getters(row, derived), functions, ",\n".join(buttons), bar)


def view_script():
    """DownloadsView.qml's own state as a Node script: counts, confirmations, the rule row and the pager."""
    view = code(read("DownloadsView"))
    derived = ("pending", "historyCount", "nothing", "timerLeft")
    cards = blocks(view[view.index("component JobItem"):], r"Confirmation \{")
    assert len(cards) == 2, cards
    shown = [re.search(r"visible: ([^\n]+)", card).group(1) for card in cards]
    texts = [card[card.index("text: ") + 6:card.index("confirmLabel:")] for card in cards]
    handlers = {name: re.search(rf"^  {name}: ([^\n]+)$", view, re.M).group(1)
                for name in ("onVisibleChanged", "onPendingChanged", "onHistoryCountChanged")}
    ask = re.search(r'visible: (pane\.confirming !== "queue")\n(?:[^\n]+\n){1,4}?\s+onClicked: ([^\n]+)', view)
    rule = block(view, "component RuleRow:")
    menu = around(rule, "id: ruleMenu")
    options = menu[menu.index("options: ") + 9:menu.index("onChosen:")]
    pager = block(view, "component Pager:")
    enabled = re.findall(r"enabled: ([^\n]+)", pager)
    clicked = re.findall(r"onClicked: ([^\n]+)", pager)
    label = pager[pager.index("text: ") + 6:]
    label = label[:label.index("\n    }")]
    assert len(enabled) == 2 and len(clicked) == 2, pager
    return """
    const pane = globalThis;
    var queue = {}, earlier = {}, rules = [], jobs = [], earlierJobs = [];
    var queueListed = true, searching = false, timerInstalled = false, visible = true, confirming = "";
    var cleared = 0, sent = [];
    function clearQueueRequested() { cleared++; }
    function action(args) { sent.push(args); }
    %s
    %s
    // A binding change runs its handler, as the engine does.
    function update(change) {
      const before = [pending, historyCount, visible];
      change();
      if (visible !== before[2]) { %s }
      if (pending !== before[0]) { %s }
      if (historyCount !== before[1]) { %s }
    }
    const cards = [
      {shown: () => %s, text: () => %s, keep() { %s }, confirm() %s},
      {shown: () => %s, text: () => %s, keep() { %s }, confirm() %s},
    ];
    // A press only reaches a control that is on screen.
    const askQueue = () => { if (pending > 0 && (%s)) { %s } };
    const askHistory = () => { if (historyCount > 0) confirming = "history"; };
    const confirm = card => { if (card.shown()) card.confirm(); };
    const keep = card => { if (card.shown()) card.keep(); };
    var rule = {};
    const ruleRow = {get rule() { return rule; }, get kindText() { return %s; }};
    const ruleMeta = () => %s;
    const ruleMenu = () => %s;
    const pager = {offset: 0, count: 0, total: 0, limit: 20, asked: [], requested(offset) { this.asked.push(offset); }};
    const previous = {enabled: () => %s, click() { if (this.enabled()) { %s } }};
    const next = {enabled: () => %s, click() { if (this.enabled()) { %s } }};
    const range = () => %s;
    """ % (getters(view, derived), "".join(function(view, name) for name in ("dismiss", "when", "span")),
           handlers["onVisibleChanged"], handlers["onPendingChanged"], handlers["onHistoryCountChanged"],
           shown[0], texts[0], re.search(r"onKept: ([^\n]+)", cards[0]).group(1), block(cards[0], "onConfirmed:"),
           shown[1], texts[1], re.search(r"onKept: ([^\n]+)", cards[1]).group(1), block(cards[1], "onConfirmed:"),
           ask.group(1), ask.group(2),
           binding(rule, "kindText", "    ").replace("rule.kind", "ruleRow.rule.kind"),
           binding(rule, "meta", "    ").replace("kindText", "ruleRow.kindText").replace(" rule.", " ruleRow.rule.")
           .replace("(rule.", "(ruleRow.rule.").replace("!rule.", "!ruleRow.rule."),
           options, enabled[0], clicked[0], enabled[1], clicked[1], label)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class ClearConfirmation(unittest.TestCase):
    def test_nothing_is_cleared_without_the_confirm_button(self):
        run_js(view_script() + """
        update(() => { queue = {pending: 3, active: 1, history: 5}; });
        assert.equal(cards.filter(card => card.shown()).length, 0);
        // The confirm buttons are not on screen: pressing where they would be does nothing.
        cards.forEach(confirm);
        askQueue();
        assert.equal(confirming, "queue");
        assert.deepEqual([cards[0].shown(), cards[1].shown()], [true, false]);
        // Asking, asking again and keeping never send anything.
        askQueue(); askQueue();
        keep(cards[0]);
        assert.equal(confirming, "");
        assert.deepEqual([cleared, sent], [0, []]);
        // Esc closes the card once and then belongs to the panel again.
        askQueue();
        assert.equal(dismiss(), true);
        assert.equal(dismiss(), false);
        assert.deepEqual([cleared, sent, confirming], [0, [], ""]);
        """)

    def test_a_double_click_clears_once(self):
        run_js(view_script() + """
        update(() => { queue = {pending: 2, active: 0, history: 4}; });
        askQueue();
        confirm(cards[0]); confirm(cards[0]); confirm(cards[0]);
        assert.equal(cleared, 1);
        assert.deepEqual(sent, []);
        assert.equal(confirming, "");
        askHistory();
        confirm(cards[1]); confirm(cards[1]);
        assert.deepEqual(sent, [["clear"]]);
        assert.equal(cleared, 1);
        // A double click on the link itself only asks.
        askQueue(); askQueue();
        assert.deepEqual([cleared, sent.length, confirming], [1, 1, "queue"]);
        """)

    def test_only_the_card_on_screen_can_act(self):
        run_js(view_script() + """
        update(() => { queue = {pending: 2, active: 1, history: 4}; });
        askQueue();
        askHistory();
        // One question at a time: the second replaces the first.
        assert.deepEqual([cards[0].shown(), cards[1].shown()], [false, true]);
        confirm(cards[0]);
        assert.deepEqual([cleared, sent], [0, []]);
        confirm(cards[1]);
        assert.deepEqual([cleared, sent], [0, [["clear"]]]);
        """)

    def test_the_question_goes_away_when_its_list_empties_or_the_page_is_left(self):
        run_js(view_script() + """
        update(() => { queue = {pending: 2, active: 1, history: 4}; });
        askQueue();
        // The last downloads finish while the card shows: nothing is left to clear.
        update(() => { queue = {pending: 0, active: 0, history: 6}; });
        assert.equal(confirming, "");
        confirm(cards[0]);
        assert.equal(cleared, 0);
        // New downloads arrive later: the old question does not come back with them.
        update(() => { queue = {pending: 5, active: 1, history: 6}; });
        assert.equal(cards[0].shown(), false);
        confirm(cards[0]);
        assert.equal(cleared, 0);

        askHistory();
        update(() => { queue = {pending: 5, active: 1, history: 0}; });
        assert.equal(confirming, "");
        confirm(cards[1]);
        assert.deepEqual(sent, []);

        // Another page, or the panel closing, drops either question.
        for (const ask of [askQueue, askHistory]) {
          update(() => { queue = {pending: 5, active: 1, history: 3}; });
          ask();
          assert.notEqual(confirming, "");
          update(() => { visible = false; });
          assert.equal(confirming, "");
          update(() => { visible = true; });
          assert.equal(cards.filter(card => card.shown()).length, 0);
          cards.forEach(confirm);
        }
        assert.deepEqual([cleared, sent], [0, []]);
        """)

    def test_a_queue_that_only_shrinks_keeps_the_question_and_its_live_count(self):
        run_js(view_script() + """
        update(() => { queue = {pending: 7, active: 2, history: 0}; });
        askQueue();
        assert.match(cards[0].text(), /\\b7\\b/);
        // One download finished meanwhile: the card stays and says what would be cleared now.
        update(() => { queue = {pending: 6, active: 2, history: 1}; });
        assert.equal(confirming, "queue");
        assert.match(cards[0].text(), /\\b6\\b/);
        assert.doesNotMatch(cards[0].text(), /7|%/);
        // Without a running download the sentence does not speak of one stopping.
        const running = cards[0].text();
        update(() => { queue = {pending: 6, active: 0, history: 1}; });
        assert.notEqual(cards[0].text(), running);
        assert.ok(cards[0].text().length < running.length);
        // A reply without numbers (an older backend, a failed read) counts as an empty queue.
        update(() => { queue = {}; });
        assert.deepEqual([pending, confirming], [0, ""]);
        """)

    def test_history_cannot_be_asked_about_when_there_is_none(self):
        view = code(read("DownloadsView"))
        menu = around(view, "id: earlierMenu")
        # The only way to the history question is this menu row, and it is disabled without history.
        self.assertEqual(view.count('confirming = "history"'), 1)
        self.assertIn('onChosen: pane.confirming = "history"', menu)
        self.assertRegex(menu, r'value: "clear"[^\]]*enabled: pane\.historyCount > 0')
        # PopMenu refuses a disabled row, by pointer and by keyboard alike.
        pop = code(read("PopMenu"))
        pick = block(pop, "function pick(index)")
        self.assertIn("if (!option || option.enabled === false) return", pick)
        self.assertLess(pick.index("return"), pick.index("chosen("))
        self.assertEqual(pop.count("chosen("), 2)  # the signal and pick()
        self.assertEqual(len(re.findall(r"menu\.pick\(", pop)), 2)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class PopMenuPick(unittest.TestCase):
    def test_pick_ignores_disabled_rows_and_indexes_outside_the_list(self):
        pop = code(read("PopMenu"))
        run_js("""
        var options = [], chosenValues = [], closed = 0;
        function close() { closed++; }
        function chosen(value) { chosenValues.push(value); }
        %s
        options = [{value: "tick"}, {value: "remove", enabled: false}, {value: 7}];
        for (const index of [-1, 3, 99, NaN, undefined, 1]) pick(index);
        assert.deepEqual([chosenValues, closed], [[], 0]);
        pick(0); pick(2);
        // The value always leaves as a string, and the menu closes before it reports.
        assert.deepEqual([chosenValues, closed], [["tick", "7"], 2]);
        options = [];
        pick(0);
        assert.equal(closed, 2);
        """ % function(pop, "pick"))

    def test_a_long_menu_is_capped_and_stays_inside_the_panel(self):
        pop = code(read("PopMenu"))
        self.assertIn("implicitHeight: Math.min(options.length, 8) * rowHeight + topPadding + bottomPadding", pop)
        self.assertIn("clip: true", block(pop, "contentItem: ListView"))
        run_js("""
        var width = 190, height = 240, gap = 2, alignRight = false;
        %s
        // Room below: opens below, where its parent is.
        assert.deepEqual(fit(10, 10, 30, 30, 600, 700), {flipped: false, shift: 0});
        // No room below but room above: flips.
        assert.equal(fit(10, 600, 30, 30, 600, 700).flipped, true);
        // Room nowhere: stays below rather than leaving through the top.
        assert.equal(fit(10, 100, 30, 30, 600, 250).flipped, false);
        // Pushed back in at the right and the left edge.
        assert.equal(10 + 560 + fit(560, 10, 30, 30, 600, 700).shift + width, 600 + 10);
        alignRight = true;
        const spot = fit(20, 10, 30, 30, 600, 700);
        assert.equal(20 + 30 - width + spot.shift, 0);
        // A panel narrower than the menu: the left edge wins, never a negative position.
        assert.equal(20 + 30 - width + fit(20, 10, 30, 30, 100, 700).shift, 0);
        """ % function(pop, "fit"))


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class Paging(unittest.TestCase):
    def test_pager_never_asks_for_a_page_outside_the_list(self):
        run_js(view_script() + """
        const set = fields => Object.assign(pager, fields, {asked: []});
        // First page of 45.
        set({offset: 0, count: 20, total: 45, limit: 20});
        assert.deepEqual([previous.enabled(), next.enabled(), range()], [false, true, "1–20 of 45"]);
        previous.click();
        assert.deepEqual(pager.asked, []);
        next.click();
        assert.deepEqual(pager.asked, [20]);
        // Last, partial page.
        set({offset: 40, count: 5, total: 45, limit: 20});
        assert.deepEqual([previous.enabled(), next.enabled(), range()], [true, false, "41–45 of 45"]);
        next.click();
        assert.deepEqual(pager.asked, []);
        previous.click();
        assert.deepEqual(pager.asked, [20]);
        // An offset that is not a multiple of the page (rows were removed): back stops at the start.
        set({offset: 7, count: 20, total: 45, limit: 20});
        previous.click();
        assert.deepEqual(pager.asked, [0]);
        // An exactly full last page has no next.
        set({offset: 20, count: 20, total: 40, limit: 20});
        assert.equal(next.enabled(), false);
        """)

    def test_sections_show_only_what_they_hold(self):
        view = code(read("DownloadsView"))
        # Both lists draw the rows of one backend page; neither reads past its listing.
        models = re.findall(r"Repeater \{\s+model: ([^\n]+)", view)
        self.assertEqual(models, ["pane.pending > 0 ? pane.jobs.length : 0", "pane.rules", "pane.earlierJobs.length"])
        pagers = [body for body in blocks(view, r"(?m)^  Pager \{") if "onRequested" in body]
        self.assertEqual(len(pagers), 2)
        for body, total, limit in ((pagers[0], "pane.queue.total", "pane.queue.limit"),
                                   (pagers[1], "pane.earlier.total", "pane.earlier.limit")):
            with self.subTest(total=total):
                self.assertIn(f"({total} || 0) > ({limit} || 20)", body)
                self.assertIn(f"limit: {limit} || 20", body)
        run_js(view_script() + """
        // Nothing at all: one empty state, and only once the queue has answered.
        queueListed = false;
        assert.equal(nothing, false);
        queueListed = true;
        assert.equal(nothing, true);
        // A search without hits is not "no downloads yet".
        searching = true;
        assert.equal(nothing, false);
        searching = false;
        for (const change of [() => { queue = {pending: 1}; }, () => { queue = {history: 1}; },
                              () => { earlier = {history: 2}; }, () => { rules = [{id: "a"}]; }]) {
          queue = {}; earlier = {}; rules = [];
          change();
          assert.equal(nothing, false);
        }
        // History is counted from whichever reply has it.
        queue = {}; earlier = {history: 9};
        assert.equal(historyCount, 9);
        queue = {history: 4};
        assert.equal(historyCount, 4);
        // The timer section outlives its rules only while the timer is installed.
        rules = []; timerInstalled = true;
        assert.equal(timerLeft, true);
        rules = [{id: "a"}];
        assert.equal(timerLeft, false);
        """)

    def test_search_fields_and_menus_are_bounded(self):
        # Free text the user types into a list is capped before it becomes an argument.
        view, sheet = code(read("DownloadsView")), code(read("OptionsSheet"))
        self.assertRegex(around(view, "id: search"), r"maximumLength: (?:\d{1,2}|1\d\d|2[0-4]\d|25[0-6])\b")
        for name in ("id: search", "id: nameField"):
            with self.subTest(field=name):
                self.assertIn("maximumLength: 64", around(sheet, name))
        # Every text field of the back half states a limit, or is the probe that is never shown.
        # A path field hands its text to a command while the user types: without a limit a large
        # paste is more than one argument may carry and the command cannot start.
        checked = 0
        for name in AREA:
            source = code(read(name))
            # Local components built on TextField: each use states its own limit.
            local = re.findall(r"component (\w+): TextField \{", source)
            for match in re.finditer(r"(?<![A-Za-z])(?:%s) \{" % "|".join(["TextField"] + local), source):
                body = block(source[match.start():], "{")
                declared = source[:match.start()].rstrip(" ").endswith(":")
                if "id: probe" in body or (declared and "maximumLength" not in body):
                    continue
                checked += 1
                with self.subTest(file=name, field=" ".join(body.split())[:70]):
                    self.assertRegex(body, r"maximumLength: [1-9]\d{0,3}\b|maximumLength: field\.|validator: IntValidator")
        self.assertGreater(checked, 25)


class Counts(unittest.TestCase):
    """Sentences that count things read right for one and for many, in every language."""

    PLACEHOLDERS = re.compile(r"%[0-9]+")
    # The CLDR categories whole counts reach in each shipped language.
    CATEGORIES = {language: {"one", "other"} for language in LANGUAGES}

    def counted(self):
        """Keys read with tn() in the back half, with the count each is given."""
        found = {}
        for name in AREA:
            for key, count in re.findall(r'\btn\("([\w.-]+)",\s*([^)]+)\)', code(read(name))):
                found.setdefault(key, set()).add((name, count.strip()))
        return found

    def test_the_queue_question_is_a_plural_entry_in_every_language(self):
        counted = self.counted()
        self.assertLessEqual({"downloads.clearQueueAsk", "downloads.clearQueueAskIdle"}, set(counted))
        english = catalog()
        for language in LANGUAGES:
            table = catalog(language)
            for key in counted:
                with self.subTest(language=language, key=key):
                    entry = table[key]
                    self.assertIsInstance(entry, dict)
                    self.assertEqual(set(entry), self.CATEGORIES[language])
                    for form in entry.values():
                        self.assertTrue(form.strip())
                        # Each form takes the same arguments as the English sentence.
                        self.assertCountEqual(self.PLACEHOLDERS.findall(form),
                                              self.PLACEHOLDERS.findall(english[key]["other"]))
        for key in counted:
            with self.subTest(key=key):
                for language in set(LANGUAGES) - {"hi"}:
                    self.assertNotEqual(catalog(language)[key]["one"], catalog(language)[key]["other"], language)
                self.assertNotRegex(english[key]["one"].replace("%1", "1"), r"\b1 downloads\b")

    def test_a_plural_entry_is_always_read_with_its_count(self):
        # t() on a plural entry would answer with the "other" form: "Clear 1 downloads".
        plural = {key for key, value in catalog().items() if isinstance(value, dict)}
        for file in sorted(WIDGET.glob("*.qml")):
            source = code(file.read_text())
            for key in re.findall(r'\bt\("([\w.-]+)"\)', source):
                with self.subTest(file=file.name, key=key):
                    self.assertNotIn(key, plural)
        view = code(read("DownloadsView"))
        # The count that picks the form is the count that is shown.
        self.assertEqual(set(re.findall(r'\btn\("downloads\.clearQueueAsk(?:Idle)?",\s*([^)]+)\)', view)), {"pane.pending"})
        card = blocks(view[view.index("component JobItem"):], r"Confirmation \{")[0]
        self.assertIn(".arg(Commons.I18n.formatNumber(pane.pending))", card)

    @unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
    def test_one_download_is_not_called_downloads(self):
        for language in LANGUAGES:
            with self.subTest(language=language):
                run_js(view_script() + """
                const said = (pendingCount, active) => { queue = {pending: pendingCount, active}; confirming = "queue"; return cards[0].text(); };
                for (const active of [0, 1]) {
                  const one = said(1, active), many = said(3, active);
                  assert.ok(one.includes("1") && many.includes("3"));
                  assert.doesNotMatch(one + many, /%\\d/);
                  // The two sentences differ by more than their number (Hindi does not inflect the noun).
                  if (LANGUAGE !== "hi") assert.notEqual(one.replace("1", "#"), many.replace("3", "#"), one);
                  assert.equal(said(2, active).replace("2", "#"), many.replace("3", "#"));
                }
                if (LANGUAGE === "en") {
                  assert.equal(said(1, 0), "Clear 1 download from the queue?");
                  assert.equal(said(12, 0), "Clear 12 downloads from the queue?");
                  assert.ok(said(1, 1).startsWith("Clear 1 download from the queue? "));
                }
                """, language)

    def test_one_and_many_pairs_are_chosen_by_the_count(self):
        # Where a sentence has a "…One" and a "…Many" key, the code must pick between them by
        # `=== 1` and give the number only to the many form.
        english = catalog()
        pairs = sorted(key[:-4] for key in english if key.endswith("Many") and key[:-4] + "One" in english)
        self.assertLessEqual({"settings.sites", "settings.week", "health.attention"}, set(pairs))
        sources = {name: code(read(name)) for name in AREA}
        for stem in pairs:
            one, many = english[stem + "One"], english[stem + "Many"]
            with self.subTest(pair=stem):
                self.assertNotRegex(one, r"%\d")
                self.assertIn("1", one)
                self.assertEqual(self.PLACEHOLDERS.findall(many), ["%1"])
                users = [name for name, source in sources.items() if f'"{stem}Many"' in source]
                self.assertEqual(len(users), 1, users)
                source = sources[users[0]]
                self.assertRegex(source, r'=== 1 \? [\w.]+\("%sOne"\)\s*:\s*[\w.]+\("%sMany"\)\.arg\(' % (
                    re.escape(stem), re.escape(stem)))
                self.assertEqual(source.count(f'"{stem}Many"'), 1)
                self.assertEqual(source.count(f'"{stem}One"'), 1)
            for language in LANGUAGES:
                table = catalog(language)
                with self.subTest(pair=stem, language=language):
                    self.assertNotRegex(table[stem + "One"], r"%\d")
                    if language != "hi":  # Hindi does not inflect these nouns
                        self.assertNotEqual(table[stem + "One"], table[stem + "Many"].replace("%1", "1"))


if __name__ == "__main__":
    unittest.main()
