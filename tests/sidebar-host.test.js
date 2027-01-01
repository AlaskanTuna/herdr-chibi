// The sidebar's polling, driven with a stand-in for the app API: what it asks the collector, and when.
import { beforeEach, describe, expect, setSystemTime, test, afterEach } from "bun:test";
import { api, fakeCx, resetApi, settle } from "./helpers/herdr-stub.js";

const MIN = 60_000;
const { default: ChibiSidebar } = await import("../mods/chibi-sidebar/main.js");

const quotaRuns = () => api.calls.exec.filter(c => c.args?.includes("quota")).length;
const T0 = new Date(2026, 11, 16, 12, 0, 0).getTime();

async function sidebar() {
  api.exec = async (cmd, args) => (args?.includes("quota")
    ? { code: 0, stdout: JSON.stringify({ accounts: [{ id: "claude", name: "Claude" }] }) }
    : { code: 0, stdout: "\n\n\n" });
  const cx = fakeCx();
  const h = new ChibiSidebar();
  h.init({}, cx);
  await settle();
  return { h, cx };
}

beforeEach(() => { resetApi(); setSystemTime(new Date(T0)); });
afterEach(() => setSystemTime());

test("a long name keeps its tooltip and the hidden count follows the hearts", async () => {
  const { h, cx } = await sidebar();
  const name = "International Operations";
  h.size.height = 368; // lists 127, gap 8, seven quota lines 233
  h.quota = { accounts: Array.from({ length: 8 }, (_, i) => ({ name: i ? String(i) : name, week: i, h5: 20 })) };
  h.render(cx);
  const calls = method => api.elements.filter(e => e.method === method).map(e => e.args[0]);
  expect(calls("truncate").length).toBeGreaterThanOrEqual(6);
  expect(calls("tooltip")).toContain(name + ": 5h 20%, Week 0%");
  expect(calls("child")).toContain("+2 More");
  expect(calls("w").filter(w => w === 16)).toHaveLength(6 * 5);
  expect(calls("h")).toContain(233);
});

describe("the quota poll", () => {
  test("runs at the start and on the 5 minute beat while the window shows", async () => {
    const { cx } = await sidebar();
    expect(quotaRuns()).toBe(1);
    setSystemTime(new Date(T0 + 5 * MIN));
    cx.fire(5_000);
    await settle();
    expect(quotaRuns()).toBe(2);
  });

  test("asks every 2 minutes while the shown tab has workers", async () => {
    const { h, cx } = await sidebar();
    h.query = { tab: "t", key: "k", terminals: "", sessions: "", helpers: "" };
    h.cache.set("t", "k", [{ kind: "fanout", harness: "agy", model: "gemini-4-neon" }]);
    h.busy.add("workers:t"); // no other answer replaces them here
    setSystemTime(new Date(T0 + 2 * MIN));
    cx.fire(5_000);
    await settle();
    expect(quotaRuns()).toBe(2);
  });

  test("is skipped while the window is hidden", async () => {
    const { cx } = await sidebar();
    api.visible = false;
    setSystemTime(new Date(T0 + 5 * MIN));
    cx.fire(5_000);
    await settle();
    expect(quotaRuns()).toBe(1);
  });

  test("catches up when the window shows again and the data is older than 5 minutes", async () => {
    const { cx } = await sidebar();
    api.visible = false;
    setSystemTime(new Date(T0 + 5 * MIN));
    cx.fire(5_000);
    await settle();
    expect(quotaRuns()).toBe(1);
    api.visible = true;
    setSystemTime(new Date(T0 + 7 * MIN));
    cx.fire(5_000); // the first beat after it shows
    await settle();
    expect(quotaRuns()).toBe(2);
  });

  test("does not refresh again on showing when the data is fresh", async () => {
    const { cx } = await sidebar();
    api.visible = false;
    setSystemTime(new Date(T0 + 2 * MIN));
    cx.fire(5_000);
    api.visible = true;
    setSystemTime(new Date(T0 + 3 * MIN));
    cx.fire(5_000);
    await settle();
    expect(quotaRuns()).toBe(1);
  });

  test("a failing poll is not repeated on every 5 s beat", async () => {
    const { cx } = await sidebar();
    api.exec = async () => { throw new Error("collector down"); };
    setSystemTime(new Date(T0 + 6 * MIN));
    cx.fire(5_000);
    await settle();
    const n = quotaRuns();
    for (let i = 1; i <= 5; i++) { setSystemTime(new Date(T0 + 6 * MIN + i * 5_000)); cx.fire(5_000); await settle(); }
    expect(quotaRuns()).toBe(n);
  });
});

