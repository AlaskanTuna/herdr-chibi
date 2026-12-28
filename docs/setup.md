# Setup and customization

Use the [Herdr desktop app](https://github.com/herdrdev/herdr-app) with its matching core. Chibi was tested with app 0.1.21 and core 0.1.23. The terminal-only client has a separate interface. The installer uses Python's standard library. Python 3.12 or newer is recommended for the installer and update tools.

## Linux desktop

1. Launch Herdr once and close the window. Run the following from your clone.
2. Start `herdr-app`. Press **Ctrl+Shift+L** to cycle layouts. You can also run `herdr-app do layout.switch --name chibi` against your running app.
3. Start a fresh Bash terminal to use the shell integration.

```sh
python3 install.py
python3 install.py --verify
```

For an isolated file-only test, set `--home` to an empty temporary directory. Do not point a trial at your real app home.

```sh
trial=$(mktemp -d)
python3 install.py --home "$trial"
python3 install.py --home "$trial" --verify
python3 install.py --home "$trial" --uninstall
```

## Windows app with WSL

1. Check that the Windows app is using your intended WSL distribution and that its config directory exists. Close the Windows app.
2. In WSL, substitute your Windows account name in the path below. The Linux user name can differ. If you moved the app home, use the actual path.
3. Reopen the Windows app and select Chibi. A drive must be mounted before installation.

```sh
app="/mnt/c/Users/YOUR_WINDOWS_USER/.config/herdr-app"
test -d "$app" && python3 install.py --app-home "$app" --herdr-opens-app
python3 install.py --verify
```

The manifest remembers the app directory for verification and removal. Use the same `--app-home` when installing a later version.

## What changes

| Location | Purpose |
| --- | --- |
| `~/.config/herdr-app/` or your chosen app home | Layout, six mod directories, optional fonts and the Claude program override when pico8 is detected |
| `~/.local/share/herdr-chibi/` | Collector, shell helpers, Claude overlay, install manifest and backups |
| `~/.bashrc` | A marked section for Claude, Codex and optional desktop launching |
| `~/.cache/herdr-chibi/` | Temporary local readings such as quota data |

The installer leaves the terminal client's `~/.config/herdr/config.toml` and Claude's global settings alone. In an app terminal the Bash wrapper can pass `--no-daemon` to compatible Codex versions for session detection. An explicit Claude `--settings` takes precedence over the shell overlay. See [data access](architecture.md#what-the-collector-reads).

## Personalize the app

- **Fonts**. Chibi uses Rounded Mplus 1c. Supply your own matching font files in a directory and pass `--fonts /path/to/fonts`. A later install without this option keeps the installed fonts.
- **Launcher**. Add `--herdr-opens-app` to make bare `herdr` open a space for the current folder in an interactive Bash session with a display. With arguments or over headless SSH it calls terminal Herdr. `herdr-old` always calls the terminal binary if installed. Reinstall with `--no-herdr-opens-app` to remove the shortcut.
- **Layout**. Use the app's layout settings for Scene, Follow Clock and Motion. Clone a layout or mod under a new name before editing it so a reinstall can leave your version alone.

## Update or remove

Review changes, close the app, run `git pull --ff-only`, rerun the installer with your original options and run `python3 install.py --verify`. The normal installer does not create a background download task.

For removal, switch to another layout and close the window. Run `python3 install.py --uninstall` and start a fresh Bash session. Read any notices about edited files. If someone separately enabled a Chibi staging timer on this machine, disable it before uninstalling. The base app, terminal client and separately installed helpers have their own lifecycles.
