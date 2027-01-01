#!/usr/bin/env python3
"""Chibi board data. Board commands print one JSON value and always exit 0.

Commands
  selftest                       Check all board commands offline. Exit 1 on failure.
  quota                          Hearts left per account (0-5 each for 5h and week).
  pane --session ID --agent NAME [--terminals T:MS] [--no-session-runs]
                                 Model, context percent, tps and running workers. The workers are counted by the same
                                 rule as `workers`: the pane's terminal first, its session only for a run that names
                                 no terminal, and by no session at all with --no-session-runs (open in two panes).
  tab --sessions ID,... --since ISO [--terminals T:MS,...] [--unsure ID,...]
                                 Worker runs and token use since a time. A run counts by the same rule as `workers`:
                                 it started from one of the terminals, or it names no terminal and its session is listed.
  sessions --procs FG[:ROOT],... Session ids of the agents in terminals whose foreground and first processes these are.
  first --sessions ID,...        Time of the first message of each session.
  cast --agents JSON             At most five characters with a pose each; "worker" is true
                                 when the character has no open agent, only runs.
  workers [--terminals T:MS,...] [--sessions ID,...]
                                 Fanout runs in progress, oldest first, with the terminal and session they started
                                 from. With a filter: only runs of those terminals (T:created_ms; a run older than its
                                 terminal is not its) and, for runs that name no terminal, of those sessions.

--agents is a JSON list the mod builds, one item per agent or worker:
  [{"harness": "codex", "model": "gpt-6", "status": "blocked",
    "quota_empty": false, "kind": "agent"}]
status comes from herdr: blocked, working, done, idle or unknown.
kind is "agent" or "worker".

Unknown values are null, never 0. The collector reads local files and runs
`fanout usage`; it makes no network calls of its own. Standard library only.
"""
import argparse
import fcntl
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

LEGACY_ACCOUNTS = [
    ("Claude", "claude", "claude"), ("Claude 2", "claude2", "claude"),
    ("Codex", "codex", "codex"), ("Codex 2", "codex2", "codex"), ("AGY", "agy", "agy"),
]
QUOTA_TTL = 100  # seconds; less than the sidebar's shortest wait (2 minutes), so each ask gets new numbers
FAIL_TTL = 60
CACHE_VERSION = 4
FANOUT_TIMEOUT = 25
GAP_LIMIT = 600  # seconds; longer gaps between messages are time away
RUNNING_MAX_AGE = timedelta(hours=6)  # a start with no end older than this is dead
MAX_CAST = 5
MAX_WORKERS = 100
URGENCY = ["needs", "empty", "working", "done", "sleep"]
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
TS_RE = re.compile(rb'"timestamp"\s*:\s*"([^"]+)"')
EVENT_TS_RE = re.compile(rb'"ts"\s*:\s*"([^"]+)"')
EVENTS_BLOCK = 256 * 1024  # bytes read at a time when looking for a time in the events file from its end
EVENTS_SLACK = timedelta(hours=1)  # events are appended in time order; lines written this much out of order are still found


def home():
    return Path(os.path.expanduser("~"))


