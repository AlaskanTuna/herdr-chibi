// The pane header's collector call: an agent with no session id (AGY, OpenCode) still gets its workers counted by terminal.
import { beforeEach, describe, expect, test } from "bun:test";
import { api, fakeCx, resetApi, settle } from "./helpers/herdr-stub.js";

const { default: ChibiHead } = await import("../mods/chibi-head/main.js");

const stat = (pid, comm, ppid, start, tpgid = -1) => `${pid} (${comm}) S ${ppid} ${pid} ${ppid} 0 ${tpgid} 0 0 0 0 0 0 0 0 0 20 0 1 0 ${start} 1000 100`;
const paneRuns = () => api.calls.exec.filter(c => c.args?.includes("pane"));

function scene({ app, program, files }) {
  api.props = { pane: "p1" };
  api.panes = [{ pane: "p1", tab: "t1", terminal: "x1", status: "working", app, program: { agent: true, key: program, name: program } }];
  api.spaces = [{ id: "s1", active: true, tabs: [{ id: "t1", active: true, name: "T" }] }];
  api.terminals = [{ address: "x1", pid: 10, foreground: { pid: 30 }, argv: ["/bin/bash"], created_ms: 1000 }];
  for (const [k, v] of Object.entries(files)) api.files.set(k, v);
  api.exec = async (cmd, args) => (args?.includes("pane")
    ? { code: 0, stdout: JSON.stringify({ model: null, context_pct: null, tps: null, workers: 2 }) }
    : { code: 0, stdout: "\n\n\n\n\n" });
}

async function head() {
  const cx = fakeCx();
  const h = new ChibiHead();
  h.init({}, cx);
  await settle();
  h.poll(cx);
  await settle();
  return { h, cx };
}

beforeEach(() => resetApi());

