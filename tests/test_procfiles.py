"""The collector's `procfiles` command: the files one agent lookup needs, read in one guest process.
A fake /proc tree stands in for the real one (--proc), so nothing here depends on the machine."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "collector" / "chibi_data.py"
ID = "02f28a1e-42d7-465f-99b2-d66f7c611782"
RID = "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"


def stat(pid, comm, ppid, start, tpgid=-1):
    return f"{pid} ({comm}) S {ppid} {pid} {ppid} 0 {tpgid} 0 0 0 0 0 0 0 0 0 20 0 1 0 {start} 1000 100"


class Tree:
    """A fake /proc under tmp_path/proc and Claude config folders under tmp_path/cfg*."""

    def __init__(self, tmp_path):
        self.proc = tmp_path / "proc"
        self.proc.mkdir()
        self.cfg = tmp_path / "cfg"
        (self.cfg / "sessions").mkdir(parents=True)

    def process(self, pid, comm, ppid, start, tpgid=-1):
        d = self.proc / str(pid)
        d.mkdir(exist_ok=True)
        (d / "stat").write_text(stat(pid, comm, ppid, start, tpgid))

    def session(self, pid, text=None):
        (self.cfg / "sessions" / f"{pid}.json").write_text(text if text is not None else json.dumps({"pid": pid, "sessionId": ID}))

    def rollout(self, pid, name):
        fd = self.proc / str(pid) / "fd"
        fd.mkdir(exist_ok=True)
        (fd / "5").symlink_to(f"/home/u/.codex/sessions/2026/12/16/{name}")

    def run(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPT), "procfiles", "--proc", str(self.proc), *args],
                           capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)


@pytest.fixture
def tree(tmp_path):
    return Tree(tmp_path)


def test_walks_from_the_foreground_process_up_to_the_root_and_reads_each_session_file(tree):
    tree.process(10, "bash", 1, 100)
    tree.process(30, "claude", 10, 500)
    tree.process(44, "git", 30, 900)
    tree.session(30)
    out = tree.run("--fg", "44", "--root", "10", "--dirs", str(tree.cfg))
    assert set(out["files"]) == {
        "/proc/44/stat", "/proc/30/stat", "/proc/10/stat",
        f"{tree.cfg}/sessions/44.json", f"{tree.cfg}/sessions/30.json", f"{tree.cfg}/sessions/10.json",
    }
    assert out["files"]["/proc/30/stat"].startswith("30 (claude)")
    assert json.loads(out["files"][f"{tree.cfg}/sessions/30.json"])["sessionId"] == ID
    assert out["files"][f"{tree.cfg}/sessions/44.json"] is None  # absent is null, as readTextFile answers


def test_the_walk_stops_at_the_root_and_never_reads_above_it(tree):
    tree.process(1, "init", 0, 1)
    tree.process(5, "tmux", 1, 2)
    tree.process(10, "bash", 5, 100)
    tree.process(30, "claude", 10, 500)
    out = tree.run("--fg", "30", "--root", "10")
    assert set(out["files"]) == {"/proc/30/stat", "/proc/10/stat"}


def test_no_foreground_named_the_shells_terminal_group_says_which_process_is_in_front(tree):
    tree.process(10, "bash", 1, 100, tpgid=30)
    tree.process(30, "codex", 10, 500, tpgid=30)
    out = tree.run("--root", "10")
    assert "/proc/30/stat" in out["files"] and "/proc/10/stat" in out["files"]
    # the shell itself in front: only the shell is read
    tree.process(10, "bash", 1, 100, tpgid=10)
    assert set(tree.run("--root", "10")["files"]) == {"/proc/10/stat"}


def test_a_process_that_is_gone_is_null_not_an_error(tree):
    out = tree.run("--fg", "77", "--root", "77")
    assert out["files"] == {"/proc/77/stat": None}


def test_a_read_that_fails_is_false(tree):
    tree.process(20, "claude", 1, 500)
    (tree.proc / "20" / "stat").unlink()
    (tree.proc / "20" / "stat").mkdir()  # reading a directory fails with EISDIR, not ENOENT
    out = tree.run("--fg", "20", "--root", "20", "--dirs", str(tree.cfg))
    assert out["files"]["/proc/20/stat"] is False


def test_no_walk_reads_only_the_one_process_and_its_session_file(tree):
    tree.process(10, "bash", 1, 100)
    tree.process(30, "claude", 10, 500)
    tree.session(30)
    out = tree.run("--fg", "30", "--no-walk", "--dirs", str(tree.cfg))
    assert set(out["files"]) == {"/proc/30/stat", f"{tree.cfg}/sessions/30.json"}


def test_a_chain_longer_than_eight_is_cut_like_the_header_does(tree):
    for pid in range(20, 40):
        tree.process(pid, "x", pid + 1, pid)
    out = tree.run("--fg", "20", "--root", "99")
    assert len(out["files"]) == 8


def test_a_loop_of_parents_ends(tree):
    tree.process(20, "a", 21, 1)
    tree.process(21, "b", 20, 2)
    out = tree.run("--fg", "20", "--root", "99")
    assert len(out["files"]) <= 8


def test_codex_rollout_names_come_back_per_process_only_when_asked(tree):
    tree.process(20, "codex", 1, 500)
    tree.rollout(20, f"rollout-2026-12-16T08-00-00-{RID}.jsonl")
    assert tree.run("--fg", "20", "--root", "20")["rollouts"] == {}
    out = tree.run("--fg", "20", "--root", "20", "--rollout")
    assert out["rollouts"] == {"20": f"rollout-2026-12-16T08-00-00-{RID}.jsonl"}


def test_a_process_with_no_open_rollout_gets_an_empty_text(tree):
    tree.process(20, "codex", 1, 500)
    assert tree.run("--fg", "20", "--root", "20", "--rollout")["rollouts"] == {"20": ""}


def test_nothing_but_absolute_session_folders_are_read(tree):
    tree.process(20, "claude", 1, 500)
    out = tree.run("--fg", "20", "--root", "20", "--dirs", "relative/dir:" + str(tree.cfg))
    assert not any(k.startswith("relative") for k in out["files"])
    assert f"{tree.cfg}/sessions/20.json" in out["files"]


def test_a_nested_pane_run_rides_in_the_same_process(tmp_path, tree):
    tree.process(20, "claude", 1, 500)
    out = tree.run("--fg", "20", "--root", "20", "--run", json.dumps(["pane", "--session", "", "--agent", "claude"]))
    assert set(out["run"]) == {"model", "context_pct", "tps", "branch", "workers"}


def test_only_pane_may_ride(tree):
    tree.process(20, "claude", 1, 500)
    out = tree.run("--fg", "20", "--root", "20", "--run", json.dumps(["quota"]))
    assert out["run"] is None
    out = tree.run("--fg", "20", "--root", "20", "--run", "not json")
    assert out["run"] is None


def test_the_real_proc_answers_for_this_very_process():
    p = subprocess.run([sys.executable, str(SCRIPT), "procfiles", "--fg", str(os.getpid()), "--no-walk"],
                       capture_output=True, text=True, timeout=30)
    out = json.loads(p.stdout)
    assert out["files"][f"/proc/{os.getpid()}/stat"].startswith(f"{os.getpid()} (")
