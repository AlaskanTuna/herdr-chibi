"""Offline checks of signed discovery, the install journal and user timers."""
import hashlib
import io
import json
import shutil
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

import install
from shell import herdr_update as u
from test_update import go, stub, tar, calls

OLD = "v1.0.1"
NEW = "v1.1.0"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    stub(tmp_path, "pgrep", 'test "$2" = herdr-app || exit 2; exit 1')
    stub(tmp_path, "systemctl", 'echo "$@" >> "$HOME/systemctl"')
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:/usr/bin:/bin")
    monkeypatch.setattr(u, "BASE", tmp_path / ".local/share/herdr-chibi-update")
    monkeypatch.setattr(u, "UNITS", tmp_path / ".config/systemd/user")
    monkeypatch.setattr(u, "SHARE", tmp_path / ".local/share/herdr-chibi", raising=False)
    monkeypatch.setattr(u, "TASKLIST", str(tmp_path / "bin/tasklist.exe"))
    monkeypatch.delenv("HERDR_TASKLIST", raising=False)
    monkeypatch.setattr(u, "fetch", lambda *_: pytest.fail("unexpected download"), raising=False)
    u.BASE.mkdir(parents=True)
    return tmp_path


def manifest(tag=OLD, app=None):
    marker = u.SHARE / "shell/VERSION"
    marker.parent.mkdir(parents=True, exist_ok=True)
    file = marker if tag else marker.with_name("source")
    file.write_text(tag or "source")
    data = {"files": {str(file): {"sha": hashlib.sha256(file.read_bytes()).hexdigest()}}}
    if app:
        data["app"] = str(app)
    (u.SHARE / "manifest.json").write_text(json.dumps(data))
    return file


def bundle(home, tag=NEW):
    archive, digest = tar(home, version=tag)
    return dict(schema=1, product="herdr-chibi", version=tag, asset=f"herdr-chibi-{tag}.tar.gz",
                size=archive.stat().st_size, sha256=digest, commit="a"*40, herdr_min=None)


def signed(home, monkeypatch, data, namespace="herdr-chibi-release", wrong=False):
    for name in ("sign", "other"):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test",
                        "-f", home / name], check=True)
    key = (home / ("other.pub" if wrong else "sign.pub")).read_text().split()
    monkeypatch.setattr(u, "SIGNERS", "herdr-chibi " + " ".join(key[:2]))
    return subprocess.check_output(["ssh-keygen", "-Y", "sign", "-n", namespace, "-f", home / "sign"], input=data)


@pytest.mark.parametrize("case", ["namespace", "key", "altered", "missing", "extra"])
def test_signed_bytes(home, monkeypatch, case):
    info = dict(bundle(home), future=True)
    data = json.dumps(info).encode()
    sig = signed(home, monkeypatch, data, "wrong" if case == "namespace" else "herdr-chibi-release", case == "key")
    if case == "missing":
        monkeypatch.setenv("PATH", str(home / "bin"))
    urls = []

    def fetch(url, limit):
        urls.append(url)
        return sig if url.endswith(".sig") else data + (b" " if case == "altered" else b"")

    monkeypatch.setattr(u, "fetch", fetch)
    if case == "extra":
        assert u.latest() == info
    else:
        with pytest.raises(ValueError):
            u.latest()
    assert urls == [u.LATEST_URL, f"https://github.com/AlaskanTuna/herdr-chibi/releases/download/{NEW}/release.json.sig"]


@pytest.mark.parametrize("field,bad", [("schema", True), ("product", "other"), ("version", "../v1"),
                                       ("commit", "x"*40), ("asset", "../a"), ("size", False),
                                       ("size", -1), ("sha256", "a"), ("herdr_min", "1.2")])
def test_validate(home, monkeypatch, field, bad):
    monkeypatch.setattr(u, "fetch", lambda *_: json.dumps(dict(bundle(home), **{field: bad})).encode())
    monkeypatch.setattr(u, "verify_signature", lambda *_: None)
    with pytest.raises(ValueError):
        u.latest()


