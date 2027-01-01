import { describe, expect, test } from "bun:test";
import {
  sceneForHour, heartsFor, castSlots, arrangeCast, friendlyModel,
  statusWord, quotaEmptyFor, castInput, ageText, quotaHeight, quotaPlan, quotaRows, sidebarPlan, shareHeights, castTitle,
  planSceneWrite, mergeQuota, frontRow, quotaDue,
} from "./logic.js";

describe("sceneForHour", () => {
  test("follows the five times of day", () => {
    const want = { 0: "night", 1: "late", 4: "late", 5: "dawn", 8: "dawn", 9: "day", 16: "day", 17: "sunset", 19: "sunset", 20: "night", 23: "night" };
    for (const [h, s] of Object.entries(want)) expect(sceneForHour(Number(h))).toBe(s);
  });
  test("every hour of the day has a scene", () => {
    for (let h = 0; h < 24; h++) expect(["dawn", "day", "sunset", "night", "late"]).toContain(sceneForHour(h));
  });
});

describe("heartsFor", () => {
  const acct = (h5, week, h5_limit = true) => ({ name: "AGY", h5, week, h5_limit });
  const left = r => r.hearts.map(h => h.left);
  const right = r => r.hearts.map(h => h.right);
  test("each heart is 20%, its halves filled in quarters: left the 5h window, right the week", () => {
    const r = heartsFor(acct(85, 68));
    expect(left(r)).toEqual([4, 4, 4, 4, 1]);
    expect(right(r)).toEqual([4, 4, 4, 2, 0]);
    expect(r.hearts.map(h => h.art)).toEqual(["44", "44", "44", "42", "10"]);
  });
  test("full, and nearly empty reads as empty (an account refuses jobs at 1%)", () => {
    expect(left(heartsFor(acct(100, 100)))).toEqual([4, 4, 4, 4, 4]);
    expect(left(heartsFor(acct(99, 3)))).toEqual([4, 4, 4, 4, 4]);
    expect(right(heartsFor(acct(99, 3)))).toEqual([1, 0, 0, 0, 0]);
    for (const p of [0, 1, 2]) expect(left(heartsFor(acct(p, 50)))).toEqual([0, 0, 0, 0, 0]);
  });
  test("no 5h limit: the whole heart shows the week", () => {
    const r = heartsFor(acct(null, 31, false));
    expect(r.hearts.map(h => h.art)).toEqual(["all-4", "all-3", "all-0", "all-0", "all-0"]);
    expect(r.label).toBe("AGY: Week 31%, No 5h Limit");
  });
  test("the label has the exact numbers", () => expect(heartsFor(acct(85, 68.4)).label).toBe("AGY: 5h 85%, Week 68%"));
  test("missing numbers are not reported, never zero", () => {
    for (const x of [acct(null, null, null), acct(null, 60, true), acct(60, null), acct(null, null, false), acct("80", 100), null])
      expect(heartsFor(x)).toMatchObject({ reported: false, hearts: [] });
  });
});

describe("castSlots", () => {
  test("one or two characters stand big, three to five smaller", () => {
    expect(castSlots(1)).toEqual({ size: 144, slots: [{ x: 48, y: 0 }] });
    expect(castSlots(2).slots).toEqual([{ x: -10, y: 0 }, { x: 102, y: 0 }]);
    expect(castSlots(3).size).toBe(96);
    expect(castSlots(3).slots.map(s => s.x)).toEqual([0, 72, 144]);
  });
  test("four and five have a back row at 94 px", () => {
    const four = castSlots(4).slots;
    expect(four.map(s => [s.x, s.y])).toEqual([[34, 94], [110, 94], [0, 0], [144, 0]]);
    const five = castSlots(5).slots;
    expect(five.map(s => [s.x, s.y])).toEqual([[34, 94], [110, 94], [-4, 0], [72, 0], [146, 0]]);
  });
  test("none, or too many, is empty", () => {
    expect(castSlots(0).slots).toEqual([]);
    expect(castSlots(6).slots.length).toBe(5);
  });
});