def parse_ts(text):
    """ISO text to an aware datetime (UTC when no offset), or None."""
    try:
        dt = datetime.fromisoformat(str(text).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# ---------------------------------------------------------------- characters

def character(harness, model, agent=False):
    """Character name for a harness and model, or None when unknown.

    An OMP agent whose model is not known (the app does not report one) is Claude, as the
    cast sheet says "Claude Code, OMP". A model that is given and unknown stays unknown."""
    h = (harness or "").lower()
    m = (model or "").lower()
    if agent and h == "omp" and not m:
        return "claude"
    if "claude" in h:
        return "claude"
    if "codex" in h:
        return "gpt"
    if h in ("agy", "antigravity"):
        return "gemini"
    if h == "opencode":
        return "opencode"
    for who, keys in (
        ("claude", ("claude", "fable", "opus", "sonnet", "haiku", "mythos")),
        ("gpt", ("gpt", "codex")),
        ("gemini", ("gemini",)),
        ("opencode", ("opencode",)),
        ("deepseek", ("deepseek",)),
        ("muse", ("muse",)),
        ("glm", ("glm",)),
        ("kimi", ("kimi",)),
        ("minimax", ("minimax",)),
        ("qwen", ("qwen",)),
    ):
        if any(k in m for k in keys):
            return who
    return None


def pose_of(status, quota_empty):
    if status == "blocked":
        return "needs"
    if quota_empty:
        return "empty"
    return {"working": "working", "done": "done"}.get(status, "sleep")


def cast(agents):
    """One character per who, most urgent pose; needs first, then agents, then workers."""
    best = {}
    for i, a in enumerate(agents if isinstance(agents, list) else []):
        if not isinstance(a, dict):
            continue
        is_agent = a.get("kind") != "worker"
        who = character(a.get("harness"), a.get("model"), agent=is_agent)
        if who is None:
            continue
        pose = pose_of(a.get("status"), bool(a.get("quota_empty")))
        cur = best.setdefault(who, {"pose": pose, "agent": is_agent, "i": i})
        if URGENCY.index(pose) < URGENCY.index(cur["pose"]):
            cur["pose"] = pose
        cur["agent"] = cur["agent"] or is_agent
    def group(c):
        return 0 if c["pose"] == "needs" else (1 if c["agent"] else 2)
    ordered = sorted(best.items(), key=lambda kv: (group(kv[1]), kv[1]["i"]))
    return [{"who": w, "pose": c["pose"], "worker": not c["agent"]} for w, c in ordered[:MAX_CAST]]


# --------------------------------------------------------------------- quota

def cache_dir():
    d = home() / ".cache" / "herdr-chibi"
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
    return d


def write_private(path, text):
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def fetch_usage():
    extra = [str(home() / ".local/bin"), str(home() / ".bun/bin")]
    path = os.pathsep.join([os.environ.get("PATH", "")] + extra)
    exe = shutil.which("fanout", path=path)
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "usage", "--json"], capture_output=True, text=True,
                           timeout=FANOUT_TIMEOUT, env={**os.environ, "PATH": path})
        data = json.loads(p.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return data if isinstance(data, list) else None


def quota_sources(usage):
    entries = [u for u in usage or [] if isinstance(u, dict)]
    subs = [u for u in entries if u.get("kind") == "subscription" and isinstance(u.get("id"), str) and u["id"].strip()]
    if not any(isinstance(u.get("name"), str) for u in subs):
        by_id = {u["id"]: u for u in entries if isinstance(u.get("id"), str)}
        for name, key, agent in LEGACY_ACCOUNTS:
            yield key, name, agent, by_id.get(key, {})
        return

    for u in subs:
        # An account without a name that can be shown goes by its ID.
        for name in (u.get("name"), u["id"]):
            name = "".join(c for c in name if c.isprintable()).strip()[:24].rstrip() if isinstance(name, str) else ""
            if name:
                yield u["id"], name, u["agent"] if isinstance(u.get("agent"), str) else None, u
                break


def accounts_from(usage):
    out = []
    for key, name, agent, acct in quota_sources(usage):
        meters = acct.get("meters")
        found = {}
        for m in meters if isinstance(meters, list) else []:
            if isinstance(m, dict) and isinstance(m.get("label"), str):
                found[m["label"]] = num(m.get("leftPct"))
        # h5_limit: a 5h meter means the plan has the limit; a healthy account with
        # a week meter and no 5h meter has none (Ultra); anything else is unknown.
        if "5h" in found:
            limit = True
        elif not acct.get("problem") and "week" in found:
            limit = False
        else:
            limit = None
        out.append({"id": key, "name": name, "agent": agent, "h5": found.get("5h"), "week": found.get("week"), "h5_limit": limit})
    return out


def quota():
    known = None
    try:
        path = cache_dir() / "quota.json"
        c = json.loads(path.read_text())
        if c["v"] == CACHE_VERSION and isinstance(c["accounts"], list):
            if time.time() - c["ts"] < c["ttl"]:
                return {"accounts": c["accounts"]}
            known = [{**a, "h5": None, "week": None, "h5_limit": None} for a in c["accounts"]]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    usage = fetch_usage()
    # A failed run says nothing about which accounts exist, so the rows stay.
    accounts = known if usage is None and known else accounts_from(usage)
    try:
        write_private(cache_dir() / "quota.json", json.dumps({
            "v": CACHE_VERSION, "ts": time.time(), "ttl": QUOTA_TTL if usage is not None else FAIL_TTL, "accounts": accounts}))
    except OSError:
        pass  # no cache is slower, not wrong
    return {"accounts": accounts}


# ------------------------------------------------------------------- events

def recent_offset(fh, size, cutoff):
    """Byte offset to read an events file from, so that every job line at or after `cutoff` is read.

    Looks from the end of the file, one block at a time, for a job line more than EVENTS_SLACK older than `cutoff`
    and answers where that block starts (the line after a partial one). A file with no such line is read whole."""
    limit = cutoff - EVENTS_SLACK
    end = size
    while end > 0:
        start = max(0, end - EVENTS_BLOCK)
        fh.seek(start)
        lines = fh.read(end - start).split(b"\n")
        for line in (lines[1:] if start else lines):  # the first piece may be a line cut by the block's start
            if b'"job_' not in line:
                continue
            m = EVENT_TS_RE.search(line)
            ts = parse_ts(m.group(1).decode("ascii", "replace")) if m else None
            if ts is not None and ts < limit:
                return start
        end = start
    return 0


def read_events(since=None, recent=False):
    """Job events of the months from `since` on. None when the folder is missing.

    recent: with `since`, read each file from the end only as far back as `since` (with a safety margin) instead of
    from the start. The same job events at or after `since` come back; older ones may be missing."""
    d = home() / ".local/share/agent-ops/fanout/events"
    if not d.is_dir():
        return None
    first = since.astimezone(timezone.utc).strftime("%Y-%m") if since else ""  # files are named by UTC month
    events = []
    for f in sorted(d.glob("????-??.jsonl")):
        if f.stem < first:
            continue
        try:
            with open(f, "rb") as fh:
                if recent and since is not None:
                    at = recent_offset(fh, os.fstat(fh.fileno()).st_size, since)
                    fh.seek(max(0, at - 1))
                    if at:
                        fh.readline()  # the rest of a line the offset fell into (or the line break just before it)
                for line in fh:
                    if b'"job_' not in line:
                        continue
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue  # cut-off line
                    if isinstance(e, dict) and e.get("event") in ("job_start", "job_end"):
                        events.append(e)
        except OSError:
            continue
    return events


def join_jobs(events):
    """job id -> {"start": event, "end": event or None}; jobs without a start are dropped."""
    jobs = {}
    for e in events:
        j = jobs.setdefault(e.get("job"), {"start": None, "end": None})
        j["start" if e["event"] == "job_start" else "end"] = e
    return {k: v for k, v in jobs.items() if v["start"]}


def running_jobs(since=RUNNING_MAX_AGE):
    """Start events of jobs with no end that began within `since`, oldest first; None without a log.

    A job's end comes after its start, so only events from `now - since` on matter, and each file is read from its end
    back to there: a long month does not cost a long read. A job that began in the month before still counts."""
    now = datetime.now(timezone.utc)
    events = read_events(now - since, recent=True)
    if events is None:
        return None
    out = []
    for j in join_jobs(events).values():
        ts = parse_ts(j["start"].get("ts"))
        if not j["end"] and ts and now - ts < since:
            out.append((ts, j["start"]))
    return [s for _, s in sorted(out, key=lambda x: x[0])]


def clean_id(v):
    """A terminal or session id as fanout writes it, or None."""
    return v if isinstance(v, str) and ID_RE.match(v) else None


def parse_terminals(text):
    """'t7k:1797414171000,t7m:1797414171001' -> {address: created_ms}. An entry without a usable start time is dropped:
    ids can come back, so a terminal of unknown age must not claim a run."""
    out = {}
    for item in (text or "").split(","):
        addr, _, created = item.strip().partition(":")
        if clean_id(addr) and re.fullmatch(r"\d{1,16}", created):
            out[addr] = int(created)
    return out


def started_ms(start):
    ts = parse_ts(start.get("ts"))
    return ts.timestamp() * 1000 if ts else None


def from_terminal(start, terminals):
    """True when a job started in one of `terminals` ({address: created_ms}) after that terminal was made."""
    created = terminals.get(clean_id(start.get("terminal")))
    at = started_ms(start)
    return created is not None and at is not None and at >= created


def belongs(start, terminals, sessions):
    """A run belongs to a pane's terminal first; its session counts only when the run names no terminal."""
    if clean_id(start.get("terminal")) is not None:
        return from_terminal(start, terminals)
    return clean_id(start.get("session")) in sessions


def session_ids(text):
    """The valid ids of a comma-separated list, in order (a Codex pane can have more than one thread)."""
    return [x for x in dict.fromkeys(i.strip() for i in (text or "").split(",")) if ID_RE.match(x)]


SUBAGENT_QUIET = 30 * 60  # a subagent that wrote nothing for so long ended with its session, without being marked finished


def running_subagents(sessions):
    """Claude Code's own subagents at work in these sessions, oldest first, as rows of the Workers list. Claude keeps each in
    <session>/subagents/agent-<id>.jsonl with a .meta.json that says `finished` at the end. No brief or name is returned."""
    found, seen = [], set()
    for sid in sessions or ():
        for meta in home().glob(f".claude*/projects/*/{sid}/subagents/**/agent-*.meta.json"):
            log = meta.with_name(meta.name[:-len(".meta.json")] + ".jsonl")
            try:
                real = log.resolve()
                if real in seen or time.time() - log.stat().st_mtime > SUBAGENT_QUIET:
                    continue
                seen.add(real)
                info = json.loads(meta.read_text("utf-8"))
                if not isinstance(info, dict) or info.get("finished"):
                    continue
            except (OSError, ValueError):
                continue
            since = next((o.get("timestamp") for o in itertools.islice(read_lines(log), 200) if o.get("type") == "user"), None)
            model = info.get("model") if isinstance(info.get("model"), str) else None
            picked = info.get("pickedEffortModel")  # "haiku" -> "claude-haiku-5-5", when that name was asked for (else it is the parent's)
            if model and info.get("launchedOnNamedModel") and isinstance(picked, str) and f"-{model}-" in picked:
                model = picked
            for o in read_lines(log, tail=1 << 18):
                u = claude_usage(o)
                model = u[1] if u else model
            found.append({"kind": "subagent", "harness": "claude", "model": model, "since": since if parse_ts(since) else None, "terminal": None, "session": sid})
    return sorted(found, key=lambda w: (w["since"] or "~", w["model"] or ""))


def helper_rows(text):
    """The model of each helper agent (an agent in a terminal without a pane), and its own subagents. `text`: ADDRESS=FG:ROOT, ..."""
    asked = []
    for item in (text or "").split(","):
        m = re.fullmatch(r"\s*(\w{1,64})=([1-9]\d{0,9}):([1-9]\d{0,9})\s*", item)
        if m:
            asked.append((m[1], (int(m[2]), int(m[3]))))
    out = []
    for (address, _), got in zip(asked, sessions([p for _, p in asked[:16]]) if asked else []):
        for s in got["sessions"][-1:]:
            kind, path = find_transcript(s["id"], s["kind"] == "codex")
            model = latest_turn(kind, path)[0] if path else None
            out.append({"kind": "helper", "helper": address, "harness": s["kind"], "model": model, "since": None, "terminal": None, "session": None})
            out += [{**w, "terminal": address} for w in running_subagents([s["id"]])]
    return out


def pane_workers(session, terminals, shared):
    """Runs in progress that belong to one pane, by the rule of the Workers list (`belongs`): its terminal first, its
    session(s) only for a run that names no terminal, and never by a session that is open in two panes (`shared`)."""
    jobs = running_jobs()
    ids = set() if shared else set(session_ids(session))
    own = len(running_subagents(ids))
    if jobs is None:
        return own or None
    return own + sum(1 for s in jobs if belongs(s, terminals or {}, ids))


# -------------------------------------------------------------- transcripts

def context_window(model, limit=None):
    """The total Claude's own /context shows, or None when unknown. Claude 5.x: 1M (API model overview). The person's
    auto-compact window (`limit`) lowers it: /context counts against the smaller of the two (checked with Haiku, Sonnet and
    Opus; a larger setting has no effect)."""
    m = (model or "").lower()
    if re.match(r"claude-(opus|sonnet|fable|mythos|haiku)-[5-9]", m):
        return min(1_000_000, limit) if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else 1_000_000
    return None


def window_setting(config_dir, cwd=None):
    """The auto-compact window (tokens) a Claude session is set to, or None: `autoCompactWindow` or the env value
    CLAUDE_CODE_AUTO_COMPACT_WINDOW of the settings files, the project's local file first, then the project's, then the
    account's own folder (~/.claude, ~/.claude-2, ...). An env value in any of them wins over a plain setting."""
    files = []
    if cwd and isinstance(cwd, str) and os.path.isabs(cwd):
        files += [Path(cwd) / ".claude/settings.local.json", Path(cwd) / ".claude/settings.json"]
    files.append(Path(config_dir) / "settings.json")
    docs = []
    for f in files:
        try:
            d = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(d, dict):
            docs.append(d)
    envs = [d["env"].get("CLAUDE_CODE_AUTO_COMPACT_WINDOW") for d in docs if isinstance(d.get("env"), dict)]
    for v in envs + [d.get("autoCompactWindow") for d in docs]:  # checked: an env value beats a plain one, whatever the file
        if isinstance(v, str) and re.fullmatch(r"[0-9]{1,9}", v.strip()):  # ASCII digits only: "\u00b2" and a 5000 digit text must not raise
            v = int(v)
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            return v
    return None


def account_dir(text):
    """`text` as one of the accounts' folders (~/.claude, ~/.claude-2, ...) directly under the home, else None."""
    try:
        d = Path(text)
    except (TypeError, ValueError):
        return None
    return d if d.is_absolute() and d.parent == home() and d.name.startswith(".claude") and d.is_dir() else None


def registered_account(session):
    """The account folder in which a running process has registered this session (sessions/<pid>.json), or None. The
    transcript's own path cannot say: ~/.claude-2/projects may be a link to ~/.claude/projects."""
    for sessions in sorted(home().glob(".claude*/sessions")):
        for f in sessions.glob("*.json"):
            try:
                rec = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            pid = rec.get("pid") if isinstance(rec, dict) else None
            if isinstance(rec, dict) and rec.get("sessionId") == session and isinstance(pid, int) and not isinstance(pid, bool) \
                    and pid > 0 and os.path.exists(f"/proc/{pid}"):
                return sessions.parent
    return None


def find_transcript(session, prefer_codex=False):
    """(kind, path) for a session id, or (None, None)."""
    if not ID_RE.match(session or ""):
        return None, None
    def claude():
        for p in sorted(home().glob(f".claude*/projects/*/{session}.jsonl")):  # .claude, .claude-2, ...
            return "claude", p
    def codex():
        for d in (".codex/sessions", ".codex-2/sessions"):
            for p in (home() / d).glob(f"*/*/*/rollout-*-{session}.jsonl"):
                return "codex", p
    for fn in ((codex, claude) if prefer_codex else (claude, codex)):
        found = fn()
        if found:
            return found
    return None, None


def _probe_ts(f, pos):
    """Timestamp text of the first line starting after byte `pos`, or None."""
    f.seek(pos)
    f.readline()
    for _ in range(40):
        line = f.readline()
        if not line:
            return None
        m = TS_RE.search(line)
        if m:
            return m.group(1).decode("ascii", "replace")
    return None


def start_offset(f, size, since):
    """Byte offset to start reading so no line at or after `since` is missed."""
    key = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    lo, hi = 0, size
    while hi - lo > 65536:
        mid = (lo + hi) // 2
        ts = _probe_ts(f, mid)
        if ts is not None and ts[:19] < key:
            lo = mid
        else:
            hi = mid
    return max(0, lo - 262144)


def read_lines(path, since=None, tail=None):
    """Parsed JSON lines in file order. Cut-off or damaged lines are skipped.

    since: begin near that time (callers still filter by timestamp).
    tail: read only roughly the last `tail` bytes."""
    try:
        with open(path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            pos = 0
            if since is not None:
                pos = start_offset(f, size, since)
            elif tail is not None:
                pos = max(0, size - tail)
            f.seek(pos)
            if pos:
                f.readline()
            for line in f:
                if b"{" not in line:
                    continue
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    yield o
    except OSError:
        return


def seconds_active(stamps):
    stamps = sorted(stamps)
    return round(sum(b - a for a, b in zip(stamps, stamps[1:]) if b - a < GAP_LIMIT))


def claude_usage(o):
    """(id, model, new, cached, total_input) of an assistant line, or None."""
    m = o.get("message")
    if o.get("type") != "assistant" or not isinstance(m, dict):
        return None
    u = m.get("usage")
    if not isinstance(u, dict) or not m.get("id") or m.get("model") in (None, "<synthetic>"):
        return None
    new = (num(u.get("input_tokens")) or 0) + (num(u.get("cache_creation_input_tokens")) or 0)
    cached = num(u.get("cache_read_input_tokens")) or 0
    if new + cached == 0:
        return None  # error stubs carry an all-zero usage; not a real turn
    return m["id"], m["model"], new, cached, new + cached


def session_window(kind, path, since):
    """Tokens and active seconds of one transcript from `since` on, or None if empty."""
    new = cached = 0
    seen = set()
    stamps = []
    first_total = first_last = last_total = None
    for o in read_lines(path, since):
        ts = parse_ts(o.get("timestamp"))
        if ts is None or (since and ts < since):
            continue
        stamps.append(ts.timestamp())
        if kind == "claude":
            u = claude_usage(o)
            if u and u[0] not in seen:
                seen.add(u[0])
                new += u[2]
                cached += u[3]
        else:
            tk = codex_tokens(o)
            if tk:
                last_total = tk["total"]
                if first_total is None:
                    first_total, first_last = tk["total"], tk["last"]
    if not stamps:
        return None
    if kind == "codex":
        if last_total is None:
            new = cached = None
        else:
            # the first count's own turn belongs to the window; earlier totals do not
            base = (first_total[0] - first_last[0], first_total[1] - first_last[1])
            new = (last_total[0] - last_total[1]) - (base[0] - base[1])
            cached = last_total[1] - base[1]
    elif not seen:
        new = cached = None
    return {"new": new, "cached": cached, "seconds": seconds_active(stamps)}


def codex_tokens(o):
    p = o.get("payload")
    if o.get("type") != "event_msg" or not isinstance(p, dict) or p.get("type") != "token_count":
        return None
    info = p.get("info")
    if not isinstance(info, dict):
        return None
    try:
        # input_tokens includes cached_input_tokens for Codex
        tot, last = info["total_token_usage"], info["last_token_usage"]
        return {"total": (tot["input_tokens"], tot["cached_input_tokens"]),
                "last": (last["input_tokens"], last["cached_input_tokens"]),
                "window": num(info.get("model_context_window"))}
    except (KeyError, TypeError):
        return None


SWITCH = re.compile(r"<local-command-stdout>(?:Set|Kept) model (?:to|as) `([^`]+)`")


def switched_model(o):
    """The model a /model command switched to, as an id ("Opus 5.5" -> "claude-opus-5-5"), from its output line; else None."""
    m = o.get("message") if o.get("type") == "user" else None
    text = m.get("content") if isinstance(m, dict) else None
    hit = SWITCH.search(text) if isinstance(text, str) and text.startswith("<local-command-stdout>") else None
    if not hit:
        return None
    name = re.sub(r"^Default \((.*)\)$", r"\1", hit[1].strip())
    if re.fullmatch(r"claude-[a-z0-9.\[\]-]+", name):
        return name
    words = re.sub(r"\s*\(1M context\)$", "", name).lower().split()
    if len(words) != 2 or words[0] not in ("opus", "sonnet", "haiku", "fable", "mythos") or not re.fullmatch(r"\d+(\.\d+)*", words[1]):
        return None
    return f"claude-{words[0]}-{words[1].replace('.', '-')}"


def latest_turn(kind, path, config=None):
    """(model, context_pct, cwd) of the latest turn in a transcript (a later /model switch names the model). `config`: the account folder of a Claude session when known
    (else the folder the transcript path is under)."""
    model = pct = None
    for tail in (1 << 20, 16 << 20, None):
        model = pct = None
        total = cwd = None
        for o in read_lines(path, tail=tail):
            if kind == "claude":
                if isinstance(o.get("cwd"), str):
                    cwd = o["cwd"]
                if o.get("isSidechain") or "copyOf" in o:
                    continue  # a subagent's line, or a copy /compact made of an older message (its usage is zero, a /model in it old)
                if o.get("subtype") == "compact_boundary" and o.get("type") == "system":
                    meta = o.get("compactMetadata")
                    total = num(meta.get("postTokens")) if isinstance(meta, dict) else None  # what the compact left; unknown, never the old size
                    continue
                u = claude_usage(o)
                if u:
                    model, total = u[1], u[4]
                elif picked := switched_model(o):
                    model = picked  # /model: shown at once, the context stays the last reply's
            else:
                if o.get("type") == "turn_context" and isinstance(o.get("payload"), dict):
                    cwd = o["payload"].get("cwd") or cwd
                    model = o["payload"].get("model") or model
                tk = codex_tokens(o)
                if tk:
                    pct = tk["last"][0] / tk["window"] * 100 if tk["window"] else None
        if kind == "claude" and model is not None:
            # without a better answer the account is the folder the transcript path is under: <folder>/projects/<project>/<id>.jsonl
            window = context_window(model, window_setting(config or Path(path).parents[2], cwd))
            pct = total / window * 100 if window else None
        if model is not None or tail is None:
            break
    return model, (round(pct, 1) if pct is not None else None), cwd


def branch_of(cwd):
    """The Git branch checked out in a folder (or the short commit), read from Git's own files: no process is started."""
    if not isinstance(cwd, str) or not cwd.startswith("/"):
        return None
    try:
        for d in (Path(cwd), *Path(cwd).parents):
            git = d / ".git"
            if git.is_file():  # a worktree or submodule: the file names the real folder
                git = d / git.read_text("utf-8", "replace").partition("gitdir:")[2].strip()
            elif not git.is_dir():
                continue
            head = (git / "HEAD").read_text("utf-8", "replace").strip()
            if re.fullmatch(r"[0-9a-f]{40,64}", head):
                return head[:7]
            name = head.removeprefix("ref: refs/heads/")
            return name if name != head and name != ".invalid" and name.isprintable() and len(name) <= 250 else None
    except (OSError, ValueError):
        pass
    return None


def measured_tps(session):
    """Output tokens per second of a Claude session, as a Claude Code plugin measured it while it streamed (the statusbar HUD,
    or our chibi-tps) and keeps in its store as `tps:<session>`. The transcript has no such times. None when nothing did."""
    key, best = f"tps:{session}", (0, None)
    for f in home().glob(".claude*/plugins/store/*.json"):
        try:
            text = f.read_text("utf-8")
            t = json.loads(text).get(key) if key in text else None
            tokens, ms = num(t.get("outputTokens")), num(t.get("elapsedMs"))
        except (OSError, ValueError, AttributeError):
            continue
        if tokens and ms and tokens > 0 and ms > best[0]:
            best = (ms, round(tokens * 1000 / ms, 1))
    return best[1]


# ----------------------------------------------------------------- commands

def pane(session, agent, terminals=None, shared=False, config=None):
    """Model, context and running workers of one agent pane. `session`: one id, or a list (a Codex pane can have more than
    one thread; the transcript of the newest, last in the list, that has one is read). `terminals`: {address: created_ms}
    of the pane's terminal; `shared`: count no run by the session (it is open in two panes); the transcript is still read."""
    ids = session_ids(session)
    kind = path = None
    for sid in reversed(ids):
        kind, path = find_transcript(sid, "codex" in (agent or "").lower())
        if path:
            break
    model = pct = cwd = None
    if path:
        account = None
        if kind == "claude":
            account = account_dir(config) if config else None
            account = account or registered_account(sid)
        model, pct, cwd = latest_turn(kind, path, account)
    return {"model": model, "context_pct": pct, "tps": measured_tps(sid) if kind == "claude" else None,
            "branch": branch_of(cwd), "workers": pane_workers(session, terminals, shared) if (ids or terminals) else None}


def workers(terminals=None, sessions=None):
    """Fanout runs in progress: harness, model, start time and where they started (terminal, session); never the brief.
    With `terminals` or `sessions` given (even empty), only the runs that belong to them, before the cap applies."""
    jobs = running_jobs() or []
    if terminals is not None or sessions is not None:
        jobs = [s for s in jobs if belongs(s, terminals or {}, sessions or set())]
    runs = [{"harness": s.get("harness"), "model": s.get("model"), "since": s.get("ts"),
             "terminal": clean_id(s.get("terminal")), "session": clean_id(s.get("session"))}
            for s in jobs]
    return (runs + running_subagents(sessions))[:MAX_WORKERS]


def add(a, b):
    return b if a is None else (a if b is None else a + b)


def cost_of(job):
    """'Plan', a USD number, or None for one worker run."""
    if job["start"].get("billing") == "subscription":
        return "Plan"
    return num((job["end"] or {}).get("cost_usd"))


def tab(sessions, since, terminals=None, unsure=()):
    rows = {}  # (who, name) -> row
    def row(who, name, chat=False):
        return rows.setdefault((who, name), {
            "who": who, "name": name, "runs": None if chat else 0, "failed": None if chat else 0,
            "seconds": None, "new_tokens": None, "cached": None, "cost": None, "_chat": chat})
    seen_any = False
    for sid in sessions:
        kind, path = find_transcript(sid)
        w = session_window(kind, path, since) if path else None
        if not w:
            continue
        seen_any = True
        if kind == "claude":
            r = row("claude", "Claude Code", True)
        else:
            r = row("gpt", "Codex", True)
        r["seconds"] = add(r["seconds"], w["seconds"])
        r["new_tokens"] = add(r["new_tokens"], w["new"])
        r["cached"] = add(r["cached"], w["cached"])
        r["cost"] = "Plan"
    events = read_events(since)
    runs = None
    paid = None
    partial = None
    if events is not None:
        runs = 0
        partial = False
        wanted = set(sessions) - set(unsure)  # an unsure session keeps its chat tokens, but places no runs
        terminals = terminals or {}
        for j in join_jobs(events).values():
            s, e = j["start"], j["end"] or {}
            ts = parse_ts(s.get("ts"))
            # One job is one run, looked at once. The same rule as the Workers list: a run that names a terminal belongs
            # to that terminal only; its session counts only for a run that names none.
            if ts is None or (since and ts < since) or not belongs(s, terminals, wanted):
                continue
            runs += 1
            seen_any = True
            r = row(character(s.get("harness"), s.get("model")), s.get("model") or "Unknown")
            r["runs"] += 1
            r["failed"] += 1 if e and e.get("outcome") != "ok" else 0
            r["seconds"] = add(r["seconds"], num(e.get("duration_s")))
            r["new_tokens"] = add(r["new_tokens"], num(e.get("tokens_in")))
            r["cached"] = add(r["cached"], num(e.get("tokens_cached")))
            c = cost_of(j)
            if s.get("billing") == "paid":
                r["_paid"] = True
                if c is not None:
                    r["_usd"] = add(r.get("_usd"), c)
                    paid = add(paid, c)
                else:
                    partial = True
            elif c == "Plan":
                r["_plan"] = True
            elif c is not None:
                r["_usd"] = add(r.get("_usd"), c)
        if paid is None and seen_any and not any(r.get("_paid") for r in rows.values()):
            paid = 0.0  # no paid run at all: a known zero
    out = []
    for r in rows.values():
        if not r["_chat"]:
            if r.get("_paid") or not r.get("_plan"):
                r["cost"] = r.get("_usd")
            else:
                r["cost"] = "Plan"
            r["seconds"] = round(r["seconds"]) if r["seconds"] is not None else None
        out.append(r)
    out.sort(key=lambda r: (not r["_chat"], -(r["runs"] or 0), r["name"]))
    new = cached = None
    for r in out:
        new, cached = add(new, r["new_tokens"]), add(cached, r["cached"])
        for k in [k for k in r if k.startswith("_")]:
            del r[k]
    pct = None
    if new is not None and cached is not None and new + cached > 0:
        pct = round(cached / (new + cached) * 100)
    return {"runs": runs, "new_tokens": new, "cache_pct": pct,
            "paid_usd": round(paid, 6) if paid is not None else None, "paid_partial": partial,
            "rows": out}


# ------------------------------------------------------------------ sessions
# Which session belongs to which live agent. Nothing is guessed from transcripts: a session file is accepted
# only for a live process started when the file says (pids get reused and Claude leaves old files behind).

CHAIN_LIMIT = 8  # processes looked at for one agent
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "mksh", "ash", "tcsh", "csh", "nu", "nushell", "pwsh", "xonsh", "elvish", "login"}
ROLLOUT_RE = re.compile(r"rollout-[0-9T:-]*?-([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$")


def parse_stat(text):
    """{comm, ppid, start, tpgid} from /proc/<pid>/stat (tpgid: the process group in front of the process's terminal, -1 for
    none). The name may hold spaces and brackets: fields follow the last ")"."""
    try:
        close = text.rindex(")")
        name = text[text.index("(") + 1:close]
        rest = text[close + 2:].split()
        return {"comm": name, "ppid": int(rest[1]), "start": int(rest[19]), "tpgid": int(rest[5])}
    except (ValueError, IndexError):
        return None


class Procs:
    """One look at /proc per run: each process is read once, however many agents ask."""

    def __init__(self):
        self._stat = {}
        self._argv = {}
        try:
            self.ns = os.readlink("/proc/self/ns/pid")
        except OSError:
            self.ns = None
        self.clk = os.sysconf("SC_CLK_TCK") or 100
        self.boot = None
        try:
            with open("/proc/stat") as f:
                for line in f:
                    if line.startswith("btime "):
                        self.boot = int(line.split()[1])
        except (OSError, ValueError):
            pass

    def stat(self, pid):
        if pid not in self._stat:
            try:
                with open(f"/proc/{pid}/stat") as f:
                    self._stat[pid] = parse_stat(f.read())
            except OSError:
                self._stat[pid] = None
        return self._stat[pid]

    def argv(self, pid):
        if pid not in self._argv:
            try:
                with open(f"/proc/{pid}/cmdline", "rb") as f:
                    self._argv[pid] = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
            except OSError:
                self._argv[pid] = []
        return self._argv[pid]

    def started_at(self, pid):
        """Epoch seconds when the process started, or None."""
        st = self.stat(pid)
        return self.boot + st["start"] / self.clk if st and self.boot is not None else None

    def is_shell(self, pid):
        # By the process name only: a script run by bash has the script's name, and bash's own argv[0] says nothing then.
        return (self.stat(pid) or {}).get("comm", "").lstrip("-") in SHELLS

    def chain(self, fg, root):
        """The agent's processes: the foreground one and its parents, up to the terminal's root process.
        The root is left out when it is a shell (a shell is not the agent); an agent started without a shell is the root."""
        out, pid = [], fg
        while isinstance(pid, int) and pid > 1 and pid not in out and len(out) < CHAIN_LIMIT:
            st = self.stat(pid)
            if st is None:
                break
            if pid == root:
                if not self.is_shell(pid):
                    out.append(pid)
                break
            if root is None and self.is_shell(pid):
                break
            out.append(pid)
            pid = st["ppid"]
        return out


def claude_dirs():
    return sorted(home().glob(".claude*/sessions"))


def claude_session(procs, dirs, pid):
    """The session id Claude Code recorded for this very process, or None."""
    st = procs.stat(pid)
    if st is None:
        return None
    argv = procs.argv(pid)
    if any(a in ("-p", "--print") for a in argv[1:]):
        return None  # a `claude -p` worker the agent started is not a chat; fanout counts those
    for d in dirs:
        try:
            with open(d / f"{pid}.json", "rb") as fh:
                rec = json.loads(fh.read(65536))
        except (OSError, ValueError):
            continue
        sid = rec.get("sessionId") if isinstance(rec, dict) else None
        if not isinstance(rec, dict) or rec.get("pid") != pid or not isinstance(sid, str) or not ID_RE.match(sid):
            continue
        ns = re.search(r"pid:\[(\d+)\]$", str(rec.get("pidDomain") or ""))
        if ns and procs.ns and f"pid:[{ns.group(1)}]" != procs.ns:
            continue
        start = rec.get("procStart")
        if start is not None:
            if str(start) == str(st["start"]):
                return sid
        elif st["comm"].lstrip("-").lower().startswith("claude"):
            return sid
    return None


def open_rollouts(pid):
    """Codex thread ids of the rollout files a process holds open."""
    found = []
    try:
        names = os.listdir(f"/proc/{pid}/fd")
    except OSError:
        return found
    for n in names:
        try:
            m = ROLLOUT_RE.search(os.readlink(f"/proc/{pid}/fd/{n}"))
        except OSError:
            continue
        if m and m.group(1) not in found:
            found.append(m.group(1))
    return found


def codex_threads(procs, pids):
    """{pid: [thread ids]} from the Codex log databases, for the given processes, each database asked once.
    Only rows written after the process started count. A database is opened read-only and only when its -wal and -shm
    files already exist (a running Codex keeps them): opening a WAL database read-only otherwise creates them."""
    import sqlite3
    if not pids:
        return {}
    found = {p: {} for p in pids}
    for f in sorted(home().glob(".codex*/logs_*.sqlite")):
        if not (f.with_name(f.name + "-wal").exists() and f.with_name(f.name + "-shm").exists()):
            continue
        try:
            db = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=2)
            try:
                marks = " or ".join("process_uuid like ?" for _ in pids)
                rows = db.execute(
                    f"select thread_id, process_uuid, max(ts) from logs where thread_id is not null and ({marks}) "
                    "group by thread_id, process_uuid", [f"pid:{p}:%" for p in pids]).fetchall()
            finally:
                db.close()
        except sqlite3.Error:
            continue
        for tid, uuid, ts in rows:
            m = re.match(r"pid:(\d+):", str(uuid))
            pid = int(m.group(1)) if m else None
            start = procs.started_at(pid) if pid in found else None
            if start is None or not isinstance(tid, str) or not ID_RE.match(tid) or (ts or 0) < start - 2:
                continue  # a row from an older process that had this pid
            found[pid][tid] = max(ts, found[pid].get(tid, 0))
    return {p: [t for t, _ in sorted(v.items(), key=lambda kv: kv[1])][-20:] for p, v in found.items()}


