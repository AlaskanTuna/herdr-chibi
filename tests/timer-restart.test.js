import { describe, expect, test } from "bun:test";
import {
  BREAK_LEN, SNOOZE, closedOutside, endBreak, mergeStates, newState, nextPrompt, normalize, recordActivity, setSwitch, settleBreak, snooze, startBreak,
} from "../mods/chibi-rest/timer.js";

const MIN = 60_000;
const at = (h, m = 0, s = 0, day = 16) => new Date(2026, 11, day, h, m, s).getTime();
const work = (state, from, to, step = MIN) => { for (let t = from; t <= to; t += step) state = recordActivity(state, t); return state; };
const trip = s => JSON.parse(JSON.stringify(s)); // what Herdr's shared state does to a value

describe("a break in progress when the app restarts", () => {
  const mid = () => trip(startBreak(work(newState(), at(10, 0), at(10, 50)), at(10, 51)));

  test("a saved break ends at its own 5 minutes, however late the app comes back", () => {
    const s = settleBreak(normalize(mid()), at(12, 0));
    expect(s.onBreak).toBe(null);
    expect(s.breaks).toEqual([{ start: at(10, 51), end: at(10, 51) + BREAK_LEN }]);
  });

  test("back within the 5 minutes: it ends now", () => {
    const s = settleBreak(normalize(mid()), at(10, 53));
    expect(s.breaks).toEqual([{ start: at(10, 51), end: at(10, 53) }]);
  });

  test("a clock set back before the break started gives a break of zero length, not a negative one", () => {
    const s = settleBreak(normalize(mid()), at(9, 0));
    expect(s.breaks[0].end).toBeGreaterThanOrEqual(s.breaks[0].start);
  });

  test("later prompts open again after the restart", () => {
    let s = settleBreak(normalize(mid()), at(12, 0));
    s = work(s, at(12, 1), at(13, 1));
    expect(nextPrompt(s, at(13, 1, 10))).toBe("break");
  });

  test("with no break saved nothing changes", () => {
    const s = work(newState(), at(10), at(10, 5));
    expect(settleBreak(s, at(11))).toBe(s);
  });
});

describe("a window that vanishes from outside", () => {
  test("a break window: the break ends at 5 minutes at the latest", () => {
    const s = startBreak(work(newState(), at(10, 0), at(10, 50)), at(10, 51));
    const t = closedOutside(s, "break", at(10, 52));
    expect(t.onBreak).toBe(null);
    expect(t.breaks).toEqual([{ start: at(10, 51), end: at(10, 52) }]);
    expect(closedOutside(s, "break", at(11, 30)).breaks[0].end).toBe(at(10, 51) + BREAK_LEN);
  });

  test("a stretch reminder counts as asking again in 15 minutes", () => {
    const s = work(newState(), at(10, 0), at(10, 55));
    const t = closedOutside(s, "stretch", at(10, 55, 20));
    expect(t.snoozeUntil).toBe(at(10, 55, 20) + SNOOZE);
    expect(nextPrompt(work(t, at(10, 56), at(11, 10)), at(11, 10, 30))).toBe("break");
  });

  test("a wind down window: nothing to undo", () => {
    const s = work(newState(), at(1, 0), at(1, 10));
    expect(closedOutside(s, "windDown", at(1, 11))).toEqual(s);
  });
});

