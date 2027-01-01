#!/usr/bin/env python3
"""Discover signed Chibi releases and install staged files while Herdr is closed."""
import argparse
from contextlib import contextmanager
import csv
import fcntl
import hashlib
import http.client
import io
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request

REPO = "AlaskanTuna/herdr-chibi"
LATEST_URL = f"https://github.com/{REPO}/releases/latest/download/release.json"
SIGNERS = "herdr-chibi ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMg2A3zrHbt2ogY8C1XJqiEzVn2YaItk+/sM4KKbUVaG"
KNOWN = {
    "v1.0.0": "87ca0b2b857d0df8b9e0dc753bddf3f83eb582375ea930cb6323a1820fd58f26",
    "v1.0.1": "8b486d1b3efb1d2eb90cba9d25e03e869871cff440272bf3c516e544ff00044b",
}
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError, tarfile.TarError,
          http.client.HTTPException, subprocess.SubprocessError)
MAX_DOWNLOAD = 32 << 20
MAX_UNPACKED = 96 << 20
SHARE = Path.home() / ".local/share/herdr-chibi"
BASE = Path.home() / ".local/share/herdr-chibi-update"
UNITS = Path.home() / ".config/systemd/user"
TASKLIST = os.environ.get("HERDR_TASKLIST")
TASKLIST_FALLBACK = "/mnt/c/Windows/System32/tasklist.exe"  # a timer has no Windows PATH
MAX_FAILS = 3

# Only byte-for-byte matches of the v1.0.1 units are safe to migrate.
SERVICE = """[Unit]
Description=Install a waiting Herdr design update while the app is closed
ConditionPathExists=%h/.local/share/herdr-chibi/manifest.json
ConditionPathExists=%h/.local/share/herdr-chibi-update/ready.json

[Service]
Type=oneshot
ExecStart=/usr/bin/env python3 %h/.local/share/herdr-chibi-update/herdr_update.py --auto
"""
TIMER = """[Unit]
Description=Look for a waiting Herdr design update every minute

[Timer]
OnStartupSec=1min
OnUnitInactiveSec=1min

[Install]
WantedBy=timers.target
"""