def looks_like_codex(procs, pid):
    argv = procs.argv(pid)
    return "codex" in (procs.stat(pid) or {}).get("comm", "").lower() or any("codex" in os.path.basename(a).lower() for a in argv[:2])


def effective_foreground(procs, fg, root):
    """The pid to start from. When the app names no foreground process (Codex 0.178 cannot be looked into) the root, the
    shell, stands in for it: the shell's own stat then says which process group runs in front of its terminal."""
    if root is not None and fg == root:
        tp = (procs.stat(root) or {}).get("tpgid")
        if isinstance(tp, int) and tp > 1 and tp != root:
            return tp
    return fg


def sessions(pairs):
    """pairs: [(foreground pid, root pid or None)]. One answer per pair: its sessions, [] when none can be proved."""
    procs = Procs()
    dirs = claude_dirs()
    chains = [procs.chain(effective_foreground(procs, fg, root), root) for fg, root in pairs]
    rollouts = {}
    need_db = set()
    for chain in chains:
        for pid in chain:
            if pid not in rollouts:
                rollouts[pid] = open_rollouts(pid)
        if chain and not any(rollouts[p] for p in chain):
            need_db.update(p for p in chain if looks_like_codex(procs, p))
    threads = codex_threads(procs, sorted(need_db))
    out = []
    for (fg, _root), chain in zip(pairs, chains):
        found = []
        for pid in reversed(chain):  # the outermost first: the chat, not a tool that is also Claude Code
            sid = claude_session(procs, dirs, pid)
            if sid:
                found.append({"id": sid, "kind": "claude"})
                break
        opened = [t for pid in chain for t in rollouts[pid]]
        for t in opened or [t for pid in chain for t in threads.get(pid, [])]:
            found.append({"id": t, "kind": "codex"})
        agent = chain[-1] if chain else None  # the outermost process of the agent: what its session list belongs to
        start = (procs.stat(agent) or {}).get("start") if agent else None
        out.append({"pid": fg, "sessions": list({s["id"]: s for s in found}.values()),
                    "proc": {"pid": agent, "start": start} if start is not None else None})
    return out


