// Chibi tab bar: tabs, New Tab, then Tab Stats, Rest, a divider, minus and plus for panes.
// Also the "Close This Pane?" question, opened as a dialog of this same mod (props.ask).
// Pure rules live in logic.js (tested); this file only draws and calls the app.
import { View, div, svg } from "gpui-kit";
import { h_flex, v_flex, ScrollHandle } from "gpui-base";
import {
  checking, closeOverlay, focused, home, layout, nextCommand, openOverlay, panes, props, run, setShared, settings, shared, spaces, theme,
} from "herdr";
import { ASK_BEAT, askOpen, askText, confirmPlan, isRepeat, minusPlan, minusVisible, nextOverlayAction, panelMark, panelStillOpen, popupAt, tabMark } from "./logic.js";
import { SplitQueue, fixtureTabStatus, markSplit, paneLabels, seenPane } from "./common.js";
import { probeEnv } from "./env.js";

const C = {
  fg: "#f3f4fb", mu: "#c3c7da", dim: "#a0a4bd", pk: "#ff6f91", ok: "#5fe3da", mt: "#00ffcb",
  on: "#ffffff1f", hover: "#ffffff14", btn: "#ffffff1f", btnHover: "#ffffff30", line: "#ffffff38",
};
const ROW = 32;
// Panels opened from the bar. Their mods belong to the Tab Stats and Rest work; a missing mod must not break the bar.
const PANELS = {
  stats: { mod: "chibi-stats", width: 640, label: "Tab Stats" },
  rest: { mod: "chibi-rest", width: 440, label: "Rest" },
};

// A stale overlay id must never break a click.
const safeClose = id => { try { closeOverlay(id); } catch { /* already gone */ } };

export default class ChibiTabs extends View {
  init(_props, cx) {
    this.ask = props()?.ask ?? null;
    if (props()?.probe) { this.probe = true; return; }
    if (this.ask) { this.initAsk(cx); return; }
    this.scroll = ScrollHandle.new();
    this.swipe = { acc: 0, steps: 0, at: 0, last: 0 };
    this.pressed = null;
    this.hoverTab = null;
    this.open = null;       // which panel we believe is open: "stats", "rest" or null
    this.ids = {};          // overlay ids by panel
    this.bar = null;        // the bar's box in window pixels, from the last pointer move over it
    this.lastMinus = 0;
    this.openedAt = 0;
    this.env = { fixture: null };
    this.selected = null;
    if (checking()) return;
    cx.spawn(async cx => { this.env = await probeEnv(); cx.notify(); });
    cx.timer.every(1500, cx => this.reconcile(cx));
    // Test hook, and the same path the buttons use: `herdr-app do chibi-tabs.plus` (also .minus, .stats, .rest).
    cx.spawn(async cx => {
      for (let fails = 0; fails < 5;) {
        try { const c = await nextCommand(); fails = 0; this.command(c, cx); cx.notify(); } catch { fails++; }
      }
    });
  }

  // The question: focus, a heartbeat other copies of the bar can see, and leaving by itself when its pane goes.
  initAsk(cx) {
    this.handle = cx.focus_handle();
    this.handle.focus();
    this.closing = false;
    if (checking()) return;
    setShared("chibi.ask", Date.now());
    cx.timer.every(ASK_BEAT, () => { if (!this.closing) setShared("chibi.ask", Date.now()); }); // a heartbeat: a crash leaves it to go stale
    cx.timer.every(400, cx => {
      if (!this.closing && !panes().some(p => p.pane === this.ask.pane)) this.finish(cx, false, 0);
    });
  }

  async close() { if (this.ask && shared("chibi.ask")) setShared("chibi.ask", null); }

  // Close the question. After a click it stays a moment (blank), so the second click of a double-click
  // lands on it and not on the terminal underneath.
  finish(cx, confirm, delay) {
    if (this.closing) return;
    this.closing = true;
    cx.notify();
    if (confirm) {
      // Look again: the pane may be gone, or the last one of its tab. A finished agent is still closed.
      try { if (confirmPlan({ pane: this.ask.pane, panes: panes() }) === "close") run("pane.close", { pane: this.ask.pane }); } catch { /* nothing to close */ }
    }
    if (delay > 0) cx.timer.after(delay, () => safeClose(props()?.overlay));
    else safeClose(props()?.overlay);
  }

  command(name, cx) {
    if (name === "plus") this.plus(cx);
    else if (name === "minus") this.minus();
    else if (name === "stats" || name === "rest") this.panel(name);
  }

  // ----------------------------------------------------------------- actions

