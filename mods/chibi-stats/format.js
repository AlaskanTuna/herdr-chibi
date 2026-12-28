// Words and numbers for the Tab Stats panel. Pure, so it can be tested with `bun test`.
// A missing value is "Not Reported", never zero.

export const NOT_REPORTED = "Not Reported";
const isNum = v => typeof v === "number" && Number.isFinite(v);

/** 212000 -> "212k", 1200000 -> "1.2M", 950 -> "950". */
export function shortCount(n) {
  if (!isNum(n)) return NOT_REPORTED;
  const dec = (v, unit) => `${v.toFixed(1).replace(/\.0$/, "")}${unit}`;
  if (n < 1000) return String(Math.round(n));
  if (n < 10_000) return dec(n / 1000, "k");
  if (n < 999_500) return `${Math.round(n / 1000)}k`;
  if (n < 1e9) return dec(n / 1e6, "M");
  return dec(n / 1e9, "B");
}

/** Seconds -> "9s", "20m", "2h 41m". */
export function durationText(seconds) {
  if (!isNum(seconds)) return NOT_REPORTED;
  const s = Math.round(Math.max(0, seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return m % 60 ? `${h}h ${m % 60}m` : `${h}h`;
}

function money(v) {
  if (v === 0 || v >= 0.01) return `$${v.toFixed(2).replace(/\B(?=(\d{3})+\.)/g, ",")}`; // no toLocaleString: the app's engine has no Intl
  if (v < 0.0001) return "<$0.0001";
  return `$${Number(v.toPrecision(2))}`;
}

/** One row's cost: Plan (a subscription), an amount, or Not Reported. */
export function costCell(cost) {
  if (cost === "Plan") return { text: "Plan", tone: "plan" };
  if (isNum(cost) && cost >= 0) return { text: money(cost), tone: "paid" };
  return { text: NOT_REPORTED, tone: "missing" };
}

/** The Paid total. With some costs missing it is a lower bound: "$3.33+". */
export function paidText(usd, partial) {
  if (!isNum(usd)) return { text: NOT_REPORTED, note: null };
  return { text: `${money(usd)}${partial ? "+" : ""}`, note: partial ? "Some Costs Not Reported" : null };
}

const WORD = { glm: "GLM", gpt: "GPT", deepseek: "DeepSeek", minimax: "MiniMax", agy: "AGY", opencode: "OpenCode" };
const PREFIX = { gpt: "Codex", gemini: "AGY" }; // the harness behind these models

/** "muse-ember-1.1" -> "Muse Ember 1.1", "gpt-6-luna" -> "Codex GPT-6 Luna". A name with a space is already friendly. */
export function friendlyName(raw, who) {
  if (typeof raw !== "string" || !raw.trim()) return "Unknown";
  if (/\s/.test(raw.trim())) return raw.trim();
  const base = raw.trim().split("/").pop();
  let tokens = base.split(/[-_]+/).filter(t => t && !/^\d{8}$/.test(t));
  const merged = [];
  for (const t of tokens) {
    const last = merged.at(-1);
    if (/^\d{1,2}$/.test(t) && last !== undefined && /^\d{1,2}$/.test(last)) merged[merged.length - 1] = `${last}.${t}`;
    else merged.push(t);
  }
  tokens = merged.map(t => WORD[t.toLowerCase()] ?? (/^v\d/i.test(t) ? t.toUpperCase() : t[0].toUpperCase() + t.slice(1)));
  const out = [];
  for (const t of tokens) {
    if (/^\d/.test(t) && out.at(-1) === "GPT") out[out.length - 1] = `GPT-${t}`;
    else out.push(t);
  }
  const name = out.join(" ");
  const prefix = PREFIX[who];
  return prefix && !name.startsWith(prefix) ? `${prefix} ${name}` : name;
}

/** "This Chat" for the chat itself, else "7 Runs" or "4 Runs, 2 Failed". */
export function runsText({ runs, failed }) {
  if (!isNum(runs)) return "This Chat";
  return `${runs} Run${runs === 1 ? "" : "s"}${failed > 0 ? `, ${failed} Failed` : ""}`;
}

/**
 * The four figures above the table. `tone` picks the colour. `unresolved` is how many agents of the tab have no session
 * found: with none counted, "0 runs" would be a claim, so it reads Not Reported. `pending` is how many agents nobody has
 * looked at yet: until the first look has finished it reads Loading.
 */
export function figuresOf(data, { unresolved = 0, pending = 0 } = {}) {
  const paid = paidText(data?.paid_usd, data?.paid_partial);
  const fig = (value, label, tone, note = null) => ({ value, label, tone: value === NOT_REPORTED || value === "Loading" ? "missing" : tone, note });
  return [
    fig(isNum(data?.runs) && data.runs === 0 && pending > 0 ? "Loading"
      : isNum(data?.runs) && !(data.runs === 0 && unresolved > 0) ? String(data.runs) : NOT_REPORTED, "Worker Runs", "plain"),
    fig(shortCount(data?.new_tokens), "New Tokens", "plain"),
    fig(isNum(data?.cache_pct) ? `${data.cache_pct}%` : NOT_REPORTED, "Read From Cache", "cache"),
    fig(paid.text, "Paid", "paid", paid.note),
  ];
}

/** The four figures while the first answer has not come: they say so, they do not show zeros or Not Reported. */
export const figuresLoading = () => ["Worker Runs", "New Tokens", "Read From Cache", "Paid"].map(label => ({ value: "Loading", label, tone: "missing", note: null }));

/** The table rows, in the collector's order. */
export function rowModels(data) {
  return (Array.isArray(data?.rows) ? data.rows : []).map(r => ({
    who: r.who ?? null,
    name: friendlyName(r.name, r.who),
    sub: runsText(r),
    time: durationText(r.seconds),
    newTokens: shortCount(r.new_tokens),
    cached: shortCount(r.cached),
    tokensMissing: !isNum(r.new_tokens) && !isNum(r.cached),
    cost: costCell(r.cost),
  }));
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const clock = d => `${d.getHours() % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")} ${d.getHours() < 12 ? "AM" : "PM"}`;

/** "12:25 AM" today, "Yesterday 11:05 PM", "Dec 14, 3:05 PM", "Nov 3, 2025, 9:00 AM". */
export function sinceText(ms, now) {
  const d = new Date(ms);
  const n = new Date(now);
  const day = x => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(n) - day(d)) / 86_400_000);
  if (diff === 0) return clock(d);
  if (diff === 1) return `Yesterday ${clock(d)}`;
  const date = `${MONTHS[d.getMonth()]} ${d.getDate()}${d.getFullYear() === n.getFullYear() ? "" : `, ${d.getFullYear()}`}`;
  return `${date}, ${clock(d)}`;
}

/** The line under the heading: "Herdr Design, Since 12:25 AM". An unnamed tab is called by its place. */
export function titleOf(tabName, sinceMs, now) {
  const name = typeof tabName === "string" ? tabName.trim() : "";
  const since = `Since ${sinceText(sinceMs, now)}`;
  if (!name) return since;
  return `${/^\d+$/.test(name) ? `Tab ${name}` : name}, ${since}`;
}

/** Why some work is not counted: agents whose session id could not be found. */
export function noteFor(names) {
  if (!Array.isArray(names) || names.length === 0) return null;
  const counts = new Map();
  for (const n of names) counts.set(n, (counts.get(n) ?? 0) + 1);
  const parts = [...counts].map(([n, c]) => (c > 1 ? `${n} (${c})` : n));
  const list = parts.length < 2 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
  return names.length === 1
    ? `Could not find the session of ${list}, so its work is not counted.`
    : `Could not find the sessions of ${list}, so their work is not counted.`;
}

export const PENDING_STALE = 30_000;

/**
 * What the Stats panel believes about agents nobody had looked at when the record was written. A host that stopped leaves
 * `pending` above 0 for good, so a record not written for 30 seconds is stale: those agents count as unresolved (Not Reported).
 */
export function readPending(rec, updated, now) {
  const pending = rec?.pending ?? 0;
  const unresolved = rec?.unresolved ?? [];
  if (pending > 0 && !(Number.isFinite(updated) && now - updated <= PENDING_STALE)) return { pending: 0, unresolved: [...unresolved, ...(rec.pendingNames ?? [])] };
  return { pending, unresolved };
}

/**
 * `ADDRESS:CREATED_MS,...` for the collector's `--terminals`: the local terminals of the tab's panes now, plus the ones its
 * record kept (a pane that closed still has runs), except any that is live in another tab (a pane that moved counts in
 * the tab it is in, never in two). A run counts for the tab when it started in one of these, and not before the terminal
 * was made: ids can come back. A terminal whose start time is not known is left out, since it could not be matched safely.
 * `record`: the tab's record in chibi-rest, with `terminals: {address: {created, seen}}` (older records have none).
 */
export function tabTerminals(tab, panes, terminals, record) {
  const created = new Map();
  for (const t of Array.isArray(terminals) ? terminals : []) if (typeof t?.address === "string" && Number.isFinite(t.created_ms)) created.set(t.address, t.created_ms);
  const local = a => typeof a === "string" && a !== "" && !a.includes("/");
  const liveIn = new Map(); // address -> tab, for every local pane
  for (const p of Array.isArray(panes) ? panes : []) if (local(p?.terminal)) liveIn.set(p.terminal, p.tab);
  const out = new Map();
  for (const [a, v] of Object.entries(record?.terminals && typeof record.terminals === "object" ? record.terminals : {})) {
    if (local(a) && Number.isFinite(v?.created) && (!liveIn.has(a) || liveIn.get(a) === tab)) out.set(a, v.created);
  }
  for (const [a, at] of liveIn) if (at === tab && created.has(a)) out.set(a, created.get(a)); // what the app says now wins
  return [...out].map(([a, c]) => `${a}:${c}`).join(",");
}

/**
 * The session ids that point at one pane only. An id that two local terminals hold says nothing about where a run started,
 * so the list never uses it, and Tab Stats must not either (a test keeps this equal to the sidebar's `ambiguousSessions`).
 * `map`: {terminal: [session ids]} from chibi-rest (`chibi.paneSessions`).
 */
export function unambiguousSessions(ids, map) {
  const holders = new Map();
  for (const [t, list] of Object.entries(map && typeof map === "object" ? map : {})) {
    if (!t || t.includes("/")) continue;
    for (const id of Array.isArray(list) ? list : []) (holders.get(id) ?? holders.set(id, new Set()).get(id)).add(t);
  }
  return (Array.isArray(ids) ? ids : []).filter(id => (holders.get(id)?.size ?? 0) < 2);
}