def first_times(ids):
    """Time of the first timestamped line of each session's transcript, as written there."""
    per = {}
    for sid in ids:
        kind, path = find_transcript(sid)
        per[sid] = None
        for o in read_lines(path) if path else ():
            ts = parse_ts(o.get("timestamp"))
            if ts is not None:
                per[sid] = o["timestamp"]
                break
    known = [(parse_ts(t), t) for t in per.values() if t]
    return {"first": min(known)[1] if known else None, "sessions": per}



# The files one agent lookup needs, read in one process. In the Windows + WSL setup every file the app reads for a mod goes
# through a helper process and a network share, and every `exec` starts through wsl.exe; one guest process that reads
# everything the lookup will ask for, in the order the header asks, is the cheapest way. The answers are the files' own text
# (null: absent; false: a read failed); the header's own rules decide what they mean. A command may ride along (`--run`), so the
# numbers for the pane come back in the same process.
PROCFILES_MAX = 1048576  # what the app's readTextFile reads at most
RIDERS = ("pane",)


def read_text(path):
    """The file's text, None when it is absent (or a process is gone), False when it cannot be read."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(PROCFILES_MAX + 1)
        return False if len(data) > PROCFILES_MAX else data.decode("utf-8")
    except (FileNotFoundError, ProcessLookupError, NotADirectoryError):
        return None
    except (OSError, UnicodeDecodeError):
        return False


def rollout_names(fd_dir):
    """What `ls -l /proc/<pid>/fd | grep -o 'rollout-[^ ]*[.]jsonl'` printed: the open rollout files' names, one per line."""
    out = []
    try:
        names = os.listdir(fd_dir)
    except OSError:
        return ""
    for n in sorted(names):
        try:
            out.extend(re.findall(r"rollout-[^ ]*\.jsonl", os.readlink(os.path.join(fd_dir, n))))
        except OSError:
            continue
    return "\n".join(out)


