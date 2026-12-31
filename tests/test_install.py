"""Tests for install.py. Everything runs against a fake home in tmp_path."""
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import time
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SHARE = ".local/share/herdr-chibi"
OVERLAY_REL = f"{SHARE}/claude/herdr-settings.json"
BEGIN = "# >>> herdr-chibi claude >>>"
END = "# <<< herdr-chibi claude <<<"

BASHRC = """# ~/.bashrc: executed by bash(1) for non-login shells.

# If not running interactively, don't do anything
case $- in
    *i*) ;;
      *) return;;
esac

alias ll='ls -l'
HISTSIZE=1000
"""

PROGRAMS = {
    "programs": {
        "lazygit": {"name": "Git", "tile": "#f05032"},
        "claude": {"name": "Claude Mine", "tile": "#d77757"},
    },
    "shells": ["xonsh"],
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def snapshot(root):
    """Every file (bytes + mode) and every directory under root."""
    snap = {}
    for p in sorted(Path(root).rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            snap[rel] = ("l", os.readlink(p))
        elif p.is_dir():
            snap[rel] = ("d",)
        else:
            snap[rel] = ("f", p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
    return snap


@pytest.fixture
def src(tmp_path):
    """A copy of the source tree plus layouts/ and mods/ that later tasks will add."""
    s = tmp_path / "src"
    s.mkdir()
    shutil.copy(os.environ.get("INSTALL_PY") or ROOT / "install.py", s / "install.py")
    shutil.copytree(ROOT / "claude", s / "claude")
    shutil.copytree(ROOT / "collector", s / "collector", ignore=shutil.ignore_patterns("__pycache__"))
    (s / "layouts").mkdir()
    (s / "layouts" / "chibi.json").write_text('{"title": "Chibi"}\n')
    (s / "mods" / "chibi-cast").mkdir(parents=True)
    (s / "mods" / "chibi-cast" / "main.js").write_text("// cast\n")
    (s / "mods" / "chibi-cast" / "mod.json").write_text('{"place": "left"}\n')
    return s


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / ".claude/mods/pico8/hooks").mkdir(parents=True)
    (h / ".claude/settings.json").write_text('{"theme": "custom:pico8:x"}\n')
    (h / ".claude/mods/pico8/hooks/vitals.ts").write_text("// pico8\n")
    (h / ".config/herdr").mkdir(parents=True)
    (h / ".config/herdr/config.toml").write_text("# herdr\n")
    (h / ".bashrc").write_text(BASHRC)
    # Suppress Ubuntu's interactive sudo hint in the disposable login.
    (h / ".hushlogin").touch()
    (h / ".config/herdr-app").mkdir()
    (h / ".config/herdr-app/programs.json").write_text(json.dumps(PROGRAMS, indent=4) + "\n")
    return h


def run(src, home, *args, env=None, flag=True):
    """Run install.py. flag=False: no --home, HOME points at the fake home instead."""
    e = {k: v for k, v in os.environ.items() if k != "HERDR_APP_HOME"}
    e["HOME"] = str(home.parent / "not-the-home") if flag else str(home)  # flag: proves --home is used
    e.update(env or {})
    cmd = [sys.executable, str(src / "install.py")] + (["--home", str(home)] if flag else []) + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, env=e)


def install(src, home, **kw):
    r = run(src, home, **kw)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def uninstall(src, home, **kw):
    r = run(src, home, "--uninstall", **kw)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def programs(home):
    return json.loads((home / ".config/herdr-app/programs.json").read_text())


# ---- Step 1: round trip and untouched files ---------------------------------

def test_install_then_uninstall_is_byte_identical(src, home):
    before = snapshot(home)
    install(src, home)
    assert snapshot(home) != before
    uninstall(src, home)
    assert snapshot(home) == before


def test_round_trip_on_an_empty_home(src, tmp_path):
    h = tmp_path / "bare"
    (h / ".claude/mods/pico8").mkdir(parents=True)
    before = snapshot(h)
    install(src, h)
    assert (h / ".bashrc").exists()
    assert (h / ".config/herdr-app/programs.json").exists()
    uninstall(src, h)
    assert snapshot(h) == before


def test_round_trip_on_an_empty_home_without_pico8_leaves_programs_json_alone(src, tmp_path):
    h = tmp_path / "bare"
    h.mkdir()
    r = install(src, h)
    assert (h / ".bashrc").exists()
    assert not (h / ".config/herdr-app/programs.json").exists()
    assert "pico8 not found" in r.stdout
    uninstall(src, h)
    assert snapshot(h) == {}


def test_never_touches_claude_settings_pico8_or_herdr(src, home):
    guarded = [".claude", ".config/herdr"]
    before = {g: snapshot(home / g) for g in guarded}
    install(src, home)
    assert {g: snapshot(home / g) for g in guarded} == before
    uninstall(src, home)
    assert {g: snapshot(home / g) for g in guarded} == before


# ---- Step 2: the overlay ------------------------------------------------------

def test_overlay_loads_only_the_speed_plugin_and_sets_dark_theme():
    data = json.loads((ROOT / "claude/herdr-settings.json").read_text())
    assert data == {"env": {"CLAUDE_CODE_PLUGIN_DIRS": f"~/{SHARE}/claude/chibi-tps"}, "theme": "dark"}


def test_the_overlay_names_a_plugin_that_is_installed(src, home):
    install(src, home)
    plugin = home / SHARE / "claude/chibi-tps"
    assert json.loads((plugin / ".claude-plugin/plugin.json").read_text())["name"] == "chibi-tps"
    modules = json.loads((plugin / "hooks/hooks.json").read_text())["modules"]
    assert all((plugin / "hooks" / m).is_file() for m in modules) and not list(plugin.rglob("*.test.ts"))


# ---- Copy by folder -----------------------------------------------------------

def test_copies_each_folder_to_its_place(src, home):
    install(src, home)
    app = home / ".config/herdr-app"
    assert (app / "layouts/chibi.json").read_text() == '{"title": "Chibi"}\n'
    assert (app / "mods/chibi-cast/main.js").read_text() == "// cast\n"
    assert (app / "mods/chibi-cast/mod.json").exists()
    assert (home / SHARE / "collector/chibi_data.py").exists()
    assert (home / OVERLAY_REL).exists()
    assert not list((home / SHARE).rglob("__pycache__"))


def test_new_files_in_a_folder_are_picked_up(src, home):
    (src / "layouts" / "later.json").write_text("{}\n")
    (src / "claude" / "extra.txt").write_text("x\n")
    install(src, home)
    assert (home / ".config/herdr-app/layouts/later.json").exists()
    assert (home / SHARE / "claude/extra.txt").exists()


def test_herdr_app_home_variable_moves_layouts_and_mods(src, home, tmp_path):
    other = tmp_path / "elsewhere"
    install(src, home, env={"HERDR_APP_HOME": str(other)}, flag=False)
    assert (other / "layouts/chibi.json").exists()
    assert (other / "mods/chibi-cast/main.js").exists()
    assert json.loads((other / "programs.json").read_text())["programs"]["claude"]["run"]
    assert not (home / ".config/herdr-app/layouts").exists()
    before_programs = (home / ".config/herdr-app/programs.json").read_bytes()
    uninstall(src, home, env={"HERDR_APP_HOME": str(other)}, flag=False)
    assert not other.exists() or not any(other.iterdir())
    assert (home / ".config/herdr-app/programs.json").read_bytes() == before_programs


def test_uninstall_follows_the_app_home_recorded_at_install(src, home, tmp_path):
    other = tmp_path / "elsewhere"
    before = snapshot(home)
    install(src, home, env={"HERDR_APP_HOME": str(other)}, flag=False)
    uninstall(src, home, flag=False)  # no variable this time
    assert snapshot(home) == before
    assert not other.exists() or not any(other.iterdir())


def test_install_for_another_app_home_asks_for_uninstall_first(src, home, tmp_path):
    install(src, home, flag=False)
    before = snapshot(home)
    r = run(src, home, env={"HERDR_APP_HOME": str(tmp_path / "elsewhere")}, flag=False)
    assert r.returncode != 0 and "--uninstall" in r.stdout + r.stderr
    assert snapshot(home) == before


def test_missing_source_folders_are_fine(src, home):
    shutil.rmtree(src / "layouts")
    shutil.rmtree(src / "mods")
    shutil.rmtree(src / "collector")
    before = snapshot(home)
    install(src, home)
    assert not (home / ".config/herdr-app/layouts").exists()
    assert (home / OVERLAY_REL).exists()
    uninstall(src, home)
    assert snapshot(home) == before


def test_missing_claude_folder_skips_claude_wiring(src, home):
    shutil.rmtree(src / "claude")
    before = snapshot(home)
    r = install(src, home)
    assert "claude" in (r.stdout + r.stderr).lower()
    assert BEGIN not in (home / ".bashrc").read_text()
    assert "run" not in programs(home)["programs"]["claude"]
    uninstall(src, home)
    assert snapshot(home) == before


# ---- programs.json ------------------------------------------------------------

def test_programs_json_run_uses_overlay_and_keeps_other_entries(src, home):
    install(src, home)
    p = programs(home)
    assert p["programs"]["claude"]["run"] == ["claude", "--settings", str(home / OVERLAY_REL)]
    assert p["programs"]["claude"]["name"] == "Claude Mine"
    assert p["programs"]["lazygit"] == PROGRAMS["programs"]["lazygit"]
    assert p["shells"] == ["xonsh"]


def test_programs_json_is_created_when_missing(src, home):
    (home / ".config/herdr-app/programs.json").unlink()
    install(src, home)
    assert programs(home)["programs"]["claude"]["run"][0] == "claude"


def test_created_programs_json_has_a_normal_mode(src, home):
    (home / ".config/herdr-app/programs.json").unlink()
    install(src, home)
    umask = os.umask(0)
    os.umask(umask)
    mode = stat.S_IMODE((home / ".config/herdr-app/programs.json").stat().st_mode)
    assert mode == 0o666 & ~umask


def test_existing_programs_json_keeps_its_mode(src, home):
    f = home / ".config/herdr-app/programs.json"
    f.chmod(0o640)
    before = snapshot(home)
    install(src, home)
    assert stat.S_IMODE(f.stat().st_mode) == 0o640
    uninstall(src, home)
    assert snapshot(home) == before


def test_invalid_programs_json_aborts_without_changes(src, home):
    (home / ".config/herdr-app/programs.json").write_text("{ nope")
    before = snapshot(home)
    r = run(src, home)
    assert r.returncode != 0
    assert "programs.json" in r.stdout + r.stderr
    assert snapshot(home) == before


def test_programs_json_edit_after_install_is_kept(src, home):
    install(src, home)
    f = home / ".config/herdr-app/programs.json"
    d = json.loads(f.read_text())
    d["programs"]["nvim"] = {"name": "Vim"}
    f.write_text(json.dumps(d))
    uninstall(src, home)
    d = programs(home)
    assert d["programs"]["nvim"] == {"name": "Vim"}
    assert d["programs"]["claude"] == {"name": "Claude Mine", "tile": "#d77757"}
    assert d["programs"]["lazygit"] == PROGRAMS["programs"]["lazygit"]


def test_programs_json_edit_after_install_keeps_a_created_file_minus_our_entry(src, home):
    (home / ".config/herdr-app/programs.json").unlink()
    install(src, home)
    f = home / ".config/herdr-app/programs.json"
    d = json.loads(f.read_text())
    d["programs"]["nvim"] = {"name": "Vim"}
    f.write_text(json.dumps(d))
    uninstall(src, home)
    assert programs(home) == {"programs": {"nvim": {"name": "Vim"}}}


def test_programs_json_run_changed_by_user_is_left_alone(src, home):
    install(src, home)
    f = home / ".config/herdr-app/programs.json"
    d = json.loads(f.read_text())
    d["programs"]["claude"]["run"] = ["my-claude"]
    f.write_text(json.dumps(d))
    uninstall(src, home)
    assert programs(home)["programs"]["claude"]["run"] == ["my-claude"]


# ---- Backups, reinstall, uninstall --------------------------------------------

def test_originals_are_backed_up_under_share(src, home):
    install(src, home)
    backups = [p for p in (home / SHARE / "backup").rglob("*") if p.is_file()]
    blobs = [p.read_bytes() for p in backups]
    assert BASHRC.encode() in blobs
    assert (json.dumps(PROGRAMS, indent=4) + "\n").encode() in blobs


def test_second_install_changes_nothing_and_one_uninstall_restores(src, home):
    before = snapshot(home)
    install(src, home)
    once = snapshot(home)
    install(src, home)
    assert snapshot(home) == once
    uninstall(src, home)
    assert snapshot(home) == before


def test_reinstall_picks_up_new_source_files(src, home):
    before = snapshot(home)
    install(src, home)
    (src / "layouts" / "later.json").write_text("{}\n")
    (src / "mods/chibi-cast/main.js").write_text("// cast v2\n")
    install(src, home)
    assert (home / ".config/herdr-app/mods/chibi-cast/main.js").read_text() == "// cast v2\n"
    uninstall(src, home)
    assert snapshot(home) == before


def test_reinstall_stops_at_a_user_edit_and_changes_nothing(src, home):
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.write_text("// my own tweak\n")
    (src / "mods/chibi-cast/main.js").write_text("// cast v2\n")
    (src / "layouts/chibi.json").write_text('{"title": "Chibi v2"}\n')
    before = snapshot(home)
    r = run(src, home)
    assert r.returncode != 0
    assert str(f) in r.stderr and "--replace-edits" in r.stderr and "Nothing was changed" in r.stderr
    assert snapshot(home) == before


def test_replace_edits_installs_and_saves_the_edit(src, home):
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.write_text("// my own tweak\n")
    (src / "mods/chibi-cast/main.js").write_text("// cast v2\n")
    r = run(src, home, "--replace-edits")
    assert r.returncode == 0, r.stderr
    assert f.read_text() == "// cast v2\n"
    saved = [p.read_text() for p in (home / SHARE / "backup/edited").rglob("*") if p.is_file()]
    assert saved == ["// my own tweak\n"]
    install(src, home)  # nothing is edited any more


def test_reinstall_repairs_a_missing_file_and_leaves_own_mods(src, home):
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.unlink()
    mine = home / ".config/herdr-app/mods/my-cast/main.js"
    mine.parent.mkdir()
    mine.write_text("// mine\n")
    install(src, home)
    assert f.read_text() == "// cast\n" and mine.read_text() == "// mine\n"


def test_an_edit_that_equals_the_new_version_is_no_obstacle(src, home):
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    for file in (f, src / "mods/chibi-cast/main.js"):
        file.write_text("// cast v2\n")
    install(src, home)


def test_the_updater_is_not_stopped_by_a_damaged_file(src, home):
    """It has checked for edits itself, and a retry after a failed install must repair what that install left."""
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.write_text("// half")
    install(src, home, env={"CHIBI_UPDATING": "1"})
    assert f.read_text() == "// cast\n"


def test_uninstall_keeps_an_edited_installed_file(src, home):
    before = snapshot(home)
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.write_text("// my own tweak\n")
    r = uninstall(src, home)
    assert f.read_text() == "// my own tweak\n"
    assert "main.js" in r.stdout
    assert not (home / ".config/herdr-app/layouts").exists()
    assert not (home / SHARE / "collector").exists()
    after = snapshot(home)
    # everything outside the kept file's folders matches the original
    for k, v in before.items():
        assert after.get(k) == v, k


def test_uninstall_without_an_install_is_a_no_op(src, home):
    before = snapshot(home)
    uninstall(src, home)
    assert snapshot(home) == before


# ---- ~/.bashrc ----------------------------------------------------------------

def test_bashrc_block_is_marked_and_comes_after_the_interactive_guard(src, home):
    install(src, home)
    text = (home / ".bashrc").read_text()
    assert text.startswith(BASHRC)
    assert text.count(BEGIN) == 1 and text.count(END) == 1
    assert text.index("return;;") < text.index(BEGIN) < text.index(END)


def test_bashrc_edit_after_install_is_kept(src, home):
    install(src, home)
    f = home / ".bashrc"
    f.write_text("export EDITOR=nvim\n" + f.read_text() + "alias gs='git status'\n")
    uninstall(src, home)
    assert f.read_text() == "export EDITOR=nvim\n" + BASHRC + "alias gs='git status'\n"


def test_bashrc_without_trailing_newline(src, home):
    f = home / ".bashrc"
    f.write_text("alias a=b")
    before = snapshot(home)
    install(src, home)
    assert f.read_text().startswith("alias a=b\n")
    uninstall(src, home)
    assert snapshot(home) == before


def test_function_is_defined_for_interactive_shells_only(src, home):
    install(src, home)
    base = {"PATH": os.environ["PATH"], "HOME": str(home)}
    r = subprocess.run(["bash", "-i", "-c", "type -t claude"], env=base,
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.stdout.strip() == "function", r.stdout + r.stderr
    r = subprocess.run(["bash", "-c", "type -t claude"], env={**base, "BASH_ENV": str(home / ".bashrc")},
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.stdout.strip() != "function"


# ---- The claude function ------------------------------------------------------

@pytest.fixture
def shell(src, home, tmp_path):
    install(src, home)
    text = (home / ".bashrc").read_text()
    block = text[text.index(BEGIN): text.index(END) + len(END)]
    blockfile = tmp_path / "block.sh"
    blockfile.write_text(block + "\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text('#!/bin/sh\nprintf "%s\\0" "$@" > "$OUT"\nprintf "%s" "${CLAUDE_CONFIG_DIR-unset}" > "$OUT.cfg"\nexit "${FAKE_RC:-0}"\n')
    fake.chmod(0o755)
    out = tmp_path / "argv"

    def call(*args, env=None, rc=0, pre="", cmd="claude"):
        e = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(home), "OUT": str(out),
             "BLOCK": str(blockfile), "FAKE_RC": str(rc)}
        e.update(env or {})
        e = {k: v for k, v in e.items() if v is not None}
        if out.exists():
            out.unlink()
        script = f'{pre}\nsource "$BLOCK"\n{cmd} "$@"'
        r = subprocess.run(["bash", "-c", script, "bash", *args],
                           env=e, capture_output=True, text=True)
        argv = out.read_bytes().decode().split("\0")[:-1] if out.exists() else None
        return r, argv

    call.overlay = str(home / OVERLAY_REL)
    call.block = blockfile
    call.out = tmp_path
    call.home = home
    return call


def test_mark_set_adds_the_overlay(shell):
    r, argv = shell("--model", "x", env={"HC_TERMINAL_ID": "t1"})
    assert argv == ["--settings", shell.overlay, "--model", "x"]


def test_mark_unset_runs_plain(shell):
    r, argv = shell("--model", "x")
    assert argv == ["--model", "x"]


@pytest.mark.parametrize("var", ["TMUX", "HERDR_ENV"])
def test_tmux_or_terminal_herdr_runs_plain_even_with_the_mark(shell, var):
    r, argv = shell("hello", env={"HC_TERMINAL_ID": "t1", var: "1"})
    assert argv == ["hello"]


def test_explicit_settings_is_respected(shell):
    r, argv = shell("--settings", "/my.json", "hi", env={"HC_TERMINAL_ID": "t1"})
    assert argv == ["--settings", "/my.json", "hi"]
    r, argv = shell("--settings=/my.json", env={"HC_TERMINAL_ID": "t1"})
    assert argv == ["--settings=/my.json"]


def test_missing_overlay_falls_back_to_plain(shell):
    Path(shell.overlay).unlink()
    r, argv = shell("hi", env={"HC_TERMINAL_ID": "t1"})
    assert argv == ["hi"]
    assert r.returncode == 0


def test_empty_mark_counts_as_unset(shell):
    r, argv = shell("hi", env={"HC_TERMINAL_ID": ""})
    assert argv == ["hi"]


@pytest.mark.parametrize("rc", [0, 1, 7, 130])
def test_exit_code_is_preserved(shell, rc):
    r, _ = shell("hi", env={"HC_TERMINAL_ID": "t1"}, rc=rc)
    assert r.returncode == rc
    r, _ = shell("hi", rc=rc)
    assert r.returncode == rc
    r, _ = shell("--settings", "/my.json", env={"HC_TERMINAL_ID": "t1"}, rc=rc)
    assert r.returncode == rc


def test_arguments_with_spaces_and_quotes_are_preserved(shell):
    args = ["fix the 'bug' in \"a b\"", "", "--flag=a b", "$HOME", "*"]
    r, argv = shell(*args, env={"HC_TERMINAL_ID": "t1"})
    assert argv == ["--settings", shell.overlay, *args]


@pytest.mark.parametrize("args", [["auth", "status"], ["--version"], ["mcp", "list"], ["-p", "hi"]])
def test_subcommands_and_flags_still_reach_claude(shell, args):
    r, argv = shell(*args, env={"HC_TERMINAL_ID": "t1"})
    assert argv[-len(args):] == args
    assert r.returncode == 0
    r, argv = shell(*args)
    assert argv == args


def test_function_leaves_no_variables_behind(shell):
    e = {"HC_TERMINAL_ID": "t1"}
    r, _ = shell("hi", env=e)
    assert r.returncode == 0
    script = 'source "$BLOCK"; claude hi; compgen -v | grep "^__hc_" | grep -vx "__hc_codex_nd" | grep -c . || true'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env={
        "PATH": f"{Path(shell.home).parent / 'bin'}:/usr/bin:/bin", "HOME": str(shell.home),
        "BLOCK": str(Path(shell.home).parent / "block.sh"), "OUT": "/dev/null", **e})
    assert out.stdout.strip() == "0", out.stdout + out.stderr


# ==== Fix round 1 ===============================================================

def append(path, text):
    path.write_text(path.read_text() + text)


def test_edits_survive_install_install_uninstall(src, home):
    """The critical one: a second install must not turn edits into 'ours'."""
    install(src, home)
    append(home / ".bashrc", "alias mine='echo mine'\n")
    f = home / ".config/herdr-app/programs.json"
    d = json.loads(f.read_text())
    d["programs"]["mine"] = {"name": "Mine"}
    f.write_text(json.dumps(d))
    install(src, home)
    uninstall(src, home)
    assert (home / ".bashrc").read_text() == BASHRC + "alias mine='echo mine'\n"
    d = programs(home)
    assert d["programs"]["mine"] == {"name": "Mine"}
    assert d["programs"]["claude"] == PROGRAMS["programs"]["claude"]
    assert d["programs"]["lazygit"] == PROGRAMS["programs"]["lazygit"]


def test_edits_survive_when_programs_json_and_bashrc_did_not_exist(src, tmp_path):
    h = tmp_path / "bare"
    (h / ".claude/mods/pico8").mkdir(parents=True)
    install(src, h)
    append(h / ".bashrc", "alias mine=1\n")
    f = h / ".config/herdr-app/programs.json"
    f.write_text(json.dumps({"programs": {"mine": {"name": "M"}, "claude": {"run": ["claude", "--settings", str(h / OVERLAY_REL)]}}}))
    install(src, h)
    uninstall(src, h)
    assert (h / ".bashrc").read_text() == "alias mine=1\n"
    assert programs(h) == {"programs": {"mine": {"name": "M"}}}


def test_user_changed_run_survives_a_reinstall(src, home):
    install(src, home)
    f = home / ".config/herdr-app/programs.json"
    d = json.loads(f.read_text())
    d["programs"]["claude"]["run"] = ["my-claude"]
    f.write_text(json.dumps(d))
    install(src, home)  # replaces it with ours; the user's value is what goes back
    uninstall(src, home)
    assert programs(home)["programs"]["claude"]["run"] == ["my-claude"]


def test_untouched_files_come_back_byte_identical_with_odd_endings(src, home):
    (home / ".bashrc").write_text("alias a=b")  # no final newline
    (home / ".config/herdr-app/programs.json").write_text('{"programs":{"x":{"name":"X"}}}')  # compact, no newline
    before = snapshot(home)
    install(src, home)
    install(src, home)
    uninstall(src, home)
    assert snapshot(home) == before


def test_home_flag_ignores_herdr_app_home(src, home, tmp_path):
    other = tmp_path / "x"
    r = run(src, home, env={"HERDR_APP_HOME": str(other)})
    assert r.returncode == 0, r.stderr
    assert not other.exists()
    assert (home / ".config/herdr-app/mods/chibi-cast/main.js").exists()
    assert (home / ".config/herdr-app/layouts/chibi.json").exists()


# ---- failures at every step -----------------------------------------------------

class Stop(Exception):
    pass


def load_module(src):
    spec = importlib.util.spec_from_file_location("chibi_install", src / "install.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def with_fault(mod, home, n, action):
    """Run action(Installer); raise Stop at the n-th disk change. Returns (stopped, steps)."""
    steps = []

    def step(what):
        steps.append(what)
        if len(steps) == n:
            raise Stop(what)

    mod._step = step
    try:
        action(mod.Installer(home, app=home / ".config/herdr-app"))
        return False, steps
    except Stop:
        return True, steps
    finally:
        mod._step = lambda what: None


def do_install(inst):
    inst.install()


def do_uninstall(inst):
    inst.uninstall()


def fresh(tmp_path, home, name):
    dest = tmp_path / name
    shutil.copytree(home, dest, symlinks=True)
    return dest


def bare_home(tmp_path):
    h = tmp_path / "bare-home"
    h.mkdir()
    return h


@pytest.mark.parametrize("kind", ["rich", "bare"])
def test_install_stopped_at_any_step_can_be_retried_or_undone(src, home, tmp_path, kind, capsys):
    base = home if kind == "rich" else bare_home(tmp_path)
    original = snapshot(base)
    mod = load_module(src)
    total = len(with_fault(mod, fresh(tmp_path, base, "count"), 10**9, do_install)[1])
    assert total > 10
    for n in range(1, total + 1):
        h = fresh(tmp_path, base, f"retry{n}")
        stopped, steps = with_fault(mod, h, n, do_install)
        assert stopped
        with_fault(mod, h, 10**9, do_install)  # retry
        with_fault(mod, h, 10**9, do_uninstall)
        assert snapshot(h) == original, f"retry after stop at step {n}: {steps[n - 1]}"

        h = fresh(tmp_path, base, f"direct{n}")
        with_fault(mod, h, n, do_install)
        with_fault(mod, h, 10**9, do_uninstall)
        assert snapshot(h) == original, f"uninstall after stop at step {n}: {steps[n - 1]}"
        shutil.rmtree(tmp_path / f"retry{n}")
        shutil.rmtree(tmp_path / f"direct{n}")


@pytest.mark.parametrize("kind", ["rich", "bare"])
def test_uninstall_stopped_at_any_step_can_be_repeated(src, home, tmp_path, kind):
    base = home if kind == "rich" else bare_home(tmp_path)
    original = snapshot(base)
    mod = load_module(src)
    def installed_home(name):
        h = fresh(tmp_path, base, name)
        with_fault(mod, h, 10**9, do_install)
        return h

    steps = with_fault(mod, installed_home("count"), 10**9, do_uninstall)[1]
    gone = next(i for i, w in enumerate(steps, 1) if w.startswith("remove") and w.endswith("manifest.json"))
    for n in range(1, len(steps) + 1):
        h = installed_home(f"u{n}")
        assert with_fault(mod, h, n, do_uninstall)[0]
        with_fault(mod, h, 10**9, do_uninstall)
        if n <= gone:
            assert snapshot(h) == original, f"repeat after stop at uninstall step {n}: {steps[n - 1]}"
        else:  # the manifest is already gone: only empty folders of ours can be left, never a file
            files = lambda snap: {k: v for k, v in snap.items() if v[0] != "d"}
            assert files(snapshot(h)) == files(original), f"step {n}: {steps[n - 1]}"
        shutil.rmtree(h)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores file modes")
def test_read_only_bashrc_fails_cleanly_and_can_be_retried_or_undone(src, home):
    f = home / ".bashrc"
    f.chmod(0o444)
    before = snapshot(home)
    r = run(src, home)
    assert r.returncode != 0 and "error" in r.stderr.lower() and "--uninstall" in r.stderr
    assert "Traceback" not in r.stderr
    f.chmod(0o644)
    install(src, home)  # the retry must not choke on a read-only backup
    uninstall(src, home)
    f.chmod(0o444)
    assert snapshot(home) == before
    # and a direct uninstall after the failure
    h2 = home
    r = run(src, h2)
    f.chmod(0o444)
    assert r.returncode != 0
    uninstall(src, home)
    assert snapshot(home) == before


def test_backups_are_never_read_only_so_they_can_be_replaced(src, home):
    (home / ".bashrc").chmod(0o444)
    f = home / ".bashrc"
    f.chmod(0o644)
    install(src, home)
    for p in (home / SHARE / "backup").rglob("*"):
        if p.is_file():
            assert os.access(p, os.W_OK)


def test_uninstall_keeps_the_edited_folder_and_prints_its_path(src, home):
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.write_text("// my own tweak\n")
    (src / "mods/chibi-cast/main.js").write_text("// cast v2\n")
    assert run(src, home, "--replace-edits").returncode == 0
    r = uninstall(src, home)
    kept = home / SHARE / "backup/edited"
    assert str(kept) in r.stdout
    assert [p.read_text() for p in kept.rglob("*") if p.is_file()] == ["// my own tweak\n"]
    assert not (home / SHARE / "manifest.json").exists()
    assert not (home / SHARE / "collector").exists()


# ---- damaged state ----------------------------------------------------------------

@pytest.mark.parametrize("content", ["{ nope", "[]", '{"files": 3, "dirs": []}', ""])
@pytest.mark.parametrize("args", [[], ["--uninstall"]])
def test_damaged_manifest_stops_with_its_name_and_changes_nothing(src, home, content, args):
    install(src, home)
    (home / SHARE / "manifest.json").write_text(content)
    before = snapshot(home)
    r = run(src, home, *args)
    assert r.returncode != 0
    assert "manifest.json" in r.stderr and "Traceback" not in r.stderr
    assert snapshot(home) == before


def test_begin_marker_without_end_stops_install_and_changes_nothing(src, home):
    (home / ".bashrc").write_text(BASHRC + BEGIN + "\nclaude() { :; }\n")
    before = snapshot(home)
    r = run(src, home)
    assert r.returncode != 0 and BEGIN in r.stderr and ".bashrc" in r.stderr
    assert snapshot(home) == before


def test_end_marker_without_begin_stops_install(src, home):
    (home / ".bashrc").write_text(BASHRC + END + "\n")
    before = snapshot(home)
    assert run(src, home).returncode != 0
    assert snapshot(home) == before


def test_uninstall_with_a_broken_block_leaves_bashrc_and_says_so(src, home):
    install(src, home)
    f = home / ".bashrc"
    f.write_text(f.read_text().replace(END, "# gone"))
    before = f.read_bytes()
    r = uninstall(src, home)
    assert f.read_bytes() == before
    assert ".bashrc" in r.stdout


def test_symlinked_programs_json_stays_a_symlink(src, home, tmp_path):
    real = tmp_path / "dotfiles/programs.json"
    real.parent.mkdir()
    f = home / ".config/herdr-app/programs.json"
    real.write_bytes(f.read_bytes())
    f.unlink()
    f.symlink_to(real)
    before = snapshot(home)
    original = real.read_bytes()
    install(src, home)
    assert f.is_symlink() and os.readlink(f) == str(real)
    assert json.loads(real.read_text())["programs"]["claude"]["run"][0] == "claude"
    uninstall(src, home)
    assert f.is_symlink() and os.readlink(f) == str(real)
    assert real.read_bytes() == original
    assert snapshot(home) == before


def test_reinstall_removes_files_whose_source_is_gone(src, home):
    before = snapshot(home)
    install(src, home)
    (src / "layouts/chibi.json").unlink()
    shutil.rmtree(src / "mods/chibi-cast")
    install(src, home)
    assert not (home / ".config/herdr-app/layouts/chibi.json").exists()
    assert not (home / ".config/herdr-app/mods/chibi-cast").exists()
    uninstall(src, home)
    assert snapshot(home) == before


def test_reinstall_keeps_a_stale_file_the_user_edited(src, home):
    install(src, home)
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.write_text("// mine\n")
    shutil.rmtree(src / "mods/chibi-cast")
    r = install(src, home)
    assert f.read_text() == "// mine\n"
    assert "main.js" in r.stdout
    uninstall(src, home)
    assert f.read_text() == "// mine\n"


def test_stale_file_that_replaced_an_original_goes_back_to_it(src, home):
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.parent.mkdir(parents=True)
    f.write_text("// theirs\n")
    install(src, home)
    assert f.read_text() == "// cast\n"
    shutil.rmtree(src / "mods/chibi-cast")
    install(src, home)
    assert f.read_text() == "// theirs\n"


def test_uninstall_survives_a_deleted_parent_folder(src, home):
    f = home / ".config/herdr-app/mods/chibi-cast/main.js"
    f.parent.mkdir(parents=True)
    f.write_text("// theirs\n")
    install(src, home)
    shutil.rmtree(home / ".config/herdr-app/mods")
    shutil.rmtree(home / ".config/herdr-app/layouts")
    shutil.rmtree(home / SHARE / "collector")
    uninstall(src, home)
    assert f.read_text() == "// theirs\n"


# ---- claude2 and cc2 ------------------------------------------------------------------

CLAUDE2 = 'claude2() { CLAUDE_CONFIG_DIR=$HOME/.claude-2 command claude "$@"; }\n'
CC = 'cc() { claude --dangerously-skip-permissions "$@"; }\n'
CC2 = 'cc2() { CLAUDE_CONFIG_DIR=$HOME/.claude-2 cc "$@"; }\n'
MARK = {"HC_TERMINAL_ID": "t1"}


def test_claude2_gets_the_overlay_in_an_app_terminal_and_keeps_its_config_dir(shell):
    r, argv = shell("x", env=MARK, pre=CLAUDE2, cmd="claude2")
    assert argv == ["--settings", shell.overlay, "x"]
    assert (shell.out / "argv.cfg").read_text() == str(shell.home / ".claude-2")


@pytest.mark.parametrize("env", [{}, {"HC_TERMINAL_ID": "t1", "TMUX": "x"}, {"HC_TERMINAL_ID": "t1", "HERDR_ENV": "1"}, {"HC_TERMINAL_ID": ""}])
def test_claude2_is_untouched_elsewhere(shell, env):
    r, argv = shell("x", env=env, pre=CLAUDE2, cmd="claude2")
    assert argv == ["x"]
    assert (shell.out / "argv.cfg").read_text() == str(shell.home / ".claude-2")


def test_claude2_with_explicit_settings_gets_no_second_flag(shell):
    r, argv = shell("--settings", "/my.json", "x", env=MARK, pre=CLAUDE2, cmd="claude2")
    assert argv == ["--settings", "/my.json", "x"]


@pytest.mark.parametrize("rc", [0, 3, 130])
def test_claude2_exit_code_and_awkward_args(shell, rc):
    args = ["a b", "", "'q'", "$HOME"]
    r, argv = shell(*args, env=MARK, pre=CLAUDE2, cmd="claude2", rc=rc)
    assert r.returncode == rc
    assert argv == ["--settings", shell.overlay, *args]


def test_cc2_through_cc_gets_the_flag_exactly_once(shell):
    r, argv = shell("opus", env=MARK, pre=CLAUDE2 + CC + CC2, cmd="cc2")
    assert argv == ["--settings", shell.overlay, "--dangerously-skip-permissions", "opus"]
    assert (shell.out / "argv.cfg").read_text() == str(shell.home / ".claude-2")
    r, argv = shell("opus", pre=CLAUDE2 + CC + CC2, cmd="cc2")
    assert argv == ["--dangerously-skip-permissions", "opus"]


def test_cc2_that_calls_claude2_gets_the_flag_once(shell):
    r, argv = shell("x", env=MARK, pre=CLAUDE2 + 'cc2() { claude2 "$@"; }\n', cmd="cc2")
    assert argv == ["--settings", shell.overlay, "x"]


def test_cc2_that_runs_command_claude_directly_is_wrapped_too(shell):
    r, argv = shell("x", env=MARK, pre='cc2() { command claude "$@"; }\n', cmd="cc2")
    assert argv == ["--settings", shell.overlay, "x"]
    r, argv = shell("x", pre='cc2() { command claude "$@"; }\n', cmd="cc2")
    assert argv == ["x"]


def test_missing_claude2_and_cc2_stay_undefined(shell):
    for name in ("claude2", "cc2"):
        r = subprocess.run(["bash", "-c", f'source "$BLOCK"; type -t {name} || echo none'],
                           env={"PATH": os.environ["PATH"], "HOME": str(shell.home), "BLOCK": str(shell.block)},
                           capture_output=True, text=True)
        assert r.stdout.strip() == "none", name


def test_sourcing_twice_does_not_wrap_twice(shell):
    r, argv = shell("x", env=MARK, pre=CLAUDE2, cmd='source "$BLOCK"; source "$BLOCK"; claude2')
    assert argv == ["--settings", shell.overlay, "x"]
    r, argv = shell("x", env=MARK, pre=CLAUDE2, cmd=f'{CLAUDE2.strip()}; source "$BLOCK"; claude2')
    assert argv == ["--settings", shell.overlay, "x"]


def test_bashrc_end_to_end_with_claude2_defined_before_our_block(src, home, tmp_path):
    (home / ".bashrc").write_text(BASHRC + CLAUDE2 + CC + CC2)
    install(src, home)
    text = (home / ".bashrc").read_text()
    assert text.index("claude2()") < text.index(BEGIN)
    bindir = tmp_path / "bin2"
    bindir.mkdir()
    fake = bindir / "claude"
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$OUT"\n')
    fake.chmod(0o755)
    out = tmp_path / "out2"
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "HOME": str(home), "OUT": str(out), **MARK}
    for cmd, expect in (("claude2 hi", f"--settings {home / OVERLAY_REL} hi"),
                        ("cc2 hi", f"--settings {home / OVERLAY_REL} --dangerously-skip-permissions hi")):
        subprocess.run(["bash", "-i", "-c", cmd], env=env, stdin=subprocess.DEVNULL, capture_output=True)
        assert out.read_text().strip() == expect, cmd
    env.pop("HC_TERMINAL_ID")
    subprocess.run(["bash", "-i", "-c", "claude2 hi"], env=env, stdin=subprocess.DEVNULL, capture_output=True)
    assert out.read_text().strip() == "hi"


# ---- upgrading from version 1 -----------------------------------------------------------

V1 = Path(__file__).resolve().parent / "fixtures/install_v1.py"


@pytest.fixture
def src_v1(src, tmp_path):
    s = tmp_path / "src_v1"
    shutil.copytree(src, s)
    shutil.copy(V1, s / "install.py")
    return s


def test_upgrade_from_version_1_then_uninstall_gives_the_true_original(src, src_v1, home):
    before = snapshot(home)
    install(src_v1, home)
    assert BEGIN in (home / ".bashrc").read_text()
    install(src, home)
    text = (home / ".bashrc").read_text()
    assert text.count(BEGIN) == 1 and "__hc_wrap" in text
    assert json.loads((home / SHARE / "manifest.json").read_text())["version"] == 2
    install(src, home)  # and again: nothing moves
    uninstall(src, home)
    assert snapshot(home) == before


def test_upgrade_from_version_1_keeps_edits_made_before_and_after(src, src_v1, home):
    install(src_v1, home)
    append(home / ".bashrc", "alias before='x'\n")
    f = home / ".config/herdr-app/programs.json"
    d = json.loads(f.read_text())
    d["programs"]["before"] = {"name": "B"}
    f.write_text(json.dumps(d))
    install(src, home)
    append(home / ".bashrc", "alias after='y'\n")
    uninstall(src, home)
    assert (home / ".bashrc").read_text() == BASHRC + "alias before='x'\nalias after='y'\n"
    d = programs(home)
    assert d["programs"]["before"] == {"name": "B"}
    assert d["programs"]["claude"] == PROGRAMS["programs"]["claude"]


def test_upgrade_from_version_1_on_a_bare_home(src, src_v1, tmp_path):
    h = tmp_path / "bare"
    h.mkdir()
    install(src_v1, h)
    install(src, h)
    uninstall(src, h)
    assert snapshot(h) == {}


def test_version_1_uninstall_still_works_on_its_own(src_v1, home):
    before = snapshot(home)
    install(src_v1, home)
    uninstall(src_v1, home)
    assert snapshot(home) == before


# ---- tests and generated files, and what the app and our own tools leave behind -----------------

DTS_HEAD = "// Auto-generated — add `gpui-kit.d.ts` to your .gitignore.\n//\n// The built-in modules, as TypeScript declarations, for gpui-shell 0.7.1.\n"
JSCONFIG = json.dumps({
    "// why": ["Written once by gpui-shell, then yours: an existing jsconfig.json or", "tsconfig.json is never replaced."],
    "compilerOptions": {"target": "ES2022", "module": "ES2022", "moduleResolution": "bundler", "lib": ["ES2022"],
                        "checkJs": True, "strict": True, "strictNullChecks": False, "noEmit": True},
}, indent=2) + "\n"
CAST = ".config/herdr-app/mods/chibi-cast"


def app_writes(home, dts=DTS_HEAD + "declare const a: 1;\n", jsconfig=JSCONFIG):
    """What the app puts into a mod folder it loads."""
    d = home / CAST
    (d / "gpui-kit.d.ts").write_text(dts)
    (d / "jsconfig.json").write_text(jsconfig)


def runtime_leftovers(home):
    """What our own mods and collector write while they run."""
    (home / SHARE / "rest-lock.json").write_text('{"holder": null}\n')
    (home / SHARE / "rest-lock-test.json").write_text("{}\n")
    c = home / ".cache/herdr-chibi"
    c.mkdir(parents=True, exist_ok=True)
    (c / "quota.json").write_text("{}\n")
    (c / "quota.json.4242.tmp").write_text("{}\n")


def test_tests_and_generated_files_are_not_installed(src, home):
    d = src / "mods/chibi-cast"
    (d / "main.test.js").write_text("// test\n")
    (d / "gpui-kit.d.ts").write_text(DTS_HEAD)
    (d / "jsconfig.json").write_text(JSCONFIG)
    (d / "other.d.ts").write_text("// d\n")
    (d / ".hidden").write_text("h\n")
    (d / "node_modules").mkdir()
    (d / "node_modules/x.js").write_text("x\n")
    (d / "art").mkdir()
    (d / "art/deep.test.js").write_text("// t\n")
    (d / "art/pic.png").write_text("png\n")
    install(src, home)
    got = sorted(str(p.relative_to(home / CAST)) for p in (home / CAST).rglob("*") if p.is_file())
    assert got == ["art/pic.png", "main.js", "mod.json"]


def test_uninstall_removes_what_the_app_and_our_tools_wrote_and_leaves_the_home_as_it_was(src, home):
    (home / ".cache").mkdir()
    before = snapshot(home)
    install(src, home)
    app_writes(home)
    runtime_leftovers(home)
    uninstall(src, home)
    assert snapshot(home) == before


def test_uninstall_keeps_a_jsconfig_the_person_changed_and_its_folder(src, home):
    install(src, home)
    app_writes(home, jsconfig=JSCONFIG.replace('"strict": true', '"strict": false'))
    r = uninstall(src, home)
    assert (home / CAST / "jsconfig.json").exists()
    assert not (home / CAST / "gpui-kit.d.ts").exists() and not (home / CAST / "main.js").exists()
    assert "jsconfig.json" in r.stdout


def test_uninstall_keeps_a_file_the_person_made_in_a_mod_folder(src, home):
    install(src, home)
    app_writes(home)
    (home / CAST / "notes.txt").write_text("mine\n")
    (home / CAST / "gpui-kit.d.ts").write_text("// my own declarations\n")
    uninstall(src, home)
    assert (home / CAST / "notes.txt").read_text() == "mine\n"
    assert (home / CAST / "gpui-kit.d.ts").read_text() == "// my own declarations\n"
    assert not (home / CAST / "main.js").exists()


def test_uninstall_keeps_a_runtime_folder_that_holds_other_files(src, home):
    install(src, home)
    runtime_leftovers(home)
    (home / ".cache/herdr-chibi/other.txt").write_text("not ours\n")
    (home / SHARE / "notes.txt").write_text("not ours\n")
    uninstall(src, home)
    assert (home / ".cache/herdr-chibi/other.txt").exists() and (home / SHARE / "notes.txt").exists()
    assert not (home / ".cache/herdr-chibi/quota.json").exists() and not (home / SHARE / "rest-lock.json").exists()
    assert not (home / ".cache/herdr-chibi/quota.json.4242.tmp").exists()


def test_uninstall_does_not_touch_a_cache_folder_it_never_emptied(src, home):
    (home / ".cache/herdr-chibi").mkdir(parents=True)
    before = snapshot(home)
    install(src, home)
    uninstall(src, home)
    assert snapshot(home) == before


F3571C3 = Path(__file__).resolve().parent / "fixtures/install_f3571c3.py"


@pytest.fixture
def src_old(src, tmp_path):
    """The source as it was, with the installer of commit f3571c3 (the one installed in the real home)."""
    s = tmp_path / "src_old"
    shutil.copytree(src, s)
    shutil.copy(F3571C3, s / "install.py")
    return s


def test_upgrading_over_f3571c3_drops_the_files_it_installed_by_mistake(src, src_old, home):
    (home / ".cache").mkdir()
    before = snapshot(home)
    d = src_old / "mods/chibi-cast"
    (d / "main.test.js").write_text("// test\n")
    (d / "gpui-kit.d.ts").write_text(DTS_HEAD + "old\n")
    (d / "jsconfig.json").write_text(JSCONFIG)
    install(src_old, home)
    assert (home / CAST / "main.test.js").exists() and (home / CAST / "gpui-kit.d.ts").exists()
    (home / CAST / "gpui-kit.d.ts").write_text(DTS_HEAD + "rewritten by a newer app\n")  # the app rewrites it
    install(src, home)  # the new source has none of them
    assert sorted(p.name for p in (home / CAST).iterdir()) == ["main.js", "mod.json"]
    runtime_leftovers(home)
    uninstall(src, home)
    assert snapshot(home) == before


def test_upgrading_over_f3571c3_keeps_an_edited_test_file(src, src_old, home):
    d = src_old / "mods/chibi-cast"
    (d / "main.test.js").write_text("// test\n")
    install(src_old, home)
    (home / CAST / "main.test.js").write_text("// my version\n")
    r = install(src, home)
    assert (home / CAST / "main.test.js").read_text() == "// my version\n"
    assert "main.test.js" in r.stdout
    uninstall(src, home)
    assert (home / CAST / "main.test.js").read_text() == "// my version\n"


def test_upgrading_over_f3571c3_with_only_the_collector_and_claude_installed(src, src_old, home):
    """The real home today: layouts and mods were not part of that install yet."""
    for p in ("layouts", "mods"):
        shutil.rmtree(src_old / p)
    before = snapshot(home)
    install(src_old, home)
    install(src, home)
    assert (home / CAST / "main.js").exists()
    uninstall(src, home)
    assert snapshot(home) == before


# ---- codex and codex2 in an app terminal ---------------------------------------------------------

@pytest.fixture
def cshell(src, home, tmp_path):
    """The block sourced in a shell with a fake codex (its --help names --no-daemon unless HELP=old) and a codex2 script."""
    install(src, home)
    text = (home / ".bashrc").read_text()
    block = tmp_path / "cblock.sh"
    block.write_text(text[text.index(BEGIN): text.index(END) + len(END)] + "\n")
    bindir = tmp_path / "cbin"
    bindir.mkdir()
    fake = bindir / "codex"
    fake.write_text('#!/bin/sh\n'
                    'if [ "$1" = "--help" ]; then\n'
                    '  [ "$HELP" = old ] && echo "Options: --model" || echo "Options: --model --no-daemon  Run without the shared server"\n'
                    '  echo probe >> "$OUT.probes"; exit 0\n'
                    'fi\n'
                    'printf "%s\\0" "$@" > "$OUT"\nprintf "%s" "${CODEX_HOME-unset}" > "$OUT.cfg"\nexit "${FAKE_RC:-0}"\n')
    fake.chmod(0o755)
    two = bindir / "codex2"
    two.write_text('#!/usr/bin/env bash\nexport CODEX_HOME="$HOME/.codex-2"\nexec codex "$@"\n')
    two.chmod(0o755)
    out = tmp_path / "cargv"

    def call(*args, env=None, rc=0, pre="", cmd="codex", mark=True):
        e = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(home), "OUT": str(out), "BLOCK": str(block), "FAKE_RC": str(rc)}
        if mark:
            e["HC_TERMINAL_ID"] = "t1"
        e.update(env or {})
        for p in (out, Path(f"{out}.probes")):
            if p.exists():
                p.unlink()
        r = subprocess.run(["bash", "-c", f'{pre}\nsource "$BLOCK"\n{cmd} "$@"', "bash", *args], env=e, capture_output=True, text=True)
        argv = out.read_bytes().decode().split("\0")[:-1] if out.exists() else None
        return r, argv

    call.out, call.block, call.bindir = out, block, bindir
    return call


@pytest.mark.parametrize("cmd", ["codex", "codex2"])
@pytest.mark.parametrize("args,want", [
    ([], ["--no-daemon"]),
    (["fix the bug"], ["--no-daemon", "fix the bug"]),
    (["-m", "gpt-6", "hi"], ["--no-daemon", "-m", "gpt-6", "hi"]),
    (["--search", "-C", "/tmp/x"], ["--no-daemon", "--search", "-C", "/tmp/x"]),
    (["resume", "--last"], ["resume", "--no-daemon", "--last"]),
    (["resume"], ["resume", "--no-daemon"]),
    (["fork", "--last"], ["fork", "--no-daemon", "--last"]),
    (["agents"], ["agents", "--no-daemon"]),
    (["-m", "x", "resume", "abc"], ["-m", "x", "resume", "--no-daemon", "abc"]),
])
def test_codex_in_an_app_terminal_runs_without_the_daemon(cshell, cmd, args, want):
    r, argv = cshell(*args, cmd=cmd)
    assert argv == want and r.returncode == 0, r.stderr


@pytest.mark.parametrize("args", [
    ["--no-daemon"], ["--no-daemon", "hi"], ["hi", "--no-daemon"], ["resume", "--no-daemon"],
    ["--remote", "ws://h:1"], ["--remote=ws://h:1", "hi"], ["--cloud"],
    ["exec", "hi"], ["e", "hi"], ["review"], ["login"], ["logout"], ["mcp", "list"], ["plugin", "list"], ["app-server"],
    ["remote-control"], ["completion", "bash"], ["update"], ["doctor"], ["sandbox", "ls"], ["debug"], ["queue", "x"],
    ["archive", "x"], ["delete", "x"], ["features", "list"], ["help"], ["exec-server"],
    ["-m", "x", "exec", "hi"], ["-h"], ["--version"], ["-V"],
])
def test_codex_is_left_alone_where_the_flag_is_not_wanted_or_rejected(cshell, args):
    for cmd in ("codex", "codex2"):
        r, argv = cshell(*args, cmd=cmd)
        assert argv == args and r.returncode == 0, r.stderr


@pytest.mark.parametrize("env,mark", [({}, False), ({"HC_TERMINAL_ID": ""}, True), ({"TMUX": "x"}, True), ({"HERDR_ENV": "1"}, True)])
def test_codex_outside_an_app_terminal_runs_plain(cshell, env, mark):
    for cmd in ("codex", "codex2"):
        r, argv = cshell("hi", env=env, mark=mark, cmd=cmd)
        assert argv == ["hi"] and r.returncode == 0


def test_an_older_codex_without_the_flag_still_starts(cshell):
    r, argv = cshell("hi", env={"HELP": "old"})
    assert argv == ["hi"] and r.returncode == 0
    r, argv = cshell(env={"HELP": "old"}, cmd="codex2")
    assert argv == [""]  # no arguments: the fake writes one empty record
    r, argv = cshell("resume", env={"HELP": "old"})
    assert argv == ["resume"]


def test_the_flag_probe_runs_once_per_shell(cshell):
    r, argv = cshell(cmd="codex a; codex b; codex2 c; codex")
    assert argv == ["--no-daemon"]
    assert Path(f"{cshell.out}.probes").read_text().count("probe") == 1


def test_no_probe_when_the_flag_is_not_wanted(cshell):
    cshell("exec", "hi")
    assert not Path(f"{cshell.out}.probes").exists()
    cshell("--no-daemon")
    assert not Path(f"{cshell.out}.probes").exists()
    cshell("hi", mark=False)
    assert not Path(f"{cshell.out}.probes").exists()


@pytest.mark.parametrize("rc", [0, 1, 7, 130])
def test_codex_exit_code_is_preserved(cshell, rc):
    assert cshell("hi", rc=rc)[0].returncode == rc
    assert cshell("hi", rc=rc, cmd="codex2")[0].returncode == rc
    assert cshell("exec", "hi", rc=rc)[0].returncode == rc


def test_codex_arguments_with_spaces_and_quotes_are_preserved(cshell):
    args = ["fix the 'bug' in \"a b\"", "", "--flag=a b", "$HOME", "*"]
    r, argv = cshell(*args)
    assert argv == ["--no-daemon", *args]
    r, argv = cshell("resume", *args)
    assert argv == ["resume", "--no-daemon", *args]


def test_codex2_keeps_its_own_config_folder(cshell):
    cshell("hi", cmd="codex2")
    assert Path(f"{cshell.out}.cfg").read_text().endswith("/.codex-2")


def test_a_codex_function_of_the_person_is_not_replaced(cshell):
    r, argv = cshell("x", pre='codex() { command codex --mine "$@"; }')
    assert argv == ["--mine", "x"]
    r, argv = cshell("x", pre='codex2() { command codex2 --mine "$@"; }', cmd="codex2")
    assert argv == ["--mine", "x"]


def test_codex2_that_does_not_exist_stays_undefined(cshell):
    (cshell.bindir / "codex2").unlink()
    r = subprocess.run(["bash", "-c", 'source "$BLOCK"; type -t codex2 || echo none; type -t codex'],
                       env={"PATH": f"{cshell.bindir}:/usr/bin:/bin", "HOME": "/nonexistent", "BLOCK": str(cshell.block)},
                       capture_output=True, text=True)
    assert r.stdout.split() == ["none", "function"]


def test_sourcing_the_block_twice_does_not_wrap_codex_twice(cshell):
    r, argv = cshell("hi", pre='source "$BLOCK"')
    assert argv == ["--no-daemon", "hi"]
    assert Path(f"{cshell.out}.probes").read_text().count("probe") == 1


# ---- an app home on a Windows drive (/mnt/c in WSL: drvfs) --------------------------------------------------------
# drvfs may refuse chmod or ignore it, refuse to replace a file the Windows app holds open or marks read-only, and the
# person's RAM may flip a bit in a copy. These tests make the file system and the memory behave like that.
import errno
import time


@pytest.fixture
def mod(src, monkeypatch):
    m = load_module(src)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    return m


def install_at(src, home, app):
    r = run(src, home, "--app-home", str(app))
    assert r.returncode == 0, r.stdout + r.stderr
    return r


def named(path, part, folder=None):
    return part in Path(str(path)).name and (folder is None or folder in str(path))


def app_of(tmp_path):
    return tmp_path / "winc" / "Users" / "User" / ".config" / "herdr-app"


def test_app_home_flag_with_home(src, home, tmp_path):
    app = app_of(tmp_path)
    before = snapshot(home)
    install_at(src, home, app)
    assert (app / "layouts/chibi.json").exists() and (app / "mods/chibi-cast/main.js").exists()
    assert not (home / ".config/herdr-app/layouts").exists()
    assert (home / SHARE / "collector/chibi_data.py").exists()          # collector, overlay and bashrc stay in the guest home
    assert BEGIN in (home / ".bashrc").read_text()
    uninstall(src, home)                                                 # the app home is remembered
    assert not app.exists() or not any(app.iterdir())
    assert snapshot(home) == before


def test_chmod_refused_does_not_stop_the_install(src, home, tmp_path, mod, monkeypatch, capsys):
    app = app_of(tmp_path)
    real = os.chmod
    def chmod(p, mode, *a, **k):
        if str(p).startswith(str(app.parent.parent.parent)):
            raise PermissionError(errno.EPERM, "Operation not permitted")
        return real(p, mode, *a, **k)
    monkeypatch.setattr(os, "chmod", chmod)
    mod.Installer(home, app=app).install()
    assert (app / "layouts/chibi.json").read_text() == '{"title": "Chibi"}\n'
    assert "ignores file modes" in capsys.readouterr().out
    mod.Installer(home, app=app).uninstall()
    assert not app.exists() or not any(app.iterdir())


def test_chmod_ignored_silently_is_noticed_and_harmless(src, home, tmp_path, mod, monkeypatch, capsys):
    # Request a mode different from the default created by either umask 022 or 077.
    (src / "mods/chibi-cast/main.js").chmod(0o755)
    app = app_of(tmp_path)
    real = os.chmod
    monkeypatch.setattr(os, "chmod", lambda p, mode, *a, **k: None if str(p).startswith(str(app.parent.parent.parent)) else real(p, mode, *a, **k))
    mod.Installer(home, app=app).install()
    assert (app / "mods/chibi-cast/main.js").read_text() == "// cast\n"
    assert "ignores file modes" in capsys.readouterr().out


def test_replace_refused_a_few_times_is_retried(src, home, tmp_path, mod, monkeypatch):
    app = app_of(tmp_path)
    mod.Installer(home, app=app).install()
    (src / "mods/chibi-cast/main.js").write_text("// cast v2\n")
    real, fails = os.replace, {"n": 0}
    def replace(a, b, *x, **k):
        if str(b).endswith("chibi-cast/main.js") and fails["n"] < 3:
            fails["n"] += 1
            raise PermissionError(errno.EACCES, "the file is in use")
        return real(a, b, *x, **k)
    monkeypatch.setattr(os, "replace", replace)
    mod.Installer(home, app=app).install()
    assert fails["n"] == 3
    assert (app / "mods/chibi-cast/main.js").read_text() == "// cast v2\n"
    assert not [p for p in app.rglob("*") if p.name.startswith(".main.js.")]


def test_replace_always_refused_falls_back_to_writing_in_place(src, home, tmp_path, mod, monkeypatch):
    app = app_of(tmp_path)
    mod.Installer(home, app=app).install()
    (src / "layouts/chibi.json").write_text('{"title": "Chibi 2"}\n')
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda a, b, *x, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "denied")) if str(b).startswith(str(app)) else real(a, b, *x, **k))
    mod.Installer(home, app=app).install()
    assert (app / "layouts/chibi.json").read_text() == '{"title": "Chibi 2"}\n'
    assert not [p for p in app.rglob("*") if p.name.startswith(".chibi.json.")]


