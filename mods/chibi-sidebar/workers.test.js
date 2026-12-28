import { describe, expect, test } from "bun:test";
import { spawnSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { paneChip } from "../chibi-head/logic.js";
import { paneNumbers } from "./order.js";
import { CHIP_W, EXEC_TIMEOUT_MS, HC_TIMEOUT_S, MORE_W, RECHECK_MS, WorkersCache, ambiguousSessions, chipRoom, orderCommand, orderPlan, orderRetryDelay, ANSWER_MAX_AGE_MS, STALE_GRACE_MS, blankAges, shownWorkers, viewWorkers, fitChips, groupWorkers, placeWorkers, rowModels, selectedTab, workerQuery } from "./workers.js";

const NOW = Date.parse("2026-12-16T12:00:00Z");
const ago = min => new Date(NOW - min * 60000).toISOString();
const w = (model, min, extra = {}) => ({ harness: "meta", model, since: ago(min), terminal: null, session: null, ...extra });
const panes = [
  { pane: "pa", terminal: "t1" },
  { pane: "pb", terminal: "t2" },
  { pane: "pc", terminal: null }, // a mod pane
];
const order = ["pb", "pa", "pc"]; // pb is P1

describe("selectedTab", () => {
  const spaces = [
    { id: "s1", machine: null, active: false, tabs: [{ id: "x", active: true }] },
    { id: "s2", machine: null, active: true, tabs: [{ id: "a", active: false }, { id: "b", active: true }] },
  ];
  test("the active tab of the active space", () => expect(selectedTab(spaces)).toEqual({ tab: "b", remote: false }));
  test("a space on another machine is remote", () => {
    expect(selectedTab([{ id: "s", machine: "box", active: true, tabs: [{ id: "a", active: true }] }])).toEqual({ tab: "a", remote: true });
  });
  test("nothing active gives null", () => {
    expect(selectedTab([])).toBeNull();
    expect(selectedTab(null)).toBeNull();
    expect(selectedTab([{ active: true, tabs: [{ id: "a", active: false }] }])).toBeNull();
  });
});

describe("workerQuery: what to ask the collector for", () => {
  const terms = [{ address: "t1", created_ms: 1000 }, { address: "t2", created_ms: 2000 }, { address: "t9", created_ms: 9 }];
  test("the terminals of the tab's panes with their start time, and the sessions found for them", () => {
    const q = workerQuery(panes, terms, { t1: ["s-1", "s-2"], t9: ["s-other"] });
    expect(q.terminals).toBe("t1:1000,t2:2000");
    expect(q.sessions).toBe("s-1,s-2");
    expect(typeof q.key).toBe("string");
  });
  test("a terminal with no start time is left out: it could never be matched safely", () => {
    expect(workerQuery(panes, [{ address: "t1" }, { address: "t2", created_ms: 5 }], {}).terminals).toBe("t2:5");
  });
  test("panes on another machine are not asked about", () => {
    const q = workerQuery([{ pane: "x", terminal: "box/t1" }, ...panes], [{ address: "box/t1", created_ms: 1 }, ...terms], {});
    expect(q.terminals).toBe("t1:1000,t2:2000");
  });
  test("nothing local: no query at all", () => {
    expect(workerQuery([{ pane: "x", terminal: null }], terms, {})).toBeNull();
    expect(workerQuery([], terms, {})).toBeNull();
    expect(workerQuery(null, null, null)).toBeNull();
  });
  test("the key changes when the question does", () => {
    const a = workerQuery(panes, terms, {}).key;
    expect(workerQuery(panes, terms, {}).key).toBe(a);
    expect(workerQuery(panes, terms, { t1: ["s"] }).key).not.toBe(a);
    expect(workerQuery(panes.slice(0, 1), terms, {}).key).not.toBe(a);
  });
});

describe("placeWorkers: which pane started a worker", () => {
  test("by terminal, and the number is the pane's place in the order", () => {
    const out = placeWorkers([w("a", 1, { terminal: "t1" }), w("b", 2, { terminal: "t2" })], panes, order, {});
    expect(out.map(x => [x.pane, x.number])).toEqual([["pa", 2], ["pb", 1]]);
  });
  test("a terminal of another tab is not shown, even when its session belongs here", () => {
    const out = placeWorkers([w("a", 1, { terminal: "t9", session: "s-1" })], panes, order, { t1: ["s-1"] });
    expect(out).toEqual([]);
  });
  test("with no terminal the session decides", () => {
    const out = placeWorkers([w("a", 1, { session: "s-2" })], panes, order, { t2: ["s-1", "s-2"] });
    expect(out.map(x => x.pane)).toEqual(["pb"]);
  });
  test("a session nobody here owns is not shown", () => {
    expect(placeWorkers([w("a", 1, { session: "s-x" })], panes, order, { t2: ["s-2"] })).toEqual([]);
  });
  test("no terminal and no session: the pane is unknown, so it is not shown", () => {
    expect(placeWorkers([w("a", 1)], panes, order, { t1: ["s"] })).toEqual([]);
  });
  test("a remote pane never matches, by terminal or by session", () => {
    const remote = [{ pane: "r1", terminal: "box/t1" }, { pane: "r2", terminal: "box/t2" }];
    const ord = ["r1", "r2"];
    expect(placeWorkers([w("a", 1, { terminal: "t1" })], remote, ord, {})).toEqual([]);
    expect(placeWorkers([w("a", 1, { session: "s" })], remote, ord, { "box/t2": ["s"] })).toEqual([]);
  });
  test("a pane missing from the order is not shown: its number is not known", () => {
    expect(placeWorkers([w("a", 1, { terminal: "t1" })], panes, ["pb"], {})).toEqual([]);
  });
  test("keeps the worker's own fields", () => {
    const [x] = placeWorkers([w("muse-ember-1.1", 3, { terminal: "t2" })], panes, order, {});
    expect(x).toMatchObject({ harness: "meta", model: "muse-ember-1.1", terminal: "t2", pane: "pb", number: 1 });
  });
  test("junk in, nothing out", () => {
    expect(placeWorkers(null, panes, order, null)).toEqual([]);
    expect(placeWorkers([null, 5, {}], panes, order, {})).toEqual([]);
  });
});

describe("groupWorkers", () => {
  const placed = [
    { ...w("muse-ember-1.1", 5), pane: "pa", number: 2 },
    { ...w("muse-ember-1.1", 12), pane: "pb", number: 1 },
    { ...w("muse-ember-1.1", 1), pane: "pa", number: 2 },
    { ...w("glm-5.3", 30), pane: "pb", number: 1 },
  ];
  test("one group per model, the title counts the workers, one worker has no count", () => {
    const g = groupWorkers(placed, NOW);
    expect(g.map(x => x.title)).toEqual(["GLM 5.3", "Muse Ember 1.1 ×3"]);
  });
  test("the name and the count are kept apart, so a long name can be cut without losing the count", () => {
    const g = groupWorkers(placed, NOW);
    expect(g.map(x => [x.key, x.times])).toEqual([["GLM 5.3", ""], ["Muse Ember 1.1", "×3"]]);
    const rows = rowModels(g, new Set(["Muse Ember 1.1"]));
    expect(rows.map(r => [r.name, r.times])).toEqual([["GLM 5.3", ""], ["Muse Ember 1.1", "×3"], ["Muse Ember 1.1", ""], ["Muse Ember 1.1", ""], ["Muse Ember 1.1", ""]]);
  });
  test("the time is the longest running worker's", () => {
    const g = groupWorkers(placed, NOW);
    expect(g.map(x => x.age)).toEqual(["30m", "12m"]);
  });
  test("chips are the panes that started the workers, each once, by number", () => {
    const g = groupWorkers(placed, NOW);
    expect(g[1].chips).toEqual([{ number: 1, pane: "pb" }, { number: 2, pane: "pa" }]);
    expect(g[0].chips).toEqual([{ number: 1, pane: "pb" }]);
  });
  test("groups come oldest first, members too", () => {
    const g = groupWorkers(placed, NOW);
    expect(g[1].members.map(m => m.age)).toEqual(["12m", "5m", "1m"]);
    expect(g[1].members.map(m => m.chips[0].number)).toEqual([1, 2, 2]);
  });
  test("two versions of a model are two groups", () => {
    const g = groupWorkers([{ ...w("muse-ember-1.1", 2), pane: "pa", number: 2 }, { ...w("muse-ember-1.2", 3), pane: "pa", number: 2 }], NOW);
    expect(g.map(x => x.title)).toEqual(["Muse Ember 1.2", "Muse Ember 1.1"]);
  });
  test("a subagent, a helper and a fanout worker of one model are told apart", () => {
    const m = { ...w("claude-haiku-5-5", 2), pane: "pa", number: 1 };
    const g = groupWorkers([m, { ...m, kind: "subagent" }, { ...m, kind: "helper", helper: "t9" }, { ...m, kind: "subagent" }], NOW);
    expect(g.map(x => [x.name, x.kind, x.count])).toEqual([["Claude Haiku 5.5", "Fanout", 1], ["Claude Haiku 5.5", "Subagent", 2], ["Claude Haiku 5.5", "Helper", 1]]);
    expect(new Set(rowModels(g, new Set()).map(r => r.id)).size).toBe(3);
  });
  test("a worker with no readable start time adds no age and never beats one that has", () => {
    const g = groupWorkers([{ ...w("glm-5.3", 4), pane: "pa", number: 1 }, { harness: "x", model: "glm-5.3", since: "nonsense", pane: "pa", number: 1 }], NOW);
    expect(g[0].age).toBe("4m");
    const alone = groupWorkers([{ harness: "x", model: "glm-5.3", since: null, pane: "pa", number: 1 }], NOW);
    expect(alone[0].age).toBe("");
  });
  test("a worker with no pane number (test data) adds no chip", () => {
    const g = groupWorkers([{ ...w("glm-5.3", 4) }, { ...w("glm-5.3", 5), number: 2, pane: "pb" }], NOW);
    expect(g[0].chips).toEqual([{ number: 2, pane: "pb" }]);
    expect(g[0].members.map(m => m.chips.length)).toEqual([0, 1].reverse());
  });
  test("nothing in, nothing out", () => expect(groupWorkers([], NOW)).toEqual([]));
});

describe("rowModels: groups open and closed", () => {
  const placed = [
    { ...w("muse-ember-1.1", 5), pane: "pa", number: 2 },
    { ...w("muse-ember-1.1", 12), pane: "pb", number: 1 },
    { ...w("glm-5.3", 30), pane: "pb", number: 1 },
  ];
  const groups = groupWorkers(placed, NOW);
  test("closed: one row per group; only a group of several can open", () => {
    const rows = rowModels(groups, new Set());
    expect(rows.map(r => [r.title, r.kind, r.open])).toEqual([["GLM 5.3", "single", false], ["Muse Ember 1.1 ×2", "group", false]]);
  });
  test("open: the workers follow their group, each with its own time and chip", () => {
    const rows = rowModels(groups, new Set(["Muse Ember 1.1"]));
    expect(rows.map(r => [r.title, r.kind])).toEqual([["GLM 5.3", "single"], ["Muse Ember 1.1 ×2", "group"], ["Muse Ember 1.1", "member"], ["Muse Ember 1.1", "member"]]);
    expect(rows[1].open).toBe(true);
    expect(rows.slice(2).map(r => [r.age, r.chips.map(c => c.number)])).toEqual([["12m", [1]], ["5m", [2]]]);
  });
  test("a single worker never opens, whatever was asked", () => {
    expect(rowModels(groups, new Set(["GLM 5.3"])).map(r => r.kind)).toEqual(["single", "group"]);
  });
  test("row ids are stable and different", () => {
    const rows = rowModels(groups, new Set(["Muse Ember 1.1"]));
    expect(new Set(rows.map(r => r.id)).size).toBe(rows.length);
    expect(rowModels(groups, new Set(["Muse Ember 1.1"])).map(r => r.id)).toEqual(rows.map(r => r.id));
  });
});

describe("fitChips: show what fits, then +N", () => {
  const chips = n => Array.from({ length: n }, (_, i) => ({ number: i + 1, pane: `p${i}` }));
  test("all fit", () => expect(fitChips(chips(2), 200)).toEqual({ shown: chips(2), more: 0 }));
  test("some fit: the first ones, and the count of the rest", () => {
    const r = fitChips(chips(6), 90);
    expect(r.shown.length + r.more).toBe(6);
    expect(r.more).toBeGreaterThan(0);
    expect(r.shown.map(c => c.number)).toEqual(chips(r.shown.length).map(c => c.number));
  });
  test("the room is never overrun when at least one chip and the +N fit", () => {
    for (let room = CHIP_W + MORE_W; room < 300; room += 7) {
      const r = fitChips(chips(8), room);
      const used = r.shown.length * CHIP_W + (r.more ? MORE_W : 0);
      expect(used).toBeLessThanOrEqual(room);
    }
  });
  test("with no room, one chip stays and the others are counted", () => {
    expect(fitChips(chips(5), 0)).toEqual({ shown: chips(1), more: 4 });
    expect(fitChips(chips(1), 0)).toEqual({ shown: chips(1), more: 0 });
  });
  test("no chips", () => expect(fitChips([], 100)).toEqual({ shown: [], more: 0 }));
});

describe("chipRoom: what the chips may take from a row's second line", () => {
  test("the kind and the count are never pushed out, and three chips always fit", () => {
    for (const kind of ["Fanout", "Subagent", "Helper"]) for (const times of ["", "×2", "×12"])
      expect(chipRoom({ kind, times })).toBeGreaterThanOrEqual(3 * CHIP_W);
    expect(chipRoom({ kind: "Subagent", times: "×12" })).toBeLessThan(chipRoom({ kind: "Subagent" }));
  });
  test("an indented row has less room", () => expect(chipRoom({ kind: "Fanout", indent: 14 })).toBe(chipRoom({ kind: "Fanout" }) - 14));
});

describe("the header chip and the sidebar chip are the same number", () => {
  // Both read the same published order and the same live pane list through paneNumbers; this holds them to it.
  const cases = [
    { order: ["pb", "pa", "pc"], live: ["pa", "pb", "pc"] },
    { order: ["pc", "pa"], live: ["pa", "pb", "pc"] },           // the order is old: pb is new
    { order: ["pa", "pb", "pc", "pd"], live: ["pa", "pc"] },     // two panes were closed
    { order: undefined, live: ["pa", "pb"] },                    // no order published
    { order: ["pa", "pb", "pc"], live: ["pc", "pb", "pa"] },     // the app lists them the other way round
  ];
  for (const [i, c] of cases.entries()) {
    test(`case ${i + 1}`, () => {
      const ids = paneNumbers(c.order, c.live);
      const tabPanes = c.live.map((p, n) => ({ pane: p, terminal: `t${n}` }));
      const workers = tabPanes.map(p => w("muse-ember-1.1", 1, { terminal: p.terminal }));
      const placed = placeWorkers(workers, tabPanes, ids, {});
      expect(placed.length).toBe(c.live.length);
      for (const x of placed) expect(paneChip(x.pane, c.order, c.live)).toBe(`P${x.number}`);
    });
  }
});

describe("a session that more than one pane holds is never a guess", () => {
  test("ambiguousSessions: ids held by two or more local terminals", () => {
    const amb = ambiguousSessions({ t1: ["s-1", "s-2"], t2: ["s-2", "s-3"], t3: ["s-2"], "box/t1": ["s-1"] });
    expect([...amb].sort()).toEqual(["s-2"]); // a remote terminal does not count
    expect(ambiguousSessions(null).size).toBe(0);
    expect(ambiguousSessions({ t1: ["a", "a"] }).size).toBe(0); // the same terminal twice is one holder
  });
  test("two panes of the tab hold the session: a run with no terminal is not shown", () => {
    const out = placeWorkers([w("a", 1, { session: "s-1" })], panes, order, { t1: ["s-1"], t2: ["s-1"] });
    expect(out).toEqual([]);
  });
  test("a pane of another tab holds it too: not shown", () => {
    const out = placeWorkers([w("a", 1, { session: "s-1" })], panes, order, { t1: ["s-1"], t9: ["s-1"] });
    expect(out).toEqual([]);
  });
  test("a run that names its terminal is not affected by an ambiguous session", () => {
    const out = placeWorkers([w("a", 1, { terminal: "t1", session: "s-1" })], panes, order, { t1: ["s-1"], t2: ["s-1"] });
    expect(out.map(x => x.pane)).toEqual(["pa"]);
  });
  test("an unambiguous session still places the run", () => {
    expect(placeWorkers([w("a", 1, { session: "s-2" })], panes, order, { t1: ["s-1"], t2: ["s-2"] }).map(x => x.pane)).toEqual(["pb"]);
  });
  test("the question to the collector leaves an ambiguous session out", () => {
    const terms = [{ address: "t1", created_ms: 1000 }, { address: "t2", created_ms: 2000 }];
    expect(workerQuery(panes, terms, { t1: ["s-1", "s-2"], t9: ["s-1"] }).sessions).toBe("s-2");
  });
});

describe("orderCommand: a hung hc connect leaves nothing behind", () => {
  const withFakeHc = (body, run) => {
    const home = mkdtempSync(`${process.env.TMPDIR || tmpdir()}/t8hc-`);
    try {
      mkdirSync(`${home}/.local/bin`, { recursive: true });
      writeFileSync(`${home}/.local/bin/hc`, `#!/bin/bash\n${body}\n`);
      chmodSync(`${home}/.local/bin/hc`, 0o755);
      return run(home);
    } finally { rmSync(home, { recursive: true, force: true }); }
  };
  const alive = marker => spawnSync("pgrep", ["-f", marker]).stdout.toString().trim();

  test("the shell's own limit is shorter than the app's exec timeout", () => {
    expect(HC_TIMEOUT_S * 1000).toBeLessThan(EXEC_TIMEOUT_MS);
  });
  test("a fake hc that sleeps is killed by the command itself, and no process remains", () => {
    withFakeHc('exec -a hc-fake-hung sleep 31337', home => {
      const t0 = Date.now();
      const r = spawnSync("sh", ["-c", orderCommand(1)], { env: { HOME: home, PATH: "/usr/bin:/bin" }, timeout: 10_000 });
      expect(Date.now() - t0).toBeLessThan(5000);
      expect(r.status).not.toBe(null); // the shell ended by itself, it was not killed from outside
      expect(alive("hc-fake-hung")).toBe("");
    });
  });
  test("a hc that ignores the polite signal is killed too", () => {
    withFakeHc('trap "" TERM; exec -a hc-fake-stubborn bash -c "trap \"\" TERM; while :; do sleep 0.2; done"', home => {
      spawnSync("sh", ["-c", orderCommand(1)], { env: { HOME: home, PATH: "/usr/bin:/bin" }, timeout: 10_000 });
      expect(alive("hc-fake-stubborn")).toBe("");
    });
  });
  test("a hc that answers gets the request on its input, and its answer comes back", () => {
    withFakeHc('read line; echo "{\\"id\\":1,\\"result\\":{\\"value\\":{\\"spaces\\":[]}}}"; echo "$line" >&2', home => {
      const r = spawnSync("sh", ["-c", orderCommand(HC_TIMEOUT_S)], { env: { HOME: home, PATH: "/usr/bin:/bin" }, timeout: 10_000 });
      expect(r.stdout.toString()).toContain('"spaces"');
      expect(r.stderr.toString()).toContain('"doc.get"');
    });
  });
});

describe("orderPlan: when to ask the core for the pane order", () => {
  const base = { key: "k2", askedKey: "k1", now: 1000, retryAt: 0, shownPanes: 2 };
  test("a pane change asks at once, and once more shortly after (the core may not have the change yet)", () => {
    expect(orderPlan({ ...base, mode: "change" })).toEqual({ fetch: true, recheck: true });
    expect(RECHECK_MS).toBeGreaterThanOrEqual(1000);
    expect(RECHECK_MS).toBeLessThanOrEqual(3000);
  });
  test("no change, no question", () => {
    expect(orderPlan({ ...base, mode: "change", askedKey: "k2" })).toEqual({ fetch: false, recheck: false });
  });
  test("after a failure, wait for the retry time", () => {
    expect(orderPlan({ ...base, mode: "change", retryAt: 2000 }).fetch).toBe(false);
    expect(orderPlan({ ...base, mode: "change", retryAt: 1000 }).fetch).toBe(true);
  });
  test("the follow-up asks again only when the panes are still the ones asked about, and does not schedule another", () => {
    expect(orderPlan({ ...base, mode: "recheck", askedKey: "k2" })).toEqual({ fetch: true, recheck: false });
    expect(orderPlan({ ...base, mode: "recheck", askedKey: "k1" })).toEqual({ fetch: false, recheck: false }); // a newer change has its own question
  });
  test("the 10 s beat is only for three or more panes (two panes cannot change rows by a drag)", () => {
    expect(orderPlan({ ...base, mode: "periodic", shownPanes: 2 }).fetch).toBe(false);
    expect(orderPlan({ ...base, mode: "periodic", shownPanes: 3 })).toEqual({ fetch: true, recheck: false });
  });
});

describe("orderRetryDelay and the beat", () => {
  test("5 s after the first and second failure, a minute from the third on", () => {
    expect([1, 2, 3, 4, 20].map(orderRetryDelay)).toEqual([5_000, 5_000, 60_000, 60_000, 60_000]);
  });
  test("the 10 s beat waits for the retry time too", () => {
    const base = { key: "k2", askedKey: "k1", now: 1000, shownPanes: 3 };
    expect(orderPlan({ ...base, mode: "periodic", retryAt: 5000 }).fetch).toBe(false);
    expect(orderPlan({ ...base, mode: "periodic", retryAt: 1000 }).fetch).toBe(true);
  });
});

describe("WorkersCache: the last answer per tab, so a return to a tab shows at once", () => {
  const list = n => [{ model: "m", since: ago(1), terminal: `t${n}` }];
  test("what was stored for a tab comes back for that tab", () => {
    const c = new WorkersCache(4);
    c.set("a", "k1", list(1));
    expect(c.get("a")).toMatchObject({ key: "k1", workers: list(1) });
  });
  test("never another tab's answer", () => {
    const c = new WorkersCache(4);
    c.set("a", "k1", list(1));
    expect(c.get("b")).toBeNull();
    c.set("b", "k2", list(2));
    expect(c.get("a").workers).toEqual(list(1));
    expect(c.get("b").workers).toEqual(list(2));
  });
  test("a newer answer replaces the old one of the same tab", () => {
    const c = new WorkersCache(4);
    c.set("a", "k1", list(1));
    c.set("a", "k3", list(3));
    expect(c.get("a")).toMatchObject({ key: "k3", workers: list(3) });
    expect(c.size).toBe(1);
  });
  test("bounded: the tab used longest ago goes first", () => {
    const c = new WorkersCache(3);
    for (const id of ["a", "b", "c"]) c.set(id, "k", list(1));
    c.get("a"); // a is used again
    c.set("d", "k", list(1));
    expect(c.size).toBe(3);
    expect(c.get("b")).toBeNull();
    expect(c.get("a")).not.toBeNull();
    expect(c.get("d")).not.toBeNull();
  });
  test("an empty answer is kept too (a tab with no workers is known to have none)", () => {
    const c = new WorkersCache(2);
    c.set("a", "k", []);
    expect(c.get("a")).toMatchObject({ key: "k", workers: [] });
  });
  test("junk tab ids are ignored", () => {
    const c = new WorkersCache(2);
    c.set(undefined, "k", list(1));
    c.set("", "k", list(1));
    expect(c.size).toBe(0);
    expect(c.get(undefined)).toBeNull();
  });
});

describe("an answer that is too old is not shown", () => {
  const list = [{ model: "m", since: "2026-12-16T10:00:00.000Z", terminal: "t1" }];
  test("the cache remembers when each answer was made", () => {
    const c = new WorkersCache(4);
    c.set("a", "k", list, 5000);
    expect(c.get("a").at).toBe(5000);
  });
  test("a fresh answer is shown, so a return to a tab does not blank", () => {
    const c = new WorkersCache(4);
    c.set("a", "k", list, 1000);
    expect(shownWorkers(c.get("a"), 1000 + ANSWER_MAX_AGE_MS)).toEqual(list);
    expect(shownWorkers(c.get("a"), 1000 + 3000)).toEqual(list);
  });
  test("an answer older than that shows nothing: its rows may be of jobs that ended, and their age would be wrong", () => {
    const c = new WorkersCache(4);
    c.set("a", "k", list, 1000);
    expect(shownWorkers(c.get("a"), 1000 + ANSWER_MAX_AGE_MS + 1)).toEqual([]);
    expect(shownWorkers(c.get("a"), 1000 + 22 * 60_000)).toEqual([]);
  });
  test("no answer, or a clock set back, shows nothing", () => {
    expect(shownWorkers(null, 5000)).toEqual([]);
    expect(shownWorkers({ key: "k", workers: list, at: 10_000 }, 5000)).toEqual([]);
  });
  test("about ten seconds: two polls of 5 s", () => {
    expect(ANSWER_MAX_AGE_MS).toBeGreaterThanOrEqual(10_000);
    expect(ANSWER_MAX_AGE_MS).toBeLessThanOrEqual(12_000);
  });
});

describe("viewWorkers: what to draw while a new answer is on its way", () => {
  const list = [{ model: "m", since: "2026-12-16T10:00:00.000Z", terminal: "t1" }];
  const entry = { key: "k", workers: list, at: 1000 };
  test("a fresh answer is drawn with its ages, and starts no wait", () => {
    expect(viewWorkers(entry, 1000 + 5000, null)).toEqual({ workers: list, vouched: true, since: null });
  });
  test("an answer that went stale is still drawn for about 3 s, without ages", () => {
    const at = 1000 + ANSWER_MAX_AGE_MS + 1;
    const first = viewWorkers(entry, at, null);
    expect(first).toEqual({ workers: list, vouched: false, since: at });
    expect(viewWorkers(entry, at + STALE_GRACE_MS, first.since).workers).toEqual(list);
    expect(viewWorkers(entry, at + STALE_GRACE_MS, first.since).vouched).toBe(false);
  });
  test("then it is not drawn: a collector that stays silent must not keep old rows for ever", () => {
    const at = 1000 + ANSWER_MAX_AGE_MS + 1;
    expect(viewWorkers(entry, at + STALE_GRACE_MS + 1, at)).toEqual({ workers: [], vouched: false, since: at });
  });
  test("a new answer ends the wait", () => {
    const newer = { key: "k", workers: list, at: 60_000 };
    expect(viewWorkers(newer, 61_000, 50_000)).toEqual({ workers: list, vouched: true, since: null });
  });
  test("no answer, or a clock set back, draws nothing and waits for nothing", () => {
    expect(viewWorkers(null, 5000, null)).toEqual({ workers: [], vouched: false, since: null });
    expect(viewWorkers({ ...entry, at: 10_000 }, 5000, null)).toEqual({ workers: [], vouched: false, since: null });
  });
  test("a few seconds, as the brief says", () => {
    expect(STALE_GRACE_MS).toBeGreaterThanOrEqual(2500);
    expect(STALE_GRACE_MS).toBeLessThanOrEqual(3500);
  });
  test("blankAges takes the time text out of groups and members, and nothing else", () => {
    const groups = [{ key: "M", count: 2, age: "22m", title: "M x2", chips: [], members: [{ title: "M", age: "22m", chips: [] }, { title: "M", age: "3m", chips: [] }] }];
    expect(blankAges(groups)).toEqual([{ key: "M", count: 2, age: "", title: "M x2", chips: [], members: [{ title: "M", age: "", chips: [] }, { title: "M", age: "", chips: [] }] }]);
  });
});
