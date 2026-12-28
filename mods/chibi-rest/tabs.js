// Records of tabs: when each was first seen and which agent sessions have been in it.
// Pure, so it can be tested; the host feeds it scans of the window.

export const CLEAN_AFTER = 30 * 24 * 3600 * 1000; // a closed tab's record goes after 30 days
export const MAX_SESSIONS = 200;
export const MAX_TERMINALS = 200;

const num = v => typeof v === "number" && Number.isFinite(v);
const termOk = t => t && num(t.created) && num(t.seen);

/** At most `max` terminals, the most recently seen kept; the same object when it is already small enough. */
function capTerminals(terms, max = MAX_TERMINALS) {
  const keys = Object.keys(terms);
  if (keys.length <= max) return terms;
  const keep = keys.sort((a, b) => terms[b].seen - terms[a].seen || (a < b ? -1 : 1)).slice(0, max);
  return Object.fromEntries(keep.sort().map(k => [k, terms[k]]));
}

const valid = r => r && typeof r === "object" && typeof r.id === "string" && Number.isFinite(r.firstSeen);

/**
 * records: {tabId: record}. scan: {first, tabs: [{id, space, name}], agents: [{tab, address, name, sessions}],
 * terminals: [{tab, address, created}]} (the local terminals of the panes now, with their created time in ms).
 * A record keeps the terminals of its panes, like its session ids, so runs of a pane that closed still count in Tab
 * Stats. A terminal lives in one record: when it shows up in another tab it leaves the old one.
 * `first` is true for the first look after the mod started: tabs not yet recorded may be older than that.
 * An agent's `sessions` is null when nobody has looked yet, [] when the look found no session id
 * (the tab record then names it), or [{id, kind}].
 * Returns {records, changed}. Nothing is copied unless something changes: with no change the very same
 * `records` object comes back, and the input is never modified.
 */
export function updateTabs(records, scan, now) {
  const input = records ?? {};
  let out = input;
  const copied = new Set();
  const writable = () => { if (out === input) out = { ...input }; return out; };
  const edit = id => {
    writable();
    if (!copied.has(id)) { out[id] = { ...out[id], sessions: { ...(out[id].sessions ?? {}) }, terminals: { ...(out[id].terminals ?? {}) } }; copied.add(id); }
    return out[id];
  };
  for (const [id, r] of Object.entries(input)) if (!valid(r)) delete writable()[id];
  const live = new Set();
  for (const t of scan.tabs ?? []) {
    live.add(t.id);
    const r = out[t.id];
    if (!r) {
      writable()[t.id] = { id: t.id, space: t.space, name: t.name, firstSeen: now, preexisting: Boolean(scan.first), sessions: {}, terminals: {}, unresolved: [], pending: 0, pendingNames: [], closedAt: null };
      copied.add(t.id);
    } else if (r.name !== t.name || r.space !== t.space || r.closedAt !== null) {
      Object.assign(edit(t.id), { name: t.name, space: t.space, closedAt: null });
    }
  }
  for (const [id, r] of Object.entries(out)) {
    if (live.has(id)) continue;
    if (r.closedAt === null || r.closedAt === undefined) edit(id).closedAt = now;
    else if (now - r.closedAt > CLEAN_AFTER) { delete writable()[id]; copied.delete(id); }
  }
  for (const t of scan.terminals ?? []) {
    if (typeof t?.address !== "string" || !num(t.created) || !out[t.tab] || !live.has(t.tab)) continue;
    for (const [id, r] of Object.entries(out)) {
      if (id !== t.tab && r.terminals?.[t.address]) delete edit(id).terminals[t.address];
    }
    const have = out[t.tab].terminals?.[t.address];
    if (!have || have.created !== t.created) {
      const mine = edit(t.tab);
      mine.terminals[t.address] = { created: t.created, seen: now };
      mine.terminals = capTerminals(mine.terminals);
    }
  }
  const unresolved = {};
  const pending = {}; // names of agents nobody has looked at yet: their work is not known to be zero
  for (const a of scan.agents ?? []) {
    const r = out[a.tab];
    if (r && a.sessions === null) (pending[a.tab] ??= []).push(a.name);
    if (!r || !Array.isArray(a.sessions)) continue;
    if (a.sessions.length === 0) (unresolved[a.tab] ??= []).push(a.name);
    for (const s of a.sessions) {
      if (!r.sessions?.[s.id] && Object.keys(r.sessions ?? {}).length < MAX_SESSIONS) edit(a.tab).sessions[s.id] = { kind: s.kind, seen: now };
    }
  }
  for (const id of live) {
    const r = out[id];
    if (!r) continue;
    const list = unresolved[id] ?? [];
    if (JSON.stringify(r.unresolved ?? []) !== JSON.stringify(list)) edit(id).unresolved = list;
    const names = pending[id] ?? [];
    if ((r.pending ?? 0) !== names.length || JSON.stringify(r.pendingNames ?? []) !== JSON.stringify(names)) Object.assign(edit(id), { pending: names.length, pendingNames: names });
  }
  return { records: out, changed: out !== input };
}

