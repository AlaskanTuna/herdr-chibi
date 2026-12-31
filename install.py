#!/usr/bin/env python3
"""Install or remove herdr-chibi.

    install.py [--home PATH] [--app-home PATH] [--fonts DIR] [--herdr-opens-app | --no-herdr-opens-app] [--force] [--uninstall | --verify]

Copies layouts/ and mods/ into the herdr app home, collector/ and claude/ into
~/.local/share/herdr-chibi/, merges Claude's `run` into the app's programs.json
and adds a marked block to ~/.bashrc (a `claude` function, and wrappers for
`claude2` when it exists). Tests (`*.test.js`), `*.d.ts`, `jsconfig.json`, hidden
files and `node_modules` are not copied: the app writes some of them itself.
Originals are saved under
~/.local/share/herdr-chibi/backup. A manifest records every change before it is
made, so a run that stops half way can be repeated or undone. --uninstall puts
back what was there and keeps any edit made since: it removes only our block,
only our `run`, and only files nobody edited. It also removes what the app and
our own mods wrote (gpui-kit.d.ts and jsconfig.json in our mod folders, the lock
file, the quota cache) when they are as they were written, then the folders when
they are empty. It never writes to ~/.claude or ~/.config/herdr. Standard library only.

An app home on a Windows drive (WSL: HERDR_APP_HOME=/mnt/c/Users/<you>/.config/herdr-app, or --app-home) works: modes that
drvfs ignores or refuses are skipped with a note, a replace the Windows app blocks is retried and then written in place, and
Windows file names are checked first. Every file is written to a temp file, read back and compared by hash (once more on a
mismatch, then a clear stop that a repeat of the same command continues from), and again after it is in place.
--verify compares every installed file with the checksum recorded at install time.
--herdr-opens-app (off by default, remembered in the manifest) adds a `herdr` function to the block, for interactive shells: with no
arguments it opens the desktop app and shows a space for the current folder (shell/herdr_open.py); with arguments, with no display,
inside a terminal herdr (HERDR_ENV) or without herdr-app it runs the terminal herdr; `herdr-old` is always the terminal herdr.
--no-herdr-opens-app takes it out again; --uninstall removes it with the rest of the block.
--force installs or uninstalls even while the Windows app seems to be running (refused otherwise, on a Windows drive).
--fonts DIR copies the font files in DIR that the layouts name (ui_font, font), and only those, into <app home>/fonts, where the
app loads fonts from at start. They go in the manifest like every other file (backup, edit check, removal). Later runs without
--fonts keep them; the font files themselves are never part of the git repository.
"""
import argparse
import copy
import csv
import errno
import hashlib
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

APP_MARK = "HC_TERMINAL_ID"  # set by herdr-core in every app terminal
BEGIN = "# >>> herdr-chibi claude >>>"
END = "# <<< herdr-chibi claude <<<"
SRC = Path(__file__).resolve().parent
MISSING = {"missing": True}  # JSON-safe stand-in for "key was absent"
SKIP_NAMES = {"__pycache__", ".DS_Store", "node_modules"}
# The app writes these into every mod folder it loads (jsconfig.json, gpui-kit.d.ts); they are not ours to ship.
GENERATED_NAMES = ("gpui-kit.d.ts", "jsconfig.json")
DTS_MARK = "// Auto-generated \u2014 add `gpui-kit.d.ts` to your .gitignore."  # first line of the app's declarations
JSCONFIG_OPTIONS = {"target": "ES2022", "module": "ES2022", "moduleResolution": "bundler", "lib": ["ES2022"],
                    "checkJs": True, "strict": True, "strictNullChecks": False, "noEmit": True}
# Files our own mods and collector write while they run, under the share folder and the cache folder.
RUNTIME_SHARE = ("rest-lock.json", "rest-lock-test.json")
RUNTIME_CACHE = ("quota.json",)
UPDATE_FILES = ("auto.json", "ready.json", "previous.json", "skip.json", "installed.json", "fails.json",
                "machine.json", "lock", "notice", "notice.shown", "pending", "herdr_update.py", "update.log", ".script")

# Shell block. `claude` adds --settings <overlay> only in a herdr desktop-app
# terminal: the mark is set, and neither tmux nor the terminal herdr is around
# (both inherit the mark). claude2 is wrapped the same way when it is a function
# that runs `command claude` (which would skip our `claude`). cc and cc2 call
# `claude`, so they need nothing.
BLOCK = """@BEGIN@
# Managed by herdr-chibi install.py; remove it with: install.py --uninstall
# In a herdr desktop-app terminal, run Claude Code without the pico8 plugin (only where pico8 is installed).
# Over SSH, in tmux and in the terminal herdr, run it as usual.
__hc_pico8() {
  local __hc_f
  [ -d "$HOME/.claude/mods/pico8" ] && return 0
  for __hc_f in "$HOME"/.claude*/settings.json; do
    [ -r "$__hc_f" ] && grep -q pico8 "$__hc_f" 2>/dev/null && return 0
  done
  return 1
}
__hc_overlay() {
  local __hc_o="$HOME/.local/share/herdr-chibi/claude/herdr-settings.json" __hc_a
  [ -n "${@APP_MARK@:-}" ] && [ -z "${TMUX:-}" ] && [ -z "${HERDR_ENV:-}" ] && [ -r "$__hc_o" ] || return 1
  __hc_pico8 || return 1  # the overlay only turns pico8 off: without pico8 it would only change the person's theme and plugins
  for __hc_a in "$@"; do
    case "$__hc_a" in --settings|--settings=*) return 1;; esac
  done
  printf '%s' "$__hc_o"
}
claude() {
  local __hc_o
  if __hc_o=$(__hc_overlay "$@"); then
    command claude --settings "$__hc_o" "$@"
  else
    command claude "$@"
  fi
}
__hc_wrap() {
  local __hc_f="$1" __hc_s
  __hc_s=$(declare -f "$__hc_f" 2>/dev/null) || return 0
  case "$__hc_s" in
    *__hc_overlay*) return 0;;
    *"command claude"*) ;;
    *) return 0;;
  esac
  eval "__hc_orig_${__hc_s}"
  eval "${__hc_f}() { local __hc_o; if __hc_o=\\$(__hc_overlay \\"\\$@\\"); then __hc_orig_${__hc_f} --settings \\"\\$__hc_o\\" \\"\\$@\\"; else __hc_orig_${__hc_f} \\"\\$@\\"; fi; }"
}
__hc_wrap claude2
__hc_wrap cc2
unset -f __hc_wrap
# Codex: in an app terminal, start it with --no-daemon. Codex 0.178 runs its shells in a shared background server,
# whose shells have no HC_TERMINAL_ID and whose rollout file the TUI does not hold; without the daemon both come
# back. Not added when it is there already, with --remote or --cloud, for a subcommand that rejects it (only the
# interactive start and resume, fork and agents take it), or when this Codex has no such flag (asked once per shell).
__hc_codex_nd=
__hc_codex_flag() {
  if [ -z "$__hc_codex_nd" ]; then
    local __hc_h
    __hc_h=$(command codex --help 2>/dev/null) && [ -n "$__hc_h" ] || return 1
    case "$__hc_h" in *--no-daemon*) __hc_codex_nd=1;; *) __hc_codex_nd=0;; esac
  fi
  [ "$__hc_codex_nd" = 1 ]
}
__hc_codex_run() {
  local __hc_c="$1" __hc_a __hc_i=0
  shift
  if [ -z "${@APP_MARK@:-}" ] || [ -n "${TMUX:-}" ] || [ -n "${HERDR_ENV:-}" ]; then
    command "$__hc_c" "$@"; return
  fi
  [ "${1:-}" = e ] && { command "$__hc_c" "$@"; return; }
  for __hc_a in "$@"; do
    case "$__hc_a" in
      --no-daemon|--remote|--remote=*|--cloud|-h|--help|-V|--version)
        command "$__hc_c" "$@"; return;;
    esac
  done
  for __hc_a in "$@"; do
    __hc_i=$((__hc_i + 1))
    case "$__hc_a" in
      resume|fork|agents)
        if __hc_codex_flag; then command "$__hc_c" "${@:1:__hc_i}" --no-daemon "${@:__hc_i+1}"; else command "$__hc_c" "$@"; fi
        return;;
      exec|review|login|logout|mcp|plugin|app-server|remote-control|completion|update|doctor|sandbox|debug|queue|archive|delete|migrate-rollouts|migrate-nfs-db|unarchive|exec-server|features|help)
        command "$__hc_c" "$@"; return;;
    esac
  done
  if __hc_codex_flag; then command "$__hc_c" --no-daemon "$@"; else command "$__hc_c" "$@"; fi
}
# A codex2 that is an alias (alias codex2='CODEX_HOME=... codex', or with `command codex`) beats any function of the same name,
# so it is turned into a function that sets the same variables and goes through __hc_codex_run. Anything else in an alias
# (a second command, a pipe, an unknown program) is left alone.
__hc_codex_alias() {
  local __hc_v __hc_p
  __hc_v=$(alias "$1" 2>/dev/null) || return 0
  __hc_v=${__hc_v#*=\\'}
  __hc_v=${__hc_v%\\'}
  case "$__hc_v" in
    *"'"*|*";"*|*"&"*|*"|"*|*"<"*|*">"*|*"("*|*")"*|*'`'*) return 0;;
  esac
  case "$__hc_v" in
    "command codex") __hc_p=;;
    *" command codex") __hc_p=${__hc_v% command codex};;
    *" codex") __hc_p=${__hc_v% codex};;
    *) return 0;;
  esac
  if [ -n "$__hc_p" ]; then
    [[ $__hc_p =~ ^[A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*([[:space:]]+[A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*)*$ ]] || return 0
  fi
  unalias "$1" 2>/dev/null || return 0
  eval "$1() { $__hc_p __hc_codex_run codex \\"\\$@\\"; }"
}
__hc_codex_define() {
  case "$(type -t "$1" 2>/dev/null)" in
    alias) __hc_codex_alias "$1"; return 0;;
    file) ;;
    function) declare -f "$1" | grep -q __hc_codex_run || return 0;;  # the person's own: leave it
    *) return 0;;
  esac
  eval "$1() { __hc_codex_run $1 \\"\\$@\\"; }"
}
__hc_codex_define codex
__hc_codex_define codex2
unset -f __hc_codex_define __hc_codex_alias
if [ -f "$HOME/.local/share/herdr-chibi/shell/chibi.py" ] && ! type herdr-chibi >/dev/null 2>&1; then
  function herdr-chibi { command python3 -I "$HOME/.local/share/herdr-chibi/shell/chibi.py" "$@"; }
fi
if [[ $- == *i* && -t 1 && -f "$HOME/.local/share/herdr-chibi-update/notice" ]]; then
  __hc_notice="$HOME/.local/share/herdr-chibi-update/notice"
  command cat -- "$__hc_notice" && command mv -fT -- "$__hc_notice" "$__hc_notice.shown"
  unset __hc_notice
fi
@END@
""".replace("@BEGIN@", BEGIN).replace("@END@", END).replace("@APP_MARK@", APP_MARK)


