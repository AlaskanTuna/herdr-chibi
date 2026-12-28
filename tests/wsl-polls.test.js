// Process starts in WSL mode. Every `exec` there starts through wsl.exe, so the polls are slower, fewer and never piled up
// there; on Linux they are as they were. The 8-pane run counts the process starts of the pane headers over two minutes.
import { afterEach, beforeEach, describe, expect, setSystemTime, test } from "bun:test";
import { api, fakeCx, resetApi, settle } from "./helpers/herdr-stub.js";

const { default: ChibiHead } = await import("../mods/chibi-head/main.js");
const { default: ChibiSidebar } = await import("../mods/chibi-sidebar/main.js");
const { pollDue } = await import("../mods/chibi-head/logic.js");
const { GATE_LIMIT, LEASE_MS, gated, resetGate, sweep } = await import("../mods/chibi-head/gate.js");
const { forgetProbe, probeEnv } = await import("../mods/chibi-head/env.js");
const { FOUND_EVERY, lookupDue } = await import("../mods/chibi-rest/lookups.js");

const T0 = new Date(2026, 11, 16, 12, 0, 0).getTime();
const WINDOWS = "C:\\Users\\Example\\.config\\herdr-app";
const NS = "4026531836";
const ID = "02f28a1e-42d7-465f-99b2-d66f7c611782";
beforeEach(() => { resetApi(); forgetProbe(); resetGate(); setSystemTime(new Date(T0)); });
afterEach(() => setSystemTime());

describe("pollDue, slow (WSL mode)", () => {
  const base = { ranStatus: "working", lastRun: 10_000, hasData: true };
  test("a working agent is read every 10 seconds, not every 5", () => {
    expect(pollDue({ ...base, status: "working", now: 15_000 })).toBe(true);                 // Linux: every tick
    expect(pollDue({ ...base, status: "working", now: 15_000, slow: true })).toBe(false);
    expect(pollDue({ ...base, status: "working", now: 19_000, slow: true })).toBe(true);
    expect(pollDue({ ...base, status: "blocked", ranStatus: "blocked", now: 15_000, slow: true })).toBe(false);
  });
  test("an idle agent every 40 seconds, not 20", () => {
    const idle = { ...base, status: "idle", ranStatus: "idle", slow: true };
    expect(pollDue({ ...idle, now: 10_000 + 30_000 })).toBe(false);
    expect(pollDue({ ...idle, now: 10_000 + 39_000 })).toBe(true);
    expect(pollDue({ ...idle, slow: false, now: 10_000 + 20_000 })).toBe(true);
  });
  test("a change of status, or no data yet, is still at once", () => {
    expect(pollDue({ ...base, status: "idle", ranStatus: "working", now: 11_000, slow: true })).toBe(true);
    expect(pollDue({ ...base, status: "working", hasData: false, now: 11_000, slow: true })).toBe(true);
  });
});

describe("the gate", () => {
  test("at most GATE_LIMIT guest processes at a time, the rest wait their turn, and a failure frees the place", async () => {
    let now = 0, max = 0;
    const work = async fail => { now++; max = Math.max(max, now); await new Promise(r => setTimeout(r, 5)); now--; if (fail) throw new Error("x"); return 1; };
    const results = await Promise.allSettled([1, 2, 3, 4, 5, 6, 7].map(i => gated(() => work(i === 3))));
    expect(max).toBe(GATE_LIMIT);
    expect(results.filter(r => r.status === "fulfilled").length).toBe(6);
    expect(results[2].status).toBe("rejected");
  });
});

