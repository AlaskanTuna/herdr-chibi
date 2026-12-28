import { describe, expect, test } from "bun:test";
import { figuresOf } from "../mods/chibi-stats/format.js";
import { afterFailedWrite, parseLock } from "../mods/chibi-rest/lock.js";
import { BACKOFF, FOUND_EVERY, agentKey, lookupDue, noteLookup } from "../mods/chibi-rest/lookups.js";
import { mergeTabs, updateTabs } from "../mods/chibi-rest/tabs.js";

const NOW = Date.UTC(2026, 11, 16, 12);
const scan = (tabs, agents = [], first = false) => ({ first, tabs, agents });
const T = (id, name = id) => ({ id, space: "sp1", name });
const deepFreeze = o => { if (o && typeof o === "object" && !Object.isFrozen(o)) { Object.freeze(o); Object.values(o).forEach(deepFreeze); } return o; };

describe("updateTabs copies only what changes", () => {
  test("an unchanged scan returns the very same records", () => {
    const first = updateTabs({}, scan([T("tb1"), T("tb2")]), NOW).records;
    const again = updateTabs(deepFreeze(first), scan([T("tb1"), T("tb2")]), NOW + 1000);
    expect(again.changed).toBe(false);
    expect(again.records).toBe(first);
  });

  test("a change copies that record and keeps the others", () => {
    const first = deepFreeze(updateTabs({}, scan([T("tb1"), T("tb2")]), NOW).records);
    const next = updateTabs(first, scan([T("tb1", "Renamed"), T("tb2")]), NOW + 1000);
    expect(next.changed).toBe(true);
    expect(next.records.tb1).not.toBe(first.tb1);
    expect(next.records.tb2).toBe(first.tb2);
    expect(first.tb1.name).toBe("tb1"); // the input was not touched
  });

  test("a new session is a change; seeing it again is not", () => {
    const agent = { tab: "tb1", address: "t1", name: "Claude Code", sessions: [{ id: "s-1", kind: "claude" }] };
    const a = updateTabs({}, scan([T("tb1")], [agent]), NOW);
    const b = updateTabs(deepFreeze(a.records), scan([T("tb1")], [agent]), NOW + 1);
    expect(b.records).toBe(a.records);
  });
});

describe("two windows' tab records", () => {
  const rec = (o) => ({ id: "tb1", space: "sp1", name: "tb1", firstSeen: 100, preexisting: false, sessions: {}, unresolved: [], closedAt: null, ...o });

  test("every tab and every session id is kept", () => {
    const a = { tb1: rec({ sessions: { "s-1": { kind: "claude", seen: 5 } } }) };
    const b = { tb1: rec({ sessions: { "s-2": { kind: "claude", seen: 9 }, "s-1": { kind: "claude", seen: 3 } } }), tb2: rec({ id: "tb2" }) };
    const m = mergeTabs(a, b);
    expect(Object.keys(m).sort()).toEqual(["tb1", "tb2"]);
    expect(Object.keys(m.tb1.sessions).sort()).toEqual(["s-1", "s-2"]);
    expect(m.tb1.sessions["s-1"].seen).toBe(3);
  });

  test("the earlier first sighting decides when the tab began", () => {
    const m = mergeTabs({ tb1: rec({ firstSeen: 500, preexisting: false }) }, { tb1: rec({ firstSeen: 100, preexisting: true }) });
    expect(m.tb1).toMatchObject({ firstSeen: 100, preexisting: true });
  });

  test("open in either window means open; this window's name and unresolved list win", () => {
    const m = mergeTabs({ tb1: rec({ closedAt: 7, name: "Mine", unresolved: ["Codex"] }) }, { tb1: rec({ closedAt: null, name: "Theirs" }) });
    expect(m.tb1).toMatchObject({ closedAt: null, name: "Mine", unresolved: ["Codex"] });
    expect(mergeTabs({ tb1: rec({ closedAt: 7 }) }, { tb1: rec({ closedAt: 9 }) }).tb1.closedAt).toBe(9);
  });

  test("merging the same records gives the same object back, and a damaged one is dropped", () => {
    const a = { tb1: rec({}) };
    expect(mergeTabs(a, a)).toBe(a);
    expect(Object.keys(mergeTabs(a, { tb9: 5, tb8: null }))).toEqual(["tb1"]);
  });
});

describe("the first lock file", () => {
  const NOWL = 1_000_000;
  test("a failed create is a loss unless the file now says the lock is mine", () => {
    expect(afterFailedWrite(JSON.stringify({ holder: "other", until: NOWL + 50_000 }), "me", NOWL)).toBe(false);
    expect(afterFailedWrite(JSON.stringify({ holder: "me", until: NOWL + 50_000 }), "me", NOWL)).toBe(true);
    expect(afterFailedWrite(JSON.stringify({ holder: "other", until: NOWL - 1 }), "me", NOWL)).toBe(false); // try again next second
  });

  test("a file that still cannot be read or made means there is no lock to lose", () => {
    expect(afterFailedWrite(null, "me", NOWL)).toBe(true);
  });

  test("an unreadable file is a free lock for parseLock", () => {
    expect(parseLock("{").holder).toBe(null);
  });
});

