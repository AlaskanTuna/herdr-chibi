// The pane header in WSL mode (the Windows app, its terminals and mod `exec` in a WSL distribution): one guest process per
// lookup instead of a file read through wsl.exe and a network share for every /proc file. The guest is the real collector
// run against a fake /proc tree, so the mod and the collector are tested together, and the answers are compared with the
// direct reads used on Linux.
import { afterAll, afterEach, beforeEach, describe, expect, setSystemTime, test } from "bun:test";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { api, fakeCx, resetApi, settle } from "./helpers/herdr-stub.js";

const { default: ChibiHead } = await import("../mods/chibi-head/main.js");
const { UNSURE, findSession, recheck } = await import("../mods/chibi-head/session.js");
const { forgetProbe, isWslMode, probeEnv } = await import("../mods/chibi-head/env.js");
const { LEASE_MS, gated, resetGate } = await import("../mods/chibi-head/gate.js");

const COLLECTOR = join(import.meta.dir, "..", "collector", "chibi_data.py");
const ID = "02f28a1e-42d7-465f-99b2-d66f7c611782";
const OTHER = "11111111-2222-4333-8444-555555555555";
const RID = "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b";
const NS = "4026531836";
const WINDOWS_HOME = "C:\\Users\\Example\\.config\\herdr-app";

const stat = (pid, comm, ppid, start, tpgid = -1) => `${pid} (${comm}) S ${ppid} ${pid} ${ppid} 0 ${tpgid} 0 0 0 0 0 0 0 0 0 20 0 1 0 ${start} 1000 100`;
const sessionFile = (pid, start = "500", id = ID) => JSON.stringify({ pid, sessionId: id, procStart: start, pidDomain: `linux:x:pid:[${NS}]` });

const roots = [];
afterAll(() => { for (const r of roots) rmSync(r, { recursive: true, force: true }); });

/**
 * A machine: `files` by path ("/proc/<pid>/stat" under a fake /proc, the others under the fake home; `$H` is that home).
 * An Error value makes the file unreadable (a folder in its place). `fd`: {pid: rollout file name}.
 */
function machine(files, fd = {}) {
  const root = mkdtempSync(join(process.env.TMPDIR || tmpdir(), "chibi-wsl-"));
  roots.push(root);
  const home = join(root, "home");
  mkdirSync(home, { recursive: true });
  const real = p => (p.startsWith("/proc/") ? join(root, p) : p.replace("$H", home));
  const virtual = {};
  for (const [p, v] of Object.entries(files)) {
    const path = real(p);
    mkdirSync(v instanceof Error ? path : dirname(path), { recursive: true });
    if (!(v instanceof Error) && v != null) writeFileSync(path, v);
    virtual[p.replace("$H", home)] = v;
  }
  for (const [pid, name] of Object.entries(fd)) {
    mkdirSync(join(root, "proc", pid, "fd"), { recursive: true });
    symlinkSync(`/home/u/.codex/sessions/${name}`, join(root, "proc", pid, "fd", "5"));
  }
  return { root, home, virtual, procRoot: join(root, "proc"), fd };
}

/** The guest: the collector for real; `pane` answers with the session it was asked about, so the test can tell whose numbers came back. */
function guest(m, log = []) {
  return async (cmd, args) => {
    log.push({ cmd, args });
    if (cmd === "sh") return { code: 0, stdout: `${COLLECTOR}\n\n\n\npid:[${NS}]\n` };
    if (cmd === "python3" && args[1] === "procfiles") {
      const p = spawnSync("python3", [args[0], ...args.slice(1), "--proc", m.procRoot], { encoding: "utf8", env: { PATH: process.env.PATH, HOME: m.home } });
      return { code: p.status, stdout: p.stdout };
    }
    if (cmd === "python3" && args[1] === "pane") return { code: 0, stdout: paneAnswer(args) };
    return { code: 1, stdout: "" };
  };
}
const argOf = (args, name) => args[args.indexOf(name) + 1];
const paneAnswer = args => JSON.stringify({ model: "m", context_pct: 5, tps: null, workers: 1, session: argOf(args, "--session") });

const term = (root, fg, argv0 = "/bin/bash") => ({ address: "x1", pid: root, foreground: fg == null ? null : { pid: fg }, argv: [argv0], created_ms: 1000 });
const wslEnv = (m, extra = {}) => ({ collector: COLLECTOR, fixture: null, sessionDirs: [`${m.home}/.claude`], ns: NS, wsl: true, ...extra });

