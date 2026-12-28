// The app wires `tooltip` on a div, h_flex, v_flex and Button only; on anything else it warns on every draw ("tooltip is
// not wired on a image", 8,295 times in 49 minutes of the live session). A render must put none on an image or svg.
import { beforeEach, describe, expect, test } from "bun:test";
import { api, fakeCx, resetApi, settle } from "./helpers/herdr-stub.js";

const { default: ChibiSidebar } = await import("../mods/chibi-sidebar/main.js");

const unwired = () => api.elements.filter(e => e.method === "tooltip" && !["div", "h_flex", "v_flex"].includes(e.kind));
beforeEach(() => resetApi());

describe("sidebar", () => {
  test("the cast carries its tooltips on a wrapper, not on the picture", async () => {
    api.agents = [{ address: "a1", pane: "p1", status: "working", app: "claude-code", program: { key: "claude", name: "Claude Code" }, since: Date.now() - 60_000, tab: "t1", model: "m" }];
    api.spaces = [{ id: "s1", name: "S", active: true, tabs: [{ id: "t1", name: "T", active: true }] }];
    api.panes = [{ pane: "p1", tab: "t1", terminal: "x1" }];
    api.terminals = [{ address: "x1", pid: 1, foreground: { pid: 2 }, created_ms: 1 }];
    const cx = fakeCx();
    const h = new ChibiSidebar();
    h.init({}, cx);
    await settle();
    h.cast = [{ who: "miku", pose: "working", title: "Miku" }, { who: "rin", pose: "sleep", title: "Rin" }];
    h.size = { width: 240, height: 884 };
    api.elements.length = 0;
    h.render(cx);
    const tips = api.elements.filter(e => e.method === "tooltip");
    expect(tips.length).toBeGreaterThan(0);
    expect(unwired()).toEqual([]);
    // the cast's tooltip is still there, on an element that can show it
    expect(tips.some(e => /Miku|Rin|Sleep|Working/i.test(String(e.args[0])))).toBe(true);
  });
});
