from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import toolbox


class Tools(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "links.txt"
        self.path.write_text("https://example.com/a\nhttps://example.com/a\n")
        self.request = dict(action="preview", file=str(self.path), options={"dest":tmp.name})
        listing = patch("batch.jobs.iter_jobs", return_value=[])
        self.listing = listing.start()
        self.addCleanup(listing.stop)
        mock = patch("batch.jobs.dispatch", return_value=["1"])
        self.dispatch = mock.start()
        self.addCleanup(mock.stop)

    def test_changed_file(self):
        result = toolbox.run(self.request)
        self.assertEqual(result["skipped_lines"], [2])
        self.assertEqual(result["sites"], ["example.com"])
        self.request.update(action="enqueue", signature=result["signature"])
        self.path.write_text("https://other.example.org/a")
        with self.assertRaisesRegex(ValueError, "changed"):
            toolbox.run(self.request)
        self.listing.assert_called_once_with()
        self.dispatch.assert_not_called()

    def test_paste_preview_then_queue(self):
        self.request.update(file="", links="https://example.org/b")
        result = toolbox.run(self.request)
        self.request.update(action="enqueue", signature=result["signature"])
        self.assertEqual(toolbox.run(self.request)["ids"], ["1"])
        self.assertEqual(self.dispatch.call_args.kwargs["urls"], ["https://example.org/b"])

    def test_rejects_unconfirmed_credentials(self):
        self.request["options"]["browser"] = "firefox"
        with self.assertRaisesRegex(ValueError, "confirm"):
            toolbox.run(self.request)
        self.dispatch.assert_not_called()
        self.assertEqual(toolbox.run(dict(self.request, allowAuth=True))["accepted"], 1)

    def test_oversize_and_nonregular(self):
        self.path.write_bytes(b" " * (toolbox.LIMIT+1))
        for path in (str(self.path), "/dev/null"):
            with self.assertRaises(ValueError):
                toolbox.run(dict(self.request, file=path))

    def test_disk_and_programs(self):
        self.assertGreater(toolbox.run({"action":"disk","dest":str(self.path.parent)})["free_bytes"], 0)
        with patch("engine.doctor", return_value={}):
            doctor = toolbox.run({"action":"doctor"})
        self.assertTrue(any(row["package"] == "aria2" for row in doctor["packages"]))

    def test_fixed_package_allowlist(self):
        with patch("subprocess.run") as run:
            with self.assertRaises(ValueError):
                toolbox.run({"action":"install", "package":"--help"})
            run.assert_not_called()
            run.return_value.returncode = 0
            toolbox.run({"action":"install", "package":"aria2"})
            self.assertEqual(run.call_args.args[0],
                             ["/usr/bin/pkexec", "/usr/bin/pacman", "-S", "--needed", "--noconfirm", "--", "aria2"])
            run.return_value.returncode = 126
            with self.assertRaisesRegex(ValueError, "cancelled"):
                toolbox.run({"action":"install", "package":"deno"})