describe("arrangeCast", () => {
  const c = (who, pose = "working", worker = false) => ({ who, pose, worker });
  test("with five, workers stand behind and open agents in front", () => {
    const cast = [c("claude"), c("gpt", "needs"), c("gemini"), c("kimi", "working", true), c("minimax", "working", true)];
    const out = arrangeCast(cast);
    expect(out.map(x => x.who)).toEqual(["kimi", "minimax", "claude", "gpt", "gemini"]);
  });
  test("fewer than four keep their order", () => {
    const cast = [c("gpt", "needs"), c("claude"), c("kimi", "working", true)];
    expect(arrangeCast(cast).map(x => x.who)).toEqual(["gpt", "claude", "kimi"]);
  });
  test("one worker with four: back row is filled with the least urgent", () => {
    const cast = [c("gpt", "needs"), c("claude"), c("gemini"), c("kimi", "working", true)];
    const out = arrangeCast(cast);
    expect(out.map(x => x.who)).toEqual(["kimi", "gemini", "gpt", "claude"]);
  });
  test("does not change its input", () => {
    const cast = [c("a"), c("b"), c("c"), c("d", "working", true)];
    arrangeCast(cast);
    expect(cast.map(x => x.who)).toEqual(["a", "b", "c", "d"]);
  });
});

describe("friendlyModel", () => {
  test.each([
    ["muse-ember-1.1", "Muse Ember 1.1"],
    ["claude-haiku-4-5-20251001", "Claude Haiku 4.5"],
    ["claude-fable-5-2[1m]", "Claude Fable 5.2"],
    ["haiku", "Claude Haiku"],
    ["glm-5.3", "GLM 5.3"],
    ["deepseek-flash", "DeepSeek Flash"],
    ["deepseek-ai/DeepSeek-V4", "DeepSeek V4"],
    ["kimi-k3", "Kimi K3"],
    ["minimax-m3", "MiniMax M3"],
    ["gpt-6.3-astra", "GPT 6.3 Astra"],
    ["gemini-4-hydrogen", "Gemini 4 Hydrogen"],
    ["qwen3-coder", "Qwen3 Coder"],
    ["claude-opus-5-5", "Claude Opus 5.5"],
  ])("%s", (raw, want) => expect(friendlyModel(raw)).toBe(want));
  test("empty or odd input never throws", () => {
    expect(friendlyModel(null)).toBe("Worker");
    expect(friendlyModel("")).toBe("Worker");
    expect(friendlyModel(42)).toBe("Worker");
  });
});

describe("ageText", () => {
  test("short durations as on the board", () => {
    expect(ageText(30_000)).toBe("<1m");
    expect(ageText(12 * 60_000)).toBe("12m");
    expect(ageText(95 * 60_000)).toBe("1h");
    expect(ageText(30 * 3600_000)).toBe("1d");
    expect(ageText(-5)).toBe("<1m");
  });
});

describe("statusWord", () => {
  const now = 10_000_000;
  const a = (status, since = now - 12 * 60_000) => ({ status, since });
  test("blocked needs you, done is done, working shows a duration", () => {
    expect(statusWord(a("blocked"), now, false)).toEqual({ text: "Needs You", tone: "needs" });
    expect(statusWord(a("done"), now, false)).toEqual({ text: "Done", tone: "done" });
    expect(statusWord(a("working"), now, false)).toEqual({ text: "Working 12m", tone: "working" });
    expect(statusWord(a("idle"), now, false)).toEqual({ text: "Idle 12m", tone: "idle" });
    expect(statusWord(a("unknown"), now, false)).toEqual({ text: "12m", tone: "idle" });
  });
  test("an empty account says Limit unless the agent needs you", () => {
    expect(statusWord(a("working"), now, true)).toEqual({ text: "Limit", tone: "limit" });
    expect(statusWord(a("idle"), now, true)).toEqual({ text: "Limit", tone: "limit" });
    expect(statusWord(a("blocked"), now, true).text).toBe("Needs You");
  });
  test("an unknown start gives no duration", () => {
    expect(statusWord({ status: "working", since: null }, now, false).text).toBe("Working");
  });
});

