# Troubleshooting

## The terminal opens instead of the desktop app

Run `herdr-app` directly in a graphical session. If it opens, check `type -a herdr` in a fresh Bash terminal. The optional shortcut needs `python3 install.py --herdr-opens-app`. A shell with no display uses terminal Herdr.

## The layout is missing

1. Run `python3 install.py --verify` from this checkout. If you used WSL, confirm the installer targeted the Windows application's actual app home.
2. Cycle layouts with **Ctrl+Shift+L**. Check the app home for `*.error` files. A font warning can mean the requested family is unavailable.
3. To recover a broken layout, press **Ctrl+Alt+Shift+Escape**. Herdr sets aside the active layout and keys and restores the default view. Save those files before trying a reinstallation.

## Quota says Not Reported

Check whether `command -v fanout` finds the intended helper. A missing account, unsupported limit or timeout also produces this state. Refresh can take several minutes. Keep the raw account report private. The app works without a quota helper.

## A pane has no model or speed

Check whether the agent started in an app terminal and whether that terminal can access its own local session records. Some clients and remote sessions expose fewer fields. Claude's optional speed counter starts collecting after it loads. Old turns may have no timing information.

## An update does not arrive

1. Run `herdr-chibi check`. It shows the installed and latest versions, or the reason it cannot tell.
2. Run `herdr-chibi auto status`. Updates can be off, and installs from source stay manual.
3. Close every Herdr window, also in the Windows tray. An update waits until it can tell that the app is closed.
4. Read the last lines of `~/.local/share/herdr-chibi-update/update.log`, and `systemctl --user status herdr-chibi-check.timer`.

A version you rolled back from is skipped. `herdr-chibi update` installs it anyway.

## An installation stopped

Close the app, verify the drive is mounted and repeat the original command with the same options. The installer can resume from its manifest. If the target changed, use the existing manifest to uninstall from the original location first. Keep backups until you have checked your changes. Review any differences reported by `--verify` before replacing a file you edited.