def test_read_only_files_of_the_windows_kind_can_be_replaced_and_removed(src, home, tmp_path, mod, monkeypatch):
    """drvfs: chmod without write bits sets the Windows read-only attribute; replacing or removing such a file is refused."""
    app = app_of(tmp_path)
    (app / "layouts").mkdir(parents=True)
    (app / "layouts/chibi.json").write_text("mine\n")
    os.chmod(app / "layouts/chibi.json", 0o444)
    real_replace, real_unlink = os.replace, Path.unlink
    def replace(a, b, *x, **k):
        if Path(b).exists() and not os.access(b, os.W_OK) and str(b).startswith(str(app)):
            raise PermissionError(errno.EACCES, "read-only")
        return real_replace(a, b, *x, **k)
    def unlink(self, *x, **k):
        if str(self).startswith(str(app)) and self.exists() and not os.access(self, os.W_OK):
            raise PermissionError(errno.EACCES, "read-only")
        return real_unlink(self, *x, **k)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(Path, "unlink", unlink)
    mod.Installer(home, app=app).install()
    assert (app / "layouts/chibi.json").read_text() == '{"title": "Chibi"}\n'
    mod.Installer(home, app=app).uninstall()
    assert (app / "layouts/chibi.json").read_text() == "mine\n"


def flip(data):
    return bytes([data[0] ^ 1]) + data[1:] if data else data


