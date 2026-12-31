# Automatic Release and Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** A merge to GitHub `main` is tested, soaked on the workstation, signed and published, and every machine installs it by itself while Herdr is closed.

**Architecture:** `shell/herdr_update.py` becomes the one update engine. It finds, verifies, stages, installs and rolls back. `shell/chibi.py` is a thin command line over it. `tools/release.py` publishes from its own clone, and `tools/soak.py` holds the pure soak decisions. The collector records its own health.

**Tech Stack:** Python 3.12 standard library, `ssh-keygen -Y`, systemd user timers, Bash, `gh`, GitHub Actions, pytest, Bun.

**Spec:** `docs/superpowers/specs/2027-01-01-automatic-release-design.md`

## Global Constraints

- Runtime code uses the Python standard library only. Entry points run as `python3 -I`, so they cannot import siblings by name. Load a sibling by path with `importlib.util.spec_from_file_location`.
- Repository `AlaskanTuna/herdr-chibi`. Asset names: `herdr-chibi-<tag>.tar.gz`, `SHA256SUMS`, `release.json`, `release.json.sig`. v1.0.x clients depend on the first name.
- Signature namespace `herdr-chibi-release`, principal `herdr-chibi`.
- `release.json`: `{"schema":1,"product":"herdr-chibi","version":"vX.Y.Z","commit":"<40 hex>","asset":"<name>","sha256":"<64 hex>","size":<int>,"herdr_min":"X.Y.Z" or null}`.
- Update state directory (`BASE`): `~/.local/share/herdr-chibi-update`. Health directory: `~/.local/state/herdr-chibi/health`. Publisher state: `~/.local/state/herdr-chibi-publisher`.
- Never call `systemctl` unless the target home equals `pwd.getpwuid(os.getuid()).pw_dir`. Tests set `HOME` only, and must never touch the real user manager.
- No personal path, email, host name or key-shaped secret in any file. Fixtures are synthetic.
- An unknown answer is never treated as "closed", "verified" or "newer".

## Review Focus

1. A v1.0.1 machine that updates by hand keeps an old `ready.json` naming v1.0.1. The engine must not downgrade to it.
1. WSL without `machine.json`: the Windows app is open, so nothing is installed.
1. The app opens, or the Windows drive unmounts, between the check and the install. That is a wait, not a failed try.
1. A user edited a managed file. The update stops, names the file and keeps the edit.
1. The machine is offline, or GitHub serves a truncated or mismatched `release.json` and signature. Nothing changes and the next hour tries again.

---

### Task 1: Collector health and self-test

**Files:** Modify `collector/chibi_data.py`, `install.py` (only `clean_runtime_files`). Test `tests/test_health.py`.

**Produces:**
- `record(cmd: str, error: str | None, now: float | None = None) -> None`. Writes `~/.local/state/herdr-chibi/health/<cmd>.json` as `{"version": str|null, "ok_at": float|null, "error_at": float|null, "errors": {"<ExceptionType>": int}}` with an atomic replace and mode 600.
- `chibi_data.py selftest`: prints `{"ok": true, "commands": <n>}` and exits 0. On any exception it prints `{"ok": false, "command": ..., "error": "<ExceptionType>"}` and exits 1.

Rules: `version` is the text of `../shell/VERSION` next to the installed collector, or null. A changed version starts a fresh record. A success writes at most once per 60 seconds per command. An error always writes. A `record` failure never changes the collector's output. A clock that stepped back still writes. `procfiles` riders record under their own command name. Set `CHIBI_FIXTURE` runs record nothing. `selftest` uses synthetic data in a temporary directory, reads no real session, starts no provider call, and lets exceptions through instead of using `empty_result`.

- [ ] Tests: success written once in 60 s; error counted by type with no message text; version change resets; unwritable directory leaves stdout and exit code unchanged; clock step back; self-test passes on the shipped collector; self-test fails when one command raises; uninstall removes the health files and their empty folders.
- [ ] Run `python3 -m pytest -q tests/test_health.py tests/test_collector.py`, all pass.

### Task 2: Update engine and commands

**Files:** Rewrite `shell/herdr_update.py`, `shell/chibi.py`. Test `tests/test_update.py`, `tests/test_engine.py`; update `tests/test_release.py` where it patches `chibi`.

