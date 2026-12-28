import { describe, expect, test } from "bun:test";
import { figuresOf } from "../mods/chibi-stats/format.js";
import { CLEAN_AFTER, MAX_SESSIONS, mergeTabs, updateTabs } from "../mods/chibi-rest/tabs.js";
import { endBreak, mergeStates, newState, nextPrompt, normalize, recordActivity, startBreak } from "../mods/chibi-rest/timer.js";

const MIN = 60_000;
const DAY = 24 * 60 * MIN;
const at = (h, m = 0, s = 0, day = 16) => new Date(2026, 11, day, h, m, s).getTime();
const work = (state, from, to, step = MIN) => { for (let t = from; t <= to; t += step) state = recordActivity(state, t); return state; };
const trip = s => JSON.parse(JSON.stringify(s));
const view = s => ({ stretchStart: s.stretchStart, lastActivity: s.lastActivity, segments: s.segments, breaks: s.breaks });
// A break still running is also written down, as 5 minutes, in the state of the window that did not start it (round 3).
const stretches = s => ({ stretchStart: s.stretchStart, lastActivity: s.lastActivity, segments: s.segments });

describe("a break ends a stretch for good, whichever window merges a stale copy", () => {
  // Both windows saw the stretch 10:00 to 10:52 (52 minutes). Window A takes a break at 10:53 and is back at 10:54.
  const both = () => work(newState(), at(10, 0), at(10, 52));
  const aTookBreak = () => endBreak(startBreak(trip(both()), at(10, 53)), at(10, 54)); // back at 10:54, nothing done yet
  const aBackAtWork = () => work(aTookBreak(), at(10, 54, 30), at(10, 55));

  test("the exact sequence of the review: no prompt at 55 minutes", () => {
    let a = aTookBreak(); // A: break 10:53-10:54, back at work
    let b = trip(both()); // B: still shows the open 52 minute stretch
    b = mergeStates(b, trip(a)); // B merges A's write while its own stretch is open, then writes
    expect(b.breaks).toEqual([{ start: at(10, 53), end: at(10, 54) }]);
    a = mergeStates(a, trip(b)); // A merges B
    expect(nextPrompt(a, at(10, 55, 10))).toBe("none");
    expect(a.stretchStart).toBe(null); // the old stretch stays ended
    expect(a.segments).toEqual([{ start: at(10, 0), end: at(10, 52) }]);
    expect(nextPrompt(b, at(10, 55, 10))).toBe("none");
  });

  test("the same, when window A has already worked again after its break", () => {
    let a = aBackAtWork();
    const b = mergeStates(trip(both()), trip(a));
    a = mergeStates(a, trip(b));
    expect(nextPrompt(a, at(10, 55, 10))).toBe("none");
    expect(a.stretchStart).toBe(at(10, 54, 30)); // A's new stretch, not the old one
  });

  test("the mirror: window B takes the break", () => {
    const b = aTookBreak();
    let a = trip(both());
    a = mergeStates(a, trip(b));
    const b2 = mergeStates(b, trip(a));
    for (const s of [a, b2]) {
      expect(nextPrompt(s, at(10, 55, 10))).toBe("none");
      expect(s.segments).toEqual([{ start: at(10, 0), end: at(10, 52) }]);
    }
  });

  test("work in the other window during the break is kept and does not start a prompt", () => {
    const a = endBreak(startBreak(trip(both()), at(10, 53)), at(10, 54)); // A is on its break, then idle
    const b = work(trip(both()), at(10, 53), at(10, 57)); // B kept working through A's break
    const m = mergeStates(a, trip(b));
    expect(m.segments).toEqual([{ start: at(10, 0), end: at(10, 53) }]); // the work before the break
    expect(m.stretchStart).toBe(at(10, 53)); // the work after it: nothing is lost
    expect(m.lastActivity).toBe(at(10, 57));
    expect(nextPrompt(m, at(10, 57, 10))).toBe("none"); // 4 minutes of stretch, not 57
  });

  test("a break in progress in the other window also ends a stretch that stopped before it", () => {
    const a = startBreak(trip(both()), at(10, 53)); // A is on a break right now
    const b = trip(both());
    const m = mergeStates(b, trip(a));
    expect(m.lastActivity).toBe(null);
    expect(m.segments).toEqual([{ start: at(10, 0), end: at(10, 52) }]);
  });

  test("a break long before the stretch does not touch it", () => {
    let a = work(newState(), at(8, 0), at(8, 30));
    a = endBreak(startBreak(a, at(8, 31)), at(8, 36));
    const b = work(newState(), at(10, 0), at(10, 52));
    const m = mergeStates(a, b);
    expect([m.stretchStart, m.lastActivity]).toEqual([at(10, 0), at(10, 52)]);
  });

  test("merging in either order gives the same stretches and breaks", () => {
    const cases = [
      [aTookBreak(), trip(both())],
      [endBreak(startBreak(trip(both()), at(10, 53)), at(10, 54)), work(trip(both()), at(10, 53), at(10, 57))],
      [startBreak(trip(both()), at(10, 53)), trip(both())],
      [work(newState(), at(9, 0), at(9, 40)), work(newState(), at(9, 20), at(10, 0))],
    ];
    for (const [x, y] of cases) {
      const xy = mergeStates(x, y);
      const yx = mergeStates(y, x);
      const running = Boolean(x.onBreak || y.onBreak);
      expect(running ? stretches(xy) : view(xy)).toEqual(running ? stretches(yx) : view(yx));
      expect(view(mergeStates(xy, y))).toEqual(view(xy)); // and again
    }
  });

  test("the merged state still survives a JSON round trip", () => {
    const m = mergeStates(aTookBreak(), trip(both()));
    expect(normalize(trip(m))).toEqual(m);
  });
});

