import { describe, expect, test } from "bun:test";
import { CLEAN_AFTER, MAX_TERMINALS, liveTerminals, mergeTabs, updateTabs } from "../mods/chibi-rest/tabs.js";
import { tabTerminals } from "../mods/chibi-stats/format.js";

const T0 = 1_000_000_000_000;
const tabs = ["a", "b"].map(id => ({ id, space: "s", name: id }));
const live = (...items) => items.map(([tab, address, created]) => ({ tab, address, created }));
const scan = (terminals, extra = {}) => ({ first: false, tabs, agents: [], terminals, ...extra });

describe("the tab record keeps the terminals of its panes", () => {
  test("a live terminal is recorded with its created time", () => {
    const { records } = updateTabs({}, scan(live(["a", "t1", 111], ["a", "t2", 222])), T0);
    expect(records.a.terminals).toEqual({ t1: { created: 111, seen: T0 }, t2: { created: 222, seen: T0 } });
    expect(records.b.terminals).toEqual({});
  });
  test("a closed pane's terminal stays in the record", () => {
    const first = updateTabs({}, scan(live(["a", "t1", 111])), T0).records;
    const later = updateTabs(first, scan([]), T0 + 60_000).records;
    expect(later.a.terminals.t1).toEqual({ created: 111, seen: T0 });
  });
  test("a terminal address that comes back with another created time is a new terminal", () => {
    const first = updateTabs({}, scan(live(["a", "t1", 111])), T0).records;
    const again = updateTabs(first, scan(live(["a", "t1", 999])), T0 + 1000).records;
    expect(again.a.terminals.t1).toEqual({ created: 999, seen: T0 + 1000 });
  });
  test("a terminal that is now live in another tab leaves the old tab's record: no run is in two tabs", () => {
    const first = updateTabs({}, scan(live(["a", "t1", 111])), T0).records;
    const moved = updateTabs(first, scan(live(["b", "t1", 111])), T0 + 1000).records;
    expect(moved.a.terminals).toEqual({});
    expect(moved.b.terminals.t1).toEqual({ created: 111, seen: T0 + 1000 });
  });
  test("with no change the same object comes back, and the input is never modified", () => {
    const first = updateTabs({}, scan(live(["a", "t1", 111])), T0).records;
    const frozen = JSON.parse(JSON.stringify(first));
    const r = updateTabs(first, scan(live(["a", "t1", 111])), T0);
    expect(r.records).toBe(first);
    expect(r.changed).toBe(false);
    updateTabs(first, scan(live(["b", "t1", 111])), T0 + 5);
    expect(first).toEqual(frozen);
  });
  test("the count is capped, newest kept", () => {
    const many = Array.from({ length: MAX_TERMINALS + 30 }, (_, i) => ["a", `t${i}`, i]);
    let rec = updateTabs({}, scan(live(...many.slice(0, MAX_TERMINALS))), T0).records;
    rec = updateTabs(rec, scan(live(...many.slice(MAX_TERMINALS))), T0 + 1000).records;
    expect(Object.keys(rec.a.terminals).length).toBe(MAX_TERMINALS);
    expect(rec.a.terminals[`t${MAX_TERMINALS + 29}`]).toBeDefined(); // the newest are there
  });
  test("a record from before this field loads and gets it", () => {
    const old = { a: { id: "a", space: "s", name: "a", firstSeen: T0 - 5, preexisting: false, sessions: { x: { kind: "claude", seen: T0 - 5 } }, unresolved: [], pending: 0, pendingNames: [], closedAt: null } };
    const r = updateTabs(old, scan(live(["a", "t1", 111])), T0).records;
    expect(r.a.terminals.t1).toEqual({ created: 111, seen: T0 });
    expect(r.a.sessions.x).toBeDefined();
    expect(updateTabs(old, scan([]), T0).records.a.name).toBe("a"); // no terminals in the scan: still fine
  });
  test("a closed tab's record, with its terminals, goes after 30 days like the rest", () => {
    const first = updateTabs({}, scan(live(["a", "t1", 111])), T0).records;
    const closed = updateTabs(first, { first: false, tabs: [tabs[1]], agents: [], terminals: [] }, T0 + 10).records;
    expect(closed.a.closedAt).toBe(T0 + 10);
    const gone = updateTabs(closed, { first: false, tabs: [tabs[1]], agents: [], terminals: [] }, T0 + 10 + CLEAN_AFTER + 1).records;
    expect(gone.a).toBeUndefined();
  });
});

