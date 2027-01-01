"""Tests for collector/chibi_data.py. Fixtures are synthetic."""
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
SCRIPT = ROOT / "collector" / "chibi_data.py"
S1 = "c1111111-1111-4111-8111-111111111111"
K1 = "019c0000-0000-7000-8000-000000000001"
EVENTS = ".local/share/agent-ops/fanout/events"


def make_home(tmp_path, usage="fanout_usage.json", events=True, claude=True, codex=True):
    home = tmp_path / "home"
    bindir = tmp_path / "bin"
    home.mkdir(exist_ok=True)
    bindir.mkdir(exist_ok=True)
    if claude:
        d = home / ".claude/projects/-proj"
        d.mkdir(parents=True)
        shutil.copy(FIX / "claude_session.jsonl", d / f"{S1}.jsonl")
    if codex:
        d = home / ".codex/sessions/2026/12/10"
        d.mkdir(parents=True)
        shutil.copy(FIX / "codex_rollout.jsonl", d / f"rollout-2026-12-10T09-00-00-{K1}.jsonl")
    if events:
        d = home / EVENTS
        d.mkdir(parents=True)
        shutil.copy(FIX / "events.jsonl", d / "2026-12.jsonl")
    if usage:
        fake = bindir / "fanout"
        fake.write_text(
            "#!/bin/sh\n"
            f'echo x >> "{tmp_path}/fanout-calls"\n'
            f'cat "{FIX / usage}"\n'
        )
        fake.chmod(0o755)
    return home


def run(tmp_path, home, *args):
    env = {
        "HOME": str(home),
        "PATH": f"{tmp_path / 'bin'}:/usr/bin:/bin",
    }
    p = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env, capture_output=True, text=True, timeout=30,
    )
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def accounts(out):
    return {a["name"]: a for a in out["accounts"]}


# ---- quota ----

def test_quota_percentages_and_order(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "quota")
    assert [a["name"] for a in out["accounts"]] == ["Claude", "Claude 2", "Codex", "Codex 2", "AGY"]
    acc = accounts(out)
    assert acc["Codex"] == {"id": "codex", "name": "Codex", "agent": "codex", "h5": 18, "week": 26, "h5_limit": True}
    assert acc["Codex 2"]["h5"] == 100 and acc["Codex 2"]["week"] == 100
    assert acc["AGY"]["h5"] == 98 and acc["AGY"]["week"] == 100
    # claude has no 5h meter and is healthy: no 5h limit, so h5 is null and h5_limit false
    assert acc["Claude"] == {"id": "claude", "name": "Claude", "agent": "claude", "h5": None, "week": 93, "h5_limit": False}
    assert acc["Claude 2"] == {"id": "claude2", "name": "Claude 2", "agent": "claude", "h5": 100, "week": 24, "h5_limit": True}


def test_named_subscriptions_replace_old_cache_in_report_order(tmp_path):
    usage = tmp_path / "usage.json"
    usage.write_text(json.dumps([
        {"kind": "subscription", "id": "codex3", "agent": "codex", "name": "  Te\n am\x7f  ",
         "meters": [{"label": "week", "leftPct": 9}]},
        {"kind": "api", "id": "api", "name": "API"},
        {"kind": "subscription", "id": "a", "name": "A" * 30, "agent": "claude", "problem": "offline"},
    ]))
    home = make_home(tmp_path, usage=usage)
    cache = home / ".cache/herdr-chibi"
    cache.mkdir(parents=True)
    (cache / "quota.json").write_text(json.dumps({
        "v": 3, "ts": datetime.now().timestamp(), "ttl": 100, "accounts": [{"name": "Codex"}],
    }))
    assert run(tmp_path, home, "quota")["accounts"] == [
        {"id": "codex3", "name": "Te am", "agent": "codex", "h5": None, "week": 9, "h5_limit": False},
        {"id": "a", "name": "A" * 24, "agent": "claude", "h5": None, "week": None, "h5_limit": None},
    ]


def test_named_report_keeps_every_subscription_with_a_usable_id():
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data as c
    old = c.accounts_from(None)
    assert c.accounts_from([]) == old
    # A name on a paid API row says nothing about the subscriptions.
    assert c.accounts_from([{"kind": "api", "id": "api", "name": "API"}]) == old
    row = {"kind": "subscription", "id": "x", "name": "Work"}
    rows = [None, row, dict(row, id="y", name="\u200b\u200b"), dict(row, id="z", name=42), dict(row, id=" "), dict(row, id=[])]
    assert [(a["id"], a["name"]) for a in c.accounts_from(rows)] == [("x", "Work"), ("y", "y"), ("z", "z")]
    odd = dict(row, meters=[{"label": ["5h"], "leftPct": 1}, {"label": {}, "leftPct": 1}, {"label": "week", "leftPct": 7}])
    assert c.accounts_from([odd])[0]["week"] == 7


def test_a_failed_run_keeps_the_named_rows_without_numbers(tmp_path):
    home = make_home(tmp_path, usage=None)
    cache = home / ".cache/herdr-chibi"
    cache.mkdir(parents=True)
    work = {"id": "work", "name": "Work", "agent": "codex", "h5": 5, "week": 9, "h5_limit": True}
    (cache / "quota.json").write_text(json.dumps({"v": 4, "ts": 1, "ttl": 100, "accounts": [work]}))
    empty = dict(work, h5=None, week=None, h5_limit=None)
    assert run(tmp_path, home, "quota")["accounts"] == [empty]
    assert json.loads((cache / "quota.json").read_text())["accounts"] == [empty]


def test_quota_h5_limit_signed_out_is_null(tmp_path):
    home = make_home(tmp_path, usage="fanout_usage_claude2_down.json")
    acc = accounts(run(tmp_path, home, "quota"))
    assert acc["Claude 2"] == {"id": "claude2", "name": "Claude 2", "agent": "claude", "h5": None, "week": None, "h5_limit": None}
    assert acc["Claude"]["h5_limit"] is False  # others stay intact


def test_quota_one_failing_provider_leaves_others(tmp_path):
    home = make_home(tmp_path, usage="fanout_usage_codex_down.json")
    acc = accounts(run(tmp_path, home, "quota"))
    assert acc["Codex"]["h5"] is None and acc["Codex"]["week"] is None
    assert acc["Codex"]["h5_limit"] is None
    assert acc["Claude"]["week"] == 93
    assert acc["AGY"]["h5"] == 98


def test_quota_fanout_missing_or_failing(tmp_path):
    home = make_home(tmp_path, usage=None)
    out = run(tmp_path, home, "quota")
    assert [a["name"] for a in out["accounts"]] == ["Claude", "Claude 2", "Codex", "Codex 2", "AGY"]
    assert [a["agent"] for a in out["accounts"]] == ["claude", "claude", "codex", "codex", "agy"]
    assert all(a["h5"] is None and a["week"] is None and a["h5_limit"] is None for a in out["accounts"])


def test_quota_cached_mode_600(tmp_path):
    home = make_home(tmp_path)
    first = run(tmp_path, home, "quota")
    second = run(tmp_path, home, "quota")
    assert first == second
    assert len((tmp_path / "fanout-calls").read_text().split()) == 1
    cache = home / ".cache/herdr-chibi"
    files = [p for p in cache.iterdir() if p.is_file()]
    assert files and all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in files)


# ---- pane ----

def test_pane_claude_dedupes_and_skips_cut_line(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "pane", "--session", S1, "--agent", "claude")
    assert out["model"] == "claude-opus-5-5"
    assert out["context_pct"] == 3.0  # (1 + 200 + 30000) / 1M, latest turn
    assert out["tps"] is None


def test_pane_codex_uses_window_from_file(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "pane", "--session", K1, "--agent", "codex")
    assert out["model"] == "gpt-6.1-sol"
    assert out["context_pct"] == 10.0  # 40000 / 400000


def test_pane_unknown_window_is_null():
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data
    assert chibi_data.context_window("mystery-x1") is None
    assert chibi_data.context_window("claude-opus-5-5") == 1_000_000


def put_store(home, name, data, account=".claude"):
    d = home / account / "plugins/store"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(data if isinstance(data, str) else json.dumps(data))


def test_pane_reads_the_speed_a_claude_plugin_measured(tmp_path):
    home = make_home(tmp_path)
    put_store(home, "broken_inline-0.json", '{"tps:' + S1 + '": ')
    put_store(home, "other_inline-1.json", {"x": 1})
    put_store(home, "statusbar_inline-2.json", {f"tps:{S1}": {"outputTokens": 16500, "elapsedMs": 100_000}, "tps:else": {"outputTokens": 1, "elapsedMs": 1}})
    put_store(home, "chibi-tps_inline-3.json", {f"tps:{S1}": {"outputTokens": 10, "elapsedMs": 1000}})
    assert run(tmp_path, home, "pane", "--session", S1, "--agent", "claude")["tps"] == 165.0  # the longer measurement
    assert run(tmp_path, home, "pane", "--session", K1, "--agent", "codex")["tps"] is None


@pytest.mark.parametrize("bad", [{"outputTokens": 5, "elapsedMs": 0}, {"outputTokens": -1, "elapsedMs": 9}, {"outputTokens": "5", "elapsedMs": 9}, [], None])
def test_pane_shows_no_speed_from_a_senseless_measurement(tmp_path, bad):
    home = make_home(tmp_path)
    put_store(home, "statusbar_inline-2.json", {f"tps:{S1}": bad})
    assert run(tmp_path, home, "pane", "--session", S1, "--agent", "claude")["tps"] is None


def git_head(repo, text):
    (repo / ".git").mkdir(parents=True)
    (repo / ".git/HEAD").write_text(text)