def procfiles(fg=None, root=None, dirs=(), rollout=False, walk=True, proc="/proc", run=None):
    """{files: {path: text|None|False}, rollouts: {pid: text}, run: output of the riding command or None}. Keys are the paths
    the header would read (`/proc/<pid>/stat`, `<dir>/sessions/<pid>.json`), whatever --proc says."""
    files, rollouts = {}, {}

    def stat_of(pid):
        key = f"/proc/{pid}/stat"
        if key not in files:
            files[key] = read_text(f"{proc}/{pid}/stat")
        return parse_stat(files[key]) if isinstance(files[key], str) else None

    pid = fg if isinstance(fg, int) else None
    if pid is None and isinstance(root, int):
        st = stat_of(root)
        if st:
            pid = st["tpgid"] if st["tpgid"] > 1 else root
    seen = []
    for _ in range(CHAIN_LIMIT if walk else 1):
        if not isinstance(pid, int) or pid <= 1:
            break
        st = stat_of(pid)
        if st is None:
            break
        seen.append(pid)
        if pid == root:
            break
        pid = st["ppid"]
    for pid in seen:
        for d in dirs:
            if d.startswith("/"):
                files[f"{d}/sessions/{pid}.json"] = read_text(f"{d}/sessions/{pid}.json")
        if rollout:
            rollouts[str(pid)] = rollout_names(f"{proc}/{pid}/fd")
    out = None
    if run:
        out = run_command(run)
    return {"files": files, "rollouts": rollouts, "run": out}


