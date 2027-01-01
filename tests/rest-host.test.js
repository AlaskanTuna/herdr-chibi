// The always-running host of chibi-rest, driven with a stand-in for the app API ("herdr" and the gpui modules).
// What it proves: the host keeps going after an error, and a reminder window that cannot open leaves no half state.
import { afterEach, beforeEach, describe, expect, setSystemTime, test } from "bun:test";
import { api, fakeCx, push, resetApi, settle } from "./helpers/herdr-stub.js";

const MIN = 60_000;
const { default: ChibiRest } = await import("../mods/chibi-rest/main.js");
const { newState } = await import("../mods/chibi-rest/timer.js");

async function host() {
  const cx = fakeCx();
  const h = new ChibiRest();
  h.init({}, cx);
  await settle();
  return { h, cx, tick: async () => { cx.fire(1000); await settle(); } };
}

const LOCK = "/nohome/.local/share/herdr-chibi/rest-lock.json";

/** A person who has worked 60 minutes and was active a moment ago: the break prompt is due. */
const dueState = now => ({ ...newState(), stretchStart: now - 60 * MIN, lastActivity: now - 10_000 });

beforeEach(() => {
  resetApi();
  // Late at night a reminder is the wind down, so the real clock would decide which one a test gets.
  setSystemTime(new Date(2027, 0, 4, 12));
});
afterEach(() => setSystemTime());

describe("the command loop", () => {
  test("a command that throws does not end the loop", async () => {
    const { h } = await host();
    api.failSet = 1;
    push("flush"); // persist(true) writes the shared state, which throws once
    await settle();
    expect(h.state.switches.reminder).toBe(true);
    push("toggle_reminder");
    await settle();
    expect(h.state.switches.reminder).toBe(false);
    push("toggle_windDown");
    await settle();
    expect(h.state.switches.windDown).toBe(false);
  });

  test("a failing nextCommand is retried, then given up after a few tries in a row", async () => {
    const { h } = await host();
    api.failNext = 2;
    push("toggle_reminder");
    await settle();
    expect(h.state.switches.reminder).toBe(false);
  });
});

describe("a break whose window will not open", () => {
  test("leaves no break in progress", async () => {
    const { h, cx } = await host();
    api.failOpen = true;
    h.openBreak(cx);
    expect(h.state.onBreak).toBe(null);
    expect(h.ui).toBe(null);
  });

  test("the break command is survived and the timer carries on", async () => {
    const { h } = await host();
    api.failOpen = true;
    push("break");
    await settle();
    expect(h.state.onBreak).toBe(null);
    api.failOpen = false;
    push("break");
    await settle();
    expect(h.state.onBreak).not.toBe(null);
    expect(h.ui?.kind).toBe("break");
  });

  test("a break with a window still starts as before", async () => {
    const { h, cx } = await host();
    h.openBreak(cx);
    expect(h.state.onBreak?.start).toBe(h.ui.start);
  });
});

describe("step with a break and no window", () => {
  test("our own break without a window is settled, so the timer is not stuck", async () => {
    const { h, cx } = await host();
    const now = Date.now();
    h.ownBreak = now - 60_000;
    h.state = { ...newState(), onBreak: { start: now - 60_000 } };
    h.ui = null;
    h.step(cx, now);
    expect(h.state.onBreak).toBe(null);
    expect(h.state.breaks.length).toBe(1);
  });

  test("a break that another window owns, still running, is left alone", async () => {
    const { h, cx } = await host();
    const now = Date.now();
    h.state = { ...newState(), onBreak: { start: now - 60_000 } };
    h.ui = null;
    h.step(cx, now);
    expect(h.state.onBreak).not.toBe(null);
  });

  test("a break that nobody owns any more is settled once its 5 minutes are well over", async () => {
    const { h, cx } = await host();
    const now = Date.now();
    h.state = { ...newState(), onBreak: { start: now - 8 * MIN } };
    h.ui = null;
    h.step(cx, now);
    expect(h.state.onBreak).toBe(null);
    expect(h.state.breaks[0].end).toBe(now - 8 * MIN + 5 * MIN);
  });
});

describe("a reminder that cannot open", () => {
  test("backs off instead of trying and writing the lock every second", async () => {
    const t = await host();
    api.files.set(LOCK, "{}"); // a lock file exists, so taking the lock writes it
    api.failOpen = true;
    t.h.state = dueState(Date.now());
    for (let i = 0; i < 10; i++) { t.h.state = dueState(Date.now()); await t.tick(); }
    expect(api.calls.openOverlay).toBe(1);
    expect(api.calls.writeTextFile).toBeLessThanOrEqual(3); // take and free the lock once
    expect(t.h.opening).toBe(false);
  });

  test("tries again after the wait, and shows once the mod is back", async () => {
    const t = await host();
    api.files.set(LOCK, "{}"); // a lock file exists, so taking the lock writes it
    api.failOpen = true;
    t.h.state = dueState(Date.now());
    await t.tick();
    expect(api.calls.openOverlay).toBe(1);
    api.failOpen = false;
    t.h.promptRetryAt = Date.now() - 1; // the wait is over
    t.h.state = dueState(Date.now());
    await t.tick();
    expect(api.calls.openOverlay).toBe(2);
    expect(t.h.ui?.kind).toBe("stretch");
  });

  test("the lock is freed after a failure", async () => {
    const t = await host();
    api.files.set(LOCK, "{}"); // a lock file exists, so taking the lock writes it
    api.failOpen = true;
    t.h.state = dueState(Date.now());
    await t.tick();
    const lock = JSON.parse(api.files.get(LOCK));
    expect(lock.holder).toBe(null);
  });
});