@pytest.mark.parametrize("problem", ["offline", "truncated", "signature", "size", "hash"])
def test_retry_discovery(home, monkeypatch, problem):
    manifest()
    info = bundle(home)
    payload = (home / "d.tar").read_bytes()
    mode = problem

    def fetch(url, limit):
        if mode == "offline":
            raise OSError("offline")
        if url.endswith(".json"):
            return b"{" if mode == "truncated" else json.dumps(info).encode()
        if url.endswith(".sig"):
            return b"bad" if mode == "signature" else b"good"
        return payload[:-1] if mode == "size" else b"x"*len(payload) if mode == "hash" else payload

    def verify(data, sig):
        if sig != b"good":
            raise ValueError("mismatch")

    monkeypatch.setattr(u, "fetch", fetch)
    monkeypatch.setattr(u, "verify_signature", verify)
    with pytest.raises((ValueError, OSError)):
        u.find(True)
    assert not u.pending() and u.installed() == OLD
    mode = ""
    u.find(True)
    assert u.pending()["version"] == NEW


def test_discovery_policy_and_marker_recovery(home, monkeypatch):
    manifest(None)
    assert u.installed() == "source"
    u.find(True)
    app = home / "app"
    app.mkdir()
    manifest(app=app)
    u.save("auto.json", {"on": False})
    u.find(True)
    u.save("auto.json", {"on": True})
    monkeypatch.setattr(u, "fetch", lambda *_: b"offline")
    info = dict(bundle(home), herdr_min="2.0.0")
    monkeypatch.setattr(u, "latest", lambda: info)
    notes = app / "update-notes.json"
    notes.write_text('{"last_run":"1.9.0"}')
    u.find(True)
    notes.write_text("{")
    u.save("skip.json", {"versions": [NEW]})
    u.find(True)
    assert not u.pending()
    monkeypatch.setattr(u, "fetch", lambda *_: (home / "d.tar").read_bytes())
    u.find(False)
    assert u.pending()["rollback"] is False
    marker = u.BASE / "pending"
    marker.unlink()
    u.save("skip.json", {"versions": []})
    notice = u.BASE / "notice"
    assert notice.read_text().strip() == f"Herdr Chibi {NEW} is ready. It installs when you close Herdr."
    notice.rename(u.BASE / "notice.shown")
    u.find(True)
    assert marker.exists() and not notice.exists()
    assert u.install(True)[0] == 0
    assert not marker.exists()
    assert notice.read_text().strip() == f"Herdr Chibi is now {NEW}. Turn automatic updates off with: herdr-chibi auto off"


@pytest.mark.parametrize("left", [True, False])
def test_installed_notice_after_a_silent_finish(home, left):
    """An older updater, or a kill at the end, leaves the marker and no message."""
    manifest(NEW)
    u.save("ready.json", {"version": NEW, "files": {}, "rollback": False})
    (u.BASE / "notice.shown").write_text(u.ready_message(NEW) + "\n")
    marker = u.BASE / "pending"
    if left:
        marker.touch()
    assert u.pending() is None
    assert not marker.exists()
    notice = u.BASE / "notice"
    assert notice.exists() is left
    if left:
        assert notice.read_text().startswith(f"Herdr Chibi is now {NEW}.")


def test_stale_queue(home):
    manifest(NEW)
    u.save("installed.json", {"version": "v1.0.0"})
    u.save("ready.json", {"version": OLD})
    (u.BASE / "pending").touch()
    assert not u.pending() and not (u.BASE / "pending").exists()
    for tag in (OLD, NEW):
        p, digest = tar(home, version=tag)
        assert u.stage(p, digest, tag)[0] == 1
    assert not calls(home)
    p, digest = tar(home, version=OLD)
    assert u.stage(p, digest, OLD, rollback=True)[0] == 0
    assert u.pending()["rollback"]


def test_windows_without_machine(home):
    manifest(app="/mnt/c/test")
    assert u.app_open() is None
    stub(home, "tasklist.exe", """echo '"HERDR-APP.EXE","123"'""")
    assert u.app_open() is True
    assert u.stage(*tar(home, version=NEW), NEW)[0] == 0
    assert u.install(True)[0] == 0 and not calls(home)
    stub(home, "tasklist.exe", """echo '"System","4"'""")
    assert u.app_open() is False
    stub(home, "pgrep", "exit 2")
    assert u.app_open() is None


