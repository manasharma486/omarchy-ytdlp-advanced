"""Exercise an extracted release in a disposable profile without a live desktop."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def check(root):
    manifest = json.loads((root / "manifest.json").read_text())
    assert manifest["id"] == "madn.ytdlp"
    for entry in manifest["entryPoints"].values():
        assert (root / entry).is_file(), entry
    assert not any(path.is_symlink() for path in root.rglob("*"))
    assert os.access(root / "browser/host.py", os.X_OK)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        env = dict(HOME=tmp, PATH=os.defpath, PYTHONDONTWRITEBYTECODE="1",
                   XDG_STATE_HOME=str(home / "state"), XDG_CONFIG_HOME=str(home / "config"),
                   XDG_CACHE_HOME=str(home / "cache"), XDG_DATA_HOME=str(home / "data"))

        def invoke(script, *args, payload=None):
            proc = subprocess.run([sys.executable, script, *args], cwd=root,
                                  env=env, input=json.dumps(payload) if payload else "",
                                  text=True, capture_output=True, timeout=20)
            if proc.returncode:
                raise RuntimeError(proc.stderr or proc.stdout)
            return json.loads(proc.stdout.splitlines()[-1])

        assert invoke("main.py", "list") == []
        assert invoke("-I", "-S", "json_command.py", "main.py", "list") == []
        # Test registration in a disposable copy, keeping the release tree pristine.
        browser = home / "browser"
        shutil.copytree(root / "browser", browser)
        setup = [sys.executable, str(browser / "host.py"), "install", "chromium"]
        run = subprocess.run(setup, env=env, capture_output=True, text=True, check=True, timeout=10)
        registration = Path(run.stdout.strip())
        assert registration == home / "config/chromium/NativeMessagingHosts/madn.ytdlp.json"
        assert json.loads(registration.read_text())["path"] == str(browser / "host.py")
        registration.write_text("unrelated registration")
        conflict = subprocess.run(setup, env=env, capture_output=True, timeout=10)
        assert conflict.returncode and registration.read_text() == "unrelated registration"
        presets = invoke("extras.py", "presets")
        assert {"Songs", "Videos", "Private Songs", "Private Videos"} <= presets.keys()
        assert not presets["Songs"].get("browser")
        assert presets["Private Videos"]["browser"] == "chromium"

        # Run the shipped entry points without any optional client libraries or account.
        source = home / "tracks.csv"
        source.write_text("title,artist,duration_ms\nField Notes,Example,72000\n", encoding="utf8")
        session = invoke("transfer.py", payload={"action": "import", "network": False, "own": True,
                         "source": {"kind": "file", "value": str(source)}})
        assert session["count"] == 1, session
        target = home / "tracks.json"
        invoke("transfer.py", payload={"action": "export", "session": session["session"],
                                      "format": "json", "dest": str(target)})
        assert "Field Notes" in target.read_text()
        media = home / "media"
        media.mkdir()
        (media / "01.mp4").write_bytes(b"test fixture")
        (media / "01.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")
        (media / "secret.txt").write_text("unrelated")
        archive = home / "media.zip"
        invoke("archive.py", payload={"action": "zip", "source": str(media), "dest": str(archive),
                                     "authorized": True, "sidecars": True})
        with zipfile.ZipFile(archive) as bundle:
            assert {Path(n).name for n in bundle.namelist()} == {"01.mp4", "01.srt"}
            assert bundle.testzip() is None
        assert (media / "01.mp4").read_bytes() == b"test fixture"
        print("Verified packaged plugin", manifest["version"])


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
