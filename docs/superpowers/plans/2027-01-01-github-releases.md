# Releases From GitHub

**Goal:** A merge to `main` is tested, signed and published by GitHub Actions. No workstation and no soak take part.

**Spec:** the Releases and Herdr Chibi sections of the agent-ops [product direction](https://github.com/AlaskanTuna/agent-ops/blob/main/docs/superpowers/specs/2027-01-01-product-direction-design.md).

## Rules

- The signing key exists only in the GitHub environment `release`, which only `main` can use. Secret name: `RELEASE_KEY`.
- The job that holds the key never checks out the repository and never runs a file from the build.
- Installed users need no change: same asset names, same `release.json` fields, same signature namespace `herdr-chibi-release`, same signer.
- Every action is pinned by commit hash. Jobs get the fewest permissions that work.

## Files

- `.github/workflows/ci.yml`: add `workflow_call`, remove the push trigger, cancel older runs for pull requests only.
- `.github/workflows/release.yml`: new, on push to `main`, one run at a time, never cancelled halfway.
- `tools/release.py`: keep only `build` and `confirm`. Delete the clone, soak, hold, resume, revert, watch, signing, upload and staging code.
- Delete `tools/soak.py`, `tools/systemd/`, `tests/test_soak.py`, `tests/test_publisher.py`, `tests/test_rehearsal.py`. Move any test of kept code to `tests/test_release.py`.
- Docs: `docs/releases.md`, `AGENTS.md`, `docs/architecture.md`, `CHANGELOG.md` if it lists such changes.

## `tools/release.py`

- `build --output DIR`: runs in the checked out repository. The last release is the highest `vX.Y.Z` tag reachable from HEAD. If the packaged files equal those at that tag, print `tag=` and stop. Else choose the next version with `bump`, above every existing tag, check `safe_sources`, write the archive, `SHA256SUMS`, `release.json` and `notes.md` to DIR, run `smoke`, and print `tag=vX.Y.Z` and `sha256=<archive hash>`, one per line, in the format of `$GITHUB_OUTPUT`. Fail if `SIGNERS` in `shell/herdr_update.py` differs from the one at the last tag.
- `confirm TAG`: in a temporary home, install the release before TAG from its public download, then update it with that release's own update engine, and check that the installed version is TAG and `chibi.py verify` passes. Retry the download for up to two minutes.
- Two builds of one commit give the same archive hash.

## `release.yml` jobs

1. `checks`: calls `ci.yml`.
2. `build`: `contents: read`. Full history and tags. Runs `build`, uploads DIR as an artifact, and outputs `tag` and `sha256`.
3. `publish`: only when `tag` is set. `environment: release`, `contents: write`, `id-token: write`, `attestations: write`. Downloads the artifact. Checks that the archive hash equals the output of `build`, and that `release.json` names this tag, this commit, this asset, its size and its hash. Writes the key to a file with mode 600, signs `release.json`, checks the signature against the signer written in the workflow, and deletes the key file even on failure. Attests the archive. Deletes a leftover draft of the same tag, never a public release. Creates a draft with `--target "$GITHUB_SHA"`, uploads four files, compares the remote digests, then makes it public and Latest.
4. `confirm`: no secret, `contents: read`. Runs `confirm TAG`.

## Done when

- Tests cover: no release when packaged files are unchanged, version choice, a changed signer refused, equal hashes for two builds, and `confirm` against a local stand-in for the download.
- A test reads `release.yml` and fails if an action is not pinned by hash, if `publish` checks out code, or if another job can use the secret.
- `python3 -m pytest -q`, `bun test tests/ mods/` and `actionlint`, if installed, pass.