def test_branch_of_a_folder(tmp_path):
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data as c
    repo = tmp_path / "repo"
    git_head(repo, "ref: refs/heads/feat/pane-branch\n")
    (repo / "a/b").mkdir(parents=True)
    assert c.branch_of(str(repo)) == "feat/pane-branch" and c.branch_of(str(repo / "a/b")) == "feat/pane-branch"
    real = repo / ".git/worktrees/wt"
    real.mkdir(parents=True)
    (real / "HEAD").write_text("ref: refs/heads/sprint-a\n")
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {real}\n")
    assert c.branch_of(str(wt)) == "sprint-a"
    (wt / ".git").write_text("gitdir: ../repo/.git/worktrees/wt\n")  # relative
    assert c.branch_of(str(wt)) == "sprint-a"
    (repo / ".git/HEAD").write_text("0123456789abcdef0123456789abcdef01234567\n")
    assert c.branch_of(str(repo)) == "0123456"  # no branch checked out: the commit
    for odd in ("ref: refs/heads/.invalid\n", "", "ref: refs/heads/a\x1b[0mb\n"):
        (repo / ".git/HEAD").write_text(odd)
        assert c.branch_of(str(repo)) is None
    for gone in (None, "", "relative", str(tmp_path / "gone")):
        assert c.branch_of(gone) is None


@pytest.mark.parametrize("kind", ["claude", "codex"])
def test_pane_names_the_branch_the_agent_works_on(tmp_path, kind):
    home = make_home(tmp_path)
    repo = tmp_path / "repo"
    git_head(repo, "ref: refs/heads/main\n")
    if kind == "claude":
        f, line = next((home / ".claude/projects").rglob("*.jsonl")), {"type": "user", "cwd": str(repo)}
    else:
        f, line = next((home / ".codex/sessions").rglob("*.jsonl")), {"type": "turn_context", "payload": {"cwd": str(repo)}}
    with f.open("a") as fh:
        fh.write("\n" + json.dumps(line) + "\n")
    out = run(tmp_path, home, "pane", "--session", S1 if kind == "claude" else K1, "--agent", kind)
    assert out["branch"] == "main" and out["model"]


def test_pane_no_transcript_no_events(tmp_path):
    home = make_home(tmp_path, events=False, claude=False, codex=False)
    out = run(tmp_path, home, "pane", "--session", S1, "--agent", "claude")
    assert out == {"model": None, "context_pct": None, "tps": None, "branch": None, "workers": None}


