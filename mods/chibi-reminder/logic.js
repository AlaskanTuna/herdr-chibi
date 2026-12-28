// Words and choices for the reminder windows. Pure, so it can be tested with `bun test`.
// The tone is kind and short: no health claims, no streaks, no guilt.

/** 50 -> "50 Minutes", 65 -> "1 Hour 5 Minutes". */
export function minutesText(total) {
  const m = Math.max(0, Math.round(total));
  const h = Math.floor(m / 60);
  const r = m % 60;
  const part = (n, unit) => `${n} ${unit}${n === 1 ? "" : "s"}`;
  if (h === 0) return part(r, "Minute");
  return r === 0 ? part(h, "Hour") : `${part(h, "Hour")} ${part(r, "Minute")}`;
}

/** Text and poses of the stretch reminder and the wind down. */
export function reminderCopy(kind, minutes) {
  if (kind === "windDown") {
    return { title: "It Is Getting Late", line: null, sub: "Your agents can finish without you.", primary: "Wrap Up", secondary: "Not Yet", pose: "sleep" };
  }
  return {
    title: "Time For A Stretch?", line: `You Have Been Working For ${minutesText(minutes)}`, sub: "Your agents keep going while you rest.",
    primary: "Start 5 Min Break", secondary: "Ask Me In 15 Min", pose: "needs",
  };
}

/** Texts of the break window. */
export const BREAK = {
  instruction: "Stand Up, Drink Water, Look Out Of A Window",
  done: "Break Done",
  doneSub: "Back To Work When You Are Ready.",
  back: "Back To Work",
};

const BREAK_SECONDS = 300;

/** The countdown from 5:00, held inside 0:00 to 5:00 whatever the clock does. (The host keeps the same rule in chibi-rest/timer.js.) */
export function countdown(start, now) {
  const elapsed = Math.min(BREAK_SECONDS * 1000, Math.max(0, now - start));
  const remaining = Math.ceil((BREAK_SECONDS * 1000 - elapsed) / 1000);
  return { remaining, text: `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}`, done: remaining === 0 };
}
