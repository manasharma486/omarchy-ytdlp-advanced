"""Release eligibility: what tools/package.py ships, and what it must refuse.

The archive is built from a throwaway Git repository that holds the tracked
files of this checkout, so nothing here reads or writes the real repository,
the real home folder or the network.
"""
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "madn.ytdlp/"
REMOVED_FILES = ("archive.py", "ZIP.md", "omarchy/Archive.qml", "omarchy/Tools.qml", "omarchy/Spotify.qml",
                 "omarchy/Automation.qml", "omarchy/ClipboardMonitor.qml", "docs/screenshots/zip.png")
_STATE = {}


def git_env(home):
    return {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
            "PYTHONDONTWRITEBYTECODE": "1"}


def git(repo, *args, env):
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + os.devnull, *args],
                          cwd=repo, env=env, capture_output=True, text=True, timeout=60, check=True)


def build_base():
    """One committed copy of the tracked tree (without tests/) and its archive."""
    if _STATE:
        return _STATE
    if not shutil.which("git"):
        raise unittest.SkipTest("git is not installed")
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, timeout=30)
    names = [n for n in listing.stdout.decode().split("\0") if n and not n.startswith("tests/")]
    if listing.returncode or "manifest.json" not in names:
        raise unittest.SkipTest("not a Git checkout")
    holder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(holder.cleanup)
    top = Path(holder.name).resolve()
    repo, home = top / "repo", top / "home"
    home.mkdir()
    for name in names:
        source = ROOT / name
        if source.is_file() and not source.is_symlink():  # a deleted file is simply not committed
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, repo / name)
    env = git_env(home)
    git(repo, "init", "-q", env=env)
    git(repo, "add", "-A", env=env)
    git(repo, "commit", "-q", "-m", "release candidate", env=env)
    run = package(repo, env=env)
    if run.returncode:
        raise AssertionError("tools/package.py failed on the tracked tree: " + run.stderr + run.stdout)
    archive = repo / run.stdout.strip()
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        files = {m.name[len(PREFIX):]: tar.extractfile(m).read() for m in members if m.isfile()}
    _STATE.update(top=top, repo=repo, env=env, archive=archive, members=members, files=files,
                  manifest=json.loads(files["manifest.json"]))
    return _STATE


def package(repo, *args, env):
    return subprocess.run([sys.executable, "tools/package.py", *args], cwd=repo, env=env,
                          capture_output=True, text=True, timeout=120)


def text_files(files, suffixes=(".py", ".qml", ".md", ".json", ".js", ".html")):
    return {name: data.decode("utf8") for name, data in files.items() if name.endswith(suffixes)}


def slugs(markdown):
    """GitHub heading anchors of a document, ignoring fenced code."""
    found, fenced = set(), False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if match:
            title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", match.group(1)).lower()
            slug = re.sub(r"[^\w\- ]", "", title).replace(" ", "-")
            found.add(slug if slug not in found else slug + "-1")
    return found


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state = build_base()
        cls.files = cls.state["files"]
        cls.env = cls.state["env"]

    def clone(self):
        """A private copy of the committed tree that a test may change."""
        target = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.state["top"]))) / "repo"
        git(self.state["top"], "clone", "-q", "--no-hardlinks", str(self.state["repo"]), str(target), env=self.env)
        return target

    def commit(self, repo):
        git(repo, "add", "-A", "-f", env=self.env)  # also what .gitignore would hide
        git(repo, "commit", "-q", "-m", "change", env=self.env)

    def refused(self, repo, *args):
        run = package(repo, *args, env=self.env)
        self.assertNotEqual(run.returncode, 0, run.stdout)
        self.assertEqual(list((repo / "dist").glob("*")) if (repo / "dist").exists() else [], [],
                         "a refused release must not leave an archive behind")
        return run.stderr


