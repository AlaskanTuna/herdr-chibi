// Pure logic for the Chibi sidebar: no app calls, so it can be tested with `bun test`.

export const SCENES = ["dawn", "day", "sunset", "night", "late"];
export const SCENE_NAMES = { dawn: "Dawn", day: "Day", sunset: "Sunset", night: "Night", late: "Late Night" };

/** Dawn 5-9, Day 9-17, Sunset 17-20, Night 20-1, Late Night 1-5. */
export function sceneForHour(h) {
  if (h >= 5 && h < 9) return "dawn";
  if (h >= 9 && h < 17) return "day";
  if (h >= 17 && h < 20) return "sunset";
  if (h >= 1 && h < 5) return "late";
  return "night";
}

const isCount = v => typeof v === "number" && Number.isFinite(v);

const NEARLY_EMPTY = 2; // an account at 1% already refuses work, so this little is drawn as nothing

/** How full each of the five hearts is, in quarters (0 to 4), for a percentage left. */
function quarters(pct) {
  const left = pct <= NEARLY_EMPTY ? 0 : pct;
  return Array.from({ length: 5 }, (_, i) => Math.max(0, Math.min(4, Math.ceil((left - i * 20) / 5))));
}

/**
 * Five hearts for one account, 20% each, filled in quarters. Left half pink is the 5h window, right half teal is the
 * week; `art` names the picture. With no 5h limit the whole heart is teal and shows the week only.
 * Anything missing is "not reported", never zero.
 */
export function heartsFor(acct) {
  const none = { reported: false, hearts: [], label: `${acct?.name ?? "Account"}: Not Reported` };
  if (!acct) return none;
  const noLimit = acct.h5_limit === false;
  if (!isCount(acct.week) || (!noLimit && !isCount(acct.h5))) return none;
  const week = quarters(acct.week);
  const h5 = noLimit ? week : quarters(acct.h5);
  const hearts = week.map((w, i) => ({ left: h5[i], right: w, art: noLimit ? `all-${w}` : `${h5[i]}${w}` }));
  const label = noLimit
    ? `${acct.name}: Week ${Math.round(acct.week)}%, No 5h Limit`
    : `${acct.name}: 5h ${Math.round(acct.h5)}%, Week ${Math.round(acct.week)}%`;
  return { reported: true, hearts, label };
}

const SLOTS = {
  1: [[48, 0]],
  2: [[-10, 0], [102, 0]],
  3: [[0, 0], [72, 0], [144, 0]],
  4: [[34, 94], [110, 94], [0, 0], [144, 0]],
  5: [[34, 94], [110, 94], [-4, 0], [72, 0], [146, 0]],
};
const SMALL_SLOTS = { 1: [[72, 0]], 2: [[34, 0], [110, 0]] };

/** Where each of n characters stands: x from the left, y up from the floor, in a 240 px area. */
export function castSlots(n, small = false) {
  const k = Math.max(0, Math.min(5, Math.floor(n)));
  if (k === 0) return { size: 96, slots: [] };
  const big = k < 3 && !small;
  const table = small && k < 3 ? SMALL_SLOTS : SLOTS;
  return { size: big ? 144 : 96, slots: table[k].map(([x, y]) => ({ x, y })) };
}

export const castHeight = (n, small = false) => {
  const k = Math.min(5, n);
  return k === 0 ? 0 : k >= 4 ? 190 : (k < 3 && !small ? 144 : 96);
};

/**
 * Orders the cast for the slots above. With four or five, the first two slots are the back
 * row: characters that only have running workers (`worker: true`) stand there, and when there are fewer than two, the least urgent
 * open agents fill in. Fewer than four keep the collector's order (needs you first).
 */