def test_pane_workers_counts_recent_running_only(tmp_path):
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    def iso(dt): return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    lines = [
        {"event": "job_start", "ts": iso(now - timedelta(minutes=5)), "job": "A", "session": S1},
        {"event": "job_start", "ts": iso(now - timedelta(minutes=9)), "job": "B", "session": S1},
        {"event": "job_end", "ts": iso(now - timedelta(minutes=8)), "job": "B", "session": S1},
        {"event": "job_start", "ts": iso(now - timedelta(days=2)), "job": "C", "session": S1},
        {"event": "job_start", "ts": iso(now - timedelta(minutes=5)), "job": "D", "session": "other"},
    ]
    d = home / EVENTS
    d.mkdir(parents=True)
    (d / f"{now:%Y-%m}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    out = run(tmp_path, home, "pane", "--session", S1, "--agent", "claude")
    assert out["workers"] == 1


def test_pane_rejects_odd_session_id(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "pane", "--session", "../../etc/x", "--agent", "claude")
    assert out["model"] is None and out["context_pct"] is None


# ---- tab ----

SINCE = "2026-12-10T10:00:00Z"


def rows_by_name(out):
    return {r["name"]: r for r in out["rows"]}


def test_tab_totals_and_rows(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", S1, "--since", SINCE)
    assert out["runs"] == 5
    assert out["new_tokens"] == 1706 + 1500 + 200 + 100
    assert out["cache_pct"] == 95  # 67200 / (67200 + 3506)
    assert out["paid_usd"] == pytest.approx(0.15)
    rows = rows_by_name(out)
    chat = rows["Claude Code"]
    assert chat == {"who": "claude", "name": "Claude Code", "runs": None, "failed": None,
                    "seconds": 90, "new_tokens": 1706, "cached": 59000, "cost": "Plan"}
    muse = rows["muse-ember-1.1"]
    assert (muse["who"], muse["runs"], muse["failed"], muse["seconds"]) == ("muse", 2, 1, 150)
    assert (muse["new_tokens"], muse["cached"]) == (1500, 7000)
    assert muse["cost"] == pytest.approx(0.15)
    assert rows["gpt-6-luna"]["cost"] == "Plan"
    # order: chat first, then most runs first
    assert [r["name"] for r in out["rows"]][:2] == ["Claude Code", "muse-ember-1.1"]


def test_tab_agy_tokens_are_null(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", S1, "--since", SINCE)
    agy = rows_by_name(out)["gemini-4-neon"]
    assert agy["who"] == "gemini" and agy["runs"] == 1
    assert agy["new_tokens"] is None and agy["cached"] is None
    assert agy["seconds"] == 20


def test_tab_unknown_model_kept_with_null_who_and_cost(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", S1, "--since", SINCE)
    row = rows_by_name(out)["mystery-x1"]
    assert row["who"] is None and row["cost"] is None and row["runs"] == 1


def test_tab_since_filters_runs_and_transcript(tmp_path):
    home = make_home(tmp_path)
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", "2026-12-10T11:35:00Z")
    rows = rows_by_name(out)
    assert out["runs"] == 3  # J4, J2, J5
    assert "gpt-6-luna" not in rows
    assert rows["muse-ember-1.1"]["runs"] == 1
    # transcript is also cut: nothing after 11:35 in the claude file
    assert "Claude Code" not in rows
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", "2026-12-10T10:30:00Z")
    chat = rows_by_name(out)["Claude Code"]
    assert (chat["new_tokens"], chat["cached"], chat["seconds"]) == (201, 30000, 30)


def test_tab_since_with_offset(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", S1, "--since", "2026-12-10T18:35:00+07:00")
    assert out["runs"] == 3


def test_tab_codex_session_row(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", K1, "--since", "2026-12-10T08:00:00Z")
    row = rows_by_name(out)["Codex"]
    assert row["who"] == "gpt"
    assert (row["new_tokens"], row["cached"]) == (10000, 31000)  # input minus cached


def test_tab_missing_events_folder(tmp_path):
    home = make_home(tmp_path, events=False)
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    assert out["runs"] is None and out["paid_usd"] is None
    assert out["new_tokens"] == 1706  # transcript still counted
    assert [r["name"] for r in out["rows"]] == ["Claude Code"]


def test_tab_session_without_transcript(tmp_path):
    home = make_home(tmp_path, claude=False)
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    assert "Claude Code" not in rows_by_name(out)
    assert out["runs"] == 5


def test_tab_nothing_at_all(tmp_path):
    home = make_home(tmp_path, events=False, claude=False, codex=False)
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    assert out == {"runs": None, "new_tokens": None, "cache_pct": None, "paid_usd": None,
                   "paid_partial": None, "rows": []}


def test_tab_cut_off_last_event_line_skipped(tmp_path):
    # the fixture ends with a half-written job_start for J8; it must not count
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", S1, "--since", SINCE)
    assert out["runs"] == 5


# ---- cast ----

def agent(harness, model, status, kind="agent", empty=False):
    return {"harness": harness, "model": model, "status": status, "quota_empty": empty, "kind": kind}


def cast_full(tmp_path, agents):
    home = make_home(tmp_path, usage=None, events=False, claude=False, codex=False)
    return run(tmp_path, home, "cast", "--agents", json.dumps(agents))


def cast(tmp_path, agents):
    """who and pose only; the worker flag has its own test."""
    return [{k: v for k, v in c.items() if k != "worker"} for c in cast_full(tmp_path, agents)]


def test_cast_seven_candidates_five_in_fixed_order(tmp_path):
    agents = [
        agent("openrouter-fanout", "kimi-k2.7-code", "working", "worker"),
        agent("claude", "claude-opus-5-5", "working"),
        agent("meta", "muse-ember-1.1", "working", "worker"),
        agent("codex", "gpt-6", "idle"),
        agent("modelscope", "deepseek-ai/DeepSeek-V4", "blocked", "worker"),
        agent("agy", "gemini-4-neon", "done"),
        agent("openrouter-fanout", "glm-5.2", "working", "worker"),
    ]
    assert cast(tmp_path, agents) == [
        {"who": "deepseek", "pose": "needs"},
        {"who": "claude", "pose": "working"},
        {"who": "gpt", "pose": "sleep"},
        {"who": "gemini", "pose": "done"},
        {"who": "kimi", "pose": "working"},
    ]


def test_cast_two_codex_accounts_one_character_most_urgent_pose(tmp_path):
    agents = [
        agent("codex", "gpt-6", "idle"),
        agent("codex2", "gpt-6.3-astra", "working", "worker"),
        agent("codex2", "gpt-6.3-astra", "done", "worker"),
    ]
    assert cast(tmp_path, agents) == [{"who": "gpt", "pose": "working"}]
    agents.append(agent("codex2", "gpt-6.3-astra", "idle", "agent", empty=True))
    assert cast(tmp_path, agents) == [{"who": "gpt", "pose": "empty"}]
    agents.append(agent("codex", "gpt-6", "blocked", "agent", empty=True))
    assert cast(tmp_path, agents) == [{"who": "gpt", "pose": "needs"}]


def test_cast_worker_flag_means_no_open_agent_of_that_character(tmp_path):
    agents = [
        agent("claude", "claude-opus-5-5", "working"),
        agent("meta", "muse-ember-1.1", "working", "worker"),
        agent("codex", "gpt-6", "idle", "worker"),
        agent("codex", "gpt-6", "idle"),
    ]
    out = {c["who"]: c["worker"] for c in cast_full(tmp_path, agents)}
    assert out == {"claude": False, "gpt": False, "muse": True}


def test_cast_unknown_model_skipped_and_bad_input(tmp_path):
    out = cast(tmp_path, [agent("omp", "mystery-x1", "working"), agent("claude", "x", "unknown")])
    assert out == [{"who": "claude", "pose": "sleep"}]
    home = tmp_path / "home"
    assert run(tmp_path, home, "cast", "--agents", "not json") == []


def test_cast_omp_agent_without_a_model_is_claude(tmp_path):
    for model in ("", None):
        agents = [{"harness": "omp", "model": model, "status": "working", "quota_empty": False, "kind": "agent"}]
        assert cast(tmp_path, agents) == [{"who": "claude", "pose": "working"}]
    agents = [{"harness": "omp", "status": "blocked", "quota_empty": False, "kind": "agent"}]  # no model key at all
    assert cast(tmp_path, agents) == [{"who": "claude", "pose": "needs"}]


def test_cast_omp_keeps_its_known_model_and_skips_unknown_ones(tmp_path):
    out = cast(tmp_path, [agent("omp", "gpt-6.2-astra", "working"), agent("omp", "mystery-x1", "working")])
    assert out == [{"who": "gpt", "pose": "working"}]


def test_cast_other_generic_harnesses_and_workers_without_a_model_stay_out(tmp_path):
    out = cast(tmp_path, [agent("pi", "", "working"), agent("pi", None, "working"),
                          agent("omp", "", "working", "worker"), agent("x", "", "blocked", "worker")])
    assert out == []


# ---- who mapping ----

@pytest.mark.parametrize("harness,model,who", [
    ("claude", "claude-opus-5-5", "claude"),
    ("claude-code", "anything", "claude"),
    ("omp", "claude-fable-5-2", "claude"),
    ("omp", "gpt-6.2-astra", "gpt"),
    ("codex2", "codex-auto-review", "gpt"),
    ("agy", "gemini-4-hydrogen", "gemini"),
    ("opencode", "opencode/flint-v1.1-free", "opencode"),
    ("meta", "muse-ember-1.1", "muse"),
    ("openrouter-fanout", "glm-5.2", "glm"),
    ("openrouter-fanout", "kimi-k2.7-code", "kimi"),
    ("modelscope", "deepseek-ai/DeepSeek-V4.1-Flash", "deepseek"),
    ("modelscope", "Qwen/Qwen3.5-35B-A3B", "qwen"),
    ("x", "MiniMax-M3", "minimax"),
    ("x", "mystery", None),
    (None, None, None),
])
def test_who_mapping(harness, model, who):
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data
    assert chibi_data.character(harness, model) == who


# ---- large transcripts: bisect to `since`, tail read for the pane ----

def test_large_transcript_since_and_tail(tmp_path):
    home = make_home(tmp_path, claude=False, events=False)
    d = home / ".claude/projects/-big"
    d.mkdir(parents=True)
    sid = "c2222222-2222-4222-8222-222222222222"
    t0 = datetime(2026, 12, 10, 0, 0, 0, tzinfo=timezone.utc)
    n = 20000  # about 6 MB, one message every 5 s
    pad = "p" * 150
    with open(d / f"{sid}.jsonl", "w") as f:
        for i in range(n):
            ts = (t0 + timedelta(seconds=5 * i)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            f.write(json.dumps({"type": "assistant", "timestamp": ts, "pad": pad, "message": {
                "id": f"m{i}", "model": "claude-opus-5-5",
                "usage": {"input_tokens": 1, "cache_creation_input_tokens": 9, "cache_read_input_tokens": 90}}}) + "\n")
    k = 15000
    since = (t0 + timedelta(seconds=5 * k)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = run(tmp_path, home, "tab", "--sessions", sid, "--since", since)
    chat = out["rows"][0]
    assert chat["new_tokens"] == 10 * (n - k) and chat["cached"] == 90 * (n - k)
    assert chat["seconds"] == 5 * (n - k - 1)
    pane = run(tmp_path, home, "pane", "--session", sid, "--agent", "claude")
    assert pane["model"] == "claude-opus-5-5" and pane["context_pct"] == 0.0


def test_pane_skips_all_zero_usage_stub(tmp_path):
    home = make_home(tmp_path, events=False, claude=False, codex=False)
    d = home / ".claude/projects/-z"
    d.mkdir(parents=True)
    sid = "c3333333-3333-4333-8333-333333333333"
    def line(i, ts, n):
        return json.dumps({"type": "assistant", "timestamp": ts, "message": {
            "id": i, "model": "claude-opus-5-5",
            "usage": {"input_tokens": n, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}})
    (d / f"{sid}.jsonl").write_text(
        line("a", "2026-12-10T10:00:00Z", 100000) + "\n" + line("b", "2026-12-10T10:01:00Z", 0) + "\n")
    out = run(tmp_path, home, "pane", "--session", sid, "--agent", "claude")
    assert out["context_pct"] == 10.0


# ---- fix round 1 ----

def test_events_month_is_utc_not_callers_offset(tmp_path):
    # 2027-01-01T03:00+07:00 is 2026-12-31T20:00Z: the December file must still be read
    home = make_home(tmp_path, events=False)
    d = home / EVENTS
    d.mkdir(parents=True)
    ev = [{"event": "job_start", "ts": "2026-12-31T21:00:00.000Z", "job": "Z1", "harness": "codex",
           "model": "gpt-6", "billing": "subscription", "session": S1},
          {"event": "job_end", "ts": "2026-12-31T21:00:30.000Z", "job": "Z1", "harness": "codex",
           "model": "gpt-6", "outcome": "ok", "duration_s": 30, "session": S1}]
    (d / "2026-12.jsonl").write_text("\n".join(json.dumps(x) for x in ev) + "\n")
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", "2027-01-01T03:00:00+07:00")
    assert out["runs"] == 1


def test_tab_paid_partial(tmp_path):
    home = make_home(tmp_path)
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    assert out["paid_partial"] is True  # J5 is paid with no cost_usd
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", "2026-12-10T11:35:00Z")
    assert out["paid_partial"] is True  # J5 still in range
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", "2026-12-10T12:35:00Z")
    assert out["runs"] == 0 and out["paid_partial"] is False
    bare = tmp_path / "bare"
    bare.mkdir()
    out = run(bare, make_home(bare, events=False), "tab", "--sessions", S1, "--since", SINCE)
    assert out["paid_partial"] is None


def test_tab_paid_partial_false_when_all_costs_known(tmp_path):
    home = make_home(tmp_path, events=False)
    d = home / EVENTS
    d.mkdir(parents=True)
    ev = [{"event": "job_start", "ts": "2026-12-10T11:00:00Z", "job": "P1", "harness": "meta",
           "model": "muse-ember-1.1", "billing": "paid", "session": S1},
          {"event": "job_end", "ts": "2026-12-10T11:01:00Z", "job": "P1", "harness": "meta",
           "model": "muse-ember-1.1", "outcome": "ok", "duration_s": 60, "cost_usd": 0.2, "session": S1}]
    (d / "2026-12.jsonl").write_text("\n".join(json.dumps(x) for x in ev) + "\n")
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    assert out["paid_partial"] is False and out["paid_usd"] == pytest.approx(0.2)


def test_tab_duplicate_session_ids_count_once(tmp_path):
    home = make_home(tmp_path)
    once = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    twice = run(tmp_path, home, "tab", "--sessions", f"{S1},{S1},{S1}", "--since", SINCE)
    assert twice == once


def test_tab_unparseable_since_is_all_null(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", S1, "--since", "last tuesday")
    assert out == {"runs": None, "new_tokens": None, "cache_pct": None, "paid_usd": None,
                   "paid_partial": None, "rows": []}


def test_internal_error_names_type_and_line_on_stderr(monkeypatch, capsys):
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data
    def boom():
        raise KeyError("secret-value-123")
    monkeypatch.setattr(chibi_data, "quota", boom)
    assert chibi_data.main(["quota"]) == 0
    cap = capsys.readouterr()
    assert len(json.loads(cap.out)["accounts"]) == 5
    assert "KeyError" in cap.err and "line" in cap.err
    assert "secret-value-123" not in cap.err

def test_workers_lists_running_jobs_oldest_first(tmp_path):
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    def iso(dt): return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    lines = [
        {"event": "job_start", "ts": iso(now - timedelta(minutes=1)), "job": "B", "harness": "openrouter-fanout",
         "model": "glm-5.3", "session": "other", "prompt": "never shown"},
        {"event": "job_start", "ts": iso(now - timedelta(minutes=2)), "job": "A", "harness": "meta",
         "model": "muse-ember-1.1", "session": S1},
        {"event": "job_start", "ts": iso(now - timedelta(minutes=9)), "job": "C", "harness": "meta",
         "model": "muse-ember-1.1", "session": S1},
        {"event": "job_end", "ts": iso(now - timedelta(minutes=8)), "job": "C", "session": S1},
        {"event": "job_start", "ts": iso(now - timedelta(days=2)), "job": "D", "harness": "codex", "model": "gpt-6"},
        {"event": "job_start", "ts": "not a time", "job": "E", "harness": "codex", "model": "gpt-6"},
    ]
    d = home / EVENTS
    d.mkdir(parents=True)
    (d / f"{now:%Y-%m}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n{\"event\": \"job_st")
    out = run(tmp_path, home, "workers")
    assert [(w["harness"], w["model"]) for w in out] == [("meta", "muse-ember-1.1"), ("openrouter-fanout", "glm-5.3")]
    assert set(out[0]) == {"harness", "model", "since", "terminal", "session"}
    assert out[0]["session"] == S1 and out[0]["terminal"] is None  # an old line: no terminal field
    assert out[0]["since"] < out[1]["since"]  # same ISO format, so text order is time order


def test_workers_no_events_folder_is_empty_list(tmp_path):
    home = make_home(tmp_path, events=False)
    assert run(tmp_path, home, "workers") == []


# ---- first message times and transcript folders ----

def test_first_message_time_per_session(tmp_path):
    home = make_home(tmp_path)
    out = run(tmp_path, home, "first", "--sessions", f"{S1},{K1},nope")
    assert out["sessions"][S1] == "2026-12-10T10:00:00.000Z"
    assert out["sessions"][K1] == "2026-12-10T09:00:00.000Z"
    assert out["sessions"]["nope"] is None
    assert out["first"] == "2026-12-10T09:00:00.000Z"


def test_first_with_no_known_session_is_null(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "first", "--sessions", "")
    assert out == {"first": None, "sessions": {}}


def test_tab_finds_transcripts_of_a_second_claude_config_folder(tmp_path):
    home = make_home(tmp_path, claude=False)
    d = home / ".claude-2/projects/-proj"
    d.mkdir(parents=True)
    shutil.copy(FIX / "claude_session.jsonl", d / f"{S1}.jsonl")
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    assert rows_by_name(out)["Claude Code"]["new_tokens"] == 1706


# ---- sessions: proving which session belongs to which live agent ----

def _field22(pid):
    return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[19]


def _domain():
    return "linux:test:" + os.readlink("/proc/self/ns/pid")


def _script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body + "\n")
    path.chmod(0o755)
    return str(path)


def _wait_child(pid, tries=40):
    import time
    for _ in range(tries):
        out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
        if out:
            return int(out[0])
        time.sleep(0.05)
    raise AssertionError("no child")


def _claude_file(home, pid, sid=S1, proc_start="auto", domain="auto", folder=".claude"):
    d = home / folder / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    rec = {"pid": pid, "sessionId": sid}
    if proc_start == "auto":
        rec["procStart"] = _field22(pid)
    elif proc_start is not None:
        rec["procStart"] = proc_start
    rec["pidDomain"] = _domain() if domain == "auto" else domain
    (d / f"{pid}.json").write_text(json.dumps(rec))


def _procs_full(tmp_path, home, *pairs):
    arg = ",".join(f"{a}:{b}" for a, b in pairs)
    return run(tmp_path, home, "sessions", "--procs", arg)


def _procs(tmp_path, home, *pairs):
    """The sessions of each pair, without the `proc` field (see test_sessions_name_the_agent_process)."""
    return [{k: v for k, v in o.items() if k != "proc"} for o in _procs_full(tmp_path, home, *pairs)]


class Tree:
    """A shell, an agent below it, and a tool the agent runs in the foreground (a sleep)."""
    def __init__(self, tmp_path, agent_name="claude", extra_child=None):
        self.agent = _script(tmp_path / "a" / agent_name, "sleep 60; true")
        self.root = subprocess.Popen(["bash", "-c", f"{shlex.quote(self.agent)} & wait"])
        self.agent_pid = _wait_child(self.root.pid)
        self.tool_pid = _wait_child(self.agent_pid)

    def close(self):
        for p in (self.tool_pid, self.agent_pid, self.root.pid):
            subprocess.run(["kill", str(p)], capture_output=True)
        self.root.wait()


def test_sessions_claude_file_of_the_agent_above_a_foreground_tool(tmp_path):
    home = make_home(tmp_path)
    t = Tree(tmp_path)
    try:
        _claude_file(home, t.agent_pid, sid=S1, folder=".claude-2")
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid))
    finally:
        t.close()
    assert out == [{"pid": t.tool_pid, "sessions": [{"id": S1, "kind": "claude"}]}]


def test_sessions_stale_file_or_reused_pid_is_not_accepted(tmp_path):
    home = make_home(tmp_path)
    t = Tree(tmp_path)
    try:
        _claude_file(home, t.agent_pid, proc_start="1")  # written by an earlier process with this pid
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid))
    finally:
        t.close()
    assert out == [{"pid": t.tool_pid, "sessions": []}]


def test_sessions_file_without_start_time_needs_a_process_called_claude(tmp_path):
    home = make_home(tmp_path)
    t = Tree(tmp_path)
    other = Tree(tmp_path / "o", agent_name="node")
    try:
        _claude_file(home, t.agent_pid, proc_start=None)
        _claude_file(home, other.agent_pid, sid="c2222222-2222-4222-8222-222222222222", proc_start=None)
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid), (other.tool_pid, other.root.pid))
    finally:
        t.close()
        other.close()
    assert out[0]["sessions"] == [{"id": S1, "kind": "claude"}]
    assert out[1]["sessions"] == []


def test_sessions_other_pid_namespace_is_not_accepted(tmp_path):
    home = make_home(tmp_path)
    t = Tree(tmp_path)
    try:
        _claude_file(home, t.agent_pid, domain="linux:test:pid:[1]")
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid))
    finally:
        t.close()
    assert out[0]["sessions"] == []


def test_sessions_the_shell_is_never_asked(tmp_path):
    home = make_home(tmp_path)
    t = Tree(tmp_path)
    try:
        _claude_file(home, t.root.pid)  # a file for the shell's own pid, as a reused pid might leave
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid))
    finally:
        t.close()
    assert out[0]["sessions"] == []


