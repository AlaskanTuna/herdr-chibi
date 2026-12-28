// The Workers list: which pane started each fanout worker, grouped by model. Pure: no app calls, so `bun test` runs it.
// A worker belongs to a pane by the terminal it was started in (fanout writes HC_TERMINAL_ID on the job), and only when
// the job names no terminal, by the session id found for a pane. A worker whose pane cannot be named is not shown.
import { ageText, friendlyModel } from "./logic.js";
import { DOC_REQUEST } from "./order.js";

const isLocal = t => typeof t === "string" && t !== "" && !t.includes("/"); // another machine's terminals are "machine/t1"

/** The active tab of the active space: {tab, remote}, or null. A space on another machine is remote. */
export function selectedTab(spaces) {
  const space = (Array.isArray(spaces) ? spaces : []).find(s => s?.active);
  const tab = space?.tabs?.find(t => t?.active);
  return tab ? { tab: tab.id, remote: space.machine != null } : null;
}

/**
 * Session ids that more than one local terminal holds (a session resumed in a second pane, or a copied id). Such an
 * id says nothing about where a run started, so it is never used to place one: not in the list, not in Tab Stats.
 * `sessions`: {terminal: [session ids]}, as chibi-rest publishes it for every agent in every tab.
 */
export function ambiguousSessions(sessions) {
  const holders = new Map();
  for (const [terminal, ids] of Object.entries(sessions && typeof sessions === "object" ? sessions : {})) {
    if (!isLocal(terminal)) continue;
    for (const id of Array.isArray(ids) ? ids : []) (holders.get(id) ?? holders.set(id, new Set()).get(id)).add(terminal);
  }
  return new Set([...holders].filter(([, set]) => set.size > 1).map(([id]) => id));
}

/**
 * What to ask the collector's `workers` for: the local terminals of the tab's panes with the time each was made (a job
 * older than its terminal is not that terminal's: ids can come back), and the session ids found for those panes.
 * `panes`: [{pane, terminal}]; `terminals`: the app's terminal list; `sessions`: {terminal: [session ids]}.
 * Null when there is nothing local to ask about.
 */
export function workerQuery(panes, terminals, sessions) {
  const created = new Map();
  for (const t of Array.isArray(terminals) ? terminals : []) if (typeof t?.address === "string" && Number.isFinite(t.created_ms)) created.set(t.address, t.created_ms);
  const own = (Array.isArray(panes) ? panes : []).map(p => p?.terminal).filter(isLocal);
  if (!own.length) return null;
  const terms = own.filter(a => created.has(a)).map(a => `${a}:${created.get(a)}`).join(",");
  const unsure = ambiguousSessions(sessions);
  const ids = [...new Set(own.flatMap(a => (Array.isArray(sessions?.[a]) ? sessions[a] : []).filter(s => typeof s === "string" && !unsure.has(s))))].join(",");
  if (!terms && !ids) return null;
  return { terminals: terms, sessions: ids, key: JSON.stringify([terms, ids]) };
}

/**
 * The workers whose pane is known, each with `pane` (its id) and `number` (1 is P1). `panes`: [{pane, terminal}] of
 * the shown tab; `order`: its pane ids in number order. A worker that names a terminal belongs to that terminal's pane
 * or to nobody (its session does not rescue it); one that names none belongs to the pane whose agent has its session.
 */
export function placeWorkers(workers, panes, order, sessions) {
  const byTerminal = new Map();
  const bySession = new Map();
  const unsure = ambiguousSessions(sessions); // held by two panes, here or in another tab: no guess
  for (const p of Array.isArray(panes) ? panes : []) {
    if (!isLocal(p?.terminal)) continue;
    byTerminal.set(p.terminal, p.pane);
    for (const s of Array.isArray(sessions?.[p.terminal]) ? sessions[p.terminal] : []) if (!unsure.has(s)) bySession.set(s, p.pane);
  }
  const out = [];
  for (const w of Array.isArray(workers) ? workers : []) {
    if (!w || typeof w !== "object") continue;
    const pane = typeof w.terminal === "string" && w.terminal !== "" ? byTerminal.get(w.terminal) : typeof w.session === "string" ? bySession.get(w.session) : undefined;
    const at = pane === undefined ? -1 : (Array.isArray(order) ? order : []).indexOf(pane);
    if (at >= 0) out.push({ ...w, pane, number: at + 1 });
  }
  return out;
}

const startedAt = w => { const t = Date.parse(w?.since); return Number.isNaN(t) ? null : t; };
const byStart = (a, b) => (a.at ?? Infinity) - (b.at ?? Infinity);

