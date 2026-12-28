// Which agent is in use, which character it has, and which agent waits. Pure.
// Lives in chibi-rest because a mod cannot import another mod's files: the host passes the results
// to the reminder windows as props.

const DEFAULT_WHO = "claude";

/** The character of an agent: its harness, as the sidebar's cast does. */
export function characterFor(agent) {
  const h = String(agent?.app || agent?.program?.key || "").toLowerCase();
  if (h.includes("claude")) return "claude";
  if (h.includes("codex")) return "gpt";
  if (h === "agy" || h === "antigravity") return "gemini";
  if (h === "opencode") return "opencode";
  return DEFAULT_WHO;
}

/** The agent in use: the one the keyboard is on, else the one that changed state last. */
export function pickAgent(agents, focus) {
  const list = Array.isArray(agents) ? agents : [];
  const named = focus?.agent && list.find(a => a.address === focus.agent);
  if (named) return named;
  const focused = list.find(a => a.focused);
  if (focused) return focused;
  return [...list].sort((a, b) => (b.seq ?? 0) - (a.seq ?? 0))[0] ?? null;
}

/** A line naming an agent that waits for the person, if there is one. */
export function waitingLine(agents) {
  const a = (Array.isArray(agents) ? agents : []).find(x => x.status === "blocked");
  if (!a) return null;
  return `${a.program?.name || "An agent"} is waiting, and it can wait.`;
}
