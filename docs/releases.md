# Releases and Agent Operations

## Agent Commands

Run the Python entry point from a trusted clone. The Bash shortcut `herdr-chibi` calls the installed copy in new interactive shells. Noninteractive agents can use `python3 -I ~/.local/share/herdr-chibi/shell/chibi.py` instead. All four commands accept `--json`. Exit zero means the command succeeded, including when a check finds an update. Operational failures return a nonzero status and an error message.

| Command | Result |
| --- | --- |
| `python3 -I shell/chibi.py check --json` | Fetch latest stable metadata. Return `current` or `available`, with `installed` and `latest`. A missing install has a null version. A clone install reports `source`. |
| `python3 -I shell/chibi.py install --json` | Install the stable runtime into an unconfigured home. Accepts `--app-home`, `--fonts` and `--herdr-opens-app`. |
| `python3 -I shell/chibi.py update --json` | Reuse the recorded app folder and preferences. Return `current` or `installed`. Never downgrade a numbered release. |
| `python3 -I shell/chibi.py verify --json` | Offline check of managed file checksums. Return `verified` with the file count. |

Checks and downloads use the public GitHub API and release assets over HTTPS without credentials. The client compares the archive with GitHub's SHA-256 asset digest, limits its size and rejects links, duplicates, traversal and inconsistent versions. This trusts GitHub and the publisher. Missing data, API limits, network failures and changed files stop the update. Wait for any existing staged installation first. See [Setup](setup.md#update-or-remove) for recovery and removal.

## Publisher Workflow

This section applies only to the maintainer. User installations never enable a publisher or require write access.

1. **Prepare a Change.** Work in the public checkout. Use a branch for unfinished work. Check the diff and run targeted tests. Ensure every commit and screenshot is safe to publish. Do not merge private history or commit local state.
2. **Commit to Main.** On the configured publishing workstation, a clean local `main` is the release signal. Its user timer runs after startup and about every five minutes. It publishes the latest clean commit, grouping changes made before a check. Bring reviewed remote work into this checkout with a fast-forward. The timer never pulls or executes remote changes on its own.
3. **Validate the Snapshot.** The publisher archives the exact commit, checks paths, runs Gitleaks on history and files, runs pytest, Bun and Claude plugin tests, and exercises a disposable installation, verification and removal. Test the real desktop separately for visual changes.
4. **Publish the Release.** The publisher checks the branch and destination again and pushes the branch and lightweight tag atomically. It creates a draft, uploads the small runtime and `SHA256SUMS`, compares both digests with GitHub and makes the release public. GitHub also provides source archives. The source archives lack the generated `shell/VERSION` marker.
5. **Stage Locally.** With `--stage`, the publisher passes the same runtime to an existing maintainer staging profile. Its separate desktop timer waits for the app to close. If another release arrives first, the publisher can supersede its own intact pending bundle. It stops on an unknown queue or changed payload. Users on other machines choose when to run `herdr-chibi update`.

### Version Rules

The first stable release is `v1.0.0`. The largest change since the previous tag wins. A breaking header such as `feat!:` or a `BREAKING CHANGE:` footer bumps the major version. A `feat:` or `feat(scope):` header bumps the minor version. Fixes, docs and other changes bump the patch version. Commit subjects become release notes. Never retarget a published tag.

### Commands for the Maintainer

Run from the public repository root with a clean `main` and complete local tags. The publisher checks for the canonical HTTPS origin. It uses the existing GitHub CLI account. Use Python 3.12 or later with pytest, Bun, Claude Code, Gitleaks, Git and a GitHub CLI that exposes release asset digests.

```sh
python3 -I tools/release.py plan
python3 -I tools/release.py test
python3 -I tools/release.py publish
```

`plan` prints the proposed tag and commit. `test` runs the release gates without publishing. `publish` runs those gates and writes to GitHub. Append `--stage` only on a machine with an existing staging profile. `watch` skips the last successful commit and shares a lock with manual publication. Publication uses no GitHub Actions runners.

### Timer and Recovery

[User units](../tools/systemd) show the maintainer setup. Review the checkout, virtual environment, CLI paths and staging profile before installing these on a replacement workstation. Use one publisher. Keep the unit copies outside the checkout. Changing tracked unit files does not change an installed service until you copy them and reload the user manager.

```sh
systemctl --user status herdr-chibi-publish.timer
journalctl --user -u herdr-chibi-publish.service -n 30 --no-pager
systemctl --user start herdr-chibi-publish.service
```

Pause the timer with `systemctl --user disable --now herdr-chibi-publish.timer`. This leaves an in-progress run alone. Resume with `systemctl --user enable --now herdr-chibi-publish.timer`. While the host is off, publication waits for its next user session.

A failure leaves the last successful receipt in `~/.local/state/herdr-chibi-publisher/published.json`. The timer retries. For a partial push or upload, keep the same commit checked out and rerun the service. A matching tag and assets are reused. Conflicts require review. A staging failure can occur after a public release. Check the release page and the staging log before retrying. Correct a published defect with a new commit.