export function arrangeCast(cast) {
  const list = Array.isArray(cast) ? cast.slice(0, 5) : [];
  if (list.length < 4) return list;
  const isWorker = c => c?.worker === true;
  const back = [];
  list.forEach((c, i) => { if (isWorker(c) && back.length < 2) back.push(i); });
  const fill = [];
  for (let i = list.length - 1; i >= 0 && back.length + fill.length < 2; i--) if (!back.includes(i)) fill.unshift(i);
  back.push(...fill);
  return [...back.map(i => list[i]), ...list.filter((_, i) => !back.includes(i))];
}

const WORD = { glm: "GLM", gpt: "GPT", deepseek: "DeepSeek", minimax: "MiniMax", agy: "AGY", opencode: "OpenCode" };

/** "muse-ember-1.1" -> "Muse Ember 1.1", "claude-haiku-5-5" -> "Claude Haiku 5.5", "deepseek-ai/DeepSeek-V4" -> "DeepSeek V4". */
export function friendlyModel(raw) {
  if (typeof raw !== "string" || !raw.trim()) return "Worker";
  const name = raw.trim().replace(/\[[^\]]*\]$/, "").split("/").pop().replace(/-\d{8}$/, "");
  const tokens = /^(opus|sonnet|haiku|fable|mythos)$/i.test(name) ? ["Claude"] : []; // the short name Claude Code starts a subagent with
  for (const t of name.split(/[-_ ]+/).filter(Boolean)) {
    if (/^\d+$/.test(t) && /^\d+(\.\d+)*$/.test(tokens.at(-1) ?? "")) tokens[tokens.length - 1] += `.${t}`;
    else tokens.push(t);
  }
  return tokens.map(t => WORD[t.toLowerCase()] ?? t[0].toUpperCase() + t.slice(1)).join(" ") || "Worker";
}