**Produces (engine):**
- Constants `REPO`, `LATEST_URL = "https://github.com/AlaskanTuna/herdr-chibi/releases/latest/download/release.json"`, `SIGNERS` (one allowed-signers line, placeholder `herdr-chibi ssh-ed25519 PLACEHOLDER` that the maintainer replaces before release), `KNOWN = {"v1.0.0": sha256, "v1.0.1": "8b486d1b3efb1d2eb90cba9d25e03e869871cff440272bf3c516e544ff00044b"}`.
- `verify_signature(data: bytes, sig: bytes) -> None`, raises `ValueError`.
- `latest() -> dict`: fetch `release.json`, take its version only to build the tag URL for `release.json.sig`, verify, then validate every field.
- `app_open() -> bool | None`, `installed() -> str | None` (`"source"` without a version marker), `pending() -> dict | None`.
- `find(auto: bool) -> dict`, `stage(tar, sha, version, args=None, rollback=False)`, `install(auto: bool) -> tuple[int, str]`, `rollback() -> dict`, `enable()`, `disable(remove=False)`, `auto_state() -> dict`, `notify(text: str) -> None`.
- Command line: existing flags stay. Add `--check` (hourly timer), `--rollback`, `--remove` with `--disable`.
- Files in `BASE`: `ready.json` gains `"rollback": bool`; `previous.json` `{"version"}`; `skip.json` `{"versions": []}`; `auto.json` `{"on": bool}`; `notice` (one line of text); `pending` (marker file, present only while something waits).

**Produces (commands):** `herdr-chibi check|verify|install|update|rollback|auto [on|off|status]`, all with `--json`.

Rules:
- `pending()` needs `ready.version` higher than `installed()`, or `rollback` true. Never lower a version otherwise. Never pick a version in `skip.json` automatically. A manual `update` may.
- `app_open()` reads the app path from `~/.local/share/herdr-chibi/manifest.json` and `machine.json`. A path under `/mnt/` asks `tasklist.exe`. Linux checks `herdr-app` as well. Unknown is `None`, and automatic installs wait.
- Install arguments come from `machine.json`. Add `--app-home` from the manifest when they lack it.
- Before an install, compare managed files with the manifest. An edited file stops the update with a notice that names it. Skip this comparison only when an earlier try of the same version already started writing.
- After `install.py` and its `--verify`, run the installed collector's `selftest`. Exit status 2 means an older build without one and passes.
- Three failed tries, at least a minute apart, then reinstall the previous version, add the failed one to `skip.json` and notify. If `src-<previous>` is missing and the version is in `KNOWN`, download and check it. The app opening or an unmounted app folder is a wait, not a try.
- Keep `src-` folders for the ready, installed and previous versions only. Copy the new engine to `BASE` after a successful install, not at staging.
- `find(auto=True)` does nothing when `auto.json` is off, when the install is `source`, or when `herdr_min` is above `last_run` in the app folder's `update-notes.json`. An unreadable app version passes.
- `enable()` writes four units and starts both timers: `herdr-chibi-check.{service,timer}` (`OnCalendar=hourly`, `RandomizedDelaySec=30min`, `Persistent=true`, runs `--check`) and `herdr-chibi-update.{service,timer}` (`OnCalendar=minutely`, `ConditionPathExists=` the `pending` marker, runs `--auto`). It copies itself to `BASE` first. It replaces the exact v1.0.1 unit text and its own earlier text. It keeps and reports an edited unit. Without a working user manager it returns a clear message and status 1.
- Notices: `Herdr Chibi <v> is ready. It installs when you close Herdr.`, `Herdr Chibi is now <v>. Turn automatic updates off with: herdr-chibi auto off`, and one line per failure. The same event is announced once.

- [ ] Tests: every rule above, plus the five Review Focus lines, plus: wrong namespace, wrong key, altered manifest, wrong size, wrong archive hash, missing `ssh-keygen`, an extra unknown manifest field accepted, a downgrade refused, two engines at once install once, a kill between staging and the marker recovers.
- [ ] Keep the existing tests that still describe wanted behavior. Change those that assert staging replaces the engine.
- [ ] Run `python3 -m pytest -q tests/test_update.py tests/test_engine.py tests/test_release.py`, all pass.

### Task 3: Installer switches and terminal notice

**Files:** Modify `install.py`. Test `tests/test_auto_install.py`.

**Consumes:** engine flags `--enable`, `--disable --remove`, and files `auto.json`, `notice`.

Rules:
- Add `--auto-update` / `--no-auto-update` (`BooleanOptionalAction`, default None). None follows `auto.json`, and a missing `auto.json` means on.
- After a successful install, only when `--home` is absent and the home is the account's own: run the installed engine with `--enable` or `--disable`. A failure prints a note and never fails the install.
- When it turns updates on for the first time, print: `Automatic updates are on. Herdr Chibi checks GitHub hourly and installs new versions while Herdr is closed.` and `Turn them off with: herdr-chibi auto off`.
- `--uninstall` runs `--disable --remove` under the same condition, before it removes the engine, and deletes `BASE` files the engine made. Keep a folder that holds anything else.
- The Bash block prints and then renames the `notice` file to `notice.shown`, only in an interactive shell with a terminal on stdout. It starts no process when there is no notice.

