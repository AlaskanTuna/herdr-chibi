#!/usr/bin/env python3
"""Install or remove herdr-chibi.

    install.py [--home PATH] [--uninstall]

Copies layouts/ and mods/ into the herdr app home, collector/ and claude/ into
~/.local/share/herdr-chibi/, merges Claude's `run` into the app's programs.json
and adds a marked block to ~/.bashrc (a `claude` function, and wrappers for
`claude2` when it exists). Originals are saved under
~/.local/share/herdr-chibi/backup. A manifest records every change before it is
made, so a run that stops half way can be repeated or undone. --uninstall puts
back what was there and keeps any edit made since: it removes only our block,
only our `run`, and only files nobody edited. It never writes to ~/.claude or
~/.config/herdr. Standard library only.
"""
import argparse
import copy
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

APP_MARK = "HC_TERMINAL_ID"  # set by herdr-core in every app terminal
BEGIN = "# >>> herdr-chibi claude >>>"
END = "# <<< herdr-chibi claude <<<"
SRC = Path(__file__).resolve().parent
MISSING = {"missing": True}  # JSON-safe stand-in for "key was absent"
SKIP_NAMES = {"__pycache__", ".DS_Store"}

# Shell block. `claude` adds --settings <overlay> only in a herdr desktop-app
# terminal: the mark is set, and neither tmux nor the terminal herdr is around
# (both inherit the mark). claude2 is wrapped the same way when it is a function
# that runs `command claude` (which would skip our `claude`). cc and cc2 call
# `claude`, so they need nothing.
BLOCK = """@BEGIN@
# Managed by herdr-chibi install.py; remove it with: install.py --uninstall
# In a herdr desktop-app terminal, run Claude Code without the pico8 plugin.
# Over SSH, in tmux and in the terminal herdr, run it as usual.
__hc_overlay() {
  local __hc_o="$HOME/.local/share/herdr-chibi/claude/herdr-settings.json" __hc_a
  [ -n "${@APP_MARK@:-}" ] && [ -z "${TMUX:-}" ] && [ -z "${HERDR_ENV:-}" ] && [ -r "$__hc_o" ] || return 1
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
@END@
""".replace("@BEGIN@", BEGIN).replace("@END@", END).replace("@APP_MARK@", APP_MARK)


