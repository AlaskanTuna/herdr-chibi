"""shell/herdr_update.py: installs a staged design only while the app is closed, once, and only when its files are intact."""
import hashlib, io, json, os, subprocess, sys, tarfile, time
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
UPDATE = ROOT / "shell" / "herdr_update.py"
FAKE_INSTALL = '''import os, sys, time
log = os.path.join(os.environ["HOME"], "calls")
time.sleep(float(os.environ.get("SLOW", "0")))
open(log, "a").write(" ".join(sys.argv[1:]) + "|")
sys.exit(int(os.environ.get("FAIL", "0")))
'''


def stub(home, name, body):
    d = home / "bin"; d.mkdir(exist_ok=True)
    p = d / name; p.write_text("#!/bin/sh\n" + body); p.chmod(0o755)


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "h"; h.mkdir()
    running(h, False)
    return h


def running(home, yes):
    stub(home, "pgrep", f"exit {0 if yes else 1}\n")


def go(home, *args, **env):
    e = {"HOME": str(home), "PATH": f"{home}/bin:/usr/bin:/bin", "HERDR_TASKLIST": str(home / "bin/tasklist.exe"), **env}
    return subprocess.run([sys.executable, str(UPDATE), *args], env=e, capture_output=True, text=True, timeout=60)


def tar(home, body=FAKE_INSTALL, name="install.py"):
    p = home / "d.tar"
    with tarfile.open(p, "w") as t:
        for n, b in ((name, body), ("mods/a/main.js", "x")):
            i = tarfile.TarInfo(n); i.size = len(b); t.addfile(i, io.BytesIO(b.encode()))
    return p, hashlib.sha256(p.read_bytes()).hexdigest()


def stage(home, version="v1", args=()):
    p, sha = tar(home)
    r = go(home, "--stage", str(p), "--sha", sha, "--version", version, *args)
    assert r.returncode == 0, r.stderr
    return r


def calls(home):
    p = home / "calls"
    return p.read_text().split("|")[:-1] if p.exists() else []


def test_nothing_staged_is_quiet(home):
    r = go(home, "--auto")
    assert (r.returncode, r.stdout, r.stderr, calls(home)) == (0, "", "", [])


def test_installs_once_then_is_up_to_date(home):
    stage(home)
    assert go(home, "--auto").returncode == 0
    assert calls(home) == ["", "--verify"]
    go(home, "--auto")
    assert len(calls(home)) == 2
    assert "up to date" in go(home).stdout


def test_never_while_the_app_is_open(home):
    stage(home); running(home, True)
    assert go(home, "--auto").returncode == 0 and calls(home) == []
    r = go(home)
    assert r.returncode == 1 and "Close the Herdr window" in r.stdout and calls(home) == []
    running(home, False); go(home, "--auto")
    assert len(calls(home)) == 2


def test_the_windows_app_is_asked_for_and_unknown_means_wait(home):
    stage(home, args=("--install-args=--app-home /mnt/c/x --fonts /f",))
    go(home, "--auto")                                     # no tasklist.exe: cannot tell
    assert calls(home) == []
    stub(home, "tasklist.exe", "echo 'herdr-app.exe 123 Console'\n"); go(home, "--auto")
    assert calls(home) == []
    stub(home, "tasklist.exe", "echo 'INFO: No tasks are running'\n"); go(home, "--auto")
    assert calls(home) == ["--app-home /mnt/c/x --fonts /f", "--verify"]


def test_install_args_are_remembered(home):
    stage(home, args=("--install-args=--herdr-opens-app",)); go(home, "--auto")
    stage(home, "v2"); go(home, "--auto")
    assert calls(home) == ["--herdr-opens-app", "--verify"] * 2


def test_a_damaged_file_is_not_installed(home):
    stage(home)
    f = next((home / ".local/share/herdr-chibi-update").glob("src-*/mods/a/main.js")); f.write_text("y")
    r = go(home)
    assert r.returncode == 1 and "damaged" in r.stdout and calls(home) == []


def test_a_damaged_download_is_refused(home):
    p, _ = tar(home)
    r = go(home, "--stage", str(p), "--sha", "0" * 64, "--version", "v1")
    assert r.returncode == 1 and not (home / ".local/share/herdr-chibi-update/ready.json").exists()


def test_auto_gives_up_after_three_failures_but_a_person_can_still_try(home):
    stage(home)
    for _ in range(5): go(home, "--auto", FAIL="1")
    assert len(calls(home)) == 3
    assert go(home).returncode == 0 and len(calls(home)) == 5
    assert "failed" in (home / ".local/share/herdr-chibi-update/update.log").read_text()


def test_two_at_once_install_once(home):
    stage(home)
    e = {"HOME": str(home), "PATH": f"{home}/bin:/usr/bin:/bin", "SLOW": "0.5"}
    ps = [subprocess.Popen([sys.executable, str(UPDATE), "--auto"], env=e) for _ in range(3)]
    assert [p.wait(30) for p in ps] == [0, 0, 0] and len(calls(home)) == 2


def test_herdr_updates_before_it_opens_a_closed_app_and_not_an_open_one(home):
    stage(home)
    share = home / ".local/share/herdr-chibi/shell"; share.mkdir(parents=True)
    for f in ("herdr_open.py", "herdr_update.py"): (share / f).write_bytes((ROOT / "shell" / f).read_bytes())
    stub(home, "herdr-app", 'H="$HOME"; case "$1" in "") echo open >> "$H/calls.app"; cp "$H/calls" "$H/at-open" 2>/dev/null; touch "$H/up";; status) [ -e "$H/up" ];; esac\n')
    e = {"HOME": str(home), "PATH": f"{home}/bin:/usr/bin:/bin"}
    r = subprocess.run([sys.executable, str(share / "herdr_open.py"), str(home)], env=e, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert (home / "at-open").read_text() == "|--verify|"   # installed before the window opened
    assert "updating" in r.stderr


def test_staging_puts_the_newest_script_where_the_timer_runs_it(home):
    p = home / "d.tar"
    with tarfile.open(p, "w") as t:
        t.add(UPDATE, "shell/herdr_update.py")
    assert go(home, "--stage", str(p), "--sha", hashlib.sha256(p.read_bytes()).hexdigest(), "--version", "v1").returncode == 0
    assert (home / ".local/share/herdr-chibi-update/herdr_update.py").read_bytes() == UPDATE.read_bytes()