/** "<1m", "12m", "3h", "2d". */
export function ageText(ms) {
  const minutes = Math.floor(Math.max(0, ms) / 60000);
  if (minutes < 1) return "<1m";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h` : `${Math.floor(hours / 24)}d`;
}

/** The word on the right of an agent row. */
export function statusWord(agent, now, limited) {
  if (agent.status === "blocked") return { text: "Needs You", tone: "needs" };
  if (limited) return { text: "Limit", tone: "limit" };
  if (agent.status === "done") return { text: "Done", tone: "done" };
  const word = { working: "Working", idle: "Idle" }[agent.status] ?? "";
  const text = [word, typeof agent.since === "number" ? ageText(now - agent.since) : ""].filter(Boolean).join(" ");
  return { text, tone: agent.status === "working" ? "working" : "idle" };
}

const legacyAgents = new Map([
  ["Claude", "claude"], ["Claude 2", "claude"], ["Codex", "codex"], ["Codex 2", "codex"], ["AGY", "agy"],
]);
const defaults = Array.from(legacyAgents, ([name, agent]) => ({ name, agent, h5: null, week: null, h5_limit: null }));

function quotaAgent(value) {
  const text = String(value ?? "").trim().toLowerCase();
  const key = text.match(/claude|codex|agy|antigravity/)?.[0] ?? text;
  return key === "antigravity" ? "agy" : key;
}

function quotaLeft(a) {
  return Math.min(isCount(a.week) ? a.week : Infinity,
    a.h5_limit !== false && isCount(a.h5) ? a.h5 : Infinity);
}

// An agent refuses work at 1%. Ignore unreported accounts and check all the others.
export function quotaEmptyFor(app, accounts) {
  if (!app || !Array.isArray(accounts)) return false;
  const key = quotaAgent(app);
  const found = accounts.filter(a => {
    if (!a || !isCount(quotaLeft(a))) return false;
    return (quotaAgent(a.agent) || legacyAgents.get(a.name)) === key;
  });
  return found.length > 0 && found.every(a => quotaLeft(a) <= 1);
}

const STATUSES = new Set(["blocked", "working", "done", "idle", "unknown"]);

/** The `--agents` list for `chibi_data.py cast`. */
export function castInput(agents, workers, accounts) {
  const out = [];
  for (const a of Array.isArray(agents) ? agents : []) {
    const harness = a?.app || a?.program?.key || "";
    out.push({ harness, model: "", status: STATUSES.has(a?.status) ? a.status : "unknown",
      quota_empty: quotaEmptyFor(harness, accounts), kind: "agent" });
  }
  for (const w of Array.isArray(workers) ? workers : [])
    out.push({ harness: w?.harness ?? "", model: w?.model ?? "", status: w?.status === "blocked" ? "blocked" : "working", quota_empty: false, kind: "worker" });
  return out;
}

export const MIN_PANEL = 360;

/**
 * Shares the sidebar's height. The cast shrinks (front row only,
 * or small) and then hides before the lists get less than MIN_PANEL px; the lists scroll
 * in whatever is left.
 */
export function sidebarPlan({ height, quotaHeight, gap, panelHeight, castCount }) {
  const avail = Math.max(0, height - quotaHeight - gap);
  const want = Math.min(panelHeight, MIN_PANEL);
  const n = Math.min(5, castCount);
  const tiers = [];
  if (n > 0) {
    tiers.push({ tier: "full", height: castHeight(n) });
    const reduced = n >= 4 ? { tier: "front", height: 96 } : n < 3 ? { tier: "small", height: 96 } : null;
    if (reduced) tiers.push(reduced);
  }
  for (const t of tiers) {
    const room = avail - t.height - gap;
    if (room >= want) return { panelMax: Math.min(panelHeight, room), cast: t };
  }
  return { panelMax: Math.min(panelHeight, avail), cast: null };
}

// Border and padding (24), header (20), then a 7 px gap and 20 px per line.
const QUOTA_PITCH = 27;
export const quotaHeight = lines => 44 + lines * QUOTA_PITCH;

export function quotaRows(accounts, budget) {
  const lines = Math.floor((budget - quotaHeight(0)) / QUOTA_PITCH);
  if (accounts.length <= Math.max(3, lines)) return { accounts, more: 0, height: quotaHeight(accounts.length) };

  // Reserve the last line for the count. Unknown readings sort after measured ones.
  const keep = accounts.map((a, i) => ({ a, i, left: quotaLeft(a) }))
    .sort((a, b) => a.left - b.left || a.i - b.i)
    .slice(0, Math.max(3, lines - 1)).sort((a, b) => a.i - b.i);
  return { accounts: keep.map(x => x.a), more: accounts.length - keep.length, height: quotaHeight(keep.length + 1) };
}

export function quotaPlan(accounts = defaults, layout) {
  if (accounts.length <= defaults.length) return { accounts, more: 0, height: quotaHeight(accounts.length) };
  // Keep the cast tier the original panel allowed and the lists' minimum space.
  const { height, gap, panelHeight } = layout;
  const { cast } = sidebarPlan({ ...layout, quotaHeight: quotaHeight(defaults.length) });
  const budget = height - gap - Math.min(panelHeight, MIN_PANEL) - (cast ? cast.height + gap : 0);
  return quotaRows(accounts, budget);
}

/**
 * Splits a height among lists. Lists that fit keep their height; when they do not, the tallest
 * give way first until they level out (each keeps at least `min`, or its own height if shorter).
 */
export function shareHeights(naturals, budget, min) {
  const floor = naturals.map(h => Math.min(h, min));
  const need = naturals.reduce((a, b) => a + b, 0);
  const room = Math.max(budget, floor.reduce((a, b) => a + b, 0));
  if (need <= room) return naturals.slice();
  let level = min;
  const used = L => naturals.reduce((sum, h) => sum + Math.min(h, Math.max(L, min)), 0);
  while (used(level + 1) <= room) level++;
  const out = naturals.map(h => Math.min(h, Math.max(level, min)));
  let spare = room - out.reduce((a, b) => a + b, 0);
  for (let i = 0; spare > 0 && i < out.length; i++) if (out[i] < naturals[i] && out[i] >= level) { out[i]++; spare--; }
  return out;
}

const CAST_NAMES = { claude: "Claude", gpt: "ChatGPT", gemini: "Gemini", deepseek: "DeepSeek", opencode: "OpenCode",
  muse: "Muse", glm: "GLM", kimi: "Kimi", minimax: "MiniMax", qwen: "Qwen" };
const POSE_WORDS = { working: "working", needs: "needs you", done: "finished", sleep: "resting", empty: "out of quota" };

/** The tooltip of a character, as the board's picture descriptions say. */
export function castTitle(who, pose) {
  const name = CAST_NAMES[who] ?? (who ? who[0].toUpperCase() + who.slice(1) : "Someone");
  return `${name}, ${POSE_WORDS[pose] ?? pose}`;
}

const isObject = v => v !== null && typeof v === "object" && !Array.isArray(v);

/**
 * The text to write into settings.json so layouts.chibi.scene is `want`, or null when it
 * already is (a second window with stale options must not rewrite the file). `raw` is the
 * file as read, or null when it is missing. Indentation, other keys and the final newline
 * are kept. Throws when the file is not a JSON object, so it is never overwritten.
 */
export function planSceneWrite(raw, want) {
  let s = {};
  if (raw !== null && raw !== undefined) {
    s = JSON.parse(raw);
    if (!isObject(s)) throw new Error("settings.json is not a JSON object");
  }
  if (s.layouts?.chibi?.scene === want) return null;
  const layouts = isObject(s.layouts) ? s.layouts : {};
  s.layouts = { ...layouts, chibi: { ...(isObject(layouts.chibi) ? layouts.chibi : {}), scene: want } };
  const missing = raw === null || raw === undefined;
  const indent = missing ? "  " : raw.match(/^[ \t]+(?=")/m)?.[0];
  return JSON.stringify(s, null, indent) + (missing || raw.endsWith("\n") ? "\n" : "");
}

/**
 * Takes a successful quota run. An account that had numbers and comes back with none keeps its
 * old hearts for one run (a hiccup), and shows Not Reported when it happens twice in a row.
 * Failed runs never reach this function: the caller keeps the last good data for them.
 */
export function mergeQuota(prev, next, streaks) {
  const key = a => a.id ?? a.name; // two accounts can have the same name
  const old = new Map((Array.isArray(prev) ? prev : []).map(a => [key(a), a]));
  const out = [];
  const counts = {};
  for (const a of next) {
    const p = old.get(key(a));
    const had = p && (isCount(p.h5) || isCount(p.week));
    const gone = !isCount(a.h5) && !isCount(a.week);
    const n = had && gone ? (streaks?.[key(a)] ?? 0) + 1 : 0;
    counts[key(a)] = n;
    out.push(had && gone && n < 2 ? p : a);
  }
  return { accounts: out, streaks: counts };
}

const POSE_RANK = { needs: 0, empty: 1, working: 2, done: 3, sleep: 4 };

/**
 * The three characters that stay when space is short: the most urgent by pose (needs you
 * first, whoever they are), shown in the collector's order. No back row.
 */
export function frontRow(cast) {
  const list = Array.isArray(cast) ? cast : [];
  if (list.length <= 3) return list.slice();
  const keep = list.map((c, i) => ({ c, i }))
    .sort((a, b) => (POSE_RANK[a.c.pose] ?? 9) - (POSE_RANK[b.c.pose] ?? 9) || a.i - b.i)
    .slice(0, 3).sort((a, b) => a.i - b.i);
  return keep.map(x => x.c);
}

/**
 * Should the 5 s beat ask for the quota now? Every 2 minutes while workers run (they can use 20% in 10 minutes), else
 * every 5, and never for a window that does not show.
 */
export const quotaDue = (triedAt, now, visible, workers) =>
  visible && (!triedAt || now - triedAt >= (workers ? 120_000 : 300_000) || now < triedAt);
