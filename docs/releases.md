# Releases and Agent Operations

## Agent Commands

Run the Python entry point from a trusted clone. The Bash shortcut `herdr-chibi` calls the installed copy in new interactive shells. Noninteractive agents can use `python3 -I ~/.local/share/herdr-chibi/shell/chibi.py` instead. Every command accepts `--json`. Exit zero means the command succeeded, including when a check finds an update. Operational failures return a nonzero status and an error message.

| Command | Result |
| --- | --- |
| `python3 -I shell/chibi.py check --json` | Fetch and verify the latest signed release. Return `current`, `available` or `incompatible`, with `installed` and `latest`. A missing install has a null version. A clone install reports `source`. |
| `python3 -I shell/chibi.py install --json` | Install the latest release into an unconfigured home. Accepts `--app-home`, `--fonts` and `--herdr-opens-app`. Turns automatic updates on unless you add `--no-auto-update`. |
| `python3 -I shell/chibi.py update --json` | Update now and reuse the recorded app folder and preferences. Return `current` or `installed`. Never lowers a version. |
| `python3 -I shell/chibi.py rollback --json` | Return to the previous version offline and skip the current one. |
| `python3 -I shell/chibi.py auto status --json` | Return `on` as true or false. `auto on` and `auto off` change it. |
| `python3 -I shell/chibi.py verify --json` | Offline check of managed file checksums. Return `verified` with the file count. |

Checks and downloads use public release files over HTTPS without credentials. The client checks the manifest's signature first, then the archive's size and SHA-256. It rejects links, duplicates, traversal and inconsistent versions. Missing data, network failures and changed files stop the update. See [Setup](setup.md#update-or-remove) for recovery and removal.

### Check a Signature

`release.json` names the version, commit, archive, size and SHA-256. `release.json.sig` is its SSH signature. The public key is the `SIGNERS` line in [the update engine](../shell/herdr_update.py).

```sh
sed -n 's/^SIGNERS = "\(.*\)"$/\1/p' shell/herdr_update.py > signers
ssh-keygen -Y verify -f signers -I herdr-chibi -n herdr-chibi-release -s release.json.sig < release.json
sha256sum herdr-chibi-v*.tar.gz   # compare with "sha256" in release.json
```

## Release Flow

This section applies only to the maintainer. User installations never enable a publisher or require write access.

```mermaid
flowchart LR
  merge[Merge to main] --> test[Test and build once]
  test --> install[Install on the workstation when Herdr closes]
  install --> soak{Four clean hours on screen?}
  soak -->|problem| hold[Hold and return to the last release]
  soak -->|yes| sign[Sign and publish the same archive]
  sign --> users[Users update within about an hour, when Herdr is closed]
```

1. **Merge.** A pull request with passing CI is the only routine manual step. The publisher keeps its own clone and checks GitHub every five minutes. Merges that leave the packaged files unchanged make no release.
2. **Test and Build.** It scans for secrets, runs pytest, Bun and the Claude plugin tests, and exercises a disposable installation and removal. It packages once. A test file that fails runs once more alone. The tests and the trial installation run in a sandbox without network, logins or the signing key.
3. **Install.** The archive waits on the workstation until Herdr closes. A new terminal says so.
4. **Soak.** Four hours count only while Chibi is on screen and the collector answers. A closed or minimised window pauses the clock.
5. **Publish.** It signs the manifest, checks that the previous release accepts the signature, pushes the tag, uploads a draft, compares every digest with GitHub and makes the release public. The published archive is the one that soaked.

A hold reinstalls the last public release when Herdr closes. These hold a build: a collector error the last release did not have, no first answer within 30 minutes on screen, a changed managed file, a failed installation, or your own `hold`. No check can see that something merely looks wrong, so look at the app during the soak.

Merges during a soak wait for the next release. A new merge replaces a held or not yet installed build.

### Version Rules

The largest change since the last release wins. A breaking header such as `feat!:` or a `BREAKING CHANGE:` footer bumps the major version. A `feat:` or `feat(scope):` header bumps the minor version. Everything else bumps the patch version. Commit subjects become release notes. A held version number is never used again, so numbers can have gaps. Published tags cannot be moved.

### Commands for the Maintainer

```sh
cd ~/.local/share/herdr-chibi-publisher
venv/bin/python3 -I tools/release.py status
```

| Command | Result |
| --- | --- |
| `status` | The current build, its state and the reason for a hold |
| `plan` | The next version and commit, without building |
| `test` | Every release check, without publishing |
| `publish --now` | Run every check, skip the soak and publish. For urgent or already proven fixes |
| `hold "reason"` | Stop the current build and return to the last release |
| `resume` | Clear a false alarm. The build gets a new version, new checks and a new soak |
| `revert` | Mark the previous release as Latest, then publish its files under a new version without a soak |

After `revert`, machines on the bad version move to the new one by themselves. The bad code stays unreleased until `main` changes. `revert` refuses a release from before v1.1.0, because machines could not update from it by themselves.

### Set Up a Publisher

Use one workstation. It needs Python 3.12 or later with pytest in `~/.local/share/herdr-chibi-publisher/venv`, Bun, Claude Code, Gitleaks, Git, Bubblewrap (`bwrap`), `ssh-keygen` and a signed-in GitHub CLI.

1. Put the signing key at `~/.config/herdr-chibi/release-key` with mode 600. Its public half must match `SIGNERS`. Keep one offline copy. Without it, no installed copy accepts another release, and every user has to reinstall by hand.
2. Copy `tools/release.py` and `tools/soak.py` to `~/.local/share/herdr-chibi-publisher/tools/`. After each release they update themselves from the published commit. A merge that has not soaked never changes them.
3. Copy the [user units](../tools/systemd) to `~/.config/systemd/user/`, reload and enable `herdr-chibi-publish.timer`. Changed unit files need a new copy.

To replace the key, change `SIGNERS` to list both public keys in one release, then sign the next one with the new key.

### Timer and Recovery

```sh
systemctl --user status herdr-chibi-publish.timer
journalctl --user -u herdr-chibi-publish.service -n 30 --no-pager
systemctl --user start herdr-chibi-publish.service
```

Pause with `systemctl --user disable --now herdr-chibi-publish.timer` and resume with `enable --now`. While the workstation is off, releases wait.

Every step is saved before it starts, so a killed run continues at the next check. A failure that needs a person appears in new terminals. State and receipts are in `~/.local/state/herdr-chibi-publisher/`. If the publisher reports `main was rewritten`, inspect the history before anything else.
