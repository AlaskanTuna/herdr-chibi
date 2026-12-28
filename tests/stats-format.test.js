import { describe, expect, test } from "bun:test";
import {
  NOT_REPORTED, costCell, durationText, figuresLoading, figuresOf, friendlyName, noteFor, paidText, rowModels, runsText, shortCount, sinceText, tabTerminals, titleOf, unambiguousSessions,
} from "../mods/chibi-stats/format.js";
import { ambiguousSessions } from "../mods/chibi-sidebar/workers.js";

describe("numbers", () => {
  test("token counts as the board writes them", () => {
    expect(shortCount(212_000)).toBe("212k");
    expect(shortCount(12_345)).toBe("12k");
    expect(shortCount(1_200_000)).toBe("1.2M");
    expect(shortCount(4_700_000)).toBe("4.7M");
    expect(shortCount(764_000)).toBe("764k");
    expect(shortCount(950)).toBe("950");
    expect(shortCount(1_200)).toBe("1.2k");
    expect(shortCount(0)).toBe("0");
    expect(shortCount(999_999)).toBe("1M");
  });

  test("a missing number is Not Reported, never zero", () => {
    expect(shortCount(null)).toBe(NOT_REPORTED);
    expect(shortCount(undefined)).toBe(NOT_REPORTED);
    expect(shortCount("12")).toBe(NOT_REPORTED);
    expect(durationText(null)).toBe(NOT_REPORTED);
    expect(NOT_REPORTED).toBe("Not Reported");
  });

  test("durations", () => {
    expect(durationText(9)).toBe("9s");
    expect(durationText(59.6)).toBe("1m");
    expect(durationText(300)).toBe("5m");
    expect(durationText(1200)).toBe("20m");
    expect(durationText(2 * 3600 + 41 * 60)).toBe("2h 41m");
    expect(durationText(3 * 3600)).toBe("3h");
    expect(durationText(0)).toBe("0s");
  });

  test("money: cents, tiny amounts, plan, missing", () => {
    expect(costCell(0.17)).toEqual({ text: "$0.17", tone: "paid" });
    expect(costCell(0.002)).toEqual({ text: "$0.002", tone: "paid" });
    expect(costCell(0.00049).text).toBe("$0.00049");
    expect(costCell(1234.5).text).toBe("$1,234.50");
    expect(costCell(0).text).toBe("$0.00");
    expect(costCell(999.999).text).toBe("$1,000.00");
    expect(costCell(1234567.891).text).toBe("$1,234,567.89");
    expect(costCell("Plan")).toEqual({ text: "Plan", tone: "plan" });
    expect(costCell(null)).toEqual({ text: "Not Reported", tone: "missing" });
  });

  test("paid total: plus sign and a note when some costs are not reported", () => {
    expect(paidText(3.33, true)).toEqual({ text: "$3.33+", note: "Some Costs Not Reported" });
    expect(paidText(3.33, false)).toEqual({ text: "$3.33", note: null });
    expect(paidText(0, false)).toEqual({ text: "$0.00", note: null });
    expect(paidText(null, false)).toEqual({ text: "Not Reported", note: null });
    expect(paidText(null, true)).toEqual({ text: "Not Reported", note: null });
  });
});

describe("names and runs", () => {
  test("friendly agent names", () => {
    expect(friendlyName("muse-ember-1.1", "muse")).toBe("Muse Ember 1.1");
    expect(friendlyName("gpt-6-luna", "gpt")).toBe("Codex GPT-6 Luna");
    expect(friendlyName("gemini-4-hydrogen", "gemini")).toBe("AGY Gemini 4 Hydrogen");
    expect(friendlyName("deepseek-ai/DeepSeek-V4-Flash", "deepseek")).toBe("DeepSeek V4 Flash");
    expect(friendlyName("glm-5.3", "glm")).toBe("GLM 5.3");
    expect(friendlyName("claude-haiku-4-5-20251001", "claude")).toBe("Claude Haiku 4.5");
    expect(friendlyName("Claude Code", "claude")).toBe("Claude Code");
    expect(friendlyName("Codex", "gpt")).toBe("Codex");
    expect(friendlyName(null, null)).toBe("Unknown");
    expect(friendlyName("", "kimi")).toBe("Unknown");
  });

  test("runs and failed runs", () => {
    expect(runsText({ runs: null, failed: null })).toBe("This Chat");
    expect(runsText({ runs: 1, failed: 0 })).toBe("1 Run");
    expect(runsText({ runs: 7, failed: 0 })).toBe("7 Runs");
    expect(runsText({ runs: 4, failed: 2 })).toBe("4 Runs, 2 Failed");
    expect(runsText({ runs: 2, failed: 1 })).toBe("2 Runs, 1 Failed");
    expect(runsText({ runs: 1, failed: 1 })).toBe("1 Run, 1 Failed");
  });
});