class ArchiveContents(Base):
    def test_name_and_checksum_follow_the_manifest_version(self):
        archive = self.state["archive"]
        version = self.state["manifest"]["version"]
        self.assertEqual(archive.name, f"madn.ytdlp-v{version}.tar.gz")
        digest, name = (archive.parent / (archive.name + ".sha256")).read_text().split()
        self.assertEqual(name, archive.name)
        self.assertEqual(digest, hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertEqual(sorted(p.name for p in archive.parent.iterdir()), [archive.name, archive.name + ".sha256"])

    def test_members_are_plain_files_inside_one_folder(self):
        seen = set()
        for member in self.state["members"]:
            with self.subTest(member=member.name):
                self.assertTrue(member.isfile())
                self.assertTrue(member.name.startswith(PREFIX))
                self.assertNotIn("..", member.name.split("/"))
                self.assertNotIn(member.name, seen)
                seen.add(member.name)
                self.assertEqual(member.mode, 0o755 if member.name == PREFIX + "browser/host.py" else 0o644)
                self.assertEqual((member.uid, member.gid, member.uname, member.gname, member.mtime), (0, 0, "", "", 0))

    def test_nothing_private_or_removed_is_shipped(self):
        for name in self.files:
            with self.subTest(name=name):
                self.assertNotRegex(name, r"(^|/)(\.|__pycache__|tests?|tools|dist|tmp)(/|$)|^\.|\.pyc$|\.sha256$|\.gz$")
                self.assertNotEqual(name, "browser/manifest.json")
                self.assertNotIn(name, REMOVED_FILES)
                self.assertRegex(name, r"^([^/]+|omarchy/[^/]+|omarchy/i18n/[^/]+|browser/[^/]+|docs/screenshots/[^/]+)$")
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
        for name in tracked:
            self.assertNotRegex(name, r"^(\.team|dist|__pycache__)/|\.pyc$|^browser/manifest\.json$")
        for name in REMOVED_FILES + ("tests/test_archive.py",):
            self.assertFalse((ROOT / name).exists(), name)

    def test_every_tracked_plugin_file_is_shipped(self):
        # The extension filter in package.py must not silently drop a file the plugin loads.
        for name in subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split():
            wanted = (name.endswith((".py", ".qml")) and "/" not in name) or name.startswith(("omarchy/", "browser/"))
            if wanted and (ROOT / name).is_file():
                with self.subTest(name=name):
                    self.assertIn(name, self.files)

    def test_uncommitted_work_is_not_packaged_and_the_archive_is_reproducible(self):
        repo = self.clone()
        (repo / "notes.md").write_text("private scratch notes")
        (repo / "omarchy/Draft.qml").write_text("import QtQuick\nItem {}\n")
        with (repo / "main.py").open("a") as handle:
            handle.write("\n# uncommitted edit\n")
        os.utime(repo / "manifest.json", (1, 1))
        run = package(repo, env=dict(self.env, TZ="Asia/Kolkata", SOURCE_DATE_EPOCH="1"))
        self.assertEqual(run.returncode, 0, run.stderr)
        data = (repo / run.stdout.strip()).read_bytes()
        self.assertEqual(data, self.state["archive"].read_bytes())
        # Two builds within one second are equal anyway; the gzip header itself must carry no time and no name.
        self.assertEqual((data[:3], data[3] & 0x08, data[4:8]), (b"\x1f\x8b\x08", 0, bytes(4)))

    def test_committed_private_file_types_are_left_out(self):
        repo = self.clone()
        for name in (".env", "cookies.txt", "omarchy/secret.txt", "browser/key.pem", "queue.sqlite3",
                     "docs/notes.md", "docs/screenshots/unused.png", "scripts/helper.py", "omarchy/i18n/x.po"):
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text("private")
        self.commit(repo)
        run = package(repo, env=self.env)
        self.assertEqual(run.returncode, 0, run.stderr)
        with tarfile.open(repo / run.stdout.strip()) as tar:
            self.assertEqual({n[len(PREFIX):] for n in tar.getnames()}, set(self.files))

    def test_file_with_an_unusual_name_is_shipped_or_refused_never_dropped(self):
        # Git quotes such names in its default listing; a quoted name matches no filter.
        repo = self.clone()
        names = ["omarchy/\u00dcbersicht.qml", "omarchy/Two Words.qml", "omarchy/i18n/\u0939\u093f.json"]
        for name in names:
            (repo / name).write_text("{}")
        self.commit(repo)
        run = package(repo, env=self.env)
        if run.returncode == 0:
            with tarfile.open(repo / run.stdout.strip()) as tar:
                shipped = {n[len(PREFIX):]: tar.extractfile(n).read() for n in tar.getnames()}
            self.assertEqual(set(shipped) - set(self.files), set(names))
            self.assertEqual({shipped[name] for name in names}, {b"{}"})

    def test_file_name_that_is_not_text_is_refused(self):
        repo = self.clone()
        try:
            (Path(os.fsdecode(os.fsencode(repo) + b"/omarchy/Caf\xe9.qml"))).write_text("import QtQuick\nItem {}\n")
        except OSError:
            self.skipTest("this file system stores only UTF-8 names")
        self.commit(repo)
        self.refused(repo)

    def test_helper_scripts_named_in_python_are_shipped(self):
        # json_command.py, jobs.py and the browser host start sibling scripts by file name.
        named = {}
        for name, source in text_files(self.files, (".py",)).items():
            for node in ast.walk(ast.parse(source, name)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and re.fullmatch(r"[a-z_]+\.py", node.value):
                    named.setdefault(node.value, name)
        self.assertGreaterEqual(set(named), {"main.py", "preferences.py", "extras.py", "engine.py", "captions.py"})
        for script, user in named.items():
            with self.subTest(script=script, named_in=user):
                self.assertTrue(script in self.files or "browser/" + script in self.files)

    def test_qml_loads_no_file_the_archive_leaves_out(self):
        # Only .py .qml .md .json .html .js are shipped; an icon, font or script folder named in QML would be lost.
        asset = re.compile(r'''(?:\b(?:source|icon|path|directory)\s*:|^\s*import)\s*["']([^"':]+)["']''', re.M)
        folders = {str(Path(name).parent) for name in self.files}
        for name, source in text_files(self.files, (".qml",)).items():
            for target in asset.findall(source):
                if "/" not in target and "." not in target:
                    continue  # a theme icon name or a module, not a file
                path = os.path.normpath("omarchy/" + target)
                with self.subTest(qml=name, target=target):
                    self.assertTrue(path in self.files or path in folders, path)

    def test_shipped_python_compiles_and_imports_only_shipped_or_stdlib_modules(self):
        local = {name[:-3] for name in self.files if name.endswith(".py") and "/" not in name}
        for name, source in text_files(self.files, (".py",)).items():
            with self.subTest(name=name):
                tree = ast.parse(source, name)
                compile(source, name, "exec")
                for node in ast.walk(tree):
                    modules = ([alias.name for alias in node.names] if isinstance(node, ast.Import) else
                               [node.module] if isinstance(node, ast.ImportFrom) and not node.level else [])
                    for module in modules:
                        top = module.split(".")[0]
                        optional = top == "ytmusicapi" and node not in tree.body  # lazy, never at import time
                        self.assertTrue(top in sys.stdlib_module_names or top in local or optional,
                                        f"{name} imports {module}")

    def test_helper_scripts_and_urls_named_in_qml_are_shipped(self):
        folders = {str(Path(name).parent) for name in self.files}
        for name, source in text_files(self.files, (".qml",)).items():
            for script in set(re.findall(r"\b([a-z_]+\.py)\b", source)):
                with self.subTest(qml=name, script=script):
                    self.assertIn(script, self.files)
            for target in re.findall(r'Qt\.resolvedUrl\(\s*"([^"]+)"\s*\)', source):
                path = os.path.normpath("omarchy/" + target)
                with self.subTest(qml=name, url=target):
                    self.assertFalse(path.startswith(".."))
                    self.assertTrue(path in self.files or path in folders, path)
            # A literal resolvedUrl is the only way a path may be built; nothing is concatenated in.
            self.assertNotRegex(source, r"Qt\.resolvedUrl\(\s*[^\"\s]")

    def test_every_qml_component_is_reachable_and_removed_ones_are_not_used(self):
        qml = text_files(self.files, (".qml",))
        entry = self.state["manifest"]["entryPoints"]["barWidget"]
        for name in qml:
            stem = Path(name).stem
            users = [other for other, source in qml.items() if other != name and re.search(rf"\b{stem}\b", source)]
            if name != entry:
                with self.subTest(component=stem):
                    self.assertTrue(users, "shipped but never used")
        for name, source in qml.items():
            with self.subTest(qml=name):
                self.assertNotRegex(source, r"(?m)^\s*(Tools|Archive|Automation|ClipboardMonitor|Spotify)\s*\{")

    def test_no_leftover_reference_to_removed_features(self):
        texts = text_files(self.files)
        for name, source in texts.items():
            with self.subTest(name=name):
                self.assertNotRegex(source, r"archive\.py|ZIP\.md|\b(Archive|Tools|Spotify|Automation|ClipboardMonitor)\.qml"
                                            r"|test_archive|zip\.png")
                if name != "RELEASE.md":
                    self.assertNotRegex(source, r"SPOTIFY_(CLIENT|ACCESS)")
                if not name.endswith(".md"):
                    self.assertNotRegex(source, r"(?i)client[_ ]?(id|secret)|access[_ ]?token|api\.spotify\.com"
                                                r"|accounts\.spotify\.com|bearer ")
                if name not in ("RELEASE.md", "ENGINE.md", "SPOTIFY.md"):
                    plain = re.sub(r"\bzip\(", "", source) if name.endswith(".py") else source
                    if name == "engine.py":  # the managed yt-dlp build is a zip executable
                        plain = plain.replace("zipfile", "").replace("BadZipFile", "").replace("ZipFile", "")
                    self.assertNotRegex(plain, r"(?i)\bzip\b|zipfile")
        # The importer reads a file; it has no way to reach Spotify.
        imports = {node.module if isinstance(node, ast.ImportFrom) else alias.name
                   for node in ast.walk(ast.parse(texts["spotify.py"]))
                   if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
        self.assertFalse(imports & {"urllib.request", "http.client", "socket", "subprocess", "ssl", "http"}, imports)

    def test_catalogs_and_json_are_shipped_whole(self):
        catalogs = sorted(Path(n).stem for n in self.files if n.startswith("omarchy/i18n/"))
        self.assertEqual(catalogs, ["de", "en", "es-MX", "fr", "hi", "pt-BR"])
        for name, source in text_files(self.files, (".json",)).items():
            with self.subTest(name=name):
                self.assertIsInstance(json.loads(source), dict)


class Documents(Base):
    def test_links_images_and_anchors_in_shipped_documents_resolve(self):
        documents = text_files(self.files, (".md",))
        anchors = {name: slugs(source) for name, source in documents.items()}
        for name, source in documents.items():
            for target in re.findall(r"\]\(([^)\s]+)\)", source) + re.findall(r'(?:src|href)="([^"]+)"', source):
                if re.match(r"[a-z][a-z0-9+.-]*:", target):
                    continue
                path, _, anchor = target.partition("#")
                resolved = os.path.normpath(os.path.join(os.path.dirname(name), path)) if path else name
                with self.subTest(document=name, target=target):
                    self.assertIn(resolved, self.files)
                    if anchor and resolved.endswith(".md"):
                        self.assertIn(anchor, anchors[resolved])

    def test_shipped_images_are_real_and_no_screenshot_is_orphaned(self):
        shipped = {name for name in self.files if name.endswith(".png")}
        self.assertIn("preview.png", shipped)
        for name in shipped:
            with self.subTest(image=name):
                data = self.files[name]
                self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                width, height = struct.unpack(">II", data[16:24])
                self.assertTrue(100 <= width <= 4096 and 30 <= height <= 4096, (width, height))
                self.assertLess(len(data), 600_000)
        repo = self.state["repo"]  # the committed copy, so a stray local file cannot fail this
        tracked = {str(p.relative_to(repo)) for p in (repo / "docs/screenshots").glob("*") if p.is_file()}
        self.assertEqual(tracked - shipped, set(), "screenshots no document shows")

    def test_release_notes_and_manifest_agree(self):
        manifest = self.state["manifest"]
        self.assertEqual(manifest["version"], "4.3.0")
        heading = self.files["RELEASE.md"].decode().splitlines()[0]
        self.assertEqual(heading.split()[:2], ["##", "v" + manifest["version"]])
        current = tuple(map(int, manifest["version"].split(".")))
        for name in ("README.md", "RELEASE.md", "ROADMAP.md", "SPOTIFY.md", "WORKER.md"):
            for found in re.findall(r"\bv(\d+)\.(\d+)(?:\.(\d+))?\b", self.files[name].decode()):
                with self.subTest(document=name, version=found):
                    self.assertLessEqual(tuple(int(part or 0) for part in found), current)

    def test_manifest_matches_what_the_shell_loads(self):
        manifest = self.state["manifest"]
        self.assertEqual((manifest["schemaVersion"], manifest["id"], manifest["kinds"]), (1, "madn.ytdlp", ["bar-widget"]))
        self.assertEqual(manifest["entryPoints"], {"barWidget": "omarchy/Panel.qml"})
        self.assertIn(manifest["entryPoints"]["barWidget"], self.files)
        widget = manifest["barWidget"]
        self.assertIs(widget["allowMultiple"], False)  # one queue, one panel
        self.assertIn(widget["defaultSection"], ("left", "center", "right"))
        self.assertEqual(set(widget["defaults"]), {"mode", "quality", "audio_format", "dest"})
        for key in ("name", "author", "license", "description"):
            self.assertTrue(isinstance(manifest[key], str) and manifest[key].strip())
        self.assertIn(manifest["license"], self.files["LICENSE"].decode())

    def test_workflow_steps_name_files_that_exist(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        for script in set(re.findall(r"\b(tools/\w+\.py|RELEASE\.md|tests)\b", workflow)):
            with self.subTest(path=script):
                self.assertTrue((ROOT / script).exists())
        self.assertRegex(workflow, r'python: \["3\.11", "3\.13"\]')
        self.assertIn("python ../tools/check_package.py madn.ytdlp", workflow)
        self.assertIn('python3 tools/package.py "$TAG"', workflow)
        self.assertIn("--notes-file RELEASE.md", workflow)
        self.assertNotRegex(workflow, r"(?i)archive\.py|zip|SPOTIFY_")


class Refusals(Base):
    def test_tag_must_be_exactly_the_manifest_version(self):
        version = self.state["manifest"]["version"]
        repo = self.clone()
        for args in (["v0.0.1"], [version], ["v" + version, "extra"], ["V" + version], ["v" + version + "\n"], [""]):
            with self.subTest(args=args):
                self.assertIn("Manifest version", self.refused(repo, *args))

    def test_version_must_be_three_plain_numbers(self):
        for version in ("4.3", "4.3.0-beta", "v4.3.0", "4.3.0\n", "../4.3.0", ""):
            repo = self.clone()
            manifest = dict(self.state["manifest"], version=version)
            (repo / "manifest.json").write_text(json.dumps(manifest))
            self.commit(repo)
            with self.subTest(version=version):
                self.assertIn("Manifest version", self.refused(repo))

    def test_second_manifest_is_refused(self):
        for name in ("browser/manifest.json", "docs/Manifest.JSON"):
            repo = self.clone()
            (repo / name).write_text("{}")
            self.commit(repo)
            with self.subTest(name=name):
                self.assertIn(name, self.refused(repo))

    def test_missing_required_file_is_refused(self):
        for name in ("transfer.py", "omarchy/SpotifyCard.qml", "omarchy/i18n/en.json", "browser/host.py", "LICENSE"):
            repo = self.clone()
            (repo / name).unlink()
            self.commit(repo)
            with self.subTest(name=name):
                self.assertIn("Incomplete", self.refused(repo))

    def test_readme_image_that_is_missing_or_oddly_named_is_refused(self):
        cases = {"docs/screenshots/gone.png": None, "docs/screenshots/two words.png": b"x",
                 "docs/screenshots/sub/deep.png": b"x", "docs/screenshots/shot.png.exe": b"x"}
        for image, content in cases.items():
            repo = self.clone()
            if content:
                (repo / image).parent.mkdir(parents=True, exist_ok=True)
                (repo / image).write_bytes(content)
            with (repo / "README.md").open("a") as handle:
                handle.write(f"\n![extra]({image})\n")
            self.commit(repo)
            with self.subTest(image=image):
                self.assertIn("screenshot", self.refused(repo))


class TreeEntries(Base):
    """Git can track more than plain files; the archive holds plain files only."""

    def test_tracked_symlink_is_refused_not_shipped_as_a_file_holding_a_path(self):
        cases = {"omarchy/Shared.qml": "Panel.qml", "browser/extra.py": "/etc/passwd", "LICENSE": "/usr/share/licenses/x",
                 "omarchy/i18n/en.json": "de.json", "docs/screenshots/main.png": "bar.png", "NOTES.md": "../notes.md"}
        repo = self.clone()
        for name, target in cases.items():
            (repo / name).unlink(missing_ok=True)
            (repo / name).symlink_to(target)
        self.commit(repo)
        message = self.refused(repo)
        for name in cases:
            with self.subTest(name=name):
                self.assertIn(repr(name), message)
        # One link alone is enough, also where the name is on the list of required files.
        repo = self.clone()
        (repo / "LICENSE").unlink()
        (repo / "LICENSE").symlink_to("README.md")
        self.commit(repo)
        self.assertIn("'LICENSE'", self.refused(repo))

    def test_symlink_outside_the_shipped_files_does_not_block_a_release(self):
        repo = self.clone()
        (repo / "docs/latest.png").symlink_to("screenshots/main.png")
        (repo / "tools/pack").symlink_to("package.py")
        self.commit(repo)
        run = package(repo, env=self.env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual((repo / run.stdout.strip()).read_bytes(), self.state["archive"].read_bytes())

    def test_nested_repository_is_refused_without_a_half_written_archive(self):
        repo = self.clone()
        inner = repo / "omarchy/vendor.qml"  # a submodule entry whose name passes the extension filter
        inner.mkdir()
        git(inner, "init", "-q", env=self.env)
        (inner / "a.txt").write_text("x")
        git(inner, "add", "-A", env=self.env)
        git(inner, "commit", "-q", "-m", "inner", env=self.env)
        self.commit(repo)
        self.assertIn("omarchy/vendor.qml", self.refused(repo))

    def test_executable_bit_in_git_does_not_reach_the_archive(self):
        repo = self.clone()
        for name in ("main.py", "omarchy/Panel.qml", "README.md"):
            (repo / name).chmod(0o755)
        (repo / "browser/host.py").chmod(0o644)
        self.commit(repo)
        run = package(repo, env=self.env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual((repo / run.stdout.strip()).read_bytes(), self.state["archive"].read_bytes())


class PackagedPlugin(Base):
    def extract(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.state["top"])))
        with tarfile.open(self.state["archive"]) as tar:
            try:
                tar.extractall(target, filter="data")
            except TypeError:  # Python without extraction filters
                tar.extractall(target)
        return target / "madn.ytdlp"

    def check(self, root):
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.state["top"] / "home"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run([sys.executable, str(self.state["repo"] / "tools/check_package.py"), str(root)],
                              env=env, capture_output=True, text=True, timeout=120)

    @staticmethod
    def snapshot(root):
        return {str(p.relative_to(root)): (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
                for p in sorted(root.rglob("*"))}

    def test_check_passes_and_leaves_the_release_tree_untouched(self):
        root = self.extract()
        before = self.snapshot(root)
        run = self.check(root)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("Verified packaged plugin " + self.state["manifest"]["version"], run.stdout)
        self.assertEqual(self.snapshot(root), before)
        self.assertEqual(list((self.state["top"] / "home").iterdir()), [])

    def test_check_rejects_a_damaged_tree(self):
        def link(root):
            (root / "omarchy/Extra.qml").symlink_to("/etc/hostname")

        def mode(root):
            (root / "browser/host.py").chmod(0o644)

        def entry(root):
            (root / "omarchy/Panel.qml").unlink()

        def identity(root):
            manifest = dict(self.state["manifest"], id="someone.else")
            (root / "manifest.json").write_text(json.dumps(manifest))

        for damage in (link, mode, entry, identity):
            root = self.extract()
            damage(root)
            with self.subTest(damage=damage.__name__):
                self.assertNotEqual(self.check(root).returncode, 0)

    @unittest.skipUnless(shutil.which("omarchy"), "omarchy is not installed")
    def test_shell_validator_accepts_the_extracted_plugin(self):
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(self.state["top"] / "home")}
        run = subprocess.run(["omarchy", "plugin", "validate", str(self.extract())], env=env,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


class Companion(Base):
    """The browser companion did not change in this release; keep it that way."""

    def test_extension_identity_permissions_and_files(self):
        extension = json.loads(self.files["browser/extension.json"])
        self.assertEqual(extension["manifest_version"], 3)
        self.assertEqual(extension["permissions"], ["activeTab", "contextMenus", "nativeMessaging"])
        self.assertEqual(extension["optional_permissions"], ["tabs"])
        self.assertNotIn("host_permissions", extension)
        self.assertNotIn("content_scripts", extension)
        # Installed registrations name this origin; a changed key would orphan them all.
        self.assertEqual(hashlib.sha256(extension["key"].encode()).hexdigest()[:16], KEY_PIN)
        for name in (extension["action"]["default_popup"], extension["background"]["service_worker"]):
            self.assertIn("browser/" + name, self.files)
        popup = self.files["browser/popup.html"].decode()
        scripts = re.findall(r'<script[^>]*\bsrc="([^"]+)"', popup)
        self.assertEqual(scripts, ["popup.js"])
        self.assertNotRegex(popup, r"(?i)https?://|<script(?![^>]*\bsrc=)|\bon\w+=")
        for name in ("browser/popup.js", "browser/worker.js"):
            source = self.files[name].decode()
            self.assertEqual(set(re.findall(r"sendNativeMessage\(\s*'([^']+)'", source)), {"madn.ytdlp"})
            self.assertNotRegex(source, r"\bfetch\(|XMLHttpRequest|\beval\(|WebSocket")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_browser_scripts_parse(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("popup.js", "worker.js"):
            (folder / name).write_bytes(self.files["browser/" + name])
            run = subprocess.run(["node", "--check", str(folder / name)], capture_output=True, text=True, timeout=30)
            self.assertEqual(run.returncode, 0, run.stderr)

    def host(self, frame, *argv, stub="import sys, json, pathlib\n"
                                     "pathlib.Path(__file__).with_name('called').write_text(json.dumps(sys.argv[1:]))\n"):
        """Run the packaged host beside a stub queue; return its reply and the stub's arguments."""
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "browser").mkdir()
        for name in ("host.py", "extension.json"):
            (root / "browser" / name).write_bytes(self.files["browser/" + name])
        (root / "main.py").write_text(stub)
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(root / "home"),
               "XDG_CONFIG_HOME": str(root / "config"), "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run([sys.executable, str(root / "browser/host.py"), *argv], input=frame, env=env,
                             capture_output=True, timeout=30)
        size, = struct.unpack("=I", run.stdout[:4])
        self.assertEqual(len(run.stdout), 4 + size)
        called = root / "called"
        self.assertFalse((root / "config").exists() or (root / "browser/manifest.json").exists())
        return json.loads(run.stdout[4:]), json.loads(called.read_text()) if called.exists() else None

    @staticmethod
    def frame(message, size=None):
        data = message if isinstance(message, bytes) else json.dumps(message).encode()
        return struct.pack("=I", len(data) if size is None else size) + data

    def origin(self):
        key = json.loads(self.files["browser/extension.json"])["key"]
        import base64
        digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
        return "chrome-extension://" + "".join(chr(97 + int(c, 16)) for c in digest) + "/"

    def test_host_forwards_only_a_checked_url_and_options(self):
        good = {"url": "https://example.org/watch?v=1", "mode": "audio", "languages": "en,hi"}
        reply, called = self.host(self.frame(good), self.origin())
        self.assertEqual(reply, {"ok": True})
        self.assertEqual(called[:3], ["add", good["url"], "--options"])
        self.assertEqual(json.loads(called[3]), {"mode": "audio", "languages": "en,hi"})
        self.assertEqual(len(called), 4)

    def test_host_refuses_hostile_frames_without_starting_the_queue(self):
        good = {"url": "https://example.org/a", "mode": "video"}
        origin = self.origin()
        cases = {
            "other extension": (self.frame(good), ["chrome-extension://" + "a" * 32 + "/"]),
            "no origin": (self.frame(good), []),
            "install of an unknown browser": (self.frame(good), ["install", "firefox"]),
            "option injection": (self.frame(dict(good, url="--options")), [origin]),
            "space in url": (self.frame(dict(good, url="https://example.org/a --exec x")), [origin]),
            "newline in url": (self.frame(dict(good, url="https://example.org/a\nhttps://b")), [origin]),
            "local file": (self.frame(dict(good, url="file:///etc/passwd")), [origin]),
            "removed mode": (self.frame(dict(good, mode="zip")), [origin]),
            "extra key": (self.frame(dict(good, dest="/tmp")), [origin]),
            "language list": (self.frame(dict(good, languages=["en"])), [origin]),
            "long languages": (self.frame(dict(good, languages="e" * 65)), [origin]),
            "not an object": (self.frame([good]), [origin]),
            "not json": (self.frame(b"\xff\xfe{"), [origin]),
            "empty": (b"", [origin]),
            "zero length": (self.frame(b"", 0), [origin]),
            "cut off mid-message": (self.frame(json.dumps(good).encode()[:-9], 60), [origin]),
            "header only": (struct.pack("=I", 40), [origin]),
            "short header": (b"\x10\x00", [origin]),
            "oversized": (self.frame(dict(good, url="https://example.org/" + "a" * 17000)), [origin]),
        }
        for label, (frame, argv) in cases.items():
            with self.subTest(case=label):
                reply, called = self.host(frame, *argv)
                self.assertEqual(reply, {"ok": False})
                self.assertIsNone(called)

    def test_host_reports_a_failed_queue_command(self):
        good = {"url": "https://example.org/a", "mode": "video"}
        reply, _ = self.host(self.frame(good), self.origin(), stub="import sys\nprint('secret')\nsys.exit(3)\n")
        self.assertEqual(reply, {"ok": False})


KEY_PIN = "02fb57d5ee1a8ca2"


if __name__ == "__main__":
    unittest.main()
