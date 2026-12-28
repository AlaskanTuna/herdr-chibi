// Pure logic for the Chibi pane header: no app calls, so it can be tested with `bun test`.
import { paneNumbers } from "./order.js";

/** Room the pane chip takes at the left of the header: the chip (about 22 px) and the gap after it. */
export const CHIP_ROOM = 34;

/**
 * "P2": the pane's number among the panes of its tab, as the sidebar numbers them (same order, same function). Only
 * a tab with two or more panes shows one. `order` is the sidebar's published order (it may be old); `live` is the
 * ids of the tab's panes now, in the app's own order.
 */
export function paneChip(pane, order, live) {
  const ids = paneNumbers(order, Array.isArray(live) ? live : []);
  const at = ids.indexOf(pane);
  return ids.length >= 2 && at >= 0 ? `P${at + 1}` : null;
}
/**
 * The context face and percent. Green below 40, yellow from 40 to 69, pink from 70, judged on the
 * rounded number the person reads. Null when the value is missing.
 */
export function contextFace(value) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return null;
  const pct = Math.min(100, Math.round(value));
  const [face, tone] = pct < 40 ? ["[^_^]", "ok"] : pct < 70 ? ["[o_o]", "warn"] : ["[>_<]", "hot"];
  return { face, pct, tone, text: `${face} ${pct}%` };
}

const WORD = { glm: "GLM", gpt: "GPT", agy: "AGY", opencode: "OpenCode" };
const FAMILY = /^(opus|sonnet|haiku|fable|mythos)$/;
const isNum = t => /^\d+$/.test(t);
const cap = t => WORD[t.toLowerCase()] ?? t[0].toUpperCase() + t.slice(1);

// "5", "5" -> "5.5": consecutive small numbers are one version.
function words(tokens) {
  const out = [];
  for (const t of tokens) {
    if (isNum(t) && t.length <= 2 && isNum(out.at(-1) ?? "")) out[out.length - 1] += `.${t}`;
    else out.push(t);
  }
  return out;
}

/** "claude-opus-5-5" -> "Opus 5.5", "gpt-6.3-astra" -> "GPT-6.3 Astra". Null when there is no usable id. */
export function friendlyModelName(raw) {
  if (typeof raw !== "string") return null;
  let id = raw.trim().replace(/\[[^\]]*\]$/, "").trim();
  if (!id || /[<>]/.test(id)) return null;
  id = id.split("/").pop().replace(/-\d{8}$/, "");
  const lower = id.toLowerCase();
  let m = lower.match(/^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?$/);
  if (m && FAMILY.test(m[1])) return `${cap(m[1])} ${m[2]}${m[3] ? `.${m[3]}` : ""}`;
  m = lower.match(/^claude-(\d+)(?:-(\d{1,2}))?-([a-z]+)$/);
  if (m && FAMILY.test(m[3])) return `${cap(m[3])} ${m[1]}${m[2] ? `.${m[2]}` : ""}`;
  const tokens = words(id.split(/[-_ ]+/).filter(Boolean));
  if (!tokens.length) return null;
  if (tokens[0].toLowerCase() === "gpt" && tokens.length > 1 && /^\d/.test(tokens[1])) {
    return [`GPT-${tokens[1]}`, ...tokens.slice(2).map(cap)].join(" ");
  }
  return tokens.map(cap).join(" ");
}

export const countWords = n => `${n} ${n === 1 ? "Worker" : "Workers"}`;

const CHAR = 7.9;   // px per character of the 13 px monospace text in the header
const GAP = 16;     // px between right-hand items, and between them and the left side
const textWidth = s => Math.ceil(s.length * CHAR);

/** Right-hand header items in board order; anything missing is left out. */
export function headerItems(data) {
  const items = [];
  const push = (key, text, tone) => items.push({ key, text, tone, width: textWidth(text) });
  const model = friendlyModelName(data?.model);
  if (model) push("model", model, "model");
  const face = contextFace(data?.context_pct);
  if (face) push("context", face.text, face.tone);
  if (typeof data?.tps === "number" && Number.isFinite(data.tps) && data.tps > 0) push("tps", `${Math.round(data.tps)} TPS`, "info");
  if (Number.isInteger(data?.workers) && data.workers > 0) push("workers", countWords(data.workers), "info");
  return items;
}