const DATA = {
  runs: 13, new_tokens: 1_600_000, cache_pct: 89, paid_usd: 0.17, paid_partial: false,
  rows: [
    { who: "claude", name: "Claude Code", runs: null, failed: null, seconds: 9660, new_tokens: 212_000, cached: 4_700_000, cost: "Plan" },
    { who: "muse", name: "muse-ember-1.1", runs: 7, failed: 0, seconds: 1200, new_tokens: 1_200_000, cached: 7_500_000, cost: 0.17 },
    { who: "gpt", name: "gpt-6-luna", runs: 4, failed: 2, seconds: 300, new_tokens: 212_000, cached: 764_000, cost: "Plan" },
    { who: "gemini", name: "gemini-4-hydrogen", runs: 1, failed: 0, seconds: 300, new_tokens: null, cached: null, cost: "Plan" },
    { who: "deepseek", name: "deepseek-v4-flash", runs: 1, failed: 0, seconds: 9, new_tokens: 12_000, cached: 12_000, cost: 0.002 },
  ],
};

describe("the panel's figures and rows", () => {
  test("four figures", () => {
    expect(figuresOf(DATA)).toEqual([
      { value: "13", label: "Worker Runs", tone: "plain", note: null },
      { value: "1.6M", label: "New Tokens", tone: "plain", note: null },
      { value: "89%", label: "Read From Cache", tone: "cache", note: null },
      { value: "$0.17", label: "Paid", tone: "paid", note: null },
    ]);
  });

  test("a figure with no data says so", () => {
    const f = figuresOf({ runs: null, new_tokens: null, cache_pct: null, paid_usd: null, paid_partial: null, rows: [] });
    expect(f.map(x => x.value)).toEqual(["Not Reported", "Not Reported", "Not Reported", "Not Reported"]);
    expect(f.every(x => x.tone === "missing")).toBe(true);
  });

  test("while loading the figures say Loading, never zero or Not Reported", () => {
    expect(figuresLoading().map(f => f.value)).toEqual(["Loading", "Loading", "Loading", "Loading"]);
    expect(figuresLoading().map(f => f.label)).toEqual(["Worker Runs", "New Tokens", "Read From Cache", "Paid"]);
  });

  test("a paid total with missing costs", () => {
    const f = figuresOf({ ...DATA, paid_usd: 3.33, paid_partial: true });
    expect(f[3]).toEqual({ value: "$3.33+", label: "Paid", tone: "paid", note: "Some Costs Not Reported" });
  });

  test("rows keep the collector's order and read like the board", () => {
    const rows = rowModels(DATA);
    expect(rows.map(r => r.name)).toEqual(["Claude Code", "Muse Ember 1.1", "Codex GPT-6 Luna", "AGY Gemini 4 Hydrogen", "DeepSeek V4 Flash"]);
    expect(rows[0]).toMatchObject({ who: "claude", sub: "This Chat", time: "2h 41m", newTokens: "212k", cached: "4.7M", cost: { text: "Plan", tone: "plan" }, tokensMissing: false });
    expect(rows[2].sub).toBe("4 Runs, 2 Failed");
    expect(rows[4].cost).toEqual({ text: "$0.002", tone: "paid" });
  });

  test("a row with no token numbers shows Not Reported once", () => {
    const row = rowModels(DATA)[3];
    expect(row).toMatchObject({ tokensMissing: true, newTokens: "Not Reported", cached: "Not Reported" });
  });

  test("only one of the two missing is shown in its own column", () => {
    const row = rowModels({ rows: [{ who: "gpt", name: "gpt-6", runs: 1, failed: 0, seconds: 5, new_tokens: 100, cached: null, cost: null }] })[0];
    expect(row).toMatchObject({ tokensMissing: false, newTokens: "100", cached: "Not Reported", cost: { text: "Not Reported", tone: "missing" } });
  });

  test("a row with an unknown character still has a name", () => {
    expect(rowModels({ rows: [{ who: null, name: "Unknown", runs: 1, failed: 0, seconds: 1, new_tokens: 1, cached: 1, cost: null }] })[0].who).toBe(null);
  });
});

