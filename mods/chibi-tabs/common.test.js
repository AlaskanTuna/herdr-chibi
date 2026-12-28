import { describe, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { folderText, paneLabels, seenPane, fixtureTabStatus, splitDirection, paneBox, cellHeight, fallbackCellHeight, FRAME } from "./common.js";

// The window the board is drawn at, 1440 x 900: the pane area is 1176 x 838 px and a lone pane shows 42 rows.
const AREA = { width: 1176, height: 838 };
const GAP = 8;

describe("copies", () => {
  test("the other mod's copies of common.js and env.js are identical", () => {
    const other = import.meta.dir.endsWith("chibi-tabs") ? "chibi-head" : "chibi-tabs";
    for (const f of ["common.js", "env.js"]) {
      expect(readFileSync(`${import.meta.dir}/../${other}/${f}`, "utf8")).toBe(readFileSync(`${import.meta.dir}/${f}`, "utf8"));
    }
  });
});

describe("paneLabels", () => {
  const home = "/home/user";
  test("an agent shows its name and task", () => {
    const l = paneLabels({ program: { name: "Claude Code", agent: true }, title: "", name: null, cwd: "/home/user/x", terminal: "t3" }, { tabName: "Upload Retry", tabNamed: true }, home);
    expect(l).toEqual({ name: "Claude Code", detail: "Upload Retry", shell: false });
  });
  test("a pane name the person gave is the task", () => {
    const l = paneLabels({ program: { name: "Codex", agent: true }, name: "Migration Review", title: "x", terminal: "t3" }, { tabName: "1", tabNamed: false }, home);
    expect(l.detail).toBe("Migration Review");
  });
  test("a live agent title is the task when the tab is not named", () => {
    const l = paneLabels({ program: { name: "Claude Code", agent: true }, name: null, title: "✳ Fix Login Bug", terminal: "t3" }, { tabName: "2", tabNamed: false }, home);
    expect(l.detail).toBe("Fix Login Bug");
  });
  test("a numbered tab and an empty title give no task", () => {
    const l = paneLabels({ program: { name: "Claude Code", agent: true }, name: null, title: "", terminal: "t3" }, { tabName: "2", tabNamed: false }, home);
    expect(l.detail).toBe("");
  });
  test("a plain shell shows program and folder", () => {
    const l = paneLabels({ program: { name: "bash", shell: true }, cwd: "/home/user/CS/herdr-chibi", terminal: "t3", title: "" }, { tabName: "1", tabNamed: false }, home);
    expect(l).toEqual({ name: "bash", detail: "~/CS/herdr-chibi", shell: true });
  });
  test("a mod pane shows its title", () => {
    const l = paneLabels({ terminal: null, mod: "files", title: "files", program: undefined }, { tabName: "1" }, home);
    expect(l.name).toBe("files");
  });
});

describe("folderText", () => {
  test("home becomes a tilde", () => {
    expect(folderText("/home/user", "/home/user")).toBe("~");
    expect(folderText("/home/user/a/b", "/home/user")).toBe("~/a/b");
    expect(folderText("/etc", "/home/user")).toBe("/etc");
    expect(folderText(null, "/home/user")).toBe("");
  });
});


describe("seenPane", () => {
  const tabs = [{ id: "tb1", index: 1 }, { id: "tb2", index: 2 }];
  const all = [
    { pane: "p1", tab: "tb1", terminal: "t1", program: { name: "bash", shell: true }, status: null },
    { pane: "p2", tab: "tb1", terminal: "t2", program: { name: "bash", shell: true }, status: null },
    { pane: "p3", tab: "tb2", terminal: "t3", program: { name: "bash", shell: true }, status: null },
    { pane: "pm", tab: "tb1", terminal: null, mod: "files", program: undefined },
  ];
  const fixture = { heads: { 1: [
    { name: "Claude Code", task: "Upload Retry", status: "working", app: "claude-code", model: "claude-opus-5-5", context_pct: 52, tps: 103, workers: 3 },
    { name: "Codex", task: "Migration Review", status: "blocked", app: "codex", model: "gpt-6.3-astra", context_pct: 31 },
  ] } };
  test("without a fixture the pane is untouched", () => {
    expect(seenPane(all[0], all, tabs, null)).toEqual({ pane: all[0], data: null });
  });
  test("a fixture entry turns the nth shell of the tab into an agent", () => {
    const a = seenPane(all[0], all, tabs, fixture);
    expect(a.pane).toMatchObject({ status: "working", name: "Upload Retry", program: { name: "Claude Code", agent: true, shell: false } });
    expect(a.data).toEqual({ model: "claude-opus-5-5", context_pct: 52, tps: 103, workers: 3 });
    const b = seenPane(all[1], all, tabs, fixture);
    expect(b.pane.status).toBe("blocked");
    expect(b.data).toEqual({ model: "gpt-6.3-astra", context_pct: 31, tps: null, workers: null });
  });
  test("other tabs, extra panes and mod panes stay as they are", () => {
    expect(seenPane(all[2], all, tabs, fixture).data).toBeNull();
    expect(seenPane(all[3], all, tabs, fixture).data).toBeNull();
  });
});

describe("fixtureTabStatus", () => {
  const f = { heads: { 1: [{ status: "working" }, { status: "blocked" }], 2: [{ status: "idle" }], 3: [{ status: null }] } };
  test("the most urgent status of the tab's entries", () => {
    expect(fixtureTabStatus(f, { index: 1 })).toBe("blocked");
    expect(fixtureTabStatus(f, { index: 2 })).toBe("idle");
    expect(fixtureTabStatus(f, { index: 3 })).toBeNull();
  });
  test("no entry means undefined, so the real status stays", () => {
    expect(fixtureTabStatus(f, { index: 4 })).toBeUndefined();
    expect(fixtureTabStatus(null, { index: 1 })).toBeUndefined();
  });
});

describe("splitDirection", () => {
  test("a box wider than tall splits right, a taller one splits down", () => {
    expect(splitDirection({ width: 1176, height: 838 })).toBe("right");
    expect(splitDirection({ width: 584, height: 838 })).toBe("down");
    expect(splitDirection({ width: 584, height: 415 })).toBe("right");
    expect(splitDirection({ width: 500, height: 500 })).toBe("right");
  });
  test("unknown or empty sizes split right", () => {
    for (const b of [null, undefined, {}, { width: 0, height: 0 }, { width: 400, height: null }, { width: NaN, height: 300 }]) expect(splitDirection(b)).toBe("right");
  });
});

describe("the size of a pane in pixels", () => {
  test("the cell height comes from a lone pane: the area less the frame, over its rows", () => {
    const ch = cellHeight({ areaHeight: AREA.height, rows: 42 });
    expect(ch).toBeCloseTo((838 - FRAME) / 42, 5);
    expect(paneBox({ width: AREA.width, rows: 42, ch }).height).toBeCloseTo(838, 5);
  });
  test("bad numbers give no cell height", () => {
    expect(cellHeight({ areaHeight: 838, rows: 0 })).toBeNull();
    expect(cellHeight({ areaHeight: null, rows: 42 })).toBeNull();
    expect(cellHeight({ areaHeight: 40, rows: 10 })).toBeNull();
  });
  test("before any lone pane was seen the font size gives a cell height", () => {
    expect(fallbackCellHeight(14)).toBeCloseTo(18.67, 1);
    expect(fallbackCellHeight(undefined)).toBeGreaterThan(10);
  });
  test("a pane with no rows has no box", () => {
    expect(paneBox({ width: 500, rows: null, ch: 18 })).toBeNull();
    expect(paneBox({ width: 500, rows: 20, ch: null })).toBeNull();
  });
});

describe("plus on the real window sizes", () => {
  // Rows a pane of a given height shows; the same cell height as the lone pane.
  const rowsFor = (height, ch) => Math.floor((height - FRAME) / ch);
  const decide = (width, height, ch) => splitDirection(paneBox({ width, rows: rowsFor(height, ch), ch }));

  test("on 1440x900 the lone pane always opens beside", () => {
    const ch = cellHeight({ areaHeight: AREA.height, rows: 42 });
    for (let i = 0; i < 10; i++) expect(decide(AREA.width, AREA.height, ch)).toBe("right");
  });
  test("after a window resize the new pixel sizes decide, not the old rows", () => {
    // 1280x720: area 1016 x 658, 32 rows. Same font, so the same cell height.
    const ch = cellHeight({ areaHeight: AREA.height, rows: 42 });
    expect(decide(1016, 658, ch)).toBe("right");
    // a tall narrow window still splits down
    expect(decide(520, 838, ch)).toBe("down");
  });
  test("three panes look like the board: left full height, right split top and bottom", () => {
    const ch = cellHeight({ areaHeight: AREA.height, rows: 42 });
    const first = decide(AREA.width, AREA.height, ch);               // the lone pane
    expect(first).toBe("right");
    const right = { width: (AREA.width - GAP) / 2, height: AREA.height }; // the new pane takes focus
    expect(decide(right.width, right.height, ch)).toBe("down");
    const bottomRight = { width: right.width, height: (right.height - GAP) / 2 };
    expect(decide(bottomRight.width, bottomRight.height, ch)).toBe("right"); // a fourth splits beside
  });
});
