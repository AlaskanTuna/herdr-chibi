"""Decisions for a single installed candidate. All times are seconds."""


def advance(candidate: dict, seen: dict, now: float) -> dict:
    c = dict(candidate, checked=now)
    if seen["installed"] != c["tag"]:
        return c
    if c["installed_at"] is None:
        c["installed_at"] = now
        return c

    last = candidate["checked"]
    elapsed = min(600, max(0, now - last))
    answered = seen["answered_at"]
    if answered is not None and answered <= now:  # health records name the version, so any answer is from this build
        c["silent"] = 0
        if last < answered and seen["app_open"] is True:
            c["soaked"] += elapsed
    elif seen["app_open"] is True and not c["soaked"]:
        c["silent"] += elapsed
    return c


def decide(candidate: dict, seen: dict) -> tuple[str, str]:
    if seen["edited"]:
        return "hold", "Managed file verification failed"
    if seen["installed"] != candidate["tag"]:
        return "wait", "Waiting for installation"
    new = seen["errors"].difference(candidate["baseline"])
    if new:
        return "hold", "New collector errors: " + ", ".join(sorted(new))
    if candidate["silent"] >= 1800:
        return "hold", "No collector answer after 30 minutes"
    if candidate["soaked"] >= 14400:
        return "publish", ""
    return "wait", "Soaking"