@pytest.mark.parametrize("case", ["open", "unmounted", "unknown"])
def test_race(home, monkeypatch, case):
    app = home / "app"
    app.mkdir()
    manifest(app=app)
    u.stage(*tar(home, version=NEW), NEW)
    checks = iter([False, True if case == "open" else None])

    def probe():
        if case == "unmounted":
            app.rmdir()
            return False
        return next(checks)

    monkeypatch.setattr(u, "app_open", probe)
    assert u.install(True)[0] == 0 and not calls(home)
    assert not u.load("fails.json").get("count")


def test_edits_and_args(home):
    app = home / "custom app"
    app.mkdir()
    file = manifest(app=app)
    u.stage(*tar(home, version=NEW), NEW, "--herdr-opens-app")
    file.write_text("v1.0.2")
    assert u.install(True)[0] == 1 and not calls(home)
    assert str(file) in (u.BASE / "notice").read_text()
    assert file.read_text() == "v1.0.2"
    file.write_text(OLD)
    assert u.install(True)[0] == 0
    assert calls(home) == [f"--herdr-opens-app --app-home {app}", "--verify"]


def test_retry_then_restore(home, monkeypatch):
    u.stage(*tar(home, version=OLD), OLD)
    assert u.install(False)[0] == 0
    clock = [100]
    monkeypatch.setattr(u.time, "time", lambda: clock[0])
    u.stage(*tar(home, version=NEW), NEW)
    real = subprocess.run

    def run(cmd, **kwargs):
        if cmd[-1] == "selftest" and u.installed() == NEW:
            return subprocess.CompletedProcess(cmd, 1, "", "broken")
        return real(cmd, **kwargs)

    monkeypatch.setattr(u.subprocess, "run", run)
    for now, count in [(100, 1), (159, 1), (160, 2)]:
        clock[0] = now
        u.install(True)
        assert u.load("fails.json")["count"] == count
        assert len(calls(home)) == 2 + count*2
    clock[0] = 220
    u.install(True)
    assert len(calls(home)) == 10
    assert u.installed() == OLD and NEW in u.load("skip.json")["versions"]
    assert NEW in (u.BASE / "notice").read_text()
    assert not u.pending()


def test_known_fallback_and_cleanup(home, monkeypatch):
    manifest()
    old = bundle(home, OLD)
    data = (home / "d.tar").read_bytes()
    monkeypatch.setitem(u.KNOWN, OLD, old["sha256"])
    (u.BASE / "src-v0.0.1").mkdir()
    u.stage(*tar(home, version=NEW), NEW)
    assert not (u.BASE / "src-v0.0.1").exists()
    assert u.install(False)[0] == 0
    assert u.load("previous.json") == {"version": OLD}
    monkeypatch.setattr(u, "fetch", lambda *_: b"bad")
    with pytest.raises(ValueError):
        u.rollback()
    monkeypatch.setattr(u, "fetch", lambda *_: data)
    u.rollback()
    u.install(False)
    assert u.installed() == OLD and NEW in u.load("skip.json")["versions"]


def test_units(home, monkeypatch):
    assert go(home, "--enable").returncode == 1
    assert not (home / "systemctl").exists()
    monkeypatch.setattr(u.pwd, "getpwuid", lambda _: SimpleNamespace(pw_dir=str(home)))
    u.UNITS.mkdir(parents=True, exist_ok=True)
    timer = u.UNITS / "herdr-chibi-update.timer"
    timer.write_text(u.TIMER)
    service = u.UNITS / "herdr-chibi-update.service"
    service.write_text(u.SERVICE)
    assert u.enable()[0] == 0
    assert (u.BASE / "herdr_update.py").read_bytes() == Path(u.__file__).read_bytes()
    assert "OnCalendar=minutely" in timer.read_text()
    assert "ConditionPathExists=%h/.local/share/herdr-chibi-update/pending" in service.read_text()
    assert "--auto" in service.read_text()
    check = (u.UNITS / "herdr-chibi-check.timer").read_text()
    assert all(s in check for s in ("OnCalendar=hourly", "RandomizedDelaySec=30min", "Persistent=true"))
    assert "--check" in (u.UNITS / "herdr-chibi-check.service").read_text()
    actions = (home / "systemctl").read_text()
    assert all(f"herdr-chibi-{s}.timer" in actions for s in ("update", "check")) and "enable --now" in actions
    assert u.enable()[0] == 0
    timer.write_text("personal")
    code, message = u.enable()
    assert code == 1 and timer.name in message and timer.read_text() == "personal"
    u.disable(remove=True)
    assert timer.read_text() == "personal" and not service.exists()
    assert "disable --now" in (home / "systemctl").read_text()
    assert not u.auto_state()["on"]
    timer.unlink()
    stub(home, "systemctl", "exit 1")
    code, message = u.enable()
    assert code == 1 and "manual" in message.lower()


