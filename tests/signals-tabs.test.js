import { describe, expect, test } from "bun:test";
import { activityBetween, snapshotOf } from "../mods/chibi-rest/signals.js";
import { CLEAN_AFTER, tabSince, updateTabs } from "../mods/chibi-rest/tabs.js";

const DAY = 24 * 3600 * 1000;
const focus = (pane, extra = {}) => ({ space: "sp1", tab: "tb1", pane, terminal: "t1", ...extra });
const snap = (f, agents = []) => snapshotOf(f, agents.map(([address, status]) => ({ address, status })));

describe("activity signals", () => {
  test("the first look only seeds: nothing counts", () => {
    expect(activityBetween(null, snap(focus("p1"), [["t1", "working"]]), true)).toBe(false);
  });

  test("a pane, tab or space focus change counts while the window is active", () => {
    const a = snap(focus("p1"));
    expect(activityBetween(a, snap(focus("p2")), true)).toBe(true);
    expect(activityBetween(a, snap(focus("p1", { tab: "tb2" })), true)).toBe(true);
    expect(activityBetween(a, snap(focus("p1", { space: "sp2" })), true)).toBe(true);
    expect(activityBetween(a, snap(focus("p1")), true)).toBe(false);
  });

  test("nothing counts while the window is not in use", () => {
    expect(activityBetween(snap(focus("p1")), snap(focus("p2")), false)).toBe(false);
    expect(activityBetween(snap(focus("p1"), [["t1", "idle"]]), snap(focus("p1"), [["t1", "working"]]), false)).toBe(false);
  });

  test("an agent going from idle, done or blocked to working counts", () => {
    for (const from of ["idle", "done", "blocked"])
      expect(activityBetween(snap(focus("p1"), [["t1", from]]), snap(focus("p1"), [["t1", "working"]]), true)).toBe(true);
  });

  test("an agent that keeps working, or stops, does not count", () => {
    const f = focus("p1");
    expect(activityBetween(snap(f, [["t1", "working"]]), snap(f, [["t1", "working"]]), true)).toBe(false);
    expect(activityBetween(snap(f, [["t1", "working"]]), snap(f, [["t1", "done"]]), true)).toBe(false);
    expect(activityBetween(snap(f, [["t1", "working"]]), snap(f, [["t1", "blocked"]]), true)).toBe(false);
  });

  test("an agent that started working while you were away is not a new prompt when you return", () => {
    const f = focus("p1");
    const away = snap(f, [["t1", "idle"]]);
    const working = snap(f, [["t1", "working"]]);
    expect(activityBetween(away, working, false)).toBe(false); // seen while away
    expect(activityBetween(working, working, true)).toBe(false); // still working when you come back
  });

  test("a new agent that starts working counts", () => {
    const f = focus("p1");
    expect(activityBetween(snap(f, []), snap(f, [["t2", "working"]]), true)).toBe(true);
  });

  test("losing focus (nothing focused) is not activity", () => {
    expect(activityBetween(snap(focus("p1")), snap(null), true)).toBe(false);
  });

  test("the snapshot holds no typed text", () => {
    expect(Object.keys(snap(focus("p1"), [["t1", "idle"]])).sort()).toEqual(["focus", "status"]);
  });
});

const NOW = Date.UTC(2026, 11, 16, 12, 0, 0);
const scan = (tabs, agents = [], first = false) => ({ first, tabs, agents });
const T = (id, name = id) => ({ id, space: "sp1", name });