describe("the gate: a job that never settles", () => {
  const never = () => new Promise(() => {});
  test("holds its place for a lease of 15 s, then the next job goes on", async () => {
    expect(LEASE_MS).toBeGreaterThan(8000);                  // longer than the exec timeout
    const started = [];
    const job = n => () => { started.push(n); return n === 1 || n === 2 ? never() : Promise.resolve(n); };
    const hung = [gated(job(1)), gated(job(2))];
    const third = gated(job(3));
    await settle();
    expect(started).toEqual([1, 2]);                        // both places held by jobs that do not end
    setSystemTime(new Date(Date.now() + LEASE_MS + 1));
    sweep();                                                // the next poll of any header does this
    expect(await third).toBe(3);
    expect(started).toEqual([1, 2, 3]);
    void hung;
  });
  test("a job that has not outlived its lease keeps its place", async () => {
    const started = [];
    const hold = n => () => { started.push(n); return never(); };
    gated(hold(1)); gated(hold(2));
    const later = gated(() => { started.push(3); return Promise.resolve(3); });
    setSystemTime(new Date(Date.now() + LEASE_MS - 1000));
    sweep();
    await settle();
    expect(started).toEqual([1, 2]);
    setSystemTime(new Date(Date.now() + 2000));
    sweep();
    expect(await later).toBe(3);
  });
  test("a queued job of a pane that has been closed never starts", async () => {
    const started = [];
    gated(() => { started.push("a"); return never(); }); gated(() => { started.push("b"); return never(); });
    let open = true;
    const queued = gated(() => { started.push("closed pane"); return Promise.resolve(1); }, () => open);
    open = false;
    setSystemTime(new Date(Date.now() + LEASE_MS + 1));
    sweep();
    await expect(queued).rejects.toThrow();
    expect(started).toEqual(["a", "b"]);
  });
});

describe("the environment probe", () => {
  const probes = () => api.calls.exec.filter(c => c.cmd === "sh").length;
  test("WSL mode: the copies of a pane header share one probe, for five minutes", async () => {
    api.appHome = WINDOWS; api.home = "/home/example";
    api.exec = async () => ({ code: 0, stdout: `/c.py\n\n\n\npid:[${NS}]\n` });
    const envs = await Promise.all([1, 2, 3, 4, 5, 6, 7, 8].map(() => probeEnv()));
    expect(probes()).toBe(1);
    expect(envs.every(e => e.collector === "/c.py" && e.ns === NS && e.wsl)).toBe(true);
    envs[0].collector = "changed"; // a copy's own object
    expect((await probeEnv()).collector).toBe("/c.py");
    setSystemTime(new Date(T0 + 301_000));
    await probeEnv();
    expect(probes()).toBe(2);
  });
  test("a failed probe is not remembered", async () => {
    api.appHome = WINDOWS; api.home = "/home/example";
    api.exec = async () => { throw new Error("wsl.exe: starting"); };
    await probeEnv();
    api.exec = async () => ({ code: 0, stdout: `/c.py\n\n\n\npid:[${NS}]\n` });
    expect((await probeEnv()).ns).toBe(NS);
    expect(probes()).toBe(2);
  });
  test("Linux: every copy probes, as before", async () => {
    api.exec = async () => ({ code: 0, stdout: "\n\n\n\n\n" });
    await Promise.all([1, 2, 3].map(() => probeEnv()));
    expect(probes()).toBe(3);
  });
});

describe("the sidebar's pane order beat", () => {
  const order = async () => {
    api.exec = async () => ({ code: 0, stdout: "\n\n\n" });
    const cx = fakeCx(); const h = new ChibiSidebar(); h.init({}, cx); await settle();
    return cx.timers.map(t => t.ms);
  };
  test("10 s on Linux, 20 s in WSL mode", async () => {
    expect(await order()).toContain(10_000);
    api.appHome = WINDOWS; api.home = "/home/example";
    const wsl = await order();
    expect(wsl).toContain(20_000);
    expect(wsl).not.toContain(10_000);
  });
});

describe("the Rest host's session lookups", () => {
  test("a found agent is looked at again after 60 s, or 120 s in WSL mode", () => {
    const entry = { key: "k", at: 0, found: true, tries: 0 };
    expect(lookupDue(entry, "k", FOUND_EVERY, undefined)).toBe(true);
    expect(lookupDue(entry, "k", FOUND_EVERY, undefined, false, true)).toBe(false);
    expect(lookupDue(entry, "k", 2 * FOUND_EVERY, undefined, false, true)).toBe(true);
  });
});

// ------------------------------------------------------------------ eight panes, two minutes