describe("title, since and notes", () => {
  const now = new Date(2026, 11, 16, 15, 0).getTime();
  test("since: time today, yesterday, or a date", () => {
    expect(sinceText(new Date(2026, 11, 16, 0, 25).getTime(), now)).toBe("12:25 AM");
    expect(sinceText(new Date(2026, 11, 15, 23, 5).getTime(), now)).toBe("Yesterday 11:05 PM");
    expect(sinceText(new Date(2026, 11, 14, 15, 5).getTime(), now)).toBe("Dec 14, 3:05 PM");
    expect(sinceText(new Date(2025, 10, 3, 9, 0).getTime(), now)).toBe("Nov 3, 2025, 9:00 AM");
  });

  test("subtitle names the tab; an unnamed tab is Tab N", () => {
    const since = new Date(2026, 11, 16, 0, 25).getTime();
    expect(titleOf("Herdr Design", since, now)).toBe("Herdr Design, Since 12:25 AM");
    expect(titleOf("2", since, now)).toBe("Tab 2, Since 12:25 AM");
    expect(titleOf("", since, now)).toBe("Since 12:25 AM");
  });

  test("note for agents whose session id was not found", () => {
    expect(noteFor([])).toBe(null);
    expect(noteFor(undefined)).toBe(null);
    expect(noteFor(["Codex"])).toBe("Could not find the session of Codex, so its work is not counted.");
    expect(noteFor(["Codex", "Codex", "AGY"])).toBe("Could not find the sessions of Codex (2) and AGY, so their work is not counted.");
  });
});

describe("tabTerminals: the terminals of a tab, for the collector", () => {
  const panes = [
    { pane: "p1", tab: "tb1", terminal: "t1" },
    { pane: "p2", tab: "tb1", terminal: "t2" },
    { pane: "p3", tab: "tb1", terminal: null }, // a mod pane
    { pane: "p4", tab: "tb2", terminal: "t3" },
    { pane: "p5", tab: "tb1", terminal: "box/t1" }, // another machine
  ];
  const terms = [{ address: "t1", created_ms: 100 }, { address: "t2", created_ms: 200 }, { address: "t3", created_ms: 300 }, { address: "box/t1", created_ms: 1 }];
  test("address and start time of each local terminal in the tab", () => {
    expect(tabTerminals("tb1", panes, terms)).toBe("t1:100,t2:200");
  });
  test("a terminal with no known start time is left out", () => {
    expect(tabTerminals("tb1", panes, [{ address: "t1" }, { address: "t2", created_ms: 5 }])).toBe("t2:5");
  });
  test("nothing known gives an empty text", () => {
    expect(tabTerminals("nope", panes, terms)).toBe("");
    expect(tabTerminals("tb1", null, null)).toBe("");
  });
});

describe("unambiguousSessions: Tab Stats leaves out a session that two panes hold, as the list does", () => {
  test("drops ids held by two or more local terminals", () => {
    expect(unambiguousSessions(["s-1", "s-2", "s-3"], { t1: ["s-1", "s-2"], t2: ["s-2"], "box/t1": ["s-3", "s-1"] })).toEqual(["s-1", "s-3"]);
  });
  test("no map: nothing dropped", () => {
    expect(unambiguousSessions(["a", "b"], null)).toEqual(["a", "b"]);
    expect(unambiguousSessions([], { t1: ["a"] })).toEqual([]);
  });
  test("the same ids are unsure here and in the sidebar", () => {
    const maps = [{ t1: ["a", "b"], t2: ["b", "c"] }, { t1: ["a"], t2: ["a"], t3: ["a"] }, {}, null, { t1: ["x", "x"], "m/t2": ["x"] }];
    for (const m of maps) {
      const ids = ["a", "b", "c", "x"];
      const sidebar = ambiguousSessions(m);
      expect(unambiguousSessions(ids, m)).toEqual(ids.filter(i => !sidebar.has(i)));
    }
  });
});
