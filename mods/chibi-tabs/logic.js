// Pure logic for the Chibi tab bar: no app calls, so it can be tested with `bun test`.
/** Minus shows only when the shown tab has two or more panes. */
export const minusVisible = tab => Number(tab?.panes) >= 2;

/**
 * Does closing this pane need a question first? A working or blocked agent does; idle shells and
 * finished agents close at once. Returns what to ask about, or null.
 */
export function closeAsk(pane) {
  if (!pane || (pane.status !== "working" && pane.status !== "blocked")) return null;
  const task = typeof pane.task === "string" && pane.task.trim() ? pane.task.trim() : null;
  return { status: pane.status, name: pane.name || "This Agent", task };
}

/**
 * What minus does for the focused pane. `tabPanes` is how many panes its tab has. A working or blocked
 * agent asks first (the question carries the pane, fixed now); anything else closes at once.
 */
export function minusPlan({ pane, tabPanes, name, task }) {
  if (!pane || !(tabPanes >= 2)) return { kind: "none" };
  const ask = closeAsk({ status: pane.status, name, task });
  return ask ? { kind: "ask", ask: { ...ask, pane: pane.pane } } : { kind: "close", pane: pane.pane };
}

/**
 * On confirm: close the pane only if it is still there and has a neighbour in its tab. A finished agent
 * is still closed (the person asked). Otherwise the question just goes away.
 */
export function confirmPlan({ pane, panes }) {
  const p = panes.find(x => x.pane === pane);
  if (!p) return "skip";
  return panes.filter(x => x.tab === p.tab).length >= 2 ? "close" : "skip";
}

/**
 * The close question writes its time to `chibi.ask` every ASK_BEAT while it is open and clears it when it closes. A
 * question that was cut short (a crash, a killed app) leaves the last time behind: after ASK_STALE with no beat it is no
 * longer a question, so the minus button works again.
 */
export const ASK_BEAT = 3_000;
export const ASK_STALE = 10_000;
export const askOpen = (stamp, now) => typeof stamp === "number" && Number.isFinite(stamp) && now - stamp < ASK_STALE && stamp - now < 2_000;

/** A press shortly after an earlier one is the second half of a double-click. */
export const isRepeat = ({ last, now }) => last > 0 && now - last < 500;

/** The words of the close question. Labels in Title Case; Cancel is the default. */
export function askText(ask) {
  const on = ask.task ? ` on ${ask.task}` : "";
  const what = ask.status === "blocked" ? `${ask.name} is waiting for you${on}.` : `${ask.name} is working${on}.`;
  return { title: "Close This Pane?", body: `${what} Closing the pane ends it and loses its work.`, cancel: "Cancel", confirm: "Close Pane" };
}

/** Window position for a panel that hangs from the right end of the bar. */
export function popupAt({ barRight, barBottom, width, gap = 6, margin = 8 }) {
  return { x: Math.max(margin, Math.round(barRight - width)), y: Math.round(barBottom + gap) };
}

/** Pressing a panel button: open its panel, or close it when it is the one open; another panel replaces it. */
export function nextOverlayAction({ open, pressed }) {
  if (open === pressed) return { close: open, open: null };
  return { close: open ?? null, open: pressed };
}

/**
 * Is a panel (Tab Stats, Rest) still open? The app does not say when a popup closes (Esc, a click elsewhere), and `herdr-app
 * status` is a Windows program in WSL mode, out of reach of `exec`; so each panel publishes that it is open (shared
 * `chibi.open.<mod>` = {id, at}) when it starts and withdraws it when it closes. A panel just asked for gets PANEL_GRACE to
 * load. After that it is open when its mark was made since we asked for it (a mark from an earlier run is older) and was
 * refreshed within PANEL_STALE (an open panel does so every PANEL_BEAT; one that crashed does not, and its button goes out).
 */
export const PANEL_GRACE = 2000;
export const PANEL_BEAT = 10_000; // how often an open panel refreshes its mark
export const PANEL_STALE = 25_000; // a mark older than this belongs to a panel that crashed
export const panelMark = mod => `chibi.open.${mod}`;
export function panelStillOpen({ mark, openedAt, now }) {
  if (now - openedAt < PANEL_GRACE) return true;
  return mark != null && typeof mark === "object" && Number.isFinite(mark.at) && mark.at >= openedAt && now - mark.at <= PANEL_STALE;
}

/** The little square before a tab name: pink needs you, teal working, mint done, else hollow. */
export function tabMark(status) {
  if (status === "blocked") return { tone: "pk", hollow: false };
  if (status === "working") return { tone: "ok", hollow: false };
  if (status === "done") return { tone: "mt", hollow: false };
  return { tone: "mu", hollow: true };
}
