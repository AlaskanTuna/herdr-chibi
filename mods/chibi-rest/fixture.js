// Test data for the live app (off unless CHIBI_REST_FIXTURE names a file with "chibi_rest_fixture": true).
// Times are given as minutes or seconds ago, so a file stays valid whenever it is used.
import { newState } from "./timer.js";

const MIN = 60_000;
const num = v => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** The rest state a test file describes, or null when it is not a test file. */
export function fixtureState(f, now) {
  if (!f || f.chibi_rest_fixture !== true) return null;
  const d = f.state ?? {};
  const s = newState();
  const spans = list => (Array.isArray(list) ? list : []).filter(g => Array.isArray(g) && num(g[0]) !== null && num(g[1]) !== null)
    .map(([from, to]) => ({ start: now - from * MIN, end: now - to * MIN }));
  s.segments = spans(d.segments);
  s.breaks = spans(d.breaks);
  if (num(d.stretch_min) !== null) {
    s.lastActivity = now - (num(d.idle_sec) ?? 0) * 1000;
    s.stretchStart = s.lastActivity - d.stretch_min * MIN;
  }
  if (num(d.snooze_min) !== null) s.snoozeUntil = now + d.snooze_min * MIN;
  for (const k of ["reminder", "windDown"]) if (typeof d.switches?.[k] === "boolean") s.switches[k] = d.switches[k];
  return s;
}
