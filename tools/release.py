#!/usr/bin/env python3
"""Build a release from HEAD or confirm its public upgrade path."""
import argparse
import ast
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tarfile
import tempfile
import time

VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
RUNTIME = ("layouts", "mods", "collector", "claude", "shell")


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def require(condition, why):
    if not condition:
        raise ValueError(why)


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


def version(tag):
    return tuple(map(int, VERSION.fullmatch(tag).groups()))


def safe_sources(root):
    for p in root.rglob("*"):
        name = p.name.lower()
        require(not p.is_symlink(), f"Symlink in source: {p}")
        require(not (name.startswith(".env") or name in ("auth.json", "credentials.json", ".ssh",
                "manifest.json", "id_rsa", "id_ed25519", "machine.json", "ready.json")
                or p.suffix.lower() in (".pem", ".key", ".sqlite", ".db", ".log", ".p12", ".otf", ".ttf")),
                f"Unexpected private file: {p}")


def packaged(root):
    files = {"install.py": root / "install.py", "LICENSE": root / "LICENSE"}
    for d in RUNTIME:
        require(not (root / d).is_symlink(), "Symlink in payload")
        for p in (root / d).rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and ".test." not in p.name:
                files[p.relative_to(root).as_posix()] = p
    require("shell/chibi.py" in files and "layouts/chibi.json" in files, "Incomplete payload")
    files.pop("shell/VERSION", None)
    require(not any(p.is_symlink() for p in files.values()), "Symlink in payload")
    return files


def mode(file):
    return 0o755 if file and file.stat().st_mode & 0o111 else 0o644


def payload_id(root) -> str:
    digest = hashlib.sha256()
    for name, file in sorted(packaged(root).items()):
        data = file.read_bytes()
        digest.update(f"{name}\0{mode(file)}\0{len(data)}\0".encode())
        digest.update(data)
    return digest.hexdigest()


def package(root, output, tag):
    require(VERSION.fullmatch(tag), "Invalid release tag")
    files = packaged(root)
    files["shell/VERSION"] = None
    archive = output / f"herdr-chibi-{tag}.tar.gz"
    with archive.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for name, file in sorted(files.items()):
                data = file.read_bytes() if file else (tag + "\n").encode()
                item = tarfile.TarInfo(name)
                item.size = len(data)
                item.mode = mode(file)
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
    env["XDG_RUNTIME_DIR"] = str(home)
    for flags in ([], ["--verify"], ["--uninstall"]):
        subprocess.run([sys.executable, "-I", "install.py", "--home", home, *flags],
                       cwd=root, env=env, check=True, stdout=sys.stderr)
    require(rc.read_text() == "export EDITOR=vi\n" and not (home / ".local/share/herdr-chibi/manifest.json").exists(),
            "Isolated removal failed")


def herdr_min(root):
    """The oldest Herdr a release works with. The pull request that needs a newer one adds the file."""
    path = root / "shell/HERDR_MIN"
    value = path.read_text().strip() if path.exists() else None
    require(value is None or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value), "Invalid shell/HERDR_MIN")
    return value


def tags(*args):
    return [t for t in git("tag", "--list", *args).splitlines() if VERSION.fullmatch(t)]


def snapshot(ref, root):
    data = subprocess.check_output(["git", "archive", "--format=tar", ref])
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(root, filter="data")


def signer(root):
    source = (root / "shell/herdr_update.py").read_text()
    values = [ast.literal_eval(node.value) for node in ast.parse(source).body
              if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SIGNERS"
                                                       for t in node.targets)]
    require(len(values) == 1 and isinstance(values[0], str), "Missing or ambiguous signer")
    return values[0]


def build(output, scratch):
    head = git("rev-parse", "HEAD")
    previous = max(tags("--merged", head), key=version, default=None)
    root = scratch / "source"
    snapshot(head, root)
    changes = head
    if previous:
        old = scratch / "previous"
        ref = "refs/tags/" + previous
        snapshot(ref, old)
        require(signer(root) == signer(old), "Release signer changed")
        if payload_id(root) == payload_id(old):
            print("tag=")
            return
        changes = ref + ".." + head
    tag = bump(previous, git("log", "--format=%B", changes))
    highest = max(tags(), key=version, default=None)
    if highest and version(highest) >= version(tag):
        tag = bump(highest, "")
    safe_sources(root)
    output.mkdir(parents=True, exist_ok=True)
    archive, digest = package(root, output, tag)
    manifest = dict(schema=1, product="herdr-chibi", version=tag, commit=head, asset=archive.name,
                    size=archive.stat().st_size, sha256=digest, herdr_min=herdr_min(root))
    (output / "release.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
    (output / "notes.md").write_text(git("log", "--format=- %s", changes) + "\n")
    smoke(archive, scratch)
    print(f"tag={tag}\nsha256={digest}")


def confirm(tag, home):
    require(VERSION.fullmatch(tag), "Invalid release tag")
    previous = max((t for t in tags("--merged", "HEAD") if version(t) < version(tag)),
                   key=version, default=None)
    require(previous, "No previous release to upgrade")
    engine = runpy.run_path("shell/herdr_update.py")
    source = home / "previous"
    deadline = time.monotonic() + 120

    def retry(reason):
        require(time.monotonic() + 5 <= deadline, str(reason))
        time.sleep(5)

    while True:
        try:
            info = engine["release"](previous)
            payload = engine["archive"](info)
            break
        except OSError as exc:
            retry(exc)
    engine["unpack"](payload, "sha256:" + info["sha256"], source, previous)
    for name in ("pgrep", "systemctl"):
        stub = home / name
        stub.write_text("#!/bin/sh\nexit 1\n")
        stub.chmod(0o755)
    env = dict(HOME=str(home), PATH=f"{home}:/usr/bin:/bin", LANG="C.UTF-8",
               XDG_RUNTIME_DIR=str(home), HERDR_WIN_USERS=str(home / "Users"))
    cli = home / ".local/share/herdr-chibi/shell/chibi.py"

    def run(*args):
        return subprocess.check_output([sys.executable, "-I", "-B", *args], cwd=home, env=env, text=True)

    run(source / "install.py", "--home", home)
    require(json.loads(run(cli, "verify", "--json"))["installed"] == previous, "Wrong initial version")
    while True:
        try:
            result = json.loads(run(cli, "update", "--json"))
        except subprocess.CalledProcessError as exc:
            retry(exc.output)
            continue
        if result.get("installed") != previous:
            break
        retry("Latest still points to " + previous)
    report = json.loads(run(cli, "verify", "--json"))
    if VERSION.fullmatch(report["installed"]) and version(report["installed"]) > version(tag):
        print(f"{tag} was superseded by {report['installed']}")
        return
    require(report["installed"] == tag and report["verified"] > 0, f"Expected {tag}, got {report}")
    try:  # the previous updater did the work above, so ask the new one to find the release as well
        found = json.loads(run(cli, "check", "--json")).get("latest")
    except subprocess.CalledProcessError as exc:
        found = exc.output
    require(found == tag, f"The new updater cannot find its own release: {found}")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("--output", type=Path, required=True)
    commands.add_parser("confirm").add_argument("tag")
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            if args.command == "build":
                build(args.output, Path(tmp))
            else:
                confirm(args.tag, Path(tmp))
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, tarfile.TarError) as exc:
        sys.exit(f"Release stopped. {exc}")
