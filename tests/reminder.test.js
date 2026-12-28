import { describe, expect, test } from "bun:test";
import { countdown, minutesText, reminderCopy } from "../mods/chibi-reminder/logic.js";
import { characterFor, pickAgent, waitingLine } from "../mods/chibi-rest/choose.js";
import { breakClock } from "../mods/chibi-rest/timer.js";

describe("character of the agent in use", () => {
  test("by harness", () => {
    expect(characterFor({ app: "claude-code" })).toBe("claude");
    expect(characterFor({ app: "codex" })).toBe("gpt");
    expect(characterFor({ app: "agy" })).toBe("gemini");
    expect(characterFor({ app: "antigravity" })).toBe("gemini");
    expect(characterFor({ app: "opencode" })).toBe("opencode");
    expect(characterFor({ app: null, program: { key: "claude" } })).toBe("claude");
  });

  test("an unknown or missing agent gets the default character", () => {
    expect(characterFor({ app: "omp" })).toBe("claude");
    expect(characterFor(null)).toBe("claude");
  });

  test("the agent in use: the focused one, else the one that changed last", () => {
    const list = [{ address: "t1", seq: 3, focused: false }, { address: "t2", seq: 9, focused: false }, { address: "t3", seq: 1, focused: true }];
    expect(pickAgent(list, null).address).toBe("t3");
    expect(pickAgent(list.map(a => ({ ...a, focused: false })), null).address).toBe("t2");
    expect(pickAgent(list, { agent: "t1" }).address).toBe("t1");
    expect(pickAgent([], null)).toBe(null);
  });
});

describe("words", () => {
  test("minutes", () => {
    expect(minutesText(50)).toBe("50 Minutes");
    expect(minutesText(1)).toBe("1 Minute");
    expect(minutesText(60)).toBe("1 Hour");
    expect(minutesText(65)).toBe("1 Hour 5 Minutes");
    expect(minutesText(130)).toBe("2 Hours 10 Minutes");
  });

  test("the stretch reminder reads like the board", () => {
    expect(reminderCopy("stretch", 50)).toEqual({
      title: "Time For A Stretch?", line: "You Have Been Working For 50 Minutes", sub: "Your agents keep going while you rest.",
      primary: "Start 5 Min Break", secondary: "Ask Me In 15 Min", pose: "needs",
    });
  });

  test("the wind down", () => {
    expect(reminderCopy("windDown", 80)).toEqual({
      title: "It Is Getting Late", line: null, sub: "Your agents can finish without you.", primary: "Wrap Up", secondary: "Not Yet", pose: "sleep",
    });
  });

  test("no health claims, streaks or guilt in any text", () => {
    const all = JSON.stringify([reminderCopy("stretch", 90), reminderCopy("windDown", 90)]).toLowerCase();
    for (const bad of ["health", "streak", "should", "must", "lazy", "overwork", "eyes", "posture", "sleep better"]) expect(all.includes(bad)).toBe(false);
  });

  test("the break names a waiting agent", () => {
    expect(waitingLine([{ status: "blocked", program: { name: "Codex" } }, { status: "working", program: { name: "Claude Code" } }])).toBe("Codex is waiting, and it can wait.");
    expect(waitingLine([{ status: "working", program: { name: "Claude Code" } }])).toBe(null);
    expect(waitingLine([])).toBe(null);
    expect(waitingLine([{ status: "blocked", app: "pi" }])).toBe("An agent is waiting, and it can wait.");
  });
});

describe("the break countdown", () => {
  test("counts down from 5:00 to 0:00", () => {
    expect(countdown(1000, 1000)).toEqual({ remaining: 300, text: "5:00", done: false });
    expect(countdown(1000, 1000 + 28_000).text).toBe("4:32");
    expect(countdown(1000, 1000 + 300_000)).toEqual({ remaining: 0, text: "0:00", done: true });
  });

  test("agrees with the host's clock in every second, and when the clock jumps", () => {
    const start = 1_700_000_000_000;
    for (let ms = -400_000; ms <= 700_000; ms += 777) expect(countdown(start, start + ms)).toEqual(breakClock(start, start + ms));
  });
});
