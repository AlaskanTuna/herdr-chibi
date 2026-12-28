// How long to wait before a reminder window is tried again after it failed to open (the mod is missing, the app refused).
// Pure, so it can be tested. Without a wait the host would try, and write the lock file, every second.

export const PROMPT_RETRY = [15_000, 30_000, 60_000, 120_000, 300_000];

/** When to try again after `fails` failures in a row (1 or more): 15 s, 30 s, 1 min, 2 min, then every 5 minutes. */
export const promptRetryAt = (fails, now) => now + PROMPT_RETRY[Math.min(Math.max(fails, 1), PROMPT_RETRY.length) - 1];

/** A break whose 5 minutes are over by this much belongs to no window that is still counting it. */
export const BREAK_OVERDUE = 60_000;
