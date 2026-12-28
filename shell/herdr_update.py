#!/usr/bin/env python3
"""Install the newest staged Herdr design, only while the Herdr app is closed (agents keep running without its window).

    herdr_update.py                install now if there is something to install, and say what happened
    herdr_update.py --auto         the same, quiet: for the timer (every minute) and for `herdr` before it opens the app
    herdr_update.py --pending      exit status 0 when an update waits
    herdr_update.py --enable       run --auto every minute (a systemd user timer); --disable stops that
    herdr_update.py --stage TAR --sha SHA256 --version V [--install-args=ARGS]
                                   make a finished version ready: nothing is installed before this has succeeded

Everything is in ~/.local/share/herdr-chibi-update: src-V (the files), ready.json (V and a checksum per file, written last),
installed.json, machine.json (this machine's install.py arguments), update.log, and the newest copy of this script (the timer runs it;
after `install.py --uninstall` the timer does nothing). Files are checked against their checksums
before every install, so a copy damaged on disk or in memory is not installed. Standard library only.
"""
import argparse
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

BASE = Path.home() / ".local/share/herdr-chibi-update"
UNITS = Path.home() / ".config/systemd/user"
TASKLIST = os.environ.get("HERDR_TASKLIST", "/mnt/c/Windows/System32/tasklist.exe")  # a timer has no Windows PATH
MAX_FAILS = 3  # --auto stops after this many failures of one version; a person can still run it
SERVICE = """[Unit]
Description=Install a waiting Herdr design update while the app is closed
ConditionPathExists=%h/.local/share/herdr-chibi/manifest.json
ConditionPathExists=%h/.local/share/herdr-chibi-update/ready.json

[Service]
Type=oneshot
ExecStart=/usr/bin/env python3 %h/.local/share/herdr-chibi-update/herdr_update.py --auto
"""
TIMER = """[Unit]
Description=Look for a waiting Herdr design update every minute

[Timer]
OnStartupSec=1min
OnUnitInactiveSec=1min

[Install]
WantedBy=timers.target
"""


def load(name):
    try:
        out = json.loads((BASE / name).read_text())
    except (OSError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def save(name, value):
    tmp = BASE / f".{name}.{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(json.dumps(value))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, BASE / name)


def log(text):
    with open(BASE / "update.log", "a") as f:
        f.write(f"{time.strftime('%F %T')} {text}\n")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hashes(folder):
    return {str(p.relative_to(folder)): sha(p) for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def pending():
    ready = load("ready.json")
    return ready if ready.get("version") and ready["version"] != load("installed.json").get("version") else None


def install_args():
    return shlex.split(load("machine.json").get("args", ""))


def app_open():
    """Is the Herdr app running? None when that cannot be told."""
    try:
        if subprocess.run(["pgrep", "-x", "herdr-app"], capture_output=True, timeout=10).returncode == 0:
            return True
        if not any(a.startswith("/mnt/") for a in install_args()):
            return False
        r = subprocess.run([TASKLIST, "/FI", "IMAGENAME eq herdr-app.exe", "/NH"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return "herdr-app.exe" in r.stdout.decode("utf-8", "replace").lower() if r.returncode == 0 else None


def install(auto):
    """(exit status, what to say)"""
    ready = pending()
    if not ready:
        return 0, "Herdr's design is up to date."
    version = ready["version"]
    fails = load("fails.json")
    failed = fails.get("count", 0) if fails.get("version") == version else 0
    if auto and failed >= MAX_FAILS:
        return 0, ""
    is_open = app_open()
    if is_open:
        return 0 if auto else 1, "Close the Herdr window first (your agents keep running). The update then installs by itself."
    if is_open is None and auto:
        return 0, ""
    src = BASE / f"src-{version}"

    def fail(why):
        save("fails.json", {"version": version, "count": failed + 1})
        log(f"{version} failed: {why}")
        return 1, f"The update {version} failed: {why}. Details: {BASE / 'update.log'}"

    if hashes(src) != ready.get("files"):
        return fail("its files are damaged, so nothing was installed")
    for args in (install_args(), ["--verify"]):
        try:
            r = subprocess.run([sys.executable, "install.py", *args], cwd=src, capture_output=True, text=True, timeout=600,
                               env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        except (OSError, subprocess.SubprocessError) as e:
            return fail(str(e))
        if r.returncode != 0:
            log((r.stdout + r.stderr).strip()[-2000:])
            return fail(f"install.py {' '.join(args)} ended with {r.returncode}")
    save("installed.json", {"version": version, "at": time.strftime("%F %T")})
    log(f"{version} installed")
    return 0, f"Updated Herdr's design to {version}."


def stage(tar, want, version, args):
    if not version.replace("-", "").replace(".", "").isalnum():
        return 1, "The version may have letters, digits, dots and dashes only."
    if sha(tar) != want or sha(tar) != want:
        return 1, "The download is damaged (its checksum is wrong). Nothing was changed."
    new = BASE / f"src-{version}"
    shutil.rmtree(new, ignore_errors=True)
    with tarfile.open(tar) as t:
        t.extractall(new, filter="data")
        for m in t.getmembers():
            if m.isfile() and t.extractfile(m).read() != (new / m.name).read_bytes():
                return 1, f"{m.name} was not written correctly. Nothing was changed."
    if (new / "shell/herdr_update.py").is_file():
        shutil.copyfile(new / "shell/herdr_update.py", BASE / ".script")
        os.replace(BASE / ".script", BASE / "herdr_update.py")
    if args is not None:
        save("machine.json", {"args": args})
    save("ready.json", {"version": version, "files": hashes(new)})
    keep = {new.name, f"src-{load('installed.json').get('version')}"}
    for old in BASE.glob("src-*"):
        if old.name not in keep:
            shutil.rmtree(old, ignore_errors=True)
    log(f"{version} staged")
    return 0, f"{version} is ready to install."


def timer(on):
    if on:
        UNITS.mkdir(parents=True, exist_ok=True)
        (UNITS / "herdr-chibi-update.service").write_text(SERVICE)
        (UNITS / "herdr-chibi-update.timer").write_text(TIMER)
        steps = [["daemon-reload"], ["enable", "--now", "herdr-chibi-update.timer"]]
    else:
        steps = [["disable", "--now", "herdr-chibi-update.timer"]]
    for s in steps:
        r = subprocess.run(["systemctl", "--user", *s], capture_output=True, text=True)
        if r.returncode != 0:
            return 1, r.stderr.strip()
    return 0, "Herdr's design now updates by itself while the app is closed." if on else "Automatic updates are off."


def main():
    ap = argparse.ArgumentParser(description="Install the newest staged Herdr design while the app is closed.")
    for flag in ("--auto", "--pending", "--enable", "--disable"):
        ap.add_argument(flag, action="store_true")
    ap.add_argument("--stage", metavar="TAR")
    ap.add_argument("--sha")
    ap.add_argument("--version")
    ap.add_argument("--install-args")
    a = ap.parse_args()
    if a.pending:
        return 0 if pending() else 1
    if a.auto and not pending():
        return 0
    if a.enable or a.disable:
        code, text = timer(a.enable)
    else:
        BASE.mkdir(parents=True, exist_ok=True)
        with open(BASE / "lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # one at a time; the next one then finds nothing left to do
            if a.stage:
                if not a.sha or not a.version:
                    ap.error("--stage needs --sha and --version")
                code, text = stage(a.stage, a.sha, a.version, a.install_args)
            else:
                code, text = install(a.auto)
    if text and not a.auto:
        print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
