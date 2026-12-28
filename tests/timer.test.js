import { describe, expect, test } from "bun:test";
import {
  ACTIVE_LIMIT, BREAK_GAP, QUIET, SNOOZE, barModel, breakClock, daySummary, dayKey, dayStart, endBreak, markWindDownShown,
  newState, nextPrompt, normalize, promptExpired, recordActivity, setSwitch, snooze, startBreak,
} from "../mods/chibi-rest/timer.js";

const MIN = 60_000;
const SEC = 1000;
// Local clock times on 16 Dec 2026 (the tests hold in any time zone).
const at = (h, m = 0, s = 0, day = 16) => new Date(2026, 11, day, h, m, s).getTime();

/** Activity once a minute from `from` to `to`. */
function work(state, from, to, step = MIN) {
  for (let t = from; t <= to; t += step) state = recordActivity(state, t);
  return state;
}

describe("constants", () => {
  test("the numbers of the brief", () => {
    expect(ACTIVE_LIMIT).toBe(50 * MIN);
    expect(BREAK_GAP).toBe(5 * MIN);
    expect(SNOOZE).toBe(15 * MIN);
    expect(QUIET).toBe(5 * SEC);
  });
});

describe("break reminder", () => {
  test("a new state asks for nothing", () => {
    expect(nextPrompt(newState(), at(10))).toBe("none");
  });

  test("prompts at 50 active minutes, not before", () => {
    const s = work(newState(), at(10, 0), at(10, 49));
    expect(nextPrompt(s, at(10, 49, 30))).toBe("none");
    const t = work(newState(), at(10, 0), at(10, 50));
    expect(nextPrompt(t, at(10, 50, 6))).toBe("break");
  });

  test("nothing appears until 5 seconds after the last activity", () => {
    const s = work(newState(), at(10, 0), at(10, 50));
    expect(nextPrompt(s, at(10, 50, 0))).toBe("none");
    expect(nextPrompt(s, at(10, 50, 4))).toBe("none");
    expect(nextPrompt(s, at(10, 50, 4) + 999)).toBe("none");
    expect(nextPrompt(s, at(10, 50, 5))).toBe("break");
  });

  test("a gap of 5 minutes or more is a break and the count starts again", () => {
    let s = work(newState(), at(10, 0), at(10, 30));
    s = recordActivity(s, at(10, 35)); // exactly 5 minutes
    s = work(s, at(10, 36), at(11, 20));
    expect(nextPrompt(s, at(11, 20, 10))).toBe("none"); // 45 minutes since the break
    s = work(s, at(11, 21), at(11, 25));
    expect(nextPrompt(s, at(11, 25, 10))).toBe("break"); // 50 minutes since the break
  });

  test("a gap of 4 minutes 59 seconds is not a break", () => {
    let s = work(newState(), at(10, 0), at(10, 30));
    s = recordActivity(s, at(10, 34, 59));
    s = work(s, at(10, 35, 59), at(10, 50, 59));
    expect(nextPrompt(s, at(10, 51, 10))).toBe("break");
  });

  test("snooze waits 15 minutes", () => {
    let s = work(newState(), at(10, 0), at(10, 50));
    expect(nextPrompt(s, at(10, 50, 6))).toBe("break");
    s = snooze(s, at(10, 50, 10));
    s = work(s, at(10, 51), at(11, 5));
    expect(nextPrompt(s, at(11, 5, 6))).toBe("none"); // 14 min 56 s after the snooze
    expect(nextPrompt(s, at(11, 5, 10))).toBe("break"); // 15 minutes
  });

  test("a break during a snooze clears it: the new stretch counts from zero", () => {
    let s = work(newState(), at(10, 0), at(10, 50));
    s = snooze(s, at(10, 50, 10));
    s = recordActivity(s, at(11, 0)); // 10 minutes away
    s = work(s, at(11, 1), at(11, 20));
    expect(nextPrompt(s, at(11, 20, 10))).toBe("none");
    expect(s.snoozeUntil).toBe(null);
  });

  test("agents working while you are away do not count", () => {
    // Twenty minutes of activity, then nothing for an hour: no stretch is live.
    const s = work(newState(), at(10, 0), at(10, 20));
    expect(nextPrompt(s, at(11, 30))).toBe("none");
    expect(nextPrompt(s, at(10, 20, 4))).toBe("none");
  });

  test("a stretch that stopped 5 minutes ago asks for nothing", () => {
    const s = work(newState(), at(10, 0), at(10, 55));
    expect(nextPrompt(s, at(10, 55, 6))).toBe("break");
    expect(nextPrompt(s, at(11, 0, 0))).toBe("none"); // the user left
  });

  test("a disabled reminder never asks", () => {
    let s = setSwitch(work(newState(), at(10, 0), at(11, 30)), "reminder", false);
    expect(nextPrompt(s, at(11, 30, 10))).toBe("none");
    s = setSwitch(s, "reminder", true);
    expect(nextPrompt(s, at(11, 30, 10))).toBe("break");
  });

  test("no prompt while on a break, and activity then is ignored", () => {
    let s = work(newState(), at(10, 0), at(10, 50));
    s = startBreak(s, at(10, 50, 8));
    expect(nextPrompt(s, at(10, 51))).toBe("none");
    s = recordActivity(s, at(10, 52)); // a focus change during the break
    expect(s.lastActivity).toBe(null);
    s = endBreak(s, at(10, 55, 8));
    expect(s.onBreak).toBe(null);
    expect(s.breaks).toEqual([{ start: at(10, 50, 8), end: at(10, 55, 8) }]);
    expect(nextPrompt(s, at(11, 30))).toBe("none"); // nothing live yet
    s = work(s, at(11, 31), at(12, 0));
    expect(nextPrompt(s, at(12, 0, 10))).toBe("none"); // 29 minutes since the break
  });
});

