#!/usr/bin/env python3
"""Publish tested snapshots of remote main from a private clone. See docs/releases.md."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
import fcntl
import importlib.util
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

REPO = "AlaskanTuna/herdr-chibi"
ORIGIN = f"https://github.com/{REPO}.git"
VERSION = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
RUNTIME = ("layouts", "mods", "collector", "claude", "shell")
STATE = Path.home() / ".local/state/herdr-chibi-publisher"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


soak = load(Path(__file__).with_name("soak.py"))


def engine():
    return load(STATE / "clone/shell/herdr_update.py")


def cmd(*args, cwd=None, env=None, capture=True, timeout=180, data=None):
    if args[0] == "git":
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_TERMINAL_PROMPT"] = "0"
    with subprocess.Popen(args, cwd=cwd or STATE, env=env, start_new_session=True,
                          stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE if capture else sys.stderr) as child:
        try:
            output, _ = child.communicate(data, timeout=timeout)
            if child.returncode:
                raise subprocess.CalledProcessError(child.returncode, args)
            if capture:
                return output if data is not None else output.decode().strip()
        finally:
            # A test can exit while grandchildren still own its temporary home.
            with suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)


def read(path):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return {}


def save(name, value):
    tmp = STATE / (name + ".tmp")
    tmp.write_text(json.dumps(value) + "\n")
    tmp.replace(STATE / (name + ".json"))


def phase(name):
    save("phase", dict(tag=read(STATE / "candidate.json")["tag"], phase=name))


def require(condition, why):
    if not condition:
        raise ValueError(why)


def git(*args):
    return cmd("git", *args, cwd=STATE / "clone")


def gh(*args):
    return cmd("gh", *args, "--repo", REPO)


def bump(previous, messages):
    """Conventional commits choose the largest change since the previous release."""
    if not previous:
        return "v1.0.0"
    x, y, z = map(int, VERSION.fullmatch(previous).groups())
    if re.search(r"^(?:[a-z]+(?:\([^)]+\))?!:|BREAKING[ -]CHANGE:)", messages, re.M):
        return f"v{x+1}.0.0"
    if re.search(r"^feat(?:\([^)]+\))?:", messages, re.M):
        return f"v{x}.{y+1}.0"
    return f"v{x}.{y}.{z+1}"


def sync():
    clone = STATE / "clone"
    if not clone.exists():
        with tempfile.TemporaryDirectory(dir=STATE) as tmp:
            target = Path(tmp) / "clone"
            cmd("git", "clone", "--no-checkout", "--branch", "main", ORIGIN, str(target), cwd=STATE)
            target.rename(clone)
    require(not clone.is_symlink() and not (clone / ".git").is_symlink() and (clone / ".git").is_dir(), "Invalid publisher clone")
    for flags in ([], ["--push"]):
        require(git("remote", "get-url", *flags, "origin") == ORIGIN, "Unexpected origin")
    git("fetch", "--tags", "origin", "+refs/heads/main:refs/remotes/origin/main")
    head = git("rev-parse", "refs/remotes/origin/main")
    last = read(STATE / "main.json").get("commit") or read(STATE / "published.json").get("commit")
    if last:
        try:
            git("merge-base", "--is-ancestor", last, head)
        except subprocess.CalledProcessError as exc:
            if exc.returncode == 1:
                raise ValueError("main was rewritten") from exc
            raise
    save("main", dict(commit=head))
    return head, git("tag", "--list", "v*").splitlines()


def checkout(commit):
    git("checkout", "--detach", "--force", commit)
    git("clean", "-fdx")


def version(tag):
    return tuple(map(int, VERSION.fullmatch(tag).groups()))


def changes(receipt, commit):
    return receipt["commit"] + ".." + commit if receipt.get("commit") else commit


def plan(head, tags, receipt, source="main"):
    checkout(head)
    payload = payload_id(STATE / "clone")
    previous = receipt.get("tag")
    messages = "" if source == "revert" else git("log", "--format=%B", changes(receipt, head))
    tag = bump(previous, messages)
    for used in [*tags, *receipt.get("used", [])]:
        if VERSION.fullmatch(used) and version(used) >= version(tag):
            tag = bump(used, "")
    return dict(commit=head, tag=tag, payload=payload, sha256=None, size=None, status="testing",
                soaked=0, silent=0, checked=None, installed_at=None, baseline=[], reason="",
                now=source == "revert", source=source)


def safe_sources(root):
    for p in root.rglob("*"):
        name = p.name.lower()
        require(not p.is_symlink(), f"Symlink in source: {p}")
        require(not (name.startswith(".env") or name in ("auth.json", "credentials.json", ".ssh",
                "manifest.json", "id_rsa", "id_ed25519", "machine.json", "ready.json")
                or p.suffix.lower() in (".pem", ".key", ".sqlite", ".db", ".log", ".p12", ".otf", ".ttf")),
                f"Unexpected private file: {p}")


def packaged(root):
    files = {"install.py": root / "install.py", "LICENSE": root / "LICENSE"}
    for d in RUNTIME:
        require(not (root / d).is_symlink(), "Symlink in payload")
        for p in (root / d).rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and ".test." not in p.name:
                files[p.relative_to(root).as_posix()] = p
    require("shell/chibi.py" in files and "layouts/chibi.json" in files, "Incomplete payload")
    files.pop("shell/VERSION", None)
    require(not any(p.is_symlink() for p in files.values()), "Symlink in payload")
    return files


def mode(file):
    return 0o755 if file and file.stat().st_mode & 0o111 else 0o644


def payload_id(root) -> str:
    digest = hashlib.sha256()
    for name, file in sorted(packaged(root).items()):
        data = file.read_bytes()
        digest.update(f"{name}\0{mode(file)}\0{len(data)}\0".encode())
        digest.update(data)
    return digest.hexdigest()


def package(root, output, tag):
    require(VERSION.fullmatch(tag), "Invalid release tag")
    files = packaged(root)
    files["shell/VERSION"] = None
    archive = output / f"herdr-chibi-{tag}.tar.gz"
    with archive.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as tar:
            for name, file in sorted(files.items()):
                data = file.read_bytes() if file else (tag + "\n").encode()
                item = tarfile.TarInfo(name)
                item.size = len(data)
                item.mode = mode(file)
                tar.addfile(item, io.BytesIO(data))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / "SHA256SUMS").write_text(f"{digest}  {archive.name}\n")
    return archive, digest


def smoke(archive, scratch):
    root, home = scratch / "payload", scratch / "profile"
    home.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(root, filter="data")
    rc = home / ".bashrc"
    rc.write_text("export EDITOR=vi\n")
    env = dict(HOME=str(home), PATH="/usr/bin:/bin", LANG="C.UTF-8", HERDR_WIN_USERS=str(home / "Users"))
    env["XDG_RUNTIME_DIR"] = str(home)
    for flags in ([], ["--verify"], ["--uninstall"]):
        cmd(*sandbox(scratch), sys.executable, "-I", "install.py", "--home", str(home), *flags, cwd=root, env=env)
    require(rc.read_text() == "export EDITOR=vi\n" and not (home / ".local/share/herdr-chibi/manifest.json").exists(),
            "Isolated removal failed")


def sandbox(scratch):
    """Tests run code that has not soaked yet. Give it no network, no key, no login and no way out."""
    args = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/run", "--tmpfs", "/tmp"]
    for name in (".config", ".ssh", ".gnupg", ".claude", ".codex", ".local/state", ".local/share/keyrings"):
        if (Path.home() / name).is_dir():
            args += ["--tmpfs", str(Path.home() / name)]
    for path in (STATE / "clone",):
        if path.is_dir():
            args += ["--ro-bind", str(path), str(path)]
    return [*args, "--bind", str(scratch), str(scratch), "--unshare-net", "--unshare-pid", "--unshare-ipc",
            "--die-with-parent", "--"]


def tests(root, scratch, changes):
    safe_sources(root)

    def check(args, cwd=root):
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            home = Path(tmp)
            runtime = home / "run"
            runtime.mkdir(mode=0o700)
            (home / ".hushlogin").touch()
            env = dict(HOME=tmp, PATH=os.environ["PATH"], LANG="C.UTF-8", TMPDIR=tmp,
                       XDG_RUNTIME_DIR=str(runtime), HERDR_WIN_USERS=str(home / "Windows"),
                       PYTHONDONTWRITEBYTECODE="1", CI="true")
            cmd(*sandbox(scratch), *args, cwd=cwd, env=env, timeout=900, capture=False)

    check(["gitleaks", "git", "--redact", "--log-opts=" + changes, "."], STATE / "clone")
    check(["gitleaks", "dir", "--redact", "."])
    files = sorted((root / "tests").glob("test_*.py"))
    require(files, "No pytest files")
    jobs = [[sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(file)]
            for file in files]
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(check, job) for job in jobs]
    for job, future in zip(jobs, futures):
        try:
            future.result()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            check(job)
    check(["bun", "test", "tests/", "mods/"])
    check(["claude", "plugin", "test", "./claude/chibi-tps"])


def build(c, receipt, output, persist=True):
    with tempfile.TemporaryDirectory(prefix="chibi-release-") as temp:
        scratch = Path(temp)
        root = scratch / "source"
        shutil.copytree(STATE / "clone", root, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        require(payload_id(root) == c["payload"], "Payload changed")
        if persist:
            phase("test")
        tests(root, scratch, changes(receipt, c["commit"]))
        if persist:
            phase("build")
        require(payload_id(root) == c["payload"], "Tests changed packaged files")
        output.mkdir(exist_ok=True)
        archive, digest = package(root, output, c["tag"])
        smoke(archive, scratch)
        c.update(sha256=digest, size=archive.stat().st_size)


def archive_for(c):
    return STATE / c["tag"] / f"herdr-chibi-{c['tag']}.tar.gz"


def checked_archive(c):
    archive = archive_for(c)
    require(archive.stat().st_size == c["size"] and
            hashlib.sha256(archive.read_bytes()).hexdigest() == c["sha256"], "Archive changed")
    return archive


def herdr_min():
    """The oldest Herdr a release works with. The pull request that needs a newer one adds the file."""
    path = STATE / "clone/shell/HERDR_MIN"
    value = path.read_text().strip() if path.exists() else None
    require(value is None or re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value), "Invalid shell/HERDR_MIN")
    return value


def accepted(data, signature):
    """Both this build and the one users already run must accept the signature. A wrong key would strand them."""
    update = engine()
    update.verify_signature(data, signature)
    tag = read(STATE / "published.json").get("tag")
    line = re.search(r'^SIGNERS = (".*")$', git("show", tag + ":shell/herdr_update.py"), re.M) if tag else None
    if line:
        update.SIGNERS = json.loads(line[1])
        update.verify_signature(data, signature)


def sign(c, archive):
    manifest = dict(schema=1, product="herdr-chibi", version=c["tag"], commit=c["commit"],
                    asset=archive.name, size=c["size"], sha256=c["sha256"], herdr_min=herdr_min())
    data = (json.dumps(manifest, sort_keys=True) + "\n").encode()
    key = Path.home() / ".config/herdr-chibi/release-key"
    require(key.stat().st_mode & 0o777 == 0o600, "Release key must have mode 600")
    signature = cmd("ssh-keygen", "-Y", "sign", "-f", str(key), "-n", "herdr-chibi-release", data=data)
    accepted(data, signature)
    folder = archive.parent
    (folder / "release.json").write_bytes(data)
    (folder / "release.json.sig").write_bytes(signature)
    (folder / "SHA256SUMS").write_text(f"{c['sha256']}  {archive.name}\n")
    return {name: "sha256:" + hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in (archive.name, "SHA256SUMS", "release.json", "release.json.sig")}


def release_info(tag):
    rows = json.loads(gh("release", "list", "--limit", "50", "--json", "tagName"))
    if not any(r["tagName"] == tag for r in rows):
        return None
    return json.loads(gh("release", "view", tag, "--json", "assets,isDraft,isPrerelease,url"))


def publish(c):
    tag = c["tag"]
    archive = checked_archive(c)
    phase("sign")
    expected = sign(c, archive)
    require(cmd("gh", "api", "user", "--jq", ".login") == "AlaskanTuna", "Unexpected GitHub account")
    phase("tag")
    git("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
        "push", "--no-follow-tags", "origin", c["commit"] + ":refs/tags/" + tag)
    phase("draft")
    info = release_info(tag)
    if not info:
        notes = "Restores the previous stable release." if c["source"] == "revert" else git(
            "log", "--format=- %s", changes(read(STATE / "published.json"), c["commit"]))
        gh("release", "create", tag, "--draft", "--verify-tag", "--title", f"Herdr Chibi {tag}",
           "--notes", notes)
        info = release_info(tag)
    require(info and not info["isPrerelease"], "Cannot identify the stable release")
    phase("upload")
    for name, want in expected.items():
        existing = next((a for a in info["assets"] if a["name"] == name), None)
        if existing:
            require(existing.get("digest") == want, f"Existing asset conflict: {name}")
        else:
            require(info["isDraft"], "Refusing to modify a published release")
            gh("release", "upload", tag, str(archive.parent / name))
    phase("compare")
    info = release_info(tag)
    require({a["name"]: a.get("digest") for a in info["assets"]} == expected, "Remote assets differ")
    phase("public")
    if info["isDraft"]:
        gh("release", "edit", tag, "--draft=false", "--latest")
    published = release_info(tag)
    require(not published["isDraft"], "Release is still a draft")
    phase("record")
    record(c, published["url"])


def record(c, url):
    receipt = read(STATE / "published.json")
    if receipt.get("tag") != c["tag"]:
        previous = {k: receipt[k] for k in ("tag", "commit", "payload", "sha256", "size") if k in receipt}
        reverted = receipt.get("reverted", [])
        if c["source"] == "revert":
            reverted.append(receipt["payload"])
            previous = receipt["previous"]
        save("published", dict(c, status="public", url=url, published_at=int(time.time()),
                               previous=previous, used=receipt.get("used", []), reverted=reverted))
    c.update(status="public")
    save("candidate", c)
    if c["source"] == "main":
        refresh_tools(c["commit"])


def health(tag):
    errors = set()
    answered = None
    for path in (Path.home() / ".local/state/herdr-chibi/health").glob("*.json"):
        row = read(path)
        if tag and row.get("version") == tag:
            errors.update(row["errors"])
            if path.stem == "workers":
                answered = row["ok_at"]
    return errors, answered


def observe(tag):
    update = engine()
    errors, answered = health(tag)
    edited = False
    with update.locked():  # an install in progress looks like an edit
        try:
            installed = update.installed()
        except ValueError:
            installed, edited = None, True
        if not all(p.is_dir() for p in update.app_paths()):
            installed = None  # an unmounted drive says nothing about the build
        if installed and installed != "source":
            try:
                update.verify(update.manifest())
            except ValueError:
                edited = True
    return dict(installed=installed, errors=errors, edited=edited, answered_at=answered,
                app_open=update.app_open())


def stage(c):
    archive = checked_archive(c)
    cmd(sys.executable, "-I", str(STATE / "clone/shell/herdr_update.py"), "--stage", str(archive),
        "--sha", c["sha256"], "--version", c["tag"], capture=False)


def hold(c, receipt, reason):
    c.update(status="held", reason=reason)
    save("candidate", c)
    phase("rollback")
    update = engine()
    if c["source"] == "revert":
        receipt = receipt["previous"]
    try:
        staged = c["tag"] in (update.load("ready.json").get("version"), update.installed())
    except ValueError:  # an edited install takes no other version, so leave it alone
        receipt, staged = {}, False
    if receipt.get("tag") and (staged or c["source"] == "revert"):
        archive = archive_for(receipt)
        if not archive.exists():
            archive.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
                gh("release", "download", receipt["tag"], "--pattern", archive.name, "--dir", tmp)
                (Path(tmp) / archive.name).replace(archive)
        digest = receipt.get("sha256") or update.KNOWN[receipt["tag"]]
        require(hashlib.sha256(archive.read_bytes()).hexdigest() == digest, "Rollback archive changed")
        code, message = update.stage(archive, digest, receipt["tag"], rollback=True)
        require(code == 0, message)
    update.notify(f"Herdr Chibi {c['tag']} held. {reason}")
    phase("held")


def baseline(tags):
    receipt = read(STATE / "published.json")
    if not receipt and any(VERSION.fullmatch(t) for t in tags):
        tag = json.loads(gh("release", "view", "--json", "tagName"))["tagName"]
        require(tag in tags and VERSION.fullmatch(tag), "Unknown Latest release")
        receipt.update(tag=tag, commit=git("rev-parse", tag + "^{commit}"))
    if receipt.get("tag") and not receipt.get("payload"):
        checkout(receipt["commit"])
        receipt["payload"] = payload_id(STATE / "clone")
        save("published", receipt)
    return receipt


def reserve(c, receipt):
    used = receipt.setdefault("used", [])
    if c["tag"] not in used:
        used.append(c["tag"])
        save("published", receipt)


def start(c, receipt):
    save("candidate", c)
    reserve(c, receipt)
    if c["source"] == "revert":
        phase("latest")
        gh("release", "edit", receipt["previous"]["tag"], "--latest")
    try:
        build(c, receipt, STATE / c["tag"])
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as exc:
        hold(c, receipt, f"Release checks failed ({type(exc).__name__})")
        return
    c["baseline"] = sorted(health(receipt.get("tag"))[0])
    c["status"] = "publishing" if c["now"] else "staged"
    save("candidate", c)
    if c["now"]:
        publish(c)
        offer(c)
    else:
        queue(c, receipt)


def queue(c, receipt):
    phase("stage")
    try:
        stage(c)
    except (ValueError, subprocess.CalledProcessError) as exc:
        hold(c, receipt, f"Stage failed ({type(exc).__name__})")
        return
    phase("queued")


def monitor(c, receipt):
    skip = read(Path.home() / ".local/share/herdr-chibi-update/skip.json")
    if c["tag"] in skip.get("versions", []):
        hold(c, receipt, "Installation failed or rolled back")
        return True
    seen = observe(c["tag"])
    if not seen["edited"] and seen["installed"] != c["tag"] and c["status"] == "staged":
        return False
    c = soak.advance(c, seen, time.time())
    kind, reason = soak.decide(c, seen)
    if kind == "hold":
        hold(c, receipt, reason)
    else:
        c["status"] = "publishing" if kind == "publish" else "soaking"
        save("candidate", c)
        if kind == "publish":
            publish(c)
    return True


def eligible(job, receipt):
    return job["payload"] != receipt.get("payload") and job["payload"] not in receipt.get("reverted", [])


def refresh_tools(commit):
    """The installed publisher follows the last public release. An unsoaked merge must not reach the signing key."""
    here = Path(__file__).resolve().parent
    if here != Path.home() / ".local/share/herdr-chibi-publisher/tools":
        return
    for name in ("release.py", "soak.py"):
        text = git("show", f"{commit}:tools/{name}") + "\n"
        if text != (here / name).read_text():
            compile(text, name, "exec")
            tmp = here / (name + ".tmp")
            tmp.write_text(text)
            tmp.replace(here / name)


def report(error, now):
    """Tell the maintainer about a failure that needs a person, or that lasts over an hour."""
    old = read(STATE / "failure.json")
    since = old["since"] if old.get("error") == error else now
    save("failure", dict(error=error, since=since))
    if now - since >= 3600 or not error.startswith("Command "):
        with suppress(OSError, ValueError, KeyError, AttributeError):
            engine().notify(f"Herdr Chibi release stopped. {error}")


def unpublished(c):
    info = release_info(c["tag"])
    if info and not info["isDraft"]:
        return False
    if info:
        gh("release", "delete", c["tag"], "--yes")
    return True


def offer(c):
    """Queue a release that skipped the soak here as well, in place of an older build that still waits."""
    try:
        stage(c)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"note: not queued on this machine. {exc}", file=sys.stderr)


def dispatch(args):
    action = args.command
    c = read(STATE / "candidate.json")
    status = c.get("status")
    receipt = read(STATE / "published.json")
    if action == "status":
        return c or receipt
    if action == "hold":
        require(status in ("testing", "staged", "soaking", "publishing", "held"), "No active candidate")
        require(args.reason.strip(), "Supply a hold reason")
        require(status != "publishing" or unpublished(c), "Already public. Use revert")
        checkout(c["commit"])
        reserve(c, receipt)
        hold(c, receipt, " ".join(args.reason.splitlines()))
        return
    if action == "resume":
        require(status == "held", "No held candidate")
    head, tags = sync()
    receipt = baseline(tags)
    if action in ("plan", "test"):
        job = plan(head, tags, receipt)
        if action == "plan" and not eligible(job, receipt):
            return None
        if action == "test":
            with tempfile.TemporaryDirectory() as tmp:
                build(job, receipt, Path(tmp), persist=False)
        return job

    if status in ("testing", "staged", "soaking", "publishing") and action == "watch":
        require(all(version(tag) <= version(c["tag"]) for tag in tags if VERSION.fullmatch(tag)),
                "A newer release tag exists")
    if status == "publishing":
        checkout(c["commit"])
        if action == "revert" and c["source"] != "revert" and unpublished(c):
            hold(c, receipt, "Stopped by revert before it was public")
            return
        was_revert = c["source"] == "revert"
        publish(c)
        if action != "revert" or was_revert:
            return
        receipt = read(STATE / "published.json")
    if status == "testing" and action != "revert":
        checkout(c["commit"])
        c["now"] |= args.now
        start(c, receipt)
        return
    if action == "revert":
        good = receipt.get("previous", {})
        require(good.get("commit"), "No previous good release")
        require("--check" in git("show", good["commit"] + ":shell/herdr_update.py"),
                "The previous release cannot update itself. Publish a fix instead")
        job = plan(good["commit"], tags, receipt, "revert")
    elif action == "resume":
        job = plan(c["commit"], tags, receipt, c["source"])
    else:
        if action == "watch" and status in ("held", "staged", "soaking"):
            checkout(c["commit"])
            marker = read(STATE / "phase.json")
            if status == "held":
                if marker != dict(tag=c["tag"], phase="held"):
                    hold(c, receipt, c["reason"])
                    return
            elif monitor(c, receipt):
                return
            elif marker != dict(tag=c["tag"], phase="queued"):
                queue(c, receipt)
                return
        job = plan(head, tags, receipt)
        if not eligible(job, receipt):
            return
        if status in ("held", "staged") and c["payload"] == job["payload"]:
            if action == "watch":
                return
            require(status != "held", "Resume the held candidate first")
        if args.now and status in ("staged", "soaking") and c["payload"] == job["payload"]:
            c.update(now=True, status="publishing")  # it has passed every check already
            save("candidate", c)
            publish(c)
            return
        job["now"] = args.now
    start(job, receipt)


def run(args):
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            result = dispatch(args)
        except (ValueError, OSError, subprocess.SubprocessError, KeyError, tarfile.TarError) as exc:
            if args.command == "watch":
                report(str(exc), time.time())
            raise
        if args.command == "watch":
            (STATE / "failure.json").unlink(missing_ok=True)
        if args.command not in ("plan", "test", "status"):
            result = read(STATE / "candidate.json")
        print(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.set_defaults(now=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("plan", "test", "watch", "status", "resume", "revert"):
        commands.add_parser(command)
    commands.add_parser("hold").add_argument("reason")
    commands.add_parser("publish").add_argument("--now", action="store_true", required=True)
    try:
        run(parser.parse_args())
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, tarfile.TarError) as exc:
        sys.exit(f"Release stopped. {exc}")
