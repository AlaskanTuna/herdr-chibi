// Chibi sidebar: Spaces, Agents, Workers, the cast and Quota Left, in one block.
// Data comes from the collector (quota every 2 to 5 minutes, workers every 5 seconds, cast on change),
// run with exec and never on the draw path. No network calls.
// Workers: only those started from the selected tab, grouped by model, each with chips (P1, P2) for the panes that
// started them. The pane numbers are worked out here from the core's tab layout and published (`chibi.order`) for the
// pane headers, which show the same chip.
import { View, div, image, svg } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import {
  agents, appHome, checking, exec, home, layoutOptions, panes, readTextFile, run, setAgentOrder, setShared, shared, spaces, terminals,
  window, writeTextFile,
} from "herdr";
import {
  SCENES, arrangeCast, castInput, castSlots, castTitle, frontRow, heartsFor, mergeQuota, planSceneWrite,
  quotaDue, quotaEmptyFor, quotaPlan, sceneForHour, shareHeights, sidebarPlan, statusWord,
} from "./logic.js";
import { docFromReply, familyPanes, helperArgs, helpersOf, paneNumbers, tabOrders } from "./order.js";
import { ANSWER_MAX_AGE_MS, EXEC_TIMEOUT_MS, RECHECK_MS, WorkersCache, chipRoom, fitChips, groupWorkers, orderCommand, isWslMode, orderPlan, orderRetryDelay, placeWorkers, rowModels, selectedTab, STALE_GRACE_MS, blankAges, viewWorkers, workerQuery } from "./workers.js";

const ART = "mods/chibi-sidebar/art";
const WIDTH = 240;
const GAP = 8;
const C = {
  fg: "#f3f4fb", mu: "#c3c7da", dim: "#a0a4bd", pk: "#ff6f91", pkText: "#ffb0c1", ok: "#5fe3da", mt: "#00ffcb",
  yl: "#ffd166", tint: "#14162e6b", edge: "#ffffff42", hi: "#ffffff38", on: "#ffffff1a", hover: "#ffffff12",
  chip: "#ffffff1f", chipHover: "#ffffff38",
};
const PITCH = { space: 37, agent: 47, worker: 47 }; // row height plus the 1 px gap between rows
const COLLECTOR = ".local/share/herdr-chibi/collector/chibi_data.py";

const dot = (color, hollow) => div().size(9).flex_none().when(hollow, el => el.border(2).border_color(color)).when(!hollow, el => el.bg(color));

export default class ChibiSidebar extends View {
  init(_props, cx) {
    this.size = { width: WIDTH, height: 884 };
    this.quota = null; // {accounts}; the last good answer
    this.quotaStreaks = {};
    this.cache = new WorkersCache(8); // the last answer of the collector for each tab (read back only for that tab)
    this.workersTry = { key: "", at: 0 };
    this.query = null;      // the question for the shown tab: {tab, terminals, sessions, key}
    this.open = new Set();  // model names of the worker groups that are expanded
    this.orderKey = "";     // the panes the published order was asked for
    this.orderRetryAt = 0;
    this.orderFails = 0;    // failures in a row; three or more slow the retries to one a minute
    this.staleAt = 0;       // when the answer being drawn goes stale
    this.staleSince = null; // {tab, at}: since when the rows of a stale answer are drawn, waiting for a new one
    this.wasHidden = false;
    this.quotaTriedAt = 0;  // when the quota was last asked for
    this.cast = [];
    this.castKey = "";
    this.castDone = "";
    this.castWanted = null;
    this.busy = new Set();
    this.tick = 0;
    this.fixture = null;
    this.reduced = false;
    this.collector = `${home()}/${COLLECTOR}`;
    this.ready = false;
    if (checking()) return;
    cx.spawn(async cx => {
      await this.probe();
      this.ready = true;
      cx.notify();
      this.refreshQuota(cx);
      this.refreshWorkers(cx);
    });
    cx.timer.every(5_000, cx => {
      this.refreshWorkers(cx);
      this.catchUpQuota(cx);
      if (this.staleAt && Date.now() >= this.staleAt) { this.staleAt = 0; cx.notify(); }
      if (window()?.visible === false) this.wasHidden = true; // the first draw after it shows asks for the workers at once
    });
    cx.timer.every(isWslMode(appHome(), home()) ? 20_000 : 10_000, cx => this.syncOrder(cx, "periodic")); // 20 s in WSL mode, where each is a wsl.exe start; a drag can reorder panes without adding or closing one
    cx.timer.every(450, cx => { if (this.moving()) { this.tick++; cx.notify(); } });
    cx.timer.every(30_000, cx => { this.syncScene(cx); if (window()?.visible !== false) cx.notify(); }); // ages move on
    this.syncScene(cx);
  }