describe("wind down", () => {
  const live = (from, to) => work(newState(), from, to);

  test("starts at 1 AM", () => {
    const s = live(at(0, 40), at(0, 59, 50));
    expect(nextPrompt(s, at(0, 59, 59))).toBe("none");
    const t = recordActivity(s, at(1, 0, 0));
    expect(nextPrompt(t, at(1, 0, 4))).toBe("none"); // not quiet yet
    expect(nextPrompt(t, at(1, 0, 5))).toBe("windDown");
  });

  test("shows once a night", () => {
    let s = setSwitch(live(at(0, 50), at(1, 10)), "reminder", false); // only the wind down is under test
    expect(nextPrompt(s, at(1, 10, 6))).toBe("windDown");
    s = markWindDownShown(s, at(1, 10, 7));
    s = work(s, at(1, 11), at(1, 30));
    expect(nextPrompt(s, at(1, 30, 6))).toBe("none");
    s = work(s, at(1, 31), at(4, 59));
    expect(nextPrompt(s, at(4, 59, 30))).toBe("none"); // same night until 5 AM
  });

  test("shows again the next night", () => {
    let s = markWindDownShown(live(at(1, 0), at(1, 10)), at(1, 10, 7));
    s = work(s, at(1, 1, 0, 17), at(1, 10, 0, 17));
    expect(nextPrompt(s, at(1, 10, 6, 17))).toBe("windDown");
  });

  test("a late night belongs to the day before: 5 AM is the boundary", () => {
    expect(dayStart(at(4, 59, 59))).toBe(at(5, 0, 0, 15));
    expect(dayStart(at(5, 0, 0))).toBe(at(5, 0, 0, 16));
    expect(dayKey(at(4, 59, 59))).toBe("2026-12-15");
    expect(dayKey(at(5, 0, 0))).toBe("2026-12-16");
    expect(dayKey(at(1, 30))).toBe("2026-12-15");
  });

  test("not from 5 AM until 1 AM", () => {
    for (const [h, m, s] of [[5, 0, 0], [8, 0, 0], [12, 0, 0], [23, 59, 50], [0, 30, 0]]) {
      const t = at(h, m, s);
      expect(nextPrompt(recordActivity(newState(), t - 10 * SEC), t)).toBe("none");
    }
    expect(nextPrompt(recordActivity(newState(), at(4, 59, 40)), at(4, 59, 59))).toBe("windDown");
  });

  test("a disabled switch never shows it, and does not use up the night", () => {
    let s = setSwitch(live(at(1, 0), at(1, 10)), "windDown", false);
    expect(nextPrompt(s, at(1, 10, 6))).toBe("none");
    s = setSwitch(s, "windDown", true);
    expect(nextPrompt(s, at(1, 10, 6))).toBe("windDown");
  });

  test("needs a person at the keyboard: away for 5 minutes shows nothing", () => {
    const s = live(at(0, 30), at(1, 2));
    expect(nextPrompt(s, at(1, 8))).toBe("none");
  });

  test("wind down comes before the break reminder, then the break reminder follows", () => {
    let s = live(at(0, 0), at(1, 0));
    expect(nextPrompt(s, at(1, 0, 6))).toBe("windDown");
    s = markWindDownShown(s, at(1, 0, 7));
    expect(nextPrompt(s, at(1, 0, 8))).toBe("break");
  });
});