describe("quotaEmptyFor", () => {
  const acc = (name, h5, week, h5_limit = true) => ({ name, h5, week, h5_limit });
  test("1% left counts as empty, 2% does not yet", () => {
    expect([1, 2].map(p => quotaEmptyFor("agy", [acc("AGY", p, 1400)]))).toEqual([true, false]);
  });
  test("a single reported account decides", () => {
    const q = [acc("Claude", 0, 60), acc("Claude 2", null, null, null), acc("Codex", 100, 100), acc("Codex 2", null, null, null), acc("AGY", 40, 40)];
    expect(quotaEmptyFor("claude-code", q)).toBe(true);
    expect(quotaEmptyFor("codex", q)).toBe(false);
    expect(quotaEmptyFor("agy", q)).toBe(false);
  });
  test("a week of zero is empty too", () => {
    expect(quotaEmptyFor("codex", [acc("Codex", 100, 0)])).toBe(true);
  });
  test("cannot tell the two accounts apart: false unless both are empty", () => {
    const one = [acc("Codex", 0, 0), acc("Codex 2", 100, 100)];
    expect(quotaEmptyFor("codex", one)).toBe(false);
    const both = [acc("Codex", 0, 0), acc("Codex 2", 0, 100)];
    expect(quotaEmptyFor("codex", both)).toBe(true);
  });
  test("a third Codex account can still work, regardless of its display name", () => {
    const q = [acc("Codex", 0, 50), acc("Codex 2", 50, 0), { ...acc("Claude", 20, 50), agent: "codex" }];
    expect(quotaEmptyFor("codex", q)).toBe(false);
    q[2].week = 0;
    expect(quotaEmptyFor("codex", q)).toBe(true);
    expect(quotaEmptyFor("claude", q)).toBe(false);
    expect(quotaEmptyFor("antigravity", [{ agent: "agy", week: 0 }])).toBe(true);
    expect(quotaEmptyFor("other", [{ agent: "other", week: 1 }])).toBe(true);
  });
  test("unknown program or no data is false", () => {
    expect(quotaEmptyFor("opencode", [acc("Claude", 0, 0)])).toBe(false);
    expect(quotaEmptyFor("codex", [])).toBe(false);
    expect(quotaEmptyFor(null, null)).toBe(false);
    expect(quotaEmptyFor("claude-code", [acc("Claude", null, null, null)])).toBe(false);
  });
  test("no 5h limit: only the week counts", () => {
    expect(quotaEmptyFor("agy", [acc("AGY", null, 0, false)])).toBe(true);
    expect(quotaEmptyFor("agy", [acc("AGY", null, 60, false)])).toBe(false);
  });
});

describe("castInput", () => {
  test("agents and workers become the collector's list", () => {
    const agents = [{ app: "claude-code", status: "working", program: { key: "claude", name: "Claude Code" } }];
    const workers = [{ harness: "meta", model: "muse-ember-1.1", since: "2026-12-16T10:00:00Z" }];
    const q = [{ name: "Claude", h5: 0, week: 0, h5_limit: true }];
    expect(castInput(agents, workers, q)).toEqual([
      { harness: "claude-code", model: "", status: "working", quota_empty: true, kind: "agent" },
      { harness: "meta", model: "muse-ember-1.1", status: "working", quota_empty: false, kind: "worker" },
    ]);
  });
  test("falls back to the program key and unknown status", () => {
    const out = castInput([{ app: null, status: "weird", program: { key: "opencode" } }], [], []);
    expect(out[0]).toMatchObject({ harness: "opencode", status: "unknown" });
  });
  test("missing lists are fine", () => {
    expect(castInput(null, undefined, null)).toEqual([]);
  });
});