afterEach(() => setSystemTime());
beforeEach(() => {
  resetApi();
  forgetProbe();
  resetGate();
  api.appHome = WINDOWS_HOME;
});

describe("which mode the app is in", () => {
  test("a Windows app home with a Linux home is WSL mode; a Linux app home is not", () => {
    expect(isWslMode("C:\\Users\\Example\\.config\\herdr-app", "/home/example")).toBe(true);
    expect(isWslMode("c:/Users/Example/.config/herdr-app", "/home/example")).toBe(true);
    expect(isWslMode("/home/example/.config/herdr-app", "/home/example")).toBe(false);
    expect(isWslMode("/noapp", "/nohome")).toBe(false);
    expect(isWslMode(undefined, undefined)).toBe(false);
    expect(isWslMode("C:\\Users\\Example\\.config\\herdr-app", "C:\\Users\\User")).toBe(false); // no guest: nothing to ask
  });
  test("probeEnv says so", async () => {
    api.home = "/home/example";
    api.exec = async () => ({ code: 0, stdout: "\n\n\n\n\n" });
    expect((await probeEnv()).wsl).toBe(true);
    api.appHome = "/home/example/.config/herdr-app";
    expect((await probeEnv()).wsl).toBe(false);
  });
});

describe("one guest process per lookup", () => {
  test("findSession: a single exec and no file read at all", async () => {
    const m = machine({
      "/proc/30/stat": stat(30, "claude", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100"),
      "$H/.claude/sessions/30.json": sessionFile(30),
    });
    const log = [];
    api.exec = guest(m, log);
    const got = await findSession(term(10, 30), "claude-code", wslEnv(m));
    expect(got).toMatchObject({ id: ID, pid: 30, kind: "claude" });
    expect(log.filter(c => c.cmd === "python3").length).toBe(1);
    expect(api.calls.read).toEqual([]);
  });

  test("recheck: a single exec, the same answer; a new id after /clear is taken", async () => {
    const m = machine({ "/proc/30/stat": stat(30, "claude", 10, "500"), "$H/.claude/sessions/30.json": sessionFile(30, "500", OTHER) });
    const log = [];
    api.exec = guest(m, log);
    const got = await recheck({ id: ID, pid: 30, dir: `${m.home}/.claude`, kind: "claude" }, wslEnv(m));
    expect(got).toMatchObject({ id: OTHER, pid: 30, kind: "claude" });
    expect(log.length).toBe(1);
    expect(log[0].args).toContain("--no-walk");
    expect(api.calls.read).toEqual([]);
  });

  test("recheck of an agent with no id of its own asks nothing (it is looked for again from the start)", async () => {
    const m = machine({});
    const log = [];
    api.exec = guest(m, log);
    expect(await recheck({ id: null, pid: 30, dir: null, kind: "none" }, wslEnv(m))).toBeNull();
    expect(log.length).toBe(0);
  });

  test("a guest that does not answer is unsure, never 'no agent': good data stays", async () => {
    api.exec = async () => { throw new Error("wsl.exe: timeout"); };
    const m = machine({});
    expect(await findSession(term(10, 30), "claude-code", wslEnv(m))).toBe(UNSURE);
    expect(await recheck({ id: ID, pid: 30, dir: "/x", kind: "claude" }, wslEnv(m))).toBe(UNSURE);
    api.exec = async () => ({ code: 0, stdout: "not json" });
    expect(await findSession(term(10, 30), "claude-code", wslEnv(m))).toBe(UNSURE);
    api.exec = async () => ({ code: 2, stdout: "" });
    expect(await findSession(term(10, 30), "claude-code", wslEnv(m))).toBe(UNSURE);
    api.exec = async () => ({ code: 0, stdout: JSON.stringify({ files: {}, rollouts: {}, run: null }) }); // the collector's own "failed" answer
    expect(await findSession(term(10, 30), "claude-code", wslEnv(m))).toBe(UNSURE);
  });

  test("a term with neither a foreground nor a root is unsure without a process start", async () => {
    const log = [];
    api.exec = async (...a) => { log.push(a); return { code: 0, stdout: "{}" }; };
    expect(await findSession({ foreground: null }, "claude-code", wslEnv(machine({})))).toBe(UNSURE);
    expect(log.length).toBe(0);
  });
});

// The same question, answered by direct reads (Linux) and by the guest bundle (WSL): the answers must be the same.
describe("the guest answers like the direct reads", () => {
  const cases = {
    "an agent started without a shell is the root process": { files: m => ({ "/proc/20/stat": stat(20, "claude", 1, "500"), "$H/.claude/sessions/20.json": sessionFile(20) }), term: term(20, 20, "claude"), app: "claude-code" },
    "...running a command: found from the child": { files: () => ({ "/proc/40/stat": stat(40, "git", 20, "900"), "/proc/20/stat": stat(20, "claude", 1, "500"), "$H/.claude/sessions/20.json": sessionFile(20) }), term: term(20, 40, "claude"), app: "claude-code" },
    "under a shell, and the shell is never asked": { files: () => ({ "/proc/30/stat": stat(30, "claude", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100"), "$H/.claude/sessions/30.json": sessionFile(30), "$H/.claude/sessions/10.json": sessionFile(10, "100") }), term: term(10, 30), app: "claude-code" },
    "a bare login shell: no agent": { files: () => ({ "/proc/10/stat": stat(10, "bash", 1, "100"), "$H/.claude/sessions/10.json": sessionFile(10, "100") }), term: term(10, 10, "-bash"), app: "claude-code" },
    "a stale file for a reused pid is not accepted": { files: () => ({ "/proc/20/stat": stat(20, "claude", 1, "777"), "$H/.claude/sessions/20.json": sessionFile(20, "500") }), term: term(20, 20, "claude"), app: "claude-code" },
    "a file written in another pid namespace is refused": { files: () => ({ "/proc/20/stat": stat(20, "claude", 1, "500"), "$H/.claude/sessions/20.json": JSON.stringify({ pid: 20, sessionId: ID, procStart: "500", pidDomain: "linux:x:pid:[999]" }) }), term: term(20, 20, "claude"), app: "claude-code" },
    "a file for another pid is refused": { files: () => ({ "/proc/20/stat": stat(20, "claude", 1, "500"), "$H/.claude/sessions/20.json": sessionFile(21) }), term: term(20, 20, "claude"), app: "claude-code" },
    "an agent with no session id (AGY): its process, no id": { files: () => ({ "/proc/30/stat": stat(30, "agy", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100") }), term: term(10, 30), app: "agy" },
    "a failed stat read is unsure": { files: () => ({ "/proc/20/stat": new Error("EIO") }), term: term(20, 20, "claude"), app: "claude-code" },
    "a failed session read is unsure": { files: () => ({ "/proc/20/stat": stat(20, "claude", 1, "500"), "$H/.claude/sessions/20.json": new Error("EIO") }), term: term(20, 20, "claude"), app: "claude-code" },
    "a process that is gone: no agent": { files: () => ({}), term: term(20, 20, "claude"), app: "claude-code" },
    "no foreground named: the shell's terminal group says which": { files: () => ({ "/proc/10/stat": stat(10, "bash", 1, "100", 30), "/proc/30/stat": stat(30, "codex", 10, "500", 30) }), term: term(10, null), app: "codex" },
    "no foreground named, the shell in front: no agent": { files: () => ({ "/proc/10/stat": stat(10, "bash", 1, "100", 10) }), term: term(10, null), app: "codex" },
    "no foreground named, the shell unreadable: unsure": { files: () => ({ "/proc/10/stat": new Error("EIO") }), term: term(10, null), app: "codex" },
    "Codex: the rollout the process holds open": { files: () => ({ "/proc/20/stat": stat(20, "codex", 1, "500") }), fd: { 20: `2026/12/16/rollout-2026-12-16T08-00-00-${RID}.jsonl` }, term: term(20, 20, "codex"), app: "codex" },
    "Codex with no rollout open (0.178): no id": { files: () => ({ "/proc/20/stat": stat(20, "codex", 1, "500") }), term: term(20, 20, "codex"), app: "codex" },
  };
  for (const [name, c] of Object.entries(cases)) {
    test(name, async () => {
      const m = machine(c.files(), c.fd ?? {});
      // direct: the fake machine's files through readTextFile and an `ls` of the fd folder
      const direct = { ...wslEnv(m), wsl: false };
      api.appHome = "/noapp";
      for (const [p, v] of Object.entries(m.virtual)) api.files.set(p, v);
      const want = await (async () => {
        const lookup = await import("../mods/chibi-head/lookup.js");
        const io = {
          read: async p => { const v = m.virtual[p]; if (v instanceof Error) throw v; return v ?? null; },
          ls: async pid => (c.fd?.[pid] ? c.fd[pid].split("/").pop() : ""),
        };
        return lookup.findSession(c.term, c.app, direct, io);
      })();
      api.appHome = WINDOWS_HOME;
      api.exec = guest(m);
      const got = await findSession(c.term, c.app, wslEnv(m));
      expect(got).toEqual(want);
    });
  }
});

// ---------------------------------------------------------------- the header's poll

function scene(m, { status = "working", app = "claude-code", program = "claude" } = {}) {
  api.props = { pane: "p1" };
  api.home = m.home;
  api.panes = [{ pane: "p1", tab: "t1", terminal: "x1", status, app, program: { agent: true, key: program, name: program } }];
  api.spaces = [{ id: "s1", active: true, tabs: [{ id: "t1", active: true, name: "T" }] }];
  api.terminals = [{ address: "x1", pid: 10, foreground: { pid: 30 }, argv: ["/bin/bash"], created_ms: 1000 }];
}
const writeMachine = (m, files) => {
  for (const [p, v] of Object.entries(files)) {
    const path = p.startsWith("/proc/") ? join(m.root, p) : p.replace("$H", m.home);
    mkdirSync(dirname(path), { recursive: true });
    writeFileSync(path, v);
  }
};
async function head() {
  const cx = fakeCx();
  const h = new ChibiHead();
  h.init({}, cx);
  await settle();
  return { h, cx };
}
const execs = log => log.filter(c => c.cmd === "python3");
const kinds = log => execs(log).map(c => c.args[1]);

describe("the header's poll", () => {
  const base = { "/proc/30/stat": stat(30, "claude", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100"), "$H/.claude/sessions/30.json": sessionFile(30) };

  test("the first poll is two guest processes (the lookup, then the numbers); the next ones are ONE", async () => {
    const m = machine(base);
    const log = [];
    api.exec = guest(m, log);
    scene(m);
    const { h, cx } = await head();
    log.length = 0;
    h.poll(cx); await settle();
    expect(kinds(log)).toEqual(["procfiles", "pane"]);
    expect(h.cache.data.session).toBe(ID);
    log.length = 0;
    h.lastRun = 0;
    h.poll(cx); await settle();
    expect(kinds(log)).toEqual(["procfiles"]);             // the lookup and the numbers rode in one process
    const ridden = JSON.parse(argOf(log[0].args, "--run"));      // the numbers were asked for the session the agent had
    expect(ridden.slice(0, 3)).toEqual(["pane", "--session", ID]);
    expect(ridden[ridden.indexOf("--config") + 1]).toBe(`${m.home}/.claude`);     // the account folder goes to the collector, as on Linux
    expect(h.cache.data).toHaveProperty("workers");
    expect(h.cache.key).toBe("30|claude");
    expect(api.calls.read).toEqual([]);
  });

  test("an idle agent that is not due costs nothing", async () => {
    const m = machine(base);
    const log = [];
    api.exec = guest(m, log);
    scene(m, { status: "idle" });
    const { h, cx } = await head();
    h.poll(cx); await settle();
    log.length = 0;
    h.lastRun = Date.now();
    h.poll(cx); await settle();
    expect(log.length).toBe(0);
  });

  test("after /clear the ridden numbers are the old session's and are NOT used: the new session's numbers come from a second run", async () => {
    const m = machine(base);
    const log = [];
    api.exec = guest(m, log);
    scene(m);
    const { h, cx } = await head();
    h.poll(cx); await settle();
    expect(h.cache.data.session).toBe(ID);
    writeMachine(m, { "$H/.claude/sessions/30.json": sessionFile(30, "500", OTHER) });
    log.length = 0;
    h.lastRun = 0;
    h.poll(cx); await settle();
    expect(kinds(log)).toEqual(["procfiles", "pane"]);
    expect(h.known.id).toBe(OTHER);
    expect(h.cache.data.session).toBe(OTHER);
  });

  test("a new process on the pid is never given the old agent's numbers", async () => {
    const m = machine(base);
    api.exec = guest(m);
    scene(m);
    const { h, cx } = await head();
    h.poll(cx); await settle();
    expect(h.cache.data.session).toBe(ID);
    writeMachine(m, { "/proc/30/stat": stat(30, "claude", 10, "999") }); // same pid, started later: the file is stale
    h.lastRun = 0;
    h.poll(cx); await settle();
    expect(h.known.kind).toBe("none");
    expect(h.cache.data.session).toBe("");
  });

  test("a guest that fails keeps the numbers and the agent", async () => {
    const m = machine(base);
    api.exec = guest(m);
    scene(m);
    const { h, cx } = await head();
    h.poll(cx); await settle();
    const before = h.cache;
    api.exec = async () => { throw new Error("wsl.exe: the distribution is starting"); };
    h.lastRun = 0;
    h.poll(cx); await settle();
    expect(h.cache).toBe(before);
    expect(h.known.id).toBe(ID);
  });

  test("an agent with no id of its own: the lookup and the numbers ride together every time", async () => {
    const m = machine({ "/proc/30/stat": stat(30, "agy", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100") });
    const log = [];
    api.exec = guest(m, log);
    scene(m, { app: "agy", program: "agy" });
    const { h, cx } = await head();
    h.poll(cx); await settle();
    expect(h.known.kind).toBe("none");
    log.length = 0;
    h.lastRun = 0;
    h.poll(cx); await settle();
    expect(kinds(log)).toEqual(["procfiles"]);
    expect(h.cache).not.toBeNull();
    expect(JSON.parse(argOf(log[0].args, "--run")).slice(0, 3)).toEqual(["pane", "--session", ""]);
  });

  test("Linux is untouched: direct reads, one exec for the numbers, no procfiles", async () => {
    const m = machine(base);
    api.appHome = "/home/example/.config/herdr-app";
    for (const [p, v] of Object.entries(m.virtual)) api.files.set(p, v);
    const log = [];
    api.exec = guest(m, log);
    scene(m);
    const { h, cx } = await head();
    log.length = 0;
    h.poll(cx); await settle();
    h.lastRun = 0;
    h.poll(cx); await settle();
    expect(kinds(log)).toEqual(["pane", "pane"]);
    expect(api.calls.read.length).toBeGreaterThan(0);
    expect(h.cache.data.session).toBe(ID);
  });
});

describe("the first probe did not answer, and a pane that closes", () => {
  const base = { "/proc/30/stat": stat(30, "claude", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100"), "$H/.claude/sessions/30.json": sessionFile(30) };
  const probes = log => log.filter(c => c.cmd === "sh").length;

  test("is asked again from the poll, with a growing wait, until it answers", async () => {
    const m = machine(base);
    const log = [];
    const good = guest(m, log);
    let answering = false;
    api.exec = async (cmd, args) => { if (cmd === "sh" && !answering) { log.push({ cmd }); throw new Error("wsl.exe: the distribution is starting"); } return good(cmd, args); };
    scene(m);
    const T0 = Date.now();
    setSystemTime(new Date(T0));
    const { h, cx } = await head();
    expect(h.env.probed).toBe(false);
    expect(probes(log)).toBe(1);
    h.poll(cx); await settle();                                   // asks again at once, fails again
    expect(probes(log)).toBe(2);
    setSystemTime(new Date(T0 + 4000));
    h.poll(cx); await settle();
    expect(probes(log)).toBe(2);                                  // within the wait: not yet
    setSystemTime(new Date(T0 + 11_000));
    h.poll(cx); await settle();
    expect(probes(log)).toBe(3);                                  // the wait grew (10 s, then 20 s)
    setSystemTime(new Date(T0 + 20_000));
    h.poll(cx); await settle();
    expect(probes(log)).toBe(3);
    answering = true;
    setSystemTime(new Date(T0 + 40_000));
    h.poll(cx); await settle();
    expect(probes(log)).toBe(4);
    expect(h.env.probed).toBe(true);
    expect(h.env.ns).toBe(NS);
    expect(h.env.sessionDirs).toContain(`${m.home}/.claude`);
    setSystemTime(new Date(T0 + 400_000));
    h.poll(cx); await settle();
    expect(probes(log)).toBe(4);                                  // answered: never again
  });

  test("a closed pane's queued guest process never starts", async () => {
    const m = machine(base);
    const log = [];
    api.exec = guest(m, log);
    scene(m);
    const T0 = Date.now();
    setSystemTime(new Date(T0));
    const { h, cx } = await head();
    log.length = 0;
    const hang = () => new Promise(() => {});
    gated(hang); gated(hang);                                     // other headers' jobs, never ending
    h.poll(cx); await settle();                                   // ours waits for a place
    expect(log.filter(c => c.args?.[1] === "procfiles").length).toBe(0);
    await h.close();                                              // the pane goes
    setSystemTime(new Date(T0 + LEASE_MS + 1));
    h.poll(cx); await settle();                                   // places free up by lease (and the poll sweeps)
    expect(log.filter(c => c.args?.[1] === "procfiles" || c.args?.[1] === "pane").length).toBe(0);
  });
});
