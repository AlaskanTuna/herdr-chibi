// The close question's stamp (`chibi.ask`): a crash must not leave the minus button blocked.
import { afterEach, beforeEach, describe, expect, setSystemTime, test } from "bun:test";
import { api, fakeCx, resetApi, settle } from "./helpers/herdr-stub.js";

const { default: ChibiTabs } = await import("../mods/chibi-tabs/main.js");
const { ASK_BEAT, ASK_STALE, askOpen } = await import("../mods/chibi-tabs/logic.js");

const T0 = new Date(2026, 11, 16, 12, 0, 0).getTime();
beforeEach(() => { resetApi(); setSystemTime(new Date(T0)); });
afterEach(() => setSystemTime());

describe("askOpen", () => {
  test("a fresh stamp means a question is open", () => {
    expect(askOpen(T0 - 1000, T0)).toBe(true);
    expect(askOpen(T0 - ASK_STALE + 1, T0)).toBe(true);
  });
  test("a stamp that has missed its beats means the question is gone", () => {
    expect(askOpen(T0 - ASK_STALE, T0)).toBe(false);
    expect(askOpen(T0 - 120_000, T0)).toBe(false);
  });
  test("no stamp, a bad one, or one far ahead of the clock is no question", () => {
    expect(askOpen(null, T0)).toBe(false);
    expect(askOpen("x", T0)).toBe(false);
    expect(askOpen(T0 + 60_000, T0)).toBe(false);
  });
  test("the stale time is a few beats, well under the old 120 s", () => {
    expect(ASK_STALE).toBeGreaterThanOrEqual(2 * ASK_BEAT);
    expect(ASK_STALE).toBeLessThanOrEqual(15_000);
  });
});

function twoPanes() {
  api.focused = { space: "s", tab: "t1", pane: "p1", terminal: "x1" };
  api.panes = [{ pane: "p1", tab: "t1", terminal: "x1", status: "idle", program: {} }, { pane: "p2", tab: "t1", terminal: "x2", status: "idle", program: {} }];
  api.spaces = [{ id: "s", active: true, tabs: [{ id: "t1", active: true, panes: 2, name: "T" }] }];
}

describe("the minus button", () => {
  const closes = () => api.calls.run.filter(c => c.name === "pane.close").length;
  const bar = async () => { const t = new ChibiTabs(); t.init({}, fakeCx()); await settle(); return t; };

  test("closes an idle pane", async () => {
    twoPanes();
    const t = await bar();
    t.minus();
    expect(closes()).toBe(1);
  });

  test("a stamp left by a crash does not block it", async () => {
    twoPanes();
    api.store.set("chibi.ask", T0 - 20_000);
    const t = await bar();
    t.minus();
    expect(closes()).toBe(1);
  });

  test("a question that is alive still blocks it", async () => {
    twoPanes();
    api.store.set("chibi.ask", T0 - 2_000);
    const t = await bar();
    t.minus();
    expect(closes()).toBe(0);
  });
});

describe("the question", () => {
  test("keeps its stamp fresh while it is open, and clears it on close", async () => {
    api.props = { ask: { pane: "p1", name: "Codex", status: "working" }, overlay: "ov1" };
    api.panes = [{ pane: "p1", tab: "t1" }];
    const cx = { ...fakeCx(), focus_handle: () => ({ focus() {} }) };
    cx.timers = [];
    cx.timer = { every: (ms, fn) => cx.timers.push({ ms, fn }), after: () => null };
    cx.fire = ms => cx.timers.filter(t => t.ms === ms).forEach(t => t.fn(cx));
    const t = new ChibiTabs();
    t.init({}, cx);
    expect(api.store.get("chibi.ask")).toBe(T0);
    setSystemTime(new Date(T0 + 3 * ASK_BEAT));
    cx.fire(ASK_BEAT);
    expect(api.store.get("chibi.ask")).toBe(T0 + 3 * ASK_BEAT);
    await t.close();
    expect(api.store.get("chibi.ask")).toBe(null);
  });
});
