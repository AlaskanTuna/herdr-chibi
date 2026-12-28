import { describe, expect, test } from "bun:test";
import {
  closeAsk, minusPlan, confirmPlan, askText, popupAt,
  nextOverlayAction, tabMark, minusVisible, isRepeat,
} from "./logic.js";
import { SplitQueue, headMayAct, markSplit, splitStep } from "./common.js";


describe("closeAsk", () => {
  test("a working or blocked agent asks first", () => {
    expect(closeAsk({ status: "working", name: "Claude Code", task: "Upload Retry" })).toEqual({ status: "working", name: "Claude Code", task: "Upload Retry" });
    expect(closeAsk({ status: "blocked", name: "Codex", task: "" })).toEqual({ status: "blocked", name: "Codex", task: null });
  });
  test("every other status closes at once", () => {
    for (const status of [null, undefined, "idle", "done", "unknown", "error"]) expect(closeAsk({ status, name: "x" })).toBeNull();
    expect(closeAsk(null)).toBeNull();
  });
});

describe("minusPlan", () => {
  const tab = n => n;
  const shell = { pane: "p1", terminal: "t1", status: null, program: { name: "bash", shell: true, agent: false } };
  const agent = status => ({ pane: "p2", terminal: "t2", status, program: { name: "Claude Code", agent: true } });
  test("an idle shell closes at once", () => {
    expect(minusPlan({ pane: shell, tabPanes: tab(2), name: "bash", task: "~" })).toEqual({ kind: "close", pane: "p1" });
  });
  test("a working agent asks, naming agent and task, and fixes the pane", () => {
    const plan = minusPlan({ pane: agent("working"), tabPanes: tab(3), name: "Claude Code", task: "Upload Retry" });
    expect(plan).toEqual({ kind: "ask", ask: { status: "working", name: "Claude Code", task: "Upload Retry", pane: "p2" } });
  });
  test("a blocked agent asks; idle and finished agents close at once", () => {
    expect(minusPlan({ pane: agent("blocked"), tabPanes: 2, name: "Codex", task: "" }).kind).toBe("ask");
    expect(minusPlan({ pane: agent("idle"), tabPanes: 2, name: "Codex", task: "" }).kind).toBe("close");
    expect(minusPlan({ pane: agent("done"), tabPanes: 2, name: "Codex", task: "" }).kind).toBe("close");
  });
  test("the last pane of a tab and no pane do nothing", () => {
    expect(minusPlan({ pane: agent("working"), tabPanes: 1, name: "x", task: "" })).toEqual({ kind: "none" });
    expect(minusPlan({ pane: null, tabPanes: 3, name: "x", task: "" })).toEqual({ kind: "none" });
  });
});

describe("confirmPlan", () => {
  const panes = [
    { pane: "p1", tab: "tb1" }, { pane: "p2", tab: "tb1" }, { pane: "p3", tab: "tb2" },
  ];
  test("closes a pane that is still there with a neighbour", () => {
    expect(confirmPlan({ pane: "p2", panes })).toBe("close");
  });
  test("a pane that is gone only closes the question", () => {
    expect(confirmPlan({ pane: "p9", panes })).toBe("skip");
  });
  test("the last pane of its tab only closes the question", () => {
    expect(confirmPlan({ pane: "p3", panes })).toBe("skip");
    expect(confirmPlan({ pane: "p1", panes: [panes[0]] })).toBe("skip");
  });
});

describe("isRepeat", () => {
  test("a second press inside half a second is part of a double-click", () => {
    expect(isRepeat({ last: 1000, now: 1200 })).toBe(true);
    expect(isRepeat({ last: 1000, now: 1500 })).toBe(false);
    expect(isRepeat({ last: 0, now: 100 })).toBe(false);
  });
});

describe("askText", () => {
  test("names the agent and the task", () => {
    const t = askText({ status: "working", name: "Claude Code", task: "Upload Retry" });
    expect(t.title).toBe("Close This Pane?");
    expect(t.body).toContain("Claude Code");
    expect(t.body).toContain("Upload Retry");
    expect(t.body).toContain("working");
    expect(t.cancel).toBe("Cancel");
    expect(t.confirm).toBe("Close Pane");
  });
  test("blocked says it waits for you; no task is left out", () => {
    const t = askText({ status: "blocked", name: "Codex", task: null });
    expect(t.body).toContain("waiting for you");
    expect(t.body).not.toContain("null");
  });
});

describe("popupAt", () => {
  test("the right edge of the panel meets the right edge of the bar, under it", () => {
    expect(popupAt({ barRight: 1432, barBottom: 54, width: 640, gap: 6 })).toEqual({ x: 792, y: 60 });
  });
  test("never goes left of the margin", () => {
    expect(popupAt({ barRight: 300, barBottom: 54, width: 640, gap: 6 }).x).toBe(8);
  });
});

describe("nextOverlayAction", () => {
  test("opening, then pressing the same button again closes it", () => {
    expect(nextOverlayAction({ open: null, pressed: "stats" })).toEqual({ close: null, open: "stats" });
    expect(nextOverlayAction({ open: "stats", pressed: "stats" })).toEqual({ close: "stats", open: null });
  });
  test("the other button replaces the open panel", () => {
    expect(nextOverlayAction({ open: "stats", pressed: "rest" })).toEqual({ close: "stats", open: "rest" });
  });
});

