// Chibi pane header: agent and task on the left; model, context face, TPS and workers on the right.
// Agent facts come from the collector's `pane` command, asked about every 5 seconds for a visible agent
// pane of the shown tab, with exec and a timeout, one run at a time, never on the draw path. The last
// good answer is kept, but only while the pane still holds the same agent. No session id, no guess:
// only what is known is shown. A pane on another machine shows no numbers.
// Shows the pane's number (P1, P2) when its tab has two or more panes: the same number the sidebar's Workers
// list shows, from the same order (`chibi.order`, published by the sidebar) and the same function.
// Also answers "split" from the tab bar's plus button, because only the header knows its pane's pixel width.
import { View, div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { checking, exec, focused, home, nextCommand, panes, props, run, setShared, settings, shared, spaces, terminals, window } from "herdr";
import { CHIP_ROOM, agentChange, agentKey, dataFor, fitBranch, fitHeader, headerItems, isRemote, paneArgs, paneChip, pollDue, shouldCollect } from "./logic.js";
import { cellHeight, fallbackCellHeight, headMayAct, markSplit, paneBox, paneLabels, seenPane, splitDirection } from "./common.js";
import { probeEnv } from "./env.js";
import { gated, sweep } from "./gate.js";
import { helpersOf } from "./order.js";
import { UNSURE, findSession, recheck } from "./session.js";

const C = {
  fg: "#f3f4fb", mu: "#c3c7da", dim: "#a0a4bd", ring: "#ff8fa9",
  model: "#d7afff", info: "#87d7ff", ok: "#a9dcae", warn: "#ffd787", hot: "#ff8fa9",
};
// The pane body is nearly opaque dark glass (measured: about 85 percent over the scene picture); the header matches it.
const TINT = "#0e122aeb";
const POLL = 5000;
const SETTLE = 150; // ms after a size change before a size is trusted

export default class ChibiHead extends View {
  init(_props, cx) {
    this.width = 600;
    this.lastResize = 0;
    this.env = { fixture: null, collector: "" };
    this.known = null;     // the agent proved for this pane: {id, pid, dir, kind}; its pid names the agent
    this.cache = null;     // the last good collector answer: {key, data}, key = the agent's pid and program
    this.negUntil = 0;     // after a proved miss, do not look again before this time
    this.lastRun = 0;
    this.ranStatus = null;
    this.lastFg = null;    // the foreground pid last seen: a change is checked at once
    this.busy = false;
    this.again = false;    // a change came while a run was going: check once more after it
    this.ready = false;
    this.closed = false;   // the pane is gone: a queued guest process of ours must not start
    this.probeAt = 0;      // a probe that failed is asked again, after a growing wait
    this.probeTries = 0;
    this.probing = false;
    this.area = null;
    if (checking()) return;
    cx.spawn(async cx => {
      this.useEnv(await probeEnv());
      this.ready = true;
      cx.notify();
      // Staggered: every header starts at its own point of the 5 seconds.
      const pane = String(props()?.pane ?? "");
      let h = 0;
      for (const c of pane) h = (h * 31 + c.charCodeAt(0)) % 997;
      cx.timer.after((h * POLL) / 997, cx => { this.poll(cx); cx.timer.every(POLL, cx => this.poll(cx)); });
    });
    // Commands from the bar. A failure in one must never end this loop: the plus button depends on it.
    cx.spawn(async cx => {
      for (let fails = 0; fails < 5;) {
        try {
          const c = await nextCommand();
          fails = 0;
          const m = /^split-(.+)$/.exec(c);
          if (m) this.split(cx, m[1]);
        } catch { fails++; }
      }
    });
  }

  // ------------------------------------------------------------- plus

  // The focused pane's header answers. Its width is exact and live; its rows come from the terminal view,
  // its cell height from a lone pane (see calibrate). It acknowledges at once, so the bar does not split too,
  // then waits for a size that changed a moment ago to settle. Any failure ends in a plain split beside.
  split(cx, id) {
    if (focused()?.pane !== props()?.pane || !headMayAct({ acks: shared("chibi.splitAck"), id })) return;
    setShared("chibi.splitAck", markSplit(shared("chibi.splitAck"), id, "head"));
    const go = () => {
      let direction = "right";
      try { direction = this.direction(); } catch { /* split beside */ }
      try { run("pane.split", { direction, pane: props().pane }); } catch { /* nothing more to try */ }
    };
    const wait = SETTLE - (Date.now() - this.lastResize);
    if (wait > 0) cx.timer.after(wait + 20, go); else go();
  }

  direction() {
    const p = panes().find(q => q.pane === props()?.pane);
    const t = p?.terminal ? terminals().find(x => x.address === p.terminal) : null;
    const rows = p?.scroll?.len ?? t?.rows ?? null;
    const zoom = Number(settings()?.zoom) || 1;
    const ch = shared("chibi.ch")?.v ?? fallbackCellHeight(settings()?.font_size);
    return splitDirection(paneBox({ width: this.width / zoom, rows, ch }));
  }

  // A lone (or zoomed) pane fills the whole pane area, so its rows give the cell height: the same
  // for every pane afterwards. Shared once, only when it changes.
  calibrate() {
    const area = shared("chibi.area");
    const p = panes().find(q => q.pane === props()?.pane);
    if (!area || !p?.scroll?.len) return;
    const alone = panes().filter(q => q.tab === p.tab).length === 1 || p.zoomed;
    if (!alone) return;
    const v = cellHeight({ areaHeight: area.h, rows: p.scroll.len });
    const have = shared("chibi.ch")?.v;
    if (v && (!have || Math.abs(v - have) > 0.05)) setShared("chibi.ch", { v });
  }

  useEnv(env) {
    this.env = { ...env, alive: () => !this.closed };
  }

  // The first probe did not answer (the distribution was still starting): the header ran on defaults. Ask again from the poll,
  // after 10 s, 20 s, 40 s ... up to 5 minutes, until it answers.
  reprobe(cx) {
    this.probing = true;
    cx.spawn(async cx => {
      try {
        const env = await probeEnv();
        if (env.probed) { this.useEnv(env); this.probeTries = 0; cx.notify(); }
        else { this.probeTries++; this.probeAt = Date.now() + Math.min(5000 * 2 ** this.probeTries, 300_000); }
      } catch { this.probeAt = Date.now() + 60_000; } finally { this.probing = false; }
    });
  }

  async close() { this.closed = true; }

  // ------------------------------------------------------------- numbers

  // Only a visible agent pane in the shown tab, and never two runs at once. Test data with fake
  // agents skips the collector; `"poll_shells": true` in the test file asks it about plain shells too.
  // `force`: the foreground process changed, so check the agent now instead of on the 5 second beat.
  poll(cx, force = false) {
    sweep(); // guest places held too long are given up (gate.js)
    if (!this.ready || window()?.visible === false) return;
    if (this.env.probed === false && !this.probing && Date.now() >= this.probeAt) this.reprobe(cx);
    if (this.busy) { if (force) this.again = true; return; }
    const f = this.env.fixture;
    const all = panes();
    const own = all.find(p => p.pane === props()?.pane);
    const spaceList = spaces();
    const tabs = spaceList.find(s => s.active)?.tabs ?? [];
    const tab = tabs.find(t => t.active);
    if (!own?.terminal || !tab || own.tab !== tab.id) return;
    if (isRemote({ machine: spaceList.find(s => s.tabs.some(t => t.id === own.tab))?.machine, terminal: own.terminal })) return;
    if (f && (seenPane(own, all, tabs, f).data || !f.poll_shells)) return;
    if (!own.program?.agent && !f?.poll_shells) return;
    const term = terminals().find(t => t.address === own.terminal);
    // A hiccup in the terminal list or a momentary unknown foreground pid: keep what we have.
    if (!term) return; // an unnamed foreground process is found from the shell (lookup.js)
    if (!force && !this.known && Date.now() < this.negUntil) return;
    const due = pollDue({ status: own.status, ranStatus: this.ranStatus, lastRun: this.lastRun, now: Date.now(), hasData: Boolean(this.cache), slow: this.env.wsl });
    if (!force && this.known && !due) return;
    this.busy = true;
    const app = own.app || own.program?.key || "";
    const program = own.program?.key;
    const wanted = a => paneArgs({ session: a.id ?? "", agent: app, terminal: term.address, created: term.created_ms, sessions: shared("chibi.paneSessions"), config: a.kind === "claude" ? a.dir : null });
    // In WSL mode every process start is dear: when the numbers are likely to be wanted too, they ride in the process that looks
    // at the agent (asked for the session it had), and are used only when the lookup still says the same.
    const ride = this.env.wsl && this.known && (!force || due) ? { args: wanted(this.known), out: null } : null;
    cx.spawn(async cx => {
      try {
        let known = this.known ? await recheck(this.known, this.env, ride) : null;
        if (known === UNSURE) return;                      // a read failed: keep everything
        if (!known) known = await findSession(term, app, this.env, ride);
        if (known === UNSURE) return;
        // Codex 0.178 cannot be looked into (its process is not dumpable, so the open rollout file cannot be seen): the thread
        // ids the Workers list uses for this terminal (found from Codex's own log databases by chibi-rest) stand in.
        // The list counts only while it belongs to this very process (pid and start time, chibi.paneProcs): a Codex quit and
        // started again in the same shell has other threads, and the old list may be published for a while longer.
        const mine = shared("chibi.paneProcs")?.[term.address];
        if (known?.kind === "none" && /codex/i.test(app) && mine && mine.pid === known.pid && String(mine.start) === String(known.start)) {
          const ids = shared("chibi.paneSessions")?.[term.address];
          const list = Array.isArray(ids) ? ids.filter(x => typeof x === "string" && /^[A-Za-z0-9_-]{1,80}$/.test(x)) : [];
          if (list.length) known = { id: list.join(","), pid: known.pid, start: known.start, dir: null, kind: "codex-map" };
        }
        if (!known) {                                      // proved: no agent here (or it is gone)
          this.known = null; this.cache = null; this.negUntil = Date.now() + 15_000; cx.notify();
          return;
        }
        const { reset, changed } = agentChange(this.known, known);
        if (reset) this.cache = null; // another agent: its numbers must not stay; a moved set of thread ids keeps them until the new ones come
        this.known = known;
        if (!shouldCollect({ force, changed, due })) return; // the same agent: the cheap file check was all
        const args = wanted(known);
        let d = ride?.out && !changed && JSON.stringify(ride.args) === JSON.stringify(args) ? ride.out : null;
        if (!d) {
          const go = () => exec("python3", [this.env.collector, ...args], { timeout: 8000 });
          const r = this.env.wsl ? await gated(go, this.env.alive) : await go();
          if (r.code !== 0) throw new Error("collector exit " + r.code);
          d = JSON.parse(r.stdout);
        }
        if (d && typeof d === "object") {
          this.cache = { key: agentKey(known.pid, program), data: d };
          this.lastRun = Date.now();
          this.ranStatus = own.status;
          cx.notify();
        }
      } catch { /* keep the last good data */ } finally {
        this.busy = false;
        if (this.again) { this.again = false; cx.timer.after(0, cx => this.poll(cx, true)); }
      }
    });
  }

  // ------------------------------------------------------------------ draw

  render(cx) {
    const pane = props()?.pane;
    const all = panes();
    const real = all.find(p => p.pane === pane);
    if (!real) return div();
    const spaceList = spaces();
    const tabs = spaceList.find(s => s.active)?.tabs ?? [];
    const { pane: p, data: fake } = seenPane(real, all, tabs, this.env.fixture);
    const tab = tabs.find(t => t.id === p.tab);
    const labels = paneLabels(p, { tabName: tab?.name, tabNamed: tab?.named }, home());
    const zoom = Number(settings()?.zoom) || 1;
    const agent = (Boolean(p.program?.agent) && !labels.shell) || Boolean(this.env.fixture?.poll_shells);
    const remote = isRemote({ machine: spaceList.find(s => s.tabs.some(t => t.id === p.tab))?.machine, terminal: p.terminal });
    // The numbers belong to one agent: a new process or program in this pane shows none until it is read.
    const term = agent && p.terminal ? terminals().find(t => t.address === p.terminal) : null;
    const fg = term?.foreground?.pid;
    if (this.ready && Number.isInteger(fg) && fg !== this.lastFg) {
      this.lastFg = fg;
      this.nudge?.cancel();
      this.nudge = cx.timer.after(0, cx => this.poll(cx, true));
    }
    // The numbers belong to the agent's own pid, so they stay while it runs a command.
    const mine = fake ?? (remote || !this.known ? null : dataFor(this.cache, agentKey(this.known.pid, p.program?.key)));
    // Helper agents in terminals of their own count as workers too, as in the Workers list.
    const helpers = agent && !remote && !fake ? helpersOf(terminals(), [{ pane, terminal: p.terminal }]).length : 0;
    const items = agent ? headerItems(helpers ? { ...mine, workers: (mine?.workers ?? 0) + helpers } : mine) : [];
    // The sidebar's order of this tab's panes, a pane chip only on a local tab with two or more panes.
    const chip = remote ? null : paneChip(pane, shared("chibi.order")?.[p.tab], all.filter(q => q.tab === p.tab).map(q => q.pane));
    const name = 32 + (chip ? CHIP_ROOM : 0) + Math.min(Math.ceil(labels.name.length * 8), 160); // padding, the chip and the agent's name
    const kept = fitHeader({ width: this.width / zoom, items, left: name + 70, leftMin: name + 24 });
    const branch = agent ? fitBranch({ branch: mine?.branch, detail: labels.detail, width: this.width / zoom, left: name + (p.zoomed ? 90 : 0), items, kept }) : null;
    const needs = p.status === "blocked";
    const mono = settings()?.font_family;
    const area = shared("chibi.area");
    if (area?.w !== this.area?.w || area?.h !== this.area?.h) { this.area = area; cx.timer.after(SETTLE + 30, () => this.calibrate()); }

    return h_flex().id(`chibi-head-${pane}`).size_full().relative().px(16).gap(12).items_center().overflow_hidden().bg(TINT)
      .on_size_change(({ width }, cx) => {
        if (Math.abs(width - this.width) < 1) return;
        this.width = width; this.lastResize = Date.now();
        cx.notify();
        cx.timer.after(SETTLE + 30, () => this.calibrate());
      })
      .when(needs, el => el.border_t(2).border_l(2).border_r(2).border_color(C.ring).rounded_t(7)
        .child(div().absolute().top(0).left(0).right(0).bottom(0).rounded_t(5).bg("#ff6f9133")))
      .on_click(() => run("pane.focus", { pane }))
      .when(Boolean(chip), el => el.child(h_flex().id(`chibi-pane-chip-${pane}`).flex_none().h(20).px(7).items_center().rounded(6)
        .bg("#ffffff1f").text_size(11).font_weight(700).text_color(p.focused ? C.fg : C.mu).child(chip)))
      .child(div().flex_none().max_w(200).truncate().text_size(14).font_weight(800).text_color(p.focused ? C.fg : C.mu).child(labels.name))
      .child(h_flex().flex_1().min_w(0).gap(12).items_center()
        .child(div().min_w(0).truncate().text_size(14).font_weight(500).text_color(labels.shell ? C.dim : C.mu).child(labels.detail))
        .when(Boolean(branch), el => el.child(div().flex_none().whitespace_nowrap().text_size(13).font_weight(500).text_color(C.dim).child(branch))))
      .when(p.zoomed, el => el.child(h_flex().id(`chibi-zoomed-${pane}`).flex_none().h(20).px(7).gap(5).items_center().rounded(6)
        .bg("#ffffff1f").text_size(11).font_weight(700).text_color(C.fg).cursor_pointer().tooltip("Show All Panes")
        .on_click((_e, cx) => { cx.stop_propagation(); run("pane.zoom", { pane }); })
        .child(svg("mods/pane/unzoom.svg").size(12)).child("Zoomed")))
      .when(kept.length > 0, el => el.child(h_flex().flex_none().gap(16).items_center().text_size(13).whitespace_nowrap()
        .when(Boolean(mono), el => el.font_family(mono))
        .children(kept.map(i => div().flex_none().font_weight(i.key === "context" ? 700 : 400).text_color(C[i.tone]).child(i.text)))));
  }
}