def test_sessions_agent_started_without_a_shell_is_found(tmp_path):
    home = make_home(tmp_path)
    agent = subprocess.Popen([_script(tmp_path / "r" / "claude", "sleep 60; true")])
    try:
        import time
        time.sleep(0.2)
        _claude_file(home, agent.pid)
        out = _procs(tmp_path, home, (agent.pid, agent.pid))
    finally:
        agent.kill()
        agent.wait()
    assert out == [{"pid": agent.pid, "sessions": [{"id": S1, "kind": "claude"}]}]


def test_sessions_a_root_process_that_is_a_shell_is_not_an_agent(tmp_path):
    home = make_home(tmp_path)
    for name in ("bash", "-bash", "zsh", "fish"):
        sh = subprocess.Popen([_script(tmp_path / "s" / name.lstrip("-"), "sleep 60; true")])
        try:
            import time
            time.sleep(0.2)
            _claude_file(home, sh.pid)
            out = _procs(tmp_path, home, (sh.pid, sh.pid))
        finally:
            sh.kill()
            sh.wait()
        assert out[0]["sessions"] == [], name


def test_sessions_claude_p_worker_is_not_a_chat(tmp_path):
    home = make_home(tmp_path)
    worker = _script(tmp_path / "w" / "claude", "sleep 60; true")
    parent = _script(tmp_path / "p" / "claude", f"{worker} -p & wait")
    root = subprocess.Popen(["bash", "-c", f"{parent} & wait"])
    try:
        parent_pid = _wait_child(root.pid)
        worker_pid = _wait_child(parent_pid)
        _claude_file(home, parent_pid, sid=S1)
        _claude_file(home, worker_pid, sid="c3333333-3333-4333-8333-333333333333")
        out = _procs(tmp_path, home, (worker_pid, root.pid))
    finally:
        for p in (worker_pid, parent_pid, root.pid):
            subprocess.run(["kill", str(p)], capture_output=True)
        root.wait()
    assert out == [{"pid": worker_pid, "sessions": [{"id": S1, "kind": "claude"}]}]


def test_sessions_process_name_with_spaces_and_brackets(tmp_path):
    home = make_home(tmp_path)
    t = Tree(tmp_path, agent_name="a b) (c")
    try:
        _claude_file(home, t.agent_pid, proc_start="auto")
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid))
    finally:
        t.close()
    assert out[0]["sessions"] == [{"id": S1, "kind": "claude"}]


def test_parse_stat_reads_fields_after_the_last_bracket():
    import importlib.util
    spec = importlib.util.spec_from_file_location("chibi_data", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    line = "42 (a b) (c) S 7 42 42 0 -1 4194560 1 0 0 0 0 0 0 0 20 0 1 0 987654 1000 1 18446744073709551615"
    assert mod.parse_stat(line) == {"comm": "a b) (c", "ppid": 7, "start": 987654, "tpgid": -1}
    assert mod.parse_stat("garbage") is None


def _codex_db(home, rows, wal=True):
    import sqlite3
    d = home / ".codex"
    d.mkdir(exist_ok=True)
    db = sqlite3.connect(d / "logs_2.sqlite")
    if wal:
        db.execute("pragma journal_mode=wal")
    db.execute("create table logs (id integer primary key autoincrement, ts integer not null, thread_id text, process_uuid text)")
    db.executemany("insert into logs (ts, thread_id, process_uuid) values (?,?,?)", rows)
    db.commit()
    return db  # kept open, as a running Codex keeps it


T_OLD = "019c0000-0000-7000-8000-0000000000aa"
T_NEW = "019c0000-0000-7000-8000-0000000000bb"


def test_sessions_codex_rows_older_than_the_process_are_ignored(tmp_path):
    import time
    home = make_home(tmp_path)
    t = Tree(tmp_path, agent_name="codex")
    db = _codex_db(home, [(int(time.time()) - 3600, T_OLD, f"pid:{t.agent_pid}:old"), (int(time.time()), T_NEW, f"pid:{t.agent_pid}:new"),
                          (int(time.time()), "019c0000-0000-7000-8000-0000000000cc", "pid:1:other")])
    try:
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid))
    finally:
        t.close()
        db.close()
    assert out[0]["sessions"] == [{"id": T_NEW, "kind": "codex"}]


