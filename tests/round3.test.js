import { describe, expect, test } from "bun:test";
import { afterFailedLookup, agentKey, sessionsFor } from "../mods/chibi-rest/lookups.js";
import { updateTabs } from "../mods/chibi-rest/tabs.js";
import { PENDING_STALE, figuresOf, readPending } from "../mods/chibi-stats/format.js";
import { endBreak, mergeStates, newState, nextPrompt, normalize, recordActivity, startBreak } from "../mods/chibi-rest/timer.js";

const MIN = 60_000;
const at = (h, m = 0, s = 0) => new Date(2026, 11, 16, h, m, s).getTime();
const work = (state, from, to, step = MIN) => { for (let t = from; t <= to; t += step) state = recordActivity(state, t); return state; };
const trip = s => JSON.parse(JSON.stringify(s));
const view = s => ({ stretchStart: s.stretchStart, lastActivity: s.lastActivity, segments: s.segments, breaks: s.breaks.map(b => b.start) });

describe("Worker Runs must not stay Loading", () => {
  const key = agentKey(10, "codex");
  const EMPTY = { runs: 0, new_tokens: null, cache_pct: null, paid_usd: null, paid_partial: false, rows: [] };

  test("(a) a lookup that fails gives an empty answer after the first try, and keeps an earlier answer", () => {
    expect(afterFailedLookup(undefined, key)).toEqual({ key, sessions: [] });
    expect(afterFailedLookup({ key: agentKey(9, "codex"), sessions: [{ id: "s", kind: "codex" }] }, key)).toEqual({ key, sessions: [] });
    const known = { key, sessions: [{ id: "s", kind: "codex" }] };
    expect(afterFailedLookup(known, key)).toBe(known);
    // the tab record then names the agent instead of counting it as pending, and Worker Runs says Not Reported
    const scan = a => ({ first: false, tabs: [{ id: "tb1", space: "sp1", name: "tb1" }], agents: [{ tab: "tb1", address: "t1", name: "Codex", sessions: a }] });
    let r = updateTabs({}, scan(sessionsFor({ fg: 10 }, undefined, key)), 1).records;
    expect(r.tb1.pending).toBe(1);
    r = updateTabs(r, scan(sessionsFor({ fg: 10 }, afterFailedLookup(undefined, key), key)), 2).records;
    expect([r.tb1.pending, r.tb1.unresolved]).toEqual([0, ["Codex"]]);
    expect(figuresOf(EMPTY, { unresolved: r.tb1.unresolved.length, pending: r.tb1.pending })[0].value).toBe("Not Reported");
  });

  test("(b) an agent with no process entry has an empty answer, not a pending one", () => {
    expect(sessionsFor(undefined, undefined, null)).toEqual([]);
    expect(sessionsFor({ fg: 10 }, undefined, key)).toBe(null); // a process nobody has looked at yet
    expect(sessionsFor({ fg: 10 }, { key: agentKey(11, "codex"), sessions: [] }, key)).toBe(null); // the answer was for another process
    const s = [{ id: "s", kind: "codex" }];
    expect(sessionsFor({ fg: 10 }, { key, sessions: s }, key)).toBe(s);
  });

  test("(c) a pending count the host left behind is stale after 30 seconds", () => {
    const rec = { pending: 2, pendingNames: ["Codex", "AGY"], unresolved: ["Claude Code"] };
    expect(PENDING_STALE).toBe(30_000);
    expect(readPending(rec, 1_000_000, 1_000_000 + 29_999)).toEqual({ pending: 2, unresolved: ["Claude Code"] });
    const stale = readPending(rec, 1_000_000, 1_000_000 + 30_001);
    expect(stale).toEqual({ pending: 0, unresolved: ["Claude Code", "Codex", "AGY"] });
    expect(figuresOf(EMPTY, { unresolved: stale.unresolved.length, pending: stale.pending })[0].value).toBe("Not Reported");
    expect(readPending({}, undefined, 5)).toEqual({ pending: 0, unresolved: [] });
    expect(readPending(rec, undefined, 5).pending).toBe(0); // no write time: treated as stale
  });

  test("the tab record keeps the names of the pending agents", () => {
    const scan = ag => ({ first: false, tabs: [{ id: "tb1", space: "sp1", name: "tb1" }], agents: ag });
    const r = updateTabs({}, scan([{ tab: "tb1", address: "t1", name: "Codex", sessions: null }, { tab: "tb1", address: "t2", name: "AGY", sessions: null }]), 1).records;
    expect(r.tb1.pendingNames).toEqual(["Codex", "AGY"]);
    expect(updateTabs(r, scan([{ tab: "tb1", address: "t1", name: "Codex", sessions: null }, { tab: "tb1", address: "t2", name: "AGY", sessions: null }]), 2).records).toBe(r);
  });
});

describe("a break still running in another window", () => {
  const stretch52 = () => work(newState(), at(10, 0), at(10, 52));
  const aOnBreak = () => startBreak(trip(stretch52()), at(10, 53)); // A: break started at 10:53, still running
  const bWorking = () => work(trip(stretch52()), at(10, 53, 30), at(10, 54, 30));

  test("B keeps working during A's break and merges A: no prompt, the new stretch starts at 10:53", () => {
    const m = mergeStates(bWorking(), trip(aOnBreak()));
    expect(m.stretchStart).toBe(at(10, 53));
    expect(m.lastActivity).toBe(at(10, 54, 30));
    expect(m.segments).toEqual([{ start: at(10, 0), end: at(10, 53) }]);
    expect(nextPrompt(m, at(10, 54, 36))).toBe("none");
  });

  test("three windows: B then merges a stale copy from C and the break is still remembered", () => {
    const c = trip(stretch52()); // C never saw the break
    const b1 = mergeStates(bWorking(), trip(aOnBreak()));
    const b2 = mergeStates(b1, c);
    expect(b2.stretchStart).toBe(at(10, 53));
    expect(nextPrompt(b2, at(10, 54, 36))).toBe("none");
    expect(b2.segments).toEqual([{ start: at(10, 0), end: at(10, 53) }]);
    // and A, back from its break, merging B's result keeps the order of events
    const aBack = endBreak(trip(aOnBreak()), at(10, 54));
    const a2 = mergeStates(aBack, trip(b2));
    expect(nextPrompt(a2, at(10, 54, 36))).toBe("none");
    expect(a2.breaks).toEqual([{ start: at(10, 53), end: at(10, 54) }]); // the real end replaces the 5 minutes assumed while it ran
  });

  test("the stale copy first, then the window that saw the break", () => {
    const b = mergeStates(mergeStates(bWorking(), trip(stretch52())), trip(aOnBreak()));
    expect(b.stretchStart).toBe(at(10, 53));
    expect(nextPrompt(b, at(10, 54, 36))).toBe("none");
  });

  test("the order of the two merges does not change the stretches", () => {
    const x = mergeStates(mergeStates(bWorking(), trip(aOnBreak())), trip(stretch52()));
    const y = mergeStates(mergeStates(bWorking(), trip(stretch52())), trip(aOnBreak()));
    expect(view(x)).toEqual(view(y));
  });

  test("a break that runs is counted once in the day, and the state survives a JSON round trip", () => {
    const m = mergeStates(bWorking(), trip(aOnBreak()));
    expect(normalize(trip(m))).toEqual(m);
    expect(m.breaks.length).toBe(1);
  });
});