describe("looking for session ids: back off, per agent", () => {
  const key = agentKey(4242, "claude");

  test("the key changes with the process and the program", () => {
    expect(agentKey(4242, "claude")).toBe(key);
    expect(agentKey(4243, "claude")).not.toBe(key);
    expect(agentKey(4242, "codex")).not.toBe(key);
    expect(agentKey(undefined, "claude")).toBe(null);
  });

  test("nobody asked yet: ask", () => {
    expect(lookupDue(undefined, key, NOW)).toBe(true);
  });

  test("an agent that does not resolve is asked after 8 s, then 30 s, then every 5 minutes", () => {
    expect(BACKOFF).toEqual([8_000, 30_000, 300_000]);
    let e = noteLookup(undefined, key, false, NOW);
    expect(lookupDue(e, key, NOW + 7_999)).toBe(false);
    expect(lookupDue(e, key, NOW + 8_000)).toBe(true);
    e = noteLookup(e, key, false, NOW + 8_000);
    expect(lookupDue(e, key, NOW + 8_000 + 29_999)).toBe(false);
    expect(lookupDue(e, key, NOW + 8_000 + 30_000)).toBe(true);
    e = noteLookup(e, key, false, NOW + 38_000);
    expect(lookupDue(e, key, NOW + 38_000 + 299_999)).toBe(false);
    expect(lookupDue(e, key, NOW + 38_000 + 300_000)).toBe(true);
    e = noteLookup(e, key, false, NOW + 338_000);
    expect(lookupDue(e, key, NOW + 338_000 + 299_999)).toBe(false); // it stays at 5 minutes
  });

  test("a day of an unresolved agent costs a few hundred lookups, not thousands", () => {
    let e;
    let n = 0;
    for (let t = 0; t < 24 * 3600 * 1000; t += 1000) {
      if (lookupDue(e, key, NOW + t)) { n++; e = noteLookup(e, key, false, NOW + t); }
    }
    expect(n).toBeLessThan(300);
    expect(n).toBeGreaterThan(280);
  });

  test("a resolved agent is checked once a minute, and starts again from 8 s if it loses its answer", () => {
    let e = noteLookup(undefined, key, true, NOW);
    expect(FOUND_EVERY).toBe(60_000);
    expect(lookupDue(e, key, NOW + 59_999)).toBe(false);
    expect(lookupDue(e, key, NOW + 60_000)).toBe(true);
    e = noteLookup(e, key, false, NOW + 60_000);
    expect(lookupDue(e, key, NOW + 60_000 + 8_000)).toBe(true);
  });

  test("an agent that does not resolve is asked again at once when its status changes (a Codex thread exists from its first message)", () => {
    let e = noteLookup(undefined, key, false, NOW, "idle");
    e = noteLookup(e, key, false, NOW + 38_000, "idle");
    expect(lookupDue(e, key, NOW + 41_000, "idle")).toBe(false);
    expect(lookupDue(e, key, NOW + 41_000, "working")).toBe(true);
    expect(lookupDue(e, key, NOW + 39_000, "working")).toBe(false); // not oftener than every 3 s
    e = noteLookup(e, key, false, NOW + 41_000, "working");
    expect(lookupDue(e, key, NOW + 42_000, "working")).toBe(false);
    expect(lookupDue(e, key, NOW + 45_000, "done")).toBe(true);
    expect(lookupDue(e, key, NOW + 45_000)).toBe(false); // no status given: as before
  });

  test("a status change does not make an agent whose session is known ask more often", () => {
    const e = noteLookup(undefined, key, true, NOW, "idle");
    expect(lookupDue(e, key, NOW + 5_000, "working")).toBe(false);
  });

  test("a new process or program resets the back off", () => {
    let e;
    for (let i = 0; i < 5; i++) e = noteLookup(e, key, false, NOW + i);
    expect(lookupDue(e, key, NOW + 10)).toBe(false);
    expect(lookupDue(e, agentKey(9999, "claude"), NOW + 10)).toBe(true);
    expect(noteLookup(e, agentKey(9999, "claude"), false, NOW + 10).tries).toBe(1);
  });
});

describe("Worker Runs with agents that could not be read", () => {
  const empty = { runs: 0, new_tokens: null, cache_pct: null, paid_usd: null, paid_partial: false, rows: [] };
  test("zero runs with unresolved agents is Not Reported", () => {
    expect(figuresOf(empty, { unresolved: 1 })[0]).toMatchObject({ value: "Not Reported", tone: "missing" });
  });
  test("zero runs with everything resolved is a real zero", () => {
    expect(figuresOf(empty, { unresolved: 0 })[0]).toMatchObject({ value: "0", tone: "plain" });
    expect(figuresOf(empty)[0].value).toBe("0");
  });
  test("some runs with unresolved agents keeps the number (the note says it is a lower bound)", () => {
    expect(figuresOf({ ...empty, runs: 3 }, { unresolved: 2 })[0].value).toBe("3");
  });
});