def test_a_bad_read_back_is_retried_once(src, home, tmp_path, mod, monkeypatch):
    app = app_of(tmp_path)
    real, bad = mod._read_back, {"n": 0}
    def read_back(path):
        data = real(path)
        if named(path, "main.js", "chibi-cast") and bad["n"] < 1:
            bad["n"] += 1
            return flip(data)
        return data
    monkeypatch.setattr(mod, "_read_back", read_back)
    mod.Installer(home, app=app).install()
    assert bad["n"] == 1
    assert (app / "mods/chibi-cast/main.js").read_text() == "// cast\n"


def test_two_bad_read_backs_stop_with_a_clear_message_and_a_resumable_state(src, home, tmp_path, mod, monkeypatch, capsys):
    app = app_of(tmp_path)
    original = snapshot(home)
    real = mod._read_back
    state = {"bad": True}
    def read_back(path):
        data = real(path)
        return flip(data) if state["bad"] and named(path, "main.js", "chibi-cast") else data
    monkeypatch.setattr(mod, "_read_back", read_back)
    with pytest.raises(mod.CopyError) as e:
        mod.Installer(home, app=app).install()
    msg = str(e.value)
    assert "chibi-cast/main.js" in msg and "did not read back" in msg and "run the same command again" in msg
    assert not (app / "mods/chibi-cast/main.js").exists()                  # a bad copy was never put in place
    assert not [p for p in app.rglob("*") if p.name.startswith(".main.js.")]
    state["bad"] = False                                                    # the memory behaves again: the same command goes on
    mod.Installer(home, app=app).install()
    assert (app / "mods/chibi-cast/main.js").read_text() == "// cast\n"
    assert "stopped" not in json.loads((home / SHARE / "manifest.json").read_text())
    mod.Installer(home, app=app).uninstall()
    assert snapshot(home) == original