def test_sessions_codex_open_rollout_wins_and_the_database_is_not_needed(tmp_path):
    import time
    home = make_home(tmp_path)
    rollout = next((home / ".codex/sessions").glob("*/*/*/rollout-*.jsonl"))
    agent = _script(tmp_path / "c" / "codex", f'exec 3<"{rollout}"; sleep 60; true')
    root = subprocess.Popen(["bash", "-c", f"{agent} & wait"])
    db = _codex_db(home, [(int(time.time()), T_NEW, "pid:0:x")])
    try:
        agent_pid = _wait_child(root.pid)
        time.sleep(0.2)
        db.execute("update logs set process_uuid = ?", (f"pid:{agent_pid}:new",))
        db.commit()
        out = _procs(tmp_path, home, (agent_pid, root.pid))
    finally:
        subprocess.run(["kill", str(agent_pid)], capture_output=True)
        subprocess.run(["kill", str(root.pid)], capture_output=True)
        root.wait()
        db.close()
    assert out[0]["sessions"] == [{"id": K1, "kind": "codex"}]


def test_sessions_codex_database_without_wal_files_is_left_alone(tmp_path):
    import time
    home = make_home(tmp_path)
    t = Tree(tmp_path, agent_name="codex")
    db = _codex_db(home, [(int(time.time()), T_NEW, f"pid:{t.agent_pid}:new")], wal=False)
    db.close()
    before = sorted(p.name for p in (home / ".codex").iterdir())
    try:
        out = _procs(tmp_path, home, (t.tool_pid, t.root.pid))
    finally:
        t.close()
    assert out[0]["sessions"] == []  # nothing running holds it: no live Codex wrote there
    assert sorted(p.name for p in (home / ".codex").iterdir()) == before  # and no -wal or -shm was made


def test_sessions_bad_input_is_empty_not_a_crash(tmp_path):
    home = make_home(tmp_path)
    assert run(tmp_path, home, "sessions", "--procs", "abc,,-5,1:x") == []
    assert run(tmp_path, home, "sessions") == []


def test_stats_empty_fixture_is_what_the_collector_returns_for_a_tab_with_no_sessions(tmp_path):
    fixture = json.loads((FIX / "chibi-rest" / "stats-empty.json").read_text())
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", "", "--since", SINCE)
    assert fixture["data"] == out


# ---- workers by pane: the terminal a job started in (Task 8) ----

def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def ms(dt):
    return int(dt.timestamp() * 1000)


def write_jobs(home, lines):
    d = home / EVENTS
    d.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    (d / f"{now:%Y-%m}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")


def start(job, minutes_ago, terminal=None, session=None, model="muse-ember-1.1", harness="meta", **extra):
    e = {"event": "job_start", "ts": iso(datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)), "job": job,
         "harness": harness, "model": model, "billing": "paid"}
    if terminal is not None:
        e["terminal"] = terminal
    if session is not None:
        e["session"] = session
    e.update(extra)
    return e


def test_workers_report_terminal_and_session_and_nothing_else(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("A", 2, terminal="t7k", session=S1, prompt="secret brief", cwd="/secret/dir", task="do it")])
    out = run(tmp_path, home, "workers")
    assert out == [{"harness": "meta", "model": "muse-ember-1.1", "since": out[0]["since"], "terminal": "t7k", "session": S1}]
    assert "secret" not in json.dumps(out)


def test_workers_a_malformed_terminal_or_session_is_null(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("A", 2, terminal="bad id/..", session="x y"), start("B", 1, terminal=7)])
    out = run(tmp_path, home, "workers")
    assert [(w["terminal"], w["session"]) for w in out] == [(None, None), (None, None)]


def test_workers_without_a_filter_list_all_running(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("A", 3, terminal="t1"), start("B", 2, terminal="t2"), start("C", 1)])
    assert len(run(tmp_path, home, "workers")) == 3


def terms(*pairs):
    return ",".join(f"{a}:{c}" for a, c in pairs)


def test_workers_filter_matches_terminal_first_then_session_only_without_terminal(tmp_path):
    home = make_home(tmp_path, events=False)
    long_ago = ms(datetime.now(timezone.utc) - timedelta(days=1))
    write_jobs(home, [
        start("A", 5, terminal="t7k", session="s-other"),        # this tab's terminal
        start("B", 4, terminal="t9z", session=S1),               # another terminal: the session does not rescue it
        start("C", 3, session=S1),                               # no terminal: the session decides
        start("D", 2, session="s-elsewhere"),                    # no terminal, another session
        start("E", 1, terminal="t7m"),                           # terminal of this tab
    ])
    out = run(tmp_path, home, "workers", "--terminals", terms(("t7k", long_ago), ("t7m", long_ago)), "--sessions", S1)
    assert [(w["terminal"], w["session"]) for w in out] == [("t7k", "s-other"), (None, S1), ("t7m", None)]


def test_workers_terminal_that_started_after_the_job_does_not_match(tmp_path):
    """Terminal ids can come back (a wiped core): a job older than the terminal is not that terminal's."""
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    write_jobs(home, [start("OLD", 30, terminal="t3"), start("NEW", 5, terminal="t3")])
    created = ms(now - timedelta(minutes=10))
    out = run(tmp_path, home, "workers", "--terminals", terms(("t3", created)), "--sessions", "")
    assert len(out) == 1 and out[0]["terminal"] == "t3"
    assert out[0]["since"] > iso(now - timedelta(minutes=10))


def test_workers_terminal_without_a_known_start_time_never_matches(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("A", 5, terminal="t3")])
    assert run(tmp_path, home, "workers", "--terminals", "t3", "--sessions", "") == []
    assert run(tmp_path, home, "workers", "--terminals", "t3:soon", "--sessions", "") == []


def test_workers_an_empty_filter_means_nothing_not_everything(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("A", 5, terminal="t3", session=S1)])
    assert run(tmp_path, home, "workers", "--terminals", "", "--sessions", "") == []


def test_workers_cap_never_hides_the_shown_tabs_workers_behind_others(tmp_path):
    home = make_home(tmp_path, events=False)
    long_ago = ms(datetime.now(timezone.utc) - timedelta(days=1))
    jobs = [start(f"O{i}", 300 - i, terminal="t1") for i in range(150)]   # 150 older jobs of another tab
    jobs += [start("MINE", 1, terminal="t7k")]
    write_jobs(home, jobs)
    out = run(tmp_path, home, "workers", "--terminals", terms(("t7k", long_ago)), "--sessions", "")
    assert [w["terminal"] for w in out] == ["t7k"]
    assert len(run(tmp_path, home, "workers")) <= 100  # unfiltered stays bounded


def test_workers_filter_and_cap_keep_oldest_first(tmp_path):
    home = make_home(tmp_path, events=False)
    long_ago = ms(datetime.now(timezone.utc) - timedelta(days=1))
    write_jobs(home, [start("A", 1, terminal="t7k"), start("B", 9, terminal="t7k"), start("C", 4, terminal="t7k")])
    out = run(tmp_path, home, "workers", "--terminals", terms(("t7k", long_ago)), "--sessions", "")
    assert [w["since"] for w in out] == sorted(w["since"] for w in out)


def test_tab_counts_runs_matched_by_terminal(tmp_path):
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    write_jobs(home, [
        start("A", 30, terminal="t7k"),                      # terminal of this tab, no session known
        {"event": "job_end", "ts": iso(now - timedelta(minutes=29)), "job": "A", "outcome": "ok", "duration_s": 60, "cost_usd": 0.5},
        start("B", 20, terminal="t9z"),                      # another tab's terminal
        start("C", 10, session=S1),                          # old line: the session
    ])
    since = iso(now - timedelta(hours=2))
    created = ms(now - timedelta(hours=3))
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", since, "--terminals", terms(("t7k", created)))
    assert out["runs"] == 2  # A by terminal, C by session; B is not this tab's
    only_terminal = run(tmp_path, home, "tab", "--sessions", "", "--since", since, "--terminals", terms(("t7k", created)))
    assert only_terminal["runs"] == 1
    assert only_terminal["paid_usd"] == pytest.approx(0.5)


def test_tab_a_run_matched_twice_counts_once(tmp_path):
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    write_jobs(home, [start("A", 30, terminal="t7k", session=S1)])
    since = iso(now - timedelta(hours=2))
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", since, "--terminals", terms(("t7k", ms(now - timedelta(hours=3)))))
    assert out["runs"] == 1
    assert rows_by_name(out)["muse-ember-1.1"]["runs"] == 1


def test_tab_terminal_started_after_the_run_does_not_match(tmp_path):
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    write_jobs(home, [start("A", 60, terminal="t7k")])
    out = run(tmp_path, home, "tab", "--sessions", "", "--since", iso(now - timedelta(hours=3)),
              "--terminals", terms(("t7k", ms(now - timedelta(minutes=10)))))
    assert out["runs"] == 0


def test_tab_without_terminals_behaves_as_before(tmp_path):
    out = run(tmp_path, make_home(tmp_path), "tab", "--sessions", S1, "--since", SINCE, "--terminals", "")
    assert out["runs"] == 5


# ---- fix round 1: Tab Stats uses the same rule as the list ----

def test_tab_a_run_that_names_another_terminal_is_not_rescued_by_its_session(tmp_path):
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    write_jobs(home, [start("A", 30, terminal="t9z", session=S1)])
    created = ms(now - timedelta(hours=3))
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", iso(now - timedelta(hours=2)), "--terminals", terms(("t7k", created)))
    assert out["runs"] == 0


def test_tab_a_run_without_a_terminal_still_counts_by_session(tmp_path):
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    write_jobs(home, [start("A", 30, session=S1)])
    out = run(tmp_path, home, "tab", "--sessions", S1, "--since", iso(now - timedelta(hours=2)), "--terminals", terms(("t7k", ms(now - timedelta(hours=3)))))
    assert out["runs"] == 1