const KINDS = { subagent: "Subagent", helper: "Helper" };

/**
 * One group per kind of worker and model name as it reads ("Muse Ember 1.1"), oldest first. Its time is the longest running worker's.
 * Each group: {key, title, times, age, count, chips, members} (`times` is "×3" or ""; `title` is the name and times); a member is {title, age, chips} for one worker.
 */
export function groupWorkers(placed, now) {
  const groups = new Map();
  for (const w of Array.isArray(placed) ? placed : []) {
    const name = w.label ?? friendlyModel(w.model);
    const kind = KINDS[w.kind] ?? "Fanout";
    const key = kind === "Fanout" ? name : `${kind} ${name}`;
    const g = groups.get(key) ?? groups.set(key, { key, name, kind, list: [] }).get(key);
    g.list.push({ ...w, at: startedAt(w) });
  }
  const ageOf = at => (at === null || at === undefined ? "" : ageText(now - at));
  const extra = w => ({ ...(w.helper ? { peek: w.helper } : {}), ...(w.status === "blocked" ? { needs: true } : {}) }); // a helper agent's terminal, and whether it asks something
  const chips = w => (Number.isFinite(w.number) ? [{ number: w.number, pane: w.pane }] : []); // test data may have no pane
  return [...groups.values()].map(g => {
    const list = g.list.sort(byStart);
    const seen = new Map();
    for (const w of list) for (const c of chips(w)) if (!seen.has(c.number)) seen.set(c.number, c);
    return {
      key: g.key, name: g.name, kind: g.kind, count: list.length, at: list[0].at,
      times: list.length > 1 ? `×${list.length}` : "",
      title: list.length > 1 ? `${g.name} ×${list.length}` : g.name,
      age: ageOf(list[0].at),
      chips: [...seen.values()].sort((a, b) => a.number - b.number),
      members: list.map(w => ({ title: g.name, age: ageOf(w.at), chips: chips(w), ...extra(w) })),
      ...(list.length === 1 ? extra(list[0]) : list.some(w => w.status === "blocked") ? { needs: true } : {}),
    };
  }).sort(byStart).map(({ at: _at, ...g }) => g);
}

/** The rows to draw: a group is one row (it opens when it has several workers and its key is in `open`). */
export function rowModels(groups, open) {
  const rows = [];
  for (const g of groups) {
    const several = g.count > 1;
    const isOpen = several && open.has(g.key);
    rows.push({ id: `g-${g.key}`, kind: several ? "group" : "single", key: g.key, name: g.name, what: g.kind, times: g.times, title: g.title, age: g.age, chips: g.chips, open: isOpen, indent: 0, needs: g.needs, peek: g.peek });
    if (isOpen) g.members.forEach((m, i) => rows.push({ id: `m-${g.key}-${i}`, kind: "member", key: g.key, name: g.name, what: g.kind, times: "", title: m.title, age: m.age, chips: m.chips, open: false, indent: 14, needs: m.needs, peek: m.peek }));
  }
  return rows;
}

// Widths in px at the sidebar's text sizes: a chip with the gap before it, and the "+N" text with its gap.
export const CHIP_W = 22;
export const MORE_W = 20;

/** The chips that fit in `room` px, then how many are left out. One chip always stays: it is the point of the row. */
export function fitChips(chips, room) {
  const list = Array.isArray(chips) ? chips : [];
  for (let k = list.length; k >= 1; k--) {
    if (k * CHIP_W + (k < list.length ? MORE_W : 0) <= room) return { shown: list.slice(0, k), more: list.length - k };
  }
  return list.length ? { shown: list.slice(0, 1), more: list.length - 1 } : { shown: [], more: 0 };
}

const ROW_INNER = 203; // a row's content: the list's 240 less borders and padding (measured)
const FIXED = 9 + 8 + 8; // the mark and its gap, then the gap before the chips

/** The px the chips may take on a row's second line: what the kind and the count ("Subagent ×2", 13 px, about 7.3 a letter) leave. */
export function chipRoom({ kind, times = "", indent = 0 }) {
  return Math.max(0, ROW_INNER - FIXED - Math.ceil([kind, times].filter(Boolean).join(" ").length * 7.3) - indent);
}

/** The app stops the shell after this long; the shell's own limit (below) is shorter, so hc is ended first by `timeout`. */
export const EXEC_TIMEOUT_MS = 8000;
export const HC_TIMEOUT_S = 4;