describe("two windows, one state", () => {
  test("time in window B does not look like a break in window A", () => {
    const base = work(newState(), at(10, 0), at(10, 20));
    const a = base; // window A went to sleep at 10:20
    const b = work(trip(base), at(10, 21), at(10, 49)); // window B kept going
    const merged = mergeStates(a, trip(b));
    expect(merged.stretchStart).toBe(at(10, 0));
    expect(merged.lastActivity).toBe(at(10, 49));
    expect(merged.segments).toEqual([]);
    const after = recordActivity(merged, at(10, 52)); // A wakes up: three minutes since B, not 32
    expect(after.stretchStart).toBe(at(10, 0));
    expect(after.segments).toEqual([]);
  });

  test("two separate stretches stay separate, and the latest is the open one", () => {
    const a = work(newState(), at(9, 0), at(9, 30));
    const b = work(newState(), at(10, 0), at(10, 20));
    const m = mergeStates(a, b);
    expect(m.segments).toEqual([{ start: at(9, 0), end: at(9, 30) }]);
    expect([m.stretchStart, m.lastActivity]).toEqual([at(10, 0), at(10, 20)]);
    expect(mergeStates(b, a)).toEqual(m);
  });

  test("segments of both windows are kept once", () => {
    let a = work(newState(), at(9, 0), at(9, 30));
    a = work(a, at(10, 0), at(10, 20));
    const b = trip(a);
    const m = mergeStates(a, mergeStates(b, a));
    expect(m.segments).toEqual([{ start: at(9, 0), end: at(9, 30) }]);
  });

  test("a break that was taken keeps two stretches apart even if the gap is short", () => {
    let a = work(newState(), at(9, 0), at(9, 30));
    a = endBreak(startBreak(a, at(9, 31)), at(9, 33));
    const b = work(trip(a), at(9, 34), at(9, 50));
    const m = mergeStates(a, b);
    expect(m.segments).toEqual([{ start: at(9, 0), end: at(9, 30) }]);
    expect(m.breaks).toEqual([{ start: at(9, 31), end: at(9, 33) }]);
    expect(m.stretchStart).toBe(at(9, 34));
  });

  test("the later snooze and the later night win; breaks are united", () => {
    const a = { ...newState(), snoozeUntil: at(11), windDown: "2026-12-15", breaks: [{ start: 1, end: 2 }] };
    const b = { ...newState(), snoozeUntil: at(12), windDown: "2026-12-14", breaks: [{ start: 1, end: 2 }, { start: 5, end: 6 }] };
    const m = mergeStates(a, b);
    expect(m.snoozeUntil).toBe(at(12));
    expect(m.windDown).toBe("2026-12-15");
    expect(m.breaks).toEqual([{ start: 1, end: 2 }, { start: 5, end: 6 }]);
  });

  test("a break in progress belongs to the window that started it", () => {
    const a = startBreak(work(newState(), at(10, 0), at(10, 20)), at(10, 21));
    const b = work(newState(), at(10, 0), at(10, 25));
    const m = mergeStates(b, a);
    expect(m.onBreak).toBe(null); // b's view: a's break is not b's to end
    expect(mergeStates(a, b).onBreak).toEqual({ start: at(10, 21) });
  });

  test("the newest switch setting wins, per switch", () => {
    let a = setSwitch(newState(), "reminder", false, 1000);
    let b = setSwitch(newState(), "windDown", false, 2000);
    b = setSwitch(b, "reminder", true, 500); // older than a's
    const m = mergeStates(a, b);
    expect(m.switches).toEqual({ reminder: false, windDown: false });
    expect(m.switchesAt).toEqual({ reminder: 1000, windDown: 2000 });
    a = setSwitch(a, "reminder", true, 3000);
    expect(mergeStates(a, b).switches.reminder).toBe(true);
  });

  test("merging twice or in the other order changes nothing", () => {
    const a = work(newState(), at(9, 0), at(9, 40));
    const b = setSwitch(work(newState(), at(9, 20), at(10, 0)), "windDown", false, 5);
    const m = mergeStates(a, b);
    expect(mergeStates(m, b)).toEqual(m);
    expect(mergeStates(m, a)).toEqual(m);
    const r = mergeStates(b, a);
    expect([r.stretchStart, r.lastActivity, r.segments]).toEqual([m.stretchStart, m.lastActivity, m.segments]);
  });

  test("the merged state survives a JSON round trip and normalize", () => {
    const m = mergeStates(work(newState(), at(9), at(9, 10)), work(newState(), at(9, 8), at(9, 30)));
    expect(normalize(trip(m))).toEqual(m);
  });
});