def test_cli(home):
    for action in ("off", "status", "on"):
        proc = subprocess.run([sys.executable, "-I", str(Path(u.__file__).with_name("chibi.py")),
                               "auto", action, "--json"], capture_output=True, text=True)
        assert json.loads(proc.stdout)["on"] == (action == "on")
    assert not (home / "systemctl").exists()


def test_no_write_failure_still_protects_edits(home, monkeypatch):
    file = manifest()
    u.stage(*tar(home, version=NEW), NEW)
    monkeypatch.setenv("FAIL", "1")
    assert u.install(False)[0] == 1
    monkeypatch.delenv("FAIL")
    file.write_text("v1.0.2")
    assert u.install(False)[0] == 1
    assert file.read_text() == "v1.0.2" and len(calls(home)) == 1


def test_missing_collector_is_not_a_legacy_selftest(home, monkeypatch):
    u.stage(*tar(home, version=NEW), NEW)
    real = subprocess.run

    def run(cmd, **kwargs):
        result = real(cmd, **kwargs)
        if cmd[-1] == "--verify":
            (u.SHARE / "collector/chibi_data.py").unlink()
        return result

    monkeypatch.setattr(u.subprocess, "run", run)
    assert u.install(False)[0] == 1
    assert not u.load("installed.json")


def test_automatic_install_ignores_skipped_ready(home):
    manifest()
    u.stage(*tar(home, version=NEW), NEW)
    u.save("skip.json", {"versions": [NEW]})
    u.install(True)
    assert not calls(home)
    assert u.install(False)[0] == 0 and u.installed() == NEW


def test_retry_partial_write_but_protect_next_version(home, monkeypatch):
    file = manifest()
    u.stage(*tar(home, version=NEW), NEW)
    real = subprocess.run

    def run(cmd, **kwargs):
        if "install.py" in cmd:
            data = u.manifest()
            data["stopped"] = {"path": str(file)}
            (u.SHARE / "manifest.json").write_text(json.dumps(data))
            return subprocess.CompletedProcess(cmd, 1, "", "partial")
        return real(cmd, **kwargs)

    monkeypatch.setattr(u.subprocess, "run", run)
    assert u.install(False)[0] == 1
    monkeypatch.setattr(u.subprocess, "run", real)
    assert u.install(False)[0] == 0 and u.installed() == NEW
    tag = "v1.2.0"
    u.stage(*tar(home, version=tag), tag)
    file.write_text("v1.1.1")
    assert u.install(False)[0] == 1


def test_real_marker_interruption(home, monkeypatch):
    manifest()
    monkeypatch.setattr(u, "latest", lambda: info)
    info = bundle(home)
    monkeypatch.setattr(u, "fetch", lambda *_: (home / "d.tar").read_bytes())
    save = u.save

    def interrupt(name, data):
        save(name, data)
        if name == "ready.json":
            raise SystemExit

    monkeypatch.setattr(u, "save", interrupt)
    with pytest.raises(SystemExit):
        u.find(True)
    assert not (u.BASE / "pending").exists()
    monkeypatch.setattr(u, "save", save)
    u.find(True)
    assert (u.BASE / "pending").exists()
    assert NEW in (u.BASE / "notice").read_text()