# ---------------------------------------------------------------------- main

def record(cmd: str, error: str | None, now: float | None = None) -> None:
    if "CHIBI_FIXTURE" in os.environ:
        return
    try:
        directory = home() / ".local/state/herdr-chibi/health"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The JSON inode changes on replace. Lock the directory so concurrent
        # panes cannot overwrite each other's error counts.
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            update_health(directory / f"{cmd}.json", error, time.time() if now is None else float(now))
        finally:
            os.close(fd)
    except Exception:
        pass  # Health storage must never interrupt a board answer.


def update_health(path, error, now):
    try:
        version = (Path(__file__).resolve().parent.parent / "shell/VERSION").read_text().strip() or None
    except (OSError, UnicodeError):
        version = None
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        state = None
    if (not isinstance(state, dict) or state.get("version") != version or not isinstance(state.get("errors"), dict)
            or not {"ok_at", "error_at"} <= state.keys()):
        state = {"version": version, "ok_at": None, "error_at": None, "errors": {}}
    if error is None:
        last = state["ok_at"]
        if last is not None and 0 <= now - last < 60 and (state["error_at"] is None or now >= state["error_at"]):
            return
        state["ok_at"] = now
    else:
        state["error_at"] = now
        counts = state["errors"]
        counts[error] = counts.get(error, 0) + 1
    write_private(path, json.dumps(state))


