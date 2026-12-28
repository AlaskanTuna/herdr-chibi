// Where the rest timer keeps its state in Herdr's shared state. Pure, so it can be tested.
// Timer state and tab records have separate keys, so a write of one never rewrites the other.

export const OLD_KEY = "chibi.rest"; // the first version kept both in one value

export const keysFor = fixture => (fixture
  ? { timer: "chibi.rest.timer.fixture", tabs: "chibi.rest.tabs.fixture" }
  : { timer: "chibi.rest.timer", tabs: "chibi.rest.tabs" });

/** Splits the old combined value into the two new ones. A key that already has a value is not overwritten. */
export function migrateOld(old, haveTimer, haveTabs) {
  const none = { timer: null, tabs: null, drop: false };
  if (old === undefined || old === null) return none;
  if (typeof old !== "object") return { ...none, drop: true };
  const updated = Number.isFinite(old.updated) ? old.updated : 0;
  const plain = v => v && typeof v === "object" && !Array.isArray(v);
  return {
    timer: !haveTimer && plain(old.state) ? { state: old.state, updated, writer: "migration" } : null,
    tabs: !haveTabs && plain(old.tabs) ? { tabs: old.tabs, updated, writer: "migration" } : null,
    drop: true,
  };
}

export const stamp = rec => (rec ? `${rec.updated}|${rec.writer}` : "");

/** Was this value written by another window since we last looked? */
export const shouldMerge = (rec, me, seen) => Boolean(rec) && rec.writer !== me && stamp(rec) !== seen;
