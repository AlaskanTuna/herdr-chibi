import { describe, expect, test } from "bun:test";
import { familyPanes, helperArgs, helpersOf } from "./order.js";
import { groupWorkers, placeWorkers, rowModels, workerQuery } from "./workers.js";
import { castInput } from "./logic.js";

const PANES = [{ pane: "p1", terminal: "t6" }, { pane: "p2", terminal: "t7" }];
const term = (address, parent, over = {}) => ({ address, parent, state: "live", status: "working", created_ms: 1000, app: "claude-code", program: { key: "claude-code", name: "Claude Code", agent: true }, ...over });
const TERMS = [term("t6", null), term("t7", null), term("t11", "t6", { name: "verifier" }), term("t12", "t11"), term("t13", "t7", { status: "idle" }),
  term("t14", "t7", { state: "finished" }), term("t15", "t7", { program: { key: "bash", name: "bash", agent: false } }), term("t16", "t99"), term("t17", "t17"), term("m/t2", "t6")];

describe("helpers: agents an agent started in terminals of their own", () => {
  test("only live, busy, local agents below a pane of this tab", () => {
    expect(helpersOf(TERMS, PANES).map(h => [h.helper, h.pane, h.label])).toEqual([["t11", "p1", "Claude Code"], ["t12", "p1", "Claude Code"]]);
  });
  test("a helper that asks something is kept and marked", () => {
    const [h] = helpersOf([term("t6", null), term("t11", "t6", { status: "blocked" })], PANES);
    expect(h.status).toBe("blocked");
    const [g] = groupWorkers([{ ...h, number: 1 }], 61_000);
    expect(rowModels([g], new Set())[0]).toMatchObject({ name: "Claude Code", needs: true, peek: "t11", age: "1m", chips: [{ number: 1, pane: "p1" }] });
    expect(castInput([], [h], []) [0]).toMatchObject({ status: "blocked", kind: "worker" });
  });
  test("odd lists and loops give nothing", () => {
    expect(helpersOf(null, PANES)).toEqual([]);
    expect(helpersOf([term("a", "b"), term("b", "a")], PANES)).toEqual([]);
  });
  test("a fanout job that a helper started belongs to the pane above it", () => {
    const family = familyPanes(PANES, TERMS);
    expect(family.filter(p => p.pane === "p1").map(p => p.terminal)).toEqual(["t6", "t11", "t12"]);
    expect(workerQuery(family, TERMS, {}).terminals).toContain("t12:1000");
    expect(placeWorkers([{ model: "muse-ember-1.1", terminal: "t12" }], family, ["p1", "p2"], {})[0].number).toBe(1);
  });
  test("several helpers are one group; each opens its own terminal", () => {
    const placed = helpersOf(TERMS, PANES).map(h => ({ ...h, number: 1 }));
    const rows = rowModels(groupWorkers(placed, 2000), new Set(["Helper Claude Code"]));
    expect(rows.map(r => [r.kind, r.title, r.peek])).toEqual([["group", "Claude Code ×2", undefined], ["member", "Claude Code", "t11"], ["member", "Claude Code", "t12"]]);
  });
  test("the model the collector found names the helper; until then its program does", () => {
    const placed = helpersOf(TERMS, PANES, [{ kind: "helper", helper: "t11", model: "claude-opus-5-5" }, { kind: "subagent", model: "x" }]).map(h => ({ ...h, number: 1 }));
    expect(groupWorkers(placed, 2000).map(g => [g.name, g.kind])).toEqual([["Claude Opus 5.5", "Helper"], ["Claude Code", "Helper"]]);
  });
  test("what to ask about: each helper's address and processes", () => {
    const t = [term("t6", null), term("t11", "t6", { pid: 40, foreground: { pid: 44 } }), term("t12", "t6", { pid: 50, foreground: null }), term("t13", "t6")];
    expect(helperArgs(t, PANES)).toBe("t11=44:40,t12=50:50");
  });
});