  // The environment the app runs in: a collector path for development, a test-data file
  // (CHIBI_FIXTURE, off unless set), and the desktop's animation setting.
  async probe() {
    try {
      const r = await exec("sh", ["-c",
        'printf "%s\\n%s\\n%s\\n" "$CHIBI_COLLECTOR" "$CHIBI_FIXTURE" "$(gsettings get org.gnome.desktop.interface enable-animations 2>/dev/null)"'],
      { timeout: 5000 });
      const [collector, fixture, animations] = r.stdout.split("\n");
      if (collector) this.collector = collector;
      this.reduced = animations?.trim() === "false";
      if (fixture) await this.loadFixture(fixture);
    } catch { /* defaults */ }
  }

  // Test data: JSON with agents (minutes = how long they have run), workers, spaces and quota.
  async loadFixture(path) {
    const raw = await readTextFile(path);
    const f = raw ? JSON.parse(raw) : null;
    if (!f || f.chibi_fixture !== true) return;
    const now = Date.now();
    f.agents = (f.agents ?? []).map(a => ({ pane: a.address, focused: false, program: { key: a.app, name: a.name }, ...a, since: a.minutes == null ? null : now - a.minutes * 60000 }));
    f.workers = (f.workers ?? []).map(w => ({ ...w, since: new Date(now - (w.minutes ?? 0) * 60000).toISOString() }));
    this.fixture = f;
    if (f.quota?.accounts) this.quota = f.quota;
  }

  moving() {
    if (!this.ready || this.reduced || layoutOptions().motion === false || this.cast.length === 0) return false;
    const w = window();
    return Boolean(this.fixture?.always_animate || (w?.active && w?.visible !== false));
  }

  collect(args, timeout) {
    return exec("python3", [this.collector, ...args], { timeout }).then(r => {
      if (r.code !== 0) throw new Error("collector exit " + r.code);
      return JSON.parse(r.stdout);
    });
  }

  // One run at a time per kind; a failure keeps the last good data.
  // Returns true when it started a run.
  once(kind, cx, work) {
    if (this.busy.has(kind)) return false;
    this.busy.add(kind);
    cx.spawn(async cx => {
      try { if (await work()) cx.notify(); } catch { /* keep the last good data */ } finally { this.busy.delete(kind); }
    });
    return true;
  }

  // A failed run (exec error, bad output) keeps the last good data. A successful run is merged:
  // an account that loses its numbers shows Not Reported after two such runs in a row.
  // Not while the window is hidden (nobody sees it); catchUpQuota asks once it shows again.
  refreshQuota(cx) {
    if (this.fixture?.quota || !this.ready || window()?.visible === false) return;
    const started = this.once("quota", cx, async () => {
      const q = await this.collect(["quota"], 40_000);
      if (!Array.isArray(q?.accounts)) return false;
      const m = mergeQuota(this.quota?.accounts, q.accounts, this.quotaStreaks);
      this.quota = { ...q, accounts: m.accounts };
      this.quotaStreaks = m.streaks;
      return true;
    });
    if (started) this.quotaTriedAt = Date.now();
  }

  // The 5 s beat, so a window that shows again with old numbers asks at once.
  catchUpQuota(cx) {
    const workers = (this.cache.get(this.query?.tab)?.workers?.length ?? 0) > 0;
    if (quotaDue(this.quotaTriedAt, Date.now(), window()?.visible !== false, workers)) this.refreshQuota(cx);
  }

