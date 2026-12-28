// Tab Stats: worker runs, tokens, cache and cost of one tab, from the collector's `tab` command.
// Opened by the tab bar: openOverlay({mod: "chibi-stats", kind: "popup", props: {tab, space}}).
// Needs the session ids of the agents that have been in the tab: the always-running mod chibi-rest records them.
// Reads local files only. No network calls.
import { View, div, image } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { checking, closeOverlay, exec, home, panes, props, readTextFile, setShared, shared, terminals } from "herdr";
import { NOT_REPORTED, figuresLoading, figuresOf, noteFor, readPending, rowModels, tabTerminals, titleOf, unambiguousSessions } from "./format.js";

const ART = "mods/chibi-stats/art";
const COLLECTOR = ".local/share/herdr-chibi/collector/chibi_data.py";
const MARK = "chibi.open.chibi-stats";
const REFRESH = 10_000;
const MARK_BEAT = 10_000; // keep in step with PANEL_BEAT in chibi-tabs/logic.js
const ROW_H = 55;
const MAX_ROWS = 6; // more rows scroll
const C = { fg: "#f3f4fb", mu: "#c3c7da", dim: "#a0a4bd", ok: "#5fe3da", yl: "#ffd166", panel: "#12142c", line: "#ffffff24", chip: "#ffffff1f" };
const TONE = { plain: C.fg, cache: C.ok, paid: C.yl, missing: C.dim, plan: C.mu };
// "Not Reported" is about 80 px at 12 px: every figure column holds it, so it never runs into the model name. The name gets
// what is left of the 600 px (176 px: "Muse Ember 1.1 Free" is about 157 px).
const W = { char: 48, time: 84, tokens: 84, cache: 84, cost: 84 };
const GAP = 8;
const LOADING = ["Loading Tab Stats.", "Loading Tab Stats..", "Loading Tab Stats..."];

export default class ChibiStats extends View {
  init(_props, cx) {
    this.p = props() ?? {};
    this.fixture = null;
    this.collector = `${home()}/${COLLECTOR}`;
    this.status = "loading"; // loading | ready | waiting | error
    this.data = null;
    this.since = null;
    this.name = "";
    this.unresolved = [];
    this.pending = 0;
    this.firstFor = { key: "", iso: null };
    this.busy = false;
    if (checking()) return;
    // The tab bar asks whether this panel is still open: say so (and withdraw it in close()), see chibi-tabs/logic.js.
    if (this.p.overlay) { this.mark = { id: Math.random().toString(36).slice(2, 10), at: Date.now() }; setShared(MARK, this.mark); }
    cx.spawn(async cx => {
      await this.probe();
      this.refresh(cx);
    });
    cx.timer.every(REFRESH, cx => this.refresh(cx));
    if (this.mark) cx.timer.every(MARK_BEAT, () => { this.mark = { id: this.mark.id, at: Date.now() }; setShared(MARK, this.mark); }); // alive
  }

  async close() { if (this.mark && shared(MARK)?.id === this.mark.id) setShared(MARK, null); }

  // A collector path for development, and test data (off unless CHIBI_STATS_FIXTURE names a file with "chibi_stats_fixture": true).
  async probe() {
    try {
      const r = await exec("sh", ["-c", 'printf "%s\\n%s\\n" "$CHIBI_COLLECTOR" "$CHIBI_STATS_FIXTURE"'], { timeout: 5000 });
      const [collector, fixture] = r.stdout.split("\n");
      if (collector) this.collector = collector;
      if (fixture) {
        const raw = await readTextFile(fixture);
        const f = raw ? JSON.parse(raw) : null;
        if (f?.chibi_stats_fixture === true) this.fixture = f;
      }
    } catch { /* defaults */ }
  }

  async collect(args, timeout) {
    const r = await exec("python3", [this.collector, ...args], { timeout });
    if (r.code !== 0) throw new Error("collector exit " + r.code);
    return JSON.parse(r.stdout);
  }