/** In a narrow pane the right side drops TPS first, then workers, then model, then context. */
const DROP_ORDER = ["tps", "workers", "model", "context"];

/**
 * Which right-hand items fit beside a left side that needs `left` px, in a header `width` px wide.
 * The left side keeps its room, so nothing overlaps. `leftMin` is the room it keeps when only one item is left
 * (the context face is worth more than the end of a long task).
 */
export function fitHeader({ width, items, left, leftMin = left }) {
  let kept = items.slice();
  const need = (list, room) => room + GAP + list.reduce((s, i) => s + i.width, 0) + Math.max(0, list.length - 1) * GAP;
  const fits = list => need(list, list.length > 1 ? left : leftMin) <= width;
  for (const key of DROP_ORDER) {
    if (kept.length === 0 || fits(kept)) break;
    kept = kept.filter(i => i.key !== key);
  }
  return kept.length && fits(kept) ? kept : [];
}

const BRANCH_MAX = 28;
/**
 * The branch beside the task, or null. It is the first thing a narrow header drops: it shows only when every right-hand
 * item is kept and the task still has its room. `left`: the width of everything left of the task.
 */
export function fitBranch({ branch, detail, width, left, items, kept }) {
  if (typeof branch !== "string" || !branch || branch === detail || kept.length < items.length) return null;
  const text = branch.length > BRANCH_MAX ? branch.slice(0, BRANCH_MAX - 1) + "…" : branch;
  const task = Math.min(String(detail ?? "").length * 8, 160);
  const right = kept.reduce((s, i) => s + i.width + GAP, 0);
  return left + task + GAP + text.length * 8 + right <= width ? text : null;
}

const ID_RE = /^[A-Za-z0-9_-]{1,80}$/;

/** `/proc/<pid>/stat`: the name (it may hold spaces and brackets), the parent and the start time in ticks. */
export function parseStat(text) {
  if (typeof text !== "string") return null;
  const open = text.indexOf("("), close = text.lastIndexOf(")");
  if (open < 0 || close < open) return null;
  const rest = text.slice(close + 2).split(" ");
  const ppid = Number(rest[1]);
  if (rest.length < 20 || !Number.isInteger(ppid) || !/^\d+$/.test(rest[19])) return null;
  return { comm: text.slice(open + 1, close), ppid, starttime: rest[19], tpgid: Number(rest[5]) }; // tpgid: the group in front of its terminal
}

/**
 * Claude Code's `<config>/sessions/<pid>.json`, only for the pid we asked about. `procStart` is the process
 * start time in ticks (field 22 of /proc/<pid>/stat), `pidDomain` ends in the pid namespace, `pid:[inode]`.
 */
export function sessionRecord(text, pid) {
  try {
    const o = JSON.parse(text);
    if (!o || o.pid !== pid || typeof o.sessionId !== "string" || !ID_RE.test(o.sessionId)) return null;
    const start = o.procStart;
    const ns = typeof o.pidDomain === "string" ? o.pidDomain.match(/pid:\[(\d+)\]$/)?.[1] ?? null : null;
    return { id: o.sessionId, procStart: typeof start === "string" || typeof start === "number" ? String(start) : null, ns };
  } catch { return null; }
}

/**
 * Is this record about the process running now? Claude leaves old files behind, and pids get reused, so the
 * process must be alive, in the same pid namespace, and started when the file says. A file with no start
 * time is only trusted for a process called claude.
 */
export function acceptSession(rec, proc, ns) {
  if (!rec || !proc) return null;
  if (rec.ns && ns && rec.ns !== String(ns)) return null;
  if (rec.procStart != null) return rec.procStart === proc.starttime ? rec.id : null;
  return /^claude/i.test(proc.comm ?? "") ? rec.id : null;
}

const SHELLS = /^(?:-?)(?:ba|z|fi|da|k|c|tc|a)?sh$|^(?:-?)(?:pwsh|nu|elvish|xonsh)$/;

/** Is this process name (or path, or login "-bash") a shell? */
export const isShell = name => typeof name === "string" && SHELLS.test(name.split("/").pop());

/**
 * The processes to ask about: the terminal's foreground process, then its parents, up to the terminal's root
 * process. The root is included when it is not a shell (an agent started directly, as the + menu does) and
 * left out when it is (anything above a shell is not this terminal's). A tool the agent started (git, bun) is
 * in the foreground while the agent is its parent.
 */