  // Not while the window is hidden; the first 5 s tick after it shows again refreshes it. Asks only for the workers of
  // the shown tab (its terminals and sessions), so other tabs' workers cannot crowd them out of the collector's cap. The
  // answer is kept for that tab (one run at a time per tab), so a switch shows the tab's last answer at once while the new
  // question runs. A change of tab or of its panes asks at once; the same question is not repeated within 5 s after a failure.
  refreshWorkers(cx, force = false) {
    if (!this.ready || this.fixture || window()?.visible === false) return;
    const q = this.query;
    if (!q) return;
    const now = Date.now();
    if (force && this.workersTry.key === q.key && now - this.workersTry.at < 5_000) return;
    const started = this.once(`workers:${q.tab}`, cx, async () => {
      const w = await this.collect(["workers", "--terminals", q.terminals, "--sessions", q.sessions, "--helpers", q.helpers], 10_000);
      if (!Array.isArray(w)) return false;
      const before = this.cache.get(q.tab);
      this.cache.set(q.tab, q.key, w);
      return !before || before.key !== q.key || Date.now() - before.at > ANSWER_MAX_AGE_MS || JSON.stringify(before.workers) !== JSON.stringify(w);
    });
    if (started) this.workersTry = { key: q.key, at: now };
  }

  // The pane numbers. The core knows the tab layout (rows and columns with weights); the app's pane list does not say
  // where a pane sits, and its order is not always the order a page is read in. One `doc.get` through `hc connect`
  // gives every local tab's order, published for the headers. Asked when a pane is added, closed or moved, once more
  // RECHECK_MS later (the core's document can lag the app's pane list), and every 10 s while the shown tab has three or
  // more panes (a drag can move a pane to another row). A failure keeps the last order; with none, the app's own pane
  // order is used by both sides.
  syncOrder(cx, mode = "change") {
    if (!this.ready || this.fixture || window()?.visible === false) return;
    const byTab = this.currentPanes();
    const key = JSON.stringify(byTab);
    const plan = orderPlan({ mode, key, askedKey: this.orderKey, now: Date.now(), retryAt: this.orderRetryAt, shownPanes: byTab[selectedTab(spaces())?.tab]?.length ?? 0 });
    if (!plan.fetch) return;
    const started = this.once("order", cx, async () => {
      let doc = null;
      try {
        const r = await exec("sh", ["-c", orderCommand()], { timeout: EXEC_TIMEOUT_MS });
        doc = docFromReply(r.stdout);
      } catch { /* no hc, or no answer: handled below */ }
      if (!doc) { // again at a later change or beat, after a wait that grows to a minute when it keeps failing
        this.orderKey = "";
        this.orderFails++;
        this.orderRetryAt = Date.now() + orderRetryDelay(this.orderFails);
        return false;
      }
      this.orderFails = 0;
      this.orderRetryAt = 0;
      const orders = tabOrders(doc);
      if (JSON.stringify(orders) !== JSON.stringify(shared("chibi.order") ?? null)) setShared("chibi.order", orders);
      if (plan.recheck) cx.timer.after(RECHECK_MS, cx => this.syncOrder(cx, "recheck"));
      if (JSON.stringify(this.currentPanes()) !== key) cx.timer.after(0, cx => this.syncOrder(cx)); // changed while we asked
      return false;
    });
    if (started && mode === "change") this.orderKey = key;
  }

  currentPanes() {
    const byTab = {};
    for (const p of panes()) if (!String(p.pane).includes("/")) (byTab[p.tab] ??= []).push(p.pane);
    return byTab;
  }

  // The newest wanted cast wins: one run at a time, and a change while one runs is picked up after it.
  refreshCast(cx, input, key) {
    this.castKey = key;
    this.castWanted = { input, key };
    if (input.length === 0) { this.cast = []; this.castDone = key; return; }
    this.once("cast", cx, async () => {
      let changed = false;
      for (let want = this.castWanted; want && want.key !== this.castDone; want = this.castWanted) {
        const c = await this.collect(["cast", "--agents", JSON.stringify(want.input)], 10_000);
        if (!Array.isArray(c)) { this.castKey = ""; return changed; }
        this.cast = c;
        this.castDone = want.key;
        changed = true;
      }
      return changed;
    });
  }