/**
 * Joins the records another window wrote into ours: every tab, every session id (the earliest sighting),
 * the earlier first sighting decides when a tab began, open in either window means open. Our name and
 * unresolved list win (they describe our live agents).
 */
export function mergeTabs(local, remote, now = null) {
  if (!remote || remote === local) return local;
  const out = { ...(local ?? {}) };
  for (const [id, r] of Object.entries(remote)) {
    if (!valid(r)) continue;
    const l = out[id];
    if (!l || !valid(l)) { out[id] = r; continue; }
    const base = r.firstSeen < l.firstSeen ? r : l;
    const terminals = { ...(r.terminals ?? {}) };
    for (const [a, v] of Object.entries(l.terminals ?? {})) if (!terminals[a] || (termOk(v) && v.seen >= terminals[a].seen)) terminals[a] = v;
    const sessions = { ...(r.sessions ?? {}) };
    for (const [sid, v] of Object.entries(l.sessions ?? {})) sessions[sid] = sessions[sid] && sessions[sid].seen < v.seen ? sessions[sid] : v;
    out[id] = {
      ...l, firstSeen: base.firstSeen, preexisting: base.preexisting, sessions, terminals,
      closedAt: l.closedAt === null || r.closedAt === null ? null : Math.max(l.closedAt, r.closedAt),
    };
  }
  for (const [id, r] of Object.entries(out)) {
    if (!valid(r)) { delete out[id]; continue; }
    // The 30 day rule holds after a merge too: a record cleaned up here must not come back from another window.
    if (now !== null && r.closedAt !== null && r.closedAt !== undefined && now - r.closedAt > CLEAN_AFTER) { delete out[id]; continue; }
    const ids = Object.keys(r.sessions ?? {});
    if (ids.length > MAX_SESSIONS) {
      const newest = ids.sort((a, b) => r.sessions[b].seen - r.sessions[a].seen).slice(0, MAX_SESSIONS);
      out[id] = { ...r, sessions: Object.fromEntries(newest.sort().map(k => [k, r.sessions[k]])) };
    }
  }
  // A terminal belongs to one tab: the one it was seen in last. Then the cap.
  const owner = new Map();
  for (const [id, r] of Object.entries(out)) {
    for (const [a, v] of Object.entries(r.terminals ?? {})) {
      const o = owner.get(a);
      if (!termOk(v)) continue;
      if (!o || v.seen > o.seen || (v.seen === o.seen && id < o.id)) owner.set(a, { id, seen: v.seen });
    }
  }
  for (const [id, r] of Object.entries(out)) {
    if (!r.terminals) continue;
    const mine = Object.fromEntries(Object.entries(r.terminals).filter(([a, v]) => termOk(v) && owner.get(a)?.id === id));
    out[id] = { ...r, terminals: capTerminals(mine) };
  }
  return out;
}

/**
 * The time a tab's numbers count from. A tab made while the mod ran: when it was first seen.
 * An older tab: the first message of its known sessions, else when it was first seen.
 */
export function tabSince(record, firstMessageIso) {
  if (!record.preexisting) return record.firstSeen;
  const t = Date.parse(firstMessageIso ?? "");
  return Number.isNaN(t) ? record.firstSeen : t;
}

/**
 * {terminal address: [session ids]} for the local agents whose session was found, in address order so an unchanged
 * map reads the same. The sidebar's Workers list uses it for jobs that name a session but no terminal (old lines).
 * An agent nobody has looked at (null) or with no session found ([]) is left out.
 */
export function paneSessions(agents) {
  const out = {};
  for (const a of Array.isArray(agents) ? agents : []) {
    if (typeof a?.address !== "string" || a.address.includes("/") || !Array.isArray(a.sessions)) continue;
    const ids = a.sessions.map(s => s?.id).filter(id => typeof id === "string");
    if (ids.length) out[a.address] = ids;
  }
  return Object.fromEntries(Object.entries(out).sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
}

/** The local terminals of the panes now, for `updateTabs`: [{tab, address, created}]. Without a created time a terminal is left out. */
export function liveTerminals(panes, terminals) {
  const created = new Map();
  for (const t of Array.isArray(terminals) ? terminals : []) if (typeof t?.address === "string" && num(t.created_ms)) created.set(t.address, t.created_ms);
  return (Array.isArray(panes) ? panes : [])
    .filter(p => typeof p?.terminal === "string" && !p.terminal.includes("/") && created.has(p.terminal))
    .map(p => ({ tab: p.tab, address: p.terminal, created: created.get(p.terminal) }));
}
