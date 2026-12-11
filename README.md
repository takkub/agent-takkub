<div align="center">

<img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/assets/icon.png" alt="agent-takkub" width="96">

# agent-takkub

**An AI dev team in one desktop cockpit: you talk to a Lead agent, and it runs specialist agents side by side and checks their work.**

[![npm](https://img.shields.io/npm/v/agent-takkub?style=flat-square&color=2563EB&logo=npm&label=npm)](https://www.npmjs.com/package/agent-takkub)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS-181B22?style=flat-square)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-10B981?style=flat-square)](https://github.com/takkub/agent-takkub/blob/main/LICENSE)

</div>

<p align="center">
  <img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/docs/img/main-dark.png" alt="The cockpit in dark mode: projects on the left, the Lead's terminal in the middle, the task board on the right" width="100%">
</p>

<p align="center"><sub>Screenshots use sample data.</sub></p>

## Install

```bash
npm install -g agent-takkub   # app, isolated Python runtime and Desktop launcher
claude login                  # sign in to the providers you use
agent-takkub                  # or double-click "Takkub Cockpit" on the Desktop
```

Install with **`-g`**: a plain `npm install agent-takkub` does not set the app up. You need **Node.js ≥ 18** and **Python ≥ 3.11**. Source, Docker and headless installs are in the [install guide](https://github.com/takkub/agent-takkub/blob/main/docs/INSTALL.md).

## Highlights

### A team across five providers

Any role can run on **Claude Code** (`claude`), **Codex** (`codex`), **Gemini** through Antigravity (`agy`), **OpenCode** (`opencode`) or **Cursor** (`cursor-agent`). If one is not installed, Claude stands in and the Lead tells you.

### You give the work to the Lead

The Lead splits a task into roles (frontend, backend, mobile, devops, qa, reviewer, critic and more), runs them in parallel, each on its own git branch and worktree when needed, then sends the result to be checked. A report without a test run, file or exit code is flagged. You can watch every pane and type into any of them.

### A new interface, dark and light

A project rail, pane tabs, a message box for the Lead, a task board and a `Ctrl+K` search. The interface text is in Thai.

<p align="center">
  <img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/docs/img/main-light.png" alt="The same cockpit in light mode" width="100%">
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/docs/img/settings.png" alt="Settings: the pipeline editor, with hops of roles that run one after another" width="100%">
</p>

### A 3D office

Switch a project to **3D** to see your team at their desks, with their real task and status, or to **mini** (ย่อ) to keep a small office view over the terminal. `Ctrl+Shift+O` toggles it.

<p align="center">
  <img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/docs/img/office3d.png" alt="The 3D office: team members at desks, a task whiteboard and a sports area" width="100%">
</p>

| Key (click the scene first) | What it does |
| :-- | :-- |
| `W` `A` `S` `D` or arrows | Walk around as the Lead |
| `Space` | Swing at whatever is in front of you |
| `E` | Talk to the teammate next to you |
| `V` | First-person view |
| `Esc` | Leave first person or close a panel |

### From your phone

Pair once and follow or steer the Lead from an install-free web app. **Remote** is off by default, starts read-only and needs a password. See [SECURITY.md](https://github.com/takkub/agent-takkub/blob/main/SECURITY.md).

<p align="center"><img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/assets/mobile-remote.png" alt="Takkub Remote on a phone" width="260"></p>

### Backlog and quota

Every task sits on a per-project backlog that you can reorder, defer or close. A chip at the bottom shows how much of each provider's quota is used.

## Going back to the previous interface

Set a variable to `0` before starting the cockpit. A page that fails to load also falls back by itself.

| Variable | Turns off the new |
| :-- | :-- |
| `TAKKUB_WEB_CHROME` | Main window |
| `TAKKUB_WEB_SETTINGS` | Settings window |
| `TAKKUB_WEB_DIALOGS` | Dialogs and Backlog window |

## Known limitations

- The new interface and the 3D office have **not been tested on macOS** yet.
- The interface is in Thai; there is no language switch.

## Docs

| | |
| :-- | :-- |
| [Feature reference](https://github.com/takkub/agent-takkub/blob/main/docs/FEATURES.md) | How it works, providers and models, commands, remote, history |
| [CLI reference](https://github.com/takkub/agent-takkub/blob/main/docs/lead/cli-reference.md) | Every `takkub` command |
| [Install guide](https://github.com/takkub/agent-takkub/blob/main/docs/INSTALL.md) | From source, Docker and headless |
| [Architecture](https://github.com/takkub/agent-takkub/blob/main/docs/ARCHITECTURE.md) | How the cockpit is put together |
| [Performance & reliability](https://github.com/takkub/agent-takkub/blob/main/docs/performance-reliability.md) | Settings, diagnostics and rollback |
| [Changelog](https://github.com/takkub/agent-takkub/blob/main/CHANGELOG.md) | Every release |

---

<div align="center">
<sub>MIT licensed · <a href="https://github.com/takkub/agent-takkub">github.com/takkub/agent-takkub</a></sub>
</div>