describe("quota rows", () => {
  const accounts = [null, 80, 9, 50, 1, 70, 20, 12].map((week, i) => ({ name: String(i), week }));
  const layout = { height: 705, gap: 8, panelHeight: 475, castCount: 5 };
  test("one row, five defaults and eight rows use the same spacing", () => {
    expect(quotaHeight(1)).toBe(71);
    expect(quotaPlan(undefined, layout).height).toBe(179);
    expect(quotaPlan(accounts.slice(0, 1), layout).more).toBe(0);
    expect(quotaPlan(accounts, { ...layout, height: 900 })).toEqual({ accounts, more: 0, height: 260 });
  });
  test("eight accounts leave the front row and list minimum intact", () => {
    const q = quotaPlan(accounts, layout);
    expect(q.accounts.map(a => a.name)).toEqual(["2", "3", "4", "5", "6", "7"]);
    expect(q.more).toBe(2);
    expect(q.height).toBe(233);
    expect(quotaPlan(accounts, { ...layout, height: 704 }).more).toBe(3);
    const plan = sidebarPlan({ ...layout, quotaHeight: q.height });
    expect(plan.cast.tier).toBe("front");
    expect(plan.panelMax).toBeGreaterThanOrEqual(360);
  });
  test("keeps at least three, counts the lower limit and skips absent limits", () => {
    const q = quotaRows([...accounts, { name: "low", h5: 2, week: 80 },
      { name: "weekly", h5: 0, h5_limit: false, week: 100 }], 0);
    expect(q.accounts.map(a => a.name)).toEqual(["2", "4", "low"]);
    expect(q.height).toBe(quotaHeight(4));
    expect(q.more).toBe(7);
    expect(quotaRows(accounts, quotaHeight(7)).more).toBe(2);
  });
});

describe("sidebarPlan", () => {
  const base = { height: 884, quotaHeight: 177, gap: 8 };
  test("everything fits on a tall window", () => {
    const p = sidebarPlan({ ...base, panelHeight: 475, castCount: 5 });
    expect(p.cast).toEqual({ tier: "full", height: 190 });
    expect(p.panelMax).toBeGreaterThanOrEqual(475);
  });
  test("the cast shrinks to the front row before the lists lose space", () => {
    const p = sidebarPlan({ ...base, height: 720 - 16, panelHeight: 475, castCount: 5 });
    expect(p.cast.tier).toBe("front");
    expect(p.panelMax).toBeGreaterThanOrEqual(360);
    expect(p.panelMax + p.cast.height + base.quotaHeight + 2 * base.gap).toBeLessThanOrEqual(704);
  });
  test("the cast hides when even the front row does not leave 360 px for the lists", () => {
    const p = sidebarPlan({ ...base, height: 480, panelHeight: 475, castCount: 3 });
    expect(p.cast).toBeNull();
    expect(p.panelMax).toBeGreaterThan(0);
  });
  test("a short list leaves room, so the cast stays", () => {
    const p = sidebarPlan({ ...base, height: 560, panelHeight: 120, castCount: 2 });
    expect(p.cast).not.toBeNull();
  });
  test("no characters, no cast area", () => {
    expect(sidebarPlan({ ...base, panelHeight: 100, castCount: 0 }).cast).toBeNull();
  });
  test("never negative, whatever the height", () => {
    for (const h of [0, 50, 177, 300, 1200]) {
      const p = sidebarPlan({ ...base, height: h, panelHeight: 900, castCount: 5 });
      expect(p.panelMax).toBeGreaterThanOrEqual(0);
    }
  });
});

