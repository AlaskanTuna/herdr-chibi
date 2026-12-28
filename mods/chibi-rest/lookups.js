// When to look for an agent's session id again. Pure, so it can be tested.
// An agent that never resolves (a program that is not an agent we can read) is asked about 8 s after the first
// try, then after 30 s, then every 5 minutes, and a new process or program starts again.

export const BACKOFF = [8_000, 30_000, 300_000];
export const STATUS_GAP = 3_000; // but not oftener than this: a status can flap
export const FOUND_EVERY = 60_000; // an answer is checked now and then: Claude's file changes on /clear

/** One name per agent in a terminal: its process and program. A new agent has a new key. */
export const agentKey = (pid, program) => (Number.isInteger(pid) ? `${pid}|${program ?? ""}` : null);

export const FOUND_FAST = 10_000; // with no foreground process named, the shell's pid says nothing of the agent: look oftener

/** The Windows app with its terminals in WSL: every process starts through wsl.exe there, so found agents are looked at half as often. */
export const isWslMode = (appHomePath, homePath) => /^[A-Za-z]:[\\/]/.test(String(appHomePath ?? "")) && String(homePath ?? "").startsWith("/");

export function lookupDue(entry, key, now, status, fast = false, slow = false) {
  if (!entry || entry.key !== key) return true;
  if (!entry.found && status !== undefined && status !== entry.status && now - entry.at >= STATUS_GAP) return true; // a status change: a new thread may exist now
  const wait = entry.found ? (fast ? FOUND_FAST : FOUND_EVERY) : BACKOFF[Math.min(Math.max(entry.tries, 1), BACKOFF.length) - 1];
  return now - entry.at >= (entry.found && slow ? 2 * wait : wait) || now < entry.at;
}

/** The entry after a lookup that did (found) or did not find a session. */
export function noteLookup(entry, key, found, now, status) {
  const same = entry && entry.key === key;
  return { key, at: now, found: Boolean(found), tries: found ? 0 : (same && !entry.found ? entry.tries : 0) + 1, status };
}

/**
 * What the tab record is told about an agent: no process to look at is an empty answer (nothing can be found), the stored
 * answer when it was for this process and program, and null while nobody has looked yet.
 */
export function sessionsFor(proc, entry, key) {
  if (!proc) return [];
  return entry && entry.key === key ? entry.sessions : null;
}

/** What to store after a look that failed: an answer for the same agent stays, otherwise an empty one, so the panel stops waiting. */
export const afterFailedLookup = (entry, key) => (entry && entry.key === key ? entry : { key, sessions: [] });
