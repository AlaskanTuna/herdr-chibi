import { describe, expect, test } from "bun:test";
import { UNSURE, findSession, recheck } from "./lookup.js";

const NS = "4026531836";
const ID = "02f28a1e-42d7-465f-99b2-d66f7c611782";
const env = { ns: NS, sessionDirs: ["/cfg"] };
const stat = (pid, comm, ppid, start, tpgid = -1) => `${pid} (${comm}) S ${ppid} ${pid} ${ppid} 0 ${tpgid} 0 0 0 0 0 0 0 0 0 20 0 1 0 ${start} 1000 100`;
const file = (pid, start = "500") => JSON.stringify({ pid, sessionId: ID, procStart: start, pidDomain: `linux:x:pid:[${NS}]` });

// A fake machine: files by path; a path may throw.
function io(files, listing = "") {
  return { read: async p => { const v = files[p]; if (v instanceof Error) throw v; return v ?? null; }, ls: async () => listing };
}
const terminal = (root, fg, argv0) => ({ pid: root, foreground: { pid: fg }, argv: [argv0] });

describe("findSession", () => {
  test("an agent started without a shell is the terminal's root process", async () => {
    const files = { "/proc/20/stat": stat(20, "claude", 1, "500"), "/cfg/sessions/20.json": file(20) };
    const got = await findSession(terminal(20, 20, "claude"), "claude-code", env, io(files));
    expect(got).toMatchObject({ id: ID, pid: 20, kind: "claude" });
  });
  test("an agent started without a shell, running a command, is found from the child", async () => {
    const files = { "/proc/40/stat": stat(40, "git", 20, "900"), "/proc/20/stat": stat(20, "claude", 1, "500"), "/cfg/sessions/20.json": file(20) };
    expect((await findSession(terminal(20, 40, "claude"), "claude-code", env, io(files))).pid).toBe(20);
  });
  test("under a shell the agent is a child of the root, and the shell is never asked", async () => {
    const files = {
      "/proc/30/stat": stat(30, "claude", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100"),
      "/cfg/sessions/30.json": file(30), "/cfg/sessions/10.json": file(10, "100"),
    };
    const got = await findSession(terminal(10, 30, "/bin/bash"), "claude-code", env, io(files));
    expect(got.pid).toBe(30);
    // a bare login shell: nothing, and no read of a file for the shell
    const bare = await findSession(terminal(10, 10, "-bash"), "claude-code", env, io({ "/proc/10/stat": stat(10, "bash", 1, "100"), "/cfg/sessions/10.json": file(10, "100") }));
    expect(bare).toBeNull();
  });
  test("a stale file for a reused pid is not accepted", async () => {
    const files = { "/proc/20/stat": stat(20, "claude", 1, "777"), "/cfg/sessions/20.json": file(20, "500") };
    expect(await findSession(terminal(20, 20, "claude"), "claude-code", env, io(files))).toEqual({ id: null, pid: 20, dir: null, kind: "none", start: "777" });
  });
  test("an agent with no session id of its own (AGY, OpenCode) is still an agent: its process is named, with no id", async () => {
    const files = { "/proc/30/stat": stat(30, "agy", 10, "500"), "/proc/10/stat": stat(10, "bash", 1, "100") };
    expect(await findSession(terminal(10, 30, "/bin/bash"), "agy", env, io(files))).toEqual({ id: null, pid: 30, dir: null, kind: "none", start: "500" });
    const child = { ...files, "/proc/44/stat": stat(44, "git", 30, "900") };
    expect(await findSession(terminal(10, 44, "/bin/bash"), "agy", env, io(child))).toEqual({ id: null, pid: 30, dir: null, kind: "none", start: "500" });
  });
  test("a recheck of such an answer asks again, so a session that appears later is found", async () => {
    expect(await recheck({ id: null, pid: 30, dir: null, kind: "none" }, env, io({ "/proc/30/stat": stat(30, "agy", 10, "500") }))).toBeNull();
  });
  test("a failed read is not an answer: unsure, so good data stays", async () => {
    const files = { "/proc/20/stat": new Error("EIO") };
    expect(await findSession(terminal(20, 20, "claude"), "claude-code", env, io(files))).toBe(UNSURE);
    const files2 = { "/proc/20/stat": stat(20, "claude", 1, "500"), "/cfg/sessions/20.json": new Error("EIO") };
    expect(await findSession(terminal(20, 20, "claude"), "claude-code", env, io(files2))).toBe(UNSURE);
  });
  test("a momentary null foreground pid is unsure, not 'no agent'", async () => {
    expect(await findSession({ pid: 20, foreground: { pid: null }, argv: ["claude"] }, "claude-code", env, io({}))).toBe(UNSURE);
    expect(await findSession(null, "claude-code", env, io({}))).toBe(UNSURE);
  });
  test("the app names no foreground process (Codex 0.178 cannot be looked into): the shell's terminal group says which it is", async () => {
    const files = {
      "/proc/10/stat": stat(10, "bash", 1, "100", 30), "/proc/30/stat": stat(30, "codex", 10, "500", 30),
    };
    const term = { pid: 10, foreground: null, argv: ["/bin/bash"] };
    expect(await findSession(term, "codex", env, io(files))).toEqual({ id: null, pid: 30, dir: null, kind: "none", start: "500" });
    // and a Claude whose file is there is still found
    const withFile = { ...files, "/proc/30/stat": stat(30, "claude", 10, "500", 30), "/cfg/sessions/30.json": file(30) };
    expect(await findSession(term, "claude-code", env, io(withFile))).toMatchObject({ id: ID, pid: 30, kind: "claude" });
  });
  test("no foreground named and the shell itself in front: no agent", async () => {
    const files = { "/proc/10/stat": stat(10, "bash", 1, "100", 10) };
    expect(await findSession({ pid: 10, foreground: null, argv: ["/bin/bash"] }, "codex", env, io(files))).toBeNull();
  });
  test("no foreground named and the shell cannot be read: unsure", async () => {
    expect(await findSession({ pid: 10, foreground: null, argv: ["/bin/bash"] }, "codex", env, io({ "/proc/10/stat": new Error("EIO") }))).toBe(UNSURE);
  });
  test("a process that is gone is an answer: none", async () => {
    expect(await findSession(terminal(20, 20, "claude"), "claude-code", env, io({}))).toBeNull();
  });
  test("Codex: the rollout the process holds open", async () => {
    const id = "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b";
    const files = { "/proc/20/stat": stat(20, "codex", 1, "500") };
    const got = await findSession(terminal(20, 20, "codex"), "codex", env, io(files, `rollout-2026-12-16T08-00-00-${id}.jsonl`));
    expect(got).toMatchObject({ id, pid: 20, kind: "codex", start: "500" });
  });
});

describe("recheck", () => {
  const known = { id: ID, pid: 20, dir: "/cfg", kind: "claude" };
  test("a live process with the recorded start time stays, and takes a new id after /clear", async () => {
    const other = "11111111-2222-4333-8444-555555555555";
    const files = { "/proc/20/stat": stat(20, "claude", 1, "500"), "/cfg/sessions/20.json": file(20).replace(ID, other) };
    expect((await recheck(known, env, io(files))).id).toBe(other);
  });
  test("the process is really gone: null", async () => {
    expect(await recheck(known, env, io({}))).toBeNull();
  });
  test("the start time changed (a new process on the pid): null", async () => {
    const files = { "/proc/20/stat": stat(20, "claude", 1, "999"), "/cfg/sessions/20.json": file(20) };
    expect(await recheck(known, env, io(files))).toBeNull();
  });
  test("a failed read keeps the answer: unsure", async () => {
    expect(await recheck(known, env, io({ "/proc/20/stat": new Error("EIO") }))).toBe(UNSURE);
    const files = { "/proc/20/stat": stat(20, "claude", 1, "500"), "/cfg/sessions/20.json": new Error("EIO") };
    expect(await recheck(known, env, io(files))).toBe(UNSURE);
  });
});