describe("session lookups", () => {
  const sessionRuns = () => api.calls.exec.filter(c => c.args?.includes("sessions")).length;
  const withAgent = () => {
    api.agents = [{ address: "a1", tab: "t1", status: "idle", app: "claude", program: { key: "claude", name: "Claude" } }];
    api.terminals = [{ address: "a1", pid: 100, foreground: { pid: 101 } }];
    api.spaces = [{ id: "s1", name: "S", tabs: [{ id: "t1", name: "T" }] }];
    api.exec = async (cmd, args) => (args?.includes("sessions") ? { code: 0, stdout: JSON.stringify([{ pid: 101, sessions: ["abc"] }]) } : { code: 0, stdout: "\n\n" });
  };

  test("run while the window shows", async () => {
    withAgent();
    const t = await host();
    await t.tick();
    expect(sessionRuns()).toBe(1);
  });

  test("do not run while the window is hidden", async () => {
    withAgent();
    api.visible = false;
    const t = await host();
    await t.tick();
    await t.tick();
    expect(sessionRuns()).toBe(0);
  });

  test("catch up at once when the window shows, even for an answer that is not old yet", async () => {
    withAgent();
    const t = await host();
    await t.tick();
    expect(sessionRuns()).toBe(1);
    await t.tick(); // answered 1 s ago: not due
    expect(sessionRuns()).toBe(1);
    api.visible = false;
    await t.tick();
    expect(sessionRuns()).toBe(1);
    api.visible = true;
    await t.tick();
    expect(sessionRuns()).toBe(2);
  });
});


describe("which process a published session list belongs to", () => {
  const ASK = (cmd, args) => (args?.includes("sessions")
    ? { code: 0, stdout: JSON.stringify([{ pid: 100, sessions: [{ id: "abc", kind: "codex" }], proc: { pid: 777, start: 555 } }]) }
    : { code: 0, stdout: "\n\n" });
  const unnamed = () => {
    api.agents = [{ address: "a1", tab: "t1", status: "idle", app: "codex", program: { key: "codex", name: "Codex" } }];
    api.terminals = [{ address: "a1", pid: 100, foreground: null }]; // the app names no foreground process (Codex 0.178)
    api.spaces = [{ id: "s1", name: "S", tabs: [{ id: "t1", name: "T" }] }];
    api.exec = ASK;
  };
  const runs = () => api.calls.exec.filter(c => c.args?.includes("sessions")).length;

  test("the agent process (pid and start time) is published with the ids", async () => {
    unnamed();
    const t = await host();
    await t.tick();
    await t.tick();
    expect(api.store.get("chibi.paneSessions")).toEqual({ a1: ["abc"] });
    expect(api.store.get("chibi.paneProcs")).toEqual({ a1: { pid: 777, start: 555 } });
  });

  test("nothing is published for an agent with no ids", async () => {
    unnamed();
    api.exec = async (cmd, args) => (args?.includes("sessions") ? { code: 0, stdout: JSON.stringify([{ pid: 100, sessions: [], proc: { pid: 777, start: 555 } }]) } : { code: 0, stdout: "\n\n" });
    const t = await host();
    await t.tick();
    await t.tick();
    expect(api.store.get("chibi.paneProcs") ?? {}).toEqual({});
  });

  test("with no foreground process named the answer is checked again after 10 s, not a minute", async () => {
    setSystemTime(new Date(2026, 11, 16, 12, 0, 0));
    unnamed();
    const t = await host();
    await t.tick();
    expect(runs()).toBe(1);
    setSystemTime(new Date(2026, 11, 16, 12, 0, 11));
    await t.tick();
    expect(runs()).toBe(2);
  });

  test("with the foreground named the one minute check stays", async () => {
    setSystemTime(new Date(2026, 11, 16, 12, 0, 0));
    unnamed();
    api.terminals = [{ address: "a1", pid: 100, foreground: { pid: 101 } }];
    api.exec = async (cmd, args) => (args?.includes("sessions") ? { code: 0, stdout: JSON.stringify([{ pid: 101, sessions: [{ id: "abc" }], proc: { pid: 101, start: 5 } }]) } : { code: 0, stdout: "\n\n" });
    const t = await host();
    await t.tick();
    setSystemTime(new Date(2026, 11, 16, 12, 0, 11));
    await t.tick();
    expect(runs()).toBe(1);
  });
});
