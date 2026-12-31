# Automatic release and updates

Status: approved. The first release with these changes skips the soak, by the maintainer's decision.

A merge to `main` reaches every user without a second approval. The maintainer's workstation runs each build first. It publishes the build only after four clean hours of real use. Each user's machine then installs it while Herdr is closed.

1.  [Goals](#goals)
1.  [Approaches](#approaches)
1.  [Release path](#release-path)
1.  [Soak rules](#soak-rules)
1.  [Signing](#signing)
1.  [Updates on a user's machine](#updates-on-a-users-machine)
1.  [Stopping a bad release](#stopping-a-bad-release)
1.  [Repository protection and CI](#repository-protection-and-ci)
1.  [Moving existing machines](#moving-existing-machines)
1.  [Testing](#testing)
1.  [Decisions](#decisions)
1.  [Limits](#limits)

## Goals

- Merging a pull request is the only routine manual step.
- A normal fix can go public the same day. An urgent fix can skip the soak.
- Users get the exact archive that soaked. Nothing is rebuilt afterwards.
- An update never closes Herdr, never overwrites a file the user edited, and never lowers a version.
- Automatic updates are easy to see and easy to turn off.
- No new service to run, and no data about users is collected.

## Approaches

| Approach | Trade-off |
| --- | --- |
| **Soak privately on the workstation, then publish (chosen)** | Only the maintainer sees a bad build. Releases wait while the workstation is off |
| Publish a prerelease first and let volunteers opt in | More machines test each build. It needs a second channel, and there are no volunteers yet |
| Publish from GitHub Actions | Works while the workstation is off. CI cannot see the app on screen, and the signing key would live on GitHub |

## Release path

The publisher keeps its own clone and fetches `main` from GitHub every five minutes. Local commits in a working copy no longer publish anything.

1.  **Pick.** Take the newest commit on GitHub `main` whose packaged files differ from the last public release. Merges that change only docs or tests make no release.
1.  **Test.** Run Gitleaks, pytest, Bun, the Claude plugin tests, and the disposable install and removal check. Add `herdr-app check` for each mod if the first build task shows that it runs unattended without opening a window. A test file that fails runs once more alone. A second failure holds the release. The service has a memory limit, so a runaway test cannot slow the workstation.
1.  **Build.** Package once and record the size and SHA-256. The version comes from the commit headers, as today. A held version number is never used again.
1.  **Install.** Stage the archive on the workstation. It installs within about a minute of Herdr closing. Until then new terminals show a one-line notice.
1.  **Soak.** Follow the rules below.
1.  **Publish.** Sign the manifest, create a draft with all assets, compare every digest with GitHub, then make it public. Each step can be repeated after a crash.

Merges during a soak wait for the next release. A newer commit replaces a held or not yet installed build at once.

`release.py publish --now` runs every test and publishes without the soak. It is for urgent fixes and always needs a person.

### Expected timing

| Step | Time |
| --- | --- |
| Merge to staged | Under 10 minutes. The v1.0.1 tests and upload took about four |
| Staged to installed | When the maintainer next closes Herdr. v1.0.1 waited 53 hours, which the notice should shorten |
| Soak | Four hours with Chibi on screen |
| Public to installed for a user | Up to an hour to find it, then when they next close Herdr |

## Soak rules

The sidebar asks the collector for workers every five seconds while the window is visible. The collector records each answer, so the publisher can tell that Chibi is on screen and working.

The soak clock adds the time between two publisher checks when the candidate is installed and the collector answered in between. One check adds at most ten minutes. A clock that steps back adds nothing. Nights, a closed app and a minimised window do not count.

The collector writes small health records under `~/.local/state/herdr-chibi/health/`: the installed version, each command's last answer time, and a count per error type. They hold command names and error types only. They never hold paths, prompts or readings, and they never leave the machine. This is needed because the collector hides its own crashes today: it prints an empty result and exits successfully.

| Signal during the soak | Result |
| --- | --- |
| Collector error of a type the previous version did not record | Hold |
| Herdr open for 30 minutes after the install and the collector has never answered | Hold. Later silence only pauses the clock, because a minimised window makes no calls |
| Install, file check or self-test fails | Hold |
| A managed file differs from the archive | Hold, and leave the edited file alone |
| `release.py hold "reason"` | Hold. This is the only guard against something that merely looks wrong |
| Four clean hours | Publish |

A hold stages the last public build, which returns when Herdr closes. The reason appears in new terminals and in `release.py status`. A new commit clears the hold. `release.py resume` clears a false alarm and restarts the four hours.

The first release has no earlier health record to compare with. Any collector error during its soak holds it.

## Signing

Today an update trusts whatever GitHub serves. With unattended installs, a stolen GitHub login could reach every user. The workstation therefore signs each release with a key that GitHub never sees.

- The key is new and used for nothing else, so a leak elsewhere does not expose it. It lives at `~/.config/herdr-chibi/release-key` with mode 600.
- Each release gains two assets: `release.json` and `release.json.sig`. The manifest names the product, version, commit, archive name, size and SHA-256.
- The public key ships inside the runtime. Machines check the signature with `ssh-keygen -Y verify`, namespace `herdr-chibi-release`, before they download the archive.
- A machine without a suitable `ssh-keygen` does not update by itself and says why.
- A replacement key is shipped in a release signed by the old one. If the key is lost, every user must reinstall once by hand, so the maintainer keeps one offline copy.

## Updates on a user's machine

One module handles every install: automatic, `herdr-chibi update`, and the maintainer's staging. Two paths exist today, and they disagree about whether the app is open.

- **Find.** An hourly user timer with a random delay reads `release.json` from the latest GitHub release. It sends no identifier. It uses the plain download address, not the rate-limited API.
- **Stage.** Verify the signature, then the size and SHA-256. Refuse a lower or equal version, a version the user rolled back from, and a Herdr older than the release's stated minimum.
- **Install.** A second timer checks once a minute, only while an update is waiting. It installs when Herdr is closed on both Linux and Windows. If it cannot tell, it waits.
- **Check.** Verify every file, then run the collector's self-test on synthetic data. After three failed tries, reinstall the previous archive, skip that version and say so.
- **Tell.** New Bash terminals print one line, once per event: update waiting, updated, or failed. Nothing changes in the Herdr window.

Commands:

| Command | Result |
| --- | --- |
| `herdr-chibi auto off` / `on` / `status` | Turn automatic updates off or on, or show the state. The choice survives later updates |
| `herdr-chibi update` | Update now, with the same checks |
| `herdr-chibi rollback` | Return to the previous version and skip the current one |

Automatic updates are on by default. The installer prints what it turned on and how to turn it off. `install.py --no-auto-update` never turns it on. `--uninstall` removes both timers. An install into another `--home` never touches the user's timers.

Without a systemd user session the installer says that updates are manual. It does not add a background process of its own.

**Known trap:** the current helper looks for the Windows app only when a workstation-only settings file exists. On another person's WSL machine it would decide that Herdr is closed. The shared module must read the app path from the install manifest.

## Stopping a bad release

`release.py revert` does two things:

1.  It marks the last good release as Latest again. Machines that have not updated stop seeing the bad one.
1.  It publishes the last good files under a new, higher version, signed and without a soak. Machines on the bad version move to it by themselves.

The bad code stays unreleased until `main` changes again.

## Repository protection and CI

- A GitHub Actions workflow runs the secret scan, pytest, Bun and the Claude plugin tests on every pull request. It is free for public repositories and needs no login or secret.
- `main` requires a pull request, zero approvals and passing CI. Nobody bypasses it. Force pushes and deletion are blocked.
- Tags named `v*` cannot be moved or deleted.

A merge to `main` is now the release approval. Anyone who can merge can reach every user after the soak.

## Moving existing machines

| Machine | Step |
| --- | --- |
| Workstation | Create the key, install the new publisher timer and retire the old one |
| The maintainer's other machines | One last manual update each. Then they are ordinary users, and the relay that copied releases is removed |
| Other users on v1.0.x | One last `herdr-chibi update`. It turns automatic updates on and prints the notice |

Archive names stay the same, because v1.0.x looks for them. The README, setup guide, `AGENTS.md` and changelog state the new default before the first release that has it. `AGENTS.md` currently tells agents not to enable background services without a request, so that rule needs an exception for this timer.

## Testing

- Unit tests for each soak signal, the clock, version choice, signature failures and every refusal.
- A rehearsal builds three signed releases against a local stand-in for GitHub. It covers an update, a failed update that returns to the old version, and a revert.
- Crash tests kill the publisher and the installer between steps, then run them again.
- Windows detection is tested with a fake `tasklist.exe`: open, closed and unknown.
- Workers try to break the finished branch in an offline container. They cannot see the real app, so the maintainer's soak is the first test on a real screen.
- Before the first automatic release: one drill each for a hold, a revert and a rollback.

## Decisions

Made by the maintainer:

- Automatic updates are on by default.
- The soak is four hours of use, not a full day.
- Pull requests merge without review once CI is green.

Proposed here:

- A release starts from a merge on GitHub, not from a local commit.
- Docs and test changes make no release.
- A separate signing key for Chibi.
- Existing users are switched to automatic updates by their last manual update.
- Notices appear in the terminal, so the Herdr interface needs no new design.

Left to the builder: file layout, record formats, timer jitter, the memory limit and how the clone is stored.

## Limits

- No check can see a visual mistake. Only the maintainer can, during the soak.
- Problems that take longer than four hours to appear will reach users. The fix goes out the same way.
- Users who never close Herdr never update.
- The minimum Herdr version is set by hand in the pull request that needs it.
- Anyone who controls the workstation can publish a signed release.