describe("tab records after a merge", () => {
  const rec = o => ({ id: "tb1", space: "sp1", name: "tb1", firstSeen: 100, preexisting: false, sessions: {}, unresolved: [], pending: 0, closedAt: null, ...o });
  const NOW = Date.UTC(2026, 11, 16, 12);

  test("a record cleaned up in this window does not come back from the other window", () => {
    const old = rec({ id: "tb9", closedAt: NOW - CLEAN_AFTER - 1 });
    const m = mergeTabs({ tb1: rec({}) }, { tb1: rec({}), tb9: old }, NOW);
    expect(Object.keys(m)).toEqual(["tb1"]);
  });

  test("the 30 day rule also holds for our own old record, and a record closed 29 days ago stays", () => {
    const m = mergeTabs({ tb8: rec({ id: "tb8", closedAt: NOW - CLEAN_AFTER - 5 }), tb7: rec({ id: "tb7", closedAt: NOW - 29 * DAY }) }, { tb1: rec({}) }, NOW);
    expect(Object.keys(m).sort()).toEqual(["tb1", "tb7"]);
  });

  test("with no clock given nothing is cleaned (older callers)", () => {
    expect(Object.keys(mergeTabs({}, { tb9: rec({ id: "tb9", closedAt: 1 }) }))).toEqual(["tb9"]);
  });

  test("the session cap applies to a merge too, keeping the newest", () => {
    const many = (from, n) => Object.fromEntries(Array.from({ length: n }, (_, i) => [`s-${from + i}`, { kind: "claude", seen: from + i }]));
    const m = mergeTabs({ tb1: rec({ sessions: many(0, 150) }) }, { tb1: rec({ sessions: many(100, 150) }) }, NOW);
    const ids = Object.keys(m.tb1.sessions);
    expect(MAX_SESSIONS).toBe(200);
    expect(ids.length).toBe(200);
    expect(ids).toContain("s-249");
    expect(ids).not.toContain("s-0");
    expect(ids).not.toContain("s-49");
    expect(ids).toContain("s-50");
  });
});

describe("agents nobody has looked at yet", () => {
  const NOW = Date.UTC(2026, 11, 16, 12);
  const scan = agents => ({ first: false, tabs: [{ id: "tb1", space: "sp1", name: "tb1" }], agents });

  test("the tab record counts them as pending until a look has finished", () => {
    let r = updateTabs({}, scan([{ tab: "tb1", address: "t1", name: "Codex", sessions: null }, { tab: "tb1", address: "t2", name: "AGY", sessions: null }]), NOW).records;
    expect(r.tb1.pending).toBe(2);
    expect(r.tb1.unresolved).toEqual([]);
    r = updateTabs(r, scan([{ tab: "tb1", address: "t1", name: "Codex", sessions: [] }, { tab: "tb1", address: "t2", name: "AGY", sessions: null }]), NOW + 1).records;
    expect(r.tb1.pending).toBe(1);
    expect(r.tb1.unresolved).toEqual(["Codex"]);
    r = updateTabs(r, scan([{ tab: "tb1", address: "t1", name: "Codex", sessions: [] }, { tab: "tb1", address: "t2", name: "AGY", sessions: [] }]), NOW + 2).records;
    expect(r.tb1.pending).toBe(0);
  });

  test("nothing changes when the same scan comes again", () => {
    const s = scan([{ tab: "tb1", address: "t1", name: "Codex", sessions: null }]);
    const a = updateTabs({}, s, NOW);
    expect(updateTabs(a.records, s, NOW + 1).records).toBe(a.records);
  });

  test("Worker Runs says Loading, not 0, until the first look has finished", () => {
    const empty = { runs: 0, new_tokens: null, cache_pct: null, paid_usd: null, paid_partial: false, rows: [] };
    expect(figuresOf(empty, { pending: 1 })[0]).toEqual({ value: "Loading", label: "Worker Runs", tone: "missing", note: null });
    expect(figuresOf(empty, { pending: 1, unresolved: 1 })[0].value).toBe("Loading");
    expect(figuresOf(empty, { pending: 0 })[0].value).toBe("0");
    expect(figuresOf({ ...empty, runs: 4 }, { pending: 1 })[0].value).toBe("4"); // a lower bound, the note says so
  });
});