  // Writes the scene for the hour into settings.json (layouts.chibi.scene), which the layout's
  // "Scene" option patches into the backgrounds. Only while "Follow Clock" is on. The file is
  // read again here and left alone when it already has the scene (another window may have
  // written it); a missing file is created. One console warning after repeated failures.
  syncScene(cx) {
    const o = layoutOptions();
    const want = sceneForHour(new Date().getHours());
    if (o.follow_clock === false || o.scene === want || this.busy.has("scene")) return;
    this.busy.add("scene");
    cx.spawn(async cx => {
      try {
        const path = `${appHome()}/settings.json`;
        const raw = await readTextFile(path);
        const text = planSceneWrite(raw, want);
        if (text !== null) {
          await writeTextFile(path, text, raw);
          cx.notify();
        }
        this.sceneFailures = 0;
        this.sceneWarned = false;
      } catch (e) {
        this.sceneFailures = (this.sceneFailures ?? 0) + 1;
        if (this.sceneFailures >= 2 && !this.sceneWarned) {
          this.sceneWarned = true;
          console.warn(`chibi-sidebar: cannot save the scene to settings.json (${e?.message ?? e}); retrying every 30 s`);
        }
      } finally { this.busy.delete("scene"); }
    });
  }

  // ------------------------------------------------------------------ pieces

  // A glass panel: the scene's blurred copy under a dark tint. The picture is drawn as big as the
  // window (aspect 1.6, as baked) and shifted so each panel shows the part of the scene behind it.
  // The app fits pictures inside their box, so the box must keep the picture's aspect.
  glass(scene, y, children, h) {
    const win = this.size.height + 2 * GAP;
    return v_flex().relative().w(WIDTH).flex_none().rounded(8).overflow_hidden().border(1).border_color(C.edge)
      .when(h != null, el => el.h(h))
      .child(image(`${ART}/blur-${scene}.png`).absolute().left(-1 - GAP).top(-1 - GAP - y).w(win * 1.6).h(win))
      .child(div().absolute().top(0).left(0).right(0).bottom(0).bg(C.tint))
      .child(div().absolute().top(0).left(0).right(0).h(1).bg(C.hi))
      .child(children);
  }

  item({ id, mark, title, sub, right, on, click }) {
    return h_flex().id(id).w_full().h(sub ? 46 : 36).px(10).gap(10).flex_none().items_center().rounded(6)
      .when(on, el => el.bg(C.on)).when(!on, el => el.hover(s => s.bg(C.hover)))
      .when(Boolean(click), el => el.cursor_pointer().on_click(click))
      .child(dot(mark.color, mark.hollow))
      .child(v_flex().flex_1().min_w(0)
        .child(div().truncate().text_size(14).line_height("20px").font_weight(700).text_color(C.fg).child(title))
        .when(Boolean(sub), el => el.child(div().truncate().text_size(13).line_height("18px").font_weight(500).text_color(C.mu).child(sub))))
      .when(Boolean(right?.text), el => el.child(div().flex_none().text_size(13).line_height("18px")
        .font_weight(right.bold ? 700 : 500).text_color(right.color).child(right.text)));
  }

  // A titled list. `h` is the height it was given; longer lists scroll inside it.
  section(id, title, rows, h) {
    return v_flex().gap(1).h(h).flex_none()
      .child(div().px(10).pb(4).flex_none().text_size(13).line_height("18px").font_weight(700).text_color(C.mu).child(title))
      .child(v_flex().id(id).gap(1).flex_1().min_h(0).overflow_y_scrollbar().mode("hover").children(rows));
  }

  spaceRows(list, fixture) {
    const color = { blocked: C.pk, working: C.ok, done: C.mt };
    return list.map(s => this.item({
      id: `chibi-space-${s.id}`, title: s.name, on: s.active,
      mark: color[s.status] ? { color: color[s.status] } : { color: C.mu, hollow: true },
      click: fixture ? null : () => run("space.select", { id: s.id }),
    }));
  }

