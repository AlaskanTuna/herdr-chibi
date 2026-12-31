"""Collector health and offline self-test."""
import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import install
from collector import chibi_data as data

SCRIPT = Path(data.__file__)
STATE = Path(".local/state/herdr-chibi")
COMMANDS = ("quota", "workers", "pane", "tab", "sessions", "first", "cast", "procfiles")


@pytest.fixture(autouse=True)
def health(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("CHIBI_FIXTURE", raising=False)
    monkeypatch.setattr(data, "__file__", str(tmp_path / "collector/chibi_data.py"))
    return tmp_path / STATE / "health"


def test_private_atomic_success_per_command(health):
    path = health / "workers.json"
    data.record("workers", None, 100.0)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == {
        "version": None, "ok_at": 100.0, "error_at": None, "errors": {}}
    with path.open() as old:
        data.record("workers", None, 159.9)
        assert os.path.samefile(path, old.fileno())
        assert json.loads(path.read_text())["ok_at"] == 100.0
        data.record("pane", None, 159.9)
        assert json.loads((health / "pane.json").read_text())["ok_at"] == 159.9
        data.record("workers", None, 160.0)
        assert not os.path.samefile(path, old.fileno())
        assert json.load(old)["ok_at"] == 100.0
        assert json.loads(path.read_text())["ok_at"] == 160.0


def test_clock_step_back(health):
    data.record("first", None, 100.0)
    data.record("first", None, 99.0)
    assert json.loads((health / "first.json").read_text())["ok_at"] == 99.0


def test_version_change_resets_times_and_counts(tmp_path, health):
    version = tmp_path / "shell/VERSION"
    version.parent.mkdir()
    version.write_text("v1.0.0\n")
    data.record("tab", None, 100.0)
    data.record("tab", "RuntimeError", 101.0)
    path = health / "tab.json"
    assert json.loads(path.read_text()) == {
        "version": "v1.0.0", "ok_at": 100.0, "error_at": 101.0, "errors": {"RuntimeError": 1}}
    version.write_text("v1.0.1\n")
    data.record("tab", None, 102.0)
    assert json.loads(path.read_text()) == {
        "version": "v1.0.1", "ok_at": 102.0, "error_at": None, "errors": {}}


def boom(*args):
    raise RuntimeError("private details")


def test_rider_errors_always_count_without_messages(health, monkeypatch, capsys):
    monkeypatch.setattr(data, "pane", boom)
    for _ in range(2):
        assert data.main(["procfiles", "--run", '["pane"]']) == 0
        assert json.loads(capsys.readouterr().out)["run"] == data.empty_result("pane")
    rider = json.loads((health / "pane.json").read_text())
    assert isinstance(rider["error_at"], float)
    assert rider == {"version": None, "ok_at": None, "error_at": rider["error_at"],
                     "errors": {"RuntimeError": 2}}
    parent = json.loads((health / "procfiles.json").read_text())
    assert parent["ok_at"] and not parent["errors"]


def test_fixture_skips_success_and_error(health, monkeypatch):
    monkeypatch.setenv("CHIBI_FIXTURE", "synthetic.json")
    data.main(["cast"])
    data.main(["cast", "--agents", "invalid"])
    assert not health.exists()


def test_unwritable_health_preserves_output(health, capsys):
    health.parent.mkdir(parents=True)
    health.touch()
    assert data.main(["cast"]) == 0
    assert capsys.readouterr().out == "[]\n"
    assert data.main(["cast", "--agents", "invalid"]) == 0
    assert capsys.readouterr().out == "[]\n"


def test_shipped_selftest_offline(tmp_path, health):
    fake = tmp_path / "fanout"
    fake.write_text('#!/bin/sh\n: > "$0.called"\n')
    fake.chmod(0o755)
    result = subprocess.run([sys.executable, "-I", str(SCRIPT), "selftest"],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"ok": True, "commands": len(COMMANDS)}
    assert not (tmp_path / "fanout.called").exists()
    assert not health.exists()


@pytest.mark.parametrize("cmd", COMMANDS)
def test_selftest_propagates_each_failure(cmd, tmp_path, monkeypatch, capsys):
    def fail_in_sandbox(*args):
        assert Path.home() != tmp_path and Path.home().is_dir()
        boom()

    monkeypatch.setattr(data, "first_times" if cmd == "first" else cmd, fail_in_sandbox)
    assert data.main(["selftest"]) == 1
    assert json.loads(capsys.readouterr().out) == {
        "ok": False, "command": cmd, "error": "RuntimeError"}
    assert Path.home() == tmp_path
    assert os.environ["PATH"] == str(tmp_path)


def test_uninstall_removes_health_only(tmp_path, health, monkeypatch):
    monkeypatch.setattr(install, "JOURNAL", None)
    installer = install.Installer(tmp_path, uninstalling=True)
    health.mkdir(parents=True)
    for cmd in COMMANDS:
        (health / f"{cmd}.json").touch()
    (health / "pane.json.123.tmp").touch()
    other = health / "other.json"
    other.touch()
    installer.clean_runtime_files()
    assert list(health.iterdir()) == [other]
    other.unlink()
    installer.clean_runtime_files()
    assert not health.parent.exists()


def test_success_after_clock_steps_behind_error(health):
    data.record("workers", None, 100.0)
    data.record("workers", "ValueError", 110.0)
    data.record("workers", "TypeError", 120.0)
    data.record("workers", None, 115.0)
    assert json.loads((health / "workers.json").read_text()) == {
        "version": None, "ok_at": 115.0, "error_at": 120.0,
        "errors": {"ValueError": 1, "TypeError": 1}}


def test_damaged_record_is_replaced(health):
    health.mkdir(parents=True)
    path = health / "tab.json"
    for broken in ("{", "[]", '{"version": null}', '{"version": null, "ok_at": 1, "error_at": null, "errors": 3}'):
        path.write_text(broken)
        data.record("tab", "ValueError", 100.0)
        assert json.loads(path.read_text())["errors"] == {"ValueError": 1}
