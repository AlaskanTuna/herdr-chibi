#!/usr/bin/env python3
"""Build and publish a tested, clean main commit. See docs/releases.md."""
import argparse
import fcntl
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time

REPO = "AlaskanTuna/herdr-chibi"
ORIGIN = f"https://github.com/{REPO}.git"
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
RUNTIME = ("layouts", "mods", "collector", "claude", "shell")
STATE = Path.home() / ".local/state/herdr-chibi-publisher"


def cmd(*args, cwd=None, env=None, capture=True, timeout=180):
    p = subprocess.run(args, cwd=cwd, env=env, timeout=timeout, text=True,
                       stdout=subprocess.PIPE if capture else sys.stderr, check=True)
    return p.stdout.strip() if capture else None


def require(condition, why):
    if not condition:
        raise ValueError(why)


def git(*args):
    return cmd("git", *args)


def gh(*args):
    return cmd("gh", *args, "--repo", REPO)


def bump(previous, messages):
    """Conventional commits choose the largest change since the previous release."""
    if not previous:
        return "v1.0.0"
    x, y, z = map(int, VERSION.fullmatch(previous).groups())
    if re.search(r"^(?:[a-z]+(?:\([^)]+\))?!:|BREAKING[ -]CHANGE:)", messages, re.M):
        return f"v{x+1}.0.0"
    if re.search(r"^feat(?:\([^)]+\))?:", messages, re.M):
        return f"v{x}.{y+1}.0"
    return f"v{x}.{y}.{z+1}"


def plan():
    require(git("branch", "--show-current") == "main", "Only main can publish")
    require(git("remote", "get-url", "--push", "origin") == ORIGIN, "Unexpected push URL")
    require(git("remote", "get-url", "origin") == ORIGIN, "Unexpected fetch URL")
    require(not git("status", "--porcelain"), "Working tree is dirty. Commit finished work first.")
    head = git("rev-parse", "HEAD")
    tags = [t for t in git("tag", "--merged", head, "--sort=-version:refname").splitlines()
            if VERSION.fullmatch(t)]
    previous = tags[0] if tags else None
    tagged = previous and git("rev-parse", previous + "^{commit}") == head
    if tagged:
        tag, previous = previous, tags[1] if len(tags) > 1 else None
    changes = f"{previous}..{head}" if previous else head
    if not tagged:
        tag = bump(previous, git("log", "--format=%B", changes))
    return dict(commit=head, tag=tag, previous=previous, changes=changes)


def safe_sources(root):
    for p in root.rglob("*"):
        name = p.name.lower()
        require(not p.is_symlink(), f"Symlink in source: {p}")
        require(not (name.startswith(".env") or name in ("auth.json", "credentials.json", ".ssh",
                "manifest.json", "id_rsa", "id_ed25519", "machine.json", "ready.json")
                or p.suffix.lower() in (".pem", ".key", ".sqlite", ".db", ".log", ".p12", ".otf", ".ttf")),
                f"Unexpected private file: {p}")


def package(root, output, tag):
    """Reproducible runtime bundle. No docs, screenshots, history or tests."""
    require(VERSION.fullmatch(tag), "Invalid release tag")
    files = {"install.py": root / "install.py", "LICENSE": root / "LICENSE"}
    for d in RUNTIME:
        for p in (root / d).rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and ".test." not in p.name:
                files[p.relative_to(root).as_posix()] = p
    require("shell/chibi.py" in files and "layouts/chibi.json" in files, "Incomplete payload")
    require("shell/VERSION" not in files, "VERSION is produced only at release time")
    files["shell/VERSION"] = None
    archive = output / f"herdr-chibi-{tag}.tar.gz"
    with archive.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for name, file in sorted(files.items()):
                data = file.read_bytes() if file else (tag + "\n").encode()
                item = tarfile.TarInfo(name)
                item.size = len(data)
                item.mode = 0o755 if file and file.stat().st_mode & 0o111 else 0o644
                tar.addfile(item, io.BytesIO(data))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n")
    return archive, digest


def smoke(archive, scratch):
    root, home = scratch / "payload", scratch / "profile"
    home.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(root, filter="data")
    rc = home / ".bashrc"
    rc.write_text("export EDITOR=vi\n")
    env = dict(HOME=str(home), PATH="/usr/bin:/bin", LANG="C.UTF-8", HERDR_WIN_USERS=str(home / "Users"))
    for flags in ([], ["--verify"], ["--uninstall"]):
        cmd(sys.executable, "-I", "install.py", "--home", str(home), *flags, cwd=root, env=env)
    require(rc.read_text() == "export EDITOR=vi\n" and not (home / ".local/share/herdr-chibi/manifest.json").exists(),
            "Isolated removal failed")


def tests(root, scratch, changes):
    safe_sources(root)
    cmd("gitleaks", "git", "--redact", "--log-opts=" + changes, ".", capture=False)
    cmd("gitleaks", "dir", "--redact", str(root), capture=False)
    env = dict(HOME=str(scratch / "testhome"), PATH=os.environ["PATH"], LANG="C.UTF-8",
               TMPDIR=str(scratch), HERDR_WIN_USERS=str(scratch / "Windows"),
               PYTHONDONTWRITEBYTECODE="1", CI="true")
    Path(env["HOME"]).mkdir()
    (Path(env["HOME"]) / ".hushlogin").touch()
    for test in ([sys.executable, "-m", "pytest", "-q"], ["bun", "test", "tests/", "mods/"],
                 ["claude", "plugin", "test", "./claude/chibi-tps"]):
        cmd(*test, cwd=root, env=env, timeout=900, capture=False)


