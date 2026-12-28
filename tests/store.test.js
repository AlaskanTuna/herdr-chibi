import { describe, expect, test } from "bun:test";
import { OLD_KEY, keysFor, migrateOld, shouldMerge, stamp } from "../mods/chibi-rest/store.js";

describe("shared keys", () => {
  test("timer state and tab records have their own keys, test data too", () => {
    expect(keysFor(false)).toEqual({ timer: "chibi.rest.timer", tabs: "chibi.rest.tabs" });
    expect(keysFor(true)).toEqual({ timer: "chibi.rest.timer.fixture", tabs: "chibi.rest.tabs.fixture" });
    expect(OLD_KEY).toBe("chibi.rest");
  });

  test("the old combined value is split once and never overwrites a newer one", () => {
    const old = { state: { v: 1 }, tabs: { tb1: { id: "tb1" } }, updated: 77 };
    const m = migrateOld(old, null, null);
    expect(m.timer).toEqual({ state: { v: 1 }, updated: 77, writer: "migration" });
    expect(m.tabs).toEqual({ tabs: { tb1: { id: "tb1" } }, updated: 77, writer: "migration" });
    expect(m.drop).toBe(true);
    const keep = migrateOld(old, { state: { v: 1, snoozeUntil: 5 }, updated: 90, writer: "h1" }, null);
    expect(keep.timer).toBe(null);
    expect(keep.tabs).not.toBe(null);
  });

  test("nothing to migrate when the old key is empty or damaged", () => {
    expect(migrateOld(undefined, null, null)).toEqual({ timer: null, tabs: null, drop: false });
    expect(migrateOld("x", null, null)).toEqual({ timer: null, tabs: null, drop: true });
    expect(migrateOld({ state: 5, tabs: [] }, null, null)).toEqual({ timer: null, tabs: null, drop: true });
  });

  test("another window's write is merged once, our own never", () => {
    const mine = { updated: 5, writer: "me" };
    expect(shouldMerge(mine, "me", stamp(mine))).toBe(false);
    const theirs = { updated: 6, writer: "other" };
    expect(shouldMerge(theirs, "me", stamp(mine))).toBe(true);
    expect(shouldMerge(theirs, "me", stamp(theirs))).toBe(false); // already seen
    expect(shouldMerge(null, "me", "")).toBe(false);
  });
});