describe("tab records", () => {
  test("a new tab gets its creation time when first seen", () => {
    const { records } = updateTabs({}, scan([T("tb1", "Fix Login")]), NOW);
    expect(records.tb1).toMatchObject({ id: "tb1", name: "Fix Login", firstSeen: NOW, preexisting: false, closedAt: null, sessions: {} });
  });

  test("tabs that were there when the mod first ran are marked older", () => {
    const { records } = updateTabs({}, scan([T("tb1")], [], true), NOW);
    expect(records.tb1.preexisting).toBe(true);
  });

  test("a record keeps its first time and picks up the new name", () => {
    let r = updateTabs({}, scan([T("tb1", "1")]), NOW).records;
    r = updateTabs(r, scan([T("tb1", "Fix Login")]), NOW + 5000).records;
    expect(r.tb1.firstSeen).toBe(NOW);
    expect(r.tb1.name).toBe("Fix Login");
  });

  test("session ids of agents are kept, including after the agent closes", () => {
    const agent = (sessions, name = "Claude Code") => ({ tab: "tb1", address: "t1", name, sessions });
    let r = updateTabs({}, scan([T("tb1")], [agent([{ id: "s-1", kind: "claude" }])]), NOW).records;
    r = updateTabs(r, scan([T("tb1")], [agent([{ id: "s-2", kind: "claude" }])]), NOW + 1000).records; // /clear
    r = updateTabs(r, scan([T("tb1")], []), NOW + 2000).records; // the agent closed
    expect(Object.keys(r.tb1.sessions)).toEqual(["s-1", "s-2"]);
    expect(r.tb1.sessions["s-1"]).toEqual({ kind: "claude", seen: NOW });
  });

  test("an agent with no session id found is named, not guessed", () => {
    const r = updateTabs({}, scan([T("tb1")], [{ tab: "tb1", address: "t1", name: "Codex", sessions: [] },
      { tab: "tb1", address: "t2", name: "AGY", sessions: null }]), NOW).records;
    expect(r.tb1.sessions).toEqual({});
    expect(r.tb1.unresolved).toEqual(["Codex"]); // t2 has not been looked at yet: not claimed missing
  });

  test("the unresolved list follows the live agents", () => {
    let r = updateTabs({}, scan([T("tb1")], [{ tab: "tb1", address: "t1", name: "Codex", sessions: [] }]), NOW).records;
    r = updateTabs(r, scan([T("tb1")], [{ tab: "tb1", address: "t1", name: "Codex", sessions: [{ id: "k-1", kind: "codex" }] }]), NOW + 1).records;
    expect(r.tb1.unresolved).toEqual([]);
    expect(Object.keys(r.tb1.sessions)).toEqual(["k-1"]);
  });

  test("a closed tab keeps its record for 30 days, then it goes", () => {
    let r = updateTabs({}, scan([T("tb1")]), NOW).records;
    r = updateTabs(r, scan([]), NOW + DAY).records;
    expect(r.tb1.closedAt).toBe(NOW + DAY);
    r = updateTabs(r, scan([]), NOW + DAY + CLEAN_AFTER).records;
    expect(r.tb1).toBeDefined(); // exactly 30 days
    r = updateTabs(r, scan([]), NOW + DAY + CLEAN_AFTER + 1).records;
    expect(r.tb1).toBeUndefined();
  });

  test("a tab that comes back is open again", () => {
    let r = updateTabs({}, scan([T("tb1")]), NOW).records;
    r = updateTabs(r, scan([]), NOW + 1000).records;
    r = updateTabs(r, scan([T("tb1")]), NOW + 2000).records;
    expect(r.tb1.closedAt).toBe(null);
  });

  test("reports whether anything changed", () => {
    const a = updateTabs({}, scan([T("tb1")]), NOW);
    expect(a.changed).toBe(true);
    expect(updateTabs(a.records, scan([T("tb1")]), NOW + 1000).changed).toBe(false);
  });

  test("a damaged saved record is ignored", () => {
    const { records } = updateTabs({ tb1: 5, tb2: { id: "tb2" }, tb3: null }, scan([T("tb1")]), NOW);
    expect(Object.keys(records)).toEqual(["tb1"]);
  });
});

describe("since", () => {
  test("a tab made while the mod ran: its creation time", () => {
    expect(tabSince({ firstSeen: 1000, preexisting: false }, "2026-12-10T10:00:00.000Z")).toBe(1000);
  });

  test("an older tab: the first message of its known sessions", () => {
    expect(tabSince({ firstSeen: NOW, preexisting: true }, "2026-12-10T10:00:00.000Z")).toBe(Date.UTC(2026, 11, 10, 10));
  });

  test("an older tab with no known session: when it was first seen", () => {
    expect(tabSince({ firstSeen: NOW, preexisting: true }, null)).toBe(NOW);
    expect(tabSince({ firstSeen: NOW, preexisting: true }, "not a time")).toBe(NOW);
  });
});
