"""Test the network boundary with local archives and a real isolated installer."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
from types import SimpleNamespace

import pytest

from shell import chibi
from tools import release

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("prev", "messages", "tag"), [
    (None, "init", "v1.0.0"),
    ("v1.2.9", "fix: timer", "v1.2.10"),
    ("v1.2.9", "fix: timer\nfeat(cast): add pose", "v1.3.0"),
    ("v1.2.9", "feat: a\nfix(shell)!: new syntax", "v2.0.0"),
    ("v1.2.9", "chore: a\n\nBREAKING CHANGE: remove flag", "v2.0.0"),
])
def test_version(prev, messages, tag):
    assert release.bump(prev, messages) == tag


def test_same_payload(tmp_path):
    a, first = release.package(ROOT, tmp_path, "v1.0.0")
    b, second = release.package(ROOT, tmp_path, "v1.0.0")
    assert first == second
    with tarfile.open(b) as t:
        assert "LICENSE" in t.getnames()
        assert all(".test." not in name and not name.startswith(("docs/", "tests/")) for name in t.getnames())
    assert a == b


@pytest.mark.parametrize("name", ["../escape", "/etc/example", "./install.py", "sym", "hard"])
def test_reject_unsafe_member(tmp_path, name):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        f = tarfile.TarInfo(name)
        if name in ("sym", "hard"):
            f.type = tarfile.SYMTYPE if name == "sym" else tarfile.LNKTYPE
            f.linkname = "x"
        t.addfile(f)
    data = buf.getvalue()
    with pytest.raises(ValueError, match="archive entry"):
        chibi.engine.unpack(data, "sha256:" + hashlib.sha256(data).hexdigest(), tmp_path, "v1.0.0")


def test_corrupt_payload(tmp_path):
    with pytest.raises(ValueError, match="checksum"):
        chibi.engine.unpack(b"wrong", "sha256:" + "0"*64, tmp_path, "v1.0.0")


def test_missing_digest(monkeypatch):
    data = dict(schema=1, product="herdr-chibi", version="v1.0.0", size=123,
                asset="herdr-chibi-v1.0.0.tar.gz", commit="1"*40, herdr_min=None)
    monkeypatch.setattr(chibi.engine, "fetch", lambda *_: json.dumps(data).encode())
    monkeypatch.setattr(chibi.engine, "verify_signature", lambda *_: None)
    with pytest.raises(ValueError, match="sha256"):
        chibi.engine.latest()


def test_stable_only():
    for tag in ("v1", "v2.0.0-dev", "../v1.0.0", "v0.01.0"):
        with pytest.raises(ValueError):
            chibi.engine.version(tag)


def test_real_upgrade(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    app = home / "custom app"
    app.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HERDR_WIN_USERS", str(home / "win"))
    monkeypatch.setattr(chibi.engine, "SHARE", home / ".local/share/herdr-chibi")
    monkeypatch.setattr(chibi.engine, "BASE", home / ".local/share/herdr-chibi-update")
    monkeypatch.setattr(chibi.engine, "app_open", lambda: False)

    def point(tag):
        archive, sha = release.package(ROOT, tmp_path, tag)
        monkeypatch.setattr(chibi.engine, "latest", lambda: dict(version=tag, asset=archive.name, sha256=sha,
                                                                 size=archive.stat().st_size, herdr_min=None))
        monkeypatch.setattr(chibi.engine, "fetch", lambda *_: archive.read_bytes())

    def run(command):
        return chibi.run(SimpleNamespace(command=command, app_home=str(app) if command == "install" else None,
                                         herdr_opens_app=command == "install", fonts=None,
                                         no_auto_update=command == "install"))

    point("v1.0.0")
    assert run("check")["state"] == "available" and not chibi.engine.SHARE.exists()
    assert run("install")["installed"] == "v1.0.0"
    assert run("update")["state"] == "current"
    assert subprocess.check_output(["bash", "-c", 'source "$HOME/.bashrc"; herdr-chibi verify --json'],
                                   text=True, cwd=home).startswith('{"state": "verified"')
    point("v1.1.0")
    layout = app / "layouts/chibi.json"
    original = layout.read_bytes()
    layout.write_text("personal edit")
    with pytest.raises(ValueError, match="Managed file"):
        run("update")
    assert layout.read_text() == "personal edit"
    layout.write_bytes(original)
    assert run("update")["installed"] == "v1.1.0"
    assert json.loads((chibi.engine.SHARE / "manifest.json").read_text())["herdr_opens_app"]
    assert run("verify")["verified"] > 100 and layout.is_file()
    point("v1.0.0")
    assert run("update")["state"] == "current"
    assert run("verify")["installed"] == "v1.1.0"



def test_publish_records_the_public_url(monkeypatch, tmp_path):
    tag, head = "v1.0.1", "1" * 40
    job = dict(tag=tag, commit=head, source="main")
    public = "https://github.com/AlaskanTuna/herdr-chibi/releases/tag/" + tag
    monkeypatch.setattr(release, "STATE", tmp_path)
    release.record(job, public)
    assert json.loads((tmp_path / "published.json").read_text())["url"] == public
