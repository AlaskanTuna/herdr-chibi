import { describe, expect, test } from "bun:test";
import {
  contextFace, friendlyModelName, headerItems, fitHeader, fitBranch, countWords, parseStat, sessionRecord, acceptSession, agentChain, isShell,
  isRemote, dataFor, agentKey, pollDue, shouldCollect, sessionFromRollout, paneArgs, agentChange,
} from "./logic.js";

describe("contextFace", () => {
  test("green below 40, yellow 40 to 69, pink from 70", () => {
    expect(contextFace(31)).toEqual({ face: "[^_^]", pct: 31, tone: "ok", text: "[^_^] 31%" });
    expect(contextFace(0).tone).toBe("ok");
    expect(contextFace(39.4).tone).toBe("ok");
    expect(contextFace(52.3)).toEqual({ face: "[o_o]", pct: 52, tone: "warn", text: "[o_o] 52%" });
    expect(contextFace(69.4).tone).toBe("warn");
    expect(contextFace(70).face).toBe("[>_<]");
    expect(contextFace(70).tone).toBe("hot");
    expect(contextFace(99.7).text).toBe("[>_<] 100%");
  });
  test("the face follows the rounded number the person reads", () => {
    expect(contextFace(39.5)).toMatchObject({ pct: 40, tone: "warn" });
    expect(contextFace(69.5)).toMatchObject({ pct: 70, tone: "hot" });
  });
  test("null and junk give nothing", () => {
    for (const v of [null, undefined, "52", NaN, Infinity, -1]) expect(contextFace(v)).toBeNull();
  });
  test("more than 100 is capped for the face", () => {
    expect(contextFace(120).pct).toBe(100);
  });
});

describe("friendlyModelName", () => {
  test("Claude ids", () => {
    expect(friendlyModelName("claude-opus-5-5")).toBe("Opus 5.5");
    expect(friendlyModelName("claude-sonnet-5-5")).toBe("Sonnet 5.5");
    expect(friendlyModelName("claude-fable-5-2")).toBe("Fable 5.2");
    expect(friendlyModelName("claude-haiku-4-5-20251001")).toBe("Haiku 4.5");
    expect(friendlyModelName("claude-opus-5-5[1m]")).toBe("Opus 5.5");
    expect(friendlyModelName("claude-opus-4-1")).toBe("Opus 4.1");
  });
  test("GPT and Gemini ids", () => {
    expect(friendlyModelName("gpt-6.3-astra")).toBe("GPT-6.3 Astra");
    expect(friendlyModelName("gpt-5.2-codex")).toBe("GPT-5.2 Codex");
    expect(friendlyModelName("gpt-6")).toBe("GPT-6");
    expect(friendlyModelName("gemini-4-hydrogen")).toBe("Gemini 4 Hydrogen");
    expect(friendlyModelName("gemini-3-pro")).toBe("Gemini 3 Pro");
  });
  test("other ids get words capitalised and versions joined", () => {
    expect(friendlyModelName("deepseek-ai/DeepSeek-V4-Flash")).toBe("DeepSeek V4 Flash");
    expect(friendlyModelName("glm-5.3")).toBe("GLM 5.3");
    expect(friendlyModelName("kimi-k3")).toBe("Kimi K3");
  });
  test("nothing known gives null", () => {
    for (const v of [null, undefined, "", "  ", "<synthetic>", 5]) expect(friendlyModelName(v)).toBeNull();
  });
});

describe("headerItems", () => {
  test("board order: model, context, TPS, workers", () => {
    const items = headerItems({ model: "claude-opus-5-5", context_pct: 52.3, tps: 103, workers: 3 });
    expect(items.map(i => i.key)).toEqual(["model", "context", "tps", "workers"]);
    expect(items.map(i => i.text)).toEqual(["Opus 5.5", "[o_o] 52%", "103 TPS", "3 Workers"]);
    expect(items.map(i => i.tone)).toEqual(["model", "warn", "info", "info"]);
  });
  test("null values are left out, nothing is guessed", () => {
    expect(headerItems({ model: null, context_pct: null, tps: null, workers: null })).toEqual([]);
    expect(headerItems(null)).toEqual([]);
    expect(headerItems({ model: "gpt-6.3-astra", context_pct: 31, tps: null, workers: null }).map(i => i.text)).toEqual(["GPT-6.3 Astra", "[^_^] 31%"]);
  });
  test("one worker is singular, no workers or zero TPS is hidden", () => {
    expect(headerItems({ workers: 1 })[0].text).toBe("1 Worker");
    expect(headerItems({ workers: 0 })).toEqual([]);
    expect(headerItems({ tps: 0 })).toEqual([]);
    expect(countWords(2)).toBe("2 Workers");
  });
});