def test_tab_and_workers_agree_on_every_kind_of_run(tmp_path):
    """The list (workers) and Tab Stats (tab) must pick the same runs for the same terminals and sessions."""
    home = make_home(tmp_path, events=False)
    now = datetime.now(timezone.utc)
    long_ago = ms(now - timedelta(days=1))
    write_jobs(home, [
        start("A", 5, terminal="t7k", session="s-other"),
        start("B", 4, terminal="t9z", session=S1),
        start("C", 3, session=S1),
        start("D", 2, session="s-elsewhere"),
        start("E", 1, terminal="t7m"),
        start("F", 60 * 5, terminal="t7k"),   # older than the terminal below
    ])
    created = {"t7k": ms(now - timedelta(hours=2)), "t7m": long_ago}
    t = terms(*created.items())
    listed = run(tmp_path, home, "workers", "--terminals", t, "--sessions", S1)
    counted = run(tmp_path, home, "tab", "--sessions", S1, "--since", iso(now - timedelta(days=2)), "--terminals", t)
    assert counted["runs"] == len(listed) == 3


def test_tab_unsure_session_keeps_its_chat_but_not_its_runs(tmp_path):
    """A chat open in two panes: where its runs started is unclear, but its own tokens are still this tab's."""
    home = make_home(tmp_path)
    plain = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE)
    unsure = run(tmp_path, home, "tab", "--sessions", S1, "--since", SINCE, "--unsure", S1)
    assert plain["runs"] == 5 and unsure["runs"] == 0
    chat = rows_by_name(unsure)["Claude Code"]
    assert chat["new_tokens"] and chat == rows_by_name(plain)["Claude Code"]


# --------------------------------------------------------- the header's count follows the Workers list rule

def pane_workers(tmp_path, home, *extra):
    return run(tmp_path, home, "pane", "--session", S1, "--agent", "claude", *extra)["workers"]


JOBS_FOR_PANE = [
    lambda: start("A", 5, terminal="t7k", session="s-other"),   # started in this pane's terminal
    lambda: start("B", 4, terminal="t9z", session=S1),          # another terminal: the session does not rescue it
    lambda: start("C", 3, session=S1),                          # no terminal: the session decides
    lambda: start("D", 2, session="s-elsewhere"),               # no terminal, another session
    lambda: start("E", 1, terminal="t7m"),                      # terminal of another pane
    lambda: start("F", 60 * 5, terminal="t7k"),                 # older than the terminal below
]


def test_pane_counts_a_terminal_run_even_when_its_session_is_another(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [j() for j in JOBS_FOR_PANE])
    created = ms(datetime.now(timezone.utc) - timedelta(hours=2))
    assert pane_workers(tmp_path, home, "--terminals", terms(("t7k", created))) == 2  # A (terminal) and C (session, no terminal)


def test_pane_does_not_count_a_run_by_session_when_it_names_another_terminal(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("B", 4, terminal="t9z", session=S1)])
    created = ms(datetime.now(timezone.utc) - timedelta(hours=2))
    assert pane_workers(tmp_path, home, "--terminals", terms(("t7k", created))) == 0
    assert pane_workers(tmp_path, home) == 0  # no terminal given: a run that names one cannot be this pane's


def test_pane_counts_nothing_by_a_session_open_in_two_panes(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("A", 5, terminal="t7k"), start("C", 3, session=S1)])
    created = ms(datetime.now(timezone.utc) - timedelta(hours=2))
    both = pane_workers(tmp_path, home, "--terminals", terms(("t7k", created)))
    shared = pane_workers(tmp_path, home, "--terminals", terms(("t7k", created)), "--no-session-runs")
    assert both == 2 and shared == 1  # the terminal's own run still counts


def test_pane_ignores_a_run_older_than_its_terminal(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [start("OLD", 30, terminal="t3"), start("NEW", 5, terminal="t3")])
    created = ms(datetime.now(timezone.utc) - timedelta(minutes=10))
    assert pane_workers(tmp_path, home, "--terminals", terms(("t3", created))) == 1


def test_pane_count_and_workers_list_agree_on_every_kind_of_run(tmp_path):
    home = make_home(tmp_path, events=False)
    write_jobs(home, [j() for j in JOBS_FOR_PANE])
    created = ms(datetime.now(timezone.utc) - timedelta(hours=2))
    t = terms(("t7k", created))
    for shared in (False, True):
        listed = run(tmp_path, home, "workers", "--terminals", t, "--sessions", "" if shared else S1)
        assert pane_workers(tmp_path, home, "--terminals", t, *(["--no-session-runs"] if shared else [])) == len(listed)


# ------------------------------------------- running jobs are read from the end of the month's file

def load_module(home, monkeypatch, now=None):
    import importlib.util
    monkeypatch.setenv("HOME", str(home))
    spec = importlib.util.spec_from_file_location("chibi_data_t", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if now is not None:
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return now if tz else now.replace(tzinfo=None)
        mod.datetime = Clock
    return mod


def put_events(home, month, events):
    d = home / EVENTS
    d.mkdir(parents=True, exist_ok=True)
    with open(d / f"{month}.jsonl", "a") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")


def ev(kind, job, when, **extra):
    return {"event": kind, "ts": iso(when), "job": job, "harness": "meta", "model": "m", "billing": "paid", **extra}


def reference_running(mod, now):
    """What the whole-file reading gives: every event of the months in reach, joined."""
    since = mod.RUNNING_MAX_AGE
    events = mod.read_events(now - since)
    out = []
    for j in mod.join_jobs(events).values():
        ts = mod.parse_ts(j["start"].get("ts"))
        if not j["end"] and ts and now - ts < since:
            out.append((ts, j["start"]))
    return [s for _, s in sorted(out, key=lambda x: x[0])]


def big_month(home, now, finished=30000):
    """Many finished jobs over the last weeks and a few running ones in the last hours."""
    t0 = now - timedelta(days=12)
    step = (now - timedelta(hours=7) - t0) / finished
    events = []
    for i in range(finished):
        t = t0 + step * i
        events += [ev("job_start", f"f{i}", t), ev("job_end", f"f{i}", t + timedelta(seconds=30))]
    events += [ev("job_start", "run1", now - timedelta(hours=5, minutes=50)),
               ev("job_start", "run2", now - timedelta(hours=2)),
               ev("job_start", "done1", now - timedelta(hours=3)), ev("job_end", "done1", now - timedelta(hours=2, minutes=50)),
               ev("job_start", "run3", now - timedelta(minutes=1)),
               ev("job_start", "dead", now - timedelta(hours=6, minutes=1)),
               ev("job_start", "dead2", now - timedelta(hours=8))]
    put_events(home, now.strftime("%Y-%m"), events)


def test_running_jobs_match_the_whole_file_reading(tmp_path, monkeypatch):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    home = tmp_path / "home"
    big_month(home, now)
    mod = load_module(home, monkeypatch, now)
    got = mod.running_jobs()
    assert [s["job"] for s in got] == ["run1", "run2", "run3"]
    assert got == reference_running(mod, now)


def test_running_jobs_do_not_parse_the_whole_file(tmp_path, monkeypatch):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    home = tmp_path / "home"
    big_month(home, now)
    mod = load_module(home, monkeypatch, now)
    calls = []
    real = mod.json.loads
    monkeypatch.setattr(mod.json, "loads", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    assert len(mod.running_jobs()) == 3
    assert 0 < len(calls) < 3000  # 60000 lines in the file


def test_a_job_that_started_before_the_month_changed_is_still_running(tmp_path, monkeypatch):
    now = datetime(2027, 1, 1, 2, 0, tzinfo=timezone.utc)
    home = tmp_path / "home"
    big_month(home, datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc))  # December's file, running jobs up to its end
    # the December file's own running jobs, as of 31 Dec 23:59, plus ones that changed with the new year
    put_events(home, "2026-12", [ev("job_start", "dec-run", datetime(2026, 12, 31, 22, 30, tzinfo=timezone.utc)),
                                 ev("job_start", "dec-ended", datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc))])
    put_events(home, "2027-01", [ev("job_end", "dec-ended", datetime(2027, 1, 1, 0, 10, tzinfo=timezone.utc)),
                                 ev("job_start", "jan-run", datetime(2027, 1, 1, 0, 30, tzinfo=timezone.utc))])
    mod = load_module(home, monkeypatch, now)
    names = [s["job"] for s in mod.running_jobs()]
    assert "dec-run" in names and "jan-run" in names and "dec-ended" not in names
    assert mod.running_jobs() == reference_running(mod, now)


def test_running_jobs_survive_events_a_little_out_of_order_and_cut_lines(tmp_path, monkeypatch):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    home = tmp_path / "home"
    big_month(home, now, finished=4000)
    d = home / EVENTS / "2026-12.jsonl"
    with open(d, "a") as f:
        f.write(json.dumps(ev("job_start", "late-written", now - timedelta(hours=1))) + "\n")
        f.write(json.dumps(ev("job_start", "older", now - timedelta(hours=5, minutes=30))) + "\n")
        f.write('{"event": "job_start", "ts": "' + iso(now) + '", "job": "cut')  # a half written last line
    mod = load_module(home, monkeypatch, now)
    assert [s["job"] for s in mod.running_jobs()] == ["run1", "older", "run2", "late-written", "run3"]
    assert mod.running_jobs() == reference_running(mod, now)


def test_running_jobs_in_a_small_file_and_without_a_log(tmp_path, monkeypatch):
    now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
    home = tmp_path / "home"
    home.mkdir()
    mod = load_module(home, monkeypatch, now)
    assert mod.running_jobs() is None
    put_events(home, "2026-12", [ev("job_start", "a", now - timedelta(hours=1))])
    assert [s["job"] for s in mod.running_jobs()] == ["a"]


# ---------------------------------------------- the context percent follows Claude's own /context total

def put_settings(folder, data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "settings.json").write_text(data if isinstance(data, str) else json.dumps(data))


def claude_pct(tmp_path, home):
    return run(tmp_path, home, "pane", "--session", S1, "--agent", "claude")["context_pct"]


