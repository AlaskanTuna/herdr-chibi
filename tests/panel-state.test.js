// Which panel is open (Tab Stats, Rest): the tab bar used to run `herdr-app status` for it, which is a Windows program in
// WSL mode and not on the guest's PATH. The panels now publish that they are open (`chibi.open.<mod>`), which works the same
// everywhere and costs no process.
import { afterEach, beforeEach, describe, expect, setSystemTime, test } from "bun:test";
import { api, fakeCx, resetApi, settle } from "./helpers/herdr-stub.js";

const { default: ChibiTabs } = await import("../mods/chibi-tabs/main.js");
const { default: ChibiStats } = await import("../mods/chibi-stats/main.js");
const { default: ChibiRest } = await import("../mods/chibi-rest/main.js");
const { PANEL_BEAT, PANEL_GRACE, PANEL_STALE, panelMark, panelStillOpen } = await import("../mods/chibi-tabs/logic.js");

const T0 = new Date(2026, 12 - 1, 16, 12, 0, 0).getTime();
beforeEach(() => { resetApi(); setSystemTime(new Date(T0)); });
afterEach(() => setSystemTime());
const later = ms => setSystemTime(new Date(Date.now() + ms));

describe("panelStillOpen", () => {
  test("while the panel loads it counts as open, whatever it published", () => {
    expect(panelStillOpen({ mark: null, openedAt: T0, now: T0 + 10 })).toBe(true);
    expect(panelStillOpen({ mark: null, openedAt: T0, now: T0 + PANEL_GRACE - 1 })).toBe(true);
  });
  test("after that it is open exactly when it published a mark made since we opened it", () => {
    expect(panelStillOpen({ mark: { id: "a", at: T0 + 300 }, openedAt: T0, now: T0 + 5000 })).toBe(true);
    expect(panelStillOpen({ mark: null, openedAt: T0, now: T0 + PANEL_GRACE })).toBe(false);
    expect(panelStillOpen({ mark: undefined, openedAt: T0, now: T0 + 9000 })).toBe(false);
    expect(panelStillOpen({ mark: { id: "old", at: T0 - 60_000 }, openedAt: T0, now: T0 + 5000 })).toBe(false); // left by an earlier run
    expect(panelStillOpen({ mark: "x", openedAt: T0, now: T0 + 5000 })).toBe(false);
  });
  test("a mark that is not refreshed is a crashed panel: closed after PANEL_STALE", () => {
    expect(PANEL_BEAT).toBeLessThanOrEqual(10_000);
    expect(PANEL_STALE).toBeGreaterThanOrEqual(2 * PANEL_BEAT);
    expect(PANEL_STALE).toBeLessThanOrEqual(25_000);
    expect(panelStillOpen({ mark: { id: "a", at: T0 + 100 }, openedAt: T0, now: T0 + 100 + PANEL_STALE })).toBe(true);
    expect(panelStillOpen({ mark: { id: "a", at: T0 + 100 }, openedAt: T0, now: T0 + 101 + PANEL_STALE })).toBe(false);
    expect(panelStillOpen({ mark: { id: "a", at: T0 + 20_000 }, openedAt: T0, now: T0 + 40_000 })).toBe(true);
  });
  test("the key is per mod", () => {
    expect(panelMark("chibi-stats")).toBe("chibi.open.chibi-stats");
  });
});

describe("the panels publish and withdraw their mark", () => {
  test("Tab Stats", async () => {
    api.props = { overlay: "ov1", tab: "t1" };
    api.exec = async () => ({ code: 0, stdout: "\n\n" });
    const v = new ChibiStats();
    v.init({}, fakeCx());
    await settle();
    const mark = api.store.get(panelMark("chibi-stats"));
    expect(mark).toMatchObject({ at: T0 });
    expect(typeof mark.id).toBe("string");
    await v.close();
    expect(api.store.get(panelMark("chibi-stats"))).toBeNull();
  });

  test("both panels refresh their mark on a beat, with the same id, so a crash is told from an open panel", async () => {
    api.props = { overlay: "ov1", tab: "t1" };
    api.exec = async () => ({ code: 0, stdout: "\n\n" });
    const stats = new ChibiStats(); const sc = fakeCx(); stats.init({}, sc); await settle();
    const id = api.store.get(panelMark("chibi-stats")).id;
    later(PANEL_BEAT);
    sc.fire(PANEL_BEAT); await settle();
    expect(api.store.get(panelMark("chibi-stats"))).toEqual({ id, at: Date.now() });
    api.props = { overlay: "ov2" };
    const rest = new ChibiRest(); const rc = fakeCx(); rest.init({}, rc); await settle();
    const rid = api.store.get(panelMark("chibi-rest")).id;
    later(PANEL_BEAT);
    rc.fire(PANEL_BEAT);
    expect(api.store.get(panelMark("chibi-rest"))).toEqual({ id: rid, at: Date.now() });
  });

  test("a closing copy never withdraws the mark of a newer one", async () => {
    api.props = { overlay: "ov1", tab: "t1" };
    const first = new ChibiStats(); first.init({}, fakeCx());
    const second = new ChibiStats(); second.init({}, fakeCx());
    await settle();
    await first.close();
    expect(api.store.get(panelMark("chibi-stats"))?.id).toBe(second.mark.id);
  });

  test("Rest: the panel does, the always-running host does not", async () => {
    api.props = { overlay: "ov2" };
    const panel = new ChibiRest(); panel.init({}, fakeCx());
    await settle();
    expect(api.store.get(panelMark("chibi-rest"))).toMatchObject({ at: T0 });
    await panel.close();
    expect(api.store.get(panelMark("chibi-rest"))).toBeNull();
    api.props = {};
    api.store.delete(panelMark("chibi-rest"));
    const host = new ChibiRest(); host.init({}, fakeCx());
    await settle();
    expect(api.store.has(panelMark("chibi-rest"))).toBe(false);
  });
});