- [ ] Tests: default on, flag off, choice kept on reinstall, `--home` never calls the engine, fake `HOME` never calls `systemctl` (a stub that records calls), uninstall order, notice shown once, silent in a non-interactive shell, block still passes `bash -n`.
- [ ] Run `python3 -m pytest -q tests/test_auto_install.py tests/test_install.py`, all pass.

### Task 4: Publisher with soak, hold and revert

**Files:** Rewrite `tools/release.py`; create `tools/soak.py`; modify `tools/systemd/*`. Test `tests/test_soak.py`, `tests/test_publisher.py`; update `tests/test_release.py` only where `plan` or `publish` changed.

**Produces:**
- `soak.advance(candidate: dict, seen: dict, now: float) -> dict` and `soak.decide(candidate: dict, seen: dict) -> tuple[str, str]` with kinds `wait`, `hold`, `publish`. `seen = {"installed": str|None, "app_open": bool|None, "answered_at": float|None, "errors": set[str], "edited": bool}`.
- `release.py plan|test|watch|status|publish --now|hold "<reason>"|resume|revert`.
- `candidate.json`: `commit, tag, payload, sha256, size, status, soaked, silent, checked, installed_at, baseline, reason, now, source`. Status is `testing`, `staged`, `soaking`, `publishing`, `public` or `held`.
- `payload_id(root) -> str`: SHA-256 over sorted packaged names, modes and bytes, without `shell/VERSION`.

Rules:
- Own clone at `<state>/clone`, fetched over HTTPS. Refuse a rewritten `main` with the reason `main was rewritten`. Never read or change a working copy elsewhere.
- A candidate needs a `payload_id` that differs from the last public one and from a reverted one.
- Versions: `bump` as today, then move past every tag and every number in `used` in `published.json`. A held number is never used again.
- Save each phase before it starts. A kill at any point resumes. Test, stage, sign, draft, upload, compare digests, make public, record.
- Run the pytest files in parallel parts, plus Bun and the plugin tests, in a bare environment with a temporary `HOME` and `XDG_RUNTIME_DIR`. A failing file runs once more alone. Never leave a child process behind.
- Stage through the engine in the clone (`--stage`). On this workstation the engine's timer installs it.
- Soak: four hours (`14400`), at most 600 s added per check, nothing for a clock that steps back, only while installed and answered since the last check. Hold on a new error type against `baseline`, an edited managed file, or 1800 s open without any first answer.
- A hold stages the previous public version with `rollback=True`, writes an engine notice and waits. A new payload on `main` replaces a held or not yet installed candidate. During a soak, merges wait.
- `publish --now` skips the install and the soak and keeps every test.
- `revert`: mark the last good release Latest first, then publish its files under the next patch version, tagged at the same commit, signed, without a soak.
- The service uses `MemoryMax=4G`, `MemorySwapMax=1G`, `OOMPolicy=continue`, `TimeoutStartSec=35min` and a five-minute `OnCalendar`.
- `main` is never pushed. Only the tag is.

- [ ] Tests: soak table row by row, clock steps, a day of nights and minimised hours, version burn, docs-only merge makes no release, kill at every phase with a fake `gh`, asset digest conflict, revert order (Latest moves before the upload), signature verifies with the engine's `verify_signature`.
- [ ] Run `python3 -m pytest -q tests/test_soak.py tests/test_publisher.py tests/test_release.py`, all pass.

### Task 5: Rehearsal, CI and documentation

**Files:** Create `tests/test_rehearsal.py`, `.github/workflows/ci.yml`. Modify `README.md`, `AGENTS.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `docs/setup.md`, `docs/releases.md`, `docs/architecture.md`, `docs/troubleshooting.md`.

- [ ] The rehearsal serves three signed releases from a local HTTP stand-in with a throwaway key. It installs one, updates to two, fails three with a broken collector and returns to two, then applies a revert release. Only the URL, the key line and `systemctl` are replaced.
- [ ] CI: secret scan, pytest in parallel parts, Bun, plugin tests, and one job named `ci` that needs them all. Pin every action by commit and Claude Code by version.
- [ ] Documentation states the default, the hourly GitHub request, the off switch, rollback, removal, the new release trigger, every maintainer command, and the limits.
- [ ] Run all suites, all pass.
