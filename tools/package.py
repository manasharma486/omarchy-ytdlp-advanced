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
    required = {"manifest.json", "omarchy/Panel.qml", "omarchy/i18n/en.json", "LICENSE",
                "main.py", "jobs.py", "extras.py", "engine.py", "download.py", "captions.py"}
    if not required.issubset(names):
        sys.exit("Incomplete source tree")
    dist = Path("dist")
    dist.mkdir(exist_ok=True)
    archive = dist / f"madn.ytdlp-{tag}.tar.gz"
    with archive.open("wb") as raw, gzip.GzipFile(fileobj=raw, filename="", mode="wb", mtime=0) as out:
        with tarfile.open(fileobj=out, mode="w|") as tar:
            for name in names:
                if "/" in name and not name.startswith(("omarchy/", "browser/")):
                    continue
                if name != "LICENSE" and not name.endswith((".py", ".qml", ".md", ".json", ".html", ".js")):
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
