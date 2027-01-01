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

A merge to `main` approves a release. Each push to `main` starts the [Release workflow](../.github/workflows/release.yml). GitHub runs one release at a time. A new push lets the active run finish.

1. **checks** runs the same CI workflow as a pull request. It scans for secrets and runs the Python, Bun and Claude plugin tests.
2. **build** compares the packaged files with the highest stable tag in the commit's history. If they match, the workflow skips publication and confirmation. Otherwise it checks the signer and source files, builds the archive and writes the checksums, manifest and notes. It installs, verifies and removes the archive in a temporary home.
3. **publish** downloads the build artifact. It checks the archive hash and the manifest against the build and commit. It signs the manifest, verifies the signature and attests the archive. It uploads the archive, `SHA256SUMS`, `release.json` and `release.json.sig` to a draft. It compares all four hashes with GitHub before it makes the release public and marks it Latest.
4. **confirm** downloads the previous release without a login. It installs that release in a temporary home and runs its own updater against Latest. It checks the new version and verifies the installed files.

### Version Rules

The largest change since the last reachable `vX.Y.Z` tag wins. A breaking header such as `feat!:` or a `BREAKING CHANGE:` footer raises the major version. A `feat:` or `feat(scope):` header raises the minor version. Other changes raise the patch version. The new version must exceed every stable tag, even on other branches. Commit subjects become release notes.

### Undo a release

Use **Revert** on the original pull request. Review the new pull request and merge it to `main`. GitHub publishes the restored files under a higher version. Installed copies can then update normally. Leave public releases and tags in place.

### When a job fails

Open **Actions → Release** and read the first failed step. Rerun a failed job after a temporary outage. If a newer release is already public, the old run stops before signing. That is safe to ignore, because the newer release includes the change. For a code error, merge a fix through a pull request.

- **checks** — Reproduce the failed check with the [contributor commands](../CONTRIBUTING.md#checks).
- **build** — Fetch full history and tags. Run `python3 -I tools/release.py build --output "$(mktemp -d)"` at the failed commit. Investigate any unexpected file or signer change.
- **publish** — Check the environment rules, key and asset hashes. Investigate any mismatch before retrying. A retry replaces a leftover draft for the same tag. If the release is already public, check it with `confirm` and leave its assets alone.
- **confirm** — The release is already public. Downloads can take up to two minutes to propagate. Run `python3 -I tools/release.py confirm vX.Y.Z` with the actual tag and full history. If the upgrade is broken, revert the pull request or merge a fix.

### Signing key

Restrict the GitHub environment `release` to the `main` branch. Store the private SSH key only in its environment secret `RELEASE_KEY`. **Keep an offline backup of the key.** Only the signing step in `publish` receives it. That job never checks out the repository or runs code from the artifact.

To restore a missing secret, replace it with the same key from the offline backup. Its public key must match both the workflow and `SIGNERS` in the update engine.

To rotate to a new key, first prepare a reviewed migration. The build normally rejects any change to `SIGNERS`. Allow only the specific transition to both public keys and test it with the previous updater. Sign that transition release with the old key. Restore the strict check and allow users time to update. Then switch the workflow verifier and `RELEASE_KEY` together and keep an offline copy of the new key. Users who missed the transition need the old signed transition release or a trusted manual reinstall. If you lose the old key and its backup, you cannot sign a transition for existing users.
