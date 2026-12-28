// The windows of the rest timer: "Time For A Stretch?", the 5 minute break and the wind down.
// The host (mod chibi-rest) opens them as `window` overlays, which leave the keyboard where it was:
// a letter typed while one is open still reaches the terminal. Only a mouse click on a button answers.
// Props: {view: "stretch" | "windDown" | "break", who, minutes, start, waiting}.
import { View, div, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { checking, closeOverlay, props, run } from "herdr";
import { BREAK, countdown, reminderCopy } from "./logic.js";

const ART = "mods/chibi-sidebar/art";
const C = { fg: "#f3f4fb", mu: "#c3c7da", ok: "#5fe3da", ink: "#0d1a2c", chip: "#ffffff1f", panel: "#12142c", edge: "#ffffff57" };
const SELF_CLOSE_MS = 75_000; // the host closes an unanswered reminder at 60 s; this is only a safety net

export default class ChibiReminder extends View {
  init(_props, cx) {
    this.p = props() ?? {};
    this.openedAt = Date.now();
    if (checking()) return;
    if (this.p.view === "break") cx.timer.every(1000, cx => cx.notify());
    else cx.timer.every(5000, () => { if (Date.now() - this.openedAt > SELF_CLOSE_MS) closeOverlay(this.p.overlay); });
  }

  // The window went away (we closed it, or something else did): tell the host, which undoes what a vanished window held.
  async close(_cx) {
    if (this.p?.overlay) run(`chibi-rest.closed_${this.p.overlay}`);
  }

  answer(command) {
    run(`chibi-rest.${command}`);
    closeOverlay(this.p.overlay);
  }

  button(id, text, primary, command, width) {
    return h_flex().id(id).h(44).px(12).items_center().justify_center().rounded(8).cursor_pointer().whitespace_nowrap()
      .when(width == null, el => el.flex_1()).when(width != null, el => el.w(width))
      .text_size(15).line_height("20px").font_weight(700)
      .bg(primary ? C.ok : C.chip).text_color(primary ? C.ink : C.fg)
      .hover(s => s.bg(primary ? "#7ff0e8" : "#ffffff2e"))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation()) // a press on a button is a click, not a drag of the window
      .on_click(() => this.answer(command))
      .child(text);
  }

  render(_cx) {
    const p = this.p;
    const who = p.who || "claude";
    const frame = () => v_flex().id("chibi-reminder").w(440).p(28).gap(14).items_center().rounded(8).border(1).border_color(C.edge)
      .bg(C.panel).shadow_lg().text_color(C.fg).text_center();
    const text = (t, size, weight, color = C.fg) => div().text_size(size).line_height(`${Math.round(size * 1.35)}px`).font_weight(weight).text_color(color).child(t);

    if (p.view === "break") {
      const c = countdown(p.start ?? this.openedAt, Date.now());
      return frame()
        .child(image(`${ART}/${who}-sleep-144.png`).w(144).h(144).flex_none())
        .child(c.done ? text(BREAK.done, 36, 800) : text(c.text, 48, 800))
        .child(text(c.done ? BREAK.doneSub : BREAK.instruction, 16, 600))
        .when(Boolean(p.waiting), el => el.child(text(p.waiting, 15, 500, C.mu)))
        .child(this.button("reminder-back", BREAK.back, false, "back", 200));
    }
    const copy = reminderCopy(p.view, p.minutes ?? 50);
    const second = p.view === "windDown" ? "dismiss" : "snooze";
    return frame()
      .child(image(`${ART}/${who}-${copy.pose}-144.png`).w(144).h(144).flex_none())
      .child(text(copy.title, 24, 800))
      .when(Boolean(copy.line), el => el.child(text(copy.line, 16, 600)))
      .child(text(copy.sub, 15, 500, C.mu))
      .child(h_flex().w_full().gap(10)
        .child(this.button("reminder-primary", copy.primary, true, p.view === "windDown" ? "dismiss" : "break"))
        .child(this.button("reminder-secondary", copy.secondary, false, second)));
  }
}
