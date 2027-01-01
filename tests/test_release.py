"""Exercise release builds and signed upgrades in disposable Git repositories."""
from functools import partial
import hashlib
from http.server import HTTPServer, SimpleHTTPRequestHandler
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import textwrap
from threading import Thread
from types import SimpleNamespace

import pytest

from shell import chibi
from tools import release


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def releases(tmp_path):
    public = tmp_path / "public"
    latest = public / "releases/latest/download"
    latest.parent.mkdir(parents=True)
    handler = partial(SimpleHTTPRequestHandler, directory=public)
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", latest
        finally:
            server.shutdown()
            thread.join()


def environment(home):
    tools = home / "bin"
    tools.mkdir(parents=True)
    for name, script in {
        "systemctl": 'touch "$HOME/systemctl-called"; exit 1',
        "pgrep": 'test -f "$HOME/app-open"',
        "tasklist.exe": 'echo "\\"System\\",\\"4\\""',
    }.items():
        stub = tools / name
        stub.write_text("#!/bin/sh\n" + script + "\n")
        stub.chmod(0o755)
    return dict(HOME=str(home), PATH=f"{tools}:/usr/bin:/bin", LANG="C.UTF-8",
                HERDR_TASKLIST=str(tools / "tasklist.exe"), HERDR_WIN_USERS=str(home / "Users"),
                XDG_RUNTIME_DIR=str(home), no_proxy="127.0.0.1",
                https_proxy="http://127.0.0.1:1", http_proxy="http://127.0.0.1:1")


