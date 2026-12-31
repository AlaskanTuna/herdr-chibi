"""Installer integration with a disposable account and update engine."""
import os
import pty
import pwd
import subprocess
from types import SimpleNamespace

import pytest

import install

BASE = ".local/share/herdr-chibi-update"
ON = "Automatic updates are on. Herdr Chibi checks GitHub hourly and installs new versions while Herdr is closed."
OFF = "Turn them off with: herdr-chibi auto off"
ENGINE = """
import json
import subprocess
import sys
from pathlib import Path

home = Path.home()
share = home / ".local/share/herdr-chibi"
assert Path(__file__) == share / "shell/herdr_update.py"
assert (share / "manifest.json").is_file()
assert sys.flags.isolated
subprocess.run(["systemctl", *sys.argv[1:]], check=True)
base = home / ".local/share/herdr-chibi-update"
base.mkdir(exist_ok=True)
(base / "auto.json").write_text(json.dumps({"on": "--enable" in sys.argv}))
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    src = tmp_path / "src"
    (src / "shell").mkdir(parents=True)
    (src / "shell/herdr_update.py").write_text(ENGINE)
    (src / "shell/VERSION").write_text("v1.2.3\n")
    home = tmp_path / "account"
    home.mkdir()
    stub = home / "systemctl"
    stub.write_text('#!/bin/sh\necho "$@" >> "$HOME/calls"\n[ ! -e "$HOME/fail" ]\n')
    stub.chmod(0o755)
    monkeypatch.setattr(install, "SRC", src)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", f"{home}:/usr/bin:/bin")
    monkeypatch.delenv("HERDR_APP_HOME", raising=False)
    monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(home)))
    return home


def test_default_on_announced_once(home, capsys):
    install.main([])
    lines = capsys.readouterr().out.splitlines()
    assert ON in lines and OFF in lines
    install.main([])
    again = capsys.readouterr().out
    assert ON not in again and OFF not in again
    assert (home / "calls").read_text().splitlines() == ["--enable", "--enable"]


def test_off_survives_reinstall_and_can_be_overridden(home, capsys):
    install.main(["--no-auto-update"])
    install.main([])
    output = capsys.readouterr().out
    assert ON not in output and OFF not in output
    install.main(["--auto-update"])
    assert ON in capsys.readouterr().out
    assert (home / "calls").read_text().splitlines() == ["--disable", "--disable", "--enable"]


def test_explicit_off_works_with_damaged_state(home):
    base = home / BASE
    base.mkdir(parents=True)
    (base / "auto.json").write_text("{")
    install.main(["--no-auto-update"])
    assert (home / "calls").read_text().splitlines() == ["--disable"]


def test_failure_is_a_note(home, capsys):
    (home / "fail").touch()
    install.main([])
    output = capsys.readouterr().out
    assert "note:" in output and "manual" in output and ON not in output
    assert (home / ".local/share/herdr-chibi/manifest.json").exists()


def test_failed_install_does_not_enable(home):
    manifest = home / ".local/share/herdr-chibi/manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text("broken")
    with pytest.raises(SystemExit, match="damaged"):
        install.main([])
    assert not (home / "calls").exists()


@pytest.mark.parametrize("explicit", [True, False])
def test_other_home_skips_engine_even_on_removal(home, explicit, monkeypatch):
    args = ["--home", str(home)] if explicit else []
    if not explicit:
        monkeypatch.setattr(pwd, "getpwuid", lambda uid: SimpleNamespace(pw_dir=str(home.parent)))
    install.main(args)
    install.main([*args, "--uninstall"])
    assert not (home / "calls").exists()


@pytest.mark.parametrize("keep", [True, False])
def test_uninstall_disables_before_removal_and_cleans_state(home, keep):
    install.main([])
    base = home / BASE
    base.mkdir(exist_ok=True)
    for name in ("ready.json", "previous.json", "skip.json", "installed.json", "fails.json",
                 "machine.json", "lock", "notice", "notice.shown", "pending", "herdr_update.py", "update.log"):
        (base / name).touch()
    (base / "src-v1.2.3").mkdir()
    (base / "src-v1.2.3/install.py").touch()
    if keep:
        (base / "src-notes").mkdir()
        (base / "mine").write_text("keep")
    install.main(["--uninstall"])
    assert (home / "calls").read_text().splitlines() == ["--enable", "--disable --remove"]
    assert not (home / ".local/share/herdr-chibi/shell/herdr_update.py").exists()
    if keep:
        assert {p.name for p in base.iterdir()} == {"mine", "src-notes"}
        assert (base / "mine").read_text() == "keep"
    else:
        assert not base.exists()


@pytest.mark.parametrize("interactive,terminal", [(True, True), (False, True), (True, False)])
def test_terminal_notice(home, interactive, terminal):
    notice = home / BASE / "notice"
    notice.parent.mkdir(parents=True)
    notice.write_text("Update ready.\n")
    block = home / "block"
    block.write_text(install.render_block())
    args = ["bash", "--noprofile", "--norc"]
    if interactive:
        args.append("-i")
    args.extend(["-c", 'source "$HOME/block"; source "$HOME/block"; echo done'])
    master, slave = pty.openpty()
    try:
        result = subprocess.run(args, stdout=slave if terminal else subprocess.PIPE,
                                stderr=subprocess.PIPE, check=True)
        output = os.read(master, 4096) if terminal else result.stdout
    finally:
        os.close(master)
        os.close(slave)
    if interactive and terminal:
        assert output.splitlines() == [b"Update ready.", b"done"]
        assert notice.with_name("notice.shown").read_text() == "Update ready.\n"
        assert not notice.exists()
    else:
        assert output.splitlines() == [b"done"]
        assert notice.exists()


def test_block_syntax_and_no_external_command_without_notice(home):
    block = install.render_block(True)
    subprocess.run(["bash", "-n"], input=block, text=True, check=True)
    script = 'PATH=""\ncommand_not_found_handle() { echo "$1" >> "$HOME/missing"; }\n' + block
    master, slave = pty.openpty()
    try:
        subprocess.run(["bash", "--noprofile", "--norc", "-ic", script], stdout=slave, check=True)
    finally:
        os.close(master)
        os.close(slave)
    assert not (home / "missing").exists()


def test_source_build_updates_by_hand(home, capsys):
    (install.SRC / "shell/VERSION").unlink()
    install.main([])
    assert ON not in capsys.readouterr().out
    assert not (home / "calls").exists()
    install.main(["--auto-update"])
    assert (home / "calls").read_text().splitlines() == ["--enable"]


def test_unknown_windows_state_stops_engine_before_writes(home, monkeypatch):
    monkeypatch.setenv("CHIBI_UPDATING", "1")
    monkeypatch.setattr(install, "looks_like_drvfs", lambda path: True)
    monkeypatch.setattr(install, "app_running", lambda *args: None)
    with pytest.raises(SystemExit, match="Nothing was changed"):
        install.main([])
    assert not (home / ".local").exists()
