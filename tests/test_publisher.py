from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from tools import release as pub


def run(command="watch", reason=None):
    return pub.run(SimpleNamespace(command=command, now=command == "publish", reason=reason))


def read(name="candidate"):
    return json.loads((pub.STATE / (name + ".json")).read_text())


def payload(root, data):
    for name in ["shell/chibi.py", "layouts/chibi.json", "install.py", "LICENSE"]:
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data)


def test_payload(tmp_path):
    payload(tmp_path, "one")
    original = pub.payload_id(tmp_path)
    for name in ["shell/VERSION", "README.md", "shell/demo.test.js"]:
        (tmp_path / name).write_text("ignored")
    assert pub.payload_id(tmp_path) == original
    file = tmp_path / "install.py"
    file.chmod(0o755)
    changed = pub.payload_id(tmp_path)
    assert changed != original
    file.rename(tmp_path / "shell/new")
    file.write_text("one")
    assert pub.payload_id(tmp_path) not in (original, changed)


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(pub, "STATE", tmp_path / "state")
    key = tmp_path / ".config/herdr-chibi/release-key"
    key.parent.mkdir(parents=True)
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", key], check=True)
    s = SimpleNamespace(head="1"*40, installed=None, events=[], releases={}, key=key,
                        tags=[], errors=set(), edited=False, shown="--check", queued=None)

    def checkout(commit):
        payload(pub.STATE / "clone", commit)

    def git(*args):
        if "push" in args:
            assert args[-1].endswith(":refs/tags/" + read()["tag"])
            assert not any("heads/main" in a for a in args)
            s.events.append("push")
        if args[0] == "show":
            return s.shown
        return "fix: change"

    def gh(action, verb, tag, *args):
        assert action == "release"
        s.events.append((verb, tag))
        if verb == "create":
            assert tag not in s.releases
            s.releases[tag] = dict(isDraft=True, isPrerelease=False, assets=[], url="public")
        elif verb == "upload":
            p = Path(args[0])
            assets = s.releases[tag]["assets"]
            assert p.name not in [a["name"] for a in assets]
            assets.append(dict(name=p.name, digest="sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()))
        elif verb == "delete":
            assert s.releases[tag]["isDraft"]
            del s.releases[tag]
        elif verb == "edit":
            assert "--latest" in args
            s.releases[tag]["isDraft"] = False
        else:
            pytest.fail(verb)

    def command(*args, **kwargs):
        if args[0] == "ssh-keygen":
            return original(*args, **kwargs)
        if args[:2] == ("gh", "api"):
            return "AlaskanTuna"
        if "--stage" in args:
            assert Path(args[2]) == pub.STATE / "clone/shell/herdr_update.py"
            s.events.append("stage")
            s.queued = read()["tag"]
            return
        pytest.fail(str(args))

    original = pub.cmd
    monkeypatch.setattr(pub, "cmd", command)
    monkeypatch.setattr(pub, "sync", lambda: (s.head, s.tags))
    monkeypatch.setattr(pub, "checkout", checkout)
    monkeypatch.setattr(pub, "git", git)
    monkeypatch.setattr(pub, "gh", gh)
    monkeypatch.setattr(pub, "release_info", s.releases.get)
    monkeypatch.setattr(pub, "tests", lambda *_: s.events.append("tests"))
    monkeypatch.setattr(pub, "smoke", lambda *_: s.events.append("smoke"))
    def restore(*a, rollback):
        s.events.append(("rollback", a[2], rollback))
        return 0, ""

    engine = SimpleNamespace(installed=lambda: s.installed, app_open=lambda: True, stage=restore,
                             load=lambda name: {"version": s.queued},
                             verify_signature=lambda data, sig: None, notify=s.events.append)
    monkeypatch.setattr(pub, "engine", lambda: engine)
    monkeypatch.setattr(pub, "observe", lambda *_: dict(installed=s.installed, errors=s.errors,
                        edited=s.edited, app_open=True, answered_at=None))
    return s


def test_now_and_signature(station, monkeypatch):
    run("publish")
    c = read()
    assert c["status"] == "public" and station.events[:2] == ["tests", "smoke"]
    assert "push" in station.events and station.events[-1] == "stage"
    path = pub.STATE / c["tag"]
    data = (path / "release.json").read_bytes()
    sig = (path / "release.json.sig").read_bytes()
    assert json.loads(data) == dict(schema=1, product="herdr-chibi", version=c["tag"],
                                    commit=station.head, asset="herdr-chibi-v1.0.0.tar.gz",
                                    sha256=c["sha256"], size=c["size"], herdr_min=None)
    assert len(station.releases[c["tag"]]["assets"]) == 4
    signers = "herdr-chibi " + station.key.with_suffix(".pub").read_text()
    from shell import herdr_update
    if hasattr(herdr_update, "verify_signature"):
        monkeypatch.setattr(herdr_update, "SIGNERS", signers)
        herdr_update.verify_signature(data, sig)
    else:
        (path / "signers").write_text(signers)
        subprocess.run(["ssh-keygen", "-Y", "verify", "-f", path / "signers", "-I", "herdr-chibi",
                        "-n", "herdr-chibi-release", "-s", path / "release.json.sig"], input=data, check=True)


def test_changes_and_hold(station, monkeypatch):
    run("publish")
    station.head = "2"*40
    monkeypatch.setattr(pub, "checkout", lambda _: None)
    run()
    assert read()["status"] == "public"
    payload(pub.STATE / "clone", "two")
    station.tags = ["v1.2.9"]
    run()
    assert read()["tag"] == "v1.2.10" and station.events[-1] == "stage"
    payload(pub.STATE / "clone", "three")
    station.head = "3"*40
    run()
    assert read()["tag"] == "v1.2.11"
    station.installed = read()["tag"]
    station.head = "4"*40
    run()
    assert read()["status"] == "soaking" and read()["commit"] == "3"*40
    run("hold", "looks wrong")
    assert read()["status"] == "held"
    assert ("rollback", "v1.0.0", True) in station.events
    assert "looks wrong" in station.events[-1]
    run()
    assert read()["status"] == "held"
    run("resume")
    assert read()["tag"] == "v1.2.12" and read()["soaked"] == 0
    run("hold", "again")
    payload(pub.STATE / "clone", "four")
    run()
    assert read()["tag"] == "v1.2.13" and read()["status"] == "staged"


@pytest.mark.parametrize("phase", ["test", "build", "stage", "sign", "tag", "draft", "upload",
                                   "compare", "public", "record"])
def test_interruption(station, monkeypatch, phase):
    original = pub.phase

    def interrupt(name):
        original(name)
        if name == phase:
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(pub, "phase", interrupt)
        with pytest.raises(KeyboardInterrupt):
            run("watch" if phase == "stage" else "publish")
    run()
    assert read()["status"] == ("staged" if phase == "stage" else "public")
    assert read()["tag"] == "v1.0.0"


def test_conflict(station, monkeypatch):
    original = pub.gh

    def crash(*args):
        original(*args)
        if args[1] == "upload":
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(pub, "gh", crash)
        with pytest.raises(KeyboardInterrupt):
            run("publish")
    draft = station.releases["v1.0.0"]
    draft["assets"][0]["digest"] = "wrong"
    with pytest.raises(ValueError, match="conflict"):
        run()
    assert draft["isDraft"]


def test_revert(station):
    run("publish")
    station.head = "2"*40
    run("publish")
    station.events.clear()
    run("revert")
    assert station.events[0] == ("edit", "v1.0.0")
    assert ("upload", "v1.0.2") in station.events
    assert read()["commit"] == "1"*40 and read()["status"] == "public"
    run()
    assert read()["tag"] == "v1.0.2"


def test_failed_tests_hold(station, monkeypatch):
    def fail(*args):
        raise subprocess.CalledProcessError(1, "test")
    monkeypatch.setattr(pub, "tests", fail)
    run()
    assert read()["status"] == "held" and not station.releases


def test_sync(tmp_path, monkeypatch):
    monkeypatch.setattr(pub, "STATE", tmp_path)
    calls = []

    def fake(*args, cwd=None, **kw):
        calls.append(args)
        if "clone" in args:
            (Path(args[-1]) / ".git").mkdir(parents=True)
        else:
            assert cwd == tmp_path / "clone"
        if "get-url" in args:
            return pub.ORIGIN
        if "merge-base" in args:
            raise subprocess.CalledProcessError(1, args)
        return "a"*40 if "rev-parse" in args else ""

    monkeypatch.setattr(pub, "cmd", fake)
    pub.sync()
    assert any("clone" in a and pub.ORIGIN in a for a in calls)
    with pytest.raises(ValueError, match="main was rewritten"):
        pub.sync()
    assert any("fetch" in a for a in calls)


def test_units():
    units = Path(pub.__file__).parent / "systemd"
    service = next(units.glob("*.service")).read_text()
    for line in ("MemoryMax=4G", "MemorySwapMax=1G", "OOMPolicy=continue", "TimeoutStartSec=35min"):
        assert line in service
    assert "watch" in service and "--stage" not in service
    assert "OnCalendar=*-*-* *:0/5:00" in next(units.glob("*.timer")).read_text()


def test_gates(tmp_path, monkeypatch):
    root = tmp_path / "src"
    (root / "tests").mkdir(parents=True)
    for name in ["test_first.py", "test_second.py"]:
        (root / "tests" / name).touch()
    monkeypatch.setenv("UNRELATED", "hidden")
    calls = []

    def fake(*args, env, **kwargs):
        assert "UNRELATED" not in env
        for key in ("HOME", "XDG_RUNTIME_DIR"):
            assert Path(env[key]).is_relative_to(tmp_path) and Path(env[key]).is_dir()
        assert args[0] == "bwrap" and "--unshare-net" in args
        args = args[args.index("--") + 1:]
        calls.append(args)
        if str(args[-1]).endswith("test_first.py") and calls.count(args) == 1:
            raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(pub, "cmd", fake)
    monkeypatch.setattr(pub, "STATE", tmp_path)
    pub.tests(root, tmp_path, "abc")
    assert sum("pytest" in a for a in calls) == 3
    assert {a[0] for a in calls} >= {"bun", "claude", "gitleaks"}


def test_observe(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(pub, "STATE", tmp_path)
    health = tmp_path / ".local/state/herdr-chibi/health"
    health.mkdir(parents=True)
    for cmd, tag, at in [("workers", "v1.0.2", 10), ("cast", "v1.0.2", 30), ("pane", "v1.0.1", 50)]:
        (health / (cmd+".json")).write_text(json.dumps(dict(version=tag, errors={cmd: 2}, ok_at=at)))

    def edited(manifest):
        raise ValueError("changed")

    app = tmp_path / "app"
    app.mkdir()
    monkeypatch.setattr(pub, "engine", lambda: SimpleNamespace(
        installed=lambda: "v1.0.2", app_open=lambda: True, locked=nullcontext, app_paths=lambda: [app],
        manifest=dict, verify=edited))
    assert pub.observe("v1.0.2") == dict(installed="v1.0.2", app_open=True, edited=True,
                                         errors={"workers", "cast"}, answered_at=10)
    app.rmdir()  # an unmounted drive is not an edit
    seen = pub.observe("v1.0.2")
    assert (seen["installed"], seen["edited"]) == (None, False)


def test_timeout_reaps_group(tmp_path):
    with pytest.raises(subprocess.TimeoutExpired):
        pub.cmd("sh", "-c", "sleep 0.3 && touch survived & wait", timeout=0.1, cwd=tmp_path,
                env=dict(HOME=str(tmp_path), PATH="/usr/bin:/bin"))
    import time
    time.sleep(0.4)
    assert not (tmp_path / "survived").exists()


def test_install_failure(station):
    run()
    base = Path.home() / ".local/share/herdr-chibi-update"
    base.mkdir(parents=True)
    (base / "skip.json").write_text(json.dumps({"versions": [read()["tag"]]}))
    run()
    assert read()["status"] == "held"


def test_real_soak_lifecycle(station, monkeypatch):
    run()
    archive = pub.archive_for(read())
    original = archive.read_bytes()
    station.installed = read()["tag"]
    clock = [1000]
    monkeypatch.setattr(pub.time, "time", lambda: clock[0])
    monkeypatch.setattr(pub, "observe", lambda tag: dict(installed=tag, errors=set(),
                        edited=False, app_open=True, answered_at=clock[0]))
    run()
    station.head = "2"*40
    for i in range(24):
        assert read()["status"] == "soaking"
        clock[0] += 600
        run()
    assert read()["status"] == "public" and read()["commit"] == "1"*40
    assert station.events.count("tests") == 1 and archive.read_bytes() == original


def test_new_error_holds_after_install(station):
    run()
    station.installed = read()["tag"]
    station.errors.add("Boom")
    run()
    assert read()["status"] == "held" and "Boom" in read()["reason"]


def test_first_tag_survives_restart(station, monkeypatch):
    original = pub.phase

    def interrupt(name):
        original(name)
        if name == "draft":
            station.tags.append(read()["tag"])
            raise KeyboardInterrupt
    with monkeypatch.context() as m:
        m.setattr(pub, "phase", interrupt)
        with pytest.raises(KeyboardInterrupt):
            run("publish")
    run()
    assert read()["status"] == "public"


def test_edited_managed_file_stops_staged(station):
    run("publish")
    station.installed = read()["tag"]
    station.head = "2"*40
    run()
    station.edited = True
    run()
    assert read()["status"] == "held"


def test_newer_tag_during_soak(station):
    run()
    station.installed = read()["tag"]
    run()
    station.tags.append("v1.1.0")
    with pytest.raises(ValueError, match="newer"):
        run()
    assert not station.releases


def test_revert_interrupted_before_latest(station, monkeypatch):
    run("publish")
    station.head = "2"*40
    run("publish")
    station.events.clear()
    original = pub.phase

    def interrupt(name):
        original(name)
        if name == "latest":
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(pub, "phase", interrupt)
        with pytest.raises(KeyboardInterrupt):
            run("revert")
    run()
    assert station.events[0] == ("edit", "v1.0.0")
    assert read()["status"] == "public" and read()["commit"] == "1"*40


def test_alone_retry_after_parallel_parts(tmp_path, monkeypatch):
    from threading import Barrier
    root = tmp_path / "src"
    (root / "tests").mkdir(parents=True)
    for name in ["test_a.py", "test_b.py"]:
        (root / "tests" / name).touch()
    barrier = Barrier(2, timeout=2)
    calls = []

    def check(*args, **kwargs):
        if "pytest" in args:
            calls.append(args[-1])
            if len(calls) <= 2:
                barrier.wait()
            if args[-1].endswith("test_a.py"):
                raise subprocess.CalledProcessError(1, args)

    monkeypatch.setattr(pub, "STATE", tmp_path)
    monkeypatch.setattr(pub, "cmd", check)
    with pytest.raises(subprocess.CalledProcessError):
        pub.tests(root, tmp_path, "abc")
    assert len(calls) == 3 and calls[-1].endswith("test_a.py")


def test_recovery_after_public_before_receipt(station, monkeypatch):
    original = pub.save

    def stop(name, value):
        original(name, value)
        if name == "published" and value.get("tag"):
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(pub, "save", stop)
        with pytest.raises(KeyboardInterrupt):
            run("publish")
    run()
    assert read()["status"] == "public"
    assert station.events.count(("edit", "v1.0.0")) == 1
    assert read("published")["previous"] == {}


def test_recovery_after_rollback_interruption(station, monkeypatch):
    run("publish")
    station.head = "2"*40
    run()
    original = pub.phase

    def interrupt(name):
        original(name)
        if name == "rollback":
            raise KeyboardInterrupt

    with monkeypatch.context() as m:
        m.setattr(pub, "phase", interrupt)
        with pytest.raises(KeyboardInterrupt):
            run("hold", "problem")
    run()
    assert station.events[-2] == ("rollback", "v1.0.0", True)
    assert "problem" in station.events[-1]


def test_refuse_changed_archive(station):
    run()
    c = read()
    pub.archive_for(c).write_bytes(b"edited")
    with pytest.raises(ValueError, match="Archive changed"):
        pub.checked_archive(c)


def test_no_reuse_of_staged_tag_for_different_commit(station, monkeypatch):
    run()
    station.head = "2"*40
    monkeypatch.setattr(pub, "checkout", lambda _: None)
    run("publish")
    assert read()["tag"] != "v1.0.0" or read()["commit"] == "1"*40


def test_baseline_errors(station):
    run("publish")
    health = Path.home() / ".local/state/herdr-chibi/health"
    health.mkdir(parents=True)
    (health / "workers.json").write_text(json.dumps(dict(version="v1.0.0", errors={"Old": 2}, ok_at=10)))
    station.head = "2"*40
    run()
    assert read()["baseline"] == ["Old"]
    station.installed = read()["tag"]
    station.errors.add("Old")
    run()
    assert read()["status"] == "soaking"


def test_plan_only_reports_eligible_payload(station):
    run("publish")
    assert pub.dispatch(SimpleNamespace(command="plan")) is None
    assert station.events.count("tests") == 1


def test_fail_after_latest_does_not_restage_bad_release(station, monkeypatch):
    run("publish")
    station.head = "2"*40
    run("publish")

    def fail(*args):
        raise subprocess.CalledProcessError(1, "test")
    monkeypatch.setattr(pub, "tests", fail)
    run("revert")
    assert ("rollback", "v1.0.0", True) in station.events
    assert ("rollback", "v1.0.1", True) not in station.events


def test_hold_with_the_real_engine(station, monkeypatch, tmp_path):
    """The engine takes its own lock, so the publisher must not hold it."""
    from shell import herdr_update as engine
    monkeypatch.setattr(engine, "SIGNERS", "herdr-chibi " + station.key.with_suffix(".pub").read_text())
    monkeypatch.setattr(engine, "BASE", tmp_path / ".local/share/herdr-chibi-update")
    monkeypatch.setattr(engine, "SHARE", tmp_path / ".local/share/herdr-chibi")
    monkeypatch.setattr(pub, "engine", lambda: engine)
    run("publish")
    station.head = "2"*40
    run()
    c = read()
    archive = pub.STATE / c["tag"] / f"herdr-chibi-{c['tag']}.tar.gz"
    assert engine.stage(archive, c["sha256"], c["tag"])[0] == 0
    run("hold", "looks wrong")
    ready = engine.load("ready.json")
    assert (ready["version"], ready["rollback"]) == ("v1.0.0", True)
    assert "looks wrong" in (engine.BASE / "notice").read_text()


def test_hold_before_staging_leaves_the_installed_version_alone(station, monkeypatch):
    run("publish")
    station.head, station.installed = "2"*40, "v1.0.0"
    monkeypatch.setattr(pub, "tests", lambda *_: pub.require(False, "bad"))
    run()
    assert read()["status"] == "held"
    assert not [e for e in station.events if e[0] == "rollback"]


def test_minimum_herdr_version(station, monkeypatch):
    checkout = pub.checkout

    def newer(commit):
        checkout(commit)
        (pub.STATE / "clone/shell/HERDR_MIN").write_text("0.1.22\n")

    monkeypatch.setattr(pub, "checkout", newer)
    run("publish")
    assert json.loads((pub.STATE / read()["tag"] / "release.json").read_text())["herdr_min"] == "0.1.22"


def test_failures_are_reported(station, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(pub.time, "time", lambda: clock[0])

    def stop(error):
        def fail():
            raise error
        monkeypatch.setattr(pub, "sync", fail)
        with pytest.raises(type(error)):
            run()
        return [e for e in station.events if isinstance(e, str) and "stopped" in e]

    offline = subprocess.CalledProcessError(128, "git")
    assert not stop(offline)
    clock[0] += 3600
    assert len(stop(offline)) == 1
    assert "main was rewritten" in stop(ValueError("main was rewritten"))[-1]


def test_installed_publisher_follows_the_last_release(tmp_path, monkeypatch):
    tools = tmp_path / ".local/share/herdr-chibi-publisher/tools"
    tools.mkdir(parents=True)
    for name in ("release.py", "soak.py"):
        (tools / name).write_text("old = 1\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(pub, "git", lambda *a: "new = 2")
    pub.refresh_tools("abc")
    assert (tools / "soak.py").read_text() == "old = 1\n"
    monkeypatch.setattr(pub, "__file__", str(tools / "release.py"))
    pub.refresh_tools("abc")
    assert (tools / "soak.py").read_text() == "new = 2\n"
    monkeypatch.setattr(pub, "git", lambda *a: "broken =")
    with pytest.raises(SyntaxError):
        pub.refresh_tools("abc")
    assert (tools / "soak.py").read_text() == "new = 2\n"


def test_a_key_users_do_not_have_stops_the_release(station, monkeypatch):
    """The release users already run must accept the signature as well."""
    line = "herdr-chibi " + " ".join(station.key.with_suffix(".pub").read_text().split()[:2])
    station.shown = f'SIGNERS = "{line}"\n--check'
    from shell import herdr_update as update
    signers = []

    def verify(data, sig):
        signers.append(engine.SIGNERS)
        if engine.SIGNERS != "new":
            monkeypatch.setattr(update, "SIGNERS", engine.SIGNERS)
            update.verify_signature(data, sig)

    engine = pub.engine()
    engine.SIGNERS, engine.verify_signature = "new", verify
    run("publish")
    station.head, engine.SIGNERS = "2"*40, "new"
    run("publish")
    assert signers == ["new", "new", line] and read()["status"] == "public"
    other = station.key.with_name("other")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", other], check=True)
    station.shown = f'SIGNERS = "herdr-chibi {" ".join(other.with_suffix(".pub").read_text().split()[:2])}"\n--check'
    station.head, engine.SIGNERS = "3"*40, "new"
    with pytest.raises(ValueError, match="signature"):
        run("publish")
    assert read()["tag"] not in station.releases


def test_no_revert_to_a_release_that_cannot_update_itself(station):
    run("publish")
    station.head = "2"*40
    run("publish")
    station.shown = "old engine"
    with pytest.raises(ValueError, match="cannot update itself"):
        run("revert")
    assert read()["tag"] == "v1.0.1"


def test_sandbox_hides_the_key_and_the_network(tmp_path, monkeypatch):
    if subprocess.run(["sh", "-c", "bwrap --ro-bind / / --unshare-net true"], capture_output=True).returncode:
        pytest.skip("bubblewrap is not usable here")
    home, scratch = tmp_path / "home", tmp_path / "scratch"
    (home / ".config/herdr-chibi").mkdir(parents=True)
    (home / ".config/herdr-chibi/release-key").write_text("secret")
    scratch.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(pub, "STATE", tmp_path / "state")
    script = f"cat {home}/.config/herdr-chibi/release-key; touch {home}/x; ls /run; wc -l < /proc/net/route; touch {scratch}/ok"
    out = subprocess.run([*pub.sandbox(scratch), "sh", "-c", script], capture_output=True, text=True)
    assert "secret" not in out.stdout and out.stdout.split()[-1] == "1"
    assert (scratch / "ok").exists() and not (home / "x").exists()


@pytest.mark.parametrize("public", [False, True])
def test_revert_while_publishing(station, monkeypatch, public):
    run("publish")
    station.head = "2"*40
    record = pub.record if public else pub.sign
    monkeypatch.setattr(pub, record.__name__, lambda *_: pub.require(False, "killed"))
    with pytest.raises(ValueError, match="killed"):
        run("publish")
    monkeypatch.setattr(pub, record.__name__, record)
    assert read()["status"] == "publishing"
    run("revert")
    c, last = read(), read("published")
    if public:
        assert (c["tag"], c["source"], c["status"]) == ("v1.0.2", "revert", "public")
        assert last["commit"] == "1"*40
    else:
        assert (c["tag"], c["status"], last["tag"]) == ("v1.0.1", "held", "v1.0.0")
        assert "v1.0.1" not in station.releases


def test_publish_now_uses_the_build_that_waits(station):
    run("publish")
    station.head = "2"*40
    run()
    waiting = read()
    assert waiting["status"] == "staged"
    checks = station.events.count("tests")
    run("publish")
    assert (read()["tag"], read()["sha256"]) == (waiting["tag"], waiting["sha256"])
    assert read()["status"] == "public" and station.events.count("tests") == checks


def test_damaged_version_marker_holds(station, monkeypatch):
    run("publish")
    station.head = "2"*40
    run()
    engine = pub.engine()

    def broken():
        raise ValueError("Managed file changed")

    engine.installed = broken
    station.edited = True
    run()
    assert read()["status"] == "held" and "verification" in read()["reason"]
    assert not [e for e in station.events if e[0] == "rollback"]


def test_revert_again_finishes_an_interrupted_revert(station, monkeypatch):
    run("publish")
    station.head = "2"*40
    run("publish")
    sign = pub.sign
    monkeypatch.setattr(pub, "sign", lambda *_: pub.require(False, "offline"))
    with pytest.raises(ValueError, match="offline"):
        run("revert")
    monkeypatch.setattr(pub, "sign", sign)
    run("revert")
    c = read()
    assert (c["tag"], c["source"], c["status"]) == ("v1.0.2", "revert", "public")
    assert read("published")["commit"] == "1"*40