def test_a_stop_leaves_files_already_copied_alone_on_the_next_run(src, home, tmp_path, mod, monkeypatch):
    app = app_of(tmp_path)
    real = mod._read_back
    monkeypatch.setattr(mod, "_read_back", lambda p: flip(real(p)) if named(p, "mod.json", "chibi-cast") else real(p))
    with pytest.raises(mod.CopyError):
        mod.Installer(home, app=app).install()
    monkeypatch.setattr(mod, "_read_back", real)
    writes = []
    monkeypatch.setattr(mod, "_step", lambda what: writes.append(what))
    mod.Installer(home, app=app).install()
    done = [w for w in writes if "layouts/chibi.json" in w]
    assert done == []                                                       # copied and checked before the stop: not written again
    assert (app / "mods/chibi-cast/mod.json").exists()
    assert list((home / SHARE / "backup").rglob("edited")) == []            # and nothing was taken for the person's edit


def test_a_source_that_reads_differently_each_time_stops(src, home, tmp_path, mod, monkeypatch):
    app = app_of(tmp_path)
    real, n = mod._raw_read, {"n": 0}
    def raw(path):
        data = real(path)
        if str(path).endswith("chibi-cast/main.js"):
            n["n"] += 1
            return flip(data) if n["n"] % 2 else data
        return data
    monkeypatch.setattr(mod, "_raw_read", raw)
    with pytest.raises(mod.CopyError) as e:
        mod.Installer(home, app=app).install()
    assert "reads differently" in str(e.value)