def test_context_total_is_the_auto_compact_window_of_the_accounts_own_folder(tmp_path):
    home = make_home(tmp_path)
    assert claude_pct(tmp_path, home) == 3.0                      # no setting: the model's 1M window
    put_settings(home / ".claude", {"autoCompactWindow": 600000})
    assert claude_pct(tmp_path, home) == 5.0                      # 30201 / 600000, as /context shows
    put_settings(home / ".claude", {"autoCompactWindow": 300000})
    assert claude_pct(tmp_path, home) == 10.1


def test_the_window_is_read_from_the_folder_the_session_lives_in(tmp_path):
    home = make_home(tmp_path, claude=False)
    d = home / ".claude-2/projects/-proj"
    d.mkdir(parents=True)
    shutil.copy(FIX / "claude_session.jsonl", d / f"{S1}.jsonl")
    put_settings(home / ".claude", {"autoCompactWindow": 100000})   # the other account's setting does not count
    assert claude_pct(tmp_path, home) == 3.0
    put_settings(home / ".claude-2", {"autoCompactWindow": 600000})
    assert claude_pct(tmp_path, home) == 5.0


def test_a_window_bigger_than_the_models_is_capped_and_odd_values_are_ignored(tmp_path):
    home = make_home(tmp_path)
    for value in (2_000_000, 0, -5, "x", None, True, 1.5):
        put_settings(home / ".claude", {"autoCompactWindow": value})
        assert claude_pct(tmp_path, home) == 3.0, value
    put_settings(home / ".claude", "{not json")
    assert claude_pct(tmp_path, home) == 3.0


def test_an_older_model_keeps_an_unknown_window_whatever_the_setting(tmp_path):
    home = make_home(tmp_path, claude=False)
    d = home / ".claude/projects/-proj"
    d.mkdir(parents=True)
    text = (FIX / "claude_session.jsonl").read_text().replace("claude-opus-5-5", "claude-haiku-4-5")
    (d / f"{S1}.jsonl").write_text(text)
    put_settings(home / ".claude", {"autoCompactWindow": 600000})
    assert claude_pct(tmp_path, home) is None


def test_haiku_5_5_and_the_other_5_models_have_a_1m_window(tmp_path):
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data
    for m in ("claude-haiku-5-5", "claude-sonnet-5-1", "claude-opus-5-5", "claude-fable-5-1"):
        assert chibi_data.context_window(m) == 1_000_000
        assert chibi_data.context_window(m, 600000) == 600000
        assert chibi_data.context_window(m, 5_000_000) == 1_000_000
    assert chibi_data.context_window("claude-haiku-4-5", 600000) is None


def test_the_env_block_and_the_projects_own_settings_are_read_like_claude_does(tmp_path):
    home = make_home(tmp_path, claude=False)
    proj = tmp_path / "work"
    d = home / ".claude/projects/-work"
    d.mkdir(parents=True)
    lines = [json.loads(l) for l in (FIX / "claude_session.jsonl").read_text().splitlines() if l.startswith("{") and l.endswith("}")]
    for l in lines:
        l["cwd"] = str(proj)
    (d / f"{S1}.jsonl").write_text("\n".join(json.dumps(l) for l in lines) + "\n")
    put_settings(home / ".claude", {"autoCompactWindow": 600000})
    assert claude_pct(tmp_path, home) == 5.0
    put_settings(proj / ".claude", {"autoCompactWindow": 400000})
    assert claude_pct(tmp_path, home) == 7.6
    (proj / ".claude/settings.local.json").write_text(json.dumps({"autoCompactWindow": 300000}))
    assert claude_pct(tmp_path, home) == 10.1
    put_settings(home / ".claude", {"autoCompactWindow": 600000, "env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "200000"}})
    assert claude_pct(tmp_path, home) == 15.1                     # an env value beats a plain setting, even from a lower file


# ------------------------------------------- Codex: several thread ids for one pane (a TUI can hold more than one)

def test_pane_takes_several_session_ids_and_reads_the_newest_that_has_a_transcript(tmp_path):
    home = make_home(tmp_path)
    ghost = "01a27ec8-5f6d-7ff0-a301-545067abef03"  # a thread of the process with no rollout file yet
    out = run(tmp_path, home, "pane", "--session", f"{K1},{ghost}", "--agent", "codex")
    assert out["model"] == "gpt-6.1-sol" and out["context_pct"] == 10.0
    out = run(tmp_path, home, "pane", "--session", f"{ghost},{K1}", "--agent", "codex")
    assert out["model"] == "gpt-6.1-sol"


def test_pane_counts_workers_by_every_one_of_its_session_ids(tmp_path):
    home = make_home(tmp_path, events=False)
    other = "01a27ec8-5f6d-7ff0-a301-545067abef03"
    write_jobs(home, [start("A", 5, session=S1), start("B", 4, session=other), start("C", 3, session="s-elsewhere")])
    assert run(tmp_path, home, "pane", "--session", f"{S1},{other}", "--agent", "codex")["workers"] == 2
    assert run(tmp_path, home, "pane", "--session", f"{S1},{other}", "--agent", "codex", "--no-session-runs")["workers"] == 0


def test_pane_drops_odd_ids_from_a_list(tmp_path):
    home = make_home(tmp_path)
    out = run(tmp_path, home, "pane", "--session", f"../../x,{K1},", "--agent", "codex")
    assert out["model"] == "gpt-6.1-sol"


def test_the_foreground_process_comes_from_the_shells_terminal_when_the_app_names_none(tmp_path, monkeypatch):
    """Codex 0.178 cannot be looked into, so the app reports no foreground process and the root (the shell) stands in:
    the shell's own stat says which process group the terminal runs, and that is the agent."""
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data
    stats = {100: {"comm": "bash", "ppid": 1, "start": 1, "tpgid": 200}, 300: {"comm": "bash", "ppid": 1, "start": 1, "tpgid": 300},
             400: {"comm": "claude", "ppid": 1, "start": 1, "tpgid": 400}, 500: {"comm": "bash", "ppid": 1, "start": 1, "tpgid": -1}}
    class P:
        def stat(self, pid):
            return stats.get(pid)
    f = chibi_data.effective_foreground
    assert f(P(), 100, 100) == 200      # fg unknown (the root stood in): the terminal's foreground group
    assert f(P(), 300, 300) == 300      # the shell really is in front: nothing to look for
    assert f(P(), 400, 400) == 400      # an agent started without a shell, in front of its own terminal
    assert f(P(), 500, 500) == 500      # no terminal: the stat says -1
    assert f(P(), 100, 90) == 100       # a foreground the app named is trusted
    assert f(P(), 100, None) == 100
    assert f(P(), 999, 999) == 999      # a process that is gone


def test_an_odd_window_value_is_ignored_and_never_crashes_the_collector(tmp_path):
    home = make_home(tmp_path)
    for value in ("²", "9" * 5000, "٣٠٠", "1e5", " ", "-5", "12345678901", "0"):
        put_settings(home / ".claude", {"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": value}})
        assert claude_pct(tmp_path, home) == 3.0, repr(value)[:20]
    put_settings(home / ".claude", {"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": " 600000 "}})
    assert claude_pct(tmp_path, home) == 5.0
    put_settings(home / ".claude", {"autoCompactWindow": "9" * 5000})
    assert claude_pct(tmp_path, home) == 3.0


# ------------------- two accounts whose projects folder is one (a symlink): the settings are the live session's account's

def two_accounts(tmp_path):
    home = make_home(tmp_path)
    c2 = home / ".claude-2"
    c2.mkdir()
    os.symlink(home / ".claude/projects", c2 / "projects")      # as on runnerA: account 2's transcripts live under .claude
    put_settings(home / ".claude", {"autoCompactWindow": 100000})
    put_settings(c2, {"autoCompactWindow": 600000})
    return home, c2


def register(folder, session, pid):
    (folder / "sessions").mkdir(exist_ok=True)
    (folder / "sessions" / f"{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": session, "procStart": "1"}))


def test_the_window_comes_from_the_account_the_live_session_is_registered_in(tmp_path):
    home, c2 = two_accounts(tmp_path)
    assert claude_pct(tmp_path, home) == 30.2                      # nothing registered: the transcript's path says .claude
    register(c2, S1, os.getpid())                                  # a running process holds the session in account 2
    assert claude_pct(tmp_path, home) == 5.0                       # 30201 / 600000
    (c2 / "sessions" / f"{os.getpid()}.json").unlink()
    register(home / ".claude", S1, os.getpid())
    assert claude_pct(tmp_path, home) == 30.2


def test_a_registration_of_a_process_that_is_gone_does_not_count(tmp_path):
    home, c2 = two_accounts(tmp_path)
    register(c2, S1, 4_000_000)                                    # no such process
    assert claude_pct(tmp_path, home) == 30.2


def test_the_header_can_name_the_account_folder(tmp_path):
    home, c2 = two_accounts(tmp_path)
    out = run(tmp_path, home, "pane", "--session", S1, "--agent", "claude", "--config", str(c2))
    assert out["context_pct"] == 5.0
    out = run(tmp_path, home, "pane", "--session", S1, "--agent", "claude", "--config", str(tmp_path))   # not an account folder: ignored
    assert out["context_pct"] == 30.2
    out = run(tmp_path, home, "pane", "--session", S1, "--agent", "claude", "--config", "../x/.claude-9")
    assert out["context_pct"] == 30.2


def test_sessions_name_the_agent_process_with_its_start_time(tmp_path):
    """So a published session list can be tied to the process that has it: a Codex quit and started again in the same shell
    is another process, whatever the shell's pid says."""
    home = make_home(tmp_path)
    t = Tree(tmp_path)
    try:
        _claude_file(home, t.agent_pid, sid=S1, folder=".claude")
        out = _procs_full(tmp_path, home, (t.tool_pid, t.root.pid))
        start = int(open(f"/proc/{t.agent_pid}/stat").read().rsplit(")", 1)[1].split()[19])
    finally:
        t.close()
    assert out[0]["proc"] == {"pid": t.agent_pid, "start": start}


