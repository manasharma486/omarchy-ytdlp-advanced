"""Offline signature checks with official yt-dlp release metadata, without executables."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import engine

# https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.12/SHA2-256SUMS and .sig
SUMS = b"""64dc23fcd1838b1c085d20b4e60c63add7d8847f93348f58f28dc91ddf9a07cf  yt-dlp
4ecf269cf8d492df9a1e5c8b52658a2b531bb18cb7739045229707fa3d8c76b6  yt-dlp.exe
8376e3b29d340851a8e17fe1d061dc78c9e9ff137f0e3bc21581105039acec25  yt-dlp.tar.gz
3d672ebda85418e572033f6239c9f93f1c93b0db4f85460a84e62333e3e2a229  yt-dlp_arm64.exe
57fb976d662123be366065e364f0f4a8924007c2988c7b1ca3b309201333cc7a  yt-dlp_linux
37490532c844b62736f0625b355ef7af7f9006ffc7a7fcb51a4a0edd07294367  yt-dlp_linux.zip
13bfe554bc33a4c476a57f95484ddc3003a67d57381002ce2193005b84cbb81a  yt-dlp_linux_aarch64
e8d0d7891d24b558aa8d99bcd159b0bc9673c07c85c3fb3ba492df8ebae08d16  yt-dlp_linux_aarch64.zip
ae920825cc2b69037fc362721f50d004a197aafd9a6ed06fe2ef6e7dc0920c72  yt-dlp_linux_armv7l.zip
1f5896e8d8f6a29c97ce1b9831923284cbe852d086a52b9d7286065e5bbed619  yt-dlp_macos
29148ce37b511c90c7df1972b0c42746b20eef22dfc307224a1364ca3b5e1991  yt-dlp_macos.zip
ef3fa2279d4376927febe79aecae088d51b5ee45497c026f7cde650d3f0afbdc  yt-dlp_musllinux
89b0837c112fc0edce8a4974a908b962215f3e5b4af0a168429203e4a26435e1  yt-dlp_musllinux.zip
d9378bb91b2c318c166a5779cddc18a2e388652d8153d651726153e2635cbc7e  yt-dlp_musllinux_aarch64
b440102989ccded30b1bcad18d29f5cec521c1f03af9abeb5480090e254f2d31  yt-dlp_musllinux_aarch64.zip
838224680e56894d2873fad6441c29a6f52641d96f7ecfd03dd3c799be53a9d7  yt-dlp_win.zip
90c1380673d50cf1e5d864328e04036c2199d08ea4205a165ddb386fa9364e1f  yt-dlp_win_arm64.zip
20159f662f2f3b7a3d5571df665a67bb3364aef3a356874d83cb218e93671c2d  yt-dlp_win_x86.zip
297e4b4e86a1b7fe35c154b1391e99bca7e3025b7dd96afa9fca794389acc863  yt-dlp_x86.exe
"""
SIGNATURE = base64.b64decode(
    b"iQIzBAABCgAdFiEErAy75oSNaoc0ZK9OV89lkztadYEFAmsd47oACgkQV89lkztadYFNrBAAmqy5zo+o"
    b"XzIkxxFNiABQ80HRJLh9IgrVGuwjBKNH9Tkyd7eqPxJMAx8Y+Y708T/j4CeNB+M3R8YAOOVzUj1MN6BA"
    b"QY4OrcwprX2dzxTL7zWqMHY2M6Zz5A+sf27bc3EMDLrI7Kc1yACFHr1j1dWXGl/yxhMlvncwHRhpOd7j"
    b"AVP2Lz0HUxwLsW6i12dV1vg+Ep7bfSD0XR6IEMocMFchIaEvaih9G9L3DnWonQU88Yhq73q5/WACao7j"
    b"sfvoGjrJ0usAvAWNq8ph7L4s40RjZtdVzpo8q3AKxbktEMvJiusahaEtGFU9/EQcKUv13YzFiQRYNgiy"
    b"wQx0iufdvIy5k5fOYL+TXiyMuc3lIVZ60uU9yVgLxc83dU3rZG0KWLl2WqZn9VJNK5FW26dYtJh4QohF"
    b"i+1qtQbmSVnUXvHoB296dPUaialRRL5duIju2qfizJV9PvXdlCKCidbrkByRD4wUC9mcwBVRrXdy6kSN"
    b"j5xiQd5tSkF7SqMM75hu6csjaQaBW2OK9ut5q0SrPluD2lQ+cTjfXlQlTRheUSDWr/ILsOg4rAqmw/lk"
    b"rJJpBpTjCmWyH7g1iA55sVRCfnXzaC1Y9vld9/1nFY1Cf4BJ3U+fnrdBCYe77HDjJcfHjH/FIuUsKeCe"
    b"3pCwuKFvoObDc++aEhq3fDUNDTUGV5Lxrfk="
)


class EngineTrustTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, HOME=tmp.name, XDG_STATE_HOME=tmp.name, GNUPGHOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)

    @unittest.skipUnless(Path("/usr/bin/gpgv").is_file(), "gpgv required for real signatures")
    def test_real_signature_and_tamper_detection(self):
        with patch("engine._fetch", side_effect=[SUMS, SIGNATURE]) as fetch:
            self.assertEqual(engine._release("stable")["sha256"], SUMS[:64].decode())
        self.assertEqual(fetch.call_args.args[0], fetch.call_args_list[0].args[0] + ".sig")
        for sums, sig in ((SUMS + b" ", SIGNATURE), (SUMS, SIGNATURE[:-1]), (SUMS, b"unsigned")):
            with self.assertRaisesRegex(ValueError, "Untrusted"):
                engine._verify_signature(sums, sig)
        self.assertFalse(list(Path(os.environ["GNUPGHOME"]).iterdir()))

    def test_no_download_or_state_change_if_verifier_is_missing(self):
        for channel in (*engine.REPOS, "pinned"):
            with (self.subTest(channel=channel),
                  patch("engine._fetch", side_effect=[SUMS, SIGNATURE]) as fetch,
                  patch("engine.subprocess.run", side_effect=FileNotFoundError()),
                  self.assertRaisesRegex(ValueError, "gnupg")):
                args = {"version": "2026.12.12"} if channel == "pinned" else {}
                engine.install(channel, sha256=SUMS[:64].decode(), **args)
            self.assertEqual(fetch.call_count, 2)
            self.assertFalse(engine._root().exists())

    def test_fail_closed_on_bad_status_signer_algorithm_and_timeout(self):
        status = f"[GNUPG:] VALIDSIG {engine.SIGNER} date 1 0 4 0 1 10 00".encode()
        for code, output in [(1, status), (0, b""), (0, status + b"\n" + status),
                             (0, status.replace(engine.SIGNER.encode(), b"OTHER")),
                             (0, status.replace(b"10 00", b"2 00"))]:
            result = subprocess.CompletedProcess([], code, output)
            with patch("engine.subprocess.run", return_value=result), self.assertRaisesRegex(ValueError, "Untrusted"):
                engine._verify_signature(SUMS, SIGNATURE)
        with (patch("engine.subprocess.run", side_effect=subprocess.TimeoutExpired("gpgv", 10)),
              self.assertRaisesRegex(ValueError, "timed out")):
            engine._verify_signature(SUMS, SIGNATURE)

    def test_unsigned_legacy_records_cannot_run_or_roll_back(self):
        content = b"legacy"
        digest = hashlib.sha256(content).hexdigest()
        record = {"version": "2026.01.01", "sha256": digest, "source": "nightly"}
        with engine._edit() as state:
            state["nightly"] = {"current": record, "previous": record, "auto": True}
        path = engine._root() / digest / "yt-dlp"
        path.parent.mkdir()
        path.write_bytes(content)
        path.chmod(0o700)
        with self.assertRaisesRegex(ValueError, "Reinstall"):
            engine.resolve("nightly")
        with self.assertRaisesRegex(ValueError, "Reinstall"):
            engine.rollback("nightly")
        with patch("engine._fetch", side_effect=[SUMS, OSError("missing signature")]):
            self.assertFalse(engine.update_all()["ok"])
        self.assertEqual(engine._state()["nightly"]["current"], record)
        self.assertEqual(path.read_bytes(), content)