  agentRows(list, now, fixture) {
    const tone = { needs: C.pkText, limit: C.yl, done: C.mt, working: C.mu, idle: C.mu };
    const mark = { blocked: { color: C.pk }, working: { color: C.ok }, done: { color: C.mt }, idle: { color: C.mu, hollow: true } };
    return list.map(a => {
      const limited = quotaEmptyFor(a.app || a.program?.key, this.quota?.accounts);
      const word = statusWord(a, now, limited);
      const sub = /^\d+$/.test(a.tab_name ?? "") ? a.space_name : a.tab_name || a.space_name;
      return this.item({
        id: `chibi-agent-${a.address}`, title: a.program?.name || a.app || "Agent", sub, on: a.focused,
        mark: limited && a.status !== "blocked" ? { color: C.yl } : mark[a.status] ?? { color: C.mu, hollow: true },
        right: { text: word.text, color: tone[word.tone], bold: word.tone === "needs" },
        click: fixture ? null : () => run("pane.focus", { pane: a.pane }),
      });
    });
  }

  chip(c, id, fixture) {
    return h_flex().id(`chibi-wchip-${id}-${c.number}`).flex_none().h(17).min_w(20).px(3).items_center().justify_center().rounded(5)
      .bg(C.chip).hover(st => st.bg(C.chipHover)).text_size(11).line_height("16px").font_weight(700).text_color(C.fg)
      .when(Boolean(c.pane) && !fixture, el => el.cursor_pointer().tooltip(`Go To P${c.number}`)
        .on_click((_e, cx) => { cx.stop_propagation(); run("pane.focus", { pane: c.pane }); }))
      .child(`P${c.number}`);
  }

  // One row of the Workers list: a group (a click opens or closes it), a single worker, or a worker of an open group.
  workerItem(row, fixture) {
    const { shown, more } = fitChips(row.chips, chipRoom({ kind: row.what, times: row.times, indent: row.indent }));
    const group = row.kind === "group";
    const member = row.kind === "member";
    const peek = Boolean(row.peek) && !group && !fixture;
    const tone = row.needs ? C.pk : C.ok;
    const mark = group
      ? div().size(9).flex_none().flex().items_center().justify_center().text_color(tone).child(svg(`${ART}/chevron-${row.open ? "down" : "right"}.svg`).size(11))
      : dot(tone);
    return h_flex().id(`chibi-worker-${row.id}`).w_full().h(46).pl(10 + row.indent).pr(10).gap(8).flex_none().items_center().rounded(6)
      .tooltip(peek ? `${row.title}: Look Inside` : row.title)
      .when(row.open, el => el.bg(C.on)).when(!row.open, el => el.hover(s => s.bg(C.hover)))
      .when(group, el => el.cursor_pointer()
        .on_click((_e, cx) => { if (this.open.has(row.key)) this.open.delete(row.key); else this.open.add(row.key); cx.notify(); }))
      .when(peek, el => el.cursor_pointer().on_click(() => run("terminal.peek", { terminal: row.peek })))
      .child(mark)
      .child(v_flex().flex_1().min_w(0)
        .child(h_flex().w_full().gap(6).items_center()
          .child(div().flex_1().min_w(0).truncate().text_size(14).line_height("20px").font_weight(member ? 500 : 700).text_color(member ? C.mu : C.fg).child(row.name))
          .when(Boolean(row.age), el => el.child(div().flex_none().text_size(13).line_height("18px").font_weight(500).text_color(C.mu).child(row.age))))
        .child(h_flex().w_full().gap(8).items_center()
          .child(div().flex_1().min_w(0).truncate().text_size(13).line_height("18px").font_weight(500).text_color(row.needs ? C.pkText : C.mu)
            .child(row.needs ? "Needs You" : [row.what, row.times].filter(Boolean).join(" ")))
          .when(shown.length > 0, el => el.child(h_flex().flex_none().gap(2).items_center()
            .children(shown.map(c => this.chip(c, row.id, fixture)))
            .when(more > 0, el => el.child(div().flex_none().h(18).px(2).flex().items_center().text_size(11).line_height("16px").font_weight(700).text_color(C.mu).child(`+${more}`)))))));
  }

