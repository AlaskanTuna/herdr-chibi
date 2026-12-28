# Herdr Chibi

Read [the component guide](docs/architecture.md) before changing the data flow. Use [the contributing guide](CONTRIBUTING.md) for the separate Python, Bun and Claude Code test commands.

- Keep the collector usable with Python's standard library and without fanout. Preserve unknown values as unknown.
- Exercise installer changes with an isolated home. Test reinstall, verification and removal. Preserve edits made after installation.
- Change the layout generator alongside its generated JSON. Check changed mods with the Herdr CLI and a disposable app session.
- Keep fixtures synthetic. Exclude credentials, personal paths, real transcripts, fonts and installer state from commits.
