import { describe, expect, test } from "bun:test";
import { BREAK, reminderCopy } from "../mods/chibi-reminder/logic.js";
import { fixtureState } from "../mods/chibi-rest/fixture.js";
import { MAX_HOLD, canTake, mergeLock, parseLock, releaseLock, takeLock } from "../mods/chibi-rest/lock.js";
import { dayKey, fmtSpan, newState, nextPrompt, panelModel, recordActivity } from "../mods/chibi-rest/timer.js";

const MIN = 60_000;
const at = (h, m = 0, s = 0, day = 16) => new Date(2026, 11, day, h, m, s).getTime();

describe("spans and the panel", () => {
  test("span text", () => {
    expect(fmtSpan(95 * MIN)).toBe("1h 35m");
    expect(fmtSpan(50 * MIN)).toBe("50m");
    expect(fmtSpan(30_000)).toBe("<1m");
    expect(fmtSpan(3 * 60 * MIN)).toBe("3h");
    expect(fmtSpan(null)).toBe("Not Reported");
  });

  test("no data: it says so and shows no numbers", () => {
    const p = panelModel(newState(), at(15));
    expect(p.big).toBe("No Data Yet");
    expect(p.breaks).toBe("Not Reported");
    expect(p.longest).toBe("Not Reported");
    expect(p.bar).toBe(null);
    expect(p.switches).toEqual([
      { id: "reminder", name: "Break Reminder", value: "Every 50 Min", on: true },
      { id: "windDown", name: "Wind Down", value: "After 1 AM", on: true },
    ]);
  });

  test("live stretch", () => {
    let s = newState();
    for (let t = at(9); t <= at(10, 35); t += MIN) s = recordActivity(s, t);
    const p = panelModel(s, at(10, 35, 20));
    expect(p.big).toBe("1h 35m");
    expect(p.label).toBe("Since Tracking Began");
    expect(p.breaks).toBe("0");
    expect(p.longest).toBe("1h 35m");
    expect(p.bar.segments.length).toBe(1);
  });

  test("away: facts, no claim", () => {
    let s = newState();
    for (let t = at(9); t <= at(9, 30); t += MIN) s = recordActivity(s, t);
    const p = panelModel(s, at(9, 40));
    expect(p.big).toBe("On A Break");
    expect(p.label).toBe("No Activity Seen For 10m");
    expect(p.breaks).toBe("1");
  });
});

describe("reminder text", () => {
  test("the break window texts", () => {
    expect(BREAK).toEqual({ instruction: "Stand Up, Drink Water, Look Out Of A Window", done: "Break Done", doneSub: "Back To Work When You Are Ready.", back: "Back To Work" });
    expect(reminderCopy("stretch", 50).primary).toBe("Start 5 Min Break");
  });
});

describe("one reminder at a time across windows", () => {
  const NOW = at(10);
  test("garbage is a free lock", () => {
    expect(parseLock(null)).toEqual({ holder: null, until: 0, snoozeUntil: null, windDown: null });
    expect(parseLock("{broken")).toEqual({ holder: null, until: 0, snoozeUntil: null, windDown: null });
    expect(parseLock(JSON.stringify({ holder: 5, until: "x" })).holder).toBe(null);
  });

  test("free, mine, expired: take it; someone else's and fresh: not", () => {
    const held = { holder: "a", until: NOW + 30_000, snoozeUntil: null, windDown: null };
    expect(canTake(held, "a", NOW)).toBe(true);
    expect(canTake(held, "b", NOW)).toBe(false);
    expect(canTake({ ...held, until: NOW - 1 }, "b", NOW)).toBe(true);
    expect(canTake(parseLock(null), "b", NOW)).toBe(true);
  });

  test("a lock far in the future (a clock that was set back) is stale", () => {
    expect(canTake({ holder: "a", until: NOW + MAX_HOLD + 1, snoozeUntil: null, windDown: null }, "b", NOW)).toBe(true);
  });

  test("take and release keep the shared snooze and night", () => {
    const t = takeLock(parseLock(null), "a", NOW, 90_000);
    expect(t).toMatchObject({ holder: "a", until: NOW + 90_000 });
    const r = releaseLock(t, "a", { snoozeUntil: NOW + 15 * MIN, windDown: "2026-12-15" });
    expect(r).toEqual({ holder: null, until: 0, snoozeUntil: NOW + 15 * MIN, windDown: "2026-12-15" });
    expect(releaseLock(t, "b", { snoozeUntil: 1 })).toEqual(t); // not mine to release
  });

  test("another window's snooze and wind down are honoured", () => {
    let s = recordActivity(newState(), at(1, 0, 0));
    s = recordActivity(s, at(1, 3));
    expect(nextPrompt(s, at(1, 3, 6))).toBe("windDown");
    const merged = mergeLock(s, { holder: null, until: 0, snoozeUntil: at(1, 30), windDown: dayKey(at(1, 3)) }, at(1, 3, 6));
    expect(nextPrompt(merged, at(1, 3, 6))).toBe("none");
    expect(merged.snoozeUntil).toBe(at(1, 30));
    // an older night does not hide tonight's
    expect(nextPrompt(mergeLock(s, { holder: null, until: 0, snoozeUntil: null, windDown: "2026-12-14" }, at(1, 3, 6)), at(1, 3, 6))).toBe("windDown");
  });
});

describe("test data for the live app", () => {
  const NOW = at(15);
  test("a state from minutes ago", () => {
    const s = fixtureState({ chibi_rest_fixture: true, state: { stretch_min: 55, idle_sec: 3, segments: [[300, 250], [200, 150]], breaks: [[145, 140]] } }, NOW);
    expect(s.lastActivity).toBe(NOW - 3000);
    expect(s.stretchStart).toBe(NOW - 3000 - 55 * MIN);
    expect(s.segments).toEqual([{ start: NOW - 300 * MIN, end: NOW - 250 * MIN }, { start: NOW - 200 * MIN, end: NOW - 150 * MIN }]);
    expect(s.breaks).toEqual([{ start: NOW - 145 * MIN, end: NOW - 140 * MIN }]);
  });

  test("not a fixture unless it says so", () => {
    expect(fixtureState({ state: { stretch_min: 55 } }, NOW)).toBe(null);
    expect(fixtureState(null, NOW)).toBe(null);
  });

  test("no stretch given: an empty one", () => {
    const s = fixtureState({ chibi_rest_fixture: true, state: { switches: { reminder: false } } }, NOW);
    expect(s.stretchStart).toBe(null);
    expect(s.switches).toEqual({ reminder: false, windDown: true });
  });
});
