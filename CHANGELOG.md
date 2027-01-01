# Changelog

## Unreleased

- The quota panel follows the subscriptions named by fanout. Short windows keep the accounts closest to their limits in view.
- GitHub Actions now builds, signs and publishes releases after merges to `main`. It checks the public upgrade from the previous release. This replaces the workstation timer and four-hour trial.
- A terminal no longer keeps saying a release "is ready" after it has installed.

## v1.2.0

- `install.py` stops when you edited an installed file, names it and changes nothing. `--replace-edits` replaces the file and saves your version first.
- The guides explain how to customize Chibi and keep updates working.

## v1.1.0

- Chibi updates itself. It checks GitHub hourly and installs a new release while Herdr is closed. Turn this off with `herdr-chibi auto off`.
- Releases are signed. Chibi refuses an update without a valid signature.
- `herdr-chibi rollback` returns to the previous version. A version that fails three times is undone and skipped.
- Terminals show one line when an update is waiting, installed or stopped.
- The update helper now detects an open Windows app on every WSL install.
- The collector records its own errors locally and gains a self-test.

## v1.0.1

- Record the public GitHub release URL after publishing a draft.
- Queue the latest release when the desktop stays open across versions. Preserve unrelated pending installations.

## v1.0.0

- MIT license, a ten-character cast guide and a gallery of desktop scenarios.
- Stable release archives, SHA-256 checks and one-command updates.
- JSON commands for agents and an optional maintainer release timer.

- Five clock-aware lake scenes with an optional motion setting.
- Agent characters, workspace navigation, pane headers and tab controls.
- Tab statistics, break reminders and optional fanout worker and quota data.
- A Python installer with file verification, restart recovery and removal.
- Linux and WSL setup guides, example screenshots and tests with synthetic data.