def empty_result(cmd):
    return {
        "quota": {"accounts": accounts_from(None)},
        "pane": {"model": None, "context_pct": None, "tps": None, "branch": None, "workers": None},
        "tab": {"runs": None, "new_tokens": None, "cache_pct": None, "paid_usd": None,
                "paid_partial": None, "rows": []},
        "cast": [],
        "workers": [],
        "sessions": [],
        "first": {"first": None, "sessions": {}},
        "procfiles": {"files": {}, "rollouts": {}, "run": None},
    }[cmd]


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    sub.add_parser("quota")
    p = sub.add_parser("workers")
    p.add_argument("--terminals", default=None, help="comma-separated ADDRESS:CREATED_MS; only runs of these terminals (and of --sessions)")
    p.add_argument("--sessions", default=None, help="comma-separated session ids, for runs that name no terminal")
    p.add_argument("--helpers", default="", help="comma-separated ADDRESS=FOREGROUND:ROOT of helper agents' terminals: their models and subagents are added")
    p = sub.add_parser("pane")
    p.add_argument("--session", default="", help="session id of the agent in the pane (several, comma-separated, newest last, for a Codex pane)")
    p.add_argument("--agent", default="", help="agent name, such as claude or codex")
    p.add_argument("--terminals", default="", help="ADDRESS:CREATED_MS of the pane's terminal; runs started there count as the pane's")
    p.add_argument("--config", default="", help="the Claude account folder (~/.claude-2, ...) the session is registered in")
    p.add_argument("--no-session-runs", action="store_true", help="count no run by the session (open in two panes, or not known to the Workers list)")
    p = sub.add_parser("tab")
    p.add_argument("--sessions", default="", help="comma-separated session ids of the tab's agents")
    p.add_argument("--since", default="", help="ISO time; count only work from then on")
    p.add_argument("--unsure", default="", help="comma-separated session ids open in several panes: chat counted, runs not")
    p.add_argument("--terminals", default="", help="comma-separated ADDRESS:CREATED_MS of the tab's terminals; runs started there count too")
    p = sub.add_parser("sessions")
    p.add_argument("--procs", default="", help="comma-separated FOREGROUND[:ROOT] process ids of terminals: the root is the terminal's first process")
    p = sub.add_parser("first")
    p.add_argument("--sessions", default="", help="comma-separated session ids")
    p = sub.add_parser("cast")
    p.add_argument("--agents", default="[]", help='JSON list: [{"harness","model","status",'
                   '"quota_empty","kind"}]; status is blocked|working|done|idle|unknown, kind is agent|worker')
    p = sub.add_parser("procfiles", help="the files one agent lookup reads, in one process (for a mod whose file reads are slow)")
    p.add_argument("--fg", type=int, default=None, help="the terminal's foreground process id")
    p.add_argument("--root", type=int, default=None, help="the terminal's first process id")
    p.add_argument("--dirs", default="", help="colon-separated Claude config folders whose sessions/<pid>.json are read")
    p.add_argument("--rollout", action="store_true", help="also name the rollout files each process holds open (Codex)")
    p.add_argument("--no-walk", action="store_true", help="read only --fg, not its parents")
    p.add_argument("--proc", default="/proc", help="the process folder (tests)")
    p.add_argument("--run", default="", help="JSON list: a command (pane) to run in the same process")
    return ap


