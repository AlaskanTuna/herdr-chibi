# Herdr Chibi

See which coding agent needs you without opening every tab. Herdr Chibi adds a pixel-art lakeside scene to the [Herdr desktop app](https://github.com/herdrdev/herdr-app). Characters react to agent activity, the light follows your clock, and the sidebar shows workers and remaining quota when data is available.

![Sunset layout with agent status, a worker, quota hearts and a terminal running tests](docs/images/sunset.png)

*Herdr desktop on Linux. The project, agents and quota readings are demo data.*

## Install

1. Install the Herdr desktop app and its core. Open the app once, finish the welcome screen and close it. Use Python 3.12 or newer and Bash.
2. On Linux, run the commands below. For the Windows app with a Linux shell, follow the [WSL setup](docs/setup.md#windows-app-with-wsl).
3. Open Herdr and press **Ctrl+Shift+L** until you see **Chibi**.

```sh
git clone https://github.com/AlaskanTuna/herdr-chibi.git
cd herdr-chibi
python3 install.py
python3 install.py --verify
```

The installer writes the Chibi layout, six mods, a local data collector and a marked Bash block. It records backups before replacing files. [Review the changes](docs/setup.md#what-changes) before installing. The base app and optional fonts are separate downloads.

## Read the workspace

| Where to look | What you can do |
| --- | --- |
| **Spaces and Agents** | Jump to the agent that needs input. Characters can be working, waiting for you, done, asleep or out of quota. |
| **Tabs and pane headers** | Identify the current agent and see the model, context and output speed where supported. |
| **Quota Left** | Each heart covers 20% of a limit. Pink tracks the five-hour window, teal the week. Hover for details. Missing data shows **Not Reported**. |
| **Tab Stats** | Review token use, cache share and tracked worker costs for the selected tab. |
| **Rest** | Set a focus interval and take a break without losing your place. |

## Choose a scene

In layout settings, leave **Follow Clock** on for local time or turn it off to select a scene. Switch **Motion** off for a still cast.

| Dawn | Day | Sunset | Night | Late Night |
| --- | --- | --- | --- | --- |
| ![Dawn](mods/chibi-sidebar/art/scene-dawn.png) | ![Day](mods/chibi-sidebar/art/scene-day.png) | ![Sunset](mods/chibi-sidebar/art/scene-sunset.png) | ![Night](mods/chibi-sidebar/art/scene-night.png) | ![Late night](mods/chibi-sidebar/art/scene-late.png) |
| 05–09 | 09–17 | 17–20 | 20–01 | 01–05 |

<details>
<summary>See the Day and Late Night layouts in Herdr</summary>

![Day layout with sample activity](docs/images/day.png)
![Late Night layout with sample activity](docs/images/late.png)

</details>

## Optional integrations

**[agent-ops](https://github.com/AlaskanTuna/agent-ops)** supplies optional fanout data. Chibi can run on its own. To show quota, the collector invokes a local `fanout usage --json` if available. Worker history comes from local fanout event files. The private machine policy, deploy keys and GitOps timers are outside this project.

**[pico8](https://github.com/TolongLabs/pico8)** customizes Claude Code itself. When the installer detects pico8, Chibi can use a separate Claude overlay inside Herdr to avoid duplicate displays. The normal Claude profile stays in place outside the app.

## Undo the installation

Choose a different layout, close Herdr and run this from the clone.

```sh
python3 install.py --uninstall
```

The installer restores backed-up files where safe and leaves later edits for review. Read its output before removing any backups.

## Documentation

| Guide | Use it for |
| --- | --- |
| [Setup and customization](docs/setup.md) | Linux, WSL, fonts, shell integration, updates and removal |
| [Architecture and data access](docs/architecture.md) | Panel map, local files, optional integrations and privacy |
| [Troubleshooting](docs/troubleshooting.md) | Layout, shell, missing readings and recovery |
| [Contributing](CONTRIBUTING.md) | Testing code, art and installation changes |
| [Changelog](CHANGELOG.md) · [Agent guide](AGENTS.md) | Release history and repository conventions |
