# How Chibi works

Herdr owns the window and terminal sessions. Chibi supplies a layout and six JavaScript mods. A Python collector translates local records into the small JSON objects the mods need. The desktop app provides the JavaScript runtime.

```mermaid
flowchart LR
  app[Herdr desktop] --> layout[Chibi layout]
  layout --> sidebar[Sidebar]
  layout --> head[Pane headers]
  layout --> tabs[Tab bar]
  layout --> rest[Activity tracker]
  tabs --> stats[Tab Stats]
  tabs --> rest
  rest --> reminders[Reminders]
  sidebar --> collector[Python collector]
  head --> collector
  stats --> collector
  rest --> collector
  collector --> local[Local activity records]
  collector -. optional .-> fanout[fanout usage and events]
```

## Components

| Source | Responsibility |
| --- | --- |
| [Layout](../layouts/chibi.json) | Assign panels, colors and scene backgrounds. The generator is [make_layout.py](../tools/make_layout.py). |
| [Sidebar](../mods/chibi-sidebar/main.js) | List spaces, agents and workers. Place up to five characters, update scene settings and show quota hearts. |
| [Headers](../mods/chibi-head/main.js) and [tabs](../mods/chibi-tabs/main.js) | Track the selected pane and show available model, context and session details. |
| [Stats](../mods/chibi-stats/main.js) | Summarize tab activity. Keep unsupported readings distinct from a measured zero. |
| [Rest](../mods/chibi-rest/main.js) and [reminders](../mods/chibi-reminder/main.js) | Track activity intervals from focus and agent status. Show break prompts and maintain tab membership. |

## What the collector reads

[The collector](../collector/chibi_data.py) runs as the current Linux user. Its commands return JSON. It uses local Claude and Codex session logs, process metadata under `/proc`, repository metadata and the optional Claude speed counter. Session files can contain private text. Run Chibi only in a user account where that access is appropriate.

- `cast` turns agent states into character poses. `sessions` associates processes with local sessions.
- `pane`, `first` and `tab` derive session timing, model names, token counts and other available statistics. Terminal identity and time boundaries help keep records associated with their originating tabs.
- `workers` reads local fanout events under `~/.local/share/agent-ops/fanout/events/` when present.
- `quota` looks for `fanout` on the executable path and in the user's local and Bun bin directories. It runs `fanout usage --json` and caches readings locally. A compatible usage command can contact providers using its own credentials. Only install a helper you trust.

When any subscription has a string `name`, the collector keeps every subscription with a usable ID in report order, and shows the ID when the name is unusable. A failed run keeps the last rows without their numbers. It removes control characters and limits names to 24 characters. The sidebar uses `agent` to check all reported accounts for a character, including hidden rows. Older reports without names and missing data use Claude, Claude 2, Codex, Codex 2 and AGY.

Chibi does not need access to an agent-ops policy repository. There is no GitOps enrollment step. Without fanout, the desktop layout, characters, tabs and break controls remain available. The quota panel can show **Not Reported**, and worker history can be empty.

## Installer and lifecycle

[install.py](../install.py) records original files, hashes and installer-owned portions of shared files. It uses these records for repeat installations, interruption recovery, verification and removal. It keeps the files under the installing user's home.

The [shell launcher](../shell/herdr_open.py) can open the current project as a space.

[The update engine](../shell/herdr_update.py) handles every update, by hand or by timer. [The command](../shell/chibi.py) is a thin layer over it.

```mermaid
flowchart LR
  gh[Latest GitHub release] -->|hourly| sig{Signature valid?}
  sig -->|no| stop[Stop and tell the user]
  sig -->|yes| stage[Check size and hash, then stage]
  stage --> closed{Herdr closed?}
  closed -->|no or unknown| wait[Wait]
  wait --> closed
  closed -->|yes| edits{Managed files unchanged?}
  edits -->|no| stop
  edits -->|yes| install[Install, verify, self-test]
  install -->|fails three times| back[Return to the previous version]
  install -->|passes| done[New version]
```

The public key is a constant in the engine. An installed copy therefore decides which releases it accepts, whatever GitHub serves.

## Release pipeline

[GitHub Actions](releases.md#release-flow) runs CI on each push to `main`. The build job packages changed files and tests the archive in a temporary home. Only the publish job can sign the manifest. It checks the artifact without running it. A separate job tests the public download with the previous release's updater.

## Collector health

The collector answers with an empty result when it fails, so a bug never blanks the board. It also records each command's last answer and a count per error type in `~/.local/state/herdr-chibi/health/`. The records hold no paths, prompts, readings or messages, and nothing uploads them. `chibi_data.py selftest` runs every command on synthetic data, and an update that fails it does not stay installed.

## Privacy when reporting a bug

Use [test fixtures](../tests/fixtures/) to reproduce a problem. Keep local transcripts, account files, installer backups, live shared state and private project paths out of issues and pull requests. Review screenshots before sharing them.