def test_a_bit_flipped_while_writing_never_reaches_the_file(src, home, tmp_path, mod, monkeypatch):
    app = app_of(tmp_path)
    real, n = mod._write_bytes, {"n": 0}
    def write(f, data):
        n["n"] += 1
        return real(f, flip(data) if n["n"] == 1 else data)
    monkeypatch.setattr(mod, "_write_bytes", write)
    mod.Installer(home, app=app).install()
    assert (home / SHARE / "manifest.json").exists()
    for f in [f for d in ("layouts", "mods") for f in (app / d).rglob("*") if f.is_file()]:
        assert f.read_bytes() == (src / f.relative_to(app)).read_bytes()


def test_the_cli_says_what_to_do_after_a_stop(src, home, tmp_path):
    # a sitecustomize makes every read-back wrong for one file
    plug = tmp_path / "plug"
    plug.mkdir()
    code = (plug / "run_bad.py")
    code.write_text(
        "import importlib.util, sys\n"
        f"spec = importlib.util.spec_from_file_location('chibi_install', {str(src / 'install.py')!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "real = m._read_back\n"
        "m._read_back = lambda p: real(p)[::-1] if ('main.js' in str(p).split('/')[-1] and 'chibi-cast' in str(p)) else real(p)\n"
        "sys.argv = ['install.py'] + sys.argv[1:]\n"
        "m.main()\n")
    r = subprocess.run([sys.executable, str(code), "--home", str(home), "--app-home", str(app_of(tmp_path))], capture_output=True, text=True)
    assert r.returncode != 0
    assert "did not read back" in r.stderr and "run the same command again" in r.stderr and "Traceback" not in r.stderr


def test_verify_reports_a_corrupt_file(src, home, tmp_path):
    app = app_of(tmp_path)
    install_at(src, home, app)
    r = run(src, home, "--verify")
    assert r.returncode == 0 and "all" in r.stdout and "match" in r.stdout
    bad = app / "mods/chibi-cast/main.js"
    bad.write_bytes(flip(bad.read_bytes()))
    r = run(src, home, "--verify")
    assert r.returncode == 1 and "chibi-cast/main.js" in r.stdout


def test_names_that_windows_cannot_hold_stop_before_the_first_change(src, home, tmp_path, mod, monkeypatch):
    app = app_of(tmp_path)
    monkeypatch.setattr(mod, "looks_like_drvfs", lambda p: True)
    for bad in ("mods/chibi-cast/a:b.js", "mods/chibi-cast/con.js", "mods/chibi-cast/trail.", "mods/chibi-cast/Main.JS"):
        f = src / bad
        f.write_text("x\n")
        before = snapshot(home)
        with pytest.raises(SystemExit) as e:
            mod.Installer(home, app=app).install()
        assert "windows" in str(e.value).lower()
        assert snapshot(home) == before
        f.unlink()


def test_the_same_names_are_fine_on_linux(src, home, tmp_path, mod, monkeypatch):
    monkeypatch.setattr(mod, "looks_like_drvfs", lambda p: False)
    (src / "mods/chibi-cast/a:b.js").write_text("x\n")
    mod.Installer(home, app=app_of(tmp_path)).install()
    assert (app_of(tmp_path) / "mods/chibi-cast/a:b.js").exists()


def test_looks_like_drvfs():
    m = load_module(Path(os.environ.get("INSTALL_PY") or ROOT / "install.py").parent)
    assert m.looks_like_drvfs(Path("/mnt/c/Users/Example/.config/herdr-app"))
    assert m.looks_like_drvfs(Path("/mnt/d"))
    assert not m.looks_like_drvfs(Path("/home/example/.config/herdr-app"))
    assert not m.looks_like_drvfs(Path("/mnt/wsl/x"))
    assert not m.looks_like_drvfs(Path("/mnt/cc/x"))


# ---- fonts: --fonts DIR copies only the files the layouts need ------------------------------------------------------
import struct


def make_font(path, family, style="Regular", typographic=None, subfamily=None):
    """A file that is only an sfnt header and a name table: enough for the installer to read the names."""
    def rec(nid, text):
        return (3, 1, 0x409, nid, text.encode("utf-16-be"))
    names = [rec(1, family), rec(2, style)]
    if typographic:
        names += [rec(16, typographic), rec(17, subfamily or style)]
    store = b"".join(r[4] for r in names)
    recs, off = b"", 0
    for pid, eid, lid, nid, raw in names:
        recs += struct.pack(">6H", pid, eid, lid, nid, len(raw), off)
        off += len(raw)
    table = struct.pack(">HHH", 0, len(names), 6 + 12 * len(names)) + recs + store
    header = struct.pack(">IHHHH", 0x00010000, 1, 16, 0, 0) + struct.pack(">4sIII", b"name", 0, 28, len(table))
    Path(path).write_bytes(header + table + b"\0" * 64)


@pytest.fixture
def fonts(tmp_path, src):
    d = tmp_path / "fontsrc"
    d.mkdir()
    make_font(d / "Rounded-Regular.ttf", "Rounded Mplus 1c")
    make_font(d / "Rounded-Bold.ttf", "Rounded Mplus 1c Bold", "Bold")                          # no typographic family: the style is cut off
    make_font(d / "Rounded-ExtraBold.ttf", "Rounded Mplus 1c ExtraBold", "Regular", "Rounded Mplus 1c", "ExtraBold")
    make_font(d / "Other-Regular.ttf", "Some Other Font")
    (d / "notes.txt").write_text("not a font\n")
    (d / "Broken.ttf").write_bytes(b"\0\1\2")
    (src / "layouts" / "chibi.json").write_text('{"title": "Chibi", "x": {"ui_font": "Rounded Mplus 1c", "font": "JetBrains Mono"}}\n')
    return d


def test_fonts_copies_only_the_files_the_layout_names(src, home, tmp_path, fonts):
    app = app_of(tmp_path)
    r = run(src, home, "--app-home", str(app), "--fonts", str(fonts))
    assert r.returncode == 0, r.stdout + r.stderr
    assert sorted(p.name for p in (app / "fonts").iterdir()) == ["Rounded-Bold.ttf", "Rounded-ExtraBold.ttf", "Rounded-Regular.ttf"]
    assert (app / "fonts/Rounded-Bold.ttf").read_bytes() == (fonts / "Rounded-Bold.ttf").read_bytes()
    assert "3 font files" in r.stdout
    m = json.loads((home / SHARE / "manifest.json").read_text())
    assert str(app / "fonts/Rounded-Bold.ttf") in m["files"] and str(app / "fonts") in m["dirs"]
    assert run(src, home, "--verify").returncode == 0


def test_fonts_are_removed_with_everything_else(src, home, tmp_path, fonts):
    app = app_of(tmp_path)
    before = snapshot(home)
    run(src, home, "--app-home", str(app), "--fonts", str(fonts))
    uninstall(src, home)
    assert not (app / "fonts").exists()
    assert snapshot(home) == before


def test_a_font_the_person_changed_stays_and_one_that_was_there_comes_back(src, home, tmp_path, fonts):
    app = app_of(tmp_path)
    (app / "fonts").mkdir(parents=True)
    (app / "fonts/Rounded-Regular.ttf").write_bytes(b"my own copy")
    run(src, home, "--app-home", str(app), "--fonts", str(fonts))
    (app / "fonts/Rounded-Bold.ttf").write_bytes(b"edited after install")
    r = uninstall(src, home)
    assert (app / "fonts/Rounded-Regular.ttf").read_bytes() == b"my own copy"
    assert (app / "fonts/Rounded-Bold.ttf").read_bytes() == b"edited after install"
    assert "Rounded-Bold.ttf" in r.stdout