def test_retention_and_offline_rollback(home):
    for tag in ("v1.0.0", OLD, NEW):
        u.stage(*tar(home, version=tag), tag)
        assert u.install(False)[0] == 0
    assert {p.name for p in u.BASE.glob("src-*")} == {f"src-{OLD}", f"src-{NEW}"}
    assert u.rollback()["installed"] == OLD
    assert u.installed() == OLD


@pytest.mark.parametrize("edit", ["invalid", None])
def test_version_marker_edits_stop_with_path(home, edit):
    marker = manifest()
    u.stage(*tar(home, version=NEW), NEW)
    if edit:
        marker.write_text(edit)
    else:
        marker.unlink()
    assert u.install(True)[0] == 1 and not calls(home)
    assert str(marker) in (u.BASE / "notice").read_text()


@pytest.mark.parametrize("reason", ["the Windows app is running", "drive is not mounted", "Cannot tell whether Herdr is closed"])
def test_installer_guard_is_a_wait(home, monkeypatch, reason):
    manifest()
    u.stage(*tar(home, version=NEW), NEW)
    real = subprocess.run

    def run(cmd, **kwargs):
        if "install.py" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", reason + ". Nothing was changed.")
        return real(cmd, **kwargs)

    monkeypatch.setattr(u.subprocess, "run", run)
    assert u.install(True)[0] == 0
    assert not u.load("fails.json").get("count") and u.pending()


def test_rollback_command_and_off_check(home, monkeypatch):
    for tag in (OLD, NEW):
        u.stage(*tar(home, version=tag), tag)
        assert u.install(False)[0] == 0
    u.save("auto.json", {"on": False})
    monkeypatch.setattr(sys, "argv", ["herdr_update.py", "--check"])
    assert u.main() == 0
    result = subprocess.check_output([sys.executable, "-I", Path(u.__file__).with_name("chibi.py"),
                                      "rollback", "--json"])
    assert json.loads(result)["installed"] == OLD
    assert not u.auto_state()["on"]


@pytest.mark.parametrize("mode", ["early", "offline", "signature", "version", "product", "size", "hash"])
def test_first_rollback_from_signed_tag(home, monkeypatch, mode):
    manifest(NEW)
    old = bundle(home)
    payload = (home / "d.tar").read_bytes()
    next_release = bundle(home, "v1.2.0")
    newer = (home / "d.tar").read_bytes()
    monkeypatch.setattr(u, "latest", lambda: next_release)
    if mode == "version":
        old.update(version="v1.3.0", asset="herdr-chibi-v1.3.0.tar.gz")
    if mode == "product":
        old["product"] = "wrong"
    if mode == "size":
        old["size"] += 1
    data = json.dumps(old).encode()
    sig = signed(home, monkeypatch, data)
    requests = []

    def fetch(url, limit):
        if url == u.asset_url("v1.2.0", next_release["asset"]):
            return newer
        requests.append(url)
        if mode != "early" and u.installed() == NEW:
            raise OSError("unavailable")
        return {u.asset_url(NEW, "release.json"): data,
                u.asset_url(NEW, "release.json.sig"): b"bad" if mode == "signature" else sig,
                u.asset_url(NEW, old["asset"]): bytes(len(payload)) if mode == "hash" else payload}[url]

    monkeypatch.setattr(u, "fetch", fetch)
    assert u.find(True)["state"] == "ready"
    if mode == "early":
        assert (u.BASE / f"src-{NEW}/install.py").exists()
        monkeypatch.setattr(u, "fetch", lambda *_: pytest.fail("not cached"))
    assert u.install(True)[0] == 0
    if mode in ("early", "offline"):
        assert u.rollback()["installed"] == NEW
    else:
        with pytest.raises(ValueError):
            u.rollback()
        assert u.installed() == "v1.2.0"
    assert u.asset_url(NEW, "release.json.sig") in requests


