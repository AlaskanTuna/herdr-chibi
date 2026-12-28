// Chibi rest: two jobs in one mod, because a mod cannot import another mod's files.
//  - The host (placed in the layout in a block that draws nothing) never stops: it watches focus and agent
//    status for activity (never what is typed), keeps the day's work and breaks, records tabs and the session
//    ids of their agents, and opens the reminder, break and wind down windows (mod chibi-reminder).
//  - The Rest panel (opened as a popup by the tab bar: openOverlay({mod: "chibi-rest", kind: "popup"})) shows the day.
// Break data stays on this machine: Herdr's shared state and one small lock file. No network calls.
import { View, div, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import {
  agents, appHome, checking, closeOverlay, exec, focused, home, machines, nextCommand, openOverlay, panes, props, readTextFile, run, setShared, shared,
  spaces, terminals, window, writeTextFile,
} from "herdr";
import { characterFor, pickAgent, waitingLine } from "./choose.js";
import { fixtureState } from "./fixture.js";
import { afterFailedWrite, canTake, mergeLock, parseLock, releaseLock, takeLock } from "./lock.js";
import { afterFailedLookup, agentKey, isWslMode, lookupDue, noteLookup, sessionsFor } from "./lookups.js";
import { BREAK_OVERDUE, promptRetryAt } from "./retry.js";
import { activityBetween, snapshotOf } from "./signals.js";
import { OLD_KEY, keysFor, migrateOld, shouldMerge, stamp } from "./store.js";
import { liveTerminals, mergeTabs, paneSessions, updateTabs } from "./tabs.js";
import {
  BREAK_LEN, PROMPT_LIFE, breakClock, closedOutside, dayKey, endBreak, markWindDownShown, mergeStates, newState, nextPrompt, normalize, panelModel,
  promptExpired, recordActivity, setSwitch, settleBreak, snooze, startBreak, stretchMinutes,
} from "./timer.js";

const ART = "mods/chibi-sidebar/art";
const COLLECTOR = ".local/share/herdr-chibi/collector/chibi_data.py";
const LOCK = ".local/share/herdr-chibi/rest-lock.json";
const LOCK_TEST = ".local/share/herdr-chibi/rest-lock-test.json"; // test data never shares the real lock
const PERSIST_EVERY = 15_000;
const PANEL_MARK = "chibi.open.chibi-rest";
const PANEL_BEAT = 10_000; // keep in step with PANEL_BEAT in chibi-tabs/logic.js
const C = {
  fg: "#f3f4fb", mu: "#c3c7da", dim: "#a0a4bd", ok: "#5fe3da", yl: "#ffd166", panel: "#12142c", line: "#ffffff24", chip: "#ffffff1f",
  ink: "#0d1a2c", edge: "#ffffff57",
};

export default class ChibiRest extends View {
  init(_props, cx) {
    this.overlay = props()?.overlay ?? null;
    this.role = this.overlay ? "panel" : "host";
    if (checking()) return;
    if (this.role === "panel") this.initPanel(cx);
    else this.initHost(cx);
  }

  // ================================================================== host

  initHost(cx) {
    this.me = `h${Math.random().toString(36).slice(2, 10)}`;
    this.state = newState();
    this.tabs = {};
    this.fixture = null;
    this.keys = keysFor(false);
    this.collector = `${home()}/${COLLECTOR}`;
    this.slow = isWslMode(appHome(), home());
    this.lockPath = `${home()}/${LOCK}`;
    this.ready = false;
    this.startedAt = Date.now();
    this.snap = null;
    this.ui = null; // the reminder window in use: {kind, id, openedAt, start?}
    this.opening = false;
    this.promptFails = 0; // reminder windows that failed to open in a row
    this.promptRetryAt = 0; // not before this time
    this.ownBreak = null; // start of the break this host began, so a break another window owns is not taken for ours
    this.busy = new Set();
    this.wasHidden = false; // the window was hidden when sessions were last due
    this.lookups = {}; // agent address -> {key, at, found, tries}
    this.sessionMap = {}; // agent address -> {key, sessions}
    this.seen = { timer: "", tabs: "" }; // stamp of the last shared value we read or wrote
    this.written = { timer: "", tabs: "" }; // what we last wrote, so an unchanged value is not written again
    this.lastWrite = 0;
    this.closing = false;
    cx.spawn(async cx => {
      await this.probe();
      this.keys = keysFor(Boolean(this.fixture));
      this.loadShared();
      const now = Date.now();
      this.state = settleBreak(this.state, now); // a break saved as in progress belongs to a window that is gone
      const fx = fixtureState(this.fixture, now);
      if (fx) this.state = fx;
      this.ready = true;
      this.persist(true);
    });
    cx.timer.every(1000, cx => this.tick(cx));
    // One command that throws must not end the loop: break, snooze and the switches would be dead until the app restarts.
    cx.spawn(async cx => {
      for (let fails = 0; fails < 5;) {
        let name;
        try { name = await nextCommand(); fails = 0; } catch { fails++; continue; }
        try { this.command(name, cx); } catch { /* the next command still works */ }
      }
    });
  }

  // The environment the app runs in: a collector path for development and test data (off unless set).
  async probe() {
    try {
      const r = await exec("sh", ["-c", 'printf "%s\\n%s\\n" "$CHIBI_COLLECTOR" "$CHIBI_REST_FIXTURE"'], { timeout: 5000 });
      const [collector, fixture] = r.stdout.split("\n");
      if (collector) this.collector = collector;
      if (fixture) {
        const raw = await readTextFile(fixture);
        const f = raw ? JSON.parse(raw) : null;
        if (f?.chibi_rest_fixture === true) { this.fixture = f; this.lockPath = `${home()}/${LOCK_TEST}`; }
      }
    } catch { /* defaults */ }
  }

  // The saved state: the new keys, after moving the old combined value over once.
  loadShared() {
    if (!this.fixture) {
      const m = migrateOld(shared(OLD_KEY), shared(this.keys.timer), shared(this.keys.tabs));
      if (m.timer) setShared(this.keys.timer, m.timer);
      if (m.tabs) setShared(this.keys.tabs, m.tabs);
      if (m.drop) setShared(OLD_KEY, null);
      // test data left by an earlier run must not show in the panels
      for (const k of Object.values(keysFor(true))) if (shared(k) !== undefined && shared(k) !== null) setShared(k, null);
    }
    const t = shared(this.keys.timer);
    if (t) { this.state = normalize(t.state); this.seen.timer = stamp(t); }
    const b = shared(this.keys.tabs);
    if (b && b.tabs && typeof b.tabs === "object") { this.tabs = b.tabs; this.seen.tabs = stamp(b); }
  }

  /** Takes in what another window wrote since we last looked, so neither overwrites the other. */
  mergeShared() {
    const t = shared(this.keys.timer);
    if (shouldMerge(t, this.me, this.seen.timer)) this.state = mergeStates(this.state, normalize(t.state));
    if (t) this.seen.timer = stamp(t);
    const b = shared(this.keys.tabs);
    if (shouldMerge(b, this.me, this.seen.tabs)) this.tabs = mergeTabs(this.tabs, b.tabs, Date.now());
    if (b) this.seen.tabs = stamp(b);
  }

  agentList() { return this.fixture?.agents ?? agents(); }

  windowInUse() {
    if (this.fixture?.always_active) return true;
    const w = window();
    return Boolean(w?.active) && w?.visible !== false;
  }

  /** Writes the timer state and the tab records, each only when it changed, after merging what others wrote. */
  persist(force = false) {
    const now = Date.now();
    if (!force && now - this.lastWrite < PERSIST_EVERY) return;
    this.mergeShared();
    const timer = JSON.stringify(this.state);
    if (timer !== this.written.timer) {
      const rec = { state: this.state, updated: now, writer: this.me };
      setShared(this.keys.timer, rec);
      this.written.timer = timer;
      this.seen.timer = stamp(rec);
    }
    const tabs = JSON.stringify(this.tabs);
    if (tabs !== this.written.tabs) {
      const rec = { tabs: this.tabs, updated: now, writer: this.me };
      setShared(this.keys.tabs, rec);
      this.written.tabs = tabs;
      this.seen.tabs = stamp(rec);
    }
    this.lastWrite = now;
  }

  tick(cx) {
    if (!this.ready || this.closing) return;
    const now = Date.now();
    this.mergeShared(); // another window's activity counts here too: it is not a break
    const snap = snapshotOf(focused(), this.agentList());
    if (activityBetween(this.snap, snap, this.windowInUse())) this.state = recordActivity(this.state, now);
    this.snap = snap;
    this.scanTabs(cx, now);
    this.step(cx, now);
    this.persist();
  }

  // ---------------------------------------------------------------- tabs and sessions

  /** address -> {fg, root} for local agents: the terminal's foreground process and its first process. */
  agentProcs() {
    const m = new Map();
    if (this.fixture) return m;
    for (const t of terminals()) {
      const fg = Number.isInteger(t.foreground?.pid) ? t.foreground.pid : t.pid;
      // unnamed: the app reports no foreground process (Codex 0.178), so the shell's pid stands in and tells nothing about the agent
      if (Number.isInteger(fg)) m.set(t.address, { fg, root: Number.isInteger(t.pid) ? t.pid : null, unnamed: !Number.isInteger(t.foreground?.pid) });
    }
    return m;
  }

  scanTabs(cx, now) {
    const list = spaces();
    if (!this.fixture && list.length === 0) return; // not loaded yet: a scan would close every record
    const settling = now - this.startedAt < 15_000 || machines().some(m => m.layout === "loading");
    const tabs = list.flatMap(s => s.tabs.map(t => ({ id: t.id, space: s.id, name: t.name })));
    const procs = this.agentProcs();
    const ags = this.agentList().map(a => ({ tab: a.tab, address: a.address, name: a.program?.name || a.app || "Agent", sessions: this.sessionsOf(a, procs) }));
    const before = this.tabs;
    this.tabs = updateTabs(this.tabs, { first: settling, tabs, agents: ags, terminals: this.fixture ? [] : liveTerminals(panes(), terminals()) }, now).records;
    this.shareSessions(paneSessions(ags), this.paneProcs(ags));
    const pend = r => Object.values(r).reduce((n, x) => n + (x?.pending ?? 0), 0);
    if (this.tabs !== before && pend(this.tabs) !== pend(before)) this.persist(true); // so a running host never looks stale to the panel
    this.resolveSessions(cx, now, procs);
  }

  // The sidebar's Workers list reads which session each pane's agent has (`chibi.paneSessions`), only written when it changes.
  // Test data never writes it.
  // `chibi.paneProcs` says which agent process each list belongs to ({terminal: {pid, start}}), so the pane header can drop a list
  // when the agent in that terminal is another process (a Codex quit and started again in the same shell).
  shareSessions(map, procs = {}) {
    if (this.fixture) return;
    const text = JSON.stringify(map);
    if (text !== this.sessionsText) { this.sessionsText = text; setShared("chibi.paneSessions", map); }
    const ptext = JSON.stringify(procs);
    if (ptext !== this.procsText) { this.procsText = ptext; setShared("chibi.paneProcs", procs); }
  }

  paneProcs(ags) {
    const out = {};
    for (const a of ags) {
      const proc = this.sessionMap[a.address]?.proc;
      if (Array.isArray(a.sessions) && a.sessions.length && proc) out[a.address] = proc;
    }
    return Object.fromEntries(Object.entries(out).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
  }

  /** The session ids found for an agent: null while nobody has looked, [] when the look found none. */
  sessionsOf(agent, procs) {
    if (this.fixture) return agent.sessions ?? [];
    if (String(agent.address).includes("/")) return []; // another computer: its processes are not ours to read
    const p = procs.get(agent.address);
    return sessionsFor(p, this.sessionMap[agent.address], p ? agentKey(p.fg, agent.program?.key) : null);
  }

  // Asks the collector for the session ids of local agents (one run, one process table). An agent that does not resolve
  // is asked again after 8 s, 30 s, then every 5 minutes; a new process or program starts over.
  resolveSessions(cx, now, procs) {
    if (this.fixture || this.busy.has("sessions")) return;
    // A hidden window has nobody to show the answer to: no look, and every agent is looked at again once it shows.
    if (window()?.visible === false) { this.wasHidden = true; return; }
    if (this.wasHidden) { this.wasHidden = false; this.lookups = {}; }
    const local = this.agentList().filter(a => !String(a.address).includes("/"));
    const alive = new Set(local.map(a => a.address));
    for (const k of Object.keys(this.lookups)) if (!alive.has(k)) { delete this.lookups[k]; delete this.sessionMap[k]; }
    const due = [];
    for (const a of local) {
      const p = procs.get(a.address);
      if (!p) continue;
      const key = agentKey(p.fg, a.program?.key);
      if (lookupDue(this.lookups[a.address], key, now, a.status, p.unnamed, this.slow)) due.push({ address: a.address, key, status: a.status, ...p });
    }
    if (!due.length) return;
    this.busy.add("sessions");
    const arg = [...new Set(due.map(d => `${d.fg}:${d.root ?? ""}`))].join(",");
    cx.spawn(async cx => {
      try {
        const r = await exec("python3", [this.collector, "sessions", "--procs", arg], { timeout: 15_000 });
        const byFg = new Map(JSON.parse(r.stdout).map(o => [o.pid, o]));
        const at = Date.now();
        for (const d of due) {
          const o = byFg.get(d.fg);
          const found = o?.sessions ?? [];
          const proc = Number.isInteger(o?.proc?.pid) && o.proc.start != null ? { pid: o.proc.pid, start: o.proc.start } : null;
          this.sessionMap[d.address] = { key: d.key, sessions: found, proc };
          this.lookups[d.address] = noteLookup(this.lookups[d.address], d.key, found.length > 0, at, d.status);
        }
      } catch {
        const at = Date.now();
        for (const d of due) {
          this.lookups[d.address] = noteLookup(this.lookups[d.address], d.key, false, at, d.status); // back off, and keep trying
          this.sessionMap[d.address] = afterFailedLookup(this.sessionMap[d.address], d.key); // but answer now: nothing found
        }
      } finally { this.busy.delete("sessions"); }
    });
  }

  // ---------------------------------------------------------------- reminders

  step(cx, now) {
    if (this.ui) {
      const ui = this.ui;
      if (ui.kind === "break") {
        if (!ui.ended && breakClock(ui.start, now).done) {
          ui.ended = true;
          this.state = endBreak(this.state, now);
          this.persist(true);
        }
        // "Break Done" may stay on screen as long as it likes, but new work and a due prompt take its place.
        if (ui.ended && nextPrompt(this.state, now) !== "none") this.closeUi(cx, null);
      } else if (promptExpired(ui.openedAt, now)) {
        this.closeUi(cx, ui.kind === "stretch" ? "snooze" : null);
      }
      return;
    }
    if (this.state.onBreak) { this.settleOrphanBreak(now); return; }
    if (this.opening || !this.windowInUse() || now < this.promptRetryAt) return;
    const want = nextPrompt(this.state, now);
    if (want !== "none") this.openPrompt(cx, want);
  }

  /**
   * A break in progress with no window to count it never ends, and nothing else is asked while it lasts. Settle it when this
   * host began it, or when its 5 minutes are long over; a break another window owns, still running, is not ours to end.
   */
  settleOrphanBreak(now) {
    const b = this.state.onBreak;
    if (this.ui || this.opening || !b) return;
    if (this.ownBreak !== b.start && now - b.start < BREAK_LEN + BREAK_OVERDUE) return;
    this.state = settleBreak(this.state, now);
    this.ownBreak = null;
    this.persist(true);
  }

  /** Takes the cross window lock. With no lock file to be had, one window is assumed: carry on. */
  async acquire(ttl) {
    const now = Date.now();
    let raw;
    try { raw = await readTextFile(this.lockPath); } catch { return true; }
    const lock = parseLock(raw);
    this.state = mergeLock(this.state, lock, now);
    if (!canTake(lock, this.me, now)) return false;
    try {
      await writeTextFile(this.lockPath, JSON.stringify(takeLock(lock, this.me, now, ttl)), raw);
      return true;
    } catch {
      // Refused: another window made or changed the file first. The lock is ours only if the file now says so.
      let again = null;
      try { again = await readTextFile(this.lockPath); } catch { /* cannot be read: no lock to lose */ }
      return afterFailedWrite(again, this.me, Date.now());
    }
  }

  async release() {
    try {
      const raw = await readTextFile(this.lockPath);
      const lock = parseLock(raw);
      const next = releaseLock(lock, this.me, { snoozeUntil: this.state.snoozeUntil, windDown: this.state.windDown });
      if (next !== lock) await writeTextFile(this.lockPath, JSON.stringify(next), raw);
    } catch { /* the lock ends by itself */ }
  }

  openPrompt(cx, want, forced = false) {
    this.opening = true;
    cx.spawn(async cx => {
      try {
        if (!(await this.acquire(PROMPT_LIFE + 10_000))) return;
        const now = Date.now();
        const kind = forced ? want : nextPrompt(this.state, now); // another window may have answered meanwhile
        if (kind === "none") { await this.release(); return; }
        const list = this.agentList();
        const who = characterFor(pickAgent(list, focused()));
        const view = kind === "windDown" ? "windDown" : "stretch";
        const id = openOverlay({ mod: "chibi-reminder", kind: "window", frame: "none", width: 440, props: { view, who, minutes: stretchMinutes(this.state) } });
        this.ui = { kind: view, id, openedAt: now };
        this.promptFails = 0;
        if (kind === "windDown") this.state = markWindDownShown(this.state, now);
        this.persist(true);
        cx.notify();
      } catch {
        // The window did not open: wait before the next try, and give the lock back so the wait is not held against others.
        if (!forced) { this.promptFails++; this.promptRetryAt = promptRetryAt(this.promptFails, Date.now()); }
        await this.release();
      } finally { this.opening = false; }
    });
  }

  openBreak(cx, age = 0) {
    const now = Date.now() - age; // `age` is only for test data: a break that began a while ago
    let id;
    try {
      const who = characterFor(pickAgent(this.agentList(), focused()));
      id = openOverlay({ mod: "chibi-reminder", kind: "window", frame: "none", width: 440, props: { view: "break", who, start: now, waiting: waitingLine(this.agentList()) } });
    } catch {
      // No window: no break either, or the timer would wait for a break nobody can see. The reminder comes back by itself.
      cx.spawn(async () => { await this.release(); });
      return false;
    }
    this.state = startBreak(this.state, now);
    this.ownBreak = now;
    this.ui = { kind: "break", id, openedAt: now, start: now, ended: false };
    this.persist(true);
    return true;
  }

  closeUi(cx, then) {
    const ui = this.ui;
    this.ui = null; // first, so the window's own "closed" message finds nothing to undo
    if (ui) { try { closeOverlay(ui.id); } catch { /* already gone */ } }
    if (ui?.kind === "break" && !ui.ended) this.state = endBreak(this.state, Math.min(Date.now(), ui.start + 300_000));
    if (then === "snooze") this.state = snooze(this.state, Date.now());
    this.persist(true);
    cx.spawn(async () => { await this.release(); });
  }

  command(name, cx) {
    const now = Date.now();
    const test = Boolean(this.fixture);
    if (name.startsWith("closed_")) {
      // A reminder window went away without us closing it (the layout changed, something closed it): undo what it held.
      const ui = this.ui;
      if (!ui || ui.id !== name.slice(7)) return;
      this.ui = null;
      this.state = closedOutside(this.state, ui.kind, now);
      this.persist(true);
      cx.spawn(async () => { await this.release(); });
    } else if (name === "break") {
      if (this.ui?.kind === "break") return;
      if (this.ui) { const id = this.ui.id; this.ui = null; try { closeOverlay(id); } catch { /* gone */ } }
      this.openBreak(cx);
    } else if (name === "snooze") {
      this.closeUi(cx, "snooze");
    } else if (name === "dismiss") {
      this.closeUi(cx, null);
    } else if (name === "back") {
      this.closeUi(cx, null);
    } else if (name === "toggle_reminder" || name === "toggle_windDown") {
      const k = name.slice(7);
      this.state = setSwitch(this.state, k, !this.state.switches[k], now);
      this.persist(true);
    } else if (name === "flush") {
      this.persist(true);
    } else if (test && !this.ui && !this.opening && (name === "test_stretch" || name === "test_windDown")) {
      this.openPrompt(cx, name === "test_stretch" ? "break" : "windDown", true);
    } else if (test && !this.ui && name === "test_break") {
      this.openBreak(cx, (this.fixture.break_age_s ?? 0) * 1000);
    }
  }

  /** The layout changes, the mod reloads or the app quits: save, end a break that is running, free the lock. */
  async close(_cx) {
    if (this.role === "panel") { if (this.mark && shared(PANEL_MARK)?.id === this.mark.id) setShared(PANEL_MARK, null); return; }
    if (this.role !== "host" || !this.ready || this.closing) return;
    this.closing = true;
    const ui = this.ui;
    this.ui = null;
    if (ui) { try { closeOverlay(ui.id); } catch { /* gone */ } }
    this.state = closedOutside(this.state, ui?.kind ?? "", Date.now());
    if (this.state.onBreak) this.state = settleBreak(this.state, Date.now());
    this.persist(true);
    await this.release();
  }

  // ================================================================== the Rest panel

  initPanel(cx) {
    // The tab bar asks whether this panel is still open: say so (and withdraw it in close()), see chibi-tabs/logic.js.
    this.mark = { id: Math.random().toString(36).slice(2, 10), at: Date.now() };
    setShared(PANEL_MARK, this.mark);
    cx.timer.every(PANEL_BEAT, () => { this.mark = { id: this.mark.id, at: Date.now() }; setShared(PANEL_MARK, this.mark); }); // alive (it redraws too)
    run("chibi-rest.flush"); // the host publishes its newest numbers
  }

  fire(name, close) {
    run(`chibi-rest.${name}`);
    if (close) closeOverlay(this.overlay);
  }

  button(id, text, primary, click) {
    return h_flex().id(id).flex_1().h(44).px(12).items_center().justify_center().rounded(8).cursor_pointer().whitespace_nowrap()
      .text_size(15).line_height("20px").font_weight(700)
      .bg(primary ? C.ok : C.chip).text_color(primary ? C.ink : C.fg)
      .hover(s => s.bg(primary ? "#7ff0e8" : "#ffffff2e"))
      .on_click(click)
      .child(text);
  }

  figure(value, label) {
    return v_flex().flex_1().child(div().text_size(value === "Not Reported" ? 16 : 24).line_height("30px").font_weight(value === "Not Reported" ? 600 : 800).text_color(value === "Not Reported" ? C.dim : C.fg).child(value))
      .child(div().text_size(14).line_height("20px").font_weight(500).text_color(C.mu).child(label));
  }

  switchRow(sw) {
    const knob = div().absolute().top(3).size(14).rounded(2).bg(sw.on ? C.ink : C.mu).when(sw.on, el => el.right(3)).when(!sw.on, el => el.left(3));
    return h_flex().id(`rest-switch-${sw.id}`).h(40).items_center().border_t(1).border_color(C.line).cursor_pointer()
      .on_click(() => run(`chibi-rest.toggle_${sw.id}`))
      .child(div().text_size(15).line_height("20px").font_weight(600).text_color(C.fg).child(sw.name))
      .child(div().ml_auto().mr(12).text_size(14).line_height("20px").font_weight(500).text_color(C.mu).child(sw.value))
      .child(div().relative().w(36).h(20).flex_none().rounded(4).bg(sw.on ? C.ok : "#ffffff33").tooltip(`${sw.name}: ${sw.on ? "On" : "Off"}`).child(knob));
  }

  renderPanel() {
    const keys = keysFor(shared(keysFor(true).timer) != null);
    const state = normalize(shared(keys.timer)?.state);
    const now = Date.now();
    const m = panelModel(state, now);
    const who = characterFor(pickAgent(agents(), focused()));
    const TRACK = 400;
    const track = div().relative().h(16).w(TRACK).rounded(4).overflow_hidden().bg(C.chip)
      .children((m.bar?.segments ?? []).map(g => div().absolute().top(0).bottom(0).bg(C.ok)
        .left(Math.round(g.from * TRACK)).w(Math.max(2, Math.round((g.to - g.from) * TRACK)))));
    const axis = h_flex().justify_between().children((m.bar?.ticks ?? []).map(t => div().text_size(13).line_height("18px").font_weight(500).text_color(C.mu).child(t.label)));
    return v_flex().id("rest-panel").w(440).p(20).gap(18).bg(C.panel).text_color(C.fg)
      .child(h_flex().items_start()
        .child(v_flex().gap(2)
          .child(div().text_size(20).line_height("26px").font_weight(800).child("Time For A Break"))
          .child(div().text_size(14).line_height("20px").text_color(C.mu).child("Your Agents Keep Working While You Rest")))
        .child(h_flex().id("rest-close").ml_auto().size(32).items_center().justify_center().rounded(6).cursor_pointer()
          .hover(s => s.bg(C.chip)).text_size(18).font_weight(700).child("×").tooltip("Close").on_click(() => closeOverlay(this.overlay))))
      .child(h_flex().gap(16).items_center()
        .child(image(`${ART}/${who}-sleep-96.png`).w(96).h(96).flex_none())
        .child(v_flex().child(div().text_size(m.big.length > 9 ? 26 : 32).line_height("40px").font_weight(800).text_color(m.big === "No Data Yet" ? C.mu : C.fg).child(m.big))
          .child(div().text_size(15).line_height("22px").text_color(C.mu).child(m.label))))
      .child(h_flex().gap(10)
        .child(this.button("rest-start", "Start 5 Min Break", true, () => this.fire("break", true)))
        .child(this.button("rest-snooze", "Ask Me In 15 Min", false, () => this.fire("snooze", true))))
      .child(h_flex().child(this.figure(m.breaks, "Breaks Today")).child(this.figure(m.longest, "Longest Stretch")))
      .child(v_flex().gap(6)
        .child(div().text_size(13).line_height("18px").font_weight(700).text_color(C.mu).child("Today"))
        .child(track)
        .child(m.bar ? axis : div().text_size(13).line_height("18px").text_color(C.dim).child("No Data Yet")))
      .child(v_flex().children(m.switches.map(sw => this.switchRow(sw))));
  }

  render(_cx) {
    if (this.role === "panel") return this.renderPanel();
    return div().size(0); // the host draws nothing
  }
}
