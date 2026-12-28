# Contributing

Use synthetic workspaces and a disposable home for testing. Keep changes to one feature or fix. Include reproduction steps, the expected behavior and the checks you ran.

## Checks

The Python tests use pytest. Bun runs the mod tests. Claude Code supplies the separate plugin test runtime.

```sh
python3 -m pytest -q
bun test tests/ mods/
claude plugin test ./claude/chibi-tps
```

The interruption tests simulate failures at many disk writes and may take several minutes. Run them on a temporary filesystem with free space. The [setup guide](docs/setup.md#linux-desktop) includes an isolated installation and removal check.

Use the Herdr desktop CLI to validate each mod on a supported graphical system.

```sh
for mod in mods/chibi-*; do
  herdr-app check "$mod" || exit 1
done
```

An initial load check does not exercise delayed updates or layout. Try the installed layout in a disposable Herdr session. Set `CHIBI_FIXTURE` to the absolute path of a JSON file under `tests/fixtures/chibi-ui/` before launching a fresh app to simulate the sidebar. Clear that variable before using live data.

## Art and layout

The repository includes original board inputs under `design/board/art/` and the rendered images used by the desktop app. To change the rendered assets, install Pillow in a development environment. Run the relevant generators from the repository root and review their output.

```sh
python3 tools/make_art.py
python3 tools/make_art_stats.py
python3 tools/make_layout.py
```

Keep personal font files, local account settings, real sessions and raw logs out of the repository. Share screenshots using demo data.

## Releases

Use [Conventional Commits and the Local Publisher](docs/releases.md#version-rules). Target the public source tree. Work on a branch until the change is ready for publication. [Cover and Cast Artwork](docs/art/README.md) describes screenshot fixtures and how to regenerate the README graphics.
