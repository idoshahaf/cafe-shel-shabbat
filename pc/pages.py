"""Publish only static app files to gh-pages, without switching the working tree."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ("index.html", "manifest.webmanifest", "sw.js", "icon-192.png",
          "icon-512.png", "maskable.png", "apple-touch-icon.png")


def build():
    assets = {name: (ROOT / "device" / name).read_bytes() for name in PUBLIC}
    assets["index.html"] = assets["index.html"].replace(
        b'<html lang="en">', b'<html lang="en" data-hosted>', 1)
    version = hashlib.sha256(b"".join(assets.values())).hexdigest()[:16]
    assets["sw.js"] = assets["sw.js"].replace(b"__BUILD_ID__", version.encode())
    assets[".nojekyll"] = b""
    return assets


def publish():
    assets = build()
    branch = "refs/heads/gh-pages"
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))

        def git(*args, data=None):
            return subprocess.check_output(["git", *args], input=data, cwd=ROOT, env=env).decode().strip()

        parent = []
        if git("ls-remote", "--heads", "origin", branch):
            git("fetch", "origin", branch)
            latest = git("rev-parse", "FETCH_HEAD")
            if set(git("ls-tree", "--name-only", latest).splitlines()) - assets.keys():
                raise SystemExit("Unexpected files on gh-pages. Check the publishing branch.")
            parent = ["-p", latest]
        git("read-tree", "--empty")
        for name, content in assets.items():
            oid = git("hash-object", "-w", "--stdin", data=content)
            git("update-index", "--add", "--cacheinfo", "100644", oid, name)
        tree = git("write-tree")
        if parent and tree == git("rev-parse", latest + "^{tree}"):
            print("The public files are already up to date.")
            return
        commit = git("commit-tree", tree, *parent, "-m", "Publish Cafe Shel Shabbat dashboard")
        git("push", "origin", commit + ":" + branch)
        print("Published static files to gh-pages at", commit)


if __name__ == "__main__":
    publish()