def copy_source(src, origin, key):
    for name in ("install.py", "LICENSE"):
        shutil.copy(ROOT / name, src)
    for name in ("collector", "claude", "layouts", "mods", "shell"):
        shutil.copytree(ROOT / name, src / name, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    (src / "tools").mkdir()
    shutil.copy(ROOT / "tools/release.py", src / "tools")
    engine = src / "shell/herdr_update.py"
    lines = engine.read_text().splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("LATEST_URL ="):
            lines[i] = f'LATEST_URL = "{origin}/releases/latest/download/release.json"\n'
        elif line.startswith("SIGNERS ="):
            lines[i] = f'SIGNERS = "herdr-chibi {key}"\n'
    engine.write_text("".join(lines).replace('response.geturl().startswith("https://")',
                                            f'response.geturl().startswith("{origin}/")'))


@pytest.fixture
def repo(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    env = environment(tmp_path / "home")
    env["TMPDIR"] = str(tmp_path)
    key = tmp_path / "key"

    def run(*args, ok=True):
        result = subprocess.run(args, cwd=src, env=env, capture_output=True, text=True, timeout=60)
        assert (result.returncode == 0) == ok, (args, result.stdout, result.stderr)
        return result.stdout.strip() if ok else result.stderr

    def cli(*args, **kwargs):
        return run(sys.executable, "-I", "-B", "tools/release.py", *args, **kwargs)

    def commit(message):
        run("git", "add", ".")
        run("git", "commit", "-qm", message)

    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", key)
    run("git", "init", "-q")
    run("git", "config", "user.name", "Test")
    run("git", "config", "user.email", "test@example.org")
    return SimpleNamespace(src=src, key=key, run=run, cli=cli, commit=commit)


@pytest.fixture
def tagged(repo):
    copy_source(repo.src, "https://example.org", repo.key.with_suffix(".pub").read_text().strip())
    repo.commit("feat!: old change")
    repo.run("git", "tag", "v1.2.9")
    return repo


@pytest.mark.parametrize(("message", "tag"), [
    ("fix: timer", "v1.2.10"),
    ("feat(cast): add pose", "v1.3.0"),
    ("feat: a\nfix(shell)!: new syntax", "v2.0.0"),
    ("chore: a\n\nBREAKING CHANGE: remove flag", "v2.0.0"),
])
def test_version(tagged, tmp_path, message, tag):
    (tagged.src / "shell/HERDR_MIN").write_text("0.1.22")
    tagged.commit(message)
    out = tmp_path / "out"
    assert tagged.cli("build", "--output", out).splitlines()[0] == "tag=" + tag
    assert json.loads((out / "release.json").read_text())["herdr_min"] == "0.1.22"
    assert (out / "notes.md").read_text().strip() == "- " + " ".join(message.split("\n\n")[0].splitlines())


def test_payload(tagged, tmp_path):
    for name in ("README.md", "shell/VERSION", "mods/demo.test.js"):
        (tagged.src / name).write_text("ignored")
    tagged.commit("docs: notes")
    tagged.run("git", "tag", "v1.2.10")
    out = tmp_path / "out"
    assert tagged.cli("build", "--output", out) == "tag="
    assert not out.exists()
    tagged.run("git", "tag", "v1.2.99-beta")
    (tagged.src / "LICENSE").chmod(0o755)
    tagged.commit("fix: mode")
    assert tagged.cli("build", "--output", out).startswith("tag=v1.2.11\n")
    tagged.run("git", "tag", "v3.0.0")
    tagged.run("git", "checkout", "-q", "--detach", "v1.2.10")
    assert tagged.cli("build", "--output", tmp_path / "skip") == "tag="
    (tagged.src / "shell/new").touch()
    tagged.commit("fix: add file")
    assert tagged.cli("build", "--output", out).startswith("tag=v3.0.1\n")


@pytest.mark.parametrize("name", ["shell/herdr_update.py", "mods/token.key"])
def test_unsafe_build(tagged, tmp_path, name):
    path = tagged.src / name
    if name.endswith(".py"):
        path.write_text(path.read_text().replace("herdr-chibi ssh-", "other ssh-"))
    else:
        path.touch()
    tagged.commit("fix: unsafe")
    error = tagged.cli("build", "--output", tmp_path / "out", ok=False)
    assert ("signer" if name.endswith(".py") else "private file") in error.lower()


def test_same_payload(repo, tmp_path):
    copy_source(repo.src, "https://example.org", repo.key.with_suffix(".pub").read_text().strip())
    repo.commit("init")
    for name in ("first", "second"):
        out = tmp_path / name
        result = repo.cli("build", "--output", out)
        archive = out / "herdr-chibi-v1.0.0.tar.gz"
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        assert result == f"tag=v1.0.0\nsha256={digest}"
        assert (out / "SHA256SUMS").read_text() == f"{digest}  {archive.name}\n"
        assert json.loads((out / "release.json").read_text()) == dict(
            schema=1, product="herdr-chibi", version="v1.0.0", commit=repo.run("git", "rev-parse", "HEAD"),
            asset=archive.name, sha256=digest, size=archive.stat().st_size, herdr_min=None)
    assert archive.read_bytes() == (tmp_path / "first" / archive.name).read_bytes()
    with tarfile.open(archive) as t:
        assert "LICENSE" in t.getnames()
        assert all(".test." not in n and not n.startswith(("docs/", "tests/")) for n in t.getnames())


def test_workflow():
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    for action in re.findall(r"uses:\s*(\S+)", workflow):
        assert action == "./.github/workflows/ci.yml" or re.fullmatch(r"[^@]+@[a-f0-9]{40}", action)
    parts = re.split(r"^  ([\w-]+): *$", workflow.split("\njobs:\n")[1], flags=re.M)
    jobs = dict(zip(parts[1::2], parts[2::2]))
    publish = jobs["publish"]
    assert "checkout" not in publish and "RELEASE_KEY" in publish
    assert "environment: release" in publish
    outside = workflow.replace(publish, "")
    assert "secrets" not in outside and "environment:" not in outside and "RELEASE_KEY" not in outside
    assert chibi.engine.SIGNERS in publish


@pytest.mark.parametrize("status", ["ahead", "behind", "diverged", "identical"])
def test_older_commit_is_never_published(tmp_path, status):
    """A re-run of an old failed run must not replace a newer release."""
    workflow = (ROOT / ".github/workflows/release.yml").read_text()
    publish = workflow.split("\n  publish:\n")[1].split("\n  confirm:\n")[0]
    assert publish.index("Refuse older code") < publish.index("Sign and verify")
    script = publish.split("- name: Refuse older code\n")[1].split("run: |\n")[1].split("\n      - ")[0]
    stub = tmp_path / "gh"
    stub.write_text('#!/bin/sh\ncase "$2" in\n'
                    "repos/o/r/releases/latest) echo v1.3.0;;\n"
                    f"repos/o/r/compare/v1.3.0...abc) echo {status};;\n*) exit 9;;\nesac\n")
    stub.chmod(0o755)
    result = subprocess.run(["bash", "-c", textwrap.dedent(script)], text=True, capture_output=True,
                            env=dict(PATH=f"{tmp_path}:/usr/bin:/bin", GH_REPO="o/r", GITHUB_SHA="abc"))
    assert (result.returncode == 0) == (status == "ahead"), result.stderr


def test_confirm_checks_the_new_updater(repo, tmp_path, releases):
    origin, latest = releases
    copy_source(repo.src, origin, repo.key.with_suffix(".pub").read_text().strip())
    engine = repo.src / "shell/herdr_update.py"
    good = engine.read_text()

    def publish(tag, source):
        engine.write_text(source + f"\n# {tag}\n")
        repo.commit("fix: " + tag)
        folder = latest.parents[1] / "download" / tag
        assert repo.cli("build", "--output", folder).startswith(f"tag={tag}\n")
        repo.run("ssh-keygen", "-Y", "sign", "-f", repo.key, "-n", "herdr-chibi-release", folder / "release.json")
        repo.run("git", "tag", tag)
        latest.unlink(missing_ok=True)
        latest.symlink_to(folder, target_is_directory=True)
        engine.write_text(good)  # confirm downloads with a working copy, and only the installed one may be broken

    publish("v1.0.0", good)
    publish("v1.0.1", good.replace(f"{origin}/releases/latest", f"{origin}/nowhere/latest"))
    assert "new updater cannot" in repo.cli("confirm", "v1.0.1", ok=False)
    publish("v1.0.2", good)
    assert "superseded by v1.0.2" in repo.cli("confirm", "v1.0.1")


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


def test_rehearsal(repo, tmp_path, releases):
    origin, latest = releases
    home = tmp_path / "home"
    src, run, key = repo.src, repo.run, repo.key
    base = home / ".local/share/herdr-chibi-update"
    share = home / ".local/share/herdr-chibi"
    notice = base / "notice"
    pending = base / "pending"
    managed = share / "collector/chibi_data.py"
    engine = base / "herdr_update.py"

    def python(*args, status=0):
        return run(sys.executable, "-I", "-B", *args, ok=status == 0)

    copy_source(src, origin, key.with_suffix(".pub").read_text().strip())
    collector = src / "collector/chibi_data.py"
    collector.write_bytes(collector.read_bytes() + b"\n# base\n")
    repo.commit("base")
    run("git", "tag", "v1.9.0")
    original = collector.read_bytes() + b"\n# release\n"

    def publish(tag, payload):
        collector.write_bytes(payload)
        folder = latest.parents[1] / "download" / tag
        repo.commit("feat!: start" if tag == "v2.0.0" else "fix: update")
        assert repo.cli("build", "--output", folder).startswith(f"tag={tag}\n")
        run("ssh-keygen", "-Y", "sign", "-f", key, "-n", "herdr-chibi-release", folder / "release.json")
        run("git", "tag", tag)
        latest.unlink(missing_ok=True)
        latest.symlink_to(folder, target_is_directory=True)
        return folder

    def check(tag):
        python(engine, "--check")
        assert pending.exists(), notice.read_text()
        assert json.loads((base / "ready.json").read_text())["version"] == tag

    def verify(tag, payload):
        report = json.loads(python(share / "shell/chibi.py", "verify", "--json"))
        assert report["installed"] == tag and report["verified"] > 0, report
        assert managed.read_bytes() == payload

    app = home / ".config/herdr-app"
    app.mkdir(parents=True)
    publish("v2.0.0", original)
    python(src / "shell/chibi.py", "install", "--app-home", app, "--json")
    verify("v2.0.0", original)

    first = original + b"\n# first update\n"
    publish("v2.0.1", first)
    report = json.loads(repo.cli("confirm", "v2.0.1"))
    assert report["installed"] == "v2.0.1" and report["verified"] > 100
    check("v2.0.1")
    python(engine, "--auto")
    verify("v2.0.1", first)

    opened = home / "app-open"
    opened.touch()
    second = original + b"\n# second update\n"
    publish("v2.0.2", second)
    check("v2.0.2")
    python(engine, "--auto")
    verify("v2.0.1", first)
    assert pending.exists() and not (base / "fails.json").exists()
    opened.unlink()
    python(engine, "--auto")
    verify("v2.0.2", second)

    broken = second.replace(b"def selftest():", b'def selftest():\n    sys.exit("broken selftest")', 1)
    assert broken != second
    publish("v2.0.3", broken)
    check("v2.0.3")
    fails = base / "fails.json"
    for attempt in (1, 2):
        python(engine, "--auto", status=1)
        assert "broken selftest" in notice.read_text(), notice.read_text()
        journal = json.loads(fails.read_text())
        assert journal["count"] == attempt
        python(engine, "--auto")
        assert json.loads(fails.read_text()) == journal
        journal["at"] -= 61
        fails.write_text(json.dumps(journal))
    python(engine, "--auto")
    verify("v2.0.2", second)
    assert "v2.0.3" in json.loads((base / "skip.json").read_text())["versions"]
    message = notice.read_text()
    assert "v2.0.3" in message and "skipped" in message and "v2.0.2" in message, message
    python(engine, "--check")
    assert not pending.exists()

    publish("v2.0.4", first)
    check("v2.0.4")
    python(engine, "--auto")
    verify("v2.0.4", first)

    signature = publish("v2.0.5", second) / "release.json.sig"
    valid = signature.read_bytes()
    signature.write_bytes(valid[:len(valid) // 2])
    python(engine, "--check", status=1)
    assert "signature" in notice.read_text() and not pending.exists()
    assert not (base / "src-v2.0.5").exists()
    verify("v2.0.4", first)

    signature.write_bytes(valid)
    edit = first + b"# local change\n"
    managed.write_bytes(edit)
    check("v2.0.5")
    python(engine, "--auto", status=1)
    assert str(managed) in notice.read_text(), notice.read_text()
    assert managed.read_bytes() == edit
    assert (share / "shell/VERSION").read_text().strip() == "v2.0.4"
    assert not (home / "systemctl-called").exists()