describe("the pane order poll", () => {
  const failing = () => { api.exec = async () => ({ code: 0, stdout: "not json\n" }); };
  const orderRuns = () => api.calls.exec.filter(c => c.cmd === "sh" && /hc/.test(String(c.args?.[1]))).length;
  const setup = async () => {
    failing();
    const t = await sidebar();
    failing();
    api.panes = [{ pane: "p1", tab: "t1", terminal: "x1" }, { pane: "p2", tab: "t1", terminal: "x2" }];
    api.spaces = [{ id: "s1", name: "S", tabs: [{ id: "t1", name: "T", selected: true }], selected: true }];
    return t;
  };

  test("after three failures in a row it waits 60 s, not 5 s", async () => {
    const { h, cx } = await setup();
    const base = orderRuns();
    let at = T0;
    const ask = async () => { setSystemTime(new Date(at)); h.syncOrder(cx); await settle(); };
    // three failures, each 6 s apart (past the 5 s wait)
    for (let i = 0; i < 3; i++) { await ask(); at += 6_000; }
    expect(orderRuns() - base).toBe(3);
    await ask(); // 6 s after the third failure: still waiting
    expect(orderRuns() - base).toBe(3);
    at += 30_000;
    await ask();
    expect(orderRuns() - base).toBe(3);
    at += 30_000; // over 60 s since the third failure
    await ask();
    expect(orderRuns() - base).toBe(4);
  });
});

describe("the Workers rows when a tab is shown again", () => {
  const workerRuns = () => api.calls.exec.filter(c => c.args?.includes("workers")).length;
  const rowTexts = () => api.elements.flatMap(e => (e.method === "child" || e.method === "tooltip" ? e.args : [])).filter(a => typeof a === "string");
  const iso = ms => new Date(ms).toISOString();

  async function shown() {
    const job = () => ({ harness: "opencode", model: "opencode/muse-ember-1.1-free", since: iso(Date.now() - 40_000), terminal: "x1", session: null });
    api.exec = async (cmd, args) => (args?.includes("workers") ? { code: 0, stdout: JSON.stringify([job()]) } : { code: 0, stdout: "\n\n\n" });
    api.agents = [];
    api.spaces = [{ id: "s1", name: "S", active: true, tabs: [{ id: "t1", name: "T", active: true }] }];
    api.panes = [{ pane: "p1", tab: "t1", terminal: "x1" }, { pane: "p2", tab: "t1", terminal: "x2" }];
    api.terminals = [{ address: "x1", pid: 1, foreground: { pid: 2 }, created_ms: 1 }, { address: "x2", pid: 3, foreground: { pid: 4 }, created_ms: 1 }];
    api.store.set("chibi.order", { t1: ["p1", "p2"] });
    const cx = fakeCx();
    const h = new ChibiSidebar();
    h.init({}, cx);
    await settle();
    h.size = { width: 240, height: 884 };
    h.render(cx);          // the first look at the tab asks for its workers
    await settle();
    api.elements.length = 0;
    return { h, cx };
  }

  test("a fresh answer is drawn with its row, and the age", async () => {
    const { h, cx } = await shown();
    h.render(cx);
    expect(rowTexts().some(t => /Muse Ember/.test(t))).toBe(true);
    expect(rowTexts()).toContain("<1m");
  });

  test("a tab shown again after more than 10 s asks at once, and keeps its rows (without ages) meanwhile", async () => {
    const { h, cx } = await shown();
    const before = workerRuns();
    setSystemTime(new Date(T0 + 20_000));
    api.exec = async () => new Promise(() => {}); // the collector is slow
    h.render(cx);
    expect(workerRuns()).toBe(before + 1);
    expect(rowTexts().some(t => /Muse Ember/.test(t))).toBe(true);
    expect(rowTexts()).not.toContain("<1m");
    expect(rowTexts().filter(t => /^(<1m|\d+[md])$/.test(t))).toEqual([]);   // "22m" can never come back
  });

  test("with no answer after about 3 s the old rows go", async () => {
    const { h, cx } = await shown();
    setSystemTime(new Date(T0 + 20_000));
    api.exec = async () => new Promise(() => {});
    h.render(cx);
    setSystemTime(new Date(T0 + 20_000 + 3_500));
    api.elements.length = 0;
    h.render(cx);
    expect(rowTexts().some(t => /Muse Ember/.test(t))).toBe(false);
  });

  test("a window that shows again asks at once, even for an answer that is not old", async () => {
    const { h, cx } = await shown();
    const before = workerRuns();
    api.visible = false;
    setSystemTime(new Date(T0 + 6_000));
    cx.fire(5_000);                       // the beat notices the window is hidden
    api.visible = true;
    h.render(cx);                         // and the first draw after it shows asks
    expect(workerRuns()).toBe(before + 1);
  });

  test("not on every draw: one ask, not one per frame", async () => {
    const { h, cx } = await shown();
    setSystemTime(new Date(T0 + 20_000));
    api.exec = async () => new Promise(() => {});
    const before = workerRuns();
    for (let i = 0; i < 5; i++) h.render(cx);
    expect(workerRuns()).toBe(before + 1);
  });
});

describe("a sidebar with nothing to show", () => {
  test("draws with no space, no pane and no agent", async () => {
    const cx = fakeCx();
    const h = new ChibiSidebar();
    h.init({}, cx);
    await settle();
    h.size = { width: 240, height: 884 };
    expect(() => h.render(cx)).not.toThrow();
    expect(() => h.render(cx)).not.toThrow();
  });
});
