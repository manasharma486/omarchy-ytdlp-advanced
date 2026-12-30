"""Edge cases of the batch card under the composer, run in Node (see test_robust_composer_qml)."""
import unittest

from test_robust_composer_qml import NODE, run_qml


def batch_card():
    """JavaScript that builds a BatchCard with a stand-in helper process and text field."""
    return """
    function batch(links, extra = {}) {
      const helper = {running: false, payload: "", context: "", operation: "", stdinEnabled: false};
      const debounce = timer();
      const minimum = {text: ""};
      const card = load("BatchCard.qml", Object.assign({catalog: catalogOf("en"), links, file: "", active: true,
        options: {mode: "video", dest: "/home/u/Downloads"}, helper, debounce, minimum}, extra));
      const fire = member(card.source_, "id: debounce", "onTriggered");
      // The debounce timer goes off: its handler decides what runs.
      card.tick = () => { debounce.running = false; card.exec_(fire.replace(/\\brestart\\(\\)/g, "debounce.restart()")); };
      // The helper answers and exits.
      card.answer = reply => {
        assert.equal(helper.running, true, "no request is running");
        helper.running = false;
        card.received(typeof reply === "string" ? reply : JSON.stringify(reply), helper.operation, helper.context);
        card.settle_();
      };
      card.request = () => JSON.parse(helper.payload);
      card.preview = reply => { card.tick(); assert.equal(helper.operation, "preview"); card.answer(reply); };
      card.helper = helper; card.debounce = debounce; card.minimum = minimum;
      card.plan();
      return card;
    }
    const ok = (accepted, more = {}) => Object.assign({dry_run: true, accepted, signature: "sig-" + accepted,
      skipped_lines: [], free_bytes: 5e9}, more);
    """


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class BatchCard(unittest.TestCase):
    def test_only_the_current_preview_can_be_queued(self):
        run_qml(batch_card() + """
        const card = batch(["https://a.invalid/1", "https://a.invalid/2"]);
        assert.equal(card.wanted, true);
        assert.equal(card.canSubmit, false);
        card.submit();
        assert.equal(card.helper.running, false);
        card.preview(ok(2));
        same([card.readyCount, card.canSubmit, card.primaryLabel], [2, true, "Download 2"]);
        same(card.request().links, "https://a.invalid/1\\nhttps://a.invalid/2");

        // The links change while a new preview is on its way: nothing can be queued meanwhile.
        card.links = ["https://a.invalid/1", "https://a.invalid/3"];
        same([card.readyCount, card.canSubmit, card.current, card.primaryLabel], [0, false, false, ""]);
        card.submit();
        assert.equal(card.helper.running, false);
        card.tick();
        const first = card.request();
        // They change again before the answer: the answer is for a batch that is gone.
        card.links = ["https://a.invalid/9"];
        card.answer(ok(2));
        same([card.current, card.readyCount, card.canSubmit], [false, 0, false]);
        assert.equal(card.debounce.running, true);
        // Nor does a late refusal or error say anything about the links that are there now.
        card.tick();
        card.links = ["https://a.invalid/8", "https://a.invalid/9"];
        card.answer({error: "Line 1: Private addresses are not allowed"});
        same([card.refused, card.problem, card.wanted], [{}, "", true]);
        card.tick();
        card.links = ["https://a.invalid/9"];
        card.answer({error: "The file could not be read"});
        same([card.problem, card.wanted, card.freeBytes], ["", true, null]);
        card.preview(ok(1));
        assert.equal(card.request().links, "https://a.invalid/9");
        assert.equal(card.canSubmit, true);

        // Queueing sends what was previewed, with that preview's signature.
        card.submit();
        const sent = card.request();
        same([sent.action, sent.signature, sent.links, sent.duplicates, sent.allowAuth],
             ["enqueue", "sig-1", "https://a.invalid/9", false, false]);
        // A second click while it runs starts nothing.
        const payload = card.helper.payload;
        card.submit();
        assert.equal(card.helper.payload, payload);
        card.answer({accepted: 1});
        same(card.said("submitted"), [[1]]);
        """)

    def test_preview_without_signature_or_dry_run_is_not_queueable(self):
        run_qml(batch_card() + """
        for (const reply of [ok(2, {signature: ""}), ok(2, {signature: undefined}), ok(2, {dry_run: false}),
                             ok(2, {dry_run: "true"}), ok(0), [], {accepted: 2}]) {
          const card = batch(["https://a.invalid/1", "https://a.invalid/2"]);
          card.preview(reply);
          assert.equal(card.canSubmit, false, JSON.stringify(reply));
          card.submit();
          assert.equal(card.helper.running, false, JSON.stringify(reply));
        }
        // Not ready (an invalid option) or off screen: no preview and no queueing, even with a result.
        for (const off of ["ready", "active"]) {
          const card = batch(["https://a.invalid/1", "https://a.invalid/2"]);
          card.preview(ok(2));
          card[off] = false;
          assert.equal(card.canSubmit, false, off);
          card.submit();
          assert.equal(card.helper.running, false, off);
          const idle = batch(["https://a.invalid/1", "https://a.invalid/2"], {[off]: false});
          assert.equal(idle.wanted, false, off);
          assert.equal(idle.debounce.running, false, off);
        }
        """)

    def test_broken_replies_become_a_problem_and_do_not_loop(self):
        run_qml(batch_card() + """
        for (const reply of ["", "not json", "null", "12", '"text"', "{\\"accepted\\": 2", "<html>"]) {
          const card = batch(["https://a.invalid/1", "https://a.invalid/2"]);
          card.preview(reply);
          assert.equal(card.problem, strings("en")["batch.invalidReply"], reply);
          assert.equal(card.canSubmit, false, reply);
          // The same request is not sent again and again: only the free space is asked once.
          assert.equal(card.wanted, false, reply);
          card.tick();
          assert.equal(card.helper.operation, "disk", reply);
          same(card.request(), {dest: "/home/u/Downloads", action: "disk"});
          card.answer({free_bytes: 123});
          assert.equal(card.freeBytes, 123);
          assert.equal(card.debounce.running, false, reply);
          // A change of the batch clears the problem and tries again.
          card.links = ["https://a.invalid/3", "https://a.invalid/4"];
          assert.equal(card.problem, "");
          assert.equal(card.wanted, true);
        }
        // A failed queueing is reported to the panel; the preview is taken again before a retry.
        const card = batch(["https://a.invalid/1", "https://a.invalid/2"]);
        card.preview(ok(2));
        card.submit();
        card.answer({error: "Queue is full"});
        same(card.said("failure"), [["Queue is full"]]);
        same(card.said("submitted"), []);
        assert.equal(card.canSubmit, false);
        assert.equal(card.debounce.running, true);
        // Nothing is queued on the strength of the old preview.
        card.submit();
        assert.equal(card.helper.running, false);
        card.preview(ok(2));
        card.submit();
        card.answer("garbage");
        same(card.said("failure")[1], [strings("en")["batch.invalidReply"]]);
        same(card.said("submitted"), []);
        """)

    def test_refused_lines_are_left_out_one_by_one(self):
        run_qml(batch_card() + """
        const links = ["https://a.invalid/0", "https://bad.invalid/1", "https://a.invalid/2", "https://bad.invalid/3",
                       "https://a.invalid/4"];
        const card = batch(links);
        card.preview({error: "Line 2: Private addresses are not allowed"});
        same(card.refused, {1: "Private addresses are not allowed"});
        assert.equal(card.problem, "");
        // Line numbers count what was sent: after the first refusal, line 3 is the fourth link.
        card.preview({error: "Line 3: Not a link"});
        same(Object.keys(card.refused), ["1", "3"]);
        assert.equal(card.tick(), undefined);
        same(card.request().links.split("\\n"), [links[0], links[2], links[4]]);
        card.answer(ok(2, {skipped_lines: [3]}));
        same(card.marks, ["new", "invalid", "new", "invalid", "duplicate"]);
        same([card.invalidCount, card.duplicateCount, card.readyCount], [2, 1, 2]);

        // A line that was never sent cannot be refused: that is a problem with the reply.
        for (const error of ["Line 0: x", "Line 6: x", "Line 99999999999999999999: x", "Line -1: x", "Line 1.5: x"]) {
          const odd = batch(links);
          odd.preview({error});
          same(odd.refused, {}, error);
          assert.equal(odd.problem, error);
        }
        // A file's lines are not listed here, so its refusal is shown as it is.
        const file = batch([], {file: "~/list.txt"});
        file.preview({error: "Line 2: Not a link"});
        same([file.refused, file.problem], [{}, "Line 2: Not a link"]);

        // At most twenty refusals are followed; then the helper's answer stands as the problem.
        const many = batch(Array.from({length: 40}, (unused, at) => "https://bad.invalid/" + at));
        let rounds = 0;
        while (many.problem === "" && rounds < 60) { many.preview({error: "Line 1: Refused"}); rounds++; }
        assert.equal(rounds, 21);
        assert.equal(Object.keys(many.refused).length, 20);
        assert.equal(many.problem, "Line 1: Refused");
        // New links start with a clean slate.
        many.links = ["https://a.invalid/1", "https://a.invalid/2"];
        same([many.refused, many.problem], [{}, ""]);
        """)

    def test_links_that_would_split_a_line_are_never_sent(self):
        run_qml(batch_card() + """
        const bad = ["https://a.invalid/x\\ny", "https://a.invalid/x\\ty", "https://a.invalid/x y", "https://a.invalid/x\\u2028y",
                     "https://a.invalid/x\\u0085y", "https://a.invalid/\\u0000", "https://a.invalid/\\u007f", "https://a.invalid/x\\r"];
        const card = batch(["https://a.invalid/ok"].concat(bad, ["https://a.invalid/also"]));
        card.preview(ok(2));
        same(card.request().links, "https://a.invalid/ok\\nhttps://a.invalid/also");
        same(card.marks, ["new"].concat(bad.map(() => "invalid"), ["new"]));
        assert.equal(card.invalidCount, bad.length);
        // Nothing but such links: no request at all.
        const none = batch(bad);
        same([none.hasInput, none.wanted, none.debounce.running, none.canSubmit], [false, false, false, false]);
        none.tick();
        assert.equal(none.helper.running, false);
        same(none.marks, bad.map(() => "invalid"));
        """)

    def test_sign_in_options_need_a_fresh_confirmation(self):
        run_qml(batch_card() + """
        const links = ["https://a.invalid/1", "https://a.invalid/2"];
        for (const [key, value] of [["browser", "firefox"], ["cookies_file", "/c.txt"], ["proxy", "socks5://p.invalid"],
                                    ["referer", "https://r.invalid"], ["headers", {"X-A": "1"}]]) {
          const card = batch(links, {options: {mode: "video", dest: "/d", [key]: value}});
          same([card.gated, card.wanted, card.debounce.running], [true, false, false], key);
          card.tick();
          assert.equal(card.helper.running, false, key);
          card.allowAuth = true;
          assert.equal(card.wanted, true, key);
          card.preview(ok(2));
          assert.equal(card.request().allowAuth, true);
          assert.equal(card.canSubmit, true, key);
          // Another option, or other links: the confirmation is withdrawn and with it the preview.
          card.options = {mode: "audio", dest: "/d", [key]: value};
          same([card.allowAuth, card.canSubmit, card.wanted], [false, false, false], key);
          card.allowAuth = true;
          card.preview(ok(2));
          card.links = links.concat(["https://a.invalid/3"]);
          same([card.allowAuth, card.canSubmit], [false, false], key);
        }
        // Empty headers and empty strings are not sign-in settings.
        const plain = batch(links, {options: {mode: "video", dest: "/d", headers: {}, browser: "", proxy: ""}});
        assert.equal(plain.gated, false);
        // "Queue duplicates too" belongs to the links it was chosen for.
        plain.preview(ok(1, {skipped_lines: [2]}));
        plain.duplicates = true;
        plain.preview(ok(2));
        assert.equal(plain.request().duplicates, true);
        plain.links = ["https://b.invalid/1", "https://b.invalid/2"];
        assert.equal(plain.duplicates, false);
        """)

    def test_sign_in_details_in_a_link_are_not_shown(self):
        run_qml("""
        const source = read("BatchCard.qml");
        const text = /text: (line\\.modelData\\.replace\\([^\\n]*)/.exec(source)[1];
        const shown = link => vm.runInNewContext(text, {line: {modelData: link}});
        for (const [link, wanted] of [
          ["https://name:secret@a.invalid/x", "•••@a.invalid/x"],
          ["HTTP://name@a.invalid", "•••@a.invalid"],
          ["https://:secret@a.invalid/x?y=1", "•••@a.invalid/x?y=1"],
          // The host starts after the last "@": a password may hold one.
          ["https://name:se@cret@a.invalid/x", "•••@a.invalid/x"],
          ["https://name:p@ss@w@rd@a.invalid", "•••@a.invalid"],
          // An "@" after the host is part of the address and stays.
          ["https://a.invalid/@channel", "a.invalid/@channel"],
          ["https://a.invalid/x?mail=a@b.invalid", "a.invalid/x?mail=a@b.invalid"],
          ["https://a.invalid#a@b", "a.invalid#a@b"],
          ["https://a.invalid/p/@a@b", "a.invalid/p/@a@b"],
        ]) {
          assert.equal(shown(link), wanted, link);
          assert.ok(!shown(link).includes("secret") && !/se@cret|ss@w/.test(shown(link)), link);
        }
        """)


if __name__ == "__main__":
    unittest.main()
