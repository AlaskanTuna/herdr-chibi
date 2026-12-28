#!/usr/bin/env python3
"""Check and install stable Herdr Chibi releases. No GitHub login required."""
import argparse
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

REPO = "AlaskanTuna/herdr-chibi"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
MAX_DOWNLOAD = 32 << 20
MAX_UNPACKED = 96 << 20
SHARE = Path.home() / ".local/share/herdr-chibi"
STAGING = SHARE.with_name("herdr-chibi-update")


def version(tag):
    if not re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag):
        raise ValueError(f"Invalid stable version {tag!r}")
    return tuple(map(int, tag[1:].split(".")))


def fetch(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "herdr-chibi-updater"})
    with urllib.request.urlopen(request, timeout=30) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("Insecure download redirect")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download exceeded the size limit")
    return data


def latest():
    release = json.loads(fetch(API, 1 << 20))
    tag = release["tag_name"]
    version(tag)
    if release["draft"] or release["prerelease"]:
        raise ValueError("Expected a stable GitHub release")
    name = f"herdr-chibi-{tag}.tar.gz"
    asset, = [a for a in release["assets"] if a["name"] == name]
    digest = asset.get("digest") or ""
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Missing GitHub SHA-256 digest")
    return tag, f"https://github.com/{REPO}/releases/download/{tag}/{name}", digest


def unpack(payload, digest, folder, tag):
    if "sha256:" + hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("Release checksum mismatch")
    size = 0
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        for entry in archive:
            path = PurePosixPath(entry.name)
            size += entry.size
            if (not entry.isfile() or entry.size < 0 or path.is_absolute() or ".." in path.parts
                    or str(path) != entry.name or path in seen or len(seen) >= 2000
                    or size > MAX_UNPACKED):
                raise ValueError("Unexpected release archive entry")
            seen.add(path)
            dest = folder / path
            dest.parent.mkdir(exist_ok=True, parents=True)
            with dest.open("xb") as file:
                file.write(archive.extractfile(entry).read())
            dest.chmod(0o755 if entry.mode & 0o111 else 0o644)
    if (folder / "shell/VERSION").read_text().strip() != tag or not (folder / "install.py").is_file():
        raise ValueError("Release contents do not match the selected version")


def read(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def verify(manifest):
    if not manifest.get("files") or manifest.get("stopped"):
        raise ValueError("Installation missing or interrupted. Run install.py to repair it.")
    for name, rec in manifest["files"].items():
        p = Path(name)
        if p.is_symlink() or not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != rec["sha"]:
            raise ValueError(f"Managed file changed or missing. Review it before updating: {p}")
    return len(manifest["files"])


def installed(manifest):
    if not manifest:
        return None
    marker = SHARE / "shell/VERSION"
    if str(marker) not in manifest["files"]:
        return "source"
    tag = marker.read_text().strip()
    version(tag)
    return tag


def app_running():
    if Path("/proc").is_dir():
        for p in Path("/proc").glob("[0-9]*/comm"):
            try:
                if p.read_text().strip() == "herdr-app":
                    return True
            except OSError:
                continue
    return False


def apply(args, manifest, tag, url, digest):
    if manifest:
        verify(manifest)
    app = manifest.get("app") or args.app_home or os.environ.get("HERDR_APP_HOME")
    if app and not Path(app).expanduser().is_dir():
        raise ValueError("App directory unavailable. Check the path or WSL mount.")
    if read(STAGING / "ready.json").get("version") != read(STAGING / "installed.json").get("version"):
        raise ValueError("A staged update is pending. Resolve it with herdr-chibi-update first.")
    if app_running():
        raise ValueError("Close Herdr before installing")
    with tempfile.TemporaryDirectory(prefix="herdr-chibi-") as d:
        folder = Path(d)
        unpack(fetch(url, MAX_DOWNLOAD), digest, folder, tag)
        cmd = [sys.executable, "-I", str(folder / "install.py")]
        if app:
            cmd.extend(["--app-home", str(Path(app).expanduser().resolve())])
        if args.herdr_opens_app:
            cmd.append("--herdr-opens-app")
        if args.fonts:
            cmd.extend(["--fonts", args.fonts])
        if manifest:
            verify(manifest)
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if proc.returncode:
            raise ValueError((proc.stderr or proc.stdout).strip() or "Installer failed")
        new = read(SHARE / "manifest.json")
        count = verify(new)
        if installed(new) != tag:
            raise ValueError("Installer did not record the requested release")
        return {"state": "installed", "installed": tag, "verified": count,
                "messages": proc.stdout.strip().splitlines()}


def run(args):
    manifest = read(SHARE / "manifest.json")
    current = installed(manifest)
    if args.command == "verify":
        return {"state": "verified", "installed": current, "verified": verify(manifest)}
    if args.command == "install" and manifest:
        raise ValueError("Chibi is already installed. Use update.")
    if args.command == "update" and not manifest:
        raise ValueError("No Chibi installation. Use install first.")
    tag, url, digest = latest()
    newer = current in (None, "source") or version(tag) > version(current)
    result = {"state": "available" if newer else "current", "installed": current, "latest": tag}
    if args.command == "check" or not newer:
        return result
    return apply(args, manifest, tag, url, digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "verify", "install", "update"))
    parser.add_argument("--json", action="store_true", help="write one JSON result, including errors")
    parser.add_argument("--app-home", help="existing Herdr app directory for first install")
    parser.add_argument("--fonts", help="font folder for first install")
    parser.add_argument("--herdr-opens-app", action="store_true", help="enable Bash launcher at install")
    args = parser.parse_args()
    try:
        if args.command != "install" and (args.app_home or args.fonts or args.herdr_opens_app):
            raise ValueError("Install flags apply only to a first installation")
        if args.command in ("check", "verify"):
            result = run(args)
        else:
            STAGING.mkdir(parents=True, exist_ok=True, mode=0o700)
            with (STAGING / "lock").open("a") as guard:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                result = run(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError,
            tarfile.TarError, subprocess.SubprocessError) as exc:
        result = {"state": "error", "message": str(exc)}
    if args.json:
        print(json.dumps(result))
    else:
        print(" · ".join(f"{k} {v}" for k, v in result.items() if k != "messages"))
        for message in result.get("messages", []):
            print(message)
    return int(result["state"] == "error")


if __name__ == "__main__":
    sys.exit(main())