def run_command(argv):
    """The output of one command, as main would print it, for a command that rides along; None when it is not allowed or fails."""
    try:
        if not isinstance(argv, list) or not argv or argv[0] not in RIDERS or not all(isinstance(a, str) for a in argv):
            return None
        return compute(build_parser().parse_args(argv))
    except (SystemExit, Exception):
        return None


def compute(args, *, strict=False):
    try:
        if args.cmd == "quota":
            out = quota()
        elif args.cmd == "workers":
            filtered = args.terminals is not None or args.sessions is not None
            out = workers(parse_terminals(args.terminals) if filtered else None,
                          {x.strip() for x in (args.sessions or "").split(",") if ID_RE.match(x.strip())} if filtered else None)
            out += helper_rows(args.helpers)
        elif args.cmd == "pane":
            out = pane(args.session, args.agent, parse_terminals(args.terminals), args.no_session_runs, args.config)
        elif args.cmd == "tab":
            ids = list(dict.fromkeys(s.strip() for s in args.sessions.split(",") if ID_RE.match(s.strip())))
            since = parse_ts(args.since) if args.since else None
            if args.since and since is None:
                out = empty_result("tab")  # a bad time must not mean all time
            else:
                out = tab(ids, since, parse_terminals(args.terminals), args.unsure.split(","))
        elif args.cmd == "sessions":
            pairs = []
            for item in dict.fromkeys(args.procs.split(",")):
                a, _, b = item.strip().partition(":")
                if a.isdigit() and int(a) > 0 and (b == "" or b.isdigit()):
                    pairs.append((int(a), int(b) if b else None))
            out = sessions(pairs[:32])
        elif args.cmd == "first":
            ids = list(dict.fromkeys(x.strip() for x in args.sessions.split(",") if x.strip()))
            out = first_times([i for i in ids if ID_RE.match(i)][:64])
            for i in ids:
                out["sessions"].setdefault(i, None)
        elif args.cmd == "procfiles":
            try:
                ride = json.loads(args.run) if args.run else None
            except ValueError:
                ride = None
            out = procfiles(args.fg, args.root, [d for d in args.dirs.split(":") if d][:8], args.rollout, not args.no_walk, args.proc, ride)
        else:
            out = cast(json.loads(args.agents))
    except Exception as e:  # a collector must never break the board
        if strict:
            raise
        record(args.cmd, type(e).__name__)
        tb = e.__traceback__
        while tb.tb_next:
            tb = tb.tb_next
        print(f"chibi_data: {type(e).__name__} at line {tb.tb_lineno}", file=sys.stderr)  # no data values
        out = empty_result(args.cmd)
    else:
        if not strict:
            record(args.cmd, None)
    return out


def selftest():
    from tempfile import TemporaryDirectory
    from unittest.mock import patch

    cmd = "selftest"
    try:
        parser = build_parser()
        with TemporaryDirectory() as root, patch.dict(os.environ, HOME=root, PATH=root):
            project = Path(root) / ".claude/projects/sample"
            project.mkdir(parents=True)
            (project / "sample.jsonl").write_text('{"timestamp":"2026-01-01T00:00:00Z"}\n')
            cases = [
                ["quota"], ["workers"], ["pane", "--session", "sample"],
                ["tab", "--sessions", "sample"], ["sessions"], ["first", "--sessions", "sample"],
                ["cast", "--agents", '[{"harness":"claude","status":"idle","kind":"agent"}]'],
                ["procfiles", "--proc", root, "--fg", "42"],
            ]
            for argv in cases:
                cmd = argv[0]
                json.dumps(compute(parser.parse_args(argv), strict=True))
    except (Exception, SystemExit) as e:
        print(json.dumps({"ok": False, "command": cmd, "error": type(e).__name__}))
        return 1
    print(json.dumps({"ok": True, "commands": len(cases)}))
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.cmd == "selftest":
        return selftest()
    print(json.dumps(compute(args), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
