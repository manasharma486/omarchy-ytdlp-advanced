"""Edge cases of the composer, its link recognition and the batch card.

The JavaScript of a QML component is lifted out of its file and run in Node:
its properties become variables that fire their `on…Changed` handlers, its
bindings become getters, its signals are recorded and its child objects
(fields, timers, helper processes) are stand-ins the test drives by hand.
Nothing is rendered and no program is started.
"""
import os
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
WIDGET = ROOT / "omarchy"
NODE = shutil.which("node")

HARNESS = r"""
const assert = require("node:assert/strict");
const fs = require("node:fs"), vm = require("node:vm"), path = require("node:path");
const WIDGET = process.env.QML_WIDGET;
const read = name => fs.readFileSync(path.join(WIDGET, name), "utf8");
const strings = language => JSON.parse(read("i18n/" + language + ".json"));
const LANGUAGES = ["en", "de", "es-MX", "fr", "hi", "pt-BR"];

// Values from another context have other prototypes: compare what they hold.
function same(actual, expected, message) { assert.equal(JSON.stringify(actual), JSON.stringify(expected), message || "differs"); }

const later = [], opened = [], clock = {ms: 1750000000000};
function flush() {
  for (let turn = 0; later.length; turn++) {
    if (turn > 500) throw new Error("Qt.callLater never settles");
    later.shift()();
  }
}
const Qt = {
  callLater(fn, ...args) { later.push(() => fn(...args)); },
  openUrlExternally(url) { opened.push(String(url)); },
  resolvedUrl: file => "file:///plugin/omarchy/" + file,
  alpha: color => color,
};
const Commons = {
  I18n: {formatNumber: (value, digits) => digits === undefined ? String(value) : Number(value).toFixed(digits)},
  Color: {popups: {text: "fg", background: "bg"}, accent: "accent", urgent: "urgent", warning: "warning"},
};
function catalogOf(language) {
  const table = strings(language);
  return {t: key => Object.hasOwn(table, key) ? table[key] : String(key)};
}

function braced(text, at) {
  let depth = 0;
  for (let i = text.indexOf("{", at); i >= 0 && i < text.length; i++) {
    if (text[i] === "{") depth++;
    else if (text[i] === "}" && --depth === 0) return text.slice(text.indexOf("{", at), i + 1);
  }
  throw new Error("unbalanced block");
}
// The code of `name: …` (a handler or binding) after the first `anchor`.
function member(source, anchor, name) {
  const from = source.indexOf(anchor);
  assert.ok(from >= 0, "missing " + anchor);
  const at = source.indexOf(name + ":", from);
  assert.ok(at >= 0, "missing " + name);
  const rest = source.slice(at + name.length + 1);
  const head = /^\s*(function\s*\([^)]*\)\s*)?\{/.exec(rest);
  return head ? (head[1] || "") + braced(rest, 0) : rest.slice(0, rest.indexOf("\n")).trim();
}
function open(text) {
  let depth = 0;
  for (const c of text.replace(/"(?:\\.|[^"\\])*"/g, "")) depth += "([{".includes(c) ? 1 : ")]}".includes(c) ? -1 : 0;
  return depth > 0;
}
// The root object's own members: they are the lines indented by two spaces.
function members(source) {
  const lines = source.split("\n"), found = {props: [], getters: [], functions: [], signals: [], handlers: {}, id: ""};
  let offset = 0;
  for (let n = 0; n < lines.length; offset += lines[n].length + 1, n++) {
    const line = lines[n];
    let m;
    const expression = first => {
      if (first.startsWith("{")) return "(function() " + braced(source, offset + line.indexOf("{")) + ")()";
      let text = first;
      for (let next = n + 1; next < lines.length && (open(text) || /^ {4,}\S/.test(lines[next])); next++) text += "\n" + lines[next];
      return text;
    };
    if ((m = /^  id: (\w+)$/.exec(line))) found.id = found.id || m[1];
    else if ((m = /^  function (\w+)\(/.exec(line))) found.functions.push(line.slice(2, line.indexOf("{")) + braced(source, offset));
    else if ((m = /^  signal (\w+)\(/.exec(line))) found.signals.push(m[1]);
    else if ((m = /^  readonly property \w+ (\w+): (.*)$/.exec(line))) found.getters.push([m[1], expression(m[2])]);
    else if ((m = /^  (?:required )?property (\w+) (\w+)(?:: (.*?))?(?:\s+\/\/.*)?$/.exec(line)) && m[1] !== "alias")
      found.props.push([m[2], m[1], m[3] === undefined ? undefined : expression(m[3])]);
    else if ((m = /^  on([A-Z]\w*)Changed: (.*)$/.exec(line)))
      found.handlers[m[1][0].toLowerCase() + m[1].slice(1)] = m[2].startsWith("{") ? braced(source, offset) : m[2];
  }
  return found;
}

const ARG = `String.prototype.arg = function(value) {
  const marks = this.match(/%[0-9]+/g);
  if (!marks) return String(this);
  const low = Math.min(...marks.map(mark => Number(mark.slice(1))));
  return this.replace(new RegExp("%" + low + "(?![0-9])", "g"), () => String(value));
};`;

// A component as a context: `given` holds the required properties and the
// stand-ins for its child objects, `on` reacts to its signals.
function load(file, given = {}, on = {}) {
  const source = read(file), parts = members(source), store = {}, last = {}, handlers = {}, emitted = [];
  const box = vm.createContext({});
  Object.assign(box, {Qt, Commons, console, JSON, Style: {space: n => n, font: {}}, Date: {now: () => clock.ms}});
  vm.runInContext(ARG, box);
  let live = false, fired = 0, depth = 0;
  const mark = value => typeof value === "object" && value !== null ? "j" + JSON.stringify(value) : value;
  function settle() {
    if (!live) return;
    depth++;
    try {
      for (let again = true; again;) {
        again = false;
        for (const name of Object.keys(handlers)) {
          const now = mark(box[name]);
          if (now === last[name]) continue;
          last[name] = now;
          again = true;
          if (++fired > 2000) throw new Error("binding loop through " + name);
          handlers[name]();
        }
      }
    } finally { if (--depth === 0) fired = 0; }
  }
  const variable = name => Object.defineProperty(box, name, {
    get: () => store[name], set(value) { if (store[name] !== value) { store[name] = value; settle(); } },
    enumerable: true, configurable: true});
  for (const [name] of parts.props) variable(name);
  for (const name of parts.signals)
    box[name] = (...args) => { emitted.push([name, ...args]); if (on[name]) on[name](...args); settle(); };
  for (const [name, value] of Object.entries(given)) {
    if (parts.props.some(prop => prop[0] === name)) store[name] = value;
    else if (parts.handlers[name]) { variable(name); store[name] = value; }
    else box[name] = value;
  }
  for (const [name, code] of parts.getters)
    vm.runInContext(`Object.defineProperty(globalThis, ${JSON.stringify(name)}, {get() { return ${code} }, set(v) {}, configurable: true})`, box);
  vm.runInContext(parts.functions.join("\n"), box, {filename: file});
  if (parts.id) box[parts.id] = box;
  const blank = {string: "", int: 0, double: 0, real: 0, bool: false};
  for (const [name, type, code] of parts.props) {
    if (name in given) continue;
    store[name] = blank[type];
    if (code !== undefined) try { store[name] = vm.runInContext("(" + code + ")", box); } catch (error) {}
  }
  for (const [name, code] of Object.entries(parts.handlers)) {
    handlers[name] = vm.runInContext("(function() {" + code + "\n})", box, {filename: file + ":on" + name});
    last[name] = mark(box[name]);
  }
  live = true;
  box.settle_ = settle;
  box.emitted = emitted;
  box.source_ = source;
  box.said = name => emitted.filter(signal => signal[0] === name).map(signal => signal.slice(1));
  // Code of a child object's handler, run as that component's code.
  box.exec_ = (code, names = [], values = []) => {
    const result = vm.runInContext("(function(" + names.join(",") + ") {" + code + "\n})", box)(...values);
    settle();
    return result;
  };
  return box;
}

// QtQuick's text field: the text is cut at maximumLength and every change is announced once.
function field(changed) {
  return {
    held: "", maximumLength: 32767, activeFocus: false,
    get text() { return this.held; },
    set text(value) {
      const next = String(value).slice(0, this.maximumLength);
      if (next === this.held) return;
      this.held = next;
      changed();
    },
    clear() { this.text = ""; },
    forceActiveFocus() { this.activeFocus = true; },
  };
}
function timer() {
  return {running: false, starts: 0, restart() { this.running = true; this.starts++; }, stop() { this.running = false; }};
}
function isSpotifyUrl() {
  return vm.runInNewContext("(" + /  (function isSpotifyUrl\(url\) \{[\s\S]*?\n  \})/.exec(read("Panel.qml"))[1] + ")");
}
// The composer as the panel wires it, with stand-ins for its cards.
function composer(language = "en", extra = {}) {
  const spotify = isSpotifyUrl();
  const flow = extra.spotifyFlow || {source: "", phase: "", started: [], cancels: 0,
    start(link) { this.started.push(link); this.source = link; this.phase = "intro"; },
    cancel() { this.cancels++; this.source = ""; this.phase = ""; }};
  const urlField = field(() => { box.absorb(); box.settle_(); });
  // Like the card: submit() starts nothing without a preview or while its helper runs, and says so.
  const batchCard = {submits: 0, canSubmit: true, running: false, primaryLabel: "",
    get busy() { return this.running; },
    submit() { if (!this.canSubmit || this.running) return false; this.submits++; this.running = true; return true; }};
  const scheduleCard = {submits: 0, submit() { this.submits++; }};
  const box = load("Composer.qml", Object.assign({
    catalog: catalogOf(language), options: {dest: "/home/u/Downloads", mode: "video"}, presets: {}, presetName: "",
    home: "/home/u", defaultDest: "/home/u/Downloads", spotifyFlow: flow, schedules: {}, urlField, batchCard, scheduleCard,
    spotifyCard: {}, folder: {commits: 0, commit() { this.commits++; }, focusField() {}},
    moreMenu: {opened: false}, downloadMenu: {opened: false}}, extra));
  urlField.maximumLength = Number(/id: urlField[\s\S]*?maximumLength: (\d+)/.exec(box.source_)[1]);
  // Panel.qml: `spotifyLink: root.isSpotifyUrl(composer.source)`.
  Object.defineProperty(box, "spotifyLink", {get: () => spotify(box.source), configurable: true});
  assert.match(read("Panel.qml"), /spotifyLink: root\.isSpotifyUrl\(composer\.source\)/);
  box.flow = flow;
  // What the user does: a paste or a keystroke puts text at the cursor, or over the selection.
  box.type = text => { for (const character of text) urlField.text = urlField.text + character; };
  box.pasteAtEnd = text => { urlField.text = urlField.text + text; };
  box.replaceAll = text => { urlField.text = text; };
  return box;
}
const ID = "4uLU6hMCjMI75M1A2tKUQC";
"""