  // Plus: through a queue (see SplitQueue in common.js): one split at a time, so n clicks give n splits.
  // The focused pane's header answers (it knows its own pixel width); with no answer the bar splits beside.
  plus(cx) {
    this.cx = cx; // only used inside the callback that set it
    this.splits ??= new SplitQueue({
      now: () => Date.now(),
      later: (ms, fn) => this.cx.timer.after(ms, cx => { this.cx = cx; fn(); }),
      paneCount: () => { const tab = spaces().find(s => s.active)?.tabs.find(t => t.active); return panes().filter(p => p.tab === tab?.id).length; },
      acks: () => shared("chibi.splitAck"),
      mark: (id, by) => setShared("chibi.splitAck", markSplit(shared("chibi.splitAck"), id, by)),
      send: id => { try { run(`chibi-head.split-${id}`); } catch { /* the fallback covers it */ } },
      fallbackSplit: () => {
        const pane = focused()?.pane;
        try { run("pane.split", { direction: "right", ...(pane ? { pane } : {}) }); } catch { /* no pane to split */ }
      },
    });
    this.splits.press();
  }

  // Minus: close the focused pane. A working or blocked agent asks first; the pane is fixed now, so a focus
  // change cannot redirect it. One action per double-click, and one question at a time.
  minus(event) {
    const now = Date.now();
    if ((event?.click_count ?? 1) > 1 || isRepeat({ last: this.lastMinus, now })) return;
    if (askOpen(shared("chibi.ask"), now)) return;
    this.lastMinus = now;
    const f = focused();
    const all = panes();
    const own = all.find(p => p.pane === f?.pane);
    if (!own) return;
    const tabs = spaces().find(s => s.active)?.tabs ?? [];
    const { pane } = seenPane(own, all, tabs, this.env.fixture);
    const tab = tabs.find(t => t.id === pane.tab);
    const labels = paneLabels(pane, { tabName: tab?.name, tabNamed: tab?.named }, home());
    const plan = minusPlan({ pane, tabPanes: tab?.panes ?? 0, name: labels.name, task: labels.detail });
    try {
      if (plan.kind === "close") run("pane.close", { pane: plan.pane });
      else if (plan.kind === "ask") {
        openOverlay({ mod: "chibi-tabs", kind: "dialog", modal: true, frame: "none", width: 420, height: 196, props: { ask: plan.ask } });
      }
    } catch { /* the pane went away under us */ }
  }

  // Tab Stats and Rest: a popup under the bar at its right end. The same button again closes it.
  panel(kind) {
    const spec = PANELS[kind];
    const act = nextOverlayAction({ open: this.open, pressed: kind });
    if (act.close && this.ids[act.close]) { safeClose(this.ids[act.close]); this.ids[act.close] = null; }
    this.open = act.open;
    this.openedAt = Date.now();
    if (!act.open) return;
    const space = spaces().find(s => s.active);
    const tab = space?.tabs.find(t => t.active);
    const at = this.where(spec.width);
    try {
      if (shared(panelMark(spec.mod)) != null) setShared(panelMark(spec.mod), null); // a mark from an earlier run says nothing now
      this.ids[kind] = openOverlay({
        mod: spec.mod, kind: "popup", width: spec.width, ...(at ? { at } : {}),
        ...(kind === "stats" ? { props: { tab: tab?.id ?? null, space: space?.id ?? null } } : {}),
      });
    } catch { this.open = null; }
  }

  // The app does not say when a popup closes (Esc, a click elsewhere), so while we think one is open we look at what the
  // panel published (see panelStillOpen), every 1.5 s and when the pointer comes back to the bar. No process is started.
  reconcile(cx) {
    if (!this.open) return;
    let mark;
    try { mark = shared(panelMark(PANELS[this.open].mod)); } catch { return; } // keep what we believe
    if (!panelStillOpen({ mark, openedAt: this.openedAt, now: Date.now() })) { this.open = null; this.ids = {}; cx.notify(); }
  }

  // Window position for a panel: its right edge on the bar's right edge, just under the bar.
  where(width) {
    let box = this.bar;
    if (!box) { // no pointer has crossed the bar yet: work it out from the layout's padding, sidebar and gap
      const root = layout();
      const side = (root?.children ?? []).find(n => n.id === "chibi-sidebar")?.size?.px ?? 240;
      const pad = root?.padding ?? 8, gap = root?.gap ?? 8;
      if (!this.rowWidth) return null;
      box = { x: pad + side + gap, y: pad, width: this.rowWidth, height: 38 };
    }
    return popupAt({ barRight: box.x + box.width, barBottom: box.y + box.height, width });
  }

