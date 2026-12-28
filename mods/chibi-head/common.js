// Shared by the Chibi tab bar and pane header. Mods cannot import each other's files, so each mod
// holds a copy of this file; a test keeps the two identical. Pure: no app calls.

export function folderText(cwd, home) {
  if (!cwd) return "";
  if (cwd === home) return "~";
  return home && cwd.startsWith(home + "/") ? "~" + cwd.slice(home.length) : cwd;
}

// A title worth showing: not a bare address, program name, path or user@host.
function tellingTitle(p) {
  const raw = p.title ?? "";
  const live = raw.replace(/^[^\p{L}\p{N}\p{Ps}\p{Pi}]+/u, "").replace(/^\[ [!.] \] /, "").trim();
  const path = /^[~/]|^[A-Za-z]:\\/.test(raw.replace(/^[^\p{L}\p{N}~/]+/u, ""));
  const prog = p.program?.name;
  const same = [p.terminal, prog, p.program?.key].some(v => v && live.toLowerCase() === String(v).toLowerCase());
  return live && !same && !path && !live.includes("@") && !/^t\d+$/.test(live) ? live : null;
}

/**
 * What the left side of a pane header says. An agent: its name, then its task (the pane's name,
 * else its live title, else the tab's name when someone named it). A plain program: its name and folder.
 */
export function paneLabels(p, tab, home) {
  if (!p.terminal) return { name: p.title || p.mod || "Pane", detail: "", shell: false };
  const prog = p.program?.name || "Terminal";
  if (p.program?.agent) {
    const task = p.name || tellingTitle(p) || (tab?.tabNamed ? tab.tabName : "") || "";
    return { name: prog, detail: task, shell: false };
  }
  return { name: p.name || prog, detail: folderText(p.cwd, home), shell: true };
}


/** The pane as the mods should see it: a fixture entry for its place in the tab turns a shell into an agent. */
export function seenPane(p, allPanes, tabs, fixture) {
  if (!fixture?.heads || !p.terminal) return { pane: p, data: null };
  const tab = tabs.find(t => t.id === p.tab);
  const list = fixture.heads[String(tab?.index)] ?? [];
  const own = allPanes.filter(q => q.tab === p.tab && q.terminal);
  const h = list[own.findIndex(q => q.pane === p.pane)];
  if (!h) return { pane: p, data: null };
  const pane = { ...p, status: h.status ?? null, app: h.app ?? p.app, name: h.task ?? null,
    program: { ...(p.program ?? {}), key: h.app ?? p.program?.key, name: h.name, agent: true, shell: false } };
  return { pane, data: { model: h.model ?? null, context_pct: h.context_pct ?? null, tps: h.tps ?? null, workers: h.workers ?? null } };
}

/** Most urgent status among a tab's fixture entries (blocked > done > working > idle), or null. */
export function fixtureTabStatus(fixture, tab) {
  const list = fixture?.heads?.[String(tab.index)];
  if (!list?.length) return undefined;
  for (const s of ["blocked", "done", "working", "idle"]) if (list.some(h => h.status === s)) return s;
  return null;
}

/** What a pane frame adds to its text rows: border 2, header 36, terminal padding 16 (top and bottom). */
export const FRAME = 54;

const isNum = v => typeof v === "number" && Number.isFinite(v);

/** Pixel height of a text cell, measured on a lone pane: the area it fills, less the frame, over its rows. */
export function cellHeight({ areaHeight, rows }) {
  if (!isNum(areaHeight) || !isNum(rows) || rows <= 0 || areaHeight <= FRAME) return null;
  return (areaHeight - FRAME) / rows;
}

/** A cell height before any lone pane was seen: about 1.33 times the font size (measured at 14 px: 18.67). */
export const fallbackCellHeight = fontSize => (isNum(fontSize) && fontSize > 0 ? fontSize : 14) * (56 / 42);

/** The pixel box of a pane: its exact width and the height its rows and the frame take. */
export function paneBox({ width, rows, ch }) {
  if (!isNum(width) || !isNum(rows) || !isNum(ch) || rows <= 0 || ch <= 0) return null;
  return { width, height: rows * ch + FRAME };
}

/**
 * Which way "Add A Pane" splits: along the longer side of the real pixel box, so panes form a readable grid.
 * Wider than tall (or square) splits "right" (side by side), taller splits "down". No usable box: right.
 */
export function splitDirection(box) {
  const { width, height } = box ?? {};
  if (!isNum(width) || !isNum(height) || width <= 0 || height <= 0) return "right";
  return width >= height ? "right" : "down";
}

/**
 * Plus. Every click gets an id. Who split for it is kept per id in shared state (`chibi.splitAck`, newest 8),
 * so one click never overwrites another's answer. The bar asks the focused pane's header
 * (`chibi-head.split-<id>`); with no answer after 400 ms it splits beside by itself and marks `bar`, so a late
 * header does nothing. Clicks go through a queue: the next starts only when the tab has the pane of the one before.
 */
export function markSplit(acks, id, by) {
  const next = { ...(acks && typeof acks === "object" ? acks : {}), [id]: by };
  const keys = Object.keys(next);
  for (const k of keys.slice(0, Math.max(0, keys.length - 8))) delete next[k];
  return next;
}

/** A header may split unless the bar already did for this click. */
export const headMayAct = ({ acks, id }) => acks?.[id] !== "bar";

/** One step of the click in flight: `ack` is who split for it ("head", "bar" or null). */
export function splitStep({ ack, elapsed, before, count }) {
  if (count > before) return "done";
  if (elapsed >= 2000) return "giveup";
  if (ack) return "wait";
  return elapsed >= 400 ? "fallback" : "wait";
}

/** env: { send(id), acks(), mark(id, by), fallbackSplit(), paneCount(), now(), later(ms, fn) } */
export class SplitQueue {
  constructor(env) { this.env = env; this.ids = []; this.cur = null; this.n = 0; }

  press() {
    this.ids.push(`${this.env.now()}-${++this.n}`);
    this.pump();
  }

  pump() {
    if (this.cur) return;
    const id = this.ids.shift();
    if (!id) return;
    this.cur = { id, at: this.env.now(), before: this.env.paneCount() };
    this.env.send(id);
    this.env.later(25, () => this.tick());
  }

  tick() {
    const { id, at, before } = this.cur;
    const step = splitStep({ ack: this.env.acks()?.[id] ?? null, elapsed: this.env.now() - at, before, count: this.env.paneCount() });
    if (step === "fallback") {
      this.env.mark(id, "bar");
      this.env.fallbackSplit();
    }
    if (step === "done" || step === "giveup") {
      this.cur = null;
      this.env.later(120, () => this.pump()); // let the new sizes settle before the next split
    } else {
      this.env.later(25, () => this.tick());
    }
  }
}
