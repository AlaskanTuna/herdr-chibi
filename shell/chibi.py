#!/usr/bin/env python3
"""Check and install stable Herdr Chibi releases. No GitHub login required."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shlex
import sys

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("herdr_update", Path(__file__).with_name("herdr_update.py"))
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)


def run(args):
    if args.command == "auto":
        code, message = 0, ""
        if args.action == "on":
            code, message = engine.enable()
        elif args.action == "off":
            code, message = engine.disable()
        return dict(engine.auto_state(), state="error" if code else "auto", message=message)
    if args.command == "rollback":
        return engine.rollback()
    with engine.locked():
        current = engine.installed()
        if args.command == "verify":
            return {"state": "verified", "installed": current, "verified": engine.verify(engine.manifest())}
        if args.command == "check":
            return engine.discover(False, check_only=True)
        if args.command == "install" and current:
            raise ValueError("Chibi is already installed. Use update.")
        if args.command == "update" and not current:
            raise ValueError("No Chibi installation. Use install first.")
        flags = None
        if args.command == "install":
            options = []
            app = args.app_home or os.environ.get("HERDR_APP_HOME")
            if app:
                options.extend(["--app-home", str(Path(app).expanduser().resolve())])
            if args.herdr_opens_app:
                options.append("--herdr-opens-app")
            if args.fonts:
                options.extend(["--fonts", args.fonts])
            flags = shlex.join(options)
            if args.no_auto_update:
                engine.save("auto.json", {"on": False})
        result = engine.discover(False, args=flags)
        if result["state"] != "ready":
            return result
        messages = []
        code, message = engine.apply(False, messages)
        if code:
            raise ValueError(message)
        return {"state": "installed", "installed": engine.installed(),
                "verified": engine.verify(engine.manifest()), "messages": messages}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "verify", "install", "update", "rollback", "auto"))
    parser.add_argument("action", nargs="?", choices=("on", "off", "status"))
    parser.add_argument("--json", action="store_true", help="write one JSON result, including errors")
    parser.add_argument("--app-home", help="existing Herdr app directory for first install")
    parser.add_argument("--fonts", help="font folder for first install")
    parser.add_argument("--herdr-opens-app", action="store_true", help="enable Bash launcher at install")
    parser.add_argument("--no-auto-update", action="store_true", help="leave automatic updates off at install")
    args = parser.parse_args()
    try:
        if args.command != "install" and (args.app_home or args.fonts or args.herdr_opens_app or args.no_auto_update):
            raise ValueError("Install flags apply only to a first installation")
        if args.command != "auto" and args.action:
            raise ValueError("Only auto takes an action")
        result = run(args)
    except engine.ERRORS as exc:
        result = {"state": "error", "message": str(exc)}
    if args.json:
        print(json.dumps(result))
    else:
        print(" · ".join(f"{k} {v}" for k, v in result.items() if k != "messages"))
        for message in result.get("messages", []):
            print(message)
    return int(result["state"] == "error")


if __name__ == "__main__":
    sys.exit(main())
