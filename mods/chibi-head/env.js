// The environment the Chibi mods run in. Each mod holds a copy of this file (mods cannot import each
// other's files); a test keeps the copies identical.
import { appHome, exec, home, readTextFile } from "herdr";

/**
 * The Windows app with its terminals and mod `exec` in a WSL distribution: the app's own folder is a Windows path and the
 * home a Linux one. Then every program starts through wsl.exe and every Linux file is read through a helper process and a
 * network share, so the mods ask the guest for several things in one process (see chibi-head/session.js).
 */
export const isWslMode = (appHomePath, homePath) => /^[A-Za-z]:[\\/]/.test(String(appHomePath ?? "")) && String(homePath ?? "").startsWith("/");

const PROBE_TTL = 300_000;
let memo = null;     // WSL mode only: {at, env}, shared by the copies of a mod (a tab of eight panes would start eight probes)
let inflight = null;
/** For tests. */
export function forgetProbe() { memo = null; inflight = null; }
const copyOf = env => ({ ...env, sessionDirs: [...env.sessionDirs] });

/**
 * Reads what the app runs in: a collector path for development (CHIBI_COLLECTOR), a test-data file
 * (CHIBI_FIXTURE, off unless set), Claude's config folder and extra session folders (tests). In WSL mode, where each probe
 * is a wsl.exe start, the answer is kept for 5 minutes and shared by the copies of the mod (a failed probe is not kept).
 */
export async function probeEnv() {
  if (!isWslMode(appHome(), home())) return (await probeNow()).env;
  if (memo && Date.now() - memo.at < PROBE_TTL) return copyOf(memo.env);
  inflight ??= probeNow().then(r => { if (r.ok) memo = { at: Date.now(), env: r.env }; return r; }).finally(() => { inflight = null; });
  return copyOf((await inflight).env);
}

async function probeNow() {
  const env = { collector: `${home()}/.local/share/herdr-chibi/collector/chibi_data.py`, fixture: null, sessionDirs: [], ns: null, wsl: isWslMode(appHome(), home()), probed: false };
  let ok = false;
  try {
    const r = await exec("sh", ["-c", 'printf "%s\\n%s\\n%s\\n%s\\n%s\\n" "$CHIBI_COLLECTOR" "$CHIBI_FIXTURE" "$CLAUDE_CONFIG_DIR" "$CHIBI_SESSION_DIRS" "$(readlink /proc/self/ns/pid 2>/dev/null)"'], { timeout: 5000 });
    const [collector, fixture, claudeDir, extra, ns] = r.stdout.split("\n");
    env.ns = ns?.match(/\[(\d+)\]/)?.[1] ?? null; // this machine's pid namespace; session files from another are refused
    if (collector) env.collector = collector;
    if (fixture) env.fixturePath = fixture;
    const h = home();
    env.sessionDirs = [...new Set([...(extra ? extra.split(":") : []), claudeDir, `${h}/.claude`, `${h}/.claude-2`].filter(Boolean))];
    ok = true;
    env.probed = true; // false: the probe did not answer, so these are defaults; the header asks again
  } catch { /* defaults */ }
  if (env.fixturePath) env.fixture = await loadFixture(env.fixturePath);
  return { env, ok };
}

/**
 * Test data: JSON with "chibi_fixture": true and "heads": { "<tab index>": [ {name, task, status, app,
 * model, context_pct, tps, workers} ] }, one entry per pane of that tab in order. Those panes then
 * behave as agents with those facts, so the header, the tab squares and the close question can be
 * tried with plain shells.
 */
export async function loadFixture(path) {
  try {
    const raw = await readTextFile(path);
    const f = raw ? JSON.parse(raw) : null;
    return f && f.chibi_fixture === true ? f : null;
  } catch { return null; }
}
