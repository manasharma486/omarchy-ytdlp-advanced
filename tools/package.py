"""Create a deterministic installable archive from a committed release."""
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile


def git(*args):
    return subprocess.check_output(["git", *args])


def main():
    tag = "v" + json.loads(git("show", "HEAD:manifest.json"))["version"]
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag) or (sys.argv[1:] and sys.argv[1:] != [tag]):
        sys.exit("Manifest version must match tag")
    names = git("ls-tree", "-r", "--name-only", "HEAD").decode().splitlines()
    # Marketplace discovery counts manifests both at root and one directory below.
    manifests = [path for path in names if re.fullmatch(r"(?:[^/]+/)?manifest\.json", path, re.I)]
    if manifests != ["manifest.json"]:
        sys.exit(f"Expected only the Omarchy manifest in the Git tree, found {manifests}")
    required = {"manifest.json", "omarchy/Panel.qml", "omarchy/i18n/en.json", "LICENSE",
                "json_command.py", "main.py", "jobs.py", "extras.py", "local_state.py", "engine.py", "download.py", "captions.py", "preview.png", "README.md",
                "browser/extension.json", "browser/host.py", "transfer.py",
                "spotify.py", "ytmusic.py", "omarchy/SpotifyFlow.qml", "omarchy/SpotifyCard.qml",
                "omarchy/ReviewPage.qml", "SPOTIFY.md"}
    if not required.issubset(names):
        sys.exit("Incomplete source tree")
    readme = git("show", "HEAD:README.md").decode()
    images = set(re.findall(r"!\[[^\]]*\]\((docs/screenshots/[^)]+|preview.png)\)", readme))
    if images - set(names) or not all(re.fullmatch(r"(?:docs/screenshots/[A-Za-z0-9_-]+|preview)\.png", n)
                                      for n in images):
        sys.exit("Invalid or missing README screenshot")
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    archive = dist / f"madn.ytdlp-{tag}.tar.gz"
    with archive.open("wb") as raw, gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as out:
        with tarfile.open(fileobj=out, mode="w|") as tar:
            for name in names:
                if name not in images and "/" in name and not name.startswith(("omarchy/", "browser/")):
                    continue
                if name not in images and name != "LICENSE" and not name.endswith((".py", ".qml", ".md", ".json", ".html", ".js")):
                    continue
                data = git("show", "HEAD:" + name)
                item = tarfile.TarInfo("madn.ytdlp/" + name)
                item.size = len(data)
                item.mode = 0o755 if name == "browser/host.py" else 0o644
                tar.addfile(item, io.BytesIO(data))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".gz.sha256").write_text(f"{checksum}  {archive.name}\n")
    print(archive)


if __name__ == "__main__":
    main()