# Added to the block with --herdr-opens-app: `herdr` opens the desktop app. Why each way out runs the terminal herdr as always:
# with any argument (hooks and scripts call it so, and the exit code must be its own); in a terminal herdr pane (HERDR_ENV: the
# person is inside the old herdr on purpose, nesting has its own message, and a window opened from inside a remote-style
# session is not what typing `herdr` there asked for); with no display (plain SSH: there is no window to open); and where
# herdr-app or python3 or the script is missing. `herdr-old` is always the terminal herdr.
HERDR_PART = """# herdr-opens-app: `herdr` with no arguments opens the desktop app and a space for this folder; `herdr-old` is the terminal herdr.
case $- in *i*)
herdr-old() { command herdr "$@"; }
__hc_herdr_app_ok() {
  [ -z "${HERDR_ENV:-}" ] && [ -r "$HOME/.local/share/herdr-chibi/shell/herdr_open.py" ] || return 1
  [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ] || [ -n "${WSL_DISTRO_NAME:-}" ] || return 1
  command -v python3 >/dev/null 2>&1 || return 1
  command -v herdr-app >/dev/null 2>&1 || command -v herdr-app.exe >/dev/null 2>&1 && return 0
  # WSL: a terminal opened before the app was installed does not have its folder on the PATH yet
  local a
  for a in "${HERDR_WIN_USERS:-/mnt/c/Users}"/*/AppData/Local/Programs/herdr-app/herdr-app.exe; do
    [ -f "$a" ] && return 0
  done
  return 1
}
herdr() {
  if [ $# -eq 0 ] && __hc_herdr_app_ok; then
    python3 "$HOME/.local/share/herdr-chibi/shell/herdr_open.py" "$PWD"
  else
    command herdr "$@"
  fi
}
;;
esac
"""


def render_block(opens_app=False):
    """The text of our ~/.bashrc block; with `opens_app`, the herdr functions too."""
    return BLOCK[:BLOCK.rindex(END)] + HERDR_PART + END + "\n" if opens_app else BLOCK


def _step(what):
    """Called before every change to disk. Tests replace it to stop a run at a chosen step."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CopyError(Exception):
    """A file did not come out as it went in (or its source reads differently each time). `path` is the file."""

    def __init__(self, message, path=None):
        super().__init__(message)
        self.path = str(path) if path else None


NOTES = set()  # said once at the end
MODE_NOTE = "the app folder ignores file modes (usual on a Windows drive): they were not applied"
RETRY_ERRNOS = (errno.EACCES, errno.EPERM, errno.EBUSY, errno.ETXTBSY)


def _raw_read(path) -> bytes:
    return Path(path).read_bytes()  # tests replace this and the two below to simulate memory and disk trouble


def _write_bytes(f, data: bytes, path=None):
    """`path` is given when the bytes go straight into a file that exists under its real name (an in-place write)."""
    f.write(data)


JOURNAL = None  # the running Installer: it records an in-place write before the file is cut short (see begin_inplace)
TEMP_PART = ".chibi-"
TEMP_RE = re.compile(r"^\..+\.chibi-[a-z0-9_]{8}$")


def _drop_cache(path):
    """Best effort: make the next read come from the disk, not from the page cache."""
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)
    except (OSError, AttributeError):
        pass


def _read_back(path) -> bytes:
    _drop_cache(path)
    return Path(path).read_bytes()


def read_stable(path) -> bytes:
    """A source file's bytes, read twice with the same answer (the memory of the machine may flip a bit)."""
    for _ in range(3):
        first = _raw_read(path)
        if _raw_read(path) == first:
            return first
    raise CopyError(f"{path} reads differently each time it is read (trouble with the memory or the disk). Nothing was changed "
                    f"for it; run the same command again.", path)


def _make_writable(path):
    try:
        os.chmod(path, stat.S_IMODE(os.stat(path).st_mode) | 0o200)  # drvfs: a missing write bit is the Windows read-only attribute
    except OSError:
        pass


def _apply_mode(path, mode):
    """chmod may be refused or ignored on a Windows drive: that is a note, not an error."""
    try:
        os.chmod(path, mode)
        if stat.S_IMODE(os.stat(path).st_mode) & 0o777 != mode & 0o777:
            NOTES.add(MODE_NOTE)
    except OSError:
        NOTES.add(MODE_NOTE)