describe("shareHeights", () => {
  test("everything fits: each list keeps its height", () => {
    expect(shareHeights([100, 200, 50], 400, 60)).toEqual([100, 200, 50]);
  });
  test("the tallest lists give way first, until they level out", () => {
    const out = shareHeights([600, 200, 100], 500, 60);
    expect(out).toEqual([200, 200, 100]);
    const tight = shareHeights([600, 400, 100], 500, 60);
    expect(tight).toEqual([200, 200, 100]);
    expect(tight.reduce((a, b) => a + b, 0)).toBe(500);
  });
  test("every list keeps at least its minimum, or its own height if shorter", () => {
    expect(shareHeights([600, 600, 40], 100, 60)).toEqual([60, 60, 40]);
  });
  test("odd budgets add up exactly", () => {
    const out = shareHeights([500, 500, 500], 701, 60);
    expect(out.reduce((a, b) => a + b, 0)).toBe(701);
    expect(Math.max(...out) - Math.min(...out)).toBeLessThanOrEqual(1);
  });
  test("no lists, no heights", () => {
    expect(shareHeights([], 300, 60)).toEqual([]);
    expect(shareHeights([100], -5, 60)).toEqual([60 > 100 ? 100 : 60]);
  });
});

describe("castTitle", () => {
  test("names the character and what she is doing", () => {
    expect(castTitle("claude", "working")).toBe("Claude, working");
    expect(castTitle("gpt", "needs")).toBe("ChatGPT, needs you");
    expect(castTitle("deepseek", "empty")).toBe("DeepSeek, out of quota");
    expect(castTitle("minimax", "sleep")).toBe("MiniMax, resting");
    expect(castTitle("nobody", "done")).toBe("Nobody, finished");
  });
});

describe("planSceneWrite", () => {
  test("nothing to write when the scene is already the wanted one", () => {
    expect(planSceneWrite('{\n  "layouts": { "chibi": { "scene": "day" } }\n}\n', "day")).toBeNull();
  });
  test("keeps the file's indentation, other keys and final newline", () => {
    const raw = '{\n    "telemetry": false,\n    "layouts": {\n        "chibi": {"follow_clock": true, "scene": "night"}\n    }\n}\n';
    const out = planSceneWrite(raw, "dawn");
    expect(out).toBe('{\n    "telemetry": false,\n    "layouts": {\n        "chibi": {\n            "follow_clock": true,\n            "scene": "dawn"\n        }\n    }\n}\n');
    expect(JSON.parse(out).telemetry).toBe(false);
  });
  test("tabs stay tabs, no final newline stays none, a one-line file stays one line", () => {
    expect(planSceneWrite('{\n\t"a": 1\n}', "day")).toBe('{\n\t"a": 1,\n\t"layouts": {\n\t\t"chibi": {\n\t\t\t"scene": "day"\n\t\t}\n\t}\n}');
    expect(planSceneWrite('{"a":1}', "day")).toBe('{"a":1,"layouts":{"chibi":{"scene":"day"}}}');
  });
  test("a missing file is created with two spaces", () => {
    expect(planSceneWrite(null, "late")).toBe('{\n  "layouts": {\n    "chibi": {\n      "scene": "late"\n    }\n  }\n}\n');
  });
  test("other layouts' choices are kept", () => {
    const out = JSON.parse(planSceneWrite('{"layouts":{"main":{"pane_gaps":"8"},"chibi":{"motion":false}}}', "sunset"));
    expect(out.layouts).toEqual({ main: { pane_gaps: "8" }, chibi: { motion: false, scene: "sunset" } });
  });
  test("a file that is not a JSON object is an error, never overwritten", () => {
    expect(() => planSceneWrite("not json", "day")).toThrow();
    expect(() => planSceneWrite("[1]", "day")).toThrow();
  });
});

test("an agent is matched by family, whatever its exact spelling", () => {
  const empty = [{ id: "w", name: "Work", agent: "claude-code", h5: 0, week: 50, h5_limit: true }];
  expect(quotaEmptyFor("claude", empty)).toBe(true);
  expect(quotaEmptyFor("codex", empty)).toBe(false);
});

