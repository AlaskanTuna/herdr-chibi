// The rest timer: pure functions over a plain state, so every rule can be tested with `bun test`.
// Nothing here reads a clock or the app: callers pass `now` (ms since the epoch, local time rules).
//
// A stretch is a run of activity in which no gap reaches 5 minutes. Activity is what the host
// reports: a pane, tab or space focus change, or an agent starting a turn, while the window is
// in use. Typing is never read. A gap of 5 minutes or more is a break; so is a sleeping machine.

export const MINUTE = 60_000;
export const HOUR = 60 * MINUTE;
export const ACTIVE_LIMIT = 50 * MINUTE; // a stretch this long asks for a break
export const BREAK_GAP = 5 * MINUTE; // no activity for this long is a break
export const SNOOZE = 15 * MINUTE;
export const QUIET = 5_000; // nothing appears until this long after the last activity
export const BREAK_LEN = 5 * MINUTE;
export const PROMPT_LIFE = 60_000; // an unanswered reminder closes itself
export const DAY_START_HOUR = 5; // a day runs from 5 AM, so a late night belongs to the day before
export const WIND_DOWN_HOUR = 1; // from 1 AM until the day starts
const CLOCK_SLACK = 60_000; // a clock that steps back less than this (time sync) is ignored
const KEEP = 3 * 24 * HOUR; // how long finished stretches are kept
const MAX_ITEMS = 400;

const isTime = v => typeof v === "number" && Number.isFinite(v);

export function newState() {
  return {
    v: 1,
    stretchStart: null, // start of the stretch in progress
    lastActivity: null, // its last activity
    segments: [], // finished stretches {start, end}
    breaks: [], // breaks taken with Start 5 Min Break {start, end}
    onBreak: null, // {start} while one is in progress
    snoozeUntil: null,
    windDown: null, // the night (dayKey) the wind down was last shown
    switches: { reminder: true, windDown: true },
    switchesAt: { reminder: 0, windDown: 0 }, // when each switch was last set, so the newest setting wins between windows
  };
}

/** A saved value back into a state; anything odd is dropped, never trusted. */
export function normalize(raw) {
  const s = newState();
  if (!raw || typeof raw !== "object" || raw.v !== 1) return s;
  const spans = v => (Array.isArray(v) ? v : []).filter(g => g && isTime(g.start) && isTime(g.end) && g.end >= g.start)
    .map(g => ({ start: g.start, end: g.end })).slice(-MAX_ITEMS);
  s.segments = spans(raw.segments);
  s.breaks = spans(raw.breaks);
  if (isTime(raw.stretchStart) && isTime(raw.lastActivity) && raw.lastActivity >= raw.stretchStart) {
    s.stretchStart = raw.stretchStart;
    s.lastActivity = raw.lastActivity;
  }
  if (raw.onBreak && isTime(raw.onBreak.start)) s.onBreak = { start: raw.onBreak.start };
  if (isTime(raw.snoozeUntil)) s.snoozeUntil = raw.snoozeUntil;
  if (typeof raw.windDown === "string") s.windDown = raw.windDown;
  for (const k of ["reminder", "windDown"]) {
    if (typeof raw.switches?.[k] === "boolean") s.switches[k] = raw.switches[k];
    if (isTime(raw.switchesAt?.[k])) s.switchesAt[k] = raw.switchesAt[k];
  }
  return s;
}

// ------------------------------------------------------------------ days

const local = ms => new Date(ms);

/** 5 AM local of the day `ms` belongs to (4:59 AM still belongs to the day before). */
export function dayStart(ms) {
  const d = local(ms);
  const back = d.getHours() < DAY_START_HOUR ? 1 : 0;
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() - back, DAY_START_HOUR, 0, 0, 0).getTime();
}

