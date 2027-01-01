<a id="top"></a>
<p align="center">
  <a href="#get-started"><img src="docs/images/banner.png" width="100%" alt="Herdr Chibi — Your Agents by the Lake. Five pixel characters stand together at sunset."></a>
</p>

<h1 align="center">Herdr Chibi</h1>
<p align="center">
  <strong>See Which Coding Agent Needs You Without Opening Every Tab</strong><br>
  A pixel-art layout for Herdr desktop with ten characters, five lakeside scenes and six desktop mods.
</p>
<p align="center">
  <a href="#get-started"><strong>Get Started →</strong></a> ·
  <a href="#meet-the-chibi-cast">Meet the Cast</a> ·
  <a href="#a-day-in-herdr">See It in Action</a> ·
  <a href="#update-chibi">Update</a> ·
  <a href="https://github.com/AlaskanTuna/herdr-chibi/releases/latest">Latest Release</a>
</p>

![Claude runs upload tests in the left pane while Codex waits for a decision about retries in the right pane. Four characters stand by the lake.](docs/images/split.png)

**One Tab, Two Agents, One Decision.** Claude is testing a fix. Codex has a question about the migration. The red exclamation mark tells you where to look first. Select the agent in the sidebar to jump to its pane.

*Captured in Herdr desktop on Linux. All projects, conversations, usage readings and costs in the screenshots are demo data.*

<details>
<summary><strong>Explore the Guide</strong></summary>

