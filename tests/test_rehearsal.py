"""Rehearse signed updates through the real publisher, CLI and timer processes."""
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Thread
import time

import pytest


ROOT = Path(__file__).resolve().parents[1]
BUILD = """
import runpy
import sys
from pathlib import Path

release = runpy.run_path("tools/release.py")
folder, tag = sys.argv[1:]
archive, digest = release["package"](Path.cwd(), Path(folder), tag)
release["sign"](dict(tag=tag, commit=f"{int(tag.split('.')[-1]):040x}",
                     size=archive.stat().st_size, sha256=digest), archive)
"""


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
    for name in ("collector", "claude", "layouts", "mods", "shell", "tools"):
        shutil.copytree(ROOT / name, src / name, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    engine = src / "shell/herdr_update.py"
    lines = engine.read_text().splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.startswith("LATEST_URL ="):
            lines[i] = f'LATEST_URL = "{origin}/releases/latest/download/release.json"\n'
        elif line.startswith("SIGNERS ="):
            lines[i] = f'SIGNERS = "herdr-chibi {key}"\n'
    engine.write_text("".join(lines).replace('response.geturl().startswith("https://")',
                                            f'response.geturl().startswith("{origin}/")'))


def test_rehearsal(tmp_path, releases):
    deadline = time.monotonic() + 60
    origin, latest = releases
    home = tmp_path / "home"
    env = environment(home)
    src = home / ".local/state/herdr-chibi-publisher/clone"
    src.mkdir(parents=True)
    base = home / ".local/share/herdr-chibi-update"
    share = home / ".local/share/herdr-chibi"
    notice = base / "notice"
    pending = base / "pending"
    managed = share / "collector/chibi_data.py"
    engine = base / "herdr_update.py"

    def run(*args, status=0):
        result = subprocess.run(args, cwd=src, env=env, capture_output=True, text=True,
                                timeout=deadline - time.monotonic())
        detail = notice.read_text() if notice.exists() else ""
        assert result.returncode == status, (args, result.stdout, result.stderr, detail)
        return result.stdout

    def python(*args, status=0):
        return run(sys.executable, "-I", "-B", *args, status=status)

    key = home / ".config/herdr-chibi/release-key"
    key.parent.mkdir(parents=True)
    run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", key)
    copy_source(src, origin, key.with_suffix(".pub").read_text().strip())
    collector = src / "collector/chibi_data.py"
    original = collector.read_bytes()

    def publish(tag, payload):
        collector.write_bytes(payload)
        folder = latest.parents[1] / "download" / tag
        folder.mkdir(parents=True)
        python("-c", BUILD, folder, tag)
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
    app.mkdir()
    publish("v2.0.0", original)
    python(src / "shell/chibi.py", "install", "--app-home", app, "--json")
    verify("v2.0.0", original)

    first = original + b"\n# first update\n"
    publish("v2.0.1", first)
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