describe("sleep and clock jumps", () => {
  test("a long sleep is a break, not work", () => {
    let s = work(newState(), at(10, 0), at(10, 49));
    s = recordActivity(s, at(18, 0)); // woke up eight hours later
    expect(nextPrompt(s, at(18, 0, 10))).toBe("none");
    expect(s.segments).toEqual([{ start: at(10, 0), end: at(10, 49) }]);
    expect(s.stretchStart).toBe(at(18, 0));
  });

  test("a small step back (clock sync) keeps the stretch", () => {
    let s = work(newState(), at(10, 0), at(10, 30));
    s = recordActivity(s, at(10, 30) - 20 * SEC);
    s = work(s, at(10, 31), at(10, 50));
    expect(nextPrompt(s, at(10, 50, 6))).toBe("break");
  });

  test("a big step back starts a new stretch and never gives negative time", () => {
    let s = work(newState(), at(10, 0), at(10, 40));
    s = recordActivity(s, at(8, 30)); // clock set two hours back
    expect(s.stretchStart).toBe(at(8, 30));
    expect(s.segments.every(g => g.end >= g.start)).toBe(true);
    expect(nextPrompt(s, at(8, 30, 10))).toBe("none");
    const sum = daySummary(s, at(8, 31));
    expect(sum.longestMs === null || sum.longestMs >= 0).toBe(true);
  });

  test("asking while the clock is behind the last activity asks for nothing", () => {
    const s = work(newState(), at(10, 0), at(11, 0));
    expect(nextPrompt(s, at(10, 30))).toBe("none");
  });

  test("a big step forward is like a sleep", () => {
    let s = work(newState(), at(10, 0), at(10, 40));
    s = recordActivity(s, at(10, 40) + 24 * 60 * MIN);
    expect(s.stretchStart).toBe(at(10, 40) + 24 * 60 * MIN);
  });
});

describe("answers of the window", () => {
  test("the prompt closes itself after 60 seconds", () => {
    expect(promptExpired(at(10), at(10, 0, 59))).toBe(false);
    expect(promptExpired(at(10), at(10, 1, 0))).toBe(true);
    expect(promptExpired(at(10), at(9, 0))).toBe(true); // a clock set back: do not hold it open
  });

  test("the break counts down from 5:00 and stays inside 0:00 to 5:00", () => {
    expect(breakClock(at(10), at(10))).toEqual({ remaining: 300, text: "5:00", done: false });
    expect(breakClock(at(10), at(10, 0, 28)).text).toBe("4:32");
    expect(breakClock(at(10), at(10, 4, 59)).text).toBe("0:01");
    expect(breakClock(at(10), at(10, 5))).toEqual({ remaining: 0, text: "0:00", done: true });
    expect(breakClock(at(10), at(14)).done).toBe(true);
    expect(breakClock(at(10), at(9)).text).toBe("5:00"); // a clock set back
  });
});

