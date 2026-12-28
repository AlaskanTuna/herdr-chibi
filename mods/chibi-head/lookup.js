// Finds the session id of the agent in a terminal. No herdr import: the reads come in as `io`
// ({ read(path) -> text or null, throws on a failed read; ls(pid) -> text }), so it is tested with `bun test`.
// Three answers: a session, null (proved: no agent, or it is gone) and UNSURE (a read failed, or the
// foreground pid is momentarily unknown). The caller keeps its good data on UNSURE.
import { acceptSession, agentChain, isShell, parseStat, sessionFromRollout, sessionRecord } from "./logic.js";

export const UNSURE = "unsure";

async function readStat(pid, io) {
  try {
    const text = await io.read(`/proc/${pid}/stat`);
    if (text == null) return { gone: true };
    const proc = parseStat(text);
    return proc ? { proc } : { failed: true };
  } catch { return { failed: true }; }
}

async function claudeSession(pid, proc, env, dirs, io) {
  let failed = false;
  for (const dir of dirs) {
    let text = null;
    try { text = await io.read(`${dir}/sessions/${pid}.json`); } catch { failed = true; continue; }
    const id = acceptSession(sessionRecord(text, pid), proc, env.ns);
    if (id) return { found: { id, pid, dir, kind: "claude" } };
  }
  return { failed };
}

/**
 * The agent in `term` (a terminals() entry): the foreground process or one of its parents inside this
 * terminal, the terminal's root process too when it is not a shell. Claude Code: its sessions file, accepted
 * only for a live process started when the file says. Codex: the rollout file the process holds open. An agent found
 * but with no session id answers kind "none" (id null) with its own pid.
 */
export async function findSession(term, app, env, io) {
  let fg = term?.foreground?.pid;
  const root = term?.pid;
  if (!Number.isInteger(fg) && Number.isInteger(root)) {
    // The app names no foreground process for some agents (Codex 0.178 cannot be looked into): the shell's own stat says which
    // process group runs in front of its terminal. No answer from the shell is a momentary gap, not "no agent".
    const r = await readStat(root, io);
    if (r.failed || r.gone) return UNSURE;
    fg = r.proc.tpgid > 1 ? r.proc.tpgid : root;
  }
  if (!Number.isInteger(fg)) return UNSURE;
  let unsure = false;
  const stats = {};
  for (let pid = fg, n = 0; Number.isInteger(pid) && pid > 1 && n < 8; n++) {
    const r = await readStat(pid, io);
    if (r.failed) { unsure = true; break; }
    if (r.gone) break;
    stats[pid] = r.proc;
    if (pid === root) break;
    pid = r.proc.ppid;
  }
  const rootIsShell = isShell(String(term?.argv?.[0] ?? "")) || isShell(stats[root]?.comm);
  const chain = agentChain(fg, root, pid => stats[pid]?.ppid, rootIsShell);
  for (const pid of chain) {
    if (!stats[pid]) continue;
    const r = await claudeSession(pid, stats[pid], env, env.sessionDirs, io);
    if (r.found) return r.found;
    if (r.failed) unsure = true;
  }
  if (/codex/i.test(app ?? "")) {
    for (const pid of chain) {
      try {
        const id = sessionFromRollout(await io.ls(pid));
        if (id) return { id, pid, dir: null, kind: "codex", start: stats[pid]?.starttime };
      } catch { unsure = true; }
    }
  }
  if (unsure) return UNSURE;
  // An agent with no session id of its own (AGY, OpenCode, a Claude whose file is not written yet): its process is named
  // so the header can still count its workers by terminal. The caller looks again at every poll.
  const alive = chain.filter(pid => stats[pid]);
  return alive.length ? { id: null, pid: alive.at(-1), dir: null, kind: "none", start: stats[alive.at(-1)].starttime } : null;
}

/** The cheap per-tick check of a known answer: still alive, same start, and the file's id (it changes on /clear). */
export async function recheck(known, env, io) {
  if (known.kind === "none" || known.kind === "codex-map") return null; // no id of its own to check: look again from the start
  const r = await readStat(known.pid, io);
  if (r.failed) return UNSURE;
  if (r.gone) return null;
  if (known.kind === "codex") return r.proc.starttime === known.start ? known : null;
  const got = await claudeSession(known.pid, r.proc, env, [known.dir], io);
  if (got.found) return got.found;
  return got.failed ? UNSURE : null;
}
