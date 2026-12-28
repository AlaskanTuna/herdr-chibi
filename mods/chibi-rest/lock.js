// A small file shared by every window (and every Herdr running on this machine) so only one
// reminder shows at a time, and a snooze or a wind down answered in one window holds in the others.
// Pure functions over the file's text; the host reads and writes the file.

import { dayKey } from "./timer.js";

export const MAX_HOLD = 10 * 60_000; // a lock further ahead than this belongs to a clock that was set back

const isTime = v => typeof v === "number" && Number.isFinite(v);

export function parseLock(raw) {
  const free = { holder: null, until: 0, snoozeUntil: null, windDown: null };
  let d;
  try { d = JSON.parse(raw); } catch { return free; }
  if (!d || typeof d !== "object") return free;
  return {
    holder: typeof d.holder === "string" ? d.holder : null,
    until: isTime(d.until) ? d.until : 0,
    snoozeUntil: isTime(d.snoozeUntil) ? d.snoozeUntil : null,
    windDown: typeof d.windDown === "string" ? d.windDown : null,
  };
}

export function canTake(lock, me, now) {
  if (lock.holder === null || lock.holder === me) return true;
  return lock.until <= now || lock.until - now > MAX_HOLD;
}

export const takeLock = (lock, me, now, ttl) => ({ ...lock, holder: me, until: now + ttl });

/** Frees the lock if it is mine, and leaves the shared snooze and night in it. */
export function releaseLock(lock, me, keep = {}) {
  if (lock.holder !== me) return lock;
  return { holder: null, until: 0, snoozeUntil: keep.snoozeUntil ?? lock.snoozeUntil, windDown: keep.windDown ?? lock.windDown };
}

/** Another window's snooze and tonight's wind down, taken into this window's state. */
export function mergeLock(state, lock, now) {
  const key = dayKey(now);
  const snoozeUntil = isTime(lock.snoozeUntil) ? Math.max(lock.snoozeUntil, state.snoozeUntil ?? 0) : state.snoozeUntil;
  return { ...state, snoozeUntil, windDown: lock.windDown === key ? lock.windDown : state.windDown };
}

/**
 * A write of the lock file was refused (someone else created or changed it first, or nothing can be written).
 * Look again at what is there: the lock is ours only if the file says so. A file that cannot be read or made at all
 * means there is no lock to lose, so one window is assumed.
 */
export function afterFailedWrite(raw, me, now) {
  if (raw === null || raw === undefined) return true;
  const lock = parseLock(raw);
  return lock.holder === me && lock.until > now;
}
