// What counts as activity, from two looks at the window. Pure, so it can be tested.
// Only focus and agent status are looked at: never what is typed, never terminal text.

const text = v => (typeof v === "string" ? v : "");

/** The parts of `focused()` and `agents()` that matter, as plain strings. */
export function snapshotOf(focused, agents) {
  const f = focused ? [focused.space, focused.tab, focused.pane, focused.terminal].map(text).join("|") : "";
  const status = {};
  for (const a of Array.isArray(agents) ? agents : []) if (a?.address) status[a.address] = text(a.status);
  return { focus: f, status };
}

const WAITING = new Set(["idle", "done", "blocked"]);

/**
 * True when the person did something between two looks, while the window was in use:
 * a pane, tab or space focus change, or an agent going from idle, done or blocked to working
 * (the nearest signal to sending a new prompt). Agents that work while you are away never count:
 * the host keeps looking while away, so a change then is seen, and is not news when you return.
 */
export function activityBetween(prev, cur, windowActive) {
  if (!prev || !cur || !windowActive) return false;
  if (cur.focus !== "" && cur.focus !== prev.focus) return true;
  for (const [address, now] of Object.entries(cur.status)) {
    if (now !== "working") continue;
    const was = prev.status[address];
    if (was === undefined || WAITING.has(was)) return true;
  }
  return false;
}