def test_sessions_name_no_process_when_there_is_no_agent(tmp_path):
    home = make_home(tmp_path)
    out = _procs_full(tmp_path, home, (os.getpid() + 7_000_000, ""))
    assert out[0]["proc"] is None and out[0]["sessions"] == []


# ---- Claude Code's own subagents in the Workers list ----

def put_subagent(home, name, meta, model="claude-opus-5-5", age=0, session=S1, account=".claude"):
    d = home / account / "projects/-proj" / session / "subagents"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"agent-{name}.meta.json").write_text(json.dumps(meta))
    f = d / f"agent-{name}.jsonl"
    lines = [{"type": "attachment", "timestamp": "2026-12-16T15:19:49.128Z"}, {"type": "user", "timestamp": "2026-12-16T15:35:43.556Z", "message": {"role": "user", "content": "SECRET BRIEF"}}]
    if model:
        lines.append({"type": "assistant", "message": {"id": "m1", "model": model, "usage": {"input_tokens": 5, "output_tokens": 1}}})
    f.write_text("".join(json.dumps(x) + "\n" for x in lines))
    t = datetime.now().timestamp() - age
    os.utime(f, (t, t))


def test_workers_list_running_claude_subagents_of_the_asked_sessions(tmp_path):
    home = make_home(tmp_path, events=False)
    put_subagent(home, "a1", {"model": "opus", "description": "SECRET NAME"})
    put_subagent(home, "a2", {"model": "sonnet"}, model=None)                  # nothing answered yet: the name it was started with
    put_subagent(home, "a3", {"model": "opus", "finished": True})
    put_subagent(home, "a4", {"model": "opus"}, age=3600)                      # silent for an hour: it died with its session
    put_subagent(home, "a5", {"model": "opus"}, session=K1)                    # another session's
    (home / ".claude-2").mkdir()
    (home / ".claude-2/projects").symlink_to(home / ".claude/projects")          # the same files under a second account
    out = run(tmp_path, home, "workers", "--terminals", "", "--sessions", S1)
    assert [(w["harness"], w["model"], w["since"], w["terminal"], w["session"]) for w in out] == [
        ("claude", "claude-opus-5-5", "2026-12-16T15:35:43.556Z", None, S1), ("claude", "sonnet", "2026-12-16T15:35:43.556Z", None, S1)]
    assert "SECRET" not in json.dumps(out)
    assert run(tmp_path, home, "workers", "--terminals", "", "--sessions", "") == []


def test_pane_counts_running_subagents_like_the_workers_list(tmp_path):
    home = make_home(tmp_path, events=False)
    put_subagent(home, "a1", {"model": "opus"})
    assert run(tmp_path, home, "pane", "--session", S1, "--agent", "claude")["workers"] == 1
    assert run(tmp_path, home, "pane", "--session", S1, "--agent", "claude", "--no-session-runs")["workers"] is None


def test_workers_damaged_subagent_files_are_skipped(tmp_path):
    home = make_home(tmp_path, events=False)
    put_subagent(home, "a1", {"model": 5}, model=None)
    d = home / ".claude/projects/-proj" / S1 / "subagents"
    (d / "agent-b.meta.json").write_text("{")
    (d / "agent-c.meta.json").write_text("{}")  # no transcript
    (d / "agent-d.meta.json").write_text("[]")
    out = run(tmp_path, home, "workers", "--terminals", "", "--sessions", S1)
    assert [w["model"] for w in out] == [None]


def test_subagent_named_by_an_alias_takes_the_full_name_claude_recorded(tmp_path):
    home = make_home(tmp_path, events=False)
    put_subagent(home, "a1", {"model": "haiku", "launchedOnNamedModel": True, "pickedEffortModel": "claude-haiku-5-5"}, model=None)
    put_subagent(home, "a2", {"model": "haiku", "pickedEffortModel": "claude-fable-5-2"}, model=None)  # the parent's: not this one's
    out = run(tmp_path, home, "workers", "--terminals", "", "--sessions", S1)
    assert sorted(w["model"] for w in out) == ["claude-haiku-5-5", "haiku"] and {w["kind"] for w in out} == {"subagent"}


def test_workers_name_the_model_of_a_helper_and_list_its_subagents(tmp_path, monkeypatch):
    home = make_home(tmp_path, events=False)
    put_subagent(home, "a1", {"model": "opus"})
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data as c
    monkeypatch.setenv("HOME", str(home))
    asked = []
    monkeypatch.setattr(c, "sessions", lambda pairs: asked.append(pairs) or [{"sessions": [{"id": S1, "kind": "claude"}]}, {"sessions": []}])
    out = c.helper_rows("t11=44:40,t12=50:50,bad,t13=x:1")
    assert asked == [[(44, 40), (50, 50)]]
    assert [(w["kind"], w.get("helper"), w["model"], w["terminal"]) for w in out] == [("helper", "t11", "claude-opus-5-5", None), ("subagent", None, "claude-opus-5-5", "t11")]
    assert c.helper_rows("") == []


def test_quota_cache_is_younger_than_the_sidebars_shortest_wait():
    """The sidebar asks every 2 minutes at the soonest; an older cache would answer every second ask with old numbers."""
    sys.path.insert(0, str(ROOT / "collector"))
    import chibi_data as c
    assert c.QUOTA_TTL < 120 and c.FAIL_TTL < 120


def test_pane_takes_a_model_switch_before_the_next_reply(tmp_path):
    """/model writes "Set model to `Opus 5.5`" at once; the reply on the new model can be minutes away."""
    home = make_home(tmp_path, events=False, claude=False, codex=False)
    d = home / ".claude/projects/-z"
    d.mkdir(parents=True)
    sid = "c4444444-4444-4444-8444-444444444444"
    def reply(i, model):
        return {"type": "assistant", "timestamp": f"2026-12-10T10:0{i}:00Z", "message": {"id": f"m{i}", "model": model,
                "usage": {"input_tokens": 100000, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}}
    def said(i, text):
        return {"type": "user", "timestamp": f"2026-12-10T10:0{i}:30Z", "message": {"role": "user", "content": text}}
    def pane(*lines):
        (d / f"{sid}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        return run(tmp_path, home, "pane", "--session", sid, "--agent", "claude")
    first = reply(1, "claude-fable-5-2")
    switch = said(1, "<local-command-stdout>Set model to `Opus 5.5` and saved as your default for new sessions with `medium` effort</local-command-stdout>")
    out = pane(first, switch)
    assert out["model"] == "claude-opus-5-5" and out["context_pct"] == 10.0
    assert pane(first, switch, reply(2, "claude-haiku-5-5"))["model"] == "claude-haiku-5-5"   # a later reply wins
    for text, model in (("Set model to `Default (Sonnet 5.5)`", "claude-sonnet-5-5"), ("Set model to `claude-opus-5-5[1m]`", "claude-opus-5-5[1m]"),
                        ("Set model to `Haiku 5.5 (1M context)`", "claude-haiku-5-5"), ("Set model to `something new`", "claude-fable-5-2"),
                        ("Kept model as `Opus 5.5`", "claude-opus-5-5")):
        assert pane(first, said(1, f"<local-command-stdout>{text}</local-command-stdout>"))["model"] == model, text
    typed = said(1, "please Set model to `Opus 5.5`")  # the person typing it is not a switch
    assert pane(first, typed)["model"] == "claude-fable-5-2"


def test_pane_shows_the_context_left_by_a_compact_before_the_next_reply(tmp_path):
    """/compact writes a boundary that names the context it left (postTokens), then copies of the kept messages: their usage
    is zero and a /model line among them is old. The context must drop at once, not on the next reply."""
    home = make_home(tmp_path, events=False, claude=False, codex=False)
    d = home / ".claude/projects/-z"
    d.mkdir(parents=True)
    sid = "c5555555-5555-4555-8555-555555555555"
    def reply(i, model, n, copy=False):
        o = {"type": "assistant", "timestamp": f"2026-12-10T10:0{i}:00Z", "message": {"id": f"m{i}", "model": model,
             "usage": {"input_tokens": n, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}}
        return {**o, "copyOf": f"u{i}"} if copy else o
    def boundary(meta):
        return {"type": "system", "subtype": "compact_boundary", "isSidechain": False, "timestamp": "2026-12-10T10:05:00Z",
                "compactMetadata": meta}
    old_switch = {"type": "user", "copyOf": "u0", "timestamp": "2026-12-10T09:00:00Z",
                  "message": {"role": "user", "content": "<local-command-stdout>Set model to `Haiku 5.5`</local-command-stdout>"}}
    def pane(*lines):
        (d / f"{sid}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        return run(tmp_path, home, "pane", "--session", sid, "--agent", "claude")
    before = reply(1, "claude-opus-5-5", 600000)
    out = pane(before, boundary({"trigger": "manual", "preTokens": 600000, "postTokens": 90000}),
               old_switch, reply(0, "claude-haiku-5-5", 0, copy=True))
    assert out["model"] == "claude-opus-5-5" and out["context_pct"] == 9.0
    assert pane(before, boundary({"trigger": "auto"}))["context_pct"] is None  # no size given: unknown, never the old one
    after = pane(before, boundary({"postTokens": 90000}), reply(2, "claude-opus-5-5", 120000))
    assert after["context_pct"] == 12.0  # the next reply wins
    side = {**boundary({"postTokens": 1}), "isSidechain": True}
    assert pane(before, side)["context_pct"] == 60.0  # a subagent's compact is not the pane's