  // One tab per wheel notch; a touchpad swipe moves a tab per 60 px, at most one every 100 ms.
  wheel(e) {
    if (e.delta_lines) { if (e.delta_lines.y) run(e.delta_lines.y > 0 ? "tab.prev" : "tab.next"); return; }
    const s = this.swipe, now = Date.now();
    if (e.touch_phase === "started" || now - s.at > 250 || e.delta.y * s.acc < 0) Object.assign(s, { acc: 0, steps: 0 });
    s.at = now;
    s.acc += e.delta.y;
    const need = s.steps ? 60 : 20;
    if (Math.abs(s.acc) < need || now - s.last < 100) return;
    s.acc -= Math.sign(s.acc) * need;
    s.steps++;
    s.last = now;
    run(e.delta.y > 0 ? "tab.prev" : "tab.next");
  }

  // ------------------------------------------------------------------ pieces

  // The second click of a double-click does nothing here (the app itself closes the panel on it), and the bar is drawn
  // again by hand: a panel closed before it published that it was open changes nothing else the app would notice, so the
  // button used to stay lit.
  press(event, act, cx) {
    if ((event?.click_count ?? 1) > 1) return;
    act();
    cx.notify();
  }

  textButton(id, label, on, act) {
    const stop = (_e, cx) => cx.stop_propagation();
    return h_flex().id(id).h(ROW).px(12).items_center().flex_none().rounded(6).whitespace_nowrap()
      .text_size(14).font_weight(700).text_color(on ? C.fg : C.mu).when(on, el => el.bg(C.on))
      .hover(s => s.bg(on ? C.on : C.hover).text_color(C.fg)).cursor_pointer()
      .accessibility_label(label).tooltip(label).on_mouse_down("left", stop).on_click((e, cx) => this.press(e, act, cx)).child(label);
  }

  squareButton(id, glyph, label, act) {
    const stop = (_e, cx) => cx.stop_propagation();
    return h_flex().id(id).w(32).h(28).ml(4).flex_none().items_center().justify_center().rounded(6)
      .bg(C.btn).text_color(C.fg).text_size(18).line_height("18px").font_weight(700)
      .hover(s => s.bg(C.btnHover)).cursor_pointer()
      .accessibility_label(label).tooltip(label).on_mouse_down("left", stop).on_click(act).child(glyph);
  }

  tabItem(c, i, shown, statusOf, space, cx) {
    const status = statusOf(c);
    const mark = tabMark(status);
    const tone = C[mark.tone];
    const hovered = this.hoverTab === c.id;
    const stop = (_e, cx) => cx.stop_propagation();
    const dot = hovered
      ? div().id(`chibi-tab-x-${c.id}`).size(14).flex_none().flex().items_center().justify_center().text_color(C.fg).rounded(3)
        .hover(s => s.bg(C.btnHover)).accessibility_label("Close Tab").tooltip("Close Tab")
        .on_mouse_down("left", stop).on_click((_e, cx) => { cx.stop_propagation(); run("tab.close", { id: c.id }); })
        .child(svg("mods/pane/close.svg").size(11))
      : div().size(14).flex_none().flex().items_center().justify_center()
        .child(div().size(9).when(mark.hollow, el => el.border(2).border_color(tone)).when(!mark.hollow, el => el.bg(tone)));
    return h_flex().id(`chibi-tab-${c.id}`).h(ROW).pl(10).pr(13).gap(7).items_center().flex_none().rounded(6)
      .when(c.active, el => el.bg(C.on)).when(!c.active, el => el.hover(s => s.bg(C.hover)))
      .text_size(14).font_weight(700).text_color(c.active ? C.fg : C.mu).cursor_pointer()
      .tooltip(c.name)
      .on_hover((h, cx) => { if (h ? this.hoverTab !== c.id : this.hoverTab === c.id) { this.hoverTab = h ? c.id : null; cx.notify(); } })
      .on_mouse_down("left", (e, cx) => { cx.stop_propagation(); this.pressed = c.id; if (e.click_count === 2) run("tab.rename", { id: c.id }); })
      .on_mouse_up("left", () => {
        const from = this.pressed; this.pressed = null;
        if (from && from !== c.id && shown.some(t => t.id === from)) run("tab.move", { id: from, index: i + 1 });
        else run("tab.select", { id: c.id });
      })
      .on_mouse_up("middle", (_e, cx) => { cx.stop_propagation(); run("tab.close", { id: c.id }); })
      .on_mouse_down("right", (_e, cx) => { cx.stop_propagation(); openOverlay({ mod: "menu", kind: "popup", width: 200, props: { tab: "tab", target: { id: c.id, space: space?.id } } }); })
      .child(dot)
      .child(div().min_w(0).max_w(180).truncate().child(c.name));
  }

  // ------------------------------------------------------------------ the question

