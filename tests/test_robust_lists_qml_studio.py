"""Edge cases of Studio: which model may translate, and the cue editor's own rules.

studio.py is called directly; Studio.qml's editor functions run in Node around stand-in fields
(see test_robust_lists_qml.py for the harness).
"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import studio
from test_robust_lists_qml import LANGUAGES, NODE, block, blocks, catalog, code, function, getters, read, run_js


def studio_script():
    """Studio.qml's cue editor as a Node script around stand-in fields."""
    source = code(read("Studio"))
    derived = ("editing", "speech", "normalization", "hasCue", "offset", "hits")
    names = ("t", "fail", "fileName", "clock", "parse", "show", "commit", "seek", "insertCue", "removeCue")
    return """
    var mode = "editor", rows = [], index = 0, dirty = false, copyNumber = 1, problem = "", failures = [];
    const entry = () => ({text: "", forceActiveFocus() {}, clear() { this.text = ""; }});
    const input = entry(), start = entry(), end = entry(), line = entry(), search = entry(), shift = entry();
    const format = {value: "srt"};
    function failure(message) { failures.push(message); }
    %s
    %s
    """ % (getters(source, derived), "".join(function(source, name) for name in names))


class StudioTranslation(unittest.TestCase):
    """Translating to English needs a multilingual model; an English-only one is refused before anything runs."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.media = self.home / "talk.mp3"
        self.media.write_bytes(b"ID3")

    def request(self, model, **fields):
        path = self.home / model
        if not path.exists() and not path.is_symlink():
            path.write_bytes(b"ggml")
        return {"mode": "speech", "model": str(path), "source": str(self.media),
                "output": str(self.home / "out.srt"), "language": "de", "translate": True, **fields}

    def test_english_only_models_cannot_translate(self):
        for name in ("ggml-base.en.bin", "ggml-tiny.en.bin", "GGML-SMALL.EN.BIN", "ggml-medium.en-q5_0.bin",
                     "ggml-base.en-q5_1.bin", "ggml-small.en-tdrz.bin", "ggml-tiny.en-q8_0.bin", "custom.en.gguf"):
            with self.subTest(model=name), patch("studio.captions.transcribe") as transcribe:
                with self.assertRaisesRegex(ValueError, "multilingual"):
                    studio.run(self.request(name))
                transcribe.assert_not_called()
                self.assertFalse((self.home / "out.srt").exists())

    def test_a_link_to_an_english_only_model_cannot_translate_either(self):
        (self.home / "ggml-base.en.bin").write_bytes(b"ggml")
        os.symlink(self.home / "ggml-base.en.bin", self.home / "current.bin")
        with patch("studio.captions.transcribe") as transcribe:
            with self.assertRaisesRegex(ValueError, "multilingual"):
                studio.run(self.request("current.bin"))
            transcribe.assert_not_called()
            # A dangling link is no model at all.
            os.symlink(self.home / "gone.bin", self.home / "dangling.bin")
            with self.assertRaisesRegex(ValueError, "not found"):
                studio.run(self.request("dangling.bin"))
            transcribe.assert_not_called()

    def test_multilingual_models_translate_and_english_only_ones_still_transcribe(self):
        for name in ("ggml-base.bin", "ggml-large-v3.bin", "ggml-large-v3-turbo-q5_0.bin", "ggml-medium.bin",
                     "siren.bin", "ggml-small.env.bin", "men.bin", "ggml.entry.bin"):
            with self.subTest(model=name), patch("studio.captions.transcribe") as transcribe:
                self.assertEqual(studio.run(self.request(name)), {"path": str(self.home / "out.srt")})
                self.assertEqual(transcribe.call_args.args[-2:], ("de", True))
        with patch("studio.captions.transcribe") as transcribe:
            studio.run(self.request("ggml-base.en.bin", translate=False, language="en"))
            self.assertEqual(transcribe.call_args.args[-2:], ("en", False))

    def test_translate_is_only_on_for_a_real_true(self):
        # Anything but JSON `true` leaves translation off, so no value can switch it on by accident
        # and an English-only model stays usable.
        for value in ("true", 1, "yes", [True], {"on": True}, None, 0, ""):
            with self.subTest(value=value), patch("studio.captions.transcribe") as transcribe:
                studio.run(self.request("ggml-base.en.bin", translate=value))
                self.assertIs(transcribe.call_args.args[-1], False)

    def test_language_and_output_are_checked_before_the_model_runs(self):
        with patch("studio.captions.transcribe") as transcribe:
            for language in ("EN", "english", "e", "en-US", "de ", "--help", 5, ["de"], "a1"):
                with self.subTest(language=language), self.assertRaisesRegex(ValueError, "language code"):
                    studio.run(self.request("ggml-base.bin", language=language))
            for output in ("out.vtt", "out.txt", "out", "out.srt.exe"):
                with self.subTest(output=output), self.assertRaisesRegex(ValueError, r"\.srt"):
                    studio.run(self.request("ggml-base.bin", output=str(self.home / output)))
            # An existing file is never replaced, also through a link.
            (self.home / "kept.srt").write_text("mine")
            os.symlink(self.home / "kept.srt", self.home / "alias.srt")
            for output in ("kept.srt", "alias.srt"):
                with self.subTest(output=output), self.assertRaisesRegex(ValueError, "new filename"):
                    studio.run(self.request("ggml-base.bin", output=str(self.home / output)))
            transcribe.assert_not_called()
            self.assertEqual((self.home / "kept.srt").read_text(), "mine")
            # No language means automatic detection.
            for language in ("", None):
                studio.run(self.request("ggml-base.bin", language=language))
                self.assertEqual(transcribe.call_args.args[-2], "auto")

    def test_the_panel_sends_the_switch_as_a_boolean_and_only_for_speech(self):
        source = code(read("Studio"))
        self.assertIn("property bool translate: false", source)
        run = block(source, "function run(load)")
        self.assertIn("if (speech) Object.assign(request, {model: modelFile.text, language: language.text.trim(), translate})", run)
        self.assertEqual(source.count("translate})"), 1)
        # The hint about needing a multilingual model shows exactly while the switch is on.
        hint = [body for body in blocks(source, r"(?<![A-Za-z])Label \{") if 'root.t("TranslateHint")' in body]
        self.assertEqual(len(hint), 1)
        self.assertIn("visible: root.speech && root.translate", hint[0])
        for language in LANGUAGES:
            with self.subTest(language=language):
                self.assertTrue(catalog(language)["studioTranslateHint"].strip())


@unittest.skipUnless(NODE, "Node is required to exercise QML JavaScript")
class StudioEditor(unittest.TestCase):
    def test_timestamps_round_trip_up_to_the_editor_limit(self):
        self.assertEqual(studio.MAX_TIME, 359_999_999)
        run_js(studio_script() + """
        for (const ms of [0, 1, 999, 1000, 59999, 3600000, 86399999, %d]) assert.equal(parse(clock(ms)), ms, String(ms));
        assert.equal(clock(-5), "00:00:00.000");
        assert.equal(clock(%d), "99:59:59.999");
        assert.equal(parse("00:00:01,500"), 1500);            // SubRip's comma
        for (const text of ["", "0:00:01.000", "00:60:00.000", "00:00:60.000", "00:00:01.5", "00:00:01", "100:00:00.000",
                            "aa:bb:cc.ddd", " 00:00:01.000", "00:00:01.000 ", "-0:00:01.000", "00:00:01.0000"])
          assert.equal(parse(text), -1, text);
        """ % (studio.MAX_TIME, studio.MAX_TIME))

    def test_a_cue_is_only_taken_when_it_is_valid(self):
        run_js(studio_script() + """
        rows = [[1000, 2000, "one"], [2000, 3000, "two"], [3000, 4000, "Three ONE"]];
        show(0);
        assert.deepEqual([start.text, end.text, line.text], ["00:00:01.000", "00:00:02.000", "one"]);
        // Untouched: nothing is rewritten and nothing counts as edited.
        const untouched = rows;
        assert.equal(commit(), true);
        assert.ok(rows === untouched && !dirty);
        for (const [a, b, text] of [["00:00:02.000", "00:00:02.000", "x"], ["00:00:03.000", "00:00:02.000", "x"],
                                    ["bad", "00:00:02.000", "x"], ["00:00:01.000", "", "x"], ["00:00:01.000", "00:00:02.000", "   "]]) {
          start.text = a; end.text = b; line.text = text;
          assert.equal(commit(), false);
          assert.ok(rows === untouched && !dirty);
        }
        assert.equal(failures.length, 5);
        assert.ok(failures.every(message => message === strings["studioBadTime"]));
        // A bad cue keeps the user on it: searching on does not move away.
        seek(1);
        assert.equal(index, 0);
        start.text = "00:00:01.250"; end.text = "00:00:02.000"; line.text = "  uno  ";
        assert.equal(commit(), true);
        assert.deepEqual(rows[0], [1250, 2000, "uno"]);
        assert.ok(dirty && untouched[0][2] === "one");       // the old list is not edited in place
        """)

    def test_search_wraps_and_the_cue_count_is_bounded(self):
        run_js(studio_script() + """
        rows = [[1000, 2000, "one"], [2000, 3000, "two"], [3000, 4000, "Three ONE"]];
        show(0);
        search.text = "  ONE ";
        assert.deepEqual(hits, [0, 2]);
        seek(1); assert.equal(index, 2);
        seek(1); assert.equal(index, 0);
        seek(-1); assert.equal(index, 2);
        // The cue on screen no longer matches: the next step goes to the first hit.
        show(1);
        seek(1); assert.equal(index, 0);
        search.text = "nothing";
        seek(1); assert.equal(index, 0);
        search.text = "";
        // Removing the last cue of the list keeps a valid cue on screen.
        show(2);
        removeCue();
        assert.deepEqual([rows.length, index, line.text], [2, 1, "two"]);
        // A new cue starts where the current one ends and waits for its text.
        insertCue();
        assert.deepEqual([rows.length, index, rows[2].slice(0, 2), line.text], [3, 2, [3000, 5000], ""]);
        // Empty text is not accepted, so a forgotten new cue cannot be saved or multiplied.
        failures = [];
        insertCue();
        assert.deepEqual([rows.length, failures], [3, [strings["studioBadTime"]]]);
        // At the limit the editor refuses, as studio.py would.
        line.text = "three";
        rows = Array.from({length: %d}, (unused, at) => [at * 10, at * 10 + 5, "cue"]);
        show(5);
        failures = [];
        insertCue();
        assert.deepEqual([rows.length, failures], [%d, [strings["studioLimit"]]]);
        """ % (studio.MAX_CUES, studio.MAX_CUES))

    def test_suggested_file_names(self):
        run_js(studio_script() + """
        const named = (path, as, extension, copy) => { input.text = path; mode = as; format.value = extension; copyNumber = copy || 1; return fileName(); };
        assert.equal(named("~/Videos/talk.en.vtt", "editor", "srt"), "~/Videos/talk.en.edited.srt");
        assert.equal(named("/v/talk.mp4", "speech", "srt"), "/v/talk.speech.srt");
        assert.equal(named("/v/talk.mp3", "normalize", "opus", 3), "/v/talk.normalized.3.opus");
        assert.equal(named("/v/talk.mkv", "embed", "mkv"), "/v/talk.captioned.mkv");
        // A dot in a folder name is not an extension, and a name without one keeps all of itself.
        assert.equal(named("/v/season.1/talk", "speech", "srt"), "/v/season.1/talk.speech.srt");
        assert.equal(named("  /v/a b.wav  ", "normalize", "flac"), "/v/a b.normalized.flac");
        // The suggestion is never the source itself, so "existing files are protected" cannot hit it.
        for (const path of ["/v/talk.srt", "/v/talk.edited.srt"]) assert.notEqual(named(path, "editor", "srt"), path);
        assert.equal(named("   ", "editor", "srt"), "");
        """)


if __name__ == "__main__":
    unittest.main()