def run_qml(script, timeout=30):
    """Run a test body against the harness; a failed assertion fails the test with Node's report."""
    done = subprocess.run([NODE, "-e", HARNESS + script], capture_output=True, text=True, timeout=timeout,
                          env={"PATH": os.environ.get("PATH", ""), "QML_WIDGET": str(WIDGET)})
    if done.returncode:
        raise AssertionError(done.stderr[-4000:])


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class LinkRecognition(unittest.TestCase):
    def test_spotify_links_that_start_the_import(self):
        run_qml("""
        const is = isSpotifyUrl();
        for (const link of [
          `https://open.spotify.com/playlist/${ID}`, `https://open.spotify.com/track/${ID}`,
          `https://open.spotify.com/playlist/${ID}?si=abc&pt=1`, `https://open.spotify.com/track/${ID}/`,
          `https://open.spotify.com/track/${ID}#t=1`, `https://open.spotify.com/intl-de/track/${ID}`,
          `https://open.spotify.com/intl-pt-br/playlist/${ID}?si=x`, `HTTPS://OPEN.SPOTIFY.COM/Playlist/${ID}`,
          `spotify:playlist:${ID}`, `spotify:track:${ID}`, `  https://open.spotify.com/track/${ID}\\n`,
        ]) assert.equal(is(link), true, link);
        """)

    def test_everything_else_is_not_a_spotify_import(self):
        run_qml("""
        const is = isSpotifyUrl();
        for (const link of [
          // Other Spotify pages have no Exportify file: they are not offered the import.
          `https://open.spotify.com/album/${ID}`, `https://open.spotify.com/artist/${ID}`,
          `https://open.spotify.com/episode/${ID}`, `https://open.spotify.com/show/${ID}`,
          `spotify:album:${ID}`, `spotify:artist:${ID}`, `spotify:user:name:playlist:${ID}`,
          // Not the address the card names, or not an address at all.
          `http://open.spotify.com/track/${ID}`, `https://name:secret@open.spotify.com/track/${ID}`,
          `https://open.spotify.com.example.invalid/track/${ID}`, `https://example.invalid/open.spotify.com/track/${ID}`,
          `https://xopen.spotify.com/track/${ID}`, `https://open.spotify.com:8443/track/${ID}`,
          `https://open.spotify.com/intl-/track/${ID}`, `https://open.spotify.com/intl-deu/track/${ID}`,
          `https://open.spotify.com/intl-de/intl-de/track/${ID}`, `https://open.spotify.com//track/${ID}`,
          // Ids are exactly 22 letters and digits.
          `https://open.spotify.com/track/${ID.slice(1)}`, `https://open.spotify.com/track/${ID}x`,
          `https://open.spotify.com/track/${ID.slice(1)}-`, `spotify:track:${ID}x`, `spotify:track:${ID} `.trim() + "?si=1",
          // Trailing punctuation and text around the link.
          `https://open.spotify.com/track/${ID}.`, `https://open.spotify.com/track/${ID},`,
          `(https://open.spotify.com/track/${ID})`, `see https://open.spotify.com/track/${ID}`,
          `https://open.spotify.com/track/${ID} https://open.spotify.com/track/${ID}`,
          `https://open.spotify.com/track/${ID}\\nhttps://example.invalid/a`, `https://open.spotify.com/track/${ID}?a=1 b`,
          "", "   ", "spotify:", null, undefined, 0, {}, [],
        ]) assert.equal(is(link), false, String(link));
        // A long tail does not change the answer (and a check that backtracks would run into the timeout).
        assert.equal(is(`https://open.spotify.com/track/${ID}?` + "a".repeat(2000000)), true);
        assert.equal(is("https://open.spotify.com/" + "intl-de/".repeat(200000) + "track/" + ID), false);
        assert.equal(is(" ".repeat(200000) + "x"), false);
        """)

    def test_kind_follows_the_field(self):
        run_qml("""
        const c = composer();
        const expect = (text, kind, link) => {
          c.replaceAll(text);
          assert.equal(c.kind, kind, text);
          assert.equal(c.link, link, text);
          assert.equal(c.card, kind === "single" ? "" : kind, text);
        };
        expect("https://example.invalid/a", "single", "https://example.invalid/a");
        expect("  https://example.invalid/a \\t", "single", "https://example.invalid/a");
        expect(`https://open.spotify.com/playlist/${ID}?si=1`, "spotify", "");
        expect(` spotify:track:${ID} `, "spotify", "");
        expect(`https://open.spotify.com/album/${ID}`, "single", `https://open.spotify.com/album/${ID}`);
        // A path is a file of links or an Exportify file; anything else is not a path.
        expect("/data/list.txt", "batch", "");
        expect("~/lists/My Links.TXT", "batch", "");
        expect("/data/playlist.csv", "spotify", "");
        expect("~/Downloads/Liked Songs.CSV", "spotify", "");
        expect("playlist.csv", "single", "playlist.csv");
        expect("~user/list.txt", "single", "~user/list.txt");
        expect("https://example.invalid/list.txt", "single", "https://example.invalid/list.txt");
        expect("https://example.invalid/export.csv", "single", "https://example.invalid/export.csv");
        expect("/data/list.txt.bak", "single", "/data/list.txt.bak");
        expect("~", "single", "~");
        expect("", "single", "");
        assert.equal(c.batchFile, "");
        c.replaceAll(" /data/list.txt ");
        assert.equal(c.batchFile, "/data/list.txt");
        // One link is at most 8192 characters: a longer one is text that nothing downloads.
        const base = "https://example.invalid/", longest = base + "x".repeat(8192 - base.length);
        expect(longest, "single", longest);
        expect("  " + longest + "  ", "single", longest);
        expect(longest + "y", "single", "");
        same(c.linksIn(longest + "y " + longest + " https://b.invalid/1 " + longest + "yy"), [longest, "https://b.invalid/1"]);
        // Pasted beside a usable link it does not make a batch, and the pair is not one link either.
        c.replaceAll("");
        c.pasteAtEnd(longest + "y https://b.invalid/1");
        same([c.kind, c.link, c.batchLinks], ["single", "", []]);
        c.download();
        same(c.said("submitted"), [[]]);
        """)

    def test_what_counts_as_a_link_in_pasted_text(self):
        run_qml("""
        const c = composer();
        same(c.linksIn("a https://one.invalid/x\\n\\thttp://two.invalid\\r\\nftp://three.invalid file:///etc/passwd "
          + "javascript:alert(1) https:// https:/x.invalid HTTPS://FOUR.invalid/ xhttps://five.invalid spotify:track:" + ID),
          ["https://one.invalid/x", "http://two.invalid", "HTTPS://FOUR.invalid/"]);
        // Unicode spaces separate links too: none of them can end up inside one.
        same(c.linksIn("https://a.invalid/1\\u00a0https://a.invalid/2\\u2028https://a.invalid/3\\u3000https://a.invalid/4"),
          ["https://a.invalid/1", "https://a.invalid/2", "https://a.invalid/3", "https://a.invalid/4"]);
        for (const nothing of [null, undefined, "", " \\n ", 0, {}]) same(c.linksIn(nothing), []);
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class PastedBatch(unittest.TestCase):
    def test_pasting_over_the_selected_label_keeps_every_link_whole(self):
        # Ctrl+A, Ctrl+V on "2 links pasted": the new text arrives as one change. The label
        # and a link may end in the same letter; that letter belongs to the link.
        run_qml("""
        for (const language of LANGUAGES) {
          const c = composer(language);
          c.pasteAtEnd("https://a.invalid/1 https://a.invalid/2");
          const label = c.linkText, tail = label.slice(-1), head = label[0];
          assert.equal(c.kind, "batch", language);
          const links = ["https://b.invalid/x" + tail, "https://b.invalid/y" + tail, "https://b.invalid/z" + label.split(" ").pop()];
          c.replaceAll(links.join(" "));
          same(c.batchLinks, links, language);
          // One link over the selection: the field holds exactly that link.
          c.replaceAll("https://b.invalid/only" + tail);
          assert.equal(c.linkText, "https://b.invalid/only" + tail, language);
          assert.equal(c.link, "https://b.invalid/only" + tail, language);
          same(c.batchLinks, [], language);
          // And text that starts like the label does.
          c.pasteAtEnd(" https://a.invalid/3");
          assert.equal(c.kind, "batch", language);
          c.replaceAll(head + "https://b.invalid/q https://b.invalid/r" + tail);
          assert.equal(c.kind, "single", language);
          assert.equal(c.linkText, head + "https://b.invalid/q https://b.invalid/r" + tail, language);
        }
        """)

    def test_the_label_follows_the_language_and_is_never_a_link(self):
        run_qml("""
        const c = composer("en");
        c.pasteAtEnd("https://a.invalid/1 https://a.invalid/2 https://a.invalid/3");
        assert.equal(c.linkText, "3 links pasted");
        const links = c.batchLinks;
        for (const language of LANGUAGES) {
          c.catalog = catalogOf(language);
          c.settle_();
          assert.equal(c.linkText, strings(language)["composer.linksPasted"].replace("%1", "3"), language);
          assert.equal(c.kind, "batch", language);
          same(c.batchLinks, links, language);
          assert.equal(c.link, "", language);
          same(c.linksIn(c.linkText), [], language);
        }
        """)

    def test_a_card_gives_way_when_the_field_changes(self):
        run_qml("""
        const c = composer();
        c.replaceAll("https://example.invalid/live");
        c.pickDownload("record");
        assert.equal(c.card, "schedule");
        // Enter belongs to the open card.
        c.primary();
        assert.equal(c.scheduleCard.submits, 1);
        same(c.said("submitted"), []);
        // "Download now" downloads even while the card is open.
        c.pickDownload("now");
        assert.equal(c.scheduleKind, "");
        same(c.said("submitted"), [[]]);
        // A Spotify link or a batch closes the schedule card and cannot open one.
        c.pickDownload("subscribe");
        c.replaceAll(`spotify:playlist:${ID}`);
        assert.equal(c.card, "spotify");
        assert.equal(c.scheduleKind, "");
        c.pickDownload("schedule");
        assert.equal(c.scheduleKind, "");
        c.primary();
        c.download();
        same(c.said("submitted"), [[]]);
        assert.equal(c.batchCard.submits, 0);
        c.replaceAll("https://a.invalid/1 https://a.invalid/2");
        c.pickDownload("schedule");
        assert.equal(c.card, "batch");
        // Esc: the folder field, then the card, then the batch; then nothing is left to close.
        c.editingFolder = true;
        assert.equal(c.dismiss(), true);
        assert.equal(c.folder.commits, 1);
        assert.equal(c.kind, "batch");
        assert.equal(c.dismiss(), true);
        assert.equal(c.linkText, "");
        assert.equal(c.dismiss(), false);
        // With one link: the folder field closes before the schedule card, and the link stays.
        c.replaceAll("https://example.invalid/live");
        c.pickDownload("record");
        c.editingFolder = true;
        assert.equal(c.dismiss(), true);
        same([c.editingFolder, c.scheduleKind, c.folder.commits], [false, "record", 2]);
        assert.equal(c.dismiss(), true);
        same([c.scheduleKind, c.linkText], ["", "https://example.invalid/live"]);
        assert.equal(c.dismiss(), false);
        assert.equal(c.linkText, "https://example.invalid/live");
        """)

    def test_spotify_flow_starts_once_and_stops_with_the_link(self):
        run_qml("""
        const c = composer(), flow = c.flow;
        const link = `https://open.spotify.com/playlist/${ID}`;
        c.type(link);
        // Not while the id is still being typed, and once when it is whole.
        same(flow.started, [link]);
        c.replaceAll("  " + link + "  ");
        same(flow.started, [link]);
        // More text is another source: the old import is not carried over.
        c.replaceAll(link + "?si=1");
        same(flow.started, [link, link + "?si=1"]);
        const cancels = flow.cancels;
        c.replaceAll("not a link");
        assert.equal(c.kind, "single");
        assert.equal(flow.cancels, cancels + 1);
        assert.equal(flow.phase, "");
        // An idle flow is not cancelled again on every keystroke.
        c.type("zzz");
        assert.equal(flow.cancels, cancels + 1);
        // A batch that contains a Spotify link is a batch: no import starts.
        c.replaceAll(link + " https://a.invalid/1");
        assert.equal(c.kind, "batch");
        same(flow.started.length, 2);
        // "Edit options" brings a job back: its link and its options, and no card from before.
        c.scheduleKind = "record";
        c.load("https://a.invalid/job", {mode: "audio"});
        assert.equal(c.link, "https://a.invalid/job");
        assert.equal(c.scheduleKind, "");
        same(c.said("optionsLoaded"), [[{mode: "audio"}]]);
        c.load("https://a.invalid/other", null);
        same(c.said("optionsLoaded")[1], [{}]);
        """)

    def test_a_late_batch_reply_does_not_clear_what_was_typed_since(self):
        run_qml("""
        const c = composer();
        const submitted = member(c.source_, "BatchCard {", "onSubmitted");
        // The helper answers: the card is free again and announces the count.
        const reply = count => { c.batchCard.running = false; c.exec_("(" + submitted + ")(count)", ["count"], [count]); };
        c.pasteAtEnd("https://a.invalid/1 https://a.invalid/2");
        c.download();
        assert.equal(c.batchCard.submits, 1);
        // The helper is still queueing; the user goes on with another link.
        c.replaceAll("https://b.invalid/next");
        reply(2);
        assert.equal(c.linkText, "https://b.invalid/next");
        same(c.said("batchSubmitted"), [[2]]);

        // The same with a new batch pasted meanwhile, also when Enter is pressed on it before
        // the answer: the card is busy, so that batch was never queued and must stay.
        c.replaceAll("https://a.invalid/1 https://a.invalid/2");
        c.download();
        assert.equal(c.batchCard.submits, 2);
        c.replaceAll("https://c.invalid/1 https://c.invalid/2 https://c.invalid/3");
        c.primary();
        c.download();
        assert.equal(c.batchCard.submits, 2);
        reply(2);
        same(c.batchLinks.length, 3);
        assert.equal(c.kind, "batch");
        // Nor does Enter on a batch that has no preview yet claim the next answer.
        c.batchCard.canSubmit = false;
        c.primary();
        c.batchCard.canSubmit = true;
        assert.equal(c.batchCard.submits, 2);

        // Nothing changed: the queued batch leaves the field, also when Enter started it.
        c.primary();
        assert.equal(c.batchCard.submits, 3);
        reply(3);
        assert.equal(c.linkText, "");
        same(c.batchLinks, []);
        // A file of links.
        c.replaceAll("/data/list.txt");
        c.download();
        reply(40);
        assert.equal(c.linkText, "");
        c.replaceAll("/data/list.txt");
        c.download();
        c.replaceAll("/data/other.txt");
        reply(40);
        assert.equal(c.linkText, "/data/other.txt");
        // A pasted batch is not a file of the same text, and the other way round.
        c.replaceAll("https://a.invalid/1 https://a.invalid/2");
        c.download();
        c.replaceAll("/data/list.txt");
        reply(2);
        assert.equal(c.linkText, "/data/list.txt");
        """)

    def test_the_card_says_whether_queueing_started(self):
        # The composer remembers a batch as "being queued" only when the card says so.
        run_qml("""
        const helper = {running: false, payload: "", context: "", operation: "", stdinEnabled: false};
        const card = load("BatchCard.qml", {catalog: catalogOf("en"), links: ["https://a.invalid/1", "https://a.invalid/2"],
          file: "", active: true, options: {mode: "video"}, helper, debounce: timer(), minimum: {text: ""}});
        assert.equal(card.submit(), false);
        assert.equal(helper.running, false);
        helper.running = true;
        card.received(JSON.stringify({dry_run: true, accepted: 2, signature: "s"}), "preview", card.input);
        card.settle_();
        assert.equal(card.canSubmit, true);
        // A preview or disk check is still running: not now.
        assert.equal(card.submit(), false);
        helper.running = false;
        assert.equal(card.submit(), true);
        assert.equal(JSON.parse(helper.payload).action, "enqueue");
        assert.equal(card.submit(), false);
        """)


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class PanelLinks(unittest.TestCase):
    def test_clipboard_reply_is_checked_and_capped(self):
        run_qml("""
        const panel = read("Panel.qml");
        const code = member(panel, "id: clipboard", "onStreamFinished");
        const is = isSpotifyUrl();
        function reply(text, quiet, state = {}) {
          const c = composer();
          if (state.field) c.replaceAll(state.field);
          const root = {isSpotifyUrl: is, queuedLink: state.queued || "", failure: ""};
          vm.runInNewContext(ARG + "(function() {" + code + "})()", {text, root, composer: c, clipboard: {quiet},
            strings: catalogOf("en"), Commons});
          return {c, root};
        }
        const many = n => Array.from({length: n}, (unused, at) => "https://a.invalid/" + at).join("\\n");

        // The paste button.
        let r = reply("https://a.invalid/1\\n", false);
        assert.equal(r.c.link, "https://a.invalid/1");
        r = reply(many(3), false);
        assert.equal(r.c.batchLinks.length, 3);
        assert.equal(r.root.failure, "");
        // The helper stops at 501: the batch takes 500 and the notice says so.
        r = reply(many(501), false);
        assert.equal(r.c.batchLinks.length, 500);
        assert.equal(r.root.failure, "Only the first 500 links were kept.");
        same(r.c.said("failure"), []);
        // More than the helper would ever send is cut all the same.
        r = reply(many(5000), false);
        assert.equal(r.c.batchLinks.length, 500);
        r = reply(many(500), false);
        assert.equal(r.c.batchLinks.length, 500);
        assert.equal(r.root.failure, "");
        // Lines that are no link are dropped; nothing usable says so and leaves the field alone.
        const long = "https://a.invalid/" + "x".repeat(8192);
        r = reply(["ftp://a.invalid/1", "javascript:alert(1)", "https://a.invalid/ok", long, "two words",
                   "https://a.invalid/a b"].join("\\n"), false);
        assert.equal(r.c.linkText, "https://a.invalid/ok");
        for (const nothing of ["", "\\n\\n", "plain text", long, "file:///etc/passwd"]) {
          r = reply(nothing, false, {field: "https://kept.invalid/"});
          assert.equal(r.root.failure, strings("en").noLink, nothing.slice(0, 20));
          assert.equal(r.c.linkText, "https://kept.invalid/");
        }

        // The read when the panel opens: one link, an empty field, and not the link queued last.
        r = reply("https://a.invalid/1", true);
        assert.equal(r.c.linkText, "https://a.invalid/1");
        for (const [text, state] of [[many(2), {}], ["", {}], ["nothing", {}], ["https://a.invalid/1", {queued: "https://a.invalid/1"}],
                                    ["https://a.invalid/1", {field: "typed"}]]) {
          r = reply(text, true, state);
          assert.equal(r.c.linkText, state.field || "", text);
          assert.equal(r.root.failure, "", text);
          same(r.c.batchLinks, []);
        }
        """)

    def test_inspection_reply_for_another_link_is_dropped(self):
        run_qml("""
        const panel = read("Panel.qml");
        const code = member(panel, "id: inspection", "onStreamFinished");
        function reply(text, link, asked) {
          const root = {link, inspectedTitle: "", formats: [], access: "", drm: false, failure: "", dropped: 0,
            dropFormat() { this.dropped++; }};
          vm.runInNewContext(ARG + "(function() {" + code + "})()", {text, root, inspection: {requestedLink: asked},
            strings: catalogOf("en")});
          return root;
        }
        const good = JSON.stringify({title: "A", formats: [{format_id: "18"}], access: "public"});
        let root = reply(good, "https://a.invalid/now", "https://a.invalid/before");
        same([root.inspectedTitle, root.formats, root.access, root.dropped, root.failure], ["", [], "", 0, ""]);
        // Not even its error is shown: it is about a link that is gone.
        root = reply(JSON.stringify({error: "Private video"}), "", "https://a.invalid/before");
        assert.equal(root.failure, "");
        root = reply("not json", "https://a.invalid/now", "https://a.invalid/before");
        assert.equal(root.failure, "");

        root = reply(good, "https://a.invalid/now", "https://a.invalid/now");
        same([root.inspectedTitle, root.formats.length, root.access, root.drm, root.dropped], ["A", 1, "public", false, 1]);
        // A cut or empty answer is an error, never half a result.
        for (const broken of ["", "{\\"title\\": \\"A\\", \\"formats\\": [", "<html>"]) {
          root = reply(broken, "https://a.invalid/now", "https://a.invalid/now");
          assert.equal(root.failure, strings("en").invalidResponse.replace("%1", "main.py"));
          same(root.formats, []);
        }
        // Formats that are no list are no formats; protected media is recognised either way.
        root = reply(JSON.stringify({formats: {length: 3}, access: "drm"}), "l", "l");
        same([root.formats, root.drm, root.access], [[], true, "drm"]);
        root = reply(JSON.stringify({formats: "18", drm: true}), "l", "l");
        same([root.formats, root.drm, root.access], [[], true, "unknown"]);
        root = reply(JSON.stringify({drm: "yes", error: "Sign in"}), "l", "l");
        same([root.drm, root.failure], [false, "Sign in"]);
        """)

    def test_outside_text_cannot_take_a_placeholder(self):
        run_qml("""
        const panel = read("Panel.qml");
        const verbatim = vm.runInNewContext("(" + /  (function verbatim\\(text\\) \\{[^\\n]*\\})/.exec(panel)[1] + ")");
        assert.match(panel, /strings\\.t\\("review\\.left"\\)\\.arg\\(root\\.verbatim\\(spotifyFlow\\.playlistName\\)\\)/);
        vm.runInThisContext(ARG);
        for (const language of LANGUAGES) {
          const template = strings(language)["review.left"];
          for (const name of ["100%2 hits", "%1%2%3", "%2", "50% off %22", "plain", "%", "%%2"]) {
            const shown = template.arg(verbatim(name)).arg("7");
            // The count lands in its own place, once, and the name is all there.
            const [before, after] = template.split("%1");
            assert.equal(shown.replace(/\\u200B/g, ""), before.replace("%2", "7") + name + after.replace("%2", "7"), language + " " + name);
          }
        }
        assert.equal(verbatim(null), "null");
        assert.equal(verbatim(12), "12");
        """)

    def test_review_notice_after_queueing(self):
        run_qml("""
        const panel = read("Panel.qml");
        const queued = member(panel, "SpotifyFlow {", "onQueued"), en = strings("en");
        const left = /  (function leftReview\\(\\) \\{[\\s\\S]*?\\n  \\})/.exec(panel)[1];
        function world(page, kind, phase, review) {
          const root = {page, spotifyNotice: "", spotifyHasReview: false, refreshed: 0, mains: 0,
            refresh() { this.refreshed++; }, showMain() { this.mains++; this.page = "main"; }};
          const composer = {kind, cleared: 0, clearLink() { this.cleared++; }};
          const spotifyFlow = {phase, session: {id: "s"}, reviewTracks: Array(review).fill({})};
          const box = vm.createContext({root, composer, spotifyFlow, strings: catalogOf("en"), Commons});
          // leftReview() is the panel's own function: its bare names are the panel's properties.
          for (const name of ["spotifyNotice", "spotifyHasReview"])
            Object.defineProperty(box, name, {get: () => root[name], set(value) { root[name] = value; }});
          vm.runInContext(ARG + "var onQueued = (" + queued + ");" + left, box);
          return {root, composer, box};
        }
        // The card queued everything: back to the list, the field is cleared, one sentence.
        let w = world("main", "spotify", "", 0);
        w.box.onQueued(12, 0);
        same([w.root.spotifyNotice, w.root.spotifyHasReview, w.composer.cleared, w.root.page],
             [en.spotifyBannerQueued.replace("%1", "12"), false, 1, "main"]);
        // Singulars are their own sentences.
        w = world("main", "spotify", "", 1);
        w.box.onQueued(1, 1);
        assert.equal(w.root.spotifyNotice, strings("en").spotifyBannerQueuedOne + " " + strings("en").spotifyBannerReviewOne);
        assert.equal(w.root.spotifyHasReview, true);
        // Queued from the review page with tracks left: stay there, and keep the field.
        w = world("review", "single", "", 3);
        w.box.onQueued(2, 3);
        same([w.root.page, w.root.mains, w.composer.cleared, w.root.spotifyHasReview], ["review", 0, 0, true]);
        // The last ones from the review page: nothing to review, so back to the list.
        w = world("review", "single", "", 0);
        w.box.onQueued(2, 0);
        same([w.root.page, w.root.spotifyHasReview], ["main", false]);
        // Nothing could be queued and tracks need a decision: the review page opens, without a notice.
        w = world("main", "spotify", "", 4);
        w.box.onQueued(0, 4);
        same([w.root.page, w.root.spotifyNotice, w.root.spotifyHasReview], ["review", "", true]);
        // Nothing queued, nothing to review: no notice and no page change.
        w = world("options", "single", "", 0);
        w.box.onQueued(0, 0);
        same([w.root.page, w.root.spotifyNotice, w.root.spotifyHasReview], ["options", "", false]);
        // The field holds another import by now: it is not cleared.
        w = world("main", "spotify", "intro", 0);
        w.box.onQueued(5, 0);
        assert.equal(w.composer.cleared, 0);

        // Leaving the review page with tracks left brings the notice back; with none it goes.
        w = world("main", "single", "", 2);
        w.box.leftReview();
        same([w.root.spotifyNotice, w.root.spotifyHasReview], [en.spotifyBannerReview.replace("%1", "2"), true]);
        w.box.spotifyFlow.reviewTracks = [];
        w.box.leftReview();
        same([w.root.spotifyNotice, w.root.spotifyHasReview], ["", false]);
        // While the card is open it has its own "Review first": no notice on top of it.
        w = world("main", "spotify", "confirm", 2);
        w.box.leftReview();
        same([w.root.spotifyNotice, w.root.spotifyHasReview], ["", false]);
        // A notice about something else is not taken away.
        w = world("main", "single", "", 0);
        w.root.spotifyNotice = en.spotifyBannerQueuedOne;
        w.box.leftReview();
        assert.equal(w.root.spotifyNotice, en.spotifyBannerQueuedOne);
        """)


PANEL = r"""
// The panel with stand-ins for its pages and helper processes; `link` comes from the composer.
function panel(extra = {}) {
  const composer = extra.composer || {link: "", kind: "single", linkText: "", commits: 0, cleared: 0, focused: 0, taken: true,
    commitFolder() { this.commits++; }, clearLink() { this.cleared++; this.link = ""; }, focusLink() { composer.focused++; },
    dismiss() { return this.taken; }, setLink(text) { this.link = text; }};
  const command = () => ({running: false, runs: [], run(args) { this.runs.push(args); return true; }});
  const inspection = {running: false, requestedLink: "", probes: [],
    probe(url, values) { this.requestedLink = url; this.probes.push([url, values]); this.running = true; }};
  const launched = [];
  const box = load("Panel.qml", Object.assign({
    strings: catalogOf("en"), Quickshell: {env: () => "/home/u", execDetached(command) { launched.push(command); }},
    composer, inspection, actions: command(), listing: command(), history: command(), config: command(),
    presetCommand: command(), clipboard: {running: false, quiet: false}, persist: timer(), reload: timer(),
    reloadEarlier: timer(),
    // The site lookup has answered for whatever link is there, unless a test says otherwise.
    settingsView: {siteResolving: false, lookedUp: null, siteHost: "", siteLoaded: true, needsAttention: false,
      get siteLink() { return this.lookedUp === null ? composer.link : this.lookedUp; }},
    optionsSheet: {validationError: "", changedTotal: 0, taken: false, dismiss() { return this.taken; }, clearHeaderDraft() {}},
    downloadsView: {searchText: "", taken: false, dismiss() { return this.taken; }},
    scroll: {contentY: 0, returnToBounds() {}}, spotifyFlow: {reviewTracks: [], session: null, phase: ""},
    schedules: {refreshed: 0, refresh() { this.refreshed++; }}, studio: {}, reviewPage: {},
    settings: {}, setting: (key, fallback) => key in box.saved ? box.saved[key] : fallback, opened: true, bar: null,
    moduleName: "madn.ytdlp", close() { box.closes++; },
  }, extra));
  Object.assign(box, {saved: {}, closes: 0, launched});
  box.setLink = link => { composer.link = link; box.settle_(); };
  box.added = () => box.actions.runs.filter(run => run[0] === "add").map(run => [run[1], JSON.parse(run[3])]);
  return box;
}
const A = "https://a.invalid/watch?v=1", B = "https://b.invalid/watch?v=2";
"""


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class PanelGates(unittest.TestCase):
    def test_a_download_starts_only_for_a_link_that_is_ready(self):
        run_qml(PANEL + """
        const p = panel();
        // Nothing in the field: neither a download nor a look at the formats.
        p.submit(false);
        p.submit(true);
        same([p.actions.runs, p.inspection.probes, p.composer.commits], [[], [], 0]);
        p.setLink(A);
        p.failure = "from before";
        p.submit(false);
        same(p.added(), [[A, p.options]]);
        // The folder being typed is taken first, and the old message goes.
        same([p.composer.commits, p.failure], [1, ""]);
        // One at a time: Enter held down does not queue the link twice.
        p.actions.running = true;
        p.submit(false);
        assert.equal(p.added().length, 1);
        p.actions.running = false;

        // The site's own options are still being looked up, or belong to the link before.
        for (const waiting of [view => view.siteResolving = true, view => view.lookedUp = B,
                               view => { view.siteHost = "a.invalid"; view.siteLoaded = false; }]) {
          const q = panel();
          q.setLink(A);
          waiting(q.settingsView);
          same([q.resolving, q.ready, q.canSubmit], [true, false, false]);
          q.submit(false);
          q.submit(true);
          same([q.actions.runs, q.inspection.probes], [[], []]);
        }
        // A lookup that failed does not block the link for good.
        const failed = panel();
        failed.setLink(A);
        Object.assign(failed.settingsView, {siteHost: "a.invalid", siteLoaded: false});
        failed.lookupFailed = true;
        assert.equal(failed.canSubmit, true);
        // An option that is not valid blocks both.
        p.optionsSheet.validationError = "Rate limit must be a number";
        p.submit(false);
        p.submit(true);
        same([p.added().length, p.inspection.probes], [1, []]);
        p.optionsSheet.validationError = "";

        // While this link is being looked at, Download waits; a second look is not started.
        p.submit(true);
        same(p.inspection.probes, [[A, p.options]]);
        same([p.inspectingCurrent, p.canSubmit], [true, false]);
        p.submit(false);
        p.submit(true);
        same([p.added().length, p.inspection.probes.length], [1, 1]);
        // The look at a link that is gone does not hold back the next one.
        p.setLink(B);
        same([p.inspectingCurrent, p.canSubmit], [false, true]);
        p.submit(true);
        assert.equal(p.inspection.probes.length, 1);
        p.submit(false);
        same(p.added().map(run => run[0]), [A, B]);
        """)

    def test_protected_media_and_the_chosen_format(self):
        run_qml(PANEL + """
        const p = panel();
        p.setLink(A);
        // Only protected formats: nothing to download as video or audio, but its details can be saved.
        p.drm = true;
        same([p.protectedOnly, p.canSubmit], [true, false]);
        p.submit(false);
        same(p.actions.runs, []);
        p.change("mode", "metadata");
        assert.equal(p.canSubmit, true);
        p.change("mode", "audio");
        assert.equal(p.canSubmit, false);
        p.formats = [{format_id: "18"}];
        same([p.protectedOnly, p.canSubmit], [false, true]);

        // The chosen format goes with a media download only, and is not kept among the options.
        p.formatId = "18";
        p.submit(false);
        assert.equal(p.added()[0][1].format_id, "18");
        assert.equal("format_id" in p.options, false);
        // Mode, quality and audio language decide the formats: the choice does not survive them.
        for (const [key, value] of [["mode", "video"], ["quality", "720"], ["audio_language", "de"]]) {
          p.formatId = "18";
          p.jobFormat = "18";
          p.change(key, value);
          same([p.formatId, p.jobFormat], ["", ""], key);
        }
        // The folder does not.
        p.formatId = "18";
        p.change("dest", "/data/music");
        assert.equal(p.formatId, "18");
        p.baseOptions = Object.assign({}, p.baseOptions, {mode: "transcript"});
        p.submit(false);
        same(["format_id" in p.added()[1][1], p.added()[1][1].mode], [false, "transcript"]);
        """)

    def test_a_new_link_drops_what_was_known_about_the_old_one(self):
        run_qml(PANEL + """
        const c = composer();
        const p = panel({composer: c});
        const type = text => { c.replaceAll(text); p.settle_(); };
        const known = () => [p.formats.length, p.formatId, p.jobFormat, p.inspectedTitle, p.access, p.drm, p.failure];
        const learn = () => Object.assign(p, {formats: [{format_id: "18"}], formatId: "18", jobFormat: "18",
          inspectedTitle: "Title", access: "private", drm: true, failure: "Sign in"});
        type(A);
        learn();
        // The same link with a space after it is the same link.
        type(A + " ");
        same(known(), [1, "18", "18", "Title", "private", true, "Sign in"]);
        type(A + "0");
        same(known(), [0, "", "", "", "", false, ""]);
        // So does emptying the field, a batch and a Spotify link: none of them is "the link".
        for (const next of ["", A + " " + B, `https://open.spotify.com/track/${ID}`, "/data/list.txt"]) {
          type(A);
          learn();
          type(next);
          assert.equal(p.link, "", next);
          same(known(), [0, "", "", "", "", false, ""], next);
          // And nothing of it reaches the queue through the panel's own "add".
          assert.equal(p.canSubmit, false, next);
          p.submit(false);
          p.submit(true);
          same([p.actions.runs, p.inspection.probes], [[], []], next);
        }
        // A link over 8192 characters is not a link here either.
        type(A + "x".repeat(8192));
        assert.equal(p.link, "");
        p.submit(false);
        same(p.actions.runs, []);
        """)

    def test_pages_keep_the_review_notice_and_the_focus_right(self):
        run_qml(PANEL + """
        const en = strings("en");
        const flow = {reviewTracks: [{}, {}], session: {id: "s"}, phase: ""};
        const p = panel({spotifyFlow: flow});
        // Only leaving the review page brings the notice back: other page changes say nothing.
        p.page = "options";
        p.page = "review";
        same([p.spotifyNotice, p.spotifyHasReview], ["", false]);
        p.reordering = true;
        p.scroll.contentY = 40;
        p.page = "settings";
        same([p.spotifyNotice, p.spotifyHasReview], [en.spotifyBannerReview.replace("%1", "2"), true]);
        same([p.reordering, p.scroll.contentY], [false, 0]);
        // It is said once: the next page change does not look at the tracks again.
        flow.reviewTracks = [];
        p.page = "studio";
        assert.equal(p.spotifyHasReview, true);
        // Back on the list: both listings are read again and typing goes to the link field.
        same([p.reload.starts, p.reloadEarlier.starts, p.composer.focused], [0, 0, 0]);
        p.page = "main";
        flush();
        same([p.reload.starts, p.reloadEarlier.starts, p.composer.focused], [1, 1, 1]);
        // A closed panel does not take the focus.
        p.opened = false;
        assert.equal(p.composer.commits, 1);
        p.page = "options";
        p.page = "main";
        flush();
        assert.equal(p.composer.focused, 1);

        // The notice belongs to its import: it goes when the import does, and only then.
        const gone = /function onSessionChanged\\(\\) (\\{[\\s\\S]*?\\n    \\})/.exec(p.source_)[1];
        const sessionChanged = () => p.exec_(gone.replace(/\\broot\\./g, ""));
        sessionChanged();
        assert.equal(p.spotifyHasReview, true);
        flow.session = null;
        sessionChanged();
        same([p.spotifyNotice, p.spotifyHasReview], ["", false]);
        // "12 tracks queued" is about downloads that exist: it stays when the import is dropped.
        p.spotifyNotice = en.spotifyBannerQueued.replace("%1", "12");
        sessionChanged();
        assert.equal(p.spotifyNotice, en.spotifyBannerQueued.replace("%1", "12"));
        """)

    def test_escape_closes_one_thing_at_a_time(self):
        run_qml(PANEL + """
        const p = panel();
        let asked = 0;
        p.composer.dismiss = () => { asked++; return p.composer.taken; };
        // On a sub-page: its own confirmation first, then the page; the panel stays open even
        // though nothing on the list has anything to close.
        p.composer.taken = false;
        p.page = "options";
        p.optionsSheet.taken = true;
        p.back();
        assert.equal(p.page, "options");
        p.optionsSheet.taken = false;
        p.back();
        same([p.page, p.closes], ["main", 0]);
        // The sheet's confirmation is not asked on other pages.
        p.optionsSheet.taken = true;
        for (const page of ["settings", "studio", "review"]) {
          p.page = page;
          p.back();
          same([p.page, p.closes], ["main", 0], page);
        }
        // On the list: a confirmation in the list (the composer's card is left alone), then a
        // card of the composer, then the panel.
        assert.equal(asked, 0);
        p.downloadsView.taken = true;
        p.back();
        same([p.closes, asked], [0, 0]);
        p.downloadsView.taken = false;
        p.composer.taken = true;
        p.back();
        same([p.closes, asked], [0, 1]);
        p.composer.taken = false;
        p.back();
        assert.equal(p.closes, 1);
        """)

    def test_clipboard_is_read_once_on_open_and_the_folder_opens_only_as_a_path(self):
        run_qml(PANEL + """
        const opening = (saved, text) => {
          const p = panel();
          p.opened = false;
          p.saved = saved;
          // The setting is read when the settings arrive.
          p.settings = {changed: true};
          p.composer.linkText = text;
          p.opened = true;
          return p;
        };
        let p = opening({watchClipboard: true}, "");
        same([p.clipboard.running, p.clipboard.quiet], [true, true]);
        // A read that is running is not started again, and stays silent.
        p.paste(false);
        assert.equal(p.clipboard.quiet, true);
        // Never over something typed, never without the setting, and only a real `true` switches it on.
        for (const [saved, text] of [[{watchClipboard: true}, "typed"], [{}, ""], [{watchClipboard: "true"}, ""],
                                    [{watchClipboard: 1}, ""]]) {
          p = opening(saved, text);
          assert.equal(p.clipboard.running, false, JSON.stringify(saved));
        }
        // The paste button always reads, and says so when there is no link.
        p.paste();
        same([p.clipboard.running, p.clipboard.quiet], [true, false]);

        // "Open folder" hands a path to the desktop, never an option or a relative name.
        p = panel();
        for (const dest of ["Downloads", "~/Music", "-h", "--version", "", "file:///etc", "https://a.invalid/"]) {
          p.baseOptions = Object.assign({}, p.baseOptions, {dest});
          p.failure = "";
          p.openFolder();
          assert.equal(p.failure, strings("en").absolute, dest);
        }
        same(p.launched, []);
        p.baseOptions = Object.assign({}, p.baseOptions, {dest: "/data/My Music"});
        p.openFolder();
        same(p.launched, [["xdg-open", "/data/My Music"]]);
        """)

    def test_what_the_composer_shows_about_folder_and_sign_in(self):
        run_qml("""
        const shown = (dest, home = "/home/u") => composer("en", {home, options: {dest, mode: "video"}}).shownDest;
        assert.equal(shown("/home/u"), "~");
        assert.equal(shown("/home/u/Music/Live"), "~/Music/Live");
        // Another user's folder that starts with the same letters is not this home.
        assert.equal(shown("/home/user2/Music"), "/home/user2/Music");
        assert.equal(shown("/home/u2"), "/home/u2");
        assert.equal(shown("/data/home/u/x"), "/data/home/u/x");
        assert.equal(shown("/data", ""), "/data");
        for (const none of [undefined, null, ""]) assert.equal(shown(none), "");

        const signIn = options => composer("en", {options: Object.assign({dest: "/d", mode: "video"}, options)}).signIn;
        assert.equal(signIn({}), "");
        // Only the browser's name: the profile, keyring and container stay out of the badge.
        assert.equal(signIn({browser: "firefox:Work profile::Bank"}), "Firefox");
        assert.equal(signIn({browser: "chrome+gnomekeyring:Default"}), "Chrome");
        assert.equal(signIn({browser: "b".repeat(500)}), "B" + "b".repeat(23));
        assert.equal(signIn({browser: 7}), "7");
        assert.equal(signIn({cookies_file: "/secret/cookies.txt"}), "@cookies");
        assert.equal(signIn({browser: "brave", cookies_file: "/secret/cookies.txt"}), "Brave");
        // A browser entry without a name is no browser; the cookies file still counts.
        assert.equal(signIn({browser: ":Default"}), "");
        assert.equal(signIn({browser: ":Default", cookies_file: "/c"}), "@cookies");

        // The folder being typed is kept when the composer is hidden by a sub-page.
        const c = composer("en", {visible: true});
        c.editFolder();
        assert.equal(c.editingFolder, true);
        c.visible = false;
        same([c.editingFolder, c.folder.commits], [false, 1]);
        c.visible = true;
        c.visible = false;
        assert.equal(c.folder.commits, 1);
        """)


if __name__ == "__main__":
    unittest.main()
