import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { DOC_REQUEST, docFromReply, paneNumbers, readingOrder, tabOrders } from "./order.js";

const block = id => ({ type: "block", id, content: { terminal: `t-${id}` } });
const row = (children, size) => ({ type: "row", id: `r-${children.length}`, children, ...(size ? { size: { weight: size } } : {}) });
const col = (children, size) => ({ type: "column", id: `c-${children.length}`, children, ...(size ? { size: { weight: size } } : {}) });
const withWeight = (node, weight) => ({ ...node, size: { weight } });
// The tab root is a row holding the first split, as the core writes it.
const tab = child => ({ type: "row", id: "tab", children: [child] });

describe("readingOrder: left to right, then top to bottom", () => {
  test("one pane", () => expect(readingOrder(tab(block("a")))).toEqual(["a"]));
  test("side by side", () => expect(readingOrder(tab(row([block("a"), block("b"), block("c")])))).toEqual(["a", "b", "c"]));
  test("stacked", () => expect(readingOrder(tab(col([block("a"), block("b")])))).toEqual(["a", "b"]));
  test("a tall pane on the left, two on the right: the tree order is the reading order", () => {
    expect(readingOrder(tab(row([block("a"), col([block("b"), block("c")])])))).toEqual(["a", "b", "c"]);
  });
  test("two over one that spans the bottom", () => {
    expect(readingOrder(tab(col([row([block("a"), block("b")]), block("c")])))).toEqual(["a", "b", "c"]);
  });
  test("the left column split in two, one pane on the right: the right one comes before the lower left one", () => {
    // tree order is a, c, b (a over c, then b); the first row reads a, b
    expect(readingOrder(tab(row([col([block("a"), block("c")]), block("b")])))).toEqual(["a", "b", "c"]);
  });
  test("2 by 2 reads as rows", () => {
    const g = tab(col([row([block("a"), block("b")]), row([block("c"), block("d")])]));
    expect(readingOrder(g)).toEqual(["a", "b", "c", "d"]);
  });
  test("two columns that are each split read row by row", () => {
    const g = tab(row([col([block("a"), block("c")]), col([block("b"), block("d")])]));
    expect(readingOrder(g)).toEqual(["a", "b", "c", "d"]);
  });
  test("uneven splits: rows are told apart by their top edge", () => {
    // left column splits at 0.25, right column at 0.75: right top (b) is first row with a; c is second row, d third
    const g = tab(row([col([withWeight(block("a"), 1), withWeight(block("d"), 3)]), col([withWeight(block("b"), 3), withWeight(block("c"), 1)])]));
    expect(readingOrder(g)).toEqual(["a", "b", "d", "c"]);
  });
  test("weights decide the edges, a missing weight is 1", () => {
    const g = tab(row([withWeight(col([block("a"), block("c")]), 1), withWeight(col([block("b"), block("d")]), 1)]));
    expect(readingOrder(g)).toEqual(["a", "b", "c", "d"]);
  });
  test("tops that differ by rounding only are one row", () => {
    const g = tab(row([col([withWeight(block("a"), 0.1 + 0.2), withWeight(block("c"), 0.7)]), col([withWeight(block("b"), 0.3), withWeight(block("d"), 0.7)])]));
    expect(readingOrder(g)).toEqual(["a", "b", "c", "d"]);
  });
  test("bad or missing weights count as 1; unknown containers keep the tree order", () => {
    const g = tab(row([{ ...block("a"), size: { weight: -3 } }, { ...block("b"), size: { weight: "wide" } }, { type: "stack", id: "s", children: [block("c"), block("d")] }]));
    expect(readingOrder(g)).toEqual(["a", "b", "c", "d"]);
  });
  test("junk gives an empty list", () => {
    expect(readingOrder(null)).toEqual([]);
    expect(readingOrder({})).toEqual([]);
    expect(readingOrder({ type: "row", children: "no" })).toEqual([]);
  });
});

describe("the doc", () => {
  const doc = {
    spaces: [
      { id: "s1", tabs: [{ id: "t1", root: tab(row([block("a"), block("b")])) }, { id: "t2", root: tab(block("c")) }] },
      { id: "s2", tabs: [{ id: "t3", root: tab(col([block("d"), block("e")])) }] },
    ],
  };
  test("an order for every tab of every space", () => {
    expect(tabOrders(doc)).toEqual({ t1: ["a", "b"], t2: ["c"], t3: ["d", "e"] });
  });
  test("junk gives nothing", () => {
    expect(tabOrders(null)).toEqual({});
    expect(tabOrders({ spaces: [{ tabs: [{ id: "x" }, null, { root: tab(block("q")) }] }] })).toEqual({ x: [] });
  });
  test("the reply of hc connect: the line with our id, other lines ignored", () => {
    const reply = [JSON.stringify({ jsonrpc: "2.0", method: "event", params: {} }), "noise", JSON.stringify({ jsonrpc: "2.0", id: 1, result: { value: doc, version: 7 } })].join("\n");
    expect(docFromReply(reply)).toEqual(doc);
  });
  test("no value, an error or garbage gives null", () => {
    expect(docFromReply(JSON.stringify({ id: 1, result: { value: null, version: 0 } }))).toBeNull();
    expect(docFromReply(JSON.stringify({ id: 1, error: { message: "x" } }))).toBeNull();
    expect(docFromReply("")).toBeNull();
    expect(docFromReply("{not json")).toBeNull();
  });
  test("the request asks for the app document, one line", () => {
    const r = JSON.parse(DOC_REQUEST);
    expect(r).toEqual({ jsonrpc: "2.0", id: 1, method: "doc.get", params: { name: "herdr-app" } });
    expect(DOC_REQUEST.includes("\n")).toBe(false);
  });
});

describe("paneNumbers", () => {
  test("numbers follow the order, from 1", () => {
    expect(paneNumbers(["a", "b", "c"], ["c", "a", "b"])).toEqual(["a", "b", "c"]);
  });
  test("a closed pane leaves no gap", () => {
    expect(paneNumbers(["a", "b", "c"], ["a", "c"])).toEqual(["a", "c"]);
  });
  test("a pane the order does not know yet goes last, in the app's own order", () => {
    expect(paneNumbers(["a", "b"], ["a", "x", "b", "y"])).toEqual(["a", "b", "x", "y"]);
  });
  test("with no order at all the app's own order is used", () => {
    expect(paneNumbers(undefined, ["p", "q"])).toEqual(["p", "q"]);
    expect(paneNumbers([], ["p", "q"])).toEqual(["p", "q"]);
  });
  test("an id twice in the order counts once", () => {
    expect(paneNumbers(["a", "a", "b"], ["a", "b"])).toEqual(["a", "b"]);
  });
});

test("the sidebar's and the header's copies of order.js are identical", () => {
  expect(readFileSync(`${import.meta.dir}/../chibi-head/order.js`, "utf8")).toBe(readFileSync(`${import.meta.dir}/order.js`, "utf8"));
});