/** "2026-12-16": the day `ms` belongs to. The night after midnight keeps the date of the evening. */
export function dayKey(ms) {
  const d = local(dayStart(ms));
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** After 1 AM and before the day starts at 5 AM. */
export function inWindDownHours(ms) {
  const h = local(ms).getHours();
  return h >= WIND_DOWN_HOUR && h < DAY_START_HOUR;
}

// ------------------------------------------------------------------ changes

const prune = (list, now) => list.filter(g => g.end >= now - KEEP).slice(-MAX_ITEMS);

function closeStretch(s, upTo) {
  const segments = s.stretchStart !== null && s.lastActivity !== null && s.stretchStart <= upTo
    ? [...s.segments, { start: s.stretchStart, end: Math.min(s.lastActivity, upTo) }] : s.segments;
  return { ...s, segments, stretchStart: null, lastActivity: null };
}

/** The person did something (the host decides what counts). Returns the new state. */
export function recordActivity(state, now) {
  if (!isTime(now) || state.onBreak) return state;
  if (state.lastActivity === null) return { ...state, stretchStart: now, lastActivity: now };
  const gap = now - state.lastActivity;
  if (gap >= 0 && gap < BREAK_GAP) return { ...state, lastActivity: now };
  if (gap < 0 && gap >= -CLOCK_SLACK) return state; // a small step back: keep the stretch as it is
  // A break, a sleep, or a clock set back: the stretch ends and a new one starts now.
  // For a clock set back the old stretch is cut at the new time, so no time is negative.
  const closed = closeStretch(state, gap < 0 ? now : state.lastActivity);
  return { ...closed, segments: prune(closed.segments, now), stretchStart: now, lastActivity: now, snoozeUntil: null };
}

/** Start 5 Min Break: the stretch ends here. */
export function startBreak(state, now) {
  if (state.onBreak) return state;
  const closed = closeStretch(state, now);
  return { ...closed, onBreak: { start: now }, snoozeUntil: null };
}

/** The break ended (5:00 passed, or Back To Work). A break is recorded however long it lasted. */
export function endBreak(state, now) {
  if (!state.onBreak) return state;
  const start = state.onBreak.start;
  const breaks = prune([...state.breaks, { start, end: Math.max(start, now) }], now);
  return { ...state, onBreak: null, breaks };
}

export const snooze = (state, now) => ({ ...state, snoozeUntil: now + SNOOZE });
export const markWindDownShown = (state, now) => ({ ...state, windDown: dayKey(now) });
export const setSwitch = (state, name, on, now = 0) =>
  (name in state.switches
    ? { ...state, switches: { ...state.switches, [name]: Boolean(on) }, switchesAt: { ...state.switchesAt, [name]: now } }
    : state);

/**
 * A break saved as in progress belongs to a window that may be gone (restart, hot reload, layout switch):
 * it ends at its own 5 minutes, or now if that is sooner.
 */
export function settleBreak(state, now) {
  if (!state.onBreak) return state;
  return endBreak(state, Math.min(now, state.onBreak.start + BREAK_LEN));
}

/** A reminder window went away without an answer (closed from outside): undo what it held so later prompts can open. */
export function closedOutside(state, view, now) {
  if (view === "break") return settleBreak(state, now);
  if (view === "stretch") return snooze(state, now);
  return state;
}

// ------------------------------------------------------------------ two windows, one state

const spanKey = g => `${g.start}:${g.end}`;
/** Of breaks with the same start (one assumed while it ran, one real) the shortest is the real one. */
const shortestByStart = list => [...list.reduce((m, g) => (m.has(g.start) && m.get(g.start).end <= g.end ? m : m.set(g.start, g)), new Map()).values()];
const uniqueSpans = list => [...new Map(list.map(g => [spanKey(g), g])).values()].sort((a, b) => a.start - b.start);

/**
 * An open stretch (another window's, or an older copy of ours) against the breaks we know of. A break that starts at or
 * after the stretch's last activity ended it: it is a finished stretch now, and a stale copy cannot open it again. A break
 * that starts inside it means the work went on in this window while the break was taken in another: the part before the
 * break is finished, the work from the break on is a new stretch (nothing is lost, and it does not count the old minutes).
 */
function cutOpen(o, cuts) {
  const closed = [];
  let open = o;
  for (const k of cuts) {
    if (k.start <= open.start) continue;
    if (k.start >= open.end) { closed.push(open); open = null; break; }
    closed.push({ start: open.start, end: k.start });
    open = { start: k.start, end: open.end };
  }
  return { closed, open };
}

/**
 * Joins the state of another window (or an older save) into this one, so neither overwrites the other.
 * Stretches are united: activity in the other window within 5 minutes of ours is the same stretch, not a break
 * (unless a break was taken in between). The later activity, snooze and night win, breaks are united, each
 * switch keeps its newest setting. A break in progress is this window's own. `local` wins ties.
 */
export function mergeStates(local, remote) {
  if (!remote) return local;
  const spans = [...local.segments, ...remote.segments].map(g => ({ start: g.start, end: g.end, open: false }));
  const opens = [local, remote].filter(x => x.stretchStart !== null && x.lastActivity !== null)
    .map(x => ({ start: x.stretchStart, end: x.lastActivity, open: true }));
  // A break the other window is taking right now is remembered as a break of 5 minutes (the most it can be); the real end,
  // when it comes, replaces it. Without this a third window's stale copy would join the stretches across that break again.
  const runningRemote = remote.onBreak ? [{ start: remote.onBreak.start, end: remote.onBreak.start + BREAK_LEN }] : [];
  const breaks = shortestByStart(uniqueSpans([...local.breaks, ...remote.breaks, ...runningRemote]));
  // A break in progress in either window counts as a break for the cutting of stretches.
  const running = [local.onBreak, remote.onBreak].filter(Boolean).map(b => ({ start: b.start, end: b.start + BREAK_LEN }));
  const cuts = [...breaks, ...running].sort((a, b) => a.start - b.start);
  const cut = opens.map(o => cutOpen(o, cuts));
  const closedPieces = cut.flatMap(c => c.closed);
  const stillOpen = cut.flatMap(c => (c.open ? [{ ...c.open, open: true }] : []));
  spans.push(...(local.onBreak ? [] : closedPieces.map(g => ({ ...g, open: false }))));
  const rest = local.onBreak ? [] : stillOpen; // during our own break the other window's activity is not ours to continue
  const heldBack = local.onBreak ? [...closedPieces, ...stillOpen] : [];
  const apart = (a, b) => [...breaks, ...running].some(k => k.start >= a.end && k.start <= b.start);
  const joined = [];
  for (const g of [...spans, ...rest].sort((a, b) => a.start - b.start || a.end - b.end)) {
    const last = joined.at(-1);
    if (last && g.start - last.end < BREAK_GAP && !apart(last, g)) last.end = Math.max(last.end, g.end);
    else joined.push({ start: g.start, end: g.end });
  }
  // The stretch in progress is the last united span, when it ends where an open stretch ends.
  const tail = joined.at(-1);
  const open = tail && rest.some(o => o.end === tail.end) ? joined.pop() : null;
  const segments = uniqueSpans([...joined.map(g => ({ start: g.start, end: g.end })), ...heldBack.map(g => ({ start: g.start, end: g.end }))]);
  const switches = { ...local.switches };
  const switchesAt = { ...local.switchesAt };
  for (const k of Object.keys(switches)) {
    if ((remote.switchesAt?.[k] ?? 0) > (local.switchesAt?.[k] ?? 0)) { switches[k] = remote.switches[k]; switchesAt[k] = remote.switchesAt[k]; }
  }
  const nights = [local.windDown, remote.windDown].filter(Boolean).sort();
  return {
    ...local,
    stretchStart: open ? open.start : null,
    lastActivity: open ? open.end : null,
    segments: segments.filter(g => g.end >= (open?.end ?? Math.max(0, ...segments.map(x => x.end))) - KEEP).slice(-MAX_ITEMS),
    breaks: breaks.slice(-MAX_ITEMS),
    snoozeUntil: Math.max(local.snoozeUntil ?? 0, remote.snoozeUntil ?? 0) || null,
    windDown: nights.at(-1) ?? null,
    switches,
    switchesAt,
  };
}

// ------------------------------------------------------------------ asking

/** A stretch is live while the last activity is less than 5 minutes ago. */
const isLive = (state, now) => state.lastActivity !== null && now - state.lastActivity < BREAK_GAP;

/**
 * What to show now: "none", "break" or "windDown". Nothing shows while on a break, with no live stretch
 * (the person is away: agents working alone do not count), or until 5 seconds after the last activity.
 */
export function nextPrompt(state, now) {
  if (state.onBreak || state.lastActivity === null || state.stretchStart === null) return "none";
  const since = now - state.lastActivity;
  if (since < QUIET || !isLive(state, now)) return "none";
  if (state.switches.windDown && inWindDownHours(now) && state.windDown !== dayKey(now)) return "windDown";
  if (state.switches.reminder && state.lastActivity - state.stretchStart >= ACTIVE_LIMIT
    && (state.snoozeUntil === null || now >= state.snoozeUntil)) return "break";
  return "none";
}

/** Active minutes of the stretch in progress, for the reminder's text. */
export const stretchMinutes = state =>
  (state.stretchStart !== null && state.lastActivity !== null ? Math.max(0, Math.floor((state.lastActivity - state.stretchStart) / MINUTE)) : 0);

/** An unanswered reminder closes itself after 60 seconds (or at once if the clock was set back). */
export const promptExpired = (openedAt, now) => now - openedAt >= PROMPT_LIFE || now - openedAt < -5_000;

/** The break's countdown from 5:00, held inside 0:00 to 5:00 whatever the clock does. */
export function breakClock(start, now) {
  const elapsed = Math.min(BREAK_LEN, Math.max(0, now - start));
  const remaining = Math.ceil((BREAK_LEN - elapsed) / 1000);
  return { remaining, text: `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}`, done: remaining === 0 };
}

// ------------------------------------------------------------------ day summary

/** Finished stretches plus the one in progress, as {start, end}. */
function allStretches(state) {
  const open = state.stretchStart !== null && state.lastActivity !== null ? [{ start: state.stretchStart, end: state.lastActivity }] : [];
  return [...state.segments, ...open].sort((a, b) => a.start - b.start);
}

function clipped(state, now) {
  const ds = dayStart(now);
  return allStretches(state).map(g => ({ start: Math.max(g.start, ds), end: Math.min(g.end, now) })).filter(g => g.end >= g.start);
}

/** How many separate breaks started today: gaps of 5 minutes or more, and breaks taken; overlaps count once. */
function breaksToday(state, now) {
  const ds = dayStart(now);
  const spans = [];
  const stretches = allStretches(state);
  for (let i = 1; i < stretches.length; i++) {
    const gap = { start: stretches[i - 1].end, end: stretches[i].start };
    if (gap.end - gap.start >= BREAK_GAP && gap.start >= ds && gap.start <= now) spans.push(gap);
  }
  if (state.lastActivity !== null && !isLive(state, now) && state.lastActivity >= ds) spans.push({ start: state.lastActivity, end: now });
  for (const b of state.breaks) if (b.start >= ds && b.start <= now) spans.push(b);
  if (state.onBreak && state.onBreak.start >= ds) spans.push({ start: state.onBreak.start, end: now });
  spans.sort((a, b) => a.start - b.start);
  let count = 0;
  let end = -Infinity;
  for (const g of spans) {
    if (g.start > end) count++;
    end = Math.max(end, g.end);
  }
  return count;
}

/** What the Rest panel shows. Anything with no data behind it is null, never zero. */
export function daySummary(state, now) {
  const today = clipped(state, now);
  const tracked = today.length > 0;
  const live = isLive(state, now) && state.stretchStart !== null;
  const everBroke = state.segments.length > 0 || state.breaks.length > 0;
  return {
    tracked,
    sinceBreakMs: live ? Math.max(0, now - state.stretchStart) : null,
    sinceLabel: everBroke ? "Since Your Last Break" : "Since Tracking Began",
    breaksToday: tracked || state.onBreak ? breaksToday(state, now) : null,
    longestMs: tracked ? Math.max(...today.map(g => g.end - g.start)) : null,
  };
}

const clock = ms => {
  const d = local(ms);
  const h = d.getHours() % 12 || 12;
  return `${h}${d.getMinutes() ? `:${String(d.getMinutes()).padStart(2, "0")}` : ""} ${d.getHours() < 12 ? "AM" : "PM"}`;
};
export const clockLabel = clock;

/** Today's bar: work segments as shares of an axis that ends now and spans a multiple of 3 hours. */
export function barModel(state, now) {
  const today = clipped(state, now);
  if (!today.length) return null;
  const first = Math.min(...today.map(g => g.start));
  const hours = Math.min(24, Math.max(3, Math.ceil((now - first) / HOUR / 3) * 3));
  const start = now - hours * HOUR;
  const span = now - start;
  const share = ms => Math.min(1, Math.max(0, (ms - start) / span));
  return {
    start,
    end: now,
    segments: today.map(g => ({ from: share(g.start), to: share(g.end) })),
    ticks: [0, 1, 2, 3].map(i => ({ at: i / 3, label: i === 3 ? "Now" : clock(start + (span * i) / 3) })),
  };
}

// ------------------------------------------------------------------ the Rest panel

/** 95 minutes -> "1h 35m", 30 seconds -> "<1m". */
export function fmtSpan(ms) {
  if (!isTime(ms)) return "Not Reported";
  const m = Math.floor(Math.max(0, ms) / MINUTE);
  if (m < 1) return "<1m";
  const h = Math.floor(m / 60);
  if (h === 0) return `${m}m`;
  return m % 60 ? `${h}h ${m % 60}m` : `${h}h`;
}

const NOT_REPORTED = "Not Reported";

/** Everything the Rest panel writes, as text. Nothing is invented: no data says so. */
export function panelModel(state, now) {
  const d = daySummary(state, now);
  let big;
  let label;
  if (d.sinceBreakMs !== null) {
    big = fmtSpan(d.sinceBreakMs);
    label = d.sinceLabel;
  } else if (d.tracked && state.lastActivity !== null) {
    big = "On A Break";
    label = `No Activity Seen For ${fmtSpan(now - state.lastActivity)}`;
  } else {
    big = "No Data Yet";
    label = "Starts At Your Next Pane Change";
  }
  return {
    big,
    label,
    breaks: d.breaksToday === null ? NOT_REPORTED : String(d.breaksToday),
    longest: fmtSpan(d.longestMs),
    bar: barModel(state, now),
    switches: [
      { id: "reminder", name: "Break Reminder", value: "Every 50 Min", on: state.switches.reminder },
      { id: "windDown", name: "Wind Down", value: "After 1 AM", on: state.switches.windDown },
    ],
  };
}