def _inplace_write(path, data):
    """The bytes into the file itself. This cuts the file short first, so a crash in it leaves a broken file: the installer
    records the write (and keeps a copy of the file as it was) before this starts. Returns True when it did record one."""
    began = bool(JOURNAL and JOURNAL.begin_inplace(path, data))
    with open(path, "wb") as f:
        _write_bytes(f, data, path)
        f.flush()
        _fsync(f.fileno())
    return began


def _replace(tmp, path, data):
    """os.replace, tried again when the Windows side holds the file or marks it read-only; at last the bytes go in place.
    Returns True when they went in place and the write is still recorded (write_atomic ends the record once it is checked)."""
    last = None
    for i in range(5):
        try:
            os.replace(tmp, path)
            return False
        except OSError as e:
            if not isinstance(e, PermissionError) and e.errno not in RETRY_ERRNOS:
                raise
            last = e
            if i == 0:
                _make_writable(path)
            time.sleep(0.1 * (i + 1))
    try:
        return _inplace_write(path, data)
    except OSError:
        raise last


def _apply_owner(path, st):
    """Keep the owner of the file we replace, when we may (root, or a file we own: then nothing changes)."""
    try:
        if st is not None and (st.st_uid, st.st_gid) != (os.geteuid(), os.getegid()):
            os.chown(path, st.st_uid, st.st_gid)
    except OSError:
        pass


def _fsync(fd):
    try:
        os.fsync(fd)
    except OSError:
        pass


def write_atomic(path: Path, data: bytes, mode=None):
    """Write via a temp file that is read back and compared with a hash before it goes in place (once more on a mismatch),
    then read once more in place. Follows a symlink, so the link stays a link."""
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    want = sha(data)
    if mode is None:  # keep the mode of the file we replace; else what a plain open() would give
        if path.exists():
            mode = stat.S_IMODE(path.stat().st_mode)
        else:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
    got, in_place, recorded = None, False, False
    owner = os.stat(path) if path.exists() else None
    for _ in range(2):
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}{TEMP_PART}")
        try:
            with os.fdopen(fd, "wb") as f:
                _write_bytes(f, data)
                f.flush()
                _fsync(f.fileno())
            got = sha(_read_back(tmp))
            if got == want:
                _apply_mode(tmp, mode)
                _apply_owner(tmp, owner)
                recorded = _replace(tmp, path, data) or recorded
                in_place = True
                got = sha(_read_back(path))
                if got == want:
                    if recorded and JOURNAL:
                        JOURNAL.end_inplace()
                    return
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    raise CopyError(f"{path} did not read back the same twice (expected {want[:12]}, got {str(got)[:12]}). "
                    f"{'It was written, but wrong; ' if in_place else 'The file was not replaced; '}nothing else is half done: "
                    f"run the same command again to continue (files already checked are skipped), or run install.py --uninstall "
                    f"to undo. If it keeps happening, the disk or the memory of this machine is faulty.", path)


def fs_write(path: Path, data: bytes, mode=None):
    _step(f"write {path}")
    write_atomic(path, data, mode)


def fs_write_inplace(path: Path, data: bytes):
    """A file of the person's (~/.bashrc): written to a temp file and put in place whole, so a crash never leaves it cut short;
    mode and symlink target are kept (write_atomic), the owner too. A file that is not ours to replace (another owner, a folder we
    cannot write in) is written in place, after the write is recorded."""
    _step(f"write {path}")
    real = Path(os.path.realpath(path))
    if real.exists():
        if not os.access(real, os.W_OK):
            raise PermissionError(errno.EACCES, "Permission denied", str(path))
        if real.stat().st_uid != os.geteuid() or not os.access(real.parent, os.W_OK | os.X_OK):
            for _ in range(2):
                began = _inplace_write(real, data)
                if sha(_read_back(real)) == sha(data):
                    if began and JOURNAL:
                        JOURNAL.end_inplace()
                    return
            raise CopyError(f"{path} did not read back the same twice. Run the same command again, or install.py --uninstall; "
                            f"if it keeps happening, the disk or the memory of this machine is faulty.", path)
    write_atomic(real, data)


def fs_unlink(path: Path):
    _step(f"remove {path}")
    try:
        path.unlink()
    except PermissionError:  # a Windows drive: read-only attribute
        _make_writable(path)
        path.unlink()


def rmtree_force(path: Path):
    try:
        shutil.rmtree(path)
    except PermissionError:
        for root, dirs, files in os.walk(path):
            for n in dirs + files:
                try:
                    os.chmod(os.path.join(root, n), 0o700 if n in dirs else 0o600)
                except OSError:
                    pass
        shutil.rmtree(path)


# ---- Windows drives (drvfs) -------------------------------------------------------------------------------------------
RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.I)


def drvfs_root(path, mountinfo="/proc/self/mountinfo"):
    resolved = Path(path).resolve()
    match = re.match(r"^(/mnt/[A-Za-z])(/|$)", str(resolved))
    if match:
        return Path(match[1])
    best = None
    windows = False
    try:
        with open(mountinfo) as table:
            for line in table:
                left, _, right = line.partition(" - ")
                fields = left.split()
                if len(fields) < 5 or not right.split():
                    continue
                point = Path(fields[4].replace("\\040", " "))
                if not resolved.is_relative_to(point) or (best and len(point.parts) <= len(best.parts)):
                    continue
                best = point
                fs = right.split()[0]
                windows = fs == "drvfs" or (fs == "9p" and "drvfs" in line.lower())
    except OSError:
        return None
    return best if windows else None


def looks_like_drvfs(path, mountinfo="/proc/self/mountinfo") -> bool:
    return drvfs_root(path, mountinfo) is not None


def drive_unmounted(path):
    """A message when `path` is /mnt/<letter>/... and that drive is not mounted: the files would go into the Linux disk, under a
    folder that merely has the name, and the Windows app would never see them. None otherwise."""
    m = re.match(r"^/mnt/([A-Za-z])(/|$)", str(path))
    if not m or os.path.ismount(f"/mnt/{m.group(1)}"):
        return None
    return (f"/mnt/{m.group(1)} is not mounted here, so {path} would be written into the Linux disk and the Windows app would never see it. "
            f"Mount the drive (sudo mount -t drvfs {m.group(1).upper()}: /mnt/{m.group(1)}), or check [automount] in /etc/wsl.conf, then run again.")


def windows_style(text):
    """The WSL form of a Windows path (C:\\Users\\x -> /mnt/c/Users/x), or None when text is not a Windows path."""
    m = re.match(r"^([A-Za-z]):[\\/]+(.*)$", text or "")
    if not m:
        return None
    return f"/mnt/{m.group(1).lower()}/" + "/".join(x for x in re.split(r"[\\/]+", m.group(2)) if x)


TASKLIST_FALLBACK = "/mnt/c/Windows/System32/tasklist.exe"


def app_running(drive=None):
    """Only a recognizable process list can establish that Herdr is closed."""
    local = drive / "Windows/System32/tasklist.exe" if drive else None
    exe = os.environ.get("HERDR_TASKLIST") or shutil.which("tasklist.exe")
    if not exe:
        exe = local if local and local.is_file() else TASKLIST_FALLBACK
    try:
        result = subprocess.run([exe, "/FO", "CSV", "/NH"], capture_output=True, timeout=20)
        if result.returncode:
            return None
        rows = csv.reader(result.stdout.decode(errors="replace").splitlines(), strict=True)
        images = {row[0].lower() for row in rows if len(row) >= 2}
    except (OSError, subprocess.SubprocessError, csv.Error):
        return None
    if "herdr-app.exe" in images:
        return True
    if images.intersection({"system", "svchost.exe", "explorer.exe", "csrss.exe"}):
        return False
    return None