describe("a pane with an agent that has no session id", () => {
  test("asks the collector with its terminal and no session, and keeps the worker count", async () => {
    scene({ app: "agy", program: "agy", files: { "/proc/30/stat": stat(30, "agy", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100") } });
    const { h } = await head();
    const runs = paneRuns();
    expect(runs.length).toBe(1);
    expect(runs[0].args).toContain("--terminals");
    expect(runs[0].args[runs[0].args.indexOf("--terminals") + 1]).toBe("x1:1000");
    expect(runs[0].args[runs[0].args.indexOf("--session") + 1]).toBe("");
    expect(runs[0].args).toContain("--no-session-runs");
    expect(h.cache.data.workers).toBe(2);
    expect(h.known.kind).toBe("none");
  });

  test("a plain shell (no agent in the terminal) asks nothing", async () => {
    scene({ app: "agy", program: "agy", files: { "/proc/10/stat": stat(10, "bash", 1, "100") } });
    api.terminals = [{ address: "x1", pid: 10, foreground: { pid: 10 }, argv: ["/bin/bash"], created_ms: 1000 }];
    const { h } = await head();
    expect(paneRuns().length).toBe(0);
    expect(h.known).toBe(null);
  });
});

describe("Codex without its rollout file (the process cannot be inspected, as in Codex 0.178)", () => {
  const codexScene = (published, proc = { pid: 30, start: 500 }) => {
    scene({ app: "codex", program: "codex", files: { "/proc/30/stat": stat(30, "codex", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100") } });
    api.store.set("chibi.paneSessions", published);
    if (proc) api.store.set("chibi.paneProcs", { x1: proc });
  };

  test("takes the thread ids the Workers list uses (chibi.paneSessions) and asks pane with all of them", async () => {
    codexScene({ x1: ["01a27ec7-5f7e-78b1-89aa-4e2a37fe3b6c", "01a27ec8-5f6d-7ff0-a301-545067abef03"] });
    const { h } = await head();
    const run = paneRuns()[0];
    expect(run.args[run.args.indexOf("--session") + 1]).toBe("01a27ec7-5f7e-78b1-89aa-4e2a37fe3b6c,01a27ec8-5f6d-7ff0-a301-545067abef03");
    expect(run.args).not.toContain("--no-session-runs");
    expect(h.known.kind).toBe("codex-map");
  });

  test("with nothing published yet it counts by terminal only, and looks again at the next poll", async () => {
    codexScene({});
    const { h, cx } = await head();
    expect(paneRuns()[0].args[paneRuns()[0].args.indexOf("--session") + 1]).toBe("");
    api.store.set("chibi.paneSessions", { x1: ["01a27ec7-5f7e-78b1-89aa-4e2a37fe3b6c"] });
    api.store.set("chibi.paneProcs", { x1: { pid: 30, start: 500 } });
    api.calls.exec.length = 0;
    h.lastRun = 0;
    h.poll(cx);
    await settle();
    expect(paneRuns()[0].args).toContain("01a27ec7-5f7e-78b1-89aa-4e2a37fe3b6c");
  });

  test("the app names no foreground process for it (as for Codex 0.178 live): the header still finds it", async () => {
    scene({ app: "codex", program: "codex", files: { "/proc/30/stat": stat(30, "codex", 10, "500", 30), "/proc/10/stat": stat(10, "bash", 1, "100", 30) } });
    api.terminals = [{ address: "x1", pid: 10, foreground: null, argv: ["/bin/bash"], created_ms: 1000 }];
    api.store.set("chibi.paneSessions", { x1: ["01a27ec7-5f7e-78b1-89aa-4e2a37fe3b6c"] });
    api.store.set("chibi.paneProcs", { x1: { pid: 30, start: 500 } });
    const { h } = await head();
    expect(paneRuns().length).toBe(1);
    expect(h.known).toMatchObject({ kind: "codex-map", pid: 30 });
  });

  test("another agent's published ids are not borrowed (only Codex panes use the map)", async () => {
    scene({ app: "agy", program: "agy", files: { "/proc/30/stat": stat(30, "agy", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100") } });
    api.store.set("chibi.paneSessions", { x1: ["01a27ec7-5f7e-78b1-89aa-4e2a37fe3b6c"] });
    await head();
    expect(paneRuns()[0].args[paneRuns()[0].args.indexOf("--session") + 1]).toBe("");
  });

  const IDS = ["01a27ec7-5f7e-78b1-89aa-4e2a37fe3b6c", "01a27ec8-5f6d-7ff0-a301-545067abef03"];
  const sessionOf = () => { const r = paneRuns().at(-1); return r.args[r.args.indexOf("--session") + 1]; };

  test("a list published for another agent process (Codex quit and started again in the same shell) is not used", async () => {
    codexScene({ x1: IDS }, { pid: 25, start: 100 });
    const { h } = await head();
    expect(sessionOf()).toBe("");
    expect(h.known.kind).toBe("none");
  });

  test("a list published for the same pid started at another time is not used either", async () => {
    codexScene({ x1: IDS }, { pid: 30, start: 999 });
    await head();
    expect(sessionOf()).toBe("");
  });

  test("nothing published about the process: not used", async () => {
    codexScene({ x1: IDS }, null);
    await head();
    expect(sessionOf()).toBe("");
  });

  test("the numbers stay on show while the ids change order or a helper thread comes and goes", async () => {
    codexScene({ x1: IDS });
    const { h, cx } = await head();
    expect(h.cache.data.workers).toBe(2);
    let release;
    api.exec = async (cmd, args) => (args?.includes("pane")
      ? new Promise(res => { release = () => res({ code: 0, stdout: JSON.stringify({ model: "m", context_pct: 1, tps: null, workers: 3 }) }); })
      : { code: 0, stdout: "\n\n\n\n\n" });
    for (const ids of [[IDS[1], IDS[0]], [...IDS, "01a27ec9-0000-7000-8000-000000000000"], [IDS[0]]]) {
      api.store.set("chibi.paneSessions", { x1: ids });
      h.lastRun = 0;
      h.poll(cx);
      await settle();
      expect(h.cache).not.toBe(null);          // no blink while the collector answers
      release();
      await settle();
    }
    expect(h.cache.data.workers).toBe(3);
  });

  test("the numbers go at once when the agent process is another one", async () => {
    codexScene({ x1: IDS });
    const { h, cx } = await head();
    expect(h.cache).not.toBe(null);
    api.terminals = [{ address: "x1", pid: 10, foreground: null, argv: ["/bin/bash"], created_ms: 1000 }];
    api.files.set("/proc/30/stat", stat(30, "codex", 10, "900", 30));
    api.files.set("/proc/10/stat", stat(10, "bash", 1, "100", 30));
    api.exec = async (cmd, args) => (args?.includes("pane") ? new Promise(() => {}) : { code: 0, stdout: "\n\n\n\n\n" });
    h.lastRun = 0;
    h.poll(cx);
    await settle();
    expect(h.cache).toBe(null);
  });
});
