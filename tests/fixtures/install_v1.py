#!/usr/bin/env python3
"""Install or remove herdr-chibi.

    install.py [--home PATH] [--uninstall]

Copies layouts/ and mods/ into the herdr app home, collector/ and claude/ into
~/.local/share/herdr-chibi/, merges Claude's `run` into the app's programs.json
and adds a marked `claude` function to ~/.bashrc. Everything it replaces is
saved under ~/.local/share/herdr-chibi/backup; --uninstall puts it back and
keeps any edit made since. It never writes to ~/.claude or ~/.config/herdr.
Standard library only.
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

BLOCK = f"""{BEGIN}
# Managed by herdr-chibi install.py; remove it with: install.py --uninstall
# In a herdr desktop-app terminal, run Claude Code without the pico8 plugin.
# Over SSH, in tmux and in the terminal herdr, run it as usual.
claude() {{
  local __hc_o="$HOME/.local/share/herdr-chibi/claude/herdr-settings.json" __hc_a
  if [ -n "${{{APP_MARK}:-}}" ] && [ -z "${{TMUX:-}}" ] && [ -z "${{HERDR_ENV:-}}" ] && [ -r "$__hc_o" ]; then
    for __hc_a in "$@"; do
      case "$__hc_a" in
        --settings|--settings=*) command claude "$@"; return $?;;
      esac
    done
    command claude --settings "$__hc_o" "$@"
    return $?
  fi
  command claude "$@"
}}
{END}
"""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_atomic(path: Path, data: bytes, mode=None):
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


class Installer:
    def __init__(self, home: Path, uninstalling=False):
        self.uninstalling = uninstalling
        self.home = home
        self.app = Path(os.environ.get("HERDR_APP_HOME") or home / ".config/herdr-app").expanduser()
        self.share = home / ".local/share/herdr-chibi"
        self.backup = self.share / "backup"
        self.manifest_path = self.share / "manifest.json"
        self.overlay = self.share / "claude/herdr-settings.json"
        self.bashrc = home / ".bashrc"
        self.programs_path = self.app / "programs.json"
        self.m = self.load_manifest()
        if self.m.get("app"):  # uninstall and reinstall follow the app home recorded at install time
            if self.m["app"] != str(self.app) and not self.uninstalling:
                sys.exit(f"error: installed for app home {self.m['app']}, not {self.app}; run --uninstall first")
            self.app = Path(self.m["app"])
            self.programs_path = self.app / "programs.json"

    # ---- manifest -------------------------------------------------------
    def load_manifest(self):
        if self.manifest_path.exists():
            return json.loads(self.manifest_path.read_text())
        return {"version": 1, "files": {}, "dirs": [], "programs": None, "bashrc": None}

    def save_manifest(self):
        write_atomic(self.manifest_path, (json.dumps(self.m, indent=2) + "\n").encode())

    # ---- helpers ---------------------------------------------------------
    def ensure_dir(self, d: Path):
        missing = []
        while not d.exists():
            missing.append(d)
            d = d.parent
        for p in reversed(missing):
            p.mkdir()
            if str(p) not in self.m["dirs"]:
                self.m["dirs"].append(str(p))

    def put_backup(self, path: Path, kind="files") -> str:
        """Copy path into the backup folder; returns the name used."""
        rel = str(path).lstrip("/")
        dest = self.backup / kind / rel
        self.ensure_dir(dest.parent)
        shutil.copy2(path, dest)
        return f"{kind}/{rel}"

    def backup_path(self, name: str) -> Path:
        return self.backup / name

    # ---- install ---------------------------------------------------------
    def install(self):
        # Validate everything that can fail before the first write.
        programs = self.read_programs()
        have_claude = (SRC / "claude/herdr-settings.json").is_file()
        if not have_claude:
            print("claude/herdr-settings.json is missing: skipping the programs.json and ~/.bashrc steps")
        if self.bashrc.exists():
            self.bashrc.read_bytes()

        for folder, dest in (("layouts", self.app / "layouts"), ("mods", self.app / "mods"),
                             ("collector", self.share / "collector"), ("claude", self.share / "claude")):
            self.copy_tree(SRC / folder, dest)
        if have_claude:
            self.merge_programs(programs)
            self.add_bashrc_block()
        self.m["app"] = str(self.app)
        self.save_manifest()
        print(f"installed (backups in {self.backup})")

    def copy_tree(self, src: Path, dest: Path):
        if not src.is_dir():
            return
        for f in sorted(src.rglob("*")):
            if not f.is_file() or SKIP_NAMES & set(f.relative_to(src).parts) or f.suffix == ".pyc":
                continue
            target = dest / f.relative_to(src)
            data = f.read_bytes()
            key = str(target)
            rec = self.m["files"].get(key)
            if target.exists() and rec is None:
                rec = {"original": self.put_backup(target)}
            elif target.exists() and sha(target.read_bytes()) not in (rec["sha"], sha(data)):
                self.put_backup(target, kind="edited")  # the user changed our copy: keep their version
            if rec is None:
                rec = {"original": None}
            if not target.exists() or target.read_bytes() != data:
                self.ensure_dir(target.parent)
                write_atomic(target, data, f.stat().st_mode & 0o7777)
            rec["sha"] = sha(data)
            self.m["files"][key] = rec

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
        prev = self.m["programs"]
        if prev is None:
            rec = {"file_original": None, "had_programs": False, "had_claude": False, "run_original": MISSING}
            if self.programs_path.exists():
                rec["file_original"] = self.put_backup(self.programs_path)
        else:
            rec = prev
        d = copy.deepcopy(current) if current is not None else {}
        if prev is None:
            rec["had_programs"] = "programs" in d
            rec["had_claude"] = "claude" in d.get("programs", {})
        claude = d.setdefault("programs", {}).setdefault("claude", {})
        cur_run = claude.get("run", MISSING)
        if prev is None or cur_run != prev["run_installed"]:
            rec["run_original"] = cur_run  # what to put back on uninstall
        claude["run"] = run
        rec["run_installed"] = run
        data = (json.dumps(d, indent=2) + "\n").encode()
        if not self.programs_path.exists() or self.programs_path.read_bytes() != data:
            self.ensure_dir(self.programs_path.parent)
            write_atomic(self.programs_path, data)
        rec["sha"] = sha(data)
        self.m["programs"] = rec

    # -- ~/.bashrc
    def add_bashrc_block(self):
        prev = self.m["bashrc"]
        rec = prev or {"original": None, "existed": self.bashrc.exists()}
        if prev is None and self.bashrc.exists():
            rec["original"] = self.put_backup(self.bashrc)
        text = self.bashrc.read_bytes().decode("utf-8", "surrogateescape") if self.bashrc.exists() else ""
        if BEGIN in text and END in text:
            head, rest = text.split(BEGIN, 1)
            tail = rest.split(END, 1)[1]
            tail = tail[1:] if tail.startswith("\n") else tail
            new = head + BLOCK + tail
        else:
            sep = "" if not text else ("\n" if text.endswith("\n") else "\n\n")
            new = text + sep + BLOCK
        data = new.encode("utf-8", "surrogateescape")
        if not self.bashrc.exists() or self.bashrc.read_bytes() != data:
            self.bashrc.write_bytes(data)  # in place: keeps a symlinked or restricted ~/.bashrc
        rec["sha"] = sha(data)
        self.m["bashrc"] = rec

    # ---- uninstall -------------------------------------------------------
    def uninstall(self):
        if not self.manifest_path.exists():
            print("nothing to uninstall")
            return
        kept = []
        self.undo_bashrc(kept)
        self.undo_programs(kept)
        for key, rec in self.m["files"].items():
            self.undo_file(Path(key), rec, kept)
        shutil.rmtree(self.backup, ignore_errors=True)
        self.manifest_path.unlink()
        for d in sorted(self.m["dirs"], key=lambda p: -len(Path(p).parts)):
            try:
                Path(d).rmdir()
            except OSError:
                pass
        for k in kept:
            print(f"kept (edited since install): {k}")
        print("uninstalled")

    def undo_file(self, path: Path, rec, kept):
        if not path.exists():
            if rec["original"]:
                shutil.copy2(self.backup_path(rec["original"]), path)
            return
        if sha(path.read_bytes()) != rec["sha"]:
            kept.append(str(path))
        elif rec["original"]:
            shutil.copy2(self.backup_path(rec["original"]), path)
        else:
            path.unlink()

    def undo_bashrc(self, kept):
        rec = self.m["bashrc"]
        if rec is None or not self.bashrc.exists():
            return
        raw = self.bashrc.read_bytes()
        if sha(raw) == rec["sha"]:
            if rec["original"]:
                self.bashrc.write_bytes(self.backup_path(rec["original"]).read_bytes())
            else:
                self.bashrc.unlink()
            return
        text = raw.decode("utf-8", "surrogateescape")
        if BEGIN not in text or END not in text:
            return
        head, rest = text.split(BEGIN, 1)
        tail = rest.split(END, 1)[1]
        tail = tail[1:] if tail.startswith("\n") else tail
        if head.endswith("\n\n"):
            head = head[:-1]  # the blank line we added before the block
        new = head + tail
        if new:
            self.bashrc.write_bytes(new.encode("utf-8", "surrogateescape"))
        else:
            self.bashrc.unlink()
        kept.append(f"{self.bashrc} (your edits; only our block was removed)")

    def undo_programs(self, kept):
        rec = self.m["programs"]
        if rec is None or not self.programs_path.exists():
            return
        raw = self.programs_path.read_bytes()
        if sha(raw) == rec["sha"]:
            if rec["file_original"]:
                shutil.copy2(self.backup_path(rec["file_original"]), self.programs_path)
            else:
                self.programs_path.unlink()
            return
        try:
            d = json.loads(raw)
            claude = d["programs"]["claude"]
        except (ValueError, KeyError, TypeError):
            kept.append(f"{self.programs_path} (could not read it)")
            return
        if claude.get("run") != rec["run_installed"]:
            kept.append(f"{self.programs_path} (claude `run` was changed by you)")
            return
        if rec["run_original"] == MISSING:
            del claude["run"]
            if not claude and not rec["had_claude"]:
                del d["programs"]["claude"]
                if not d["programs"] and not rec["had_programs"]:
                    del d["programs"]
        else:
            claude["run"] = rec["run_original"]
        write_atomic(self.programs_path, (json.dumps(d, indent=2) + "\n").encode())
        kept.append(f"{self.programs_path} (your edits; only claude `run` was restored)")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Install or remove herdr-chibi.")
    ap.add_argument("--home", help="use this as the home directory (for tests)")
    ap.add_argument("--uninstall", action="store_true", help="restore what was there before")
    args = ap.parse_args(argv)
    home = Path(args.home).expanduser().resolve() if args.home else Path.home()
    inst = Installer(home, uninstalling=args.uninstall)
    inst.uninstall() if args.uninstall else inst.install()


if __name__ == "__main__":
    main()