  castArea(plan) {
    const box = div().flex_1().min_h(0).w(WIDTH).relative();
    if (!plan.cast) return box;
    let list = arrangeCast(this.cast);
    const small = plan.cast.tier === "small" || plan.cast.tier === "front";
    if (plan.cast.tier === "front") list = frontRow(this.cast); // short on space: the three most urgent, no back row
    const { size, slots } = castSlots(list.length, small);
    return box.children(list.map((c, i) => {
      const slot = slots[i];
      const up = c.pose === "sleep" || c.pose === "empty" ? Math.floor(this.tick / 4) % 2 === 1 : (this.tick + i) % 2 === 1;
      const s = size;
      // The app wires a tooltip on a div, not on an image (it warned on every draw), so a box carries it.
      return div().absolute().left(slot.x).bottom(slot.y + (up ? 5 : 0)).w(s).h(s).tooltip(castTitle(c.who, c.pose))
        .child(image(`${ART}/${c.who}-${c.pose}-${s}.png`).w(s).h(s));
    }));
  }

  quotaPanel(scene, { accounts, more, height }) {
    const key = (color, label) => h_flex().gap(5).items_center()
      .child(div().size(8).bg(color)).child(div().text_size(13).line_height("20px").text_color(C.mu).child(label));
    const row = (a, i) => {
      const h = heartsFor(a);
      return h_flex().id(`chibi-quota-${i}`).h(20).flex_none().items_center().gap(4).tooltip(h.label)
        .child(div().flex_1().min_w(0).truncate().text_size(14).line_height("20px").font_weight(600).text_color(C.fg).child(a.name))
        .child(h.reported
          ? h_flex().flex_none().gap(3).children(h.hearts.map(x => image(`${ART}/heart-${x.art}.png`).w(16).h(12)))
          : div().flex_none().text_size(13).line_height("20px").text_color(C.dim).child("Not Reported"));
    };
    const body = v_flex().relative().px(12).pt(10).pb(12).gap(7)
      .child(h_flex().h(20).items_center()
        .child(div().text_size(13).line_height("20px").font_weight(700).text_color(C.fg).child("Quota Left"))
        .child(h_flex().ml_auto().gap(10).child(key("#ff8fb3", "5h")).child(key("#5fe3da", "Week"))))
      .children(accounts.map(row))
      .when(more > 0, el => el.child(div().h(20).flex_none().text_size(13).line_height("20px").text_color(C.dim).child(`+${more} More`)));
    return this.glass(scene, this.size.height - height, body, height);
  }

  // ------------------------------------------------------------------ render

