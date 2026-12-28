// Wires lookup.js to the app: file reads and, for Codex only, one `ls` of the process's open files.
// On Linux these are direct reads. In WSL mode (the Windows app, its terminals in a WSL distribution) a read of a Linux
// file costs a helper process and a network share, and `exec` starts through wsl.exe, so the lookup asks the guest once:
// the collector's `procfiles` reads every file the lookup will ask for, and lookup.js then runs on that text, with the same
// rules. A file the lookup wants that was not read is a failed read, which is "unsure": good data stays.
import { exec, readTextFile } from "herdr";
import { gated } from "./gate.js";
import * as lookup from "./lookup.js";

export { UNSURE } from "./lookup.js";

const direct = {
  read: path => readTextFile(path),
  ls: async pid => (await exec("sh", ["-c", `ls -l /proc/${pid}/fd 2>/dev/null | grep -o 'rollout-[^ ]*[.]jsonl'`], { timeout: 4000 })).stdout,
};

/** The reads of one guest answer: `files` by path (text, null = absent, false = failed) and `rollouts` by pid. */
export function bundleIo(bundle) {
  return {
    read: async path => {
      const v = bundle?.files?.[path];
      if (v === undefined || v === false) throw new Error("not read: " + path);
      return v;
    },
    ls: async pid => {
      const v = bundle?.rollouts?.[pid];
      if (typeof v !== "string") throw new Error("no listing: " + pid);
      return v;
    },
  };
}

/**
 * One guest process: `procfiles` with what the lookup needs. `ride` ({args}) may hold a collector command (the pane's
 * numbers) to run in the same process; its answer comes back in `ride.out` (null when it did not run or did not answer).
 */
async function guestBundle(env, { fg, root, dirs, rollout, walk, ride }) {
  const args = [env.collector, "procfiles"];
  if (Number.isInteger(fg)) args.push("--fg", String(fg));
  if (Number.isInteger(root)) args.push("--root", String(root));
  if (dirs.length) args.push("--dirs", dirs.join(":"));
  if (rollout) args.push("--rollout");
  if (!walk) args.push("--no-walk");
  if (ride?.args) args.push("--run", JSON.stringify(ride.args));
  const r = await gated(() => exec("python3", args, { timeout: 8000 }), env.alive);
  if (r.code !== 0) throw new Error("collector exit " + r.code);
  const b = JSON.parse(r.stdout);
  if (!b || typeof b.files !== "object" || typeof b.rollouts !== "object") throw new Error("bad answer");
  if (ride) ride.out = b.run && typeof b.run === "object" ? b.run : null;
  return b;
}

export async function findSession(term, app, env, ride = null) {
  if (!env?.wsl) return lookup.findSession(term, app, env, direct);
  const fg = term?.foreground?.pid, root = term?.pid;
  if (!Number.isInteger(fg) && !Number.isInteger(root)) return lookup.UNSURE;
  try {
    const b = await guestBundle(env, { fg, root, dirs: env.sessionDirs, rollout: /codex/i.test(app ?? ""), walk: true, ride });
    return lookup.findSession(term, app, env, bundleIo(b));
  } catch { return lookup.UNSURE; }
}

export async function recheck(known, env, ride = null) {
  if (!env?.wsl) return lookup.recheck(known, env, direct);
  if (known.kind === "none" || known.kind === "codex-map") return null; // no id of its own to check: look again from the start
  try {
    const b = await guestBundle(env, { fg: known.pid, root: null, dirs: known.kind === "claude" && known.dir ? [known.dir] : [], rollout: false, walk: false, ride });
    return lookup.recheck(known, env, bundleIo(b));
  } catch { return lookup.UNSURE; }
}