- [Meet the Chibi Cast](#meet-the-chibi-cast) · [Read the Poses](#read-the-poses)
- [Get Started](#get-started) · [Ask Your Agent](#ask-your-agent)
- [A Day in Herdr](#a-day-in-herdr) · [Choose Your Scene](#choose-your-scene)
- [Make It Yours](#make-it-yours) · [Update Chibi](#update-chibi) · [Remove Chibi](#remove-chibi)
- [How It Works](#how-it-works) · [Help and Contributions](#help-and-contributions) · [Credits and License](#credits-and-license)

</details>

## Meet the Chibi Cast

![The ten characters. Claude, GPT, Gemini, OpenCode and Muse on the first row. DeepSeek, GLM, Kimi, MiniMax and Qwen on the second.](docs/images/cast.png)

**Ten Characters, Five Spots by the Lake.** The sidebar gives priority to anyone waiting for you. Multiple sessions of the same character share one sprite. Its pose reflects the most urgent session. Individual sessions stay in the agent list.

**Who Shows Up?** Claude Code brings Claude, Codex brings GPT, and Antigravity brings Gemini. The collector can also identify characters from worker model names. A character match alone does not imply support for every usage metric.

### Read the Poses

![Claude writing, raising an alert, celebrating, sleeping and showing a broken heart for an exhausted limit.](docs/images/poses.png)

**A Red Mark Means Your Turn.** A sleeping character is idle. A broken heart means the reported quota is empty. If an agent needs input and its quota runs out, the request for input takes priority.

<details>
<summary><strong>Browse All 50 Sprites</strong></summary>

| Character | Working | Needs You | Done | Asleep | Out of Quota |
| --- | --- | --- | --- | --- | --- |
| Claude | <img width="84" src="mods/chibi-sidebar/art/claude-working-144.png" alt="Claude working"> | <img width="84" src="mods/chibi-sidebar/art/claude-needs-144.png" alt="Claude needs input"> | <img width="84" src="mods/chibi-sidebar/art/claude-done-144.png" alt="Claude finished"> | <img width="84" src="mods/chibi-sidebar/art/claude-sleep-144.png" alt="Claude asleep"> | <img width="84" src="mods/chibi-sidebar/art/claude-empty-144.png" alt="Claude out of quota"> |
| GPT | <img width="84" src="mods/chibi-sidebar/art/gpt-working-144.png" alt="GPT working"> | <img width="84" src="mods/chibi-sidebar/art/gpt-needs-144.png" alt="GPT needs input"> | <img width="84" src="mods/chibi-sidebar/art/gpt-done-144.png" alt="GPT finished"> | <img width="84" src="mods/chibi-sidebar/art/gpt-sleep-144.png" alt="GPT asleep"> | <img width="84" src="mods/chibi-sidebar/art/gpt-empty-144.png" alt="GPT out of quota"> |
| Gemini | <img width="84" src="mods/chibi-sidebar/art/gemini-working-144.png" alt="Gemini working"> | <img width="84" src="mods/chibi-sidebar/art/gemini-needs-144.png" alt="Gemini needs input"> | <img width="84" src="mods/chibi-sidebar/art/gemini-done-144.png" alt="Gemini finished"> | <img width="84" src="mods/chibi-sidebar/art/gemini-sleep-144.png" alt="Gemini asleep"> | <img width="84" src="mods/chibi-sidebar/art/gemini-empty-144.png" alt="Gemini out of quota"> |
| OpenCode | <img width="84" src="mods/chibi-sidebar/art/opencode-working-144.png" alt="OpenCode working"> | <img width="84" src="mods/chibi-sidebar/art/opencode-needs-144.png" alt="OpenCode needs input"> | <img width="84" src="mods/chibi-sidebar/art/opencode-done-144.png" alt="OpenCode finished"> | <img width="84" src="mods/chibi-sidebar/art/opencode-sleep-144.png" alt="OpenCode asleep"> | <img width="84" src="mods/chibi-sidebar/art/opencode-empty-144.png" alt="OpenCode out of quota"> |
| Muse | <img width="84" src="mods/chibi-sidebar/art/muse-working-144.png" alt="Muse working"> | <img width="84" src="mods/chibi-sidebar/art/muse-needs-144.png" alt="Muse needs input"> | <img width="84" src="mods/chibi-sidebar/art/muse-done-144.png" alt="Muse finished"> | <img width="84" src="mods/chibi-sidebar/art/muse-sleep-144.png" alt="Muse asleep"> | <img width="84" src="mods/chibi-sidebar/art/muse-empty-144.png" alt="Muse out of quota"> |
| DeepSeek | <img width="84" src="mods/chibi-sidebar/art/deepseek-working-144.png" alt="DeepSeek working"> | <img width="84" src="mods/chibi-sidebar/art/deepseek-needs-144.png" alt="DeepSeek needs input"> | <img width="84" src="mods/chibi-sidebar/art/deepseek-done-144.png" alt="DeepSeek finished"> | <img width="84" src="mods/chibi-sidebar/art/deepseek-sleep-144.png" alt="DeepSeek asleep"> | <img width="84" src="mods/chibi-sidebar/art/deepseek-empty-144.png" alt="DeepSeek out of quota"> |
| GLM | <img width="84" src="mods/chibi-sidebar/art/glm-working-144.png" alt="GLM working"> | <img width="84" src="mods/chibi-sidebar/art/glm-needs-144.png" alt="GLM needs input"> | <img width="84" src="mods/chibi-sidebar/art/glm-done-144.png" alt="GLM finished"> | <img width="84" src="mods/chibi-sidebar/art/glm-sleep-144.png" alt="GLM asleep"> | <img width="84" src="mods/chibi-sidebar/art/glm-empty-144.png" alt="GLM out of quota"> |
| Kimi | <img width="84" src="mods/chibi-sidebar/art/kimi-working-144.png" alt="Kimi working"> | <img width="84" src="mods/chibi-sidebar/art/kimi-needs-144.png" alt="Kimi needs input"> | <img width="84" src="mods/chibi-sidebar/art/kimi-done-144.png" alt="Kimi finished"> | <img width="84" src="mods/chibi-sidebar/art/kimi-sleep-144.png" alt="Kimi asleep"> | <img width="84" src="mods/chibi-sidebar/art/kimi-empty-144.png" alt="Kimi out of quota"> |
| MiniMax | <img width="84" src="mods/chibi-sidebar/art/minimax-working-144.png" alt="MiniMax working"> | <img width="84" src="mods/chibi-sidebar/art/minimax-needs-144.png" alt="MiniMax needs input"> | <img width="84" src="mods/chibi-sidebar/art/minimax-done-144.png" alt="MiniMax finished"> | <img width="84" src="mods/chibi-sidebar/art/minimax-sleep-144.png" alt="MiniMax asleep"> | <img width="84" src="mods/chibi-sidebar/art/minimax-empty-144.png" alt="MiniMax out of quota"> |
| Qwen | <img width="84" src="mods/chibi-sidebar/art/qwen-working-144.png" alt="Qwen working"> | <img width="84" src="mods/chibi-sidebar/art/qwen-needs-144.png" alt="Qwen needs input"> | <img width="84" src="mods/chibi-sidebar/art/qwen-done-144.png" alt="Qwen finished"> | <img width="84" src="mods/chibi-sidebar/art/qwen-sleep-144.png" alt="Qwen asleep"> | <img width="84" src="mods/chibi-sidebar/art/qwen-empty-144.png" alt="Qwen out of quota"> |

</details>

## Get Started

**Before You Install** — Use [Herdr desktop](https://github.com/herdrdev/herdr-app) with its core, Bash, Git and Python 3.12 or later. Open the desktop app once, finish the welcome screen and close it. The terminal-only client has its own layout.

### Linux Desktop

1. **Install the Latest Stable Release** from a fresh clone.

   ```sh
   git clone https://github.com/AlaskanTuna/herdr-chibi.git
   cd herdr-chibi
   python3 -I shell/chibi.py install
   ```

   This turns on [automatic updates](#update-chibi). `herdr-chibi auto off` turns them off.

2. **Select Chibi** in Herdr with <kbd>Ctrl</kbd> + <kbd>Shift</kbd> + <kbd>L</kbd>.
3. **Check Your Setup** in a new Bash terminal with `herdr-chibi verify`.

**Using Windows With WSL?** Follow the [WSL setup](docs/setup.md#windows-app-with-wsl) so the layout goes to the Windows app. For offline installation, fonts and shell options, see [Setup and Customization](docs/setup.md).

### Ask Your Agent

Give your coding agent this request in a terminal on the machine that runs Herdr.

```text
Set up https://github.com/AlaskanTuna/herdr-chibi using its AGENTS.md.
Check this machine for Herdr desktop, its core and an existing Chibi install.
Identify the correct app folder, including Windows paths under WSL.
Use the stable release. Preserve local edits, credentials and my launcher choice.
Do not close a running session. Verify the files. Tell me how to select Chibi
and how to turn automatic updates off.
```

[Agent Instructions](AGENTS.md) · [Machine-Readable Commands](docs/releases.md#agent-commands) · [What Changes on Disk](docs/setup.md#what-changes)

## A Day in Herdr

### Start With the Whole Team

![The sunrise workspace with five characters, three projects, agent statuses, quota hearts and a Rest panel showing the day's focus periods.](docs/images/rest.png)

**Find the Blocker.** Five characters share the morning shift. Codex needs input on a migration while two other agents keep working. The Rest panel shows the length of your current stretch and where you took breaks.

### Check the Budget Before Another Run

![Tab Stats reports 13 worker runs, a cache share of 89 percent, 1.6 million new tokens and 17 cents in reported paid usage.](docs/images/stats.png)

**Open Tab Stats.** See which workers ran, how often they retried and which costs were reported. A plan, a measured zero and a missing reading mean different things. This example shows 13 worker runs and $0.17 in paid usage.

<details>
<summary><strong>See What Happens When Codex Hits Its Limit</strong></summary>

![The Codex row shows Limit, the GPT sprite has a broken heart and the quota row has no filled hearts.](docs/images/break.png)

**Read the Hearts.** Each heart represents 20% of a limit. Pink shows the five-hour window and teal shows the week. Hover over an account for exact readings. An unavailable reading says **Not Reported**.

Chibi lists subscriptions in the order shown by `fanout usage --json`. If space runs short, it keeps the accounts closest to their limits and counts the rest on a line like **+2 More**.

</details>

### Step Away While Your Agents Work

![Claude raises a stretch reminder after 52 minutes with buttons to start a five-minute break or ask again in fifteen minutes.](docs/images/prompt.png)

**Take Five.** Start a five-minute break or ask again in fifteen minutes. The agents keep working. Rest also has a separate wind-down reminder for late sessions.

### Choose Your Scene

| Dawn | Day | Sunset | Night | Late Night |
| :---: | :---: | :---: | :---: | :---: |
| ![Dawn](mods/chibi-sidebar/art/scene-dawn.png) | ![Day](mods/chibi-sidebar/art/scene-day.png) | ![Sunset](mods/chibi-sidebar/art/scene-sunset.png) | ![Night](mods/chibi-sidebar/art/scene-night.png) | ![Late Night](mods/chibi-sidebar/art/scene-late.png) |
| 05–09 | 09–17 | 17–20 | 20–01 | 01–05 |

**Follow the Clock.** Leave **Follow Clock** on to match local time. Turn it off to keep your favorite scene. Switch off **Motion** for still characters.

<details>
<summary><strong>Compare the Same Workspace Across Three Scenes</strong></summary>

![Day with a blue sky over the upload test workspace.](docs/images/day.png)
![Sunset with a warm orange lake behind the sidebar.](docs/images/sunset.png)
![Late Night with stars and a deep blue terminal background.](docs/images/late.png)

</details>

## Make It Yours

**Copy Before You Edit.** Copy a Chibi mod or layout under a new name, then edit the copy. Updates never touch your copies or mods from elsewhere. A copy does not get later Chibi improvements by itself.

**Edited a Chibi File Directly?** Your edit is safe, but it stops every update until you move it into a copy. A new terminal names the file. See [Keep Your Edits](docs/setup.md#keep-your-edits).

## Update Chibi

**Chibi Updates Itself.** It asks GitHub once an hour for a new release and installs it when you close Herdr. It never closes Herdr for you. A new terminal shows one line when an update is waiting, installed or stopped.

| Command | What It Does |
| --- | --- |
| `herdr-chibi update` | Update now, with Herdr closed |
| `herdr-chibi rollback` | Return to the previous version and skip this one |
| `herdr-chibi auto off` | Turn automatic updates off. `auto on` turns them back on |
| `herdr-chibi check` | Show the installed and latest versions |

**Every Release Is Signed.** Chibi checks the signature, size and SHA-256 before it unpacks anything, then checks every installed file. If a new version fails three times, the previous one returns. If you edited a Chibi file, the update stops and [keeps your edit](#make-it-yours). The hourly check downloads one small public file and sends nothing about you.

**On v1.0.x?** Close Herdr and run `herdr-chibi update` one last time. It turns automatic updates on and tells you so. Installs from source stay manual. See [Switch From a Source Install](docs/setup.md#update-or-remove).

### Remove Chibi

Select a different layout, close Herdr and run `python3 install.py --uninstall` from your clone. The installer restores backups where safe and reports later edits. It also removes the update timers. See [Removal and Recovery](docs/setup.md#update-or-remove).

## How It Works

| Component | What It Does |
| --- | --- |
| [Sidebar](mods/chibi-sidebar) | Lists spaces, agents and workers. Places the cast and displays quota hearts. |
| [Pane Headers](mods/chibi-head) and [Tabs](mods/chibi-tabs) | Show available model, context and speed readings. Switch tabs or split a pane. |
| [Tab Stats](mods/chibi-stats) | Groups worker runs, tokens, cache and cost by tab. |
| [Rest](mods/chibi-rest) and [Reminders](mods/chibi-reminder) | Track focus intervals and show optional break prompts. |

**Local Data.** The [Python collector](collector/chibi_data.py) reads local process data and session records that can contain private text. The layout works without a GitHub login or a new provider key. The hourly release check contacts GitHub. Turn it off with `herdr-chibi auto off`. Health records stay on your machine and hold only command names, times and error types. See [Architecture and Data Access](docs/architecture.md) for the full data flow.

**Optional Integrations.** [agent-ops](https://github.com/AlaskanTuna/agent-ops) supplies worker history and quota through local fanout events and `fanout usage --json`. If you use [pico8](https://github.com/TolongLabs/pico8), Chibi can use a separate Claude overlay inside Herdr. Neither project is required for the layout.

## Help and Contributions

[Setup](docs/setup.md) · [Troubleshooting](docs/troubleshooting.md) · [Report a Bug](https://github.com/AlaskanTuna/herdr-chibi/issues/new) · [Contributing](CONTRIBUTING.md) · [Release Flow](docs/releases.md) · [Changelog](CHANGELOG.md)

## Credits and License

**Built for [Herdr](https://github.com/herdrdev/herdr-app).** This independent customization includes project sprites and scenes. The [cover artwork](docs/art/README.md) combines an AI-generated landscape, original Chibi sprites, HTML and SVG typography. The examples above show the actual desktop layout.

**[MIT License](LICENSE)** © 2026 AlaskanTuna. The documentation fonts retain their SIL Open Font Licenses. Third-party names and marks belong to their owners.

<p align="right"><a href="#top">Back to Top ↑</a></p>