@pytest.mark.parametrize("target", ["rollback", "newer", "edit", "resume"])
def test_interrupted_install(home, monkeypatch, target):
    u.stage(*tar(home, version=OLD), OLD)
    assert u.install(False)[0] == 0
    marker = u.SHARE / "shell/VERSION"
    u.stage(*tar(home, version=NEW), NEW)

    def interrupt(*args):
        data = u.manifest()
        rec = data["files"][str(marker)]
        rec.update(prev=[rec["sha"]], sha=hashlib.sha256(NEW.encode()).hexdigest())
        data["stopped"] = {"path": str(marker)}
        (u.SHARE / "manifest.json").write_text(json.dumps(data))
        if target == "resume":
            marker.write_text(NEW)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(u, "run_installer", interrupt)
        with pytest.raises(SystemExit):
            u.install(False)
    if target == "resume":
        from shell import chibi
        monkeypatch.setattr(chibi, "engine", u)
        monkeypatch.setattr(u, "latest", lambda: bundle(home))
        u.save("auto.json", {"on": False})
        assert chibi.run(SimpleNamespace(command="check"))["state"] != "current"
        assert chibi.run(SimpleNamespace(command="update"))["state"] == "installed"
        assert not u.load("fails.json")
        return
    if target == "edit":
        marker.write_text("v1.0.2")
        assert u.install(False)[0] == 1 and marker.read_text() == "v1.0.2"
        assert str(marker) in (u.BASE / "notice").read_text()
        return
    if target == "rollback":
        u.restore(OLD, NEW)
        assert u.install(True)[0] == 0 and u.installed() == OLD
    else:
        u.stage(*tar(home, version="v1.2.0"), "v1.2.0")
        assert u.install(True)[0] == 0 and u.installed() == "v1.2.0"
    assert not u.pending() and not u.load("fails.json")


def test_skip_precedes_rollback_queue(home, monkeypatch):
    for tag in (OLD, NEW):
        u.stage(*tar(home, version=tag), tag)
        assert u.install(False)[0] == 0
    save = u.save

    def interrupt(name, data):
        save(name, data)
        if name == "ready.json":
            raise SystemExit

    monkeypatch.setattr(u, "save", interrupt)
    with pytest.raises(SystemExit):
        u.rollback()
    assert NEW in u.load("skip.json").get("versions", [])


@pytest.mark.parametrize("output,state", [
    ("INFO: Keine Aufgaben entsprechen den Kriterien.", None),
    ("情報: 指定された条件に一致するタスクは実行されていません。", None),
    ('"System","4","herdr-app.exe"', False), ('"svchost.exe","2"', False),
    ('"explorer.exe","3"', False), ('"csrss.exe","4"', False),
    ('"System","4"\n"HERDR-APP.EXE","5"', True), ('"other-herdr-app.exe","5"', None)])
def test_windows_csv(home, output, state):
    manifest(app="/mnt/c/app")
    stub(home, "tasklist.exe", f"""test "$*" = "/FO CSV /NH" || exit 2
echo '{output}'""")
    assert u.app_open() is state
    assert install.app_running() is state


def test_custom_mount_and_resolved_app(home, monkeypatch):
    monkeypatch.setattr(u, "TASKLIST", None)
    drive = home / "c"
    app = drive / "Users/app"
    app.mkdir(parents=True)
    link = home / "link"
    link.symlink_to(app)
    manifest(app=link)
    exe = drive / "Windows/System32/tasklist.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("""#!/bin/sh
echo '"herdr-app.exe","42"'
""")
    exe.chmod(0o755)
    for module in (install, u):
        monkeypatch.setattr(module, "open", lambda _: io.StringIO(
            f"1 2 3 / {drive} rw - 9p C rw,aname=drvfs\n"), raising=False)
    assert u.app_open() is True
    with pytest.raises(SystemExit, match="is running"):
        install.Installer(home / "other", app=link).guard_app()


def test_first_enable_during_install(home, monkeypatch):
    monkeypatch.setattr(u.pwd, "getpwuid", lambda _: SimpleNamespace(pw_dir=str(home)))
    monkeypatch.setenv("CHIBI_UPDATING", "1")
    assert u.enable()[0] == 0
    script = u.BASE / "herdr_update.py"
    assert script.read_bytes() == Path(u.__file__).read_bytes()
    script.write_text("working engine")
    u.enable()
    assert script.read_text() == "working engine"


@pytest.mark.parametrize("output,active", [("enabled\nenabled", True), ("enabled\ndisabled", False), ("", None)])
def test_timer_status(home, monkeypatch, output, active):
    assert u.auto_state() == {"on": True, "active": None}
    monkeypatch.setattr(u.pwd, "getpwuid", lambda _: SimpleNamespace(pw_dir=str(home)))
    stub(home, "systemctl", f"""test "$*" = "--user is-enabled herdr-chibi-check.timer herdr-chibi-update.timer" || exit 2