def load(name):
    try:
        out = json.loads((BASE / name).read_text())
    except (OSError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def save(name, value):
    BASE.mkdir(parents=True, exist_ok=True)
    tmp = BASE / f".{name}.{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(json.dumps(value))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, BASE / name)


def log(text):
    with open(BASE / "update.log", "a") as f:
        f.write(f"{time.strftime('%F %T')} {text}\n")


def checksum(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hashes(folder):
    return {str(p.relative_to(folder)): checksum(p) for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def version(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", tag):
        raise ValueError(f"Invalid stable version {tag!r}")
    return tuple(map(int, tag[1:].split(".")))


def fetch(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "herdr-chibi-updater"})
    with urllib.request.urlopen(request, timeout=30) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("Insecure download redirect")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download exceeded the size limit")
    return data


def unpack(payload, digest, folder, tag):
    if "sha256:" + hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("Release checksum mismatch")
    size = 0
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as archive:
        for entry in archive:
            path = PurePosixPath(entry.name)
            size += entry.size
            if (not entry.isfile() or entry.size < 0 or path.is_absolute() or ".." in path.parts
                    or str(path) != entry.name or path in seen or len(seen) >= 2000
                    or size > MAX_UNPACKED):
                raise ValueError("Unexpected release archive entry")
            seen.add(path)
            dest = folder / path
            dest.parent.mkdir(exist_ok=True, parents=True)
            with dest.open("xb") as file:
                file.write(archive.extractfile(entry).read())
            dest.chmod(0o755 if entry.mode & 0o111 else 0o644)
    if (folder / "shell/VERSION").read_text().strip() != tag or not (folder / "install.py").is_file():
        raise ValueError("Release contents do not match the selected version")


def read(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def digest_of(path):
    return checksum(path) if path.is_file() and not path.is_symlink() else None


def damage():
    """Every file matched before an install began, so what differs right after a failed one is not a user edit."""
    found = {}
    for name, rec in manifest().get("files", {}).items():
        digest = digest_of(Path(name))
        if digest not in {rec["sha"], *rec.get("prev", [])}:
            found[name] = digest
    return found


def unfinished(name, rec, manifest):
    """The installer records a file before it writes it. A kill in between leaves the state from before."""
    if (manifest.get("inplace") or {}).get("path") == name:
        return True  # the installer mends this file itself
    if rec.get("prev"):
        return False
    original = rec.get("original")
    return digest_of(Path(name)) == (digest_of(SHARE / "backup" / original) if original else None)


def verify(manifest, recovering=False, damaged=None):
    if not manifest.get("files") or (manifest.get("stopped") and not recovering):
        raise ValueError("Installation missing or interrupted. Run install.py to repair it.")
    for name, rec in manifest["files"].items():
        p = Path(name)
        valid = {rec["sha"]}
        if recovering:
            valid.update(rec.get("prev", []))
        digest = digest_of(p)
        if recovering and (name in (damaged or {}) and digest == damaged[name] or unfinished(name, rec, manifest)):
            continue
        if digest not in valid:
            raise ValueError(f"Managed file changed or missing. Review it before updating: {p}")
    return len(manifest["files"])


def verify_signature(data: bytes, sig: bytes) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        signers, signature = Path(tmp) / "signers", Path(tmp) / "signature"
        signers.write_text(SIGNERS.strip() + "\n")
        signature.write_bytes(sig)
        try:
            result = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", signers, "-I", "herdr-chibi",
                                     "-n", "herdr-chibi-release", "-s", signature],
                                    input=data, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Cannot verify release with ssh-keygen -Y verify") from exc
        if result.returncode:
            raise ValueError("Release signature rejected by ssh-keygen -Y verify")


def asset_url(tag, name):
    version(tag)
    return f"{LATEST_URL.rsplit('/latest/', 1)[0]}/download/{tag}/{name}"


def latest() -> dict:
    return release()


def release(expected=None):
    url = asset_url(expected, "release.json") if expected else LATEST_URL
    data = fetch(url, 1 << 20)
    info = json.loads(data)
    tag = info.get("version") if isinstance(info, dict) else None
    sig = fetch(asset_url(expected or tag, "release.json.sig"), 16384)
    verify_signature(data, sig)
    if expected and tag != expected:
        raise ValueError("Release version does not match requested tag")
    for field, value in (("schema", 1), ("product", "herdr-chibi"), ("asset", f"herdr-chibi-{tag}.tar.gz")):
        if info.get(field) != value or type(info[field]) is not type(value):
            raise ValueError(f"Invalid release {field}")
    for field, length in (("commit", 40), ("sha256", 64)):
        value = info.get(field)
        if not isinstance(value, str) or not re.fullmatch(f"[0-9a-fA-F]{{{length}}}", value):
            raise ValueError(f"Invalid release {field}")
    if type(info.get("size")) is not int or not 0 < info["size"] <= MAX_DOWNLOAD:
        raise ValueError("Invalid release size")
    if "herdr_min" not in info:
        raise ValueError("Missing herdr_min")
    if info["herdr_min"] is not None:
        version("v" + str(info["herdr_min"]))
    return info


@contextmanager
def locked():
    BASE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (BASE / "lock").open("a") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        yield


def write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name, path)


def notify(text: str) -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    line = (" ".join(text.split()) + "\n").encode()
    for name in ("notice", "notice.shown"):
        path = BASE / name
        if path.exists():
            if path.read_bytes() == line:
                return
            break
    write(BASE / "notice", line)


def manifest():
    path = SHARE / "manifest.json"
    data = read(path)
    if path.exists() and not isinstance(data.get("files"), dict):
        raise ValueError("Invalid installation manifest")
    return data


def installed() -> str | None:
    data = manifest()
    if not data:
        return None
    marker = SHARE / "shell/VERSION"
    if str(marker) not in data["files"]:
        return "source"
    journal = load("fails.json")
    broken = journal.get("damaged") or {}
    if retrying() and (str(marker) in broken and digest_of(marker) == broken[str(marker)]
                       or unfinished(str(marker), data["files"][str(marker)], data)):
        return journal.get("previous")
    try:
        tag = marker.read_text().strip()
        version(tag)
        record = data["files"][str(marker)]
        if checksum(marker) not in {record["sha"], *record.get("prev", [])}:
            raise ValueError("edited")
    except (OSError, ValueError) as exc:
        raise ValueError(f"Managed file changed or missing. Review it before updating: {marker}") from exc
    return tag


def install_args():
    args = shlex.split(load("machine.json").get("args", ""))
    app = manifest().get("app") or os.environ.get("HERDR_APP_HOME")
    if app and not any(a == "--app-home" or a.startswith("--app-home=") for a in args):
        args.extend(["--app-home", app])
    return args


def app_paths():
    args = install_args()
    paths = {manifest().get("app")}
    for i, arg in enumerate(args):
        if arg == "--app-home":
            paths.add(args[i + 1])
        elif arg.startswith("--app-home="):
            paths.add(arg.split("=", 1)[1])
    return [Path(p).expanduser().resolve() for p in paths if p]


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


def app_running(drive=None):
    """Only a recognizable process list can establish that Herdr is closed."""
    local = drive / "Windows/System32/tasklist.exe" if drive else None
    exe = TASKLIST or shutil.which("tasklist.exe")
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


def app_open() -> bool | None:
    try:
        linux = subprocess.run(["pgrep", "-x", "herdr-app"], capture_output=True, timeout=10)
        if linux.returncode == 0:
            return True
        for path in app_paths():
            drive = drvfs_root(path)
            if drive:
                running = app_running(drive)
                if running is not False:
                    return running
        return False if linux.returncode == 1 else None
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def wait_reason():
    state = app_open()
    if state is True:
        return "Close the Herdr window first (your agents keep running)."
    if state is None:
        return "Cannot tell whether Herdr is closed."
    for path in app_paths():
        drive = re.match(r"^(/mnt/[a-zA-Z])(?:/|$)", str(path))
        if not path.is_dir() or (drive and not os.path.ismount(drive[1])):
            return "App directory unavailable. Check the path or WSL mount."
    return ""


def newer(tag, current):
    target = version(tag)
    return current in (None, "source") or target > version(current)


def manifest_hash():
    path = SHARE / "manifest.json"
    return checksum(path) if path.is_file() else None


def retrying():
    fails = load("fails.json")
    # The manifest is written before each file, even across a change of target.
    return "before" in fails and fails["before"] != manifest_hash()


def pending(read_only=False) -> dict | None:
    ready = load("ready.json")
    marker = BASE / "pending"
    if ready:
        tag = ready["version"]
        version(tag)
        current = installed()
        if ready.get("rollback") is True or newer(tag, current) or (tag == current and retrying()):
            if not read_only and not marker.exists():
                marker.touch()
                notify(ready_message(tag))
            return ready
        if tag == current and not read_only and marker.exists():
            # An older updater, or a kill at the end of an install, leaves the marker and no message.
            notify(installed_message(tag))
    if not read_only:
        marker.unlink(missing_ok=True)
    return None


def prune():
    keep = {installed(), load("ready.json").get("version"), load("previous.json").get("version"),
            load("fails.json").get("previous")}
    for old in BASE.glob("src-*"):
        if old.name[4:] not in keep:
            shutil.rmtree(old, ignore_errors=True)


def ready_message(tag):
    return f"Herdr Chibi {tag} is ready. It installs when you close Herdr."


def installed_message(tag):
    return f"Herdr Chibi is now {tag}. Turn automatic updates off with: herdr-chibi auto off"


def queue(tag, files, rollback):
    save("ready.json", {"version": tag, "files": files, "rollback": rollback})
    (BASE / "pending").touch()
    prune()
    log(f"{tag} staged")
    message = ready_message(tag)
    notify(message)
    return 0, message


def stage_bytes(payload, digest, tag, args=None, rollback=False):
    if not newer(tag, installed()) and not rollback:
        raise ValueError("Refusing a lower or equal version")
    files = keep_source(payload, digest, tag)
    if args is not None:
        save("machine.json", {"args": args})
    return queue(tag, files, rollback)


def keep_source(payload, digest, tag):
    dest = BASE / f"src-{tag}"
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        folder = Path(tmp) / "release"
        unpack(payload, "sha256:" + digest.lower(), folder, tag)
        files = hashes(folder)
        if dest.exists():
            shutil.rmtree(dest)
        folder.rename(dest)
    return files


def archive(info):
    payload = fetch(asset_url(info["version"], info["asset"]), MAX_DOWNLOAD)
    if len(payload) != info["size"]:
        raise ValueError("Release size mismatch")
    return payload


def download_source(tag):
    if tag in KNOWN:
        payload = fetch(asset_url(tag, f"herdr-chibi-{tag}.tar.gz"), MAX_DOWNLOAD)
        return keep_source(payload, KNOWN[tag], tag)
    info = release(tag)
    return keep_source(archive(info), info["sha256"], tag)


def stage(tar, sha, version, args=None, rollback=False):
    with locked():
        try:
            return stage_bytes(Path(tar).read_bytes(), sha, version, args, rollback)
        except ERRORS as exc:
            return 1, str(exc)


def compatible(minimum):
    if minimum:
        for app in app_paths() or [Path.home() / ".config/herdr-app"]:
            try:
                last = read(app / "update-notes.json")["last_run"]
                if version("v" + last.removeprefix("v")) < version("v" + minimum):
                    return False
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
    return True


TIMERS = ["herdr-chibi-check.timer", "herdr-chibi-update.timer"]


def auto_enabled():
    return read(BASE / "auto.json").get("on", True) is True


def timers_enabled():
    try:
        if Path.home() != Path(pwd.getpwuid(os.getuid()).pw_dir):
            return None
        result = subprocess.run(["systemctl", "--user", "is-enabled", *TIMERS],
                                capture_output=True, text=True, timeout=30)
    except (KeyError, OSError, subprocess.SubprocessError):
        return None
    states = result.stdout.splitlines()
    if any(state in ("disabled", "masked", "not-found", "static") for state in states):
        return False
    if result.returncode == 0 and states == ["enabled"] * len(TIMERS):
        return True
    return None


def auto_state() -> dict:
    return {"on": auto_enabled(), "active": timers_enabled()}


def discover(auto, check_only=False, args=None):
    current = installed()
    writing = retrying()
    result = {"state": "pending" if writing else "current", "installed": current}
    if auto and (not auto_enabled() or current in ("source", None)):
        return result
    waiting = pending()
    if writing and waiting and not check_only and not auto:
        return dict(result, state="ready")
    info = latest()
    tag = info["version"]
    result["latest"] = tag
    if not newer(tag, current) or (auto and tag in load("skip.json").get("versions", [])):
        return result
    if not compatible(info["herdr_min"]):
        return dict(result, state="incompatible", message=f"Requires Herdr {info['herdr_min']}")
    if check_only:
        return dict(result, state="available")
    if waiting and (waiting.get("rollback") or version(waiting["version"]) > version(tag)):
        return dict(result, state="pending")
    if not waiting or waiting["version"] != tag or hashes(BASE / f"src-{tag}") != waiting["files"]:
        stage_bytes(archive(info), info["sha256"], tag, args)
    return dict(result, state="ready")


def find(auto: bool) -> dict:
    with locked():
        current = installed()
        if (current not in (None, "source") and (not auto or auto_enabled())
                and not retrying() and not (BASE / f"src-{current}").is_dir()):
            try:
                files = download_source(current)
                record = load("installed.json")
                if record.get("version") != current:
                    record = {"version": current}
                save("installed.json", dict(record, files=files))
            except ERRORS:
                pass  # Recovery can retry this download later.
        return discover(auto)


def restore(tag, failed):
    version(tag)
    src = BASE / f"src-{tag}"
    record = load("installed.json")
    files = record.get("files" if record.get("version") == tag else "previous_files")
    if not files or not src.is_dir() or hashes(src) != files:
        files = download_source(tag)
    skipped = set(load("skip.json").get("versions", []))
    save("skip.json", {"versions": sorted(skipped | {failed})})
    queue(tag, files, True)


def rollback() -> dict:
    with locked():
        current = installed()
        previous = load("previous.json").get("version")
        if not previous or current in (None, "source"):
            raise ValueError("No previous release available")
        verify(manifest(), retrying())
        restore(previous, current)
        code, message = apply(False)
        return {"state": "error" if code else "installed", "installed": installed(), "message": message}


def run_installer(src, args):
    commands = [([sys.executable, "-I", "-B", "install.py", *flags], (0,))
                for flags in (args, ["--verify"])]
    commands.append(([sys.executable, "-I", "-B", str(SHARE / "collector/chibi_data.py"), "selftest"], (0, 2)))
    messages = []
    for cmd, allowed in commands:
        if cmd[-1] == "selftest" and not Path(cmd[3]).is_file():
            raise ValueError("Installed collector missing")
        result = subprocess.run(cmd, cwd=src, capture_output=True, text=True, timeout=600,
                                env={**os.environ, "CHIBI_UPDATING": "1"})
        if result.returncode not in allowed:
            reason = (result.stdout + result.stderr).strip()[-2000:]
            log(reason)
            raise ValueError(f"{cmd[3]} {' '.join(cmd[4:])} ended with {result.returncode}. {reason}")
        if cmd[3] == "install.py" and "--verify" not in cmd:
            messages = result.stdout.strip().splitlines()
    return messages


def finish(ready, previous):
    tag = ready["version"]
    old = load("installed.json")
    record = {"version": tag, "files": ready["files"], "at": time.strftime("%F %T")}
    if previous and previous != "source" and previous != tag and not ready.get("rollback"):
        save("previous.json", {"version": previous})
        if old.get("version") == previous:
            record["previous_files"] = old.get("files")
    if ready.get("rollback"):
        (BASE / "previous.json").unlink(missing_ok=True)
        save("ready.json", dict(ready, rollback=False))
    script = BASE / f"src-{tag}/shell/herdr_update.py"
    if script.is_file():
        code = script.read_bytes()
        if b"--check" in code:
            write(BASE / "herdr_update.py", code)
    save("installed.json", record)
    (BASE / "fails.json").unlink(missing_ok=True)
    (BASE / "pending").unlink(missing_ok=True)
    prune()
    log(f"{tag} installed")
    message = installed_message(tag)
    notify(message)
    return 0, message


def failure(journal, reason):
    tag = journal["version"]
    journal.update(count=journal["count"] + 1, at=time.time())
    save("fails.json", journal)
    message = f"Herdr Chibi {tag} failed: {reason}"
    log(message)
    notify(message)
    if (journal["count"] == MAX_FAILS and journal["previous"] not in (None, "source")
            and not load("ready.json").get("rollback")):
        return recover(journal)
    return 1, message


def recover(journal):
    tag, previous = journal["version"], journal["previous"]
    try:
        restore(previous, tag)
        code, result = apply(True)
        message = f"Herdr Chibi {tag} failed three times and was skipped. {result}"
    except ERRORS as exc:
        code, message = 1, f"Herdr Chibi {tag} failed. Cannot restore {previous}: {exc}"
    notify(message)
    return code, message


def apply(auto, messages=None):
    ready = load("ready.json")
    writing = retrying()
    try:
        if not pending():
            return 0, "Herdr's design is up to date."
        current = installed()
    except (OSError, ValueError) as exc:
        notify(str(exc))
        return 1, str(exc)
    tag = ready["version"]
    version(tag)
    if auto and (not auto_enabled() or current == "source"):
        return 0, "Automatic updates are off for this installation."
    journal = load("fails.json")
    if journal.get("version") != tag or (not writing and journal.get("previous") != current):
        if writing:
            journal = {"version": tag, "previous": journal["previous"], "count": 0, "before": journal["before"],
                       "damaged": journal.get("damaged", {})}
        else:
            journal = {"version": tag, "previous": current, "count": 0}
    if auto and journal["count"] >= MAX_FAILS:
        if journal.get("previous") not in (None, "source") and not ready.get("rollback"):
            return recover(journal)
        return 0, ""
    # After the check above: a kill while recovery starts can leave the failed version skipped and still queued.
    if auto and not ready.get("rollback") and tag in load("skip.json").get("versions", []):
        return 0, f"Skipping {tag}."
    if auto and journal.get("at") is not None and time.time() - journal["at"] < 60:
        return 0, ""
    reason = wait_reason()
    if reason:
        return int(not auto), reason
    src = BASE / f"src-{tag}"
    if not ready.get("files") or hashes(src) != ready["files"]:
        return failure(journal, "its files are damaged, so nothing was installed")
    if current:
        try:
            verify(manifest(), writing, journal.get("damaged"))
        except ERRORS as exc:
            notify(str(exc))
            return 1, str(exc)
    args = install_args()
    reason = wait_reason()
    if reason:
        return int(not auto), reason
    journal.setdefault("before", manifest_hash())
    save("fails.json", journal)
    try:
        output = run_installer(src, args)
        if installed() != tag:
            raise ValueError("Installer did not record the requested release")
    except ERRORS as exc:
        try:
            journal["damaged"] = damage()
        except ERRORS as error:  # the failure itself must still be counted
            log(f"cannot inspect the failed install: {error}")
        reason = wait_reason()
        guarded = "Nothing was changed." in str(exc) and any(
            word in str(exc) for word in ("running", "mount", "Cannot tell"))
        if reason or guarded:
            save("fails.json", journal)
            return int(not auto), reason or str(exc)
        return failure(journal, exc)
    if messages is not None:
        messages.extend(output)
    return finish(ready, journal["previous"])


def install(auto: bool) -> tuple[int, str]:
    with locked():
        return apply(auto)


def units():
    result = {}
    for action, schedule, flag in (("check", "hourly\nRandomizedDelaySec=30min\nPersistent=true", "--check"),
                                   ("update", "minutely", "--auto")):
        name = f"herdr-chibi-{action}"
        condition = "ConditionPathExists=%h/.local/share/herdr-chibi-update/pending\n" if action == "update" else ""
        result[name + ".service"] = (
            f"[Unit]\nDescription=Herdr Chibi {action}\n"
            "ConditionPathExists=%h/.local/share/herdr-chibi/manifest.json\n"
            f"{condition}\n[Service]\nType=oneshot\n"
            f"ExecStart=/usr/bin/env python3 -I %h/.local/share/herdr-chibi-update/herdr_update.py {flag}\n")
        result[name + ".timer"] = (f"[Unit]\nDescription=Herdr Chibi {action} timer\n\n"
                                   f"[Timer]\nOnCalendar={schedule}\n\n[Install]\nWantedBy=timers.target\n")
    return result


def configure(on, remove=False):
    save("auto.json", {"on": on})
    if Path.home() != Path(pwd.getpwuid(os.getuid()).pw_dir):
        return 1, "No user manager for this home. Updates are manual."
    if on and ("CHIBI_UPDATING" not in os.environ or not (BASE / "herdr_update.py").is_file()):
        write(BASE / "herdr_update.py", Path(__file__).read_bytes())
    legacy = {"herdr-chibi-update.service": SERVICE, "herdr-chibi-update.timer": TIMER}
    managed, edited = [], []
    for name, content in units().items():
        path = UNITS / name
        if path.is_symlink() or (path.exists() and path.read_bytes() not in
                                 [s.encode() for s in (content, legacy.get(name)) if s]):
            edited.append(name)
        else:
            managed.append((path, content))
    if on and edited:
        return 1, "Kept edited units: " + ", ".join(edited)
    if on:
        UNITS.mkdir(parents=True, exist_ok=True)
        for path, content in managed:
            write(path, content.encode())
    steps = [["daemon-reload"], ["enable", "--now", *TIMERS]] if on else [["disable", "--now", *TIMERS]]
    errors = []
    for step in steps:
        try:
            r = subprocess.run(["systemctl", "--user", *step], capture_output=True, text=True, timeout=30)
            if r.returncode:
                errors.append(r.stderr.strip() or "systemctl failed")
                break
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(str(exc))
            break
    if remove:
        for path, _ in managed:
            path.unlink(missing_ok=True)
    if edited:
        errors.append("Kept edited units: " + ", ".join(edited))
    if errors:
        return 1, "Cannot configure user timers. Updates are manual. " + " ".join(errors)
    return 0, "Automatic updates are on." if on else "Automatic updates are off."


def enable():
    return configure(True)


def disable(remove=False):
    return configure(False, remove)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    for flag in ("auto", "pending", "enable", "disable", "check"):
        actions.add_argument("--" + flag, action="store_true")
    actions.add_argument("--stage", metavar="TAR")
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--sha")
    parser.add_argument("--version")
    parser.add_argument("--install-args")
    a = parser.parse_args()
    if a.remove and not a.disable:
        parser.error("--remove needs --disable")
    try:
        if a.pending:
            return 0 if pending(read_only=True) else 1
        if a.enable:
            code, text = enable()
        elif a.disable:
            code, text = disable(a.remove)
        elif a.stage:
            if not a.sha or not a.version:
                parser.error("--stage needs --sha and --version")
            code, text = stage(a.stage, a.sha, a.version, a.install_args, a.rollback)
        elif a.rollback:
            result = rollback()
            code, text = int(result["state"] == "error"), result["message"]
        elif a.check:
            try:
                find(True)
            except OSError as exc:  # offline: the next hour tries again
                log(f"check failed: {exc}")
            return 0
        else:
            code, text = install(a.auto)
    except ERRORS as exc:
        code, text = 1, f"Herdr Chibi update failed: {exc}"
        if not a.pending:
            notify(text)
    if text and not a.auto:
        print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