def release_info(tag):
    rows = json.loads(gh("release", "list", "--limit", "50", "--json", "tagName"))
    if not any(r["tagName"] == tag for r in rows):
        return None
    return json.loads(gh("release", "view", tag, "--json", "assets,isDraft,isPrerelease,url"))


def publish(job, archive, digest):
    head, tag = job["commit"], job["tag"]
    require(plan() == job, "Branch changed during checks. Retry.")
    require(cmd("gh", "api", "user", "--jq", ".login") == "AlaskanTuna", "Unexpected GitHub account")
    remote = git("ls-remote", "origin", "refs/heads/main", "refs/tags/v*")
    refs = {name: oid for oid, name in (line.split() for line in remote.splitlines())}
    git("merge-base", "--is-ancestor", refs["refs/heads/main"], head)
    require(refs.get("refs/tags/" + tag, head) == head, "Remote release tag conflict")
    require(all(not VERSION.fullmatch(ref[10:]) or
                tuple(map(int, VERSION.fullmatch(ref[10:]).groups())) <= tuple(map(int, VERSION.fullmatch(tag).groups()))
                for ref in refs if ref.startswith("refs/tags/")), "A newer version exists. Fetch tags.")
    # Push a lightweight tag and its exact tested commit together. Never force either ref.
    git("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential", "push",
        "--atomic", "origin", head + ":refs/heads/main", head + ":refs/tags/" + tag)
    git("fetch", "origin", "refs/tags/" + tag + ":refs/tags/" + tag)
    info = release_info(tag)
    notes = archive.parent / "notes.md"
    notes.write_text("## What's New\n\n" + git("log", "--format=- %s", job["changes"]) +
                     "\n\n[Install Herdr Chibi](https://github.com/" + REPO + "#get-started) · "
                     "[Update Guide](https://github.com/" + REPO + "/blob/" + tag + "/docs/setup.md#update-or-remove)\n\n"
                     "Close Herdr and run `herdr-chibi update` in a fresh Bash shell. "
                     "Older installs can use the migration steps in the guide.\n\n"
                     "The small runtime bundle includes the installer. Use SHA256SUMS to check a manual download.\n")
    if not info:
        gh("release", "create", tag, "--draft", "--verify-tag", "--title", f"Herdr Chibi {tag}",
           "--notes-file", str(notes))
        info = release_info(tag)
    require(info and not info["isPrerelease"], "Cannot identify the stable release")
    expected = {archive.name: "sha256:" + digest,
                "SHA256SUMS": "sha256:" + hashlib.sha256((archive.parent / "SHA256SUMS").read_bytes()).hexdigest()}
    for name, want in expected.items():
        existing = next((a for a in info["assets"] if a["name"] == name), None)
        if existing:
            require(existing.get("digest") == want, f"Existing asset conflict: {name}")
        else:
            require(info["isDraft"], "Refusing to modify a published release")
            gh("release", "upload", tag, str(archive.parent / name))
    info = release_info(tag)
    require({a["name"]: a.get("digest") for a in info["assets"]} == expected, "Remote assets differ")
    if info["isDraft"]:
        gh("release", "edit", tag, "--draft=false", "--latest")
    published = release_info(tag)
    require(not published["isDraft"], "Release is still a draft")
    return published["url"]


def check_queue(base, ready, installed, previous):
    """Replace only an intact bundle queued by this publisher for the last release."""
    if ready["version"] == installed:
        return
    require(ready["version"] == previous and previous and VERSION.fullmatch(previous),
            "Another staged update is pending")
    folder = base / ("src-" + previous)
    actual = {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()}
    require(actual and actual == ready["files"], "Queued files changed. Check the staging directory.")


def stage(archive, digest, tag):
    base = Path.home() / ".local/share/herdr-chibi-update"
    require((base / "machine.json").is_file() and (base / "herdr_update.py").is_file(), "No staged-install profile")
    ready = json.loads((base / "ready.json").read_text())
    if ready["version"] == tag:
        return
    receipt = STATE / "published.json"
    previous = json.loads(receipt.read_text())["tag"] if receipt.exists() else None
    check_queue(base, ready, json.loads((base / "installed.json").read_text())["version"], previous)
    cmd(sys.executable, "-I", "install.py", "--verify")
    cmd(sys.executable, "-I", str(base / "herdr_update.py"), "--stage", str(archive),
        "--sha", digest, "--version", tag, capture=False)


def run(args):
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        done = STATE / "published.json"
        if args.command == "watch":
            if git("branch", "--show-current") != "main":
                return
            if done.is_file() and json.loads(done.read_text())["commit"] == git("rev-parse", "HEAD"):
                return
        job = plan()
        if args.command == "plan":
            print(json.dumps(job))
            return
        with tempfile.TemporaryDirectory(prefix="chibi-release-") as temp:
            scratch = Path(temp)
            root = scratch / "source"
            path = scratch / "source.tar"
            git("archive", "--format=tar", "--output=" + str(path), job["commit"])
            with tarfile.open(path) as tar:
                require(all(e.isfile() or e.isdir() for e in tar), "Unsupported file in archive")
                tar.extractall(root, filter="data")
            archive, digest = package(root, scratch, job["tag"])
            tests(root, scratch, job["changes"])
            smoke(archive, scratch)
            result = dict(**job, sha256=digest)
            if args.command != "test":
                result["url"] = publish(job, archive, digest)
                if args.stage:
                    stage(archive, digest, job["tag"])
                tmp = STATE / "published.tmp"
                tmp.write_text(json.dumps(dict(**result, published_at=int(time.time()))) + "\n")
                os.replace(tmp, done)
            print(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "test", "publish", "watch"))
    parser.add_argument("--stage", action="store_true", help="queue for the maintainer's existing staging timer")
    try:
        run(parser.parse_args())
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, tarfile.TarError) as exc:
        sys.exit(f"Release stopped. {exc}")