def windows_name_problems(items):
    """items: [(relative path, full path)]. What Windows cannot hold: characters, reserved names, a trailing dot or space,
    two names that differ only in case, and paths over the old 259 character limit."""
    out, seen = [], {}
    for rel, full in items:
        rel = str(rel)
        for part in Path(rel).parts:
            if re.search(r'[<>:"|?*\x00-\x1f]', part):
                out.append(f"{rel}: the name has a character Windows cannot hold (one of < > : \" | ? *)")
            elif part.endswith((" ", ".")):
                out.append(f"{rel}: a name cannot end with a dot or a space on Windows")
            elif RESERVED.match(part):
                out.append(f"{rel}: {part} is a reserved name on Windows")
            elif len(part) > 255:
                out.append(f"{rel}: a name over 255 characters")
        key = rel.lower()
        if key in seen and seen[key] != rel:
            out.append(f"{rel} and {seen[key]} differ only in case: Windows keeps one of them")
        seen.setdefault(key, rel)
        s = str(full)
        if re.match(r"^/mnt/[A-Za-z]/", s) and len(s) - 4 + 3 > 259:
            out.append(f"{rel}: the full path is longer than 259 characters")
    return out


def fs_mkdir(path: Path):
    _step(f"mkdir {path}")
    path.mkdir(exist_ok=True)


def fs_rmdir(path: Path):
    _step(f"rmdir {path}")
    path.rmdir()


def not_shipped(rel: Path) -> bool:
    """Files of the source folders that are not installed: tests, what the app writes, hidden and dependency files."""
    name = rel.name
    return (bool(SKIP_NAMES & set(rel.parts)) or name.endswith((".pyc", ".test.js", ".test.ts", ".d.ts"))
            or name == "jsconfig.json" or name.startswith("."))


def tree_files(src: Path, dest: Path):
    """(source, target) for every file that src ships into dest."""
    return [(f, dest / f.relative_to(src)) for f in sorted(src.rglob("*"))
            if f.is_file() and not not_shipped(f.relative_to(src))] if src.is_dir() else []


def app_generated(path: Path) -> bool:
    """True for a gpui-kit.d.ts or jsconfig.json that looks as the app wrote it and was not changed since.
    A file with anything else in it may be somebody's own: it is never taken for generated."""
    try:
        if path.name == "gpui-kit.d.ts":
            return path.read_bytes().startswith(DTS_MARK.encode("utf-8"))
        if path.name == "jsconfig.json":
            d = json.loads(path.read_text("utf-8"))
            return isinstance(d, dict) and "// why" in d and d.get("compilerOptions") == JSCONFIG_OPTIONS and set(d) <= {"// why", "compilerOptions"}
    except (OSError, ValueError):
        pass
    return False


def missing_dirs(d: Path):
    out = []
    while not d.exists():
        out.append(d)
        d = d.parent
    return out  # deepest first


SHIPPED_FONTS = {"jetbrains mono", "geist mono", "geist"}  # these come with the app


def layout_fonts(folder: Path):
    """The font names the layouts in folder ask for (ui_font, font), without those the app ships: {casefolded: as written}."""
    names = {}

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("ui_font", "font") and isinstance(v, str) and v.strip():
                    names.setdefault(v.strip().casefold(), v.strip())
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            walk(json.loads(f.read_text("utf-8")))
        except (OSError, ValueError):
            continue
    return {k: v for k, v in names.items() if k not in SHIPPED_FONTS}