/**
 * The shell command that asks the core for the app document. `exec` kills only the shell when it times out, which would
 * leave a hung `hc connect` running; `timeout` inside the command ends hc itself (TERM, then KILL a second later).
 * Where `timeout` does not exist the command still runs, limited by the app's timeout alone.
 */
export function orderCommand(seconds = HC_TIMEOUT_S) {
  return `PATH="$HOME/.local/bin:$PATH"; T=; command -v timeout >/dev/null 2>&1 && T="timeout -k 1 ${Math.max(1, Math.floor(seconds))}"; ` +
    `printf '%s\\n' '${DOC_REQUEST}' | $T hc connect`;
}

/** The Windows app with its terminals in WSL: its own folder is a Windows path, the home a Linux one. Every process starts through wsl.exe there. */
export const isWslMode = (appHomePath, homePath) => /^[A-Za-z]:[\\/]/.test(String(appHomePath ?? "")) && String(homePath ?? "").startsWith("/");

/** After a pane change, ask once more this long after the first answer: the core's document can lag the app's pane list. */
export const RECHECK_MS = 2000;

/**
 * What the pane-order sync does. `mode`: "change" (the pane list is not the one last asked about), "recheck" (the follow-up
 * after a change) or "periodic" (the 10 s beat, for three or more panes). Cheaper than a beat for two panes: one extra
 * question per change instead of one every 10 s for as long as the tab stays split.
 */
export function orderPlan({ mode, key, askedKey, now, retryAt, shownPanes }) {
  if (mode === "periodic") return { fetch: shownPanes >= 3 && now >= retryAt, recheck: false };
  if (mode === "recheck") return { fetch: key === askedKey, recheck: false };
  const fetch = key !== askedKey && now >= retryAt;
  return { fetch, recheck: fetch };
}

/** How long to wait after the core did not answer: 5 s at first, a minute once it has failed three times in a row. */
export const orderRetryDelay = fails => (fails >= 3 ? 60_000 : 5_000);

/** An answer older than this is not shown: its jobs may have ended, and the age of a row is worked out from its start. */
export const ANSWER_MAX_AGE_MS = 10_500;

/** The workers of a cached answer while it is fresh (`at` = when it was made), else none. */
export function shownWorkers(entry, now) {
  if (!entry || !Array.isArray(entry.workers) || !Number.isFinite(entry.at)) return [];
  const age = now - entry.at;
  return age >= 0 && age <= ANSWER_MAX_AGE_MS ? entry.workers : [];
}

/** How long the rows of a stale answer stay on screen, without ages, while the new answer is on its way. */
export const STALE_GRACE_MS = 3000;

/**
 * What to draw for the shown tab: the rows of a fresh answer with their ages; the rows of a stale one for STALE_GRACE_MS from
 * the moment `since` was set (the caller keeps it; null starts the wait), with no age, since the answer cannot say any more
 * that those jobs still run; then nothing. `vouched` says the ages may be shown.
 */
export function viewWorkers(entry, now, since) {
  if (!entry || !Array.isArray(entry.workers) || !Number.isFinite(entry.at) || now < entry.at) return { workers: [], vouched: false, since: null };
  if (now - entry.at <= ANSWER_MAX_AGE_MS) return { workers: entry.workers, vouched: true, since: null };
  const from = Number.isFinite(since) ? since : now;
  return { workers: now - from <= STALE_GRACE_MS ? entry.workers : [], vouched: false, since: from };
}

/** The same groups with no time text (rows of an answer too old to say how long a job has run). */
export const blankAges = groups => groups.map(g => ({ ...g, age: "", members: g.members.map(m => ({ ...m, age: "" })) }));

/**
 * The last good answer of the collector for each tab: {key, workers}, at most `max` tabs, least recently used dropped.
 * A tab's list is only ever read back for that tab, so a switch shows the tab's own last answer at once (the new question
 * is already on its way) and never another tab's workers.
 */
export class WorkersCache {
  constructor(max = 8) { this.max = max; this.map = new Map(); }
  get size() { return this.map.size; }
  get(tab) {
    if (!this.map.has(tab)) return null;
    const v = this.map.get(tab);
    this.map.delete(tab);
    this.map.set(tab, v);
    return v;
  }
  set(tab, key, workers, now = Date.now()) {
    if (typeof tab !== "string" || tab === "") return;
    this.map.delete(tab);
    this.map.set(tab, { key, workers: Array.isArray(workers) ? workers : [], at: now });
    while (this.map.size > this.max) this.map.delete(this.map.keys().next().value);
  }
}