echo '{output}'""")
    assert u.auto_state() == {"on": True, "active": active}


def test_cli_leaves_no_bytecode(home):
    for name in ("chibi.py", "herdr_update.py"):
        shutil.copy(Path(u.__file__).with_name(name), home)
    subprocess.run([sys.executable, "-I", home / "chibi.py", "auto", "status"], check=True)
    assert not (home / "__pycache__").exists()


@pytest.mark.parametrize("edited_later", [False, True])
def test_a_file_damaged_by_the_install_is_not_a_user_edit(home, monkeypatch, edited_later):
    file = manifest()
    u.stage(*tar(home, version=NEW), NEW)
    real = u.run_installer

    def damaging(src, args):
        real(src, args)
        file.write_text("half")
        raise ValueError("does not match")

    monkeypatch.setattr(u, "run_installer", damaging)
    assert u.install(False)[0] == 1
    assert u.load("fails.json")["damaged"] == {str(file): u.checksum(file)}
    if edited_later:
        file.write_text("mine")
    monkeypatch.setattr(u, "run_installer", real)
    code, message = u.install(False)
    assert (code, file.read_text() == "mine") == ((1, True) if edited_later else (0, False)), message


@pytest.mark.parametrize("state", ["missing", "original", "inplace", "edited"])
def test_a_kill_between_the_record_and_the_write_continues(home, state):
    """The installer records a new file first, so a kill can leave it absent or as it was."""
    file = manifest()
    u.stage(*tar(home, version=NEW), NEW)
    data = u.manifest()
    new = u.SHARE / "collector/new.py"
    new.parent.mkdir(exist_ok=True)
    record = {"sha": "0" * 64}
    if state == "original":
        (u.SHARE / "backup/files").mkdir(parents=True)
        (u.SHARE / "backup/files/x").write_text("theirs")
        new.write_text("theirs")
        record["original"] = "files/x"
    if state == "inplace":
        new.write_text("ha")
        data["inplace"] = {"path": str(new)}
    if state == "edited":
        new.write_text("mine")
    u.save("fails.json", {"version": NEW, "previous": u.installed(), "count": 0, "before": u.manifest_hash()})
    data["files"][str(new)] = record
    (u.SHARE / "manifest.json").write_text(json.dumps(data))
    code, message = u.install(False)
    assert code == (1 if state == "edited" else 0), message
    assert file.exists()


def test_app_opening_during_an_install_does_not_block_the_next_try(home, monkeypatch):
    file = manifest()
    u.stage(*tar(home, version=NEW), NEW)
    real, reasons = u.run_installer, iter(["", "", "Close the Herdr window first"])

    def interrupted(src, args):
        real(src, args)
        file.unlink()
        raise ValueError("copy failed")

    monkeypatch.setattr(u, "wait_reason", lambda: next(reasons, ""))
    monkeypatch.setattr(u, "run_installer", interrupted)
    u.install(True)
    assert not u.load("fails.json")["count"]
    monkeypatch.setattr(u, "run_installer", real)
    assert u.install(True)[0] == 0 and u.installed() == NEW


def test_recovery_continues_when_the_skip_was_saved_but_not_the_rollback(home, monkeypatch):
    manifest()
    old = u.installed()
    u.stage(*tar(home, version=NEW), NEW)
    u.save("skip.json", {"versions": [NEW]})
    u.save("fails.json", {"version": NEW, "previous": old, "count": u.MAX_FAILS})
    seen = []
    monkeypatch.setattr(u, "restore", lambda previous, failed: seen.append((previous, failed)))
    monkeypatch.setattr(u, "apply", (lambda real: lambda auto, messages=None: real(auto, messages) if not seen else (0, ""))(u.apply))
    u.install(True)
    assert seen == [(old, NEW)]