export function agentChain(fg, root, parentOf, rootIsShell) {
  const chain = [];
  let pid = fg;
  while (Number.isInteger(pid) && pid > 1 && !chain.includes(pid) && chain.length < 8) {
    if (pid === root && rootIsShell) break;
    chain.push(pid);
    if (pid === root) break;
    pid = parentOf(pid);
  }
  return chain;
}

/** A pane on another machine: its pids mean nothing here. */
export const isRemote = ({ machine, terminal }) => machine != null || /\//.test(terminal ?? "");

/** Names an agent in a pane: its process and its program. A new agent has a new key. */
export const agentKey = (pid, program) => (Number.isInteger(pid) ? `${pid}|${program ?? ""}` : null);

/**
 * Is it time to run the collector again? Working and blocked agents every tick (5 s); an idle, finished or
 * unknown one only after 20 s, since nothing moves, but at once when its status changed or it has no numbers yet.
 * `slow` (WSL mode, where every process starts through wsl.exe): working and blocked every 10 s, the rest every 40 s.
 */
export function pollDue({ status, ranStatus, lastRun, now, hasData, slow = false }) {
  if (!hasData || status !== ranStatus) return true;
  if (status === "working" || status === "blocked") return !slow || now - lastRun >= 9_000;
  return now - lastRun >= (slow ? 39_000 : 20_000);
}

/** A forced check (the foreground process changed) is a cheap file check; the collector runs only for a new agent or when due. */
export const shouldCollect = ({ force, changed, due }) => !force || changed || due;

/**
 * The arguments of the collector's `pane` command. Its running-workers count follows the Workers list: runs that started
 * in this pane's terminal (after the terminal was made), and runs that name no terminal when their session is this pane's
 * agent. A session counts only as the list knows it: published for this terminal (`sessions`, as chibi-rest writes it:
 * {terminal: [session ids]}) and held by no other local terminal, else `--no-session-runs`.
 */
export function paneArgs({ session, agent, terminal, created, sessions, config }) {
  const map = sessions && typeof sessions === "object" ? sessions : {};
  const ids = t => (Array.isArray(map[t]) ? map[t] : []);
  const mine = String(session ?? "").split(",").filter(Boolean); // a Codex pane can have several thread ids
  const countable = mine.length > 0 && mine.every(id => {
    const holders = Object.keys(map).filter(t => !t.includes("/") && ids(t).includes(id));
    return holders.length === 1 && holders[0] === terminal;
  });
  const args = ["pane", "--session", String(session ?? ""), "--agent", agent];
  if (terminal && Number.isFinite(created)) args.push("--terminals", `${terminal}:${created}`);
  if (!countable) args.push("--no-session-runs");
  if (config) args.push("--config", config); // a Claude pane: the account folder its session is registered in
  return args;
}

/**
 * What a new lookup answer means for the numbers on show. `reset`: it is another agent (another process or start time, or a
 * Claude session with another id), so the old numbers must go. `changed`: ask the collector now (also when only the set of
 * Codex thread ids moved, such as a short-lived helper thread); the numbers stay on show meanwhile. The ids of a Codex pane
 * are compared as a set: the order is the collector's, not a change.
 */
export function agentChange(prev, next) {
  if (!prev) return { reset: true, changed: true };
  const sameProc = prev.pid === next.pid && String(prev.start ?? "") === String(next.start ?? "");
  const set = k => [...new Set(String(k.id ?? "").split(",").filter(Boolean))].sort().join(",");
  const codex = prev.kind === "codex-map" || next.kind === "codex-map" || prev.kind === "none" || next.kind === "none";
  const sameIds = codex && prev.kind !== "claude" && next.kind !== "claude" ? set(prev) === set(next) : prev.id === next.id;
  const reset = !sameProc || (!codex && prev.id !== next.id) || (prev.kind === "claude") !== (next.kind === "claude");
  return { reset, changed: reset || !sameIds };
}

/** The cached numbers, only while the pane still holds the agent they were read for. */
export const dataFor = (cache, key) => (cache && key && cache.key === key ? cache.data : null);

const ROLLOUT = /rollout-.*?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl/;

/** The session id in the name of a Codex rollout file (`rollout-<time>-<id>.jsonl`), or null. */
export function sessionFromRollout(text) {
  const m = typeof text === "string" ? text.match(ROLLOUT) : null;
  return m ? m[1] : null;
}
