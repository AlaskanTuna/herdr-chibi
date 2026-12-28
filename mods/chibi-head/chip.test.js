import { describe, expect, test } from "bun:test";
import { CHIP_ROOM, paneChip } from "./logic.js";

describe("paneChip: the header's P number", () => {
  const live = ["a", "b", "c"];
  test("a tab with two or more panes shows the pane's number", () => {
    expect(paneChip("a", ["c", "a", "b"], live)).toBe("P2");
    expect(paneChip("c", ["c", "a", "b"], live)).toBe("P1");
    expect(paneChip("b", ["c", "a", "b"], live)).toBe("P3");
  });
  test("a tab with one pane shows none", () => {
    expect(paneChip("a", ["a"], ["a"])).toBeNull();
    expect(paneChip("a", undefined, ["a"])).toBeNull();
  });
  test("closing a pane renumbers without gaps, before the order is refreshed", () => {
    expect(paneChip("c", ["a", "b", "c"], ["a", "c"])).toBe("P2");
  });
  test("a pane the order does not know yet is numbered last, as the sidebar numbers it", () => {
    expect(paneChip("x", ["a", "b"], ["a", "b", "x"])).toBe("P3");
  });
  test("a pane that is not in the tab shows none", () => {
    expect(paneChip("z", ["a", "b"], ["a", "b"])).toBeNull();
  });
  test("no order known: the app's own order", () => {
    expect(paneChip("b", null, ["a", "b"])).toBe("P2");
  });
  test("ten or more panes still read P10", () => {
    const ids = Array.from({ length: 12 }, (_, i) => `p${i}`);
    expect(paneChip("p9", ids, ids)).toBe("P10");
  });
});

test("the chip takes a fixed room in the header", () => {
  expect(CHIP_ROOM).toBeGreaterThan(20);
  expect(CHIP_ROOM).toBeLessThan(50);
});