function eightPanes(status) {
  api.panes = []; api.terminals = [];
  for (let i = 0; i < 8; i++) {
    api.panes.push({ pane: `p${i}`, tab: "t1", terminal: `x${i}`, status, app: "claude-code", program: { agent: true, key: "claude", name: "claude" } });
    api.terminals.push({ address: `x${i}`, pid: 1000 + i * 10, foreground: { pid: 1001 + i * 10 }, argv: ["/bin/bash"], created_ms: 1000 });
  }
  api.spaces = [{ id: "s1", active: true, tabs: [{ id: "t1", active: true, name: "T", panes: 8 }] }];
}
const stat = (pid, comm, ppid, start) => `${pid} (${comm}) S ${ppid} ${pid} ${ppid} 0 -1 0 0 0 0 0 0 0 0 0 20 0 1 0 ${start} 1000 100`;
/** The guest, canned: what the collector would answer, cheap enough to run for 16 headers. */
function guest() {
  return async (cmd, args) => {
    if (cmd === "sh") return { code: 0, stdout: `/c.py\n\n\n/nohome/.claude\npid:[${NS}]\n` };
    const a = n => (args.includes(n) ? args[args.indexOf(n) + 1] : undefined);
    if (args[1] === "procfiles") {
      const fg = Number(a("--fg")), root = Number(a("--root") ?? fg - 1);
      const files = { [`/proc/${fg}/stat`]: stat(fg, "claude", root, "500"), [`/proc/${root}/stat`]: stat(root, "bash", 1, "100") };
      for (const d of a("--dirs")?.split(":") ?? []) files[`${d}/sessions/${fg}.json`] = JSON.stringify({ pid: fg, sessionId: ID, procStart: "500", pidDomain: `linux:x:pid:[${NS}]` });
      return { code: 0, stdout: JSON.stringify({ files, rollouts: {}, run: args.includes("--run") ? { model: "m", context_pct: 5, tps: null, workers: 0 } : null }) };
    }
    return { code: 0, stdout: JSON.stringify({ model: "m", context_pct: 5, tps: null, workers: 0 }) };
  };
}

async function twoMinutes(status, { wsl }) {
  if (wsl) { api.appHome = WINDOWS; api.home = "/home/example"; } else { api.home = "/home/example"; }
  eightPanes(status);
  api.exec = guest();
  const cx = fakeCx();
  const heads = [];
  for (let i = 0; i < 8; i++) { api.props = { pane: `p${i}` }; const h = new ChibiHead(); h.init({}, cx); heads.push(h); }
  await settle();
  // Linux reads files directly: give it the same machine
  if (!wsl) for (const t of api.terminals) { api.files.set(`/proc/${t.foreground.pid}/stat`, stat(t.foreground.pid, "claude", t.pid, "500")); api.files.set(`/proc/${t.pid}/stat`, stat(t.pid, "bash", 1, "100")); api.files.set(`/nohome/.claude/sessions/${t.foreground.pid}.json`, JSON.stringify({ pid: t.foreground.pid, sessionId: ID, procStart: "500", pidDomain: `linux:x:pid:[${NS}]` })); }
  api.calls.exec.length = 0;
  for (let beat = 0; beat < 24; beat++) {              // 24 beats of 5 s
    setSystemTime(new Date(T0 + beat * 5000));
    for (let i = 0; i < 8; i++) { api.props = { pane: `p${i}` }; heads[i].poll(cx); }
    await settle();
  }
  return api.calls.exec.filter(c => c.cmd === "python3").length / 120;
}

describe("eight panes in the shown tab, process starts per second", () => {
  test("WSL mode, all working: about 0.9, not 1.6 (Linux)", async () => {
    const wsl = await twoMinutes("working", { wsl: true });
    expect(wsl).toBeLessThanOrEqual(1.0);
    expect(wsl).toBeGreaterThan(0.7);
  });
  test("WSL mode, all idle: about 0.3", async () => {
    expect(await twoMinutes("idle", { wsl: true })).toBeLessThanOrEqual(0.35);
  });
  test("Linux is as before: every tick for a working agent", async () => {
    resetApi(); forgetProbe(); setSystemTime(new Date(T0));
    expect(await twoMinutes("working", { wsl: false })).toBeCloseTo(8 / 5, 1);
  });
});