  renderAsk(cx) {
    // Blank while the second click of a double-click goes by; it still takes the clicks so they do not reach the terminal.
    if (this.closing) return div().id("chibi-ask-gone").size_full().on_mouse_down("left", (_e, cx) => cx.stop_propagation()).on_click((_e, cx) => cx.stop_propagation());
    const t = theme();
    const words = askText(this.ask);
    const button = (id, label, bg, fg, border, act) => h_flex().id(id).h(32).px(14).items_center().rounded(8)
      .border(1).border_color(border).bg(bg).text_color(fg).text_size(13).font_weight(700).cursor_pointer()
      .hover(s => s.opacity(0.88)).on_mouse_down("left", (_e, cx) => cx.stop_propagation()).on_click((_e, cx) => { cx.stop_propagation(); act(cx); }).child(label);
    // Enter, Esc and N cancel; only a click on "Close Pane" closes. Enter must never close a working agent.
    return v_flex().id("chibi-ask").track_focus(this.handle).size_full().min_h(0).p(18).gap(12).rounded(8).bg(t.popover)
      .border(1).border_color("#ffffff42").text_size(13)
      .on_key_down((e, cx) => {
        if (e.key === "enter" || e.key === "escape" || e.key === "n") this.finish(cx, false, 0);
        else return;
        cx.stop_propagation();
      })
      .child(div().text_size(16).font_weight(800).text_color(t.foreground).child(words.title))
      .child(div().flex_1().min_h(0).text_size(14).line_height("20px").text_color(t.muted).child(words.body))
      .child(h_flex().justify_end().gap(8)
        .child(button("chibi-ask-cancel", words.cancel, "#ffffff24", t.foreground, "#ffffff66", cx => this.finish(cx, false, 400)))
        .child(button("chibi-ask-close", words.confirm, "#ff6f9124", "#ffb0c1", "#ff6f91", cx => this.finish(cx, true, 400))));
  }

  // The size of the pane area, published for the pane headers (a block of no width beside the panes).
  renderProbe() {
    return div().id("chibi-probe").size_full().on_size_change(({ width, height }, cx) => {
      const zoom = Number(settings()?.zoom) || 1;
      this.last?.cancel();
      this.last = cx.timer.after(120, () => {
        const area = { w: Math.round(width / zoom), h: Math.round(height / zoom) };
        const old = shared("chibi.area");
        if (!old || old.h !== area.h || old.w !== area.w) setShared("chibi.area", area);
      });
    });
  }

  // ------------------------------------------------------------------ render

  render(cx) {
    if (this.probe) return this.renderProbe(cx);
    if (this.ask) return this.renderAsk(cx);
    const space = spaces().find(s => s.active);
    const shown = space?.tabs ?? [];
    const active = shown.findIndex(t => t.active);
    const activeTab = shown[active];
    const fixture = this.env.fixture;
    const statusOf = c => fixture ? (fixtureTabStatus(fixture, c) ?? c.status) : c.status;
    const selected = activeTab?.id;
    if (selected !== this.selected) { this.selected = selected; if (active >= 0) this.scroll.scroll_to_item(active); }

    return h_flex().id("chibi-tab-row").size_full().min_w(0).px(7).items_center().gap(4)
      .on_size_change(({ width }, cx) => { if (width !== this.rowWidth) { this.rowWidth = width; cx.notify(); } })
      .on_mouse_move((e, cx) => { if (e.bounds) this.bar = e.bounds; this.reconcile(cx); })
      .on_window_mouse_move(e => { if (e.pressed_button !== "left") this.pressed = null; })
      .on_mouse_up("left", () => { this.pressed = null; })
      .on_scroll_wheel((e) => this.wheel(e))
      .child(div().relative().flex_initial().min_w(0).h(ROW)
        .child(h_flex().id("chibi-tab-scroll").h_full().gap(4).items_center().overflow_x_scroll().track_scroll(this.scroll)
          .on_size_change((_s, cx) => { if (active >= 0) { this.scroll.scroll_to_item(active); cx.notify(); } })
          .children(shown.map((c, i) => this.tabItem(c, i, shown, statusOf, space, cx)))))
      .child(div().id("chibi-tab-new").size(ROW).flex_none().flex().items_center().justify_center().rounded(6)
        .text_color(C.mu).text_size(17).font_weight(700).hover(s => s.bg(C.hover).text_color(C.fg)).cursor_pointer()
        .accessibility_label("New Tab").tooltip("New Tab")
        .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
        .on_click(() => openOverlay({ mod: "new-menu", kind: "popup", width: 250, height: 512 }))
        .child("+"))
      .child(div().flex_1())
      .child(this.textButton("chibi-stats", "Tab Stats", this.open === "stats", () => this.panel("stats")))
      .child(this.textButton("chibi-rest", "Rest", this.open === "rest", () => this.panel("rest")))
      .child(div().w(1).h(18).mx(8).flex_none().bg(C.line))
      .when(minusVisible(activeTab), el => el.child(this.squareButton("chibi-minus", "−", "Close This Pane", e => this.minus(e))))
      .child(this.squareButton("chibi-plus", "+", "Add A Pane", (_e, cx) => this.plus(cx)));
  }
}