  // One run at a time: a slow collector never piles up refreshes.
  refresh(cx) {
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async cx => {
      try {
        await this.load();
      } catch {
        if (!this.data) this.status = "error"; // with older numbers on screen, keep them
      } finally {
        this.busy = false;
        cx.notify();
      }
    });
  }

  async load() {
    const f = this.fixture;
    if (f) {
      if (f.delay_ms) await exec("sleep", [String(f.delay_ms / 1000)], { timeout: 30_000 });
      if (f.fail) throw new Error("test failure");
      this.name = f.name ?? "";
      this.since = Date.now() - (f.since_min ?? 60) * 60_000;
      this.unresolved = f.unresolved ?? [];
      this.data = f.data ?? null;
      this.status = "ready";
      return;
    }
    const test = shared("chibi.rest.tabs.fixture") != null; // the host holds test data only while a test file is on
    const saved = shared(test ? "chibi.rest.tabs.fixture" : "chibi.rest.tabs");
    const rec = saved?.tabs?.[this.p.tab];
    if (!rec) { this.status = this.data ? this.status : "waiting"; return; }
    this.name = rec.name ?? "";
    ({ pending: this.pending, unresolved: this.unresolved } = readPending(rec, test ? Date.now() : saved.updated, Date.now()));
    const ids = Object.keys(rec.sessions ?? {});
    // A chat open in two panes says nothing about where a run started, so it places no runs (as in the Workers list).
    // Its own tokens still count.
    const sure = new Set(test ? ids : unambiguousSessions(ids, shared("chibi.paneSessions")));
    const unsure = ids.filter(id => !sure.has(id));
    let since = rec.firstSeen;
    if (rec.preexisting && ids.length) {
      const key = ids.join(",");
      if (this.firstFor.key !== key) this.firstFor = { key, iso: (await this.collect(["first", "--sessions", key], 20_000)).first };
      const t = Date.parse(this.firstFor.iso ?? "");
      if (!Number.isNaN(t)) since = t;
    }
    this.since = since;
    // Runs also count when they started in one of the tab's terminals (fanout records it), once each.
    const where = tabTerminals(this.p.tab, panes(), terminals(), rec);
    this.data = await this.collect(["tab", "--sessions", ids.join(","), "--unsure", unsure.join(","), "--since", new Date(since).toISOString(), "--terminals", where], 40_000);
    this.status = "ready";
  }

  // ------------------------------------------------------------------ pieces

  figure(f) {
    const missing = f.tone === "missing";
    return v_flex().flex_1()
      .child(div().text_size(missing ? 16 : 24).line_height("30px").font_weight(missing ? 600 : 800).whitespace_nowrap().text_color(TONE[f.tone]).child(f.value))
      .child(div().text_size(14).line_height("20px").font_weight(500).text_color(C.mu).child(f.label))
      .when(Boolean(f.note), el => el.child(div().text_size(13).line_height("18px").text_color(C.yl).child(f.note)));
  }

  cell(text, width, color = C.fg) {
    return div().w(width).flex_none().text_right().whitespace_nowrap().text_size(text === NOT_REPORTED ? 12 : 14).line_height("20px").font_weight(600).text_color(color).child(text);
  }

  head(text, width) {
    return div().w(width).flex_none().text_right().whitespace_nowrap().text_size(13).line_height("18px").font_weight(700).text_color(C.mu).child(text);
  }

  row(r, i) {
    return h_flex().id(`stats-row-${i}`).h(ROW_H).flex_none().gap(GAP).items_center().border_t(1).border_color(C.line)
      .child(r.who ? image(`${ART}/${r.who}-working-48.png`).w(W.char).h(W.char).flex_none() : div().w(W.char).h(W.char).flex_none())
      .child(v_flex().flex_1().min_w(0)
        .child(div().truncate().text_size(15).line_height("20px").font_weight(700).text_color(C.fg).child(r.name))
        .child(div().truncate().text_size(13).line_height("18px").text_color(C.mu).child(r.sub)))
      .child(this.cell(r.time, W.time, r.time === NOT_REPORTED ? C.dim : C.fg))
      .child(r.tokensMissing
        ? this.cell(NOT_REPORTED, W.tokens + GAP + W.cache, C.dim)
        : h_flex().gap(GAP).flex_none()
          .child(this.cell(r.newTokens, W.tokens, r.newTokens === NOT_REPORTED ? C.dim : C.fg))
          .child(this.cell(r.cached, W.cache, r.cached === NOT_REPORTED ? C.dim : C.fg)))
      .child(this.cell(r.cost.text, W.cost, TONE[r.cost.tone]));
  }

  table(rows) {
    const header = h_flex().gap(GAP).items_center().pb(6)
      .child(div().w(W.char).flex_none())
      .child(div().flex_1().min_w(0).text_size(13).line_height("18px").font_weight(700).text_color(C.mu).child("Agent"))
      .child(this.head("Time", W.time)).child(this.head("New Tokens", W.tokens)).child(this.head("From Cache", W.cache)).child(this.head("Cost", W.cost));
    const body = v_flex().id("stats-rows").max_h(ROW_H * MAX_ROWS).overflow_y_scrollbar().mode("hover").children(rows.map((r, i) => this.row(r, i)));
    return v_flex().child(header).child(body);
  }

  message(text) {
    return h_flex().h(ROW_H * 2).items_center().justify_center().border_t(1).border_color(C.line)
      .child(Array.isArray(text) ? div().text_size(15).text_color(C.mu).frames(text, 400) : div().text_size(15).text_color(C.mu).child(text));
  }

  // ------------------------------------------------------------------ render

  render(_cx) {
    const now = Date.now();
    const loading = this.status === "loading" || this.status === "waiting";
    const sub = this.status === "waiting" ? "This Tab Has Not Been Seen Yet"
      : loading ? "Loading" : this.status === "error" ? "Could Not Read This Tab" : titleOf(this.name || this.p.name || "", this.since ?? now, now);
    const figures = loading ? figuresLoading() : figuresOf(this.status === "ready" ? this.data : null, { unresolved: this.unresolved.length, pending: this.pending });
    const rows = this.status === "ready" ? rowModels(this.data) : [];
    const note = this.status === "ready" ? noteFor(this.unresolved) : null;
    let body;
    if (loading) body = this.message(this.status === "waiting" ? "Waiting For This Tab To Be Recorded" : LOADING);
    else if (this.status === "error") body = this.message("Could Not Read The Stats. Trying Again Soon.");
    else if (!rows.length) body = this.message(this.unresolved.length ? "No Work Found So Far" : "No Work Recorded In This Tab Yet");
    else body = this.table(rows);
    return v_flex().id("chibi-stats").w(640).p(20).gap(18).bg(C.panel).text_color(C.fg)
      .child(h_flex().items_start()
        .child(v_flex().gap(2)
          .child(div().text_size(20).line_height("26px").font_weight(800).child("Tab Stats"))
          .child(div().text_size(14).line_height("20px").text_color(C.mu).child(sub)))
        .child(h_flex().id("stats-close").ml_auto().size(32).items_center().justify_center().rounded(6).cursor_pointer()
          .hover(s => s.bg(C.chip)).text_size(18).font_weight(700).child("×").tooltip("Close")
          .on_click(() => { if (this.p.overlay) closeOverlay(this.p.overlay); })))
      .child(h_flex().gap(0).children(figures.map(f => this.figure(f))))
      .child(body)
      .when(Boolean(note), el => el.child(div().text_size(13).line_height("18px").text_color(C.yl).child(note)));
  }
}
