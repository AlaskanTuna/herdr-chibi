# Setup and customization

Use the [Herdr desktop app](https://github.com/herdrdev/herdr-app) with its matching core. Chibi was tested with app 0.1.21 and core 0.1.23. The terminal-only client has a separate interface. The installer uses Python's standard library. Python 3.12 or newer is recommended for the installer and update tools.

## Linux desktop

1. Launch Herdr once and close the window. Use the [stable installer](../README.md#linux-desktop) or run the source commands below from your clone for an offline install.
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
test -d "$app" && python3 -I shell/chibi.py install --app-home "$app" --herdr-opens-app
python3 install.py --verify
```

The manifest remembers the app directory for verification and removal. The release updater remembers that path. Pass it again if you reinstall manually from source.

## What changes

| Location | Purpose |
| --- | --- |
| `~/.config/herdr-app/` or your chosen app home | Layout, six mod directories, optional fonts and the Claude program override when pico8 is detected |
| `~/.local/share/herdr-chibi/` | Collector, shell helpers, Claude overlay, install manifest and backups |
| `~/.bashrc` | A marked section for Claude, Codex and optional desktop launching |
| `~/.cache/herdr-chibi/` | Temporary local readings such as quota data |
| `~/.local/share/herdr-chibi-update/` | Staged and previous versions, the update choice and a log |
| `~/.local/state/herdr-chibi/` | Health records: command names, times and error types |
| `~/.config/systemd/user/herdr-chibi-*` | Two update timers and their services |

The installer leaves the terminal client's `~/.config/herdr/config.toml` and Claude's global settings alone. In an app terminal the Bash wrapper can pass `--no-daemon` to compatible Codex versions for session detection. An explicit Claude `--settings` takes precedence over the shell overlay. See [data access](architecture.md#what-the-collector-reads).

## Personalize the app

- **Fonts**. Chibi uses Rounded Mplus 1c. Supply your own matching font files in a directory and pass `--fonts /path/to/fonts`. A later install without this option keeps the installed fonts.
- **Launcher**. Add `--herdr-opens-app` to make bare `herdr` open a space for the current folder in an interactive Bash session with a display. With arguments or over headless SSH it calls terminal Herdr. `herdr-old` always calls the terminal binary if installed. Reinstall with `--no-herdr-opens-app` to remove the shortcut.
- **Layout**. Use the app's layout settings for Scene, Follow Clock and Motion. Copy a layout or mod under a new name before you edit it.

### Keep Your Edits

Updates and reinstalls leave your own mods, layouts and shell lines alone. An edit inside one of Chibi's own files stops them instead, and the message names the file. To continue:

1. Copy the edited mod or layout under a new name.
2. Close Herdr. Get the runtime tarball of the version you want, as described in [Manual or Offline Updates](#update-or-remove).
3. Run its `python3 install.py --replace-edits` with your original app path and options.

The installer puts Chibi's own version back and saves the edited file under `~/.local/share/herdr-chibi/backup/edited/`. It keeps only the latest edit of each file. Automatic updates then continue.

## Update or remove

**Automatic Updates** — A release install checks GitHub every hour and installs a new signed release within about a minute of Herdr closing. Two systemd user timers do this: `herdr-chibi-check.timer` and `herdr-chibi-update.timer`. The second one does nothing unless an update is waiting. On WSL it asks Windows whether the app is open. If it cannot tell, it waits.

| Task | Command |
| --- | --- |
| See whether updates are on | `herdr-chibi auto status` |
| Turn them off or on | `herdr-chibi auto off` or `herdr-chibi auto on` |
| Install without them | `python3 -I shell/chibi.py install --no-auto-update` |
| Update now | Close Herdr and run `herdr-chibi update` |
| Return to the previous version | Close Herdr and run `herdr-chibi rollback`. That version is then skipped |

Your choice survives later updates. Machines without a systemd user session or without `ssh-keygen` update by hand. If your shell does not load the `herdr-chibi` function, use `python3 -I ~/.local/share/herdr-chibi/shell/chibi.py` with the same command.

**When an Update Stops** — A new terminal names the reason. If a managed file has local edits, follow [Keep Your Edits](#keep-your-edits). If a new version fails three times, the previous one returns and the failed one is skipped. Details are in `~/.local/share/herdr-chibi-update/update.log`.

**Switch From a Source Install** — From your clean public clone, close Herdr and run these commands once. They retain your app path, fonts and launcher choice. A source build has no stable version marker. Check whether you have newer development changes before switching.

```sh
git pull --ff-only
python3 -I shell/chibi.py update
python3 -I shell/chibi.py verify
```

**Manual or Offline Updates** — From [Releases](https://github.com/AlaskanTuna/herdr-chibi/releases), download the small runtime tarball and `SHA256SUMS` into a new empty folder. Inspect the release and compare the checksum. To check the signature too, download `release.json` and `release.json.sig` and follow [Check a Signature](releases.md#check-a-signature). Extract into that folder and run `python3 install.py` with the original app path and options. Use `python3 install.py --verify` afterward. Keep the previous archive to reinstall if necessary. The release tarball has no enclosing directory.

**Interrupted Install** — Use the same trusted release and repeat its manual installer with the original options. The installer records progress and keeps backups. If it reports edited files, follow [Keep Your Edits](#keep-your-edits). You still need to trust the repository maintainer.

**Removal** — Switch to another layout and close the window. Run `python3 install.py --uninstall` and start a fresh Bash session. Read any notices about edited files. This also stops and removes the update timers and staged files. An edited timer file stays, and the uninstaller names it. The base app, terminal client and separately installed helpers have their own lifecycles.