def test_a_later_run_without_fonts_keeps_them_and_a_new_folder_replaces_them(src, home, tmp_path, fonts):
    app = app_of(tmp_path)
    run(src, home, "--app-home", str(app), "--fonts", str(fonts))
    assert run(src, home, "--app-home", str(app)).returncode == 0           # no --fonts this time
    assert len(list((app / "fonts").iterdir())) == 3
    small = tmp_path / "small"
    small.mkdir()
    make_font(small / "R.ttf", "Rounded Mplus 1c")
    assert run(src, home, "--app-home", str(app), "--fonts", str(small)).returncode == 0
    assert [p.name for p in (app / "fonts").iterdir()] == ["R.ttf"]


def test_no_matching_font_is_an_error_that_changes_nothing(src, home, tmp_path, fonts):
    for f in fonts.glob("Rounded-*"):
        f.unlink()
    before = snapshot(home)
    r = run(src, home, "--app-home", str(app_of(tmp_path)), "--fonts", str(fonts))
    assert r.returncode != 0 and "Rounded Mplus 1c" in r.stderr
    assert snapshot(home) == before


def test_a_layout_that_needs_no_outside_font_says_so(src, home, tmp_path, fonts):
    (src / "layouts" / "chibi.json").write_text('{"ui_font": "Geist", "font": "Geist Mono"}\n')
    app = app_of(tmp_path)
    r = run(src, home, "--app-home", str(app), "--fonts", str(fonts))
    assert r.returncode == 0 and "no font" in r.stdout.lower()
    assert not (app / "fonts").exists()


def test_font_files_are_never_committed():
    ignore = (ROOT / ".gitignore").read_text()
    assert "*.ttf" in ignore and "*.otf" in ignore


# ---- the laptop's shell: claude2 and cc2 as functions in ~/.claude-2.sh, codex2 as an alias, maybe no pico8 ------------------
CLAUDE2_SH = '''# the laptop's ~/.claude-2.sh
claude2() { CLAUDE_CONFIG_DIR="$HOME/.claude-2" command claude "$@"; }
cc2() { CLAUDE_CONFIG_DIR="$HOME/.claude-2" command claude --dangerously-skip-permissions "$@"; }
'''