describe("the tab bar's button state", () => {
  async function bar() {
    api.spaces = [{ id: "s", active: true, tabs: [{ id: "t1", active: true, name: "T", panes: 1 }] }];
    const cx = fakeCx();
    const t = new ChibiTabs();
    t.init({}, cx);
    await settle();
    return { t, cx };
  }
  const statusRuns = () => api.calls.exec.filter(c => c.cmd === "herdr-app");

  test("a double-click opens the panel once, and every press draws the bar again", async () => {
    const { t } = await bar();
    let drawn = 0;
    const cx = { notify: () => { drawn++; } };
    const act = () => t.panel("stats");
    t.press({ click_count: 1 }, act, cx);
    t.press({ click_count: 2 }, act, cx);
    expect([t.open, drawn]).toEqual(["stats", 1]);
    t.press({ click_count: 1 }, act, cx); // a later single click closes it, and the button must not stay lit
    expect([t.open, drawn]).toEqual([null, 2]);
  });

  test("a panel that published stays 'on'; when it withdraws, the button goes off on the next look", async () => {
    const { t, cx } = await bar();
    t.panel("stats");
    expect(t.open).toBe("stats");
    api.store.set(panelMark("chibi-stats"), { id: "p", at: Date.now() + 100 });
    later(5000);
    t.reconcile(cx);
    expect(t.open).toBe("stats");
    api.store.set(panelMark("chibi-stats"), null);
    t.reconcile(cx);
    expect(t.open).toBe(null);
    expect(statusRuns().length).toBe(0); // no `herdr-app` process, which is what breaks in WSL mode
  });

  test("a panel that crashed leaves its button lit only until its mark is 25 s old", async () => {
    const { t, cx } = await bar();
    t.panel("stats");
    api.store.set(panelMark("chibi-stats"), { id: "p", at: Date.now() + 100 });
    later(PANEL_STALE - 1000);
    t.reconcile(cx);
    expect(t.open).toBe("stats");
    later(2000);
    t.reconcile(cx);
    expect(t.open).toBe(null);
  });

  test("a panel that never shows up (its mod failed) is given up on after the grace time", async () => {
    const { t, cx } = await bar();
    t.panel("rest");
    later(PANEL_GRACE - 500);
    t.reconcile(cx);
    expect(t.open).toBe("rest");
    later(1000);
    t.reconcile(cx);
    expect(t.open).toBe(null);
  });

  test("a mark left by an earlier run is cleared before a panel opens", async () => {
    const { t } = await bar();
    api.store.set(panelMark("chibi-stats"), { id: "old", at: T0 - 100_000 });
    t.panel("stats");
    expect(api.store.get(panelMark("chibi-stats"))).toBeNull();
  });

  test("it fails softly: an unreadable shared state keeps what we believe", async () => {
    const { t, cx } = await bar();
    t.panel("stats");
    later(5000);
    const real = api.store.get.bind(api.store);
    api.store.get = () => { throw new Error("shared failed"); };
    expect(() => t.reconcile(cx)).not.toThrow();
    expect(t.open).toBe("stats");
    api.store.get = real;
  });

  test("with nothing open it does nothing at all", async () => {
    const { t, cx } = await bar();
    api.calls.exec.length = 0;
    later(60_000);
    t.reconcile(cx);
    expect(api.calls.exec.length).toBe(0);
  });
});