describe("tabMark", () => {
  test("blocked is pink, working teal, done mint, others hollow", () => {
    expect(tabMark("blocked")).toEqual({ tone: "pk", hollow: false });
    expect(tabMark("working")).toEqual({ tone: "ok", hollow: false });
    expect(tabMark("done")).toEqual({ tone: "mt", hollow: false });
    expect(tabMark("idle")).toEqual({ tone: "mu", hollow: true });
    expect(tabMark(null)).toEqual({ tone: "mu", hollow: true });
  });
});

describe("minusVisible", () => {
  test("only with two or more panes", () => {
    expect(minusVisible({ panes: 1 })).toBe(false);
    expect(minusVisible({ panes: 2 })).toBe(true);
    expect(minusVisible({ panes: 4 })).toBe(true);
    expect(minusVisible(null)).toBe(false);
    expect(minusVisible({ panes: 0 })).toBe(false);
  });
});


describe("markSplit and headMayAct", () => {
  test("one entry per click, only the newest eight kept", () => {
    let acks = {};
    for (let i = 1; i <= 10; i++) acks = markSplit(acks, String(i), "head");
    expect(Object.keys(acks)).toEqual(["3", "4", "5", "6", "7", "8", "9", "10"]);
  });
  test("a header must not split for a click the bar already split for", () => {
    const acks = markSplit(markSplit({}, "1", "bar"), "2", "head");
    expect(headMayAct({ acks, id: "1" })).toBe(false);
    expect(headMayAct({ acks, id: "2" })).toBe(true);
    expect(headMayAct({ acks, id: "3" })).toBe(true);
    expect(headMayAct({ acks: null, id: "3" })).toBe(true);
  });
});

describe("splitStep", () => {
  const base = { ack: null, elapsed: 0, before: 1, count: 1 };
  test("done as soon as the tab has one more pane", () => {
    expect(splitStep({ ...base, count: 2, elapsed: 10 })).toBe("done");
  });
  test("wait for the header; fall back after 400 ms; give up after 2 s", () => {
    expect(splitStep({ ...base, elapsed: 399 })).toBe("wait");
    expect(splitStep({ ...base, elapsed: 400 })).toBe("fallback");
    expect(splitStep({ ...base, elapsed: 2000 })).toBe("giveup");
  });
  test("once somebody is splitting, only wait for the pane", () => {
    expect(splitStep({ ...base, ack: "head", elapsed: 1500 })).toBe("wait");
    expect(splitStep({ ...base, ack: "bar", elapsed: 450 })).toBe("wait");
  });
});

// A small world with a virtual clock: the real SplitQueue runs against fake panes and a fake header.
function world(modes) { // modes[i]: how the header treats click i: "quick" (20 ms), "late" (700 ms) or "never"
  let t = 0, panes = 1, acks = {}, splits = 0, sent = 0, seq = 0;
  const events = [];
  const later = (ms, fn) => events.push({ at: t + ms, seq: seq++, fn });
  const log = [];
  const doSplit = () => { splits++; later(30, () => { panes++; }); };
  const env = {
    now: () => t, later, paneCount: () => panes, acks: () => acks,
    mark: (id, by) => { acks = markSplit(acks, id, by); },
    fallbackSplit: doSplit,
    send: id => {
      const mode = modes[sent++] ?? "quick";
      log.push({ id, panesWhenSent: panes });
      const delay = { quick: 20, late: 700 }[mode];
      if (delay == null) return;
      later(delay, () => { if (!headMayAct({ acks, id })) return; acks = markSplit(acks, id, "head"); doSplit(); });
    },
  };
  const queue = new SplitQueue(env);
  const run = () => {
    while (events.length) {
      events.sort((a, b) => a.at - b.at || a.seq - b.seq);
      const e = events.shift(); t = e.at; e.fn();
    }
  };
  const click = at => later(at, () => queue.press());
  return { click, run, get splits() { return splits; }, get panes() { return panes; }, log };
}

describe("SplitQueue: n clicks give exactly n splits, whoever answers", () => {
  for (const mode of ["quick", "late", "never"]) {
    for (const [name, times] of [["one click", [0]], ["a double click", [0, 50]], ["a triple click", [0, 50, 100]]]) {
      test(`${name}, header ${mode}`, () => {
        const w = world(times.map(() => mode));
        times.forEach(at => w.click(at));
        w.run();
        expect(w.splits).toBe(times.length);
        expect(w.panes).toBe(1 + times.length);
        // each split starts only after the one before has made its pane: it sees the new sizes
        w.log.forEach((entry, i) => expect(entry.panesWhenSent).toBe(1 + i));
      });
    }
  }
  test("clicks mixed: answers, answers late, never answers", () => {
    const w = world(["quick", "late", "never"]);
    [0, 30, 60].forEach(at => w.click(at));
    w.run();
    expect(w.splits).toBe(3);
    expect(w.panes).toBe(4);
  });
  test("a split that never makes a pane is given up after 2 s and the next click still runs", () => {
    let panes = 1, sends = 0, t = 0; const events = []; let acks = {};
    const later = (ms, fn) => events.push({ at: t + ms, fn });
    const q = new SplitQueue({ now: () => t, later, paneCount: () => panes, acks: () => acks, mark: (id, by) => { acks = markSplit(acks, id, by); },
      fallbackSplit: () => {}, send: () => { sends++; } });
    q.press(); q.press();
    while (events.length) { events.sort((a, b) => a.at - b.at); const e = events.shift(); t = e.at; e.fn(); if (t > 10_000) break; }
    expect(sends).toBe(2);
  });
});
