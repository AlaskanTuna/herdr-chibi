// At most GATE_LIMIT guest processes at a time from the pane headers. In WSL mode a process starts through wsl.exe, and a tab
// with eight panes asks eight times at once when it is shown; this lets them go through two at a time. Module state is shared by
// every copy of the header, which is the point.
// A place is a lease: a job that never settles (an exec that never answers) gives its place up after LEASE_MS, longer than the
// exec timeout, so one hung job cannot stop every header for good. Mods may not use timers of their own, so leases are checked
// whenever someone asks for a place and by `sweep()`, which every header calls at the start of each poll. A queued job whose
// pane has closed (`alive()` says no) never starts.
export const GATE_LIMIT = 2;
export const LEASE_MS = 15_000;

export class GateSkipped extends Error {}

let holders = [];   // {at, done}
let waiting = [];   // {alive, start, skip}

/** For tests. */
export function resetGate() { holders = []; waiting = []; }

function pump(now) {
  holders = holders.filter(h => !h.done && now - h.at < LEASE_MS);
  waiting = waiting.filter(w => {
    if (w.alive && !w.alive()) { w.skip(); return false; }
    return true;
  });
  while (holders.length < GATE_LIMIT && waiting.length) {
    const w = waiting.shift();
    const h = { at: now, done: false };
    holders.push(h);
    w.start(h);
  }
}

export function sweep(now = Date.now()) { pump(now); }

export async function gated(fn, alive) {
  const h = await new Promise((start, skip) => { waiting.push({ alive, start, skip: () => skip(new GateSkipped("pane closed")) }); pump(Date.now()); });
  try { return await fn(); } finally { h.done = true; pump(Date.now()); }
}
