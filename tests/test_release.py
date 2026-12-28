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
        chibi.unpack(data, "sha256:" + hashlib.sha256(data).hexdigest(), tmp_path, "v1.0.0")


def test_corrupt_payload(tmp_path):
    with pytest.raises(ValueError, match="checksum"):
        chibi.unpack(b"wrong", "sha256:" + "0"*64, tmp_path, "v1.0.0")


def test_missing_digest(monkeypatch):
    monkeypatch.setattr(chibi, "fetch", lambda *_: json.dumps(dict(
        tag_name="v1.0.0", prerelease=False, draft=False, assets=[dict(name="herdr-chibi-v1.0.0.tar.gz")])))
    with pytest.raises(ValueError, match="digest"):
        chibi.latest()


def test_stable_only():
    for tag in ("v1", "v2.0.0-dev", "../v1.0.0", "v0.01.0"):
        with pytest.raises(ValueError):
            chibi.version(tag)


def test_real_upgrade(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    app = home / "custom app"
    app.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("HERDR_WIN_USERS", str(home / "win"))
    monkeypatch.setattr(chibi, "SHARE", home / ".local/share/herdr-chibi")
    monkeypatch.setattr(chibi, "STAGING", home / ".local/share/herdr-chibi-update")
    monkeypatch.setattr(chibi, "app_running", lambda: False)

    def point(tag):
        archive, sha = release.package(ROOT, tmp_path, tag)
        monkeypatch.setattr(chibi, "latest", lambda: (tag, "local", "sha256:" + sha))
        monkeypatch.setattr(chibi, "fetch", lambda *_: archive.read_bytes())

    def run(command):
        return chibi.run(SimpleNamespace(command=command, app_home=str(app) if command == "install" else None,
                                         herdr_opens_app=command == "install", fonts=None))

    point("v1.0.0")
    assert run("check")["state"] == "available" and not chibi.SHARE.exists()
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
    assert json.loads((chibi.SHARE / "manifest.json").read_text())["herdr_opens_app"]
    assert run("verify")["verified"] > 100 and layout.is_file()
    point("v1.0.0")
    assert run("update")["state"] == "current"
    assert run("verify")["installed"] == "v1.1.0"


def test_queue_replaces_only_previous_intact_publisher_bundle(tmp_path):
    root = tmp_path / "src-v1.0.0"
    root.mkdir()
    (root / "install.py").write_bytes(b"original")
    ready = dict(version="v1.0.0", files={"install.py": hashlib.sha256(b"original").hexdigest()})
    release.check_queue(tmp_path, ready, "older", "v1.0.0")
    with pytest.raises(ValueError, match="Another staged"):
        release.check_queue(tmp_path, ready, "older", "v0.9.0")
    (root / "install.py").write_text("user edit")
    with pytest.raises(ValueError, match="Queued files changed"):
        release.check_queue(tmp_path, ready, "older", "v1.0.0")


def test_publish_records_the_public_url(monkeypatch, tmp_path):
    tag, head = "v1.0.1", "1" * 40
    job = dict(tag=tag, commit=head, changes="v1.0.0..HEAD")
    name = f"herdr-chibi-{tag}.tar.gz"
    sha = "2" * 64
    (tmp_path / "SHA256SUMS").write_bytes(b"checksums")
    expected = [{"name": name, "digest": "sha256:" + sha},
                {"name": "SHA256SUMS", "digest": "sha256:" + hashlib.sha256(b"checksums").hexdigest()}]
    public = "https://github.com/AlaskanTuna/herdr-chibi/releases/tag/" + tag
    draft = dict(url="temporary", isDraft=True, isPrerelease=False, assets=expected)
    steps = iter([draft, draft, dict(draft, isDraft=False, url=public)])
    monkeypatch.setattr(release, "plan", lambda: job)
    monkeypatch.setattr(release, "cmd", lambda *args: "AlaskanTuna")
    monkeypatch.setattr(release, "git", lambda *args: head + "\trefs/heads/main" if args[0] == "ls-remote" else "")
    monkeypatch.setattr(release, "gh", lambda *args: None)
    monkeypatch.setattr(release, "release_info", lambda _: next(steps))
    assert release.publish(job, tmp_path / name, sha) == public
