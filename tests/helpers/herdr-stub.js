// A stand-in for the app API ("herdr", "gpui-kit", "gpui-base") so a mod's main.js can be driven in a test.
// One shared set of mocks for every test file: bun keeps module mocks for the whole run, so a second, different mock of
// the same module could change what an earlier file imported. Each test starts from `resetApi()`.
import { mock } from "bun:test";

export const api = {};

export function resetApi() {
  for (const k of Object.keys(api)) delete api[k];
  Object.assign(api, {
    store: new Map(),
    elements: [],
    files: new Map(),
    calls: { openOverlay: 0, writeTextFile: 0, closeOverlay: [], exec: [], run: [], read: [] },
    queue: [],
    waiting: [],
    failOpen: false, failSet: 0, failNext: 0,
    visible: true, active: true,
    agents: [], panes: [], spaces: [], terminals: [],
    appHome: "/noapp", home: "/nohome", // a Windows path in appHome (and a Linux home) is the Windows app with its terminals in WSL
    props: {}, focused: { space: "s", tab: "t", pane: "p", terminal: "x" },
    exec: async () => ({ code: 0, stdout: "\n\n\n" }),
    layoutOptions: { follow_clock: false, scene: "night", motion: false },
  });
}
resetApi();

// Elements: every method answers the same element and is logged with the kind of element (div, h_flex, image, ...), so a
// test can look at what a render did, for instance a tooltip on an element that cannot carry one.
const element = kind => {
  const self = new Proxy({}, {
    get: (_t, method) => {
      if (method === "then") return undefined;
      if (method === "when") return (cond, fn) => { if (cond) fn(self); return self; }; // run the branch, so what it adds is logged too
      return (...args) => { api.elements.push({ kind, method: String(method), args }); return self; };
    },
  });
  return self;
};
const maker = kind => () => element(kind);

mock.module("gpui-kit", () => ({ View: class {}, div: maker("div"), image: maker("image"), svg: maker("svg") }));
mock.module("gpui-base", () => ({ h_flex: maker("h_flex"), v_flex: maker("v_flex"), ScrollHandle: { new: () => ({}) } }));
mock.module("herdr", () => ({
  agents: () => api.agents,
  appHome: () => api.appHome,
  checking: () => false,
  closeOverlay: id => { api.calls.closeOverlay.push(id); return null; },
  exec: (cmd, args, opts) => { api.calls.exec.push({ cmd, args, opts }); return api.exec(cmd, args, opts); },
  focused: () => api.focused,
  layout: () => null,
  settings: () => ({}),
  theme: () => ({}),
  home: () => api.home,
  layoutOptions: () => api.layoutOptions,
  machines: () => [],
  nextCommand: () => {
    if (api.failNext > 0) { api.failNext--; return Promise.reject(new Error("next failed")); }
    if (api.queue.length) return Promise.resolve(api.queue.shift());
    return new Promise(res => api.waiting.push(res));
  },
  openOverlay: () => {
    api.calls.openOverlay++;
    if (api.failOpen) throw new Error("mod chibi-reminder not found");
    return `ov${api.calls.openOverlay}`;
  },
  panes: () => api.panes,
  props: () => api.props,
  readTextFile: async p => { api.calls.read.push(p); return api.files.has(p) ? api.files.get(p) : null; }, // null if absent, as in the app
  run: (name, args) => { api.calls.run.push({ name, args }); return null; },
  setAgentOrder: () => null,
  setShared: (k, v) => {
    if (api.failSet > 0) { api.failSet--; throw new Error("setShared failed"); }
    api.store.set(k, v);
  },
  shared: k => api.store.get(k),
  spaces: () => api.spaces,
  terminals: () => api.terminals,
  window: () => ({ active: api.active, visible: api.visible }),
  writeTextFile: async (p, text) => { api.calls.writeTextFile++; api.files.set(p, text); },
}));

/** A stand-in for the `cx` a mod's init gets: `spawn` runs at once, `timer.every` keeps the callbacks by interval. */
export function fakeCx() {
  const timers = [];
  const cx = {
    spawn: fn => fn(cx),
    timer: { every: (ms, fn) => timers.push({ ms, fn }), after: () => null },
    notify() {},
    timers,
    fire(ms) { for (const t of timers) if (t.ms === ms) t.fn(cx); },
  };
  return cx;
}

export const settle = async () => { for (let i = 0; i < 8; i++) await new Promise(r => setTimeout(r, 0)); };
export const push = name => { const w = api.waiting.shift(); if (w) w(name); else api.queue.push(name); };
