"""Optional Linux Chromium smoke test with an isolated profile and stub queue."""
from pathlib import Path
from urllib.request import Request, urlopen
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from browser import host


def request(url, body=None):
    req = Request(url, None if body is None else json.dumps(body).encode(),
                  {"Content-Type": "application/json"})
    with urlopen(req, timeout=15) as response:
        return json.load(response)["value"]


def check(root):
    shutil.copytree(ROOT / "browser", root / "browser")
    (root / "browser/manifest.json").unlink(missing_ok=True)
    (root / "main.py").write_text("import sys,pathlib\npathlib.Path.home().joinpath('called').write_text(sys.argv[2])\n")
    env = dict(os.environ, HOME=str(root), XDG_CONFIG_HOME=str(root / ".config"),
               XDG_CACHE_HOME=str(root / ".cache"), XDG_DATA_HOME=str(root / ".local/share"))
    subprocess.run([sys.executable, str(root / "browser/host.py"), "install", "chromium"], check=True, env=env)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}/session"
    driver = subprocess.Popen(["chromedriver", f"--port={port}"], env=env, stdout=subprocess.DEVNULL)
    session = None
    try:
        time.sleep(1)
        args = ["--headless=new", "--disable-background-networking", "--no-first-run", "--disable-sync",
                f"--user-data-dir={root}/.config/chromium", f"--load-extension={root}/browser"]
        capabilities = {"browserName":"chrome", "goog:chromeOptions":{"binary":shutil.which("chromium"), "args":args}}
        session = url + "/" + request(url, {"capabilities":{"alwaysMatch":capabilities}})["sessionId"]
        request(session+"/url", {"url":host.origin() + "popup.html"})
        assert request(session+"/title") == "Omarchy Downloads"
        result = request(session+"/execute/async", {"args":[], "script":"""
          const done=arguments[0];
          chrome.runtime.sendNativeMessage('madn.ytdlp',{mode:'video',url:'https://example.invalid/test'})
            .then(done).catch(e=>done(String(e)));
        """})
        assert result == {"ok":True}, result
        assert (root / "called").read_text() == "https://example.invalid/test"
        print("Chromium popup and native host passed")
    finally:
        if session:
            urlopen(Request(session, method="DELETE"), timeout=10).close()
        driver.terminate()
        driver.wait(timeout=10)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check(Path(temp))