describe("fitHeader", () => {
  const items = headerItems({ model: "claude-opus-5-5", context_pct: 52, tps: 103, workers: 3 });
  test("everything fits in a wide pane", () => {
    expect(fitHeader({ width: 900, items, left: 200 }).map(i => i.key)).toEqual(["model", "context", "tps", "workers"]);
  });
  test("drops TPS first, then workers, then model", () => {
    const need = keys => fitHeader({ width: 10000, items, left: 0 }).filter(i => keys.includes(i.key)).length;
    expect(need(["tps"])).toBe(1);
    const widths = [];
    for (let w = 900; w >= 0; w -= 5) widths.push(fitHeader({ width: w, items, left: 150 }).map(i => i.key).join(","));
    const order = [...new Set(widths)];
    expect(order).toEqual(["model,context,tps,workers", "model,context,workers", "model,context", "context", ""]);
  });
  test("never overlaps: the left side keeps its room", () => {
    for (let w = 0; w < 1000; w += 7) {
      const kept = fitHeader({ width: w, items, left: 150 });
      const used = kept.reduce((s, i) => s + i.width, 0) + Math.max(0, kept.length - 1) * 16;
      if (kept.length) expect(150 + used + 16).toBeLessThanOrEqual(w + 0.001);
    }
  });
  test("when only the context is left, the task may shrink to its minimum", () => {
    const only = headerItems({ context_pct: 75 });
    expect(fitHeader({ width: 200, items: only, left: 180, leftMin: 100 })).toHaveLength(1);
    expect(fitHeader({ width: 200, items: only, left: 180 })).toHaveLength(0);
    // with more items the full left room is still kept
    expect(fitHeader({ width: 200, items: items.slice(0, 2), left: 180, leftMin: 100 })).toHaveLength(1);
  });
  test("no items", () => { expect(fitHeader({ width: 500, items: [], left: 100 })).toEqual([]); });
  test("item widths grow with their text", () => {
    expect(items[0].width).toBeGreaterThan(0);
    expect(items[3].width).toBeGreaterThan(items[2].width - 1);
  });
});

describe("parseStat", () => {
  test("reads parent and start time, even when the name has spaces and brackets", () => {
    const line = "4242 (my (odd) name) S 4000 4242 4000 34816 4242 4194304 100 0 0 0 1 1 0 0 20 0 1 0 57838764 1000 100 18446744073709551615";
    expect(parseStat(line)).toEqual({ comm: "my (odd) name", ppid: 4000, starttime: "57838764", tpgid: 4242 });
  });
  test("junk gives null", () => {
    expect(parseStat("")).toBeNull();
    expect(parseStat(null)).toBeNull();
    expect(parseStat("12 (x) S 1")).toBeNull();
  });
});

describe("sessionRecord", () => {
  const body = { pid: 42, sessionId: "02f28a1e-42d7-465f-99b2-d66f7c611782", procStart: "57838764", pidDomain: "linux:abc:pid:[4026531836]" };
  test("reads the id, the start time and the domain for the right pid", () => {
    expect(sessionRecord(JSON.stringify(body), 42)).toEqual({ id: body.sessionId, procStart: "57838764", ns: "4026531836" });
  });
  test("a start time may be a number; a missing one is null", () => {
    expect(sessionRecord(JSON.stringify({ ...body, procStart: 57838764 }), 42).procStart).toBe("57838764");
    expect(sessionRecord(JSON.stringify({ pid: 42, sessionId: "a-1" }), 42)).toEqual({ id: "a-1", procStart: null, ns: null });
  });
  test("a different pid, junk or a hostile id gives null", () => {
    expect(sessionRecord(JSON.stringify(body), 43)).toBeNull();
    expect(sessionRecord("{not json", 42)).toBeNull();
    expect(sessionRecord(null, 42)).toBeNull();
    expect(sessionRecord(JSON.stringify({ pid: 42, sessionId: "../../etc/x" }), 42)).toBeNull();
    expect(sessionRecord(JSON.stringify({ pid: 42 }), 42)).toBeNull();
  });
});

