# Herdr Chibi

## Install or Update for a User

1. Confirm the intended Linux user, Bash, Python 3.12+, Herdr desktop and core. Check whether the app lives on Linux or Windows. Use [Setup](docs/setup.md) for WSL mounts. Never terminate an active desktop session.
2. From a trusted public clone run `python3 -I shell/chibi.py check --json`. A null installation needs `install`. A source installation needs a deliberate switch to the stable release. Check local edits before that switch.
3. With permission to install or update and Herdr closed, run the matching [agent command](docs/releases.md#agent-commands). Follow the recorded app path. Do not enable background services, new credentials, optional integrations or launcher changes without the user's request.
4. Run `python3 -I shell/chibi.py verify --json`. Report the installed version, verified file count and any errors. Tell the user to select Chibi with Ctrl+Shift+L and start a fresh Bash terminal. If checks fail, preserve edits and follow the recovery guide. Never force an update.

## Develop and Release

The public repository is the source of truth. Edit source, regenerate affected assets and test in a disposable home. Treat files under installed app homes as output. Never commit transcripts, account configuration or raw logs. Redact sample data and inspect the actual screenshots.

On the maintainer's designated workstation a clean commit on `main` triggers automatic public release. Use a working branch for drafts. Use `fix:`, `feat:` or `feat!:` for patch, minor or major changes. Read [Release Flow](docs/releases.md) before changing publication. Only publish from an authorized maintainer checkout. Never enable the publisher on an end user's machine. For a requested release check the GitHub assets and local receipt, and report any pending desktop restart.

Read [the component guide](docs/architecture.md) before changing the data flow. Use [the contributing guide](CONTRIBUTING.md) for the separate Python, Bun and Claude Code test commands.

- Keep the collector usable with Python's standard library and without fanout. Preserve unknown values as unknown.
- Exercise installer changes with an isolated home. Test reinstall, verification and removal. Preserve edits made after installation.
- Change the layout generator alongside its generated JSON. Check changed mods with the Herdr CLI and a disposable app session.
- Keep fixtures synthetic. Exclude credentials, personal paths, real transcripts, fonts and installer state from commits.