describe("mergeQuota", () => {
  const acct = (name, h5, week, h5_limit = true) => ({ name, h5, week, h5_limit });
  const had = [acct("Claude", 4, 5), acct("Codex", 2, 3)];
  const gone = [acct("Claude", null, null, null), acct("Codex", 2, 3)];
  test("numbers are taken as they come", () => {
    const r = mergeQuota(had, [acct("Claude", 3, 5), acct("Codex", 2, 3)], {});
    expect(r.accounts[0].h5).toBe(3);
    expect(r.streaks).toEqual({ Claude: 0, Codex: 0 });
  });
  test("one null result keeps the old hearts, the second in a row shows Not Reported", () => {
    const one = mergeQuota(had, gone, {});
    expect(one.accounts[0]).toEqual(acct("Claude", 4, 5));
    expect(one.streaks.Claude).toBe(1);
    const two = mergeQuota(one.accounts, gone, one.streaks);
    expect(two.accounts[0]).toEqual(acct("Claude", null, null, null));
    expect(two.accounts[1].h5).toBe(2);
  });
  test("two accounts with one name keep their own hearts", () => {
    const a = { ...acct("Work", 3, 3), id: "a" }, b = { ...acct("Work", 5, 5), id: "b" };
    const out = { ...acct("Work", null, null, null), id: "a" };
    const one = mergeQuota([a, b], [out, b], {});
    expect(one.accounts).toEqual([a, b]);
    expect(mergeQuota(one.accounts, [out, b], one.streaks).accounts).toEqual([out, b]);
  });
  test("numbers in between reset the count", () => {
    const one = mergeQuota(had, gone, {});
    const back = mergeQuota(one.accounts, had, one.streaks);
    expect(back.streaks.Claude).toBe(0);
    expect(mergeQuota(back.accounts, gone, back.streaks).accounts[0].h5).toBe(4);
  });
  test("an account that never had numbers is simply Not Reported", () => {
    const r = mergeQuota([acct("Claude", null, null, null)], [acct("Claude", null, null, null)], {});
    expect(r.accounts[0].h5).toBeNull();
  });
  test("with nothing before, the first result is used", () => {
    expect(mergeQuota(null, gone, null).accounts).toEqual(gone);
  });
});

describe("frontRow", () => {
  const c = (who, pose, worker = false) => ({ who, pose, worker });
  test("keeps the needs-you characters, then the most urgent, in the collector's order", () => {
    const cast = [c("gpt", "needs"), c("claude", "sleep"), c("gemini", "working"), c("kimi", "needs", true), c("muse", "working", true)];
    expect(frontRow(cast).map(x => x.who)).toEqual(["gpt", "gemini", "kimi"]);
  });
  test("a worker that needs you stays when others do not", () => {
    const cast = [c("claude", "working"), c("gemini", "done"), c("opencode", "sleep"), c("kimi", "needs", true)];
    expect(frontRow(cast).map(x => x.who)).toEqual(["claude", "gemini", "kimi"]);
  });
  test("an empty account outranks working, working outranks done, done outranks resting", () => {
    const cast = [c("a", "sleep"), c("b", "done"), c("c", "empty"), c("d", "working")];
    expect(frontRow(cast).map(x => x.who)).toEqual(["b", "c", "d"]);
  });
  test("three or fewer come back unchanged", () => {
    const cast = [c("a", "sleep"), c("b", "needs")];
    expect(frontRow(cast)).toEqual(cast);
    expect(frontRow(null)).toEqual([]);
  });
});

describe("quotaDue: when the 5 s beat asks for quota", () => {
  const MIN = 60_000;
  const at = (min, workers) => quotaDue(1000, 1000 + min * MIN, true, workers);
  test("never while the window is hidden", () => expect(quotaDue(0, 100 * MIN, false, true)).toBe(false));
  test("when nothing was asked yet", () => expect(quotaDue(0, 1000, true, false)).toBe(true));
  test("every 5 minutes", () => expect([at(4.9, false), at(5, false)]).toEqual([false, true]));
  test("every 2 minutes while workers run", () => expect([at(1.9, true), at(2, true)]).toEqual([false, true]));
  test("a clock set back counts as old", () => expect(quotaDue(10 * MIN, MIN, true, false)).toBe(true));
});