describe("day summary", () => {
  test("no data: nothing is invented", () => {
    const d = daySummary(newState(), at(15));
    expect(d.tracked).toBe(false);
    expect(d.sinceBreakMs).toBe(null);
    expect(d.breaksToday).toBe(null);
    expect(d.longestMs).toBe(null);
    expect(barModel(newState(), at(15))).toBe(null);
  });

  test("since the last break, longest stretch and breaks today", () => {
    let s = work(newState(), at(9, 0), at(10, 50)); // 1h50
    s = work(s, at(11, 0), at(11, 30)); // gap of 10 minutes
    s = work(s, at(11, 40), at(12, 10)); // gap of 10 minutes
    s = work(s, at(12, 14), at(12, 20)); // gap of 4 minutes: not a break
    const d = daySummary(s, at(12, 21));
    expect(d.tracked).toBe(true);
    expect(d.breaksToday).toBe(2);
    expect(d.longestMs).toBe(110 * MIN);
    expect(d.sinceBreakMs).toBe(at(12, 21) - at(11, 40));
    expect(d.sinceLabel).toBe("Since Your Last Break");
  });

  test("before any break was seen the label does not claim one", () => {
    const s = work(newState(), at(9, 0), at(9, 30));
    const d = daySummary(s, at(9, 31));
    expect(d.sinceBreakMs).toBe(31 * MIN);
    expect(d.sinceLabel).toBe("Since Tracking Began");
    expect(d.breaksToday).toBe(0);
  });

  test("an explicit break and the gap around it count once", () => {
    let s = work(newState(), at(9, 0), at(9, 55));
    s = startBreak(s, at(9, 55, 10));
    s = endBreak(s, at(10, 0, 10));
    s = work(s, at(10, 3), at(10, 10));
    expect(daySummary(s, at(10, 11)).breaksToday).toBe(1);
  });

  test("an explicit break cut short still counts, and does not need a gap", () => {
    let s = work(newState(), at(9, 0), at(9, 55));
    s = endBreak(startBreak(s, at(9, 55, 10)), at(9, 57));
    s = work(s, at(9, 58), at(10, 0));
    expect(daySummary(s, at(10, 1)).breaksToday).toBe(1);
  });

  test("the day starts at 5 AM: late night work belongs to the day before", () => {
    let s = work(newState(), at(23, 0), at(23, 40));
    s = work(s, at(0, 5, 0, 17), at(0, 30, 0, 17));
    const late = daySummary(s, at(0, 31, 0, 17));
    expect(late.breaksToday).toBe(1);
    expect(late.longestMs).toBe(40 * MIN);
    const morning = daySummary(s, at(9, 0, 0, 17)); // a new day began at 5 AM
    expect(morning.tracked).toBe(false);
    expect(morning.breaksToday).toBe(null);
  });

  test("the break you are in counts once you have been away 5 minutes", () => {
    const s = work(newState(), at(9, 0), at(9, 30));
    expect(daySummary(s, at(9, 34)).breaksToday).toBe(0);
    expect(daySummary(s, at(9, 36)).breaksToday).toBe(1);
    expect(daySummary(s, at(9, 36)).sinceBreakMs).toBe(null); // no stretch is live
  });

  test("the bar has segments for work and room for gaps", () => {
    let s = work(newState(), at(15, 0), at(15, 59));
    s = work(s, at(17, 0), at(18, 0));
    const b = barModel(s, at(18, 30));
    expect(b.end).toBe(at(18, 30));
    expect(b.ticks.length).toBe(4);
    expect(b.ticks[0].at).toBe(0);
    expect(b.ticks[3]).toEqual({ at: 1, label: "Now" });
    expect(b.segments.length).toBe(2);
    for (const g of b.segments) { expect(g.from).toBeGreaterThanOrEqual(0); expect(g.to).toBeLessThanOrEqual(1); expect(g.to).toBeGreaterThanOrEqual(g.from); }
    expect(b.segments[0].to).toBeLessThan(b.segments[1].from);
  });
});

describe("keeping state", () => {
  test("a broken saved value gives a new state", () => {
    expect(normalize(null)).toEqual(newState());
    expect(normalize("x")).toEqual(newState());
    expect(normalize({ v: 99 })).toEqual(newState());
    const n = normalize({ v: 1, segments: [{ start: 5, end: 3 }, { start: "a" }, { start: 1, end: 2 }], breaks: 7, lastActivity: "x",
      switches: { reminder: "no", windDown: false } });
    expect(n.segments).toEqual([{ start: 1, end: 2 }]);
    expect(n.breaks).toEqual([]);
    expect(n.lastActivity).toBe(null);
    expect(n.switches).toEqual({ reminder: true, windDown: false });
  });

  test("old segments are dropped", () => {
    let s = work(newState(), at(10, 0, 0, 10), at(10, 30, 0, 10));
    s = work(s, at(10, 0), at(10, 30));
    expect(s.segments).toEqual([]); // the stretch of six days ago closed and was dropped
    s = recordActivity(s, at(12));
    expect(s.segments).toEqual([{ start: at(10, 0), end: at(10, 30) }]);
  });

  test("the state stays a plain value", () => {
    const s = work(newState(), at(10), at(10, 20));
    expect(JSON.parse(JSON.stringify(s))).toEqual(s);
  });
});