def _step(what):
    """Called before every change to disk. Tests replace it to stop a run at a chosen step."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_atomic(path: Path, data: bytes, mode=None):
    """Write via a temp file; follows a symlink, so the link stays a link."""
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if mode is None:  # keep the mode of the file we replace; else what a plain open() would give
            if path.exists():
                mode = stat.S_IMODE(path.stat().st_mode)
            else:
                umask = os.umask(0)
                os.umask(umask)
                mode = 0o666 & ~umask
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def fs_write(path: Path, data: bytes, mode=None):
    _step(f"write {path}")
    write_atomic(path, data, mode)


def fs_write_inplace(path: Path, data: bytes):
    _step(f"write {path}")
    path.write_bytes(data)  # in place: keeps a symlinked or restricted ~/.bashrc


def fs_unlink(path: Path):
    _step(f"remove {path}")
    path.unlink()


def fs_mkdir(path: Path):
    _step(f"mkdir {path}")
    path.mkdir(exist_ok=True)


def fs_rmdir(path: Path):
    _step(f"rmdir {path}")
    path.rmdir()


def missing_dirs(d: Path):
    out = []
    while not d.exists():
        out.append(d)
        d = d.parent
    return out  # deepest first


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
    def __init__(self, home: Path, app=None, uninstalling=False):
        self.home = home
        self.app = Path(app) if app else home / ".config/herdr-app"
        self.share = home / ".local/share/herdr-chibi"
        self.backup = self.share / "backup"
        self.manifest_path = self.share / "manifest.json"
        self.overlay = self.share / "claude/herdr-settings.json"
        self.bashrc = home / ".bashrc"
        self.m = self.load_manifest()
        self._saved = json.dumps(self.m, sort_keys=True) if self.manifest_path.exists() else None
        if self.m.get("app"):  # uninstall and reinstall follow the app home recorded at install time
            if self.m["app"] != str(self.app) and not uninstalling:
                sys.exit(f"error: installed for app home {self.m['app']}, not {self.app}; run --uninstall first")
            self.app = Path(self.m["app"])
        self.programs_path = self.app / "programs.json"

    # ---- manifest -------------------------------------------------------
    def load_manifest(self):
        if not self.manifest_path.exists():
            return {"version": 2, "files": {}, "dirs": [], "programs": None, "bashrc": None}
        try:
            m = json.loads(self.manifest_path.read_text())
            if not isinstance(m, dict) or not isinstance(m.get("files"), dict) or not isinstance(m.get("dirs"), list):
                raise ValueError("wrong shape")
        except (ValueError, UnicodeDecodeError) as e:
            sys.exit(f"error: {self.manifest_path} is damaged ({e}). Nothing was changed. "
                     f"Fix or delete it (your backups are in {self.backup}), then run again.")
        m.setdefault("programs", None)
        m.setdefault("bashrc", None)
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
        data = path.read_bytes()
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
        return p.read_bytes() if p.exists() else None

    # ---- install ---------------------------------------------------------
    def install(self):
        # Check everything that can fail before the first change.
        programs = self.read_programs()
        have_claude = (SRC / "claude/herdr-settings.json").is_file()
        if not have_claude:
            print("claude/herdr-settings.json is missing: skipping the programs.json and ~/.bashrc steps")
        btext = None
        if self.bashrc.exists():
            btext = self.bashrc.read_bytes().decode("utf-8", "surrogateescape")
            try:
                locate_block(btext)
            except BlockError as e:
                sys.exit(f"error: {self.bashrc} {e}. Nothing was changed. Fix those lines, then run again.")

        self.m["app"] = str(self.app)
        seen = set()
        for folder, dest in (("layouts", self.app / "layouts"), ("mods", self.app / "mods"),
                             ("collector", self.share / "collector"), ("claude", self.share / "claude")):
            self.copy_tree(SRC / folder, dest, seen)
        self.remove_stale(seen)
        if have_claude:
            self.merge_programs(programs)
            self.add_bashrc_block(btext)
        self.save_manifest()
        print(f"installed (backups in {self.backup})")

    def copy_tree(self, src: Path, dest: Path, seen):
        if not src.is_dir():
            return
        for f in sorted(src.rglob("*")):
            if not f.is_file() or SKIP_NAMES & set(f.relative_to(src).parts) or f.suffix == ".pyc":
                continue
            target = dest / f.relative_to(src)
            data = f.read_bytes()
            key = str(target)
            seen.add(key)
            rec = self.m["files"].get(key)
            cur = target.read_bytes() if target.exists() else None
            if rec is None:
                rec = {"original": None, "mode": None}
                if cur is not None:
                    rec["original"], rec["mode"] = self.put_backup(target)
            elif cur is not None:
                ok = {rec.get("sha"), sha(data)}
                orig = self.backup_bytes(rec.get("original"))
                if orig is not None:
                    ok.add(sha(orig))
                if sha(cur) not in ok:
                    self.put_backup(target, kind="edited")  # the user changed our copy: keep their version
            rec["sha"] = sha(data)
            self.m["files"][key] = rec
            if cur == data:
                self.save_manifest()
                continue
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

    # -- programs.json
    def read_programs(self):
        if not self.programs_path.exists():
            return None
        try:
            d = json.loads(self.programs_path.read_text())
            if not isinstance(d, dict) or not isinstance(d.get("programs", {}), dict) \
                    or not isinstance(d.get("programs", {}).get("claude", {}), dict):
                raise ValueError("expected an object with a `programs` object")
        except ValueError as e:
            sys.exit(f"error: {self.programs_path} is not usable ({e}); fix or remove it, nothing was changed")
        return d

    def merge_programs(self, current):
        run = ["claude", "--settings", str(self.overlay)]
        rec = self.m["programs"]
        cur_bytes = self.programs_path.read_bytes() if self.programs_path.exists() else None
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
        span = locate_block(text)
        if span:
            new = text[:span[0]] + BLOCK + text[span[1]:]
        else:
            rec["sep"] = sep_for(text)
            new = text + rec["sep"] + BLOCK
        data = new.encode("utf-8", "surrogateescape")
        self.m["bashrc"] = rec
        if self.bashrc.exists() and self.bashrc.read_bytes() == data:
            self.save_manifest()
            return
        self.save_manifest()
        fs_write_inplace(self.bashrc, data)

    # ---- uninstall -------------------------------------------------------
    def uninstall(self):
        if not self.manifest_path.exists():
            print("nothing to uninstall")
            return
        kept = []
        self.undo_bashrc(kept)
        self.undo_programs(kept)
        for key, rec in self.m["files"].items():
            if self.undo_file(Path(key), rec) == "kept":
                kept.append(f"{key} (edited since install)")
        dirs = sorted(self.m["dirs"], key=lambda p: -len(Path(p).parts))
        edited = self.backup / "edited"
        if self.backup.exists():
            for p in self.backup.iterdir():
                if p != edited:
                    _step(f"remove {p}")
                    shutil.rmtree(p) if p.is_dir() else p.unlink()
        self.remove_dirs(dirs)  # the folder holding the manifest stays until the manifest is gone
        fs_unlink(self.manifest_path)
        self.remove_dirs(dirs)
        for k in kept:
            print(f"kept: {k}")
        if edited.exists():
            print(f"your earlier edits of files we replaced are saved in {edited}")
        print("uninstalled")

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
        cur = sha(path.read_bytes())
        if cur == rec.get("sha"):
            if orig is not None:
                fs_write(path, orig, mode)
                return "restored"
            fs_unlink(path)
            return "removed"
        if orig is not None and cur == sha(orig):
            return "restored"  # an interrupted install never changed it
        return "kept"

    def undo_bashrc(self, kept):
        rec = self.m["bashrc"]
        if rec is None or not self.bashrc.exists():
            return
        text = self.bashrc.read_bytes().decode("utf-8", "surrogateescape")
        try:
            span = locate_block(text)
        except BlockError as e:
            kept.append(f"{self.bashrc} (it {e}; remove our lines by hand)")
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

    def undo_programs(self, kept):
        rec = self.m["programs"]
        if rec is None or not self.programs_path.exists():
            return
        raw = self.programs_path.read_bytes()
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
            kept.append(f"{self.programs_path} (could not read it)")
            return
        programs = d.get("programs") if isinstance(d, dict) else None
        claude = programs.get("claude") if isinstance(programs, dict) else None
        cur_run = claude.get("run", MISSING) if isinstance(claude, dict) else MISSING
        if cur_run == rec["run_original"]:
            return  # nothing of ours left
        if cur_run != rec["run_installed"]:
            kept.append(f"{self.programs_path} (claude `run` was changed by you)")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install or remove herdr-chibi.")
    ap.add_argument("--home", help="use this as the home directory (for tests); HERDR_APP_HOME is then ignored")
    ap.add_argument("--uninstall", action="store_true", help="restore what was there before")
    args = ap.parse_args(argv)
    if args.home:
        home, app = Path(args.home).expanduser().resolve(), None
    else:
        home = Path.home()
        env = os.environ.get("HERDR_APP_HOME")
        app = Path(os.path.abspath(os.path.expanduser(env))) if env else None
    try:
        inst = Installer(home, app=app, uninstalling=args.uninstall)
        inst.uninstall() if args.uninstall else inst.install()
    except OSError as e:
        sys.exit(f"error: {e}\nNothing is lost: run install.py again to retry, or install.py --uninstall to undo.")


if __name__ == "__main__":
    main()