describe("merging records of two windows", () => {
  const rec = (terminals, extra = {}) => ({ id: "a", space: "s", name: "a", firstSeen: T0, preexisting: false, sessions: {}, unresolved: [], pending: 0, pendingNames: [], closedAt: null, terminals, ...extra });
  test("the union of terminals", () => {
    const m = mergeTabs({ a: rec({ t1: { created: 1, seen: 5 } }) }, { a: rec({ t2: { created: 2, seen: 6 } }) });
    expect(Object.keys(m.a.terminals).sort()).toEqual(["t1", "t2"]);
  });
  test("a record without the field merges with one that has it", () => {
    const { terminals: _t, ...old } = rec({});
    expect(mergeTabs({ a: old }, { a: rec({ t2: { created: 2, seen: 6 } }) }).a.terminals).toEqual({ t2: { created: 2, seen: 6 } });
    expect(mergeTabs({ a: rec({ t2: { created: 2, seen: 6 } }) }, { a: old }).a.terminals).toEqual({ t2: { created: 2, seen: 6 } });
  });
  test("a terminal in two tabs after a merge stays only where it was seen last", () => {
    const m = mergeTabs({ a: rec({ t1: { created: 1, seen: 5 } }), b: { ...rec({}), id: "b" } }, { a: rec({}), b: { ...rec({ t1: { created: 1, seen: 9 } }), id: "b" } });
    expect(m.a.terminals).toEqual({});
    expect(m.b.terminals.t1.seen).toBe(9);
  });
  test("the cap holds after a merge", () => {
    const a = Object.fromEntries(Array.from({ length: MAX_TERMINALS }, (_, i) => [`x${i}`, { created: i, seen: i }]));
    const b = Object.fromEntries(Array.from({ length: 50 }, (_, i) => [`y${i}`, { created: i, seen: 10_000 + i }]));
    const m = mergeTabs({ a: rec(a) }, { a: rec(b) });
    expect(Object.keys(m.a.terminals).length).toBe(MAX_TERMINALS);
    expect(m.a.terminals.y49).toBeDefined();
  });
});

describe("tabTerminals for Tab Stats: the record's terminals plus the live ones, none that live in another tab", () => {
  const panes = [
    { pane: "p1", tab: "a", terminal: "t1" },
    { pane: "p2", tab: "b", terminal: "t2" },
    { pane: "p3", tab: "a", terminal: "box/t9" },
  ];
  const terms = [{ address: "t1", created_ms: 100 }, { address: "t2", created_ms: 200 }, { address: "t3", created_ms: 300 }];
  const rec = { terminals: { t1: { created: 100, seen: 1 }, t2: { created: 200, seen: 1 }, t3: { created: 300, seen: 1 } } };
  test("a closed pane's terminal is still counted", () => {
    expect(tabTerminals("a", panes, terms, rec)).toBe("t1:100,t3:300");
  });
  test("one that is live in another tab is not", () => {
    expect(tabTerminals("a", panes, terms, rec).includes("t2")).toBe(false);
    expect(tabTerminals("b", panes, terms, { terminals: {} })).toBe("t2:200");
  });
  test("with no record only the live terminals, as before", () => {
    expect(tabTerminals("a", panes, terms)).toBe("t1:100");
    expect(tabTerminals("a", panes, terms, {})).toBe("t1:100");
  });
  test("a live terminal's own created time wins over an old record (an address that came back)", () => {
    expect(tabTerminals("a", panes, terms, { terminals: { t1: { created: 5, seen: 1 } } })).toBe("t1:100");
  });
  test("a recorded terminal with a bad time is dropped", () => {
    expect(tabTerminals("a", [], [], { terminals: { t5: { created: "soon", seen: 1 }, t6: { created: 60, seen: 1 } } })).toBe("t6:60");
  });
});

describe("liveTerminals: what the host tells updateTabs", () => {
  test("local terminal panes with their created time; mod panes, remote panes and unknown times are left out", () => {
    const panes = [
      { pane: "p1", tab: "a", terminal: "t1" }, { pane: "p2", tab: "a", terminal: null }, { pane: "p3", tab: "b", terminal: "box/t1" },
      { pane: "p4", tab: "b", terminal: "t4" }, { pane: "p5", tab: "b", terminal: "t5" },
    ];
    const terms = [{ address: "t1", created_ms: 11 }, { address: "t4" }, { address: "box/t1", created_ms: 1 }, { address: "t5", created_ms: 55 }];
    expect(liveTerminals(panes, terms)).toEqual([{ tab: "a", address: "t1", created: 11 }, { tab: "b", address: "t5", created: 55 }]);
    expect(liveTerminals(null, null)).toEqual([]);
  });
});