@pytest.fixture
def laptop(src, home, tmp_path):
    """A home like the laptop's: .bashrc with `alias codex2=...` and `. ~/.claude-2.sh` before our block; fake claude and codex.
    `make(alias=..., pico8=True)` installs and returns run(cmd, mark=True, env=...) -> (stdout lines, stderr)."""
    bindir = tmp_path / "lbin"
    bindir.mkdir()
    for name in ("claude", "codex"):
        f = bindir / name
        f.write_text('#!/bin/sh\nif [ "$1" = "--help" ]; then echo "--no-daemon"; exit 0; fi\n'
                     f'printf "{name} cfg=%s codex_home=%s args=%s\\n" "${{CLAUDE_CONFIG_DIR-unset}}" "${{CODEX_HOME-unset}}" "$*"\n')
        f.chmod(0o755)

    def make(alias="alias codex2='CODEX_HOME=$HOME/.codex-2 codex'", pico8=True):
        if not pico8:
            shutil.rmtree(home / ".claude/mods")
            (home / ".claude/settings.json").write_text('{"theme": "dark"}\n')
        (home / ".claude-2.sh").write_text(CLAUDE2_SH)
        (home / ".bashrc").write_text(BASHRC + alias + "\n[ -f ~/.claude-2.sh ] && . ~/.claude-2.sh\n")
        install(src, home)

        def call(cmd, mark=True, env=None):
            e = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(home), **(env or {})}
            if mark:
                e["HC_TERMINAL_ID"] = "t1"
            r = subprocess.run(["bash", "-i", "-c", cmd], env=e, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            return r.stdout.strip().splitlines(), r.stderr
        return call
    make.home, make.overlay = home, str(home / OVERLAY_REL)
    return make


def test_the_laptop_forms_in_an_app_terminal(laptop):
    run_ = laptop()
    ov = laptop.overlay
    assert run_("claude hi")[0] == [f"claude cfg=unset codex_home=unset args=--settings {ov} hi"]
    assert run_("claude2 hi")[0] == [f"claude cfg={laptop.home}/.claude-2 codex_home=unset args=--settings {ov} hi"]
    assert run_("cc2 hi")[0] == [f"claude cfg={laptop.home}/.claude-2 codex_home=unset args=--dangerously-skip-permissions --settings {ov} hi"]
    assert run_("codex hi")[0] == ["codex cfg=unset codex_home=unset args=--no-daemon hi"]
    assert run_("codex2 hi")[0] == [f"codex cfg=unset codex_home={laptop.home}/.codex-2 args=--no-daemon hi"]
    assert run_("codex2 resume --last")[0] == [f"codex cfg=unset codex_home={laptop.home}/.codex-2 args=resume --no-daemon --last"]


def test_the_laptop_forms_elsewhere_run_as_they_always_did(laptop):
    run_ = laptop()
    for env in ({}, {"TMUX": "x"}, {"HERDR_ENV": "1"}):
        mark = not env == {}
        assert run_("claude2 hi", mark=mark, env=env)[0] == [f"claude cfg={laptop.home}/.claude-2 codex_home=unset args=hi"] or mark
    assert run_("claude2 hi", mark=False)[0] == [f"claude cfg={laptop.home}/.claude-2 codex_home=unset args=hi"]
    assert run_("cc2 hi", mark=False)[0] == [f"claude cfg={laptop.home}/.claude-2 codex_home=unset args=--dangerously-skip-permissions hi"]
    assert run_("codex2 hi", mark=False)[0] == [f"codex cfg=unset codex_home={laptop.home}/.codex-2 args=hi"]
    assert run_("codex2 hi", env={"TMUX": "x"})[0] == [f"codex cfg=unset codex_home={laptop.home}/.codex-2 args=hi"]


@pytest.mark.parametrize("alias", [
    "alias codex2='CODEX_HOME=$HOME/.codex-2 command codex'",
    "alias codex2='CODEX_HOME=\"$HOME/.codex-2\" codex'",
    "alias codex2='CODEX_HOME=$HOME/.codex-2 PATH=$PATH command codex'",
])
def test_other_forms_of_the_codex2_alias_get_the_flag_too(laptop, alias):
    run_ = laptop(alias=alias)
    assert run_("codex2 hi")[0] == [f"codex cfg=unset codex_home={laptop.home}/.codex-2 args=--no-daemon hi"]
    assert run_("codex2 hi", mark=False)[0] == [f"codex cfg=unset codex_home={laptop.home}/.codex-2 args=hi"]


def test_an_alias_we_do_not_understand_is_left_alone(laptop):
    run_ = laptop(alias="alias codex2='echo mine; codex'")
    out, err = run_("codex2 hi")
    assert out[0] == "mine"


def test_without_pico8_the_claude_overlay_is_never_used(laptop):
    run_ = laptop(pico8=False)
    assert run_("claude hi")[0] == ["claude cfg=unset codex_home=unset args=hi"]
    assert run_("claude2 hi")[0] == [f"claude cfg={laptop.home}/.claude-2 codex_home=unset args=hi"]
    assert run_("cc2 hi")[0] == [f"claude cfg={laptop.home}/.claude-2 codex_home=unset args=--dangerously-skip-permissions hi"]
    assert run_("codex2 hi")[0] == [f"codex cfg=unset codex_home={laptop.home}/.codex-2 args=--no-daemon hi"]  # Codex's part stays


def test_without_pico8_the_menu_entry_for_claude_is_left_as_it_is(laptop):
    laptop(pico8=False)
    assert programs(laptop.home) == PROGRAMS


def test_pico8_named_only_in_the_second_account_counts(laptop):
    run_ = laptop(pico8=False)
    (laptop.home / ".claude-2").mkdir()
    (laptop.home / ".claude-2/settings.json").write_text('{"env": {"CLAUDE_CODE_PLUGIN_DIRS": "/x/pico8"}}\n')
    assert run_("claude hi")[0] == [f"claude cfg=unset codex_home=unset args=--settings {laptop.overlay} hi"]


def test_pico8_installed_later_is_picked_up_by_the_shell_at_once_and_by_the_menu_on_the_next_install(src, laptop):
    run_ = laptop(pico8=False)
    (laptop.home / ".claude/mods/pico8").mkdir(parents=True)
    assert run_("claude hi")[0] == [f"claude cfg=unset codex_home=unset args=--settings {laptop.overlay} hi"]
    assert programs(laptop.home) == PROGRAMS
    install(src, laptop.home)
    assert programs(laptop.home)["programs"]["claude"]["run"] == ["claude", "--settings", laptop.overlay]
    uninstall(src, laptop.home)
    assert programs(laptop.home) == PROGRAMS


# ---- crash safety: a kill at every step, on a Windows-drive home, in the middle of in-place writes ------------------------
# The laptop blue-screens. Whatever step or write the machine dies in, running the same command again, or --uninstall, must give
# the person's own files back byte for byte: programs.json, ~/.claude/settings.json, ~/.bashrc and their fonts.
def staged(src, home, fonts, mod, monkeypatch):
    """The rich home with a font of the person's own in the app home, on a 'Windows drive': every replace inside the app home
    is refused, so every write there is an in-place write (the worst case for a crash)."""
    app = home / ".config/herdr-app"
    (app / "fonts").mkdir(parents=True, exist_ok=True)
    (app / "fonts/Rounded-Regular.ttf").write_bytes(b"my own copy of the font")
    # Never let a running Windows desktop affect the synthetic drive.
    monkeypatch.setattr(mod, "app_running", lambda: False)
    monkeypatch.setattr(mod, "looks_like_drvfs", lambda p: True)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    real = os.replace

    def replace(a, b, *x, **k):
        if "/.config/herdr-app/" in str(b):
            raise PermissionError(errno.EACCES, "in use by the app")
        return real(a, b, *x, **k)
    monkeypatch.setattr(os, "replace", replace)
    return app


def with_crash(mod, h, action, step_at=None, write_at=None):
    """Run action(Installer) and die at the step_at-th disk change (before it) or half way through the write_at-th write.
    Returns (died, steps, writes)."""
    steps, writes = [], []
    real = mod._write_bytes

    def step(what):
        steps.append(what)
        if step_at is not None and len(steps) == step_at:
            raise Stop(what)

    def wb(f, data, path=None):
        writes.append(path)
        if write_at is not None and len(writes) == write_at:
            real(f, data[:max(1, len(data) // 2)], path)
            f.flush()
            raise Stop(f"half of write {write_at}")
        real(f, data, path)
    mod._step, mod._write_bytes = step, wb
    with_crash.names = steps
    try:
        action(mod.Installer(h, app=h / ".config/herdr-app"))
        return False, len(steps), len(writes)
    except Stop:
        return True, len(steps), len(writes)
    finally:
        mod._step, mod._write_bytes = (lambda w: None), real


def _install(fonts_dir):
    return lambda inst: inst.install(fonts=str(fonts_dir))


def _uninstall(inst):
    inst.uninstall()


def play(mod, base, tmp_path, name, plan):
    """A fresh copy of `base` (the manifest holds absolute paths, so a state is replayed, not copied), then each (action, kwargs)
    of the plan in it. Returns (home, (steps, writes) of the last action)."""
    h = tmp_path / name
    shutil.copytree(base, h, symlinks=True)
    last = (0, 0)
    for action, kw in plan:
        last = with_crash(mod, h, action, **kw)[1:]
    return h, last


@pytest.fixture
def crash(src, home, tmp_path, fonts, mod, monkeypatch):
    """(mod, base home, original snapshot, install action, steps of an install, writes of an install)."""
    staged(src, home, fonts, mod, monkeypatch)
    original = snapshot(home)
    action = _install(fonts)
    h, (steps, writes) = play(mod, home, tmp_path, "count", [(action, {})])
    shutil.rmtree(h)
    assert steps > 30 and writes > 15
    return mod, home, original, action, steps, writes


def check(mod, base, tmp_path, name, plan, action, original, why):
    """After the plan (which ends in a kill): the same command again and then --uninstall, and --uninstall straight away, each
    give the original back."""
    h, _ = play(mod, base, tmp_path, name + "a", plan + [(action, {}), (_uninstall, {})])
    assert snapshot(h) == original, "resume, then uninstall: " + why
    shutil.rmtree(h)
    h, _ = play(mod, base, tmp_path, name + "b", plan + [(_uninstall, {}), (_uninstall, {})])
    assert snapshot(h) == original, "uninstall straight away: " + why
    shutil.rmtree(h)


def test_a_kill_at_every_step_of_an_install_can_be_resumed_or_undone(crash, tmp_path):
    mod, home, original, action, steps, _ = crash
    for n in range(1, steps + 1):
        check(mod, home, tmp_path, f"s{n}", [(action, {"step_at": n})], action, original, f"a kill at step {n}")


def test_a_kill_in_the_middle_of_every_write_of_an_install_can_be_resumed_or_undone(crash, tmp_path):
    mod, home, original, action, _, writes = crash
    for w in range(1, writes + 1):
        check(mod, home, tmp_path, f"w{w}", [(action, {"write_at": w})], action, original, f"a kill in write {w}")


def test_a_kill_at_every_step_of_a_resume(crash, tmp_path):
    """The install dies at some step; the resume dies at each one of its steps; the next resume and the uninstall give it all back."""
    mod, home, original, action, steps, _ = crash
    for n in sorted({2, steps // 2, steps - 1}):
        first = [(action, {"step_at": n})]
        h, (resume_steps, _) = play(mod, home, tmp_path, f"rc{n}", first + [(action, {})])
        shutil.rmtree(h)
        for m in range(1, resume_steps + 1):
            check(mod, home, tmp_path, f"r{n}_{m}", first + [(action, {"step_at": m})], action, original, f"resume killed at step {m} after an install killed at {n}")


def test_a_kill_in_the_middle_of_every_write_of_a_resume(crash, tmp_path):
    mod, home, original, action, steps, _ = crash
    for n in (steps // 3, 2 * steps // 3):
        first = [(action, {"step_at": n})]
        h, (_, resume_writes) = play(mod, home, tmp_path, f"rwc{n}", first + [(action, {})])
        shutil.rmtree(h)
        for w in range(1, resume_writes + 1):
            check(mod, home, tmp_path, f"rw{n}_{w}", first + [(action, {"write_at": w})], action, original, f"resume killed in write {w} after an install killed at {n}")


def test_a_kill_at_every_step_and_write_of_an_upgrade(crash, src, tmp_path):
    mod, home, original, action, steps, _ = crash
    v1 = [(action, {})]
    (src / "layouts/chibi.json").write_text('{"title": "Chibi 2", "x": {"ui_font": "Rounded Mplus 1c"}}\n')
    (src / "mods/chibi-cast/main.js").write_text("// cast 2\n")
    (src / "mods/chibi-cast/new.js").write_text("// new\n")
    (src / "mods/chibi-cast/mod.json").unlink()                           # a file that is no longer shipped
    (src / "collector/extra.py").write_text("# x\n")
    # version 1 has to be installed from the old sources: replay it with the old tree, then change the tree
    (src / "layouts/chibi.json").write_text('{"title": "Chibi", "x": {"ui_font": "Rounded Mplus 1c"}}\n')
    (src / "mods/chibi-cast/main.js").write_text("// cast\n")
    (src / "mods/chibi-cast/mod.json").write_text('{"place": "left"}\n')
    (src / "mods/chibi-cast/new.js").unlink()
    (src / "collector/extra.py").unlink()

    def upgrade_action(inst):                                              # changes the tree first, then installs
        (src / "layouts/chibi.json").write_text('{"title": "Chibi 2", "x": {"ui_font": "Rounded Mplus 1c"}}\n')
        (src / "mods/chibi-cast/main.js").write_text("// cast 2\n")
        (src / "mods/chibi-cast/new.js").write_text("// new\n")
        if (src / "mods/chibi-cast/mod.json").exists():
            (src / "mods/chibi-cast/mod.json").unlink()
        (src / "collector/extra.py").write_text("# x\n")
        return action(inst)

    def reset_tree():
        (src / "layouts/chibi.json").write_text('{"title": "Chibi", "x": {"ui_font": "Rounded Mplus 1c"}}\n')
        (src / "mods/chibi-cast/main.js").write_text("// cast\n")
        (src / "mods/chibi-cast/mod.json").write_text('{"place": "left"}\n')
        for f in ("mods/chibi-cast/new.js", "collector/extra.py"):
            if (src / f).exists():
                (src / f).unlink()

    def run_plan(name, kw, tail):
        reset_tree()
        return play(mod, home, tmp_path, name, v1 + [(upgrade_action, kw)] + tail)

    h, (up_steps, up_writes) = run_plan("upc", {}, [])
    shutil.rmtree(h)
    assert up_steps > 10
    for kind, count in (("step_at", up_steps), ("write_at", up_writes)):
        for n in range(1, count + 1):
            for tail in ([(upgrade_action, {}), (_uninstall, {})], [(_uninstall, {}), (_uninstall, {})]):
                h, _ = run_plan(f"up{kind}{n}", {kind: n}, tail)
                assert snapshot(h) == original, f"upgrade killed ({kind} {n}), then {[a.__name__ for a, _ in tail]}"
                shutil.rmtree(h)


def test_a_kill_at_every_step_and_write_of_an_uninstall(crash, tmp_path):
    mod, home, original, action, _, _ = crash
    h, (un_steps, un_writes) = play(mod, home, tmp_path, "unc", [(action, {}), (_uninstall, {})])
    gone = next(i for i, w in enumerate(with_crash.names, 1) if w.startswith("remove") and w.endswith("manifest.json"))
    shutil.rmtree(h)
    assert un_steps > 10
    for kind, count in (("step_at", un_steps), ("write_at", un_writes)):
        for n in range(1, count + 1):
            h, _ = play(mod, home, tmp_path, f"un{kind}{n}", [(action, {}), (_uninstall, {kind: n}), (_uninstall, {})])
            snap = snapshot(h)
            if snap != original and kind == "step_at" and n > gone:   # the manifest is gone: only empty folders of ours may be left
                extra = set(snap) - set(original)
                assert extra and all(snap[k] == ("d",) for k in extra) and all(snap[k] == original[k] for k in original), f"uninstall killed (step {n})"
            else:
                assert snap == original, f"uninstall killed ({kind} {n})"
            shutil.rmtree(h)


# ---- the findings, one by one ---------------------------------------------------------------------------------------
def kill_in_programs_json(mod, h):
    real = mod._write_bytes

    def wb(f, data, path=None):
        if path and Path(path).name == "programs.json" and "/backup/" not in str(path):
            real(f, data[:len(data) // 2], path)
            f.flush()
            raise Stop("programs.json")
        real(f, data, path)
    mod._write_bytes = wb
    try:
        with pytest.raises(Stop):
            mod.Installer(h, app=h / ".config/herdr-app").install()
    finally:
        mod._write_bytes = real


def test_an_in_place_write_that_dies_leaves_programs_json_mendable(crash, tmp_path):
    """The reproduced finding: the in-place fallback cut programs.json short, resume refused it and uninstall deleted the backup."""
    mod, home, original, action, _, _ = crash
    h = tmp_path / "p"
    shutil.copytree(home, h, symlinks=True)
    kill_in_programs_json(mod, h)
    with pytest.raises(ValueError):
        json.loads((h / ".config/herdr-app/programs.json").read_text())   # the reproduction: it is cut short
    mod.Installer(h, app=h / ".config/herdr-app").install()                 # resume must not refuse
    assert json.loads((h / ".config/herdr-app/programs.json").read_text())["programs"]["claude"]["run"][0] == "claude"
    mod.Installer(h, app=h / ".config/herdr-app").uninstall()
    assert (h / ".config/herdr-app/programs.json").read_bytes() == (home / ".config/herdr-app/programs.json").read_bytes()
    assert (h / ".claude/settings.json").read_bytes() == (home / ".claude/settings.json").read_bytes()
    h2 = tmp_path / "p2"
    shutil.copytree(home, h2, symlinks=True)
    kill_in_programs_json(mod, h2)
    mod.Installer(h2, app=h2 / ".config/herdr-app").uninstall()               # straight to uninstall
    assert snapshot(h2) == original


def test_programs_json_cut_short_by_an_older_installer_is_put_back_from_the_saved_original(src, home, tmp_path, mod):
    app = home / ".config/herdr-app"
    original = (app / "programs.json").read_bytes()
    mod.Installer(home, app=app).install()
    (app / "programs.json").write_bytes((app / "programs.json").read_bytes()[:20])    # as the old in-place write left it
    mod.Installer(home, app=app).install()                                              # resume is not refused
    assert json.loads((app / "programs.json").read_text())["programs"]["claude"]["run"][0] == "claude"
    (app / "programs.json").write_bytes(b"")
    mod.Installer(home, app=app).uninstall()
    assert (app / "programs.json").read_bytes() == original


def test_a_backup_of_anything_kept_is_never_deleted(src, home, mod):
    app = home / ".config/herdr-app"
    original = (app / "programs.json").read_bytes()
    mod.Installer(home, app=app).install()
    (app / "programs.json").write_text('{"programs": {"claude": {"run": ["mine"]}}}\n')   # the person changed it: it is kept
    mod.Installer(home, app=app).uninstall()
    kept = [p for p in (home / SHARE / "backup").rglob("*") if p.is_file() and p.read_bytes() == original]
    assert kept, "the original programs.json must still be in the backup folder"


def test_the_bashrc_is_never_cut_short_by_a_kill_and_keeps_mode_and_link(src, home, tmp_path, mod):
    before = (home / ".bashrc").read_bytes()

    def prepare(name):
        h = tmp_path / name
        shutil.copytree(home, h, symlinks=True)
        real_file = tmp_path / f"dotfiles-{name}/bashrc"
        real_file.parent.mkdir()
        real_file.write_bytes(before)
        real_file.chmod(0o600)
        (h / ".bashrc").unlink()
        (h / ".bashrc").symlink_to(real_file)
        return h, real_file

    h, real_file = prepare("bc")
    _, writes = with_crash(mod, h, lambda i: i.install())[1:]
    for w in range(1, writes + 1):
        h, real_file = prepare(f"b{w}")
        with_crash(mod, h, lambda i: i.install(), write_at=w)
        text = real_file.read_bytes()
        assert text == before or (BEGIN.encode() in text and END.encode() in text), f"cut short by a kill in write {w}"
    h, real_file = prepare("bz")
    mod.Installer(h, app=h / ".config/herdr-app").install()
    assert (h / ".bashrc").is_symlink() and os.readlink(h / ".bashrc") == str(real_file)
    assert stat.S_IMODE(real_file.stat().st_mode) == 0o600
    assert BEGIN in real_file.read_text()


def test_a_bashrc_cut_short_by_an_older_installer_is_put_back_on_resume(src, home, mod):
    app = home / ".config/herdr-app"
    original = (home / ".bashrc").read_bytes()
    mod.Installer(home, app=app).install()
    (home / ".bashrc").write_bytes(b"")                                    # old fs_write_inplace: truncated, then the kill
    mod.Installer(home, app=app).install()
    assert (home / ".bashrc").read_text().startswith(original.decode()) and BEGIN in (home / ".bashrc").read_text()
    (home / ".bashrc").write_bytes(original[:40])                          # cut inside the old text
    mod.Installer(home, app=app).uninstall()
    assert (home / ".bashrc").read_bytes() == original


def test_our_own_temp_files_are_cleaned_up_on_resume_and_uninstall(src, home, mod):
    app = home / ".config/herdr-app"
    mod.Installer(home, app=app).install()
    mine = [app / "mods/chibi-cast/.main.js.chibi-abcd1234", home / ".bashrc.chibi-wxyz0123", home / SHARE / ".manifest.json.chibi-q1w2e3r4"]
    keep = [home / ".bashrc.chibi-keep", home / ".bashrc.bak"]
    for f in mine + keep:
        f.write_text("x")
    mod.Installer(home, app=app).install()
    assert not any(f.exists() for f in mine) and all(f.exists() for f in keep)
    for f in mine:
        f.write_text("x")
    mod.Installer(home, app=app).uninstall()
    assert not any(f.exists() for f in mine) and all(f.exists() for f in keep)


# ---- review round 1: drvfs detection, Windows paths, unmounted drives, the app running -----------------------------------------
MOUNTINFO = """22 1 8:1 / / rw,relatime - ext4 /dev/sdc rw
60 22 0:50 / /mnt/c rw,noatime - 9p C:\\\\134 rw,dirsync,aname=drvfs;path=C:\\\\;uid=1000;gid=1000;metadata;symlinkroot=/mnt/,mmap,access=client,msize=65536,trans=fd
61 22 0:51 / /mnt/wslg rw,relatime - 9p none rw,aname=wslg,cache=5
62 22 0:52 / /data rw,relatime - drvfs D:\\\\134 rw,uid=1000
63 22 0:53 / /tmp rw - tmpfs tmpfs rw
"""


def test_looks_like_drvfs_reads_the_mount_table(tmp_path, mod):
    table = tmp_path / "mountinfo"
    table.write_text(MOUNTINFO)
    f = lambda p: mod.looks_like_drvfs(Path(p), mountinfo=str(table))
    assert f("/mnt/c/Users/Example/x") and f("/mnt/d")                 # by name
    assert f("/data/herdr")                                         # a drvfs mount elsewhere
    assert not f("/mnt/wslg/x")                                     # 9p, but not a Windows drive
    assert not f("/home/example/.config") and not f("/tmp/x")


def test_a_windows_style_app_home_is_refused_with_the_wsl_form(src, home):
    for given in ("C:\\\\Users\\\\Example\\\\.config\\\\herdr-app", "c:/Users/Example/.config/herdr-app", "D:\\\\x"):
        r = run(src, home, "--app-home", given)
        assert r.returncode != 0 and "/mnt/" in r.stderr and "Windows" in r.stderr, given
        assert not (home / SHARE).exists()
    r = run(src, home, env={"HERDR_APP_HOME": "C:\\\\Users\\\\Example\\\\.config\\\\herdr-app"}, flag=False)
    assert r.returncode != 0 and "/mnt/c/Users/Example/.config/herdr-app" in r.stderr
    r = run(src, home, "--app-home", "C:\\\\Users\\\\Example\\\\.config\\\\herdr-app")
    assert "/mnt/c/Users/Example/.config/herdr-app" in r.stderr


def test_a_drive_that_is_not_mounted_is_refused(src, home, mod, monkeypatch):
    r = run(src, home, "--app-home", "/mnt/q/Users/Example/.config/herdr-app")     # nothing is mounted at /mnt/q
    assert r.returncode != 0 and "not mounted" in r.stderr and "/mnt/q" in r.stderr
    assert not (home / SHARE).exists()
    monkeypatch.setattr(os.path, "ismount", lambda p: p == "/mnt/q")
    assert mod.drive_unmounted(Path("/mnt/q/Users")) is None
    assert "not mounted" in mod.drive_unmounted(Path("/mnt/r/Users"))
    assert mod.drive_unmounted(Path("/home/example")) is None


def test_backups_and_bashrc_are_read_twice(src, home, mod, monkeypatch):
    app = home / ".config/herdr-app"
    mod.Installer(home, app=app).install()
    real, n = mod._raw_read, {"n": 0}
    def raw(path):
        data = real(path)
        if Path(path) == home / ".bashrc":
            n["n"] += 1
            return flip(data) if n["n"] % 2 else data
        return data
    monkeypatch.setattr(mod, "_raw_read", raw)
    before = (home / ".bashrc").read_bytes()
    with pytest.raises(mod.CopyError):
        mod.Installer(home, app=app).uninstall()
    assert (home / ".bashrc").read_bytes() == before
    n["n"] = 0
    def raw2(path):
        data = real(path)
        if "/backup/" in str(path):
            n["n"] += 1
            return flip(data) if n["n"] % 2 else data
        return data
    monkeypatch.setattr(mod, "_raw_read", raw2)
    with pytest.raises(mod.CopyError):
        mod.Installer(home, app=app).uninstall()


def fake_tasklist(tmp_path, output):
    d = tmp_path / "tl"
    d.mkdir(exist_ok=True)
    f = d / "tasklist.exe"
    f.write_text(f"#!/bin/sh\ncat <<'EOT'\n{output}\nEOT\n")
    f.chmod(0o755)
    return str(d)


def test_app_running_asks_tasklist(tmp_path, mod, monkeypatch):
    monkeypatch.setenv("PATH", fake_tasklist(tmp_path, '"herdr-app.exe","4242","Console","1","210,000 K"') + ":/usr/bin:/bin")
    assert mod.app_running() is True
    monkeypatch.setenv("PATH", fake_tasklist(tmp_path, '"System","4"') + ":/usr/bin:/bin")
    assert mod.app_running() is False
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(mod, "TASKLIST_FALLBACK", str(tmp_path / "nothing.exe"))
    assert mod.app_running() is None


def test_install_and_uninstall_refuse_while_the_app_runs_on_a_windows_drive(src, home, tmp_path, mod, monkeypatch, capsys):
    app = app_of(tmp_path)
    monkeypatch.setattr(mod, "looks_like_drvfs", lambda p: True)
    monkeypatch.setattr(mod, "app_running", lambda: True)
    before = snapshot(home)
    with pytest.raises(SystemExit) as e:
        mod.Installer(home, app=app).install()
    assert "running" in str(e.value) and "--force" in str(e.value) and "Nothing was changed" in str(e.value)
    assert snapshot(home) == before
    mod.Installer(home, app=app, force=True).install()
    assert (app / "layouts/chibi.json").exists()
    with pytest.raises(SystemExit) as e:
        mod.Installer(home, app=app).uninstall()
    assert "running" in str(e.value)
    mod.Installer(home, app=app, force=True).uninstall()
    monkeypatch.setattr(mod, "looks_like_drvfs", lambda p: False)           # a Linux app home is not asked about
    mod.Installer(home, app=app).install()


def test_not_knowing_whether_the_app_runs_is_a_note_not_a_stop(src, home, tmp_path, mod, monkeypatch, capsys):
    monkeypatch.setattr(mod, "looks_like_drvfs", lambda p: True)
    monkeypatch.setattr(mod, "app_running", lambda: None)
    mod.Installer(home, app=app_of(tmp_path)).install()
    assert "could not tell whether" in capsys.readouterr().out


def test_force_flag_on_the_command_line(src, home, tmp_path):
    r = run(src, home, "--app-home", str(app_of(tmp_path)), "--force")
    assert r.returncode == 0, r.stderr


# ---- --herdr-opens-app: `herdr` opens the desktop app --------------------------------------------------------------------------
OPEN = ROOT / "shell" / "herdr_open.py"
FAKE_APP = '''#!/usr/bin/env python3
import json, os, sys, time
st = os.environ["FAKE_STATE"]
a = sys.argv[1:]
with open(st + ".log", "a") as f:
    f.write(json.dumps(a) + "\\n")
if not a:
    if os.environ.get("FAKE_NEVER"): sys.exit(0)
    time.sleep(float(os.environ.get("FAKE_LAUNCH_S", "0")))
    open(st + ".up", "w").close(); sys.exit(0)
if not os.path.exists(st + ".up"):
    print("herdr-app: no Herdr window", file=sys.stderr); sys.exit(1)
if a[0] == "status": print("{}")
elif a[0] == "ls": print(json.dumps({"spaces": json.loads(os.environ.get("FAKE_SPACES", "[]")), "recent": []}))
elif a[0] == "do": print("{}")
'''


@pytest.fixture
def fakeapp(tmp_path):
    bindir = tmp_path / "fbin"
    bindir.mkdir()
    app = bindir / "herdr-app"
    app.write_text(FAKE_APP)
    app.chmod(0o755)
    old = bindir / "herdr"
    old.write_text('#!/bin/sh\nprintf "old herdr:"; for a in "$@"; do printf " [%s]" "$a"; done; echo\nexit "${FAKE_RC:-0}"\n')
    old.chmod(0o755)
    state = tmp_path / "state"

    def reset(up=False):
        for suffix in (".log", ".up"):
            Path(str(state) + suffix).unlink(missing_ok=True)
        if up:
            Path(str(state) + ".up").touch()

    def log():
        f = Path(str(state) + ".log")
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def call(folder, up=False, spaces=(), env=None, home=None):
        e = {"PATH": f"{bindir}:/usr/bin:/bin", "HOME": str(home or tmp_path / "somehome"), "FAKE_STATE": str(state),
             "FAKE_SPACES": json.dumps(list(spaces)), "HERDR_WIN_USERS": str(tmp_path / "no-users"), "HERDR_OPEN_WAIT": "4", **(env or {})}
        reset(up)
        r = subprocess.run([sys.executable, str(OPEN), str(folder)], env=e, capture_output=True, text=True, timeout=30)
        return r, [a for a in log() if a != ["status"] and a != ["ls"]]
    call.bindir, call.state, call.reset, call.log = bindir, state, reset, log
    return call


def space(folder, sid="spc1", name="x"):
    return {"id": sid, "name": name, "folder": str(folder), "machine": None, "active": False, "tabs": []}


def test_open_script_launches_the_app_quietly_and_makes_a_space_for_the_folder(fakeapp, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    r, log = fakeapp(folder)
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    assert log[0] == []                                                      # the window was started
    assert ["do", "space.new", "--name", "proj", "--folder", str(folder)] in log


def test_open_script_only_does_the_space_part_when_the_app_is_open(fakeapp, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    r, log = fakeapp(folder, up=True)
    assert [] not in log
    assert log[-1] == ["do", "space.new", "--name", "proj", "--folder", str(folder)]


def test_open_script_shows_the_space_that_has_the_folder(fakeapp, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    r, log = fakeapp(folder, up=True, spaces=[space(tmp_path / "other", "spcA"), space(folder, "spcB")])
    assert log[-1] == ["do", "space.select", "--id", "spcB"]
    assert not any(a[:2] == ["do", "space.new"] for a in log)
    # a link to the folder counts as the folder; a space on another machine does not
    link = tmp_path / "link"
    link.symlink_to(folder)
    r, log = fakeapp(link, up=True, spaces=[space(folder, "spcB")])
    assert log[-1] == ["do", "space.select", "--id", "spcB"]
    remote = dict(space(folder, "spcR"), machine="runnerA")
    r, log = fakeapp(folder, up=True, spaces=[remote])
    assert log[-1][:2] == ["do", "space.new"]


def test_open_script_at_home_only_opens_the_app(fakeapp, tmp_path):
    h = tmp_path / "somehome"
    h.mkdir()
    r, log = fakeapp(h, home=h)
    assert [] in log and not any(a[:1] == ["do"] for a in log)
    r, log = fakeapp(h, up=True, home=h)
    assert not any(a[:1] == ["do"] for a in log)


def test_open_script_handles_spaces_and_quotes_in_folder_names(fakeapp, tmp_path):
    folder = tmp_path / "it's a \"test\" $dir; x"
    folder.mkdir()
    r, log = fakeapp(folder, up=True)
    assert log[-1] == ["do", "space.new", "--name", "it's a \"test\" $dir; x", "--folder", str(folder)]
    r, log = fakeapp(folder, up=True, spaces=[space(folder, "spc'1")])
    assert log[-1] == ["do", "space.select", "--id", "spc'1"]


def test_open_script_waits_for_a_slow_start_but_not_for_ever(fakeapp, tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    r, log = fakeapp(folder, env={"FAKE_LAUNCH_S": "1"})
    assert r.returncode == 0 and log[-1][:2] == ["do", "space.new"]
    started = time.time()
    r, log = fakeapp(folder, env={"FAKE_NEVER": "1", "HERDR_OPEN_WAIT": "1"})
    assert r.returncode != 0 and time.time() - started < 6
    assert len(r.stderr.strip().splitlines()) == 1 and "did not answer" in r.stderr and r.stdout == ""


def test_open_script_without_the_app_says_so(fakeapp, tmp_path):
    (fakeapp.bindir / "herdr-app").unlink()
    r, _ = fakeapp(tmp_path)
    assert r.returncode != 0 and len(r.stderr.strip().splitlines()) == 1 and "herdr-app" in r.stderr


def test_open_script_is_shipped_and_the_block_has_no_herdr_by_default(src, home):
    shutil.copytree(ROOT / "shell", src / "shell")
    install(src, home)
    assert (home / SHARE / "shell/herdr_open.py").exists()
    assert "herdr()" not in (home / ".bashrc").read_text()


@pytest.fixture
def hshell(src, home, tmp_path, fakeapp):
    shutil.copytree(ROOT / "shell", src / "shell")
    bashrc = home / ".bashrc"

    def setup(*flags):
        r = run(src, home, *flags)
        assert r.returncode == 0, r.stdout + r.stderr
        return r

    def call(cmd, env=None, cwd=None, interactive=True):
        e = {"PATH": f"{fakeapp.bindir}:/usr/bin:/bin", "HOME": str(home), "DISPLAY": ":0", "FAKE_STATE": str(fakeapp.state), "HERDR_WIN_USERS": str(tmp_path / "no-users"), "HERDR_OPEN_WAIT": "4"}
        e.update(env or {})
        e = {k: v for k, v in e.items() if v is not None}
        fakeapp.reset()
        r = subprocess.run(["bash", "-i", "-c", cmd] if interactive else ["bash", "-c", cmd], env=e, cwd=cwd or tmp_path,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        return r, [a for a in fakeapp.log() if a not in (["status"], ["ls"])]
    call.setup = setup
    return call


def test_herdr_opens_the_app_when_asked_to(hshell, tmp_path):
    hshell.setup("--herdr-opens-app")
    r, log = hshell("herdr")
    assert "old herdr" not in r.stdout and [] in log and ["do", "space.new", "--name", tmp_path.name, "--folder", str(tmp_path)] in log


def test_herdr_finds_the_windows_app_when_it_is_not_on_the_path(hshell, fakeapp, tmp_path):
    """A WSL terminal opened before the app was installed has the Windows PATH of that time."""
    hshell.setup("--herdr-opens-app")
    users = tmp_path / "Users"
    win = users / "Some One/AppData/Local/Programs/herdr-app"
    win.mkdir(parents=True)
    (users / "Public").mkdir()
    (fakeapp.bindir / "herdr-app").rename(win / "herdr-app.exe")
    r, log = hshell("herdr", env={"HERDR_WIN_USERS": str(users)})
    assert "old herdr" not in r.stdout and log[0] == [] and log[-1][:2] == ["do", "space.new"]
    r, log = hshell("herdr", env={"HERDR_WIN_USERS": str(tmp_path / "none")})
    assert r.stdout.splitlines()[0] == "old herdr:" and log == []


def test_herdr_with_arguments_runs_the_terminal_herdr_exactly(hshell):
    hshell.setup("--herdr-opens-app")
    r, log = hshell('herdr server --flag "a b"; echo rc=$?', env={"FAKE_RC": "7"})
    assert r.stdout.splitlines()[:2] == ["old herdr: [server] [--flag] [a b]", "rc=7"] and log == []
    r, log = hshell("herdr --version; echo rc=$?")
    assert r.stdout.splitlines()[:2] == ["old herdr: [--version]", "rc=0"] and log == []


def test_herdr_old_always_runs_the_terminal_herdr(hshell):
    hshell.setup("--herdr-opens-app")
    r, log = hshell("herdr-old; echo rc=$?", env={"FAKE_RC": "3"})
    assert r.stdout.splitlines()[:2] == ["old herdr:", "rc=3"] and log == []


def test_herdr_without_a_display_or_inside_the_terminal_herdr_runs_the_terminal_herdr(hshell):
    hshell.setup("--herdr-opens-app")
    r, log = hshell("herdr", env={"DISPLAY": None})
    assert r.stdout.splitlines()[0] == "old herdr:" and log == []
    r, log = hshell("herdr", env={"HERDR_ENV": "1"})
    assert r.stdout.splitlines()[0] == "old herdr:" and log == []
    r, log = hshell("herdr", env={"DISPLAY": None, "WAYLAND_DISPLAY": "wayland-0"})
    assert "old herdr" not in r.stdout and log[0] == []


def test_herdr_says_one_line_and_fails_when_the_app_does_not_answer(hshell):
    hshell.setup("--herdr-opens-app")
    r, log = hshell("herdr; echo rc=$?", env={"FAKE_NEVER": "1", "HERDR_OPEN_WAIT": "1"})
    assert "rc=1" in r.stdout and len([l for l in r.stderr.splitlines() if "did not answer" in l]) == 1


def test_the_choice_is_remembered_and_can_be_turned_off_and_uninstall_removes_it(src, home, hshell):
    hshell.setup("--herdr-opens-app")
    assert "herdr()" in (home / ".bashrc").read_text()
    hshell.setup()                                                          # a later run without the flag keeps it
    assert "herdr()" in (home / ".bashrc").read_text()
    assert json.loads((home / SHARE / "manifest.json").read_text())["herdr_opens_app"] is True
    hshell.setup("--no-herdr-opens-app")
    assert "herdr()" not in (home / ".bashrc").read_text() and BEGIN in (home / ".bashrc").read_text()
    hshell.setup("--herdr-opens-app")
    before = snapshot(home)
    r = run(src, home, "--uninstall")
    assert r.returncode == 0
    assert "herdr()" not in (home / ".bashrc").read_text() and BEGIN not in (home / ".bashrc").read_text()
    assert not (home / SHARE).exists()


def test_the_herdr_functions_exist_only_in_interactive_shells(hshell):
    hshell.setup("--herdr-opens-app")
    r, _ = hshell('source ~/.bashrc; type -t herdr || echo none', interactive=False)
    assert r.stdout.split()[-1] != "function"          # the plain binary, not our function


def test_an_upgrade_that_swaps_pictures_for_jpg_removes_the_old_ones(src, home, tmp_path, mod):
    app = app_of(tmp_path)
    art = src / "mods/chibi-cast/art"
    art.mkdir()
    (art / "blur-day.png").write_bytes(b"\x89PNG old picture\x00\x01")
    mod.Installer(home, app=app).install()
    (art / "blur-day.png").unlink()
    jpg = bytes(range(256)) * 40
    (art / "frost-day.jpg").write_bytes(jpg)
    mod.Installer(home, app=app).install()
    assert not (app / "mods/chibi-cast/art/blur-day.png").exists()
    assert (app / "mods/chibi-cast/art/frost-day.jpg").read_bytes() == jpg
    assert mod.Installer(home, app=app).verify() == 0