def font_families(path: Path):
    """The family names in a .ttf/.otf name table (nameID 16, 1, and 1 without its style), casefolded; empty when unreadable."""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                return set()
            count = int.from_bytes(head[4:6], "big")
            directory = f.read(16 * min(count, 64))
            for i in range(len(directory) // 16):
                tag, _sum, off, length = directory[16 * i:16 * i + 16][:4], 0, int.from_bytes(directory[16 * i + 8:16 * i + 12], "big"), int.from_bytes(directory[16 * i + 12:16 * i + 16], "big")
                if tag == b"name" and length < 1 << 20:
                    f.seek(off)
                    table = f.read(length)
                    break
            else:
                return set()
        n, store = int.from_bytes(table[2:4], "big"), int.from_bytes(table[4:6], "big")
        got = {}
        for j in range(n):
            pid, _e, _l, nid, ln, o = (int.from_bytes(table[6 + 12 * j + 2 * k:8 + 12 * j + 2 * k], "big") for k in range(6))
            if nid in (1, 2, 16) and pid in (1, 3):
                raw = table[store + o:store + o + ln]
                text = raw.decode("utf-16-be" if pid == 3 else "latin-1", "replace")
                got.setdefault(nid, text)
        out = set()
        for nid in (16, 1):
            if got.get(nid):
                out.add(got[nid].strip().casefold())
        if got.get(1) and got.get(2) and got[2].strip().casefold() != "regular" and got[1].strip().casefold().endswith(" " + got[2].strip().casefold()):
            out.add(got[1].strip()[:-len(got[2].strip()) - 1].strip().casefold())
        return out
    except (OSError, ValueError, IndexError):
        return set()


def pick_fonts(folder: Path, wanted):
    """The font files in folder (any depth) whose family is one of the wanted names, sorted."""
    return [f for f in sorted(folder.rglob("*")) if f.is_file() and f.suffix.lower() in (".ttf", ".otf") and font_families(f) & wanted]


class BlockError(Exception):
    pass


def locate_block(text: str):
    """(start, end) of our block in text, or None. Raises BlockError on a broken pair."""
    has_b, has_e = BEGIN in text, END in text
    if not has_b and not has_e:
        return None
    if has_b != has_e or text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(END) < text.index(BEGIN):
        raise BlockError(f"expects exactly one '{BEGIN}' line followed by one '{END}' line")
    start = text.index(BEGIN)
    end = text.index(END) + len(END)
    if text[end:end + 1] == "\n":
        end += 1
    return start, end


def sep_for(original: str) -> str:
    """What we put between the original text and the block."""
    return "" if not original else ("\n" if original.endswith("\n") else "\n\n")


def render(d) -> bytes:
    return (json.dumps(d, indent=2) + "\n").encode()


def merge_claude_run(base, run):
    d = copy.deepcopy(base) if base is not None else {}
    d.setdefault("programs", {}).setdefault("claude", {})["run"] = run
    return d


class Installer:
    def __init__(self, home: Path, app=None, uninstalling=False, force=False):
        self.force = force
        self.home = home
        self.app = Path(app) if app else home / ".config/herdr-app"
        self.share = home / ".local/share/herdr-chibi"
        self.update_base = home / ".local/share/herdr-chibi-update"
        self.backup = self.share / "backup"
        self.manifest_path = self.share / "manifest.json"
        self.overlay = self.share / "claude/herdr-settings.json"
        self.bashrc = home / ".bashrc"
        global JOURNAL
        JOURNAL = self
        self._journaling = False
        self.keep_backups = set()
        self.m = self.load_manifest()
        self._saved = json.dumps(self.m, sort_keys=True) if self.manifest_path.exists() else None
        if self.m.get("app"):  # uninstall and reinstall follow the app home recorded at install time
            if self.m["app"] != str(self.app) and not uninstalling:
                sys.exit(f"error: installed for app home {self.m['app']}, not {self.app}; run --uninstall first")
            self.app = Path(self.m["app"])
        self.programs_path = self.app / "programs.json"
        message = drive_unmounted(self.app.resolve())
        if message:
            sys.exit("error: " + message + " Nothing was changed.")

    def guard_app(self):
        """The Windows app holds files of its folder open (and reads mods as they change): not while it runs, unless --force."""
        updating = "CHIBI_UPDATING" in os.environ
        if (self.force and not updating) or not looks_like_drvfs(self.app):
            return
        drive = drvfs_root(self.app)
        running = app_running(drive) if drive else app_running()
        if running:
            sys.exit(f"error: the Windows app (herdr-app.exe) is running and holds files in {self.app}. Close it (also in the tray), then run the same "
                     f"command again. Nothing was changed. --force goes on anyway.")
        if running is None:
            if updating:
                sys.exit("error: Cannot tell whether Herdr is closed. Nothing was changed.")
            print("note: could not tell whether the app is running (tasklist.exe was not found); close it before installing")

    # ---- manifest -------------------------------------------------------
    def load_manifest(self):
        if not self.manifest_path.exists():
            return {"version": 2, "files": {}, "dirs": [], "programs": None, "bashrc": None, "herdr_opens_app": False}
        try:
            m = json.loads(self.manifest_path.read_text())
            if not isinstance(m, dict) or not isinstance(m.get("files"), dict) or not isinstance(m.get("dirs"), list):
                raise ValueError("wrong shape")
        except (ValueError, UnicodeDecodeError) as e:
            sys.exit(f"error: {self.manifest_path} is damaged ({e}). Nothing was changed. "
                     f"Fix or delete it (your backups are in {self.backup}), then run again.")
        m.setdefault("programs", None)
        m.setdefault("bashrc", None)
        m.setdefault("herdr_opens_app", False)
        return m

    def save_manifest(self):
        self.m["version"] = 2
        text = json.dumps(self.m, sort_keys=True)
        if text == self._saved:
            return
        made = []
        try:
            for p in reversed(missing_dirs(self.manifest_path.parent)):
                if str(p) not in self.m["dirs"]:
                    self.m["dirs"].append(str(p))
            text = json.dumps(self.m, sort_keys=True)
            for p in reversed(missing_dirs(self.manifest_path.parent)):
                fs_mkdir(p)
                made.append(p)
            fs_write(self.manifest_path, (json.dumps(self.m, indent=2) + "\n").encode(), 0o600)
        except BaseException:
            for p in reversed(made):  # the manifest never landed: leave no stray folders
                try:
                    p.rmdir()
                except OSError:
                    pass
            raise
        self._saved = text

    # ---- helpers ---------------------------------------------------------
    def ensure_dir(self, d: Path):
        missing = missing_dirs(d)
        if not missing:
            return
        for p in reversed(missing):
            if str(p) not in self.m["dirs"]:
                self.m["dirs"].append(str(p))
        self.save_manifest()  # record first, then create
        for p in reversed(missing):
            fs_mkdir(p)

    def put_backup(self, path: Path, kind="files"):
        """Copy path under backup/<kind>/. Overwrites any earlier copy. Returns (name, mode)."""
        data = read_stable(path)
        mode = stat.S_IMODE(path.stat().st_mode)
        name = f"{kind}/{str(path).lstrip('/')}"
        dest = self.backup / name
        self.ensure_dir(dest.parent)
        fs_write(dest, data, 0o600)
        return name, mode

    def backup_bytes(self, name):
        if not name:
            return None
        p = self.backup / name
        return read_stable(p) if p.exists() else None

    # ---- writes in place: recorded first, so a crash can be mended ------------------------------------------------
    def begin_inplace(self, path, data):
        """About to cut `path` short and write it again. Keep its present bytes aside and record the write in the manifest first.
        Returns True when the write is recorded (and must be ended once it is checked)."""
        path = Path(path)
        cur = self.m.get("inplace")
        if cur and cur.get("path") == str(path):
            return True
        if self._journaling or cur:
            return False
        self._journaling = True
        try:
            was = snap = None
            if path.exists():
                old = read_stable(path)
                was = sha(old)
                snap = f"inplace/{sha(str(path).encode())[:16]}"
                self.ensure_dir((self.backup / snap).parent)
                fs_write(self.backup / snap, old, 0o600)
            self.m["inplace"] = {"path": str(path), "was": was, "snap": snap, "want": sha(data)}
            self.save_manifest()
        finally:
            self._journaling = False
        return True

    def end_inplace(self):
        rec = self.m.pop("inplace", None)
        if not rec:
            return
        self._journaling = True
        try:
            self.save_manifest()
            if rec.get("snap") and (self.backup / rec["snap"]).exists():
                try:
                    fs_unlink(self.backup / rec["snap"])
                except OSError:
                    pass
        finally:
            self._journaling = False

    def recover(self):
        """What an earlier run left half done: a file cut short by an in-place write (put back as it was before the write began),
        a ~/.bashrc cut short by an older version of this installer, and our own temp files."""
        rec = self.m.get("inplace")
        if rec:
            path = Path(rec["path"])
            cur = sha(read_stable(path)) if path.exists() else None
            if cur is not None and cur in (rec.get("want"), rec.get("was")):
                pass  # finished, or never started
            elif rec.get("was") is None:
                if path.exists():
                    fs_unlink(path)
                print(f"removed {path}, which an interrupted write had left half written")
            else:
                data = self.backup_bytes(rec.get("snap"))
                if data is None or sha(data) != rec["was"]:
                    sys.exit(f"error: {path} was cut short by an interrupted write and the copy of it that was kept aside is gone "
                             f"({self.backup / str(rec.get('snap'))}). Nothing was changed.")
                fs_write(path, data)
                print(f"put {path} back as it was before the interrupted write")
            self.end_inplace()
        self.recover_bashrc()
        self.clean_temps()

    def recover_bashrc(self):
        """A version of this installer that cut ~/.bashrc short and stopped: empty, or our block begun and not ended. The copy
        of the file made before our first change is put back (the cut file is kept under backup/edited)."""
        rec = self.m.get("bashrc")
        if not rec or not rec.get("original") or not self.bashrc.exists():
            return
        text = read_stable(self.bashrc).decode("utf-8", "surrogateescape")
        orig = self.backup_bytes(rec["original"])
        if orig is None or orig == b"":
            return
        # Cut short by a write of ours: nothing at all, a strict beginning of what the file was, or the beginning of our block
        # at the very end of the file. A block somebody changed by hand is not that.
        otext = orig.decode("utf-8", "surrogateescape")
        cut = text == "" or (len(text) < len(otext) and otext.startswith(text)) \
            or (BEGIN in text and any(len(text) - text.index(BEGIN) < len(b) and b.startswith(text[text.index(BEGIN):]) for b in (BLOCK, render_block(True))))
        if not cut:
            return
        self.put_backup(self.bashrc, kind="edited")
        fs_write_inplace(self.bashrc, orig)
        print(f"{self.bashrc} was cut short; put back as it was before our first change (the cut file is in {self.backup / 'edited'})")

    def clean_temps(self):
        """Our own half-written temp files (named .<file>.chibi-<8 characters>) in the folders we write in."""
        dirs = {self.share, self.backup, self.bashrc.parent, self.programs_path.parent, self.app}
        dirs.update(Path(k).parent for k in self.m["files"])
        dirs.update(Path(d) for d in self.m["dirs"])
        for d in sorted(dirs):
            try:
                names = os.listdir(d)
            except OSError:
                continue
            for n in names:
                if TEMP_RE.match(n) and (Path(d) / n).is_file():
                    try:
                        os.unlink(Path(d) / n)
                    except OSError:
                        pass

    # ---- install ---------------------------------------------------------
    def install(self, fonts=None, herdr_opens_app=None, replace_edits=False):
        self.guard_app()
        if herdr_opens_app is not None:
            self.m["herdr_opens_app"] = bool(herdr_opens_app)  # remembered; a later run without the flag keeps it
        self.recover()
        # Check everything that can fail before the first change.
        chosen = []
        if fonts is not None:
            wanted = layout_fonts(SRC / "layouts")
            if not wanted:
                print("no font to copy: the layouts use only fonts that ship with the app")
            elif not Path(fonts).is_dir():
                sys.exit(f"error: --fonts {fonts} is not a folder. Nothing was changed.")
            else:
                chosen = pick_fonts(Path(fonts), set(wanted))
                if not chosen:
                    sys.exit("error: no .ttf or .otf file in " + str(fonts) + " holds " + ", ".join(sorted(wanted.values())) + ". Nothing was changed.")
        programs = self.read_programs()
        have_claude = (SRC / "claude/herdr-settings.json").is_file()
        if not have_claude:
            print("claude/herdr-settings.json is missing: skipping the programs.json and ~/.bashrc steps")
        btext = None
        if self.bashrc.exists():
            btext = read_stable(self.bashrc).decode("utf-8", "surrogateescape")
            try:
                locate_block(btext)
            except BlockError as e:
                sys.exit(f"error: {self.bashrc} {e}. Nothing was changed. Fix those lines, then run again.")

        if looks_like_drvfs(self.app):
            items = [(f.relative_to(SRC), self.app / f.relative_to(SRC)) for folder in ("layouts", "mods") if (SRC / folder).is_dir()
                     for f in sorted((SRC / folder).rglob("*")) if f.is_file() and not not_shipped(f.relative_to(SRC / folder))]
            bad = windows_name_problems(items)
            if bad:
                sys.exit("error: these files cannot be copied to a Windows drive (" + str(self.app) + "):\n  " + "\n  ".join(bad) +
                         "\nNothing was changed.")
        if self.m.get("stopped"):
            print(f"resuming after a stop at {self.m['stopped'].get('path')}")
        trees = (("layouts", self.app / "layouts"), ("mods", self.app / "mods"), ("collector", self.share / "collector"),
                 ("claude", self.share / "claude"), ("shell", self.share / "shell"))
        # The updater looks for edits itself, and must be able to repair what a failed install left.
        if not replace_edits and "CHIBI_UPDATING" not in os.environ:
            pairs = [p for folder, dest in trees for p in tree_files(SRC / folder, dest)]
            pairs += [(f, self.app / "fonts" / f.name) for f in chosen]
            edited = [str(target) for f, target in pairs if self.is_edited(target, read_stable(f))]
            if edited:
                more = f"\n  and {len(edited) - 10} more" if len(edited) > 10 else ""
                sys.exit("error: these installed files have your edits:\n  " + "\n  ".join(edited[:10]) + more +
                         "\nNothing was changed. To keep your version, copy its mod or layout under a new name. "
                         f"Then run again with --replace-edits. That also saves the edited files in {self.backup / 'edited'}.")
        self.m["app"] = str(self.app)
        seen = set()
        if fonts is None:  # fonts copied by an earlier run stay
            seen.update(k for k, r in self.m["files"].items() if r.get("font"))
        try:
            for folder, dest in trees:
                for f, target in tree_files(SRC / folder, dest):
                    self.copy_file(f, target, seen)
            for f in chosen:
                self.copy_file(f, self.app / "fonts" / f.name, seen)
                self.m["files"][str(self.app / "fonts" / f.name)]["font"] = True
            self.remove_stale(seen)
            if have_claude:
                if self.m["programs"] is None and not self.has_pico8():
                    print("pico8 not found: the + menu's Claude entry is left as it is (run install.py again after installing pico8)")
                else:
                    self.merge_programs(programs)
                self.add_bashrc_block(btext)
        except CopyError as e:
            self.m["stopped"] = {"path": e.path, "when": int(time.time())}
            try:
                self.save_manifest()
            except (OSError, CopyError):
                pass
            raise
        self.m.pop("stopped", None)
        self.save_manifest()
        print(f"installed (backups in {self.backup})")
        if chosen:
            print(f"copied {len(chosen)} font files to {self.app / 'fonts'}")
        for n in sorted(NOTES):
            print(f"note: {n}")

    def is_edited(self, target: Path, data: bytes):
        """True when the person changed our copy. `data` is what would replace it."""
        key = str(target)
        rec = self.m["files"].get(key)
        if rec is None or not target.exists() or (self.m.get("stopped") or {}).get("path") == key:
            return False
        ok = {rec.get("sha"), sha(data), *rec.get("prev", [])}  # prev: what we installed before; an upgrade killed after the record
        orig = self.backup_bytes(rec.get("original"))
        if orig is not None:
            ok.add(sha(orig))
        return sha(target.read_bytes()) not in ok

    def copy_file(self, f: Path, target: Path, seen):
        data = read_stable(f)
        key = str(target)
        seen.add(key)
        rec = self.m["files"].get(key)
        cur = target.read_bytes() if target.exists() else None
        if rec is None:
            rec = {"original": None, "mode": None}
            if cur is not None:
                rec["original"], rec["mode"] = self.put_backup(target)
        elif self.is_edited(target, data):
            self.put_backup(target, kind="edited")
        if rec.get("sha") and rec["sha"] != sha(data):
            rec["prev"] = [rec["sha"], *[s for s in rec.get("prev", []) if s != rec["sha"]]][:4]
        rec["sha"] = sha(data)
        self.m["files"][key] = rec
        if cur == data:
            self.save_manifest()
            return
        self.ensure_dir(target.parent)
        self.save_manifest()
        fs_write(target, data, f.stat().st_mode & 0o7777)

    def remove_stale(self, seen):
        """Files we installed earlier whose source is gone: remove them unless edited."""
        for key in [k for k in self.m["files"] if k not in seen]:
            status = self.undo_file(Path(key), self.m["files"][key])
            if status == "kept":
                print(f"kept (edited, and no longer in the source): {key}")
            else:
                del self.m["files"][key]
                self.save_manifest()
                self.prune_dirs(Path(key).parent)

    def prune_dirs(self, d: Path):
        """Remove folders we created that are now empty, innermost first."""
        while str(d) in self.m["dirs"]:
            try:
                fs_rmdir(d)
            except OSError:
                return
            self.m["dirs"].remove(str(d))
            self.save_manifest()
            d = d.parent

    def has_pico8(self):
        """The Claude overlay only turns pico8 off. Without pico8 it would change the person's theme and plugin folders for nothing."""
        if (self.home / ".claude/mods/pico8").is_dir():
            return True
        for f in sorted(self.home.glob(".claude*/settings.json")):
            try:
                if "pico8" in f.read_text("utf-8", "replace"):
                    return True
            except OSError:
                pass
        return False

    # -- programs.json
    def read_programs(self):
        if not self.programs_path.exists():
            return None
        try:
            d = json.loads(read_stable(self.programs_path).decode("utf-8"))
            if not isinstance(d, dict) or not isinstance(d.get("programs", {}), dict) \
                    or not isinstance(d.get("programs", {}).get("claude", {}), dict):
                raise ValueError("expected an object with a `programs` object")
        except ValueError as e:
            rec = self.m["programs"]
            if rec is not None and isinstance(e, json.JSONDecodeError) and self.salvage_programs(rec, []):
                print(f"{self.programs_path} was cut short by an interrupted write; put back as it was before our first change")
                return self.read_programs()
            sys.exit(f"error: {self.programs_path} is not usable ({e}); fix or remove it, nothing was changed")
        return d

    def merge_programs(self, current):
        run = ["claude", "--settings", str(self.overlay)]
        rec = self.m["programs"]
        cur_bytes = read_stable(self.programs_path) if self.programs_path.exists() else None
        if rec is None:
            rec = {"file_original": None, "mode": None, "had_programs": current is not None and "programs" in current,
                   "had_claude": current is not None and "claude" in current.get("programs", {}),
                   "run_original": MISSING, "edited": False}
            if cur_bytes is not None:
                rec["file_original"], rec["mode"] = self.put_backup(self.programs_path)
            rec["run_original"] = (current or {}).get("programs", {}).get("claude", {}).get("run", MISSING)
        else:
            orig = self.backup_bytes(rec["file_original"])
            base = json.loads(orig) if orig else None
            if cur_bytes not in (render(merge_claude_run(base, rec["run_installed"])), orig):
                rec["edited"] = True  # something changed since we wrote it: never restore the backup wholesale
            cur_run = (current or {}).get("programs", {}).get("claude", {}).get("run", MISSING)
            if cur_run != rec["run_installed"]:
                rec["run_original"] = cur_run  # the user's own value is what to put back
        rec["run_installed"] = run
        self.m["programs"] = rec
        data = render(merge_claude_run(current, run))
        if cur_bytes == data:
            self.save_manifest()
            return
        self.ensure_dir(self.programs_path.parent)
        self.save_manifest()
        fs_write(self.programs_path, data)

    # -- ~/.bashrc
    def add_bashrc_block(self, text):
        rec = self.m["bashrc"]
        if rec is None:
            rec = {"original": None, "mode": None, "sep": ""}
            if text is not None:
                rec["original"], rec["mode"] = self.put_backup(self.bashrc)
            rec["sep"] = sep_for(text or "")
        text = text or ""
        block = render_block(self.m.get("herdr_opens_app", False))
        span = locate_block(text)
        if span:
            new = text[:span[0]] + block + text[span[1]:]
        else:
            rec["sep"] = sep_for(text)
            new = text + rec["sep"] + block
        data = new.encode("utf-8", "surrogateescape")
        self.m["bashrc"] = rec
        if self.bashrc.exists() and read_stable(self.bashrc) == data:
            self.save_manifest()
            return
        self.save_manifest()
        fs_write_inplace(self.bashrc, data)

    # ---- verify ----------------------------------------------------------
    def verify(self):
        """Read every installed file back and compare it with the checksum recorded when it was installed. 0 when all match."""
        if not self.manifest_path.exists():
            print("nothing installed")
            return 0
        bad = []
        for key, rec in sorted(self.m["files"].items()):
            try:
                cur = _read_back(key)
            except FileNotFoundError:
                bad.append(f"missing: {key}")
                continue
            except OSError as e:
                bad.append(f"cannot read: {key} ({e})")
                continue
            if sha(cur) != rec.get("sha"):
                bad.append(f"differs from what was installed (edited, or damaged in the copy): {key}")
        for line in bad:
            print(line)
        if bad:
            print(f"{len(bad)} of {len(self.m['files'])} installed files do not match. Run the same install command again to put them right.")
            return 1
        print(f"all {len(self.m['files'])} installed files match their recorded checksums")
        return 0

    # ---- uninstall -------------------------------------------------------
    def update_choice(self, choice):
        try:
            state = json.loads((self.update_base / "auto.json").read_text())
            previous = state.get("on") if isinstance(state, dict) else None
            if not isinstance(previous, bool):
                raise ValueError("invalid auto.json")
        except FileNotFoundError:
            previous = None
        except (OSError, ValueError):
            if choice is None:
                raise
            previous = None
        enable = previous is not False if choice is None else choice
        return enable, enable and not previous

    def configure_updates(self, choice=None, remove=False):
        try:
            if self.home != Path(pwd.getpwuid(os.getuid()).pw_dir):
                return
            if remove:
                flags, announce = ["--disable", "--remove"], False
            else:
                if choice is None and not (SRC / "shell/VERSION").is_file():
                    return  # a build from source has no version to compare, so it is updated by hand
                enable, announce = self.update_choice(choice)
                flags = ["--enable" if enable else "--disable"]
            engine = self.share / "shell/herdr_update.py"
            result = subprocess.run([sys.executable, "-I", str(engine), *flags], capture_output=True, text=True)
            if result.returncode:
                detail = result.stderr.strip() or result.stdout.strip()
                print(f"note: could not configure automatic updates. Use manual updates. {detail}")
            elif announce:
                print("Automatic updates are on. Herdr Chibi checks GitHub hourly and installs new versions while Herdr is closed.")
                print("Turn them off with: herdr-chibi auto off")
        except (KeyError, OSError, ValueError) as e:
            print(f"note: could not configure automatic updates. Use manual updates. {e}")

    def clean_update_files(self):
        base = self.update_base
        if base.is_symlink() or not base.is_dir():
            return
        for path in base.iterdir():
            if path.name in UPDATE_FILES and path.is_file():
                fs_unlink(path)
            elif re.fullmatch(r"src-v[0-9]+[.][0-9]+[.][0-9]+", path.name) and not path.is_symlink() and path.is_dir():
                rmtree_force(path)
        self.remove_dirs([base])

    def uninstall(self, manage_updates=False):
        if not self.manifest_path.exists():
            print("nothing to uninstall")
            return
        self.guard_app()
        self.recover()
        kept = []
        if manage_updates:
            self.configure_updates(remove=True)
        self.clean_update_files()
        self.undo_bashrc(kept)
        self.undo_programs(kept)
        for key, rec in self.m["files"].items():
            if self.undo_file(Path(key), rec) == "kept":
                kept.append(f"{key} (edited since install)")
                self.keep_backups.add(rec.get("original"))
        dirs = sorted(self.m["dirs"], key=lambda p: -len(Path(p).parts))
        self.clean_app_files(dirs, kept)
        self.clean_runtime_files()
        edited = self.backup / "edited"
        needed = {n for n in self.keep_backups if n}  # the original of anything we could not put back stays, for the person
        if self.backup.exists():
            for p in sorted(self.backup.iterdir()):
                if p == edited:
                    continue
                inside = [q for q in p.rglob("*") if q.is_file() and str(q.relative_to(self.backup)) in needed] if p.is_dir() else []
                if p.is_file() and str(p.relative_to(self.backup)) in needed:
                    continue
                if not inside:
                    _step(f"remove {p}")
                    rmtree_force(p) if p.is_dir() else fs_unlink(p)
                    continue
                for q in sorted(p.rglob("*"), key=lambda x: -len(x.parts)):  # file by file, keeping what is needed
                    if q.is_file() and str(q.relative_to(self.backup)) not in needed:
                        fs_unlink(q)
                    elif q.is_dir():
                        try:
                            fs_rmdir(q)
                        except OSError:
                            pass
        if needed:
            print(f"the originals of what was kept are in {self.backup}")
        self.remove_dirs(dirs)  # the folder holding the manifest stays until the manifest is gone
        fs_unlink(self.manifest_path)
        self.remove_dirs(dirs)
        for k in kept:
            print(f"kept: {k}")
        if edited.exists():
            print(f"your earlier edits of files we replaced are saved in {edited}")
        print("uninstalled")
        for n in sorted(NOTES):
            print(f"note: {n}")

    def clean_app_files(self, dirs, kept):
        """The app writes gpui-kit.d.ts and jsconfig.json into the mod folders it loads. In a chibi-* folder we made, they
        go with it, unless somebody changed them (then they stay, and so does the folder)."""
        mods = self.app / "mods"
        for d in dirs:
            d = Path(d)
            if d.parent != mods or not d.name.startswith("chibi-") or not d.is_dir():
                continue
            for name in GENERATED_NAMES:
                f = d / name
                if not f.is_file() and not f.is_symlink():
                    continue
                if app_generated(f):
                    fs_unlink(f)
                else:
                    kept.append(f"{f} (not as the app wrote it)")

    def clean_runtime_files(self):
        """Remove our lock, health records, quota cache and temporary files."""
        for name in RUNTIME_SHARE:
            f = self.share / name
            if f.is_file():
                fs_unlink(f)
        health = self.home / ".local/state/herdr-chibi/health"
        if health.is_dir() and not health.is_symlink() and not health.parent.is_symlink():
            owned = re.compile(r"(quota|workers|pane|tab|sessions|first|cast|procfiles)\.json(?:\.\d+\.tmp)?")
            for path in sorted(health.iterdir()):
                if owned.fullmatch(path.name) and path.is_file():
                    fs_unlink(path)
        self.remove_dirs([health, health.parent])
        cache = self.home / ".cache/herdr-chibi"
        if not cache.is_dir():
            return
        mine = [p for p in sorted(cache.iterdir()) if p.is_file() and any(p.name == n or (p.name.startswith(n + ".") and p.name.endswith(".tmp")) for n in RUNTIME_CACHE)]
        for f in mine:
            fs_unlink(f)
        if mine:
            try:
                fs_rmdir(cache)  # only when nothing else is in it
            except OSError:
                pass

    @staticmethod
    def remove_dirs(dirs):
        for d in dirs:
            if Path(d).is_dir():
                try:
                    fs_rmdir(Path(d))
                except OSError:
                    pass

    def undo_file(self, path: Path, rec):
        """Put back the original, or remove our file. Never touches an edited file."""
        orig = self.backup_bytes(rec.get("original"))
        mode = rec.get("mode")
        if mode is None and rec.get("original") and (self.backup / rec["original"]).exists():
            mode = stat.S_IMODE((self.backup / rec["original"]).stat().st_mode)
        if not path.exists():
            if orig is not None:
                fs_write(path, orig, mode)  # write_atomic recreates a deleted parent folder
            return "restored" if orig is not None else "absent"
        cur = sha(read_stable(path))
        if cur == rec.get("sha") or cur in rec.get("prev", []):  # prev: an earlier version of ours (an upgrade killed before it wrote)
            if orig is not None:
                fs_write(path, orig, mode)
                return "restored"
            fs_unlink(path)
            return "removed"
        if orig is not None and cur == sha(orig):
            return "restored"  # an interrupted install never changed it
        if orig is None and path.name in GENERATED_NAMES and app_generated(path):
            fs_unlink(path)  # an earlier install shipped it; the app has written its own since
            return "removed"
        return "kept"

    def undo_bashrc(self, kept):
        rec = self.m["bashrc"]
        if rec is None or not self.bashrc.exists():
            return
        text = read_stable(self.bashrc).decode("utf-8", "surrogateescape")
        try:
            span = locate_block(text)
        except BlockError as e:
            kept.append(f"{self.bashrc} (it {e}; remove our lines by hand)")
            self.keep_backups.add(rec.get("original"))
            return
        if span is None:
            return
        orig = self.backup_bytes(rec.get("original"))
        sep = rec.get("sep")
        if sep is None:  # written by version 1: work it out from the original
            sep = sep_for(orig.decode("utf-8", "surrogateescape")) if orig else ""
        head, tail = text[:span[0]], text[span[1]:]
        if sep and head.endswith(sep):
            head = head[:-len(sep)]
        if tail and head and not head.endswith("\n"):
            head += "\n"
        new = head + tail
        data = new.encode("utf-8", "surrogateescape")
        if not new and orig is None:
            fs_unlink(self.bashrc)
            return
        fs_write_inplace(self.bashrc, data)
        if data != (orig or b""):
            kept.append(f"{self.bashrc} (your edits; only our block was removed)")
            self.keep_backups.add(rec.get("original"))

    def undo_programs(self, kept):
        rec = self.m["programs"]
        if rec is None or not self.programs_path.exists():
            return
        raw = read_stable(self.programs_path)
        orig = self.backup_bytes(rec["file_original"])
        base = json.loads(orig) if orig else None
        mode = rec.get("mode")
        if not rec.get("edited") and raw == render(merge_claude_run(base, rec["run_installed"])):
            if orig is not None:
                fs_write(self.programs_path, orig, mode)  # untouched since we wrote it: byte-exact original
            else:
                fs_unlink(self.programs_path)
            return
        try:
            d = json.loads(raw)
        except ValueError:
            if self.salvage_programs(rec, kept):
                return
            kept.append(f"{self.programs_path} (could not read it)")
            self.keep_backups.add(rec.get("file_original"))
            return
        programs = d.get("programs") if isinstance(d, dict) else None
        claude = programs.get("claude") if isinstance(programs, dict) else None
        cur_run = claude.get("run", MISSING) if isinstance(claude, dict) else MISSING
        if cur_run == rec["run_original"]:
            return  # nothing of ours left
        if cur_run != rec["run_installed"]:
            kept.append(f"{self.programs_path} (claude `run` was changed by you)")
            self.keep_backups.add(rec.get("file_original"))
            return
        if rec["run_original"] == MISSING:
            del claude["run"]
            if not claude and not rec["had_claude"]:
                del programs["claude"]
                if not programs and not rec["had_programs"]:
                    del d["programs"]
        else:
            claude["run"] = rec["run_original"]
        if d == {} and orig is None:
            fs_unlink(self.programs_path)
        else:
            fs_write(self.programs_path, render(d))
        kept.append(f"{self.programs_path} (your edits; only claude `run` was restored)")
        self.keep_backups.add(rec.get("file_original"))

    def salvage_programs(self, rec, kept):
        """programs.json that is not JSON while the manifest says we wrote it: an interrupted write (an older version of this
        installer cut it short). The file as it was before our first change is put back, the broken one kept under backup/edited.
        False when there is nothing to put back from."""
        orig = self.backup_bytes(rec.get("file_original"))
        if orig is None and rec.get("file_original"):
            return False
        self.put_backup(self.programs_path, kind="edited")
        if orig is not None:
            fs_write(self.programs_path, orig, rec.get("mode"))
        else:
            fs_unlink(self.programs_path)
        kept.append(f"{self.programs_path} (it was cut short; put back as it was before our first change, the cut file is in {self.backup / 'edited'})")
        return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install or remove herdr-chibi.")
    ap.add_argument("--home", help="use this as the home directory (for tests); HERDR_APP_HOME is then ignored")
    ap.add_argument("--auto-update", action=argparse.BooleanOptionalAction, default=None,
                    help="check hourly and install updates while Herdr is closed (default: on, remembered)")
    ap.add_argument("--uninstall", action="store_true", help="restore what was there before")
    ap.add_argument("--verify", action="store_true", help="compare every installed file with its recorded checksum (changes nothing)")
    ap.add_argument("--fonts", metavar="DIR", help="copy the font files in DIR that the layouts name into <app home>/fonts")
    ap.add_argument("--herdr-opens-app", action=argparse.BooleanOptionalAction, default=None,
                    help="`herdr` with no arguments opens the desktop app (and a space for the folder); `herdr-old` is the terminal herdr. "
                         "Off by default, remembered; --no-herdr-opens-app turns it off again")
    ap.add_argument("--replace-edits", action="store_true",
                    help="replace installed files that you edited. Your version is saved under backup/edited first")
    ap.add_argument("--force", action="store_true", help="install or uninstall even while the Windows app seems to be running")
    ap.add_argument("--app-home", help="the app's folder (default: HERDR_APP_HOME, else ~/.config/herdr-app); on WSL a /mnt/c/... path")
    args = ap.parse_args(argv)
    env = os.environ.get("HERDR_APP_HOME") if not args.home else None
    if args.app_home:
        env = args.app_home
    if windows_style(env):
        sys.exit(f"error: {env} is a Windows path. Inside WSL give the same folder as {windows_style(env)}. Nothing was changed.")
    app = Path(os.path.abspath(os.path.expanduser(env))) if env else None
    home = Path(args.home).expanduser().resolve() if args.home else Path.home()
    try:
        inst = Installer(home, app=app, uninstalling=args.uninstall or args.verify, force=args.force)
        if args.verify:
            sys.exit(inst.verify())
        if args.uninstall:
            inst.uninstall(manage_updates=args.home is None)
        else:
            inst.install(fonts=args.fonts, herdr_opens_app=args.herdr_opens_app, replace_edits=args.replace_edits)
            if args.home is None:
                inst.configure_updates(args.auto_update)
    except CopyError as e:
        sys.exit(f"error: {e}")
    except OSError as e:
        sys.exit(f"error: {e}\nNothing is lost: run install.py again to retry, or install.py --uninstall to undo.")


if __name__ == "__main__":
    main()