describe("acceptSession", () => {
  const rec = { id: "sess-1", procStart: "100", ns: "4026531836" };
  const live = { comm: "claude", ppid: 1, starttime: "100" };
  test("a live process with the recorded start time is accepted", () => {
    expect(acceptSession(rec, live, "4026531836")).toBe("sess-1");
  });
  test("a stale file: nobody runs that pid any more", () => {
    expect(acceptSession(rec, null, "4026531836")).toBeNull();
  });
  test("a reused pid has another start time", () => {
    expect(acceptSession(rec, { ...live, starttime: "999" }, "4026531836")).toBeNull();
  });
  test("a file from another pid namespace is refused", () => {
    expect(acceptSession(rec, live, "4026539999")).toBeNull();
    expect(acceptSession({ ...rec, ns: null }, live, "4026539999")).toBe("sess-1");
  });
  test("without a start time the process must be Claude", () => {
    const bare = { id: "sess-1", procStart: null, ns: null };
    expect(acceptSession(bare, live, "1")).toBe("sess-1");
    expect(acceptSession(bare, { ...live, comm: "bash" }, "1")).toBeNull();
    expect(acceptSession(bare, { ...live, comm: "claude-wrapper" }, "1")).toBe("sess-1");
  });
  test("nothing recorded gives null", () => { expect(acceptSession(null, live, "1")).toBeNull(); });
});

describe("isShell", () => {
  test("shells, also as a login shell", () => {
    for (const n of ["bash", "-bash", "zsh", "-zsh", "fish", "sh", "dash", "ksh", "tcsh", "/bin/bash", "/usr/bin/fish", "pwsh", "nu"]) expect(isShell(n)).toBe(true);
  });
  test("agents and other programs are not shells", () => {
    for (const n of ["claude", "codex", "node", "bun", "sleep", "python3", "bashful", "shellcheck", "", null, undefined]) expect(isShell(n)).toBe(false);
  });
});

describe("agentChain", () => {
  // root 10 -> claude 20 -> bun 30 -> git 40 (the foreground)
  const parents = { 40: 30, 30: 20, 20: 10, 10: 1 };
  test("under a shell: the foreground process, then its parents, never the shell", () => {
    expect(agentChain(40, 10, pid => parents[pid], true)).toEqual([40, 30, 20]);
    expect(agentChain(20, 10, pid => parents[pid], true)).toEqual([20]);
  });
  test("a bare shell has no agent", () => {
    expect(agentChain(10, 10, pid => parents[pid], true)).toEqual([]);
  });
  test("an agent started without a shell is the root and is included", () => {
    expect(agentChain(10, 10, pid => parents[pid], false)).toEqual([10]);
    expect(agentChain(40, 10, pid => parents[pid], false)).toEqual([40, 30, 20, 10]);
  });
  test("never climbs past the root, loops or goes past 8 levels", () => {
    expect(agentChain(40, 10, pid => ({ 40: 30, 30: 5, 5: 1 })[pid], true)).toEqual([40, 30, 5]);
    expect(agentChain(7, 10, () => 7, true)).toEqual([7]);
    const deep = {}; for (let i = 100; i > 0; i--) deep[i + 1] = i;
    expect(agentChain(101, 0, pid => deep[pid], true).length).toBeLessThanOrEqual(8);
  });
  test("an unknown foreground gives nothing", () => {
    expect(agentChain(null, 10, () => null, false)).toEqual([]);
  });
});

describe("isRemote", () => {
  test("a pane on another machine gets no numbers", () => {
    expect(isRemote({ machine: "vps", terminal: "vps/t3" })).toBe(true);
    expect(isRemote({ machine: null, terminal: "vps/t3" })).toBe(true);
    expect(isRemote({ machine: "vps", terminal: "t3" })).toBe(true);
    expect(isRemote({ machine: null, terminal: "t3" })).toBe(false);
  });
});

describe("dataFor", () => {
  const cache = { key: agentKey(4242, "claude"), data: { model: "claude-opus-5-5" } };
  test("the same agent keeps its numbers, also through a failed run", () => {
    expect(dataFor(cache, agentKey(4242, "claude"))).toEqual({ model: "claude-opus-5-5" });
  });
  test("a new agent in the same pane never shows the old one's numbers", () => {
    expect(dataFor(cache, agentKey(5151, "claude"))).toBeNull();
    expect(dataFor(cache, agentKey(4242, "codex"))).toBeNull();
    expect(dataFor(cache, agentKey(null, "claude"))).toBeNull();
  });
  test("no cache gives null", () => { expect(dataFor(null, agentKey(1, "claude"))).toBeNull(); });
});

