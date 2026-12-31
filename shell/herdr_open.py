#!/usr/bin/env python3
"""Open the Herdr desktop app, and show a space for a folder in it.

    herdr_open.py [FOLDER]

A design update that waits (herdr_update.py) is installed before the window opens.

Used by the `herdr` function of the ~/.bashrc block (install.py --herdr-opens-app). Starts `herdr-app` detached and quiet when it
is not running, waits up to 30 s (HERDR_OPEN_WAIT) for it to answer, then, unless FOLDER is the home folder, shows the space
that has FOLDER (`herdr-app ls`, `herdr-app do space.select --id ID`) or makes one named after the folder (`space.new --name N
--folder F`). When the app was already open it only does that last part. Prints nothing on success; on a failure, one short
line on stderr and exit status 1. Standard library only. All arguments go to herdr-app as an argument list, never through a
shell, so names with spaces and quotes work.
"""
import fcntl
import glob
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import time


def find_app():
    """herdr-app on the PATH, else the Windows app in its usual place (WSL terminals older than the app lack the PATH entry)."""
    users = glob.escape(os.environ.get("HERDR_WIN_USERS", "/mnt/c/Users"))
    found = sorted(glob.glob(f"{users}/*/AppData/Local/Programs/herdr-app/herdr-app.exe"))
    return shutil.which("herdr-app") or shutil.which("herdr-app.exe") or (found[0] if found else None)


def wait_budget(default=30):
    try:
        return float(os.environ.get("HERDR_OPEN_WAIT", str(default)))
    except ValueError:
        return float(default)


def call(app, deadline, *args):
    """herdr-app with args: the finished process, or None (cannot start, or too slow)."""
    left = deadline - time.time()
    if left <= 0:
        return None
    try:
        return subprocess.run([app, *args], capture_output=True, text=True, timeout=min(left, 5), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def up(app, deadline):
    r = call(app, deadline, "status")
    return r is not None and r.returncode == 0


def same_folder(a, b):
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (OSError, TypeError, ValueError):
        return False


def spaces_of(app, deadline):
    r = call(app, deadline, "ls")
    if r is None or r.returncode != 0:
        return None
    try:
        out = json.loads(r.stdout).get("spaces")
    except (ValueError, AttributeError):
        return None
    return out if isinstance(out, list) else None


def update_first(guard):
    """Return with the update lock held through startup, or time out safely."""
    script = Path(__file__).with_name("herdr_update.py")
    deadline = time.monotonic() + min(600, wait_budget(600))
    announced = False
    try:
        pending = subprocess.run([sys.executable, script, "--pending"], capture_output=True, timeout=10)
        if pending.returncode == 0:
            print("herdr: updating the design first (installing an update)", file=sys.stderr)
            announced = True
            # A timeout must not kill an installer in the middle of a write.
            process = subprocess.Popen([sys.executable, script, "--auto"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            process.wait(timeout=max(0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        return False
    except OSError:
        pass
    while True:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if not announced:
                print("herdr: an update is installing, waiting to open Herdr", file=sys.stderr)
                announced = True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)


def launch(app, budget):
    base = Path.home() / ".local/share/herdr-chibi-update"
    try:
        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (base / "lock").open("a") as guard:
            if not update_first(guard):
                print("herdr: timed out waiting for the update. Herdr was not opened.", file=sys.stderr)
                return False
            deadline = time.time() + budget
            subprocess.Popen([app], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            while not up(app, deadline):
                if time.time() >= deadline:
                    print(f"herdr: the app did not answer within {budget:g} s", file=sys.stderr)
                    return False
                time.sleep(0.3)
    except OSError as exc:
        print(f"herdr: could not start herdr-app: {exc}", file=sys.stderr)
        return False
    return True


def main(argv):
    folder = argv[1] if len(argv) > 1 else os.getcwd()
    app = find_app()
    if not app:
        print("herdr: herdr-app was not found", file=sys.stderr)
        return 1
    budget = wait_budget()
    deadline = time.time() + budget
    launched = not up(app, deadline)
    if launched and not launch(app, budget):
        return 1
    if same_folder(folder, os.path.expanduser("~")):
        return 0
    deadline = time.time() + 5  # the space part has its own few seconds
    spaces = spaces_of(app, deadline)
    if launched:  # its spaces come back a moment after the window answers; do not make a second one for a folder that has one
        settle = min(deadline, time.time() + 2.5)
        while not spaces and time.time() < settle:
            time.sleep(0.3)
            spaces = spaces_of(app, deadline)
    for s in spaces or []:
        if isinstance(s, dict) and s.get("machine") is None and s.get("folder") and same_folder(s["folder"], folder) and s.get("id"):
            r = call(app, deadline, "do", "space.select", "--id", str(s["id"]))
            break
    else:
        name = os.path.basename(folder.rstrip("/")) or folder
        r = call(app, deadline, "do", "space.new", "--name", name, "--folder", folder)
    if r is None or r.returncode != 0:
        print(f"herdr: could not show a space for {folder}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
