import { describe, expect, test } from "bun:test";
import { paneSessions } from "../mods/chibi-rest/tabs.js";

const ag = (address, sessions) => ({ tab: "t", address, name: "Claude Code", sessions });

describe("paneSessions: the session ids found for each local agent, for the sidebar's Workers list", () => {
  test("terminal address -> session ids", () => {
    const out = paneSessions([ag("t1", [{ id: "s-1", kind: "claude" }]), ag("t2", [{ id: "s-2", kind: "claude" }, { id: "s-3", kind: "codex" }])]);
    expect(out).toEqual({ t1: ["s-1"], t2: ["s-2", "s-3"] });
  });
  test("an agent nobody has looked at (null) or that has no session ([]) is left out", () => {
    expect(paneSessions([ag("t1", null), ag("t2", []), ag("t3", [{ id: "s", kind: "claude" }])])).toEqual({ t3: ["s"] });
  });
  test("agents on another machine are left out", () => {
    expect(paneSessions([ag("box/t1", [{ id: "s", kind: "claude" }])])).toEqual({});
  });
  test("junk is ignored", () => {
    expect(paneSessions(null)).toEqual({});
    expect(paneSessions([null, {}, ag("t1", [{ kind: "claude" }, null, { id: 5 }])])).toEqual({});
  });
  test("the same input gives the same text, so an unchanged map is not written again", () => {
    const a = JSON.stringify(paneSessions([ag("t2", [{ id: "b" }]), ag("t1", [{ id: "a" }])]));
    const b = JSON.stringify(paneSessions([ag("t1", [{ id: "a" }]), ag("t2", [{ id: "b" }])]));
    expect(a).toBe(b);
  });
});