describe("sessionFromRollout", () => {
  const id = "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b";
  test("takes the id from an open Codex rollout file", () => {
    expect(sessionFromRollout(`rollout-2026-12-16T08-00-00-${id}.jsonl\n`)).toBe(id);
  });
  test("nothing open, or a name without an id, gives null", () => {
    expect(sessionFromRollout("")).toBeNull();
    expect(sessionFromRollout(null)).toBeNull();
    expect(sessionFromRollout("rollout-x.jsonl")).toBeNull();
  });
});


describe("pollDue", () => {
  const base = { ranStatus: "working", lastRun: 10_000, now: 15_000, hasData: true };
  test("a working or blocked agent is read every tick", () => {
    expect(pollDue({ ...base, status: "working" })).toBe(true);
    expect(pollDue({ ...base, status: "blocked", ranStatus: "blocked" })).toBe(true);
  });
  test("an idle agent's numbers do not move: read again only after 20 seconds", () => {
    expect(pollDue({ ...base, status: "idle", ranStatus: "idle", now: 15_000 })).toBe(false);
    expect(pollDue({ ...base, status: "done", ranStatus: "done", now: 29_000 })).toBe(false);
    expect(pollDue({ ...base, status: null, ranStatus: null, now: 31_000 })).toBe(true);
  });
  test("a change of status reads at once, and so does having nothing yet", () => {
    expect(pollDue({ ...base, status: "idle", ranStatus: "working", now: 11_000 })).toBe(true);
    expect(pollDue({ ...base, status: "idle", ranStatus: "idle", hasData: false, now: 11_000 })).toBe(true);
  });
});

describe("shouldCollect", () => {
  test("the normal beat always runs the collector (it only gets here when due)", () => {
    expect(shouldCollect({ force: false, changed: false, due: true })).toBe(true);
  });
  test("a forced check after a foreground change runs it only for a new agent or when due", () => {
    expect(shouldCollect({ force: true, changed: false, due: false })).toBe(false);
    expect(shouldCollect({ force: true, changed: true, due: false })).toBe(true);
    expect(shouldCollect({ force: true, changed: false, due: true })).toBe(true);
  });
});

describe("paneArgs: what the header asks the collector's `pane` command", () => {
  const mine = { t7k: ["s1"] };
  const base = { session: "s1", agent: "claude", terminal: "t7k", created: 1000, sessions: mine };
  test("session, agent and the pane's own terminal with its start time", () => {
    expect(paneArgs(base)).toEqual(["pane", "--session", "s1", "--agent", "claude", "--terminals", "t7k:1000"]);
  });
  test("no start time known: no terminal is passed (a run that names a terminal cannot be this pane's then)", () => {
    expect(paneArgs({ ...base, created: undefined })).toEqual(["pane", "--session", "s1", "--agent", "claude"]);
    expect(paneArgs({ ...base, terminal: null })).not.toContain("--terminals");
  });
  test("a session another terminal holds too counts no runs", () => {
    expect(paneArgs({ ...base, sessions: { t7k: ["s1"], t7m: ["s1", "s2"] } })).toContain("--no-session-runs");
  });
  test("a session the Workers list does not know for this terminal counts no runs, as there", () => {
    expect(paneArgs({ ...base, sessions: {} })).toContain("--no-session-runs");
    expect(paneArgs({ ...base, sessions: { t7m: ["s1"] } })).toContain("--no-session-runs");
    expect(paneArgs({ ...base, sessions: null })).toContain("--no-session-runs");
    expect(paneArgs({ ...base, sessions: { t7k: "s1" } })).toContain("--no-session-runs");
  });
  test("a session only this terminal holds counts runs, and another machine's terminal is not a holder", () => {
    expect(paneArgs({ ...base, sessions: { t7k: ["s1"], t7m: ["s2"] } })).not.toContain("--no-session-runs");
    expect(paneArgs({ ...base, sessions: { t7k: ["s1"], "box/t1": ["s1"] } })).not.toContain("--no-session-runs");
  });
  test("a Claude pane names the account folder its session is registered in", () => {
    expect(paneArgs({ ...base, config: "/home/u/.claude-2" })).toEqual(["pane", "--session", "s1", "--agent", "claude", "--terminals", "t7k:1000", "--config", "/home/u/.claude-2"]);
    expect(paneArgs({ ...base, config: null })).not.toContain("--config");
  });
  test("several session ids (a Codex pane): every one must be this terminal's alone", () => {
    const base2 = { ...base, session: "a,b", sessions: { t7k: ["a", "b"] } };
    expect(paneArgs(base2)).toEqual(["pane", "--session", "a,b", "--agent", "claude", "--terminals", "t7k:1000"]);
    expect(paneArgs({ ...base2, sessions: { t7k: ["a", "b"], t7m: ["b"] } })).toContain("--no-session-runs");
    expect(paneArgs({ ...base2, sessions: { t7k: ["a"] } })).toContain("--no-session-runs");
  });
  test("the same decision as the sidebar's Workers list for the same data", () => {
    const sessions = { t1: ["a", "b"], t2: ["b"], t3: ["c"] };
    const args = (session, terminal) => paneArgs({ ...base, session, terminal, sessions });
    expect(args("b", "t1")).toContain("--no-session-runs");
    expect(args("a", "t1")).not.toContain("--no-session-runs");
    expect(args("c", "t3")).not.toContain("--no-session-runs");
  });
});