  render(cx) {
    const now = Date.now();
    const fixture = this.fixture;
    const o = layoutOptions();
    const scene = SCENES.includes(o.scene) ? o.scene : "night";
    const spaceList = fixture?.spaces ?? spaces();
    const agentList = fixture?.agents ?? agents();
    if (!fixture) setAgentOrder(agentList.map(a => a.address));

    // The shown tab and its panes: the numbers, and which workers are its own.
    const shown = fixture ? null : selectedTab(spaces());
    const tabPanes = shown ? panes().filter(p => p.tab === shown.tab).map(p => ({ pane: p.pane, terminal: p.terminal })) : [];
    const order = paneNumbers(shared("chibi.order")?.[shown?.tab], tabPanes.map(p => p.pane));
    const sessions = shared("chibi.paneSessions");
    const family = familyPanes(tabPanes, terminals()); // and the terminals their agents started, which have no pane
    const asked = shown && !shown.remote ? workerQuery(family, terminals(), sessions) : null;
    const helpers = asked ? helperArgs(terminals(), tabPanes) : ""; // a new helper asks at once; its process ids may change without that
    const query = asked ? { ...asked, helpers, key: asked.key + helpers.replace(/=[^,]*/g, ""), tab: shown.tab } : null;
    const known = query ? this.cache.get(query.tab) : null; // this tab's own last answer, if any
    if (!fixture) {
      this.query = query;
      // Ask at once for a tab that has no answer for its panes yet, an answer that went stale while it was not shown (or while a
      // collector was slow), and for the first draw after the window shows again. The tab's last rows stay drawn meanwhile.
      const stale = !known || now < known.at || now - known.at > ANSWER_MAX_AGE_MS;
      const shownAgain = this.wasHidden && window()?.visible !== false;
      if (shownAgain) this.wasHidden = false;
      if (query && (known?.key !== query.key || stale || shownAgain)) this.refreshWorkers(cx, true);
      this.syncOrder(cx);
    }
    // The rows of the shown tab: a fresh answer with ages; a stale one for about 3 s without ages (a job it can no longer vouch
    // for must not get a time worked out from its start); then none.
    const view = fixture ? { workers: [], vouched: true, since: null }
      : viewWorkers(known, now, this.staleSince && this.staleSince.tab === query?.tab ? this.staleSince.at : null);
    if (!fixture) {
      const was = this.staleSince?.at ?? null;
      this.staleSince = view.since ? { tab: query?.tab, at: view.since } : null;
      if (view.since && view.since !== was) cx.timer.after(STALE_GRACE_MS + 50, cx => cx.notify()); // draw again when the wait is over
    }
    const placed = fixture
      ? (fixture.workers ?? []).map(w => ({ ...w, number: Number.isFinite(w.number) ? w.number : null }))
      : [...placeWorkers(view.workers, family, order, sessions),
        ...(shown?.remote ? [] : helpersOf(terminals(), tabPanes, known?.workers)).map(h => ({ ...h, number: order.indexOf(h.pane) + 1 }))];
    // the answer in use goes stale a moment after it was made: draw once more then (a failing collector must not leave old rows)
    this.staleAt = known && !fixture && now <= known.at + ANSWER_MAX_AGE_MS ? known.at + ANSWER_MAX_AGE_MS + 1 : 0;

    const input = castInput(agentList, placed, this.quota?.accounts);
    const key = JSON.stringify(input);
    if (this.ready && key !== this.castKey) this.refreshCast(cx, input, key);

    const sRows = this.spaceRows(spaceList, Boolean(fixture));
    const aRows = this.agentRows(agentList, now, Boolean(fixture));
    const groups = view.vouched ? groupWorkers(placed, now) : blankAges(groupWorkers(placed, now));
    for (const k of [...this.open]) if (!groups.some(g => g.key === k && g.count > 1)) this.open.delete(k);
    const wModels = rowModels(groups, this.open);
    const wRows = wModels.map(r => this.workerItem(r, Boolean(fixture)));
    const emptyAgents = [div().h(36).px(10).flex_none().text_size(13).line_height("36px").text_color(C.dim).child("No Agents Open")];
    const lists = [
      { id: "chibi-spaces", title: "Spaces", rows: sRows, natural: 22 + sRows.length * PITCH.space },
      { id: "chibi-agents", title: "Agents", rows: aRows.length ? aRows : emptyAgents, natural: 22 + Math.max(1, aRows.length) * PITCH.agent },
    ];
    if (wRows.length) lists.push({ id: "chibi-workers", title: "Workers", rows: wRows, natural: 22 + wRows.length * PITCH.worker });

    const chrome = 2 + 10 + 8 + (lists.length - 1) * 14; // border, padding, gaps between lists
    const panelHeight = chrome + lists.reduce((sum, l) => sum + l.natural, 0);
    const layout = { height: this.size.height, gap: GAP, panelHeight, castCount: this.cast.length };
    const quota = quotaPlan(this.quota?.accounts, layout);
    const plan = sidebarPlan({ ...layout, quotaHeight: quota.height });
    const panelH = Math.round(Math.min(panelHeight, plan.panelMax));
    const heights = shareHeights(lists.map(l => l.natural), panelH - chrome, 22 + 2 * 37);
    const body = v_flex().size_full().gap(14).px(6).pt(10).pb(8).overflow_hidden()
      .children(lists.map((l, i) => this.section(l.id, l.title, l.rows, heights[i])));

    return v_flex().id("chibi-side").size_full().relative().gap(GAP)
      .on_size_change((size, cx) => {
        if (Math.abs(size.height - this.size.height) < 1) return;
        this.size = size;
        cx.notify();
      })
      .when(panelH > 4, el => el.child(this.glass(scene, 0, body, panelH)))
      .child(this.castArea(plan))
      .child(this.quotaPanel(scene, quota));
  }
}