describe("agentChange: when the numbers of a pane are the old agent's no more", () => {
  const codex = (ids, pid = 30, start = "500") => ({ id: ids.join(","), pid, start, dir: null, kind: "codex-map" });
  const none = (pid = 30, start = "500") => ({ id: null, pid, start, dir: null, kind: "none" });
  test("a first answer starts from nothing", () => {
    expect(agentChange(null, codex(["a"]))).toEqual({ reset: true, changed: true });
  });
  test("the same ids in another order, from the same process: nothing changed, the numbers stay", () => {
    expect(agentChange(codex(["a", "b"]), codex(["b", "a"]))).toEqual({ reset: false, changed: false });
  });
  test("a short-lived helper thread appears or goes: ask again, but keep the numbers", () => {
    expect(agentChange(codex(["a"]), codex(["a", "h"]))).toEqual({ reset: false, changed: true });
    expect(agentChange(codex(["a", "h"]), codex(["a"]))).toEqual({ reset: false, changed: true });
  });
  test("the ids appear for a process that had none: ask again, keep the numbers", () => {
    expect(agentChange(none(), codex(["a"]))).toEqual({ reset: false, changed: true });
  });
  test("another process, or the same pid started again: the old numbers go", () => {
    expect(agentChange(codex(["a"]), codex(["a"], 31))).toEqual({ reset: true, changed: true });
    expect(agentChange(codex(["a"]), codex(["a"], 30, "900"))).toEqual({ reset: true, changed: true });
    expect(agentChange(none(), none(30, "900"))).toEqual({ reset: true, changed: true });
  });
  test("a Claude session that changes id in the same process (/clear): the old numbers go", () => {
    const claude = id => ({ id, pid: 20, dir: "/cfg", kind: "claude" });
    expect(agentChange(claude("a"), claude("b"))).toEqual({ reset: true, changed: true });
    expect(agentChange(claude("a"), claude("a"))).toEqual({ reset: false, changed: false });
  });
});

describe("fitBranch", () => {
  const items = headerItems({ model: "claude-fable-5-2", context_pct: 22, tps: 165, workers: 0 });
  const at = (width, over = {}) => fitBranch({ branch: "main", detail: "sprint-a", width, left: 130, items, kept: fitHeader({ width, items, left: 200 }), ...over });
  test("shows beside the task when there is room", () => expect(at(790)).toBe("main"));
  test("is the first thing to go, before TPS", () => {
    for (let w = 300; w < 900; w += 5) {
      const kept = fitHeader({ width: w, items, left: 200 });
      if (kept.length < items.length) expect(at(w)).toBeNull();
    }
    expect(at(470)).toBeNull();
  });
  test("a long branch is cut", () => expect(at(1600, { branch: "chore/1216-platform-issue-forms-and-more" })).toBe("chore/1216-platform-issue-f…"));
  test("says nothing twice, and nothing unknown", () => {
    expect(at(900, { detail: "main" })).toBeNull();
    for (const branch of [null, undefined, "", 5]) expect(at(900, { branch })).toBeNull();
  });
});
