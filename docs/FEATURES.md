# agent-takkub — feature reference

> The long-form feature tour. The root `README.md` is the short overview; details live here.
>
> Back to the [README](https://github.com/takkub/agent-takkub#readme) · full CLI: [docs/lead/cli-reference.md](https://github.com/takkub/agent-takkub/blob/main/docs/lead/cli-reference.md) · releases: [CHANGELOG.md](https://github.com/takkub/agent-takkub/blob/main/CHANGELOG.md)

## 🖥️ The desktop interface

The main window, Settings, dialogs and the Backlog window are drawn as HTML inside the app; the terminals are unchanged.

|  |  |
| :-- | :-- |
| 🗂️ **Layout** | Project rail on the left, pane tabs and header on top, the terminal, a message box for the Lead, and a Tasks panel (Backlog / Git / Logs) on the right. |
| 🌓 **Dark and light** | Set the theme in **Settings → General**. |
| 🔎 **Search** | `Ctrl+K` jumps to a project, a pane, Settings, Doctor or a new shell. |
| 📊 **Quota** | The chip at the bottom opens usage per provider and account. |
| 📋 **Backlog** | A board of every task per project: reorder, defer, close or add. `Ctrl+Shift+T` toggles the Tasks panel. |
| ↩️ **Fallback** | If a page fails to load or its renderer dies, the previous Qt screen comes back. Set `TAKKUB_WEB_CHROME`, `TAKKUB_WEB_SETTINGS` or `TAKKUB_WEB_DIALOGS` to `0` to turn a part off yourself. |

> The interface text is in Thai. The new interface has not been tested on macOS yet.

## 🏢 The 3D office

Each project can be shown as **text**, **3D**, or **mini** (ย่อ: the terminal with a small office view). Use the switch beside the pane tabs or `Ctrl+Shift+O`.

- Every position of your team is a character; running panes show their status and task, with a whiteboard fed by the Backlog and a TV with usage and totals.
- Click the scene, then: `W A S D` / arrows walk, `Space` swings, `E` talks to the teammate beside you (same path as `takkub send`), `V` is first person, `Esc` leaves.
- Extras: a tower view for switching project, dress-up and nicknames, a pet, table tennis, a group photo, and ambient sound (off by default).
- In mini view, drag the small window to another corner or double-click it to open the full view.

---

## ✨ Why agent-takkub?

A single AI agent hits a wall on big work: context fills up, sub-tasks collide, and everything runs one-at-a-time. `agent-takkub` runs it like a **real engineering team** — a **Lead** you talk to, and specialist teammates it delegates to, each in its own isolated `claude` process, working **concurrently**.

### Orchestration

|  |  |
| :-- | :-- |
| 🧠 **Orchestrated teammates** | Converse with the Lead; it spawns, tasks, and manages specialist panes (`frontend`, `backend`, `qa`, `reviewer`, `devops`, `mobile`, …) on demand — only the roles a job actually needs. |
| 🔀 **True parallelism** | `frontend` and `backend` build a feature at the same time; QA always verifies **last**, against the real running stack. |
| 🌿 **Branch & worktree isolation** | Parallel teammates each work on their own git branch in an isolated worktree — no commit races, no dirty-state collisions. You merge when ready. |
| 👥 **Fleet mode** | One toggle scales a role into a fleet (`frontend#1…#K`) sized to your machine — for many independent features or sharded test suites at once. |
| 🧭 **Plan-first shards** | `takkub assign --role qa --plan --shards N` — a planner splits a big browser-QA sweep into N buckets before fanning out, instead of guessing an even split. |
| 🖥️ **Steerable, always** | Every pane is a live `claude` shell. Watch output in real time, interrupt, or type straight into any teammate. |
| 🗂️ **Multi-project tabs** | One isolated Lead per project — no cross-talk. |
| 🔒 **100% local** | No SaaS middleware. Everything runs on your machine, on your logged-in Claude Code CLI. |

### Token efficiency & memory

|  |  |
| :-- | :-- |
| 📥 **Pull-on-demand context** | Reference docs, patterns, and CLI cheatsheets live outside the Lead's default prompt — it reads them only when a task needs them, instead of paying for them on every turn. |
| 🧾 **Per-role memory + L2 archive** | Each teammate keeps a short, token-budgeted "learned notes" file; entries that get trimmed for space are archived (not deleted) to a searchable sibling file instead of being lost. |
| 🔎 **BM25 search (`takkub search`)** | Full-text search over session logs and role-memory archives, ranked with Okapi BM25 — tokenizes both English words and Thai character trigrams, no external segmenter. |
| ✅ **Evidence-gated QA/review** | A verify role's "done" report is checked for actual evidence (a file, a test run, an exit code) — reports with no evidence cited get flagged for the Lead instead of trusted at face value. |

### Reliability & diagnostics

|  |  |
| :-- | :-- |
| 🩺 **`takkub doctor --live`** | Checks the running cockpit's spawn queue, CPU/RAM governor, resource waits, PTY queue depth, stale-write drops, and remote mirror — catches live wedges that config-only checks cannot see. |
| 🛡️ **Reliability v2** | Delivery IDs, pane-session generations, TTL, single-flight submission, bounded priority PTY queues, fair heavy-work admission, adaptive hidden-pane rendering, durable completion dedupe, and Windows Job Object cleanup. |
| ⌨️ **Multiline input that just works** | Shift+Enter / Alt+Enter add a newline instead of submitting, provider-aware (works on claude/gemini panes; skipped where the underlying TUI would misinterpret it) — includes a macOS IME fix for Thai/CJK input dropped after switching input languages. <sub>(community contribution by [@than-aa](https://github.com/than-aa))</sub> |

---

## 🧠 One team, many model "brains"

Model diversity beats a single point of view. Takkub lets the Lead pull in a **second, third — or sixth** brain for planning, review, and cross-checks, and it never breaks if you don't have them installed.

| Brain | Backed by | Great at |
| :-- | :-- | :-- |
| 🟣 **Claude** | Claude Code CLI | The Lead + every specialist — build, test, review |
| 🟢 **Codex** | OpenAI Codex CLI | Second opinion · refactor patterns · cross-checking a plan |
| 🔵 **Gemini** | Google Antigravity (`agy`) | Long-context planning (reads the whole repo) · a third perspective |
| 🟠 **OpenCode** | sst OpenCode | One CLI, 75+ model backends (GLM · DeepSeek · local Ollama …) |
| ⚫ **Cursor** | Cursor CLI (`cursor-agent`) | Pick per-task from Cursor's own model roster |

**Pick the model, not just the CLI.** Every provider — and every *role* — can be pinned to a specific model from **Settings → Roles & ตำแหน่ง**, or from the terminal:

```bash
takkub provider model gemini "Gemini 3.1 Pro (High)"   # this CLI spawns with that model
takkub provider list                                    # who's installed, and on which model
```

A role's own model wins over the provider default, so `backend` can run Codex on `gpt-5.6` while `reviewer` runs it on something cheaper.

> **Never a hard dependency.** If a provider isn't installed (or you've toggled it off), the Lead keeps the role — **Claude transparently stands in**, and tells you you've traded away model diversity. No refusals, no dead ends.

> ⚠️ **Cursor is new in 1.0.27** — they spawn and take tasks, but its idle/busy screen markers are not calibrated yet, so prefer Claude/Codex/Gemini/OpenCode for roles you leave unattended.

---

## ⚡ Quick Start

```bash
# 1. Install the cockpit, plus Claude and Codex CLIs if missing
npm install -g agent-takkub

# 2. Authenticate with your Claude and OpenAI accounts
claude login
codex login

# 3. Provision recommended plugins + browser-automation tools (idempotent)
takkub provision
```

> ⚠️ **Install it globally — the `-g` flag matters.** It provisions the isolated runtime and the Desktop launcher. A plain `npm install agent-takkub` (no `-g`) will **not** set the app up.

Then **double-click “Takkub Cockpit”** on your Desktop — or launch from a terminal:

```bash
agent-takkub
```

<table>
<tr><td>

**Requirements** — Node.js ≥ 18 and Python ≥ 3.11 already on your system. The installer creates an isolated Python runtime and Desktop launcher, and installs missing Claude and Codex CLIs into your npm global prefix. Existing provider installations are reused. Authenticate with `claude login` and `codex login` before using those providers.

</td></tr>
</table>

---

## 🚦 Two ways to run: 1:1 or a whole team

The team setting (status menu at the bottom left) flips how the Lead works:

- **👤 1:1 (default)** — one agent per role, one feature at a time. Focused and predictable.
- **👥 Multi** — hand the Lead several independent features and it **fans out** into multiple instances per role (`frontend#1…#K`, `backend#1…#K`) running at once, like a team of several devs per position. Finishes fast.

Dependent work stays sequential automatically; **QA is always the final gate**, run against the real stack.

---

## 🔄 Orchestration Flow

<p align="center">
  <img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/assets/readme/workflow.svg" alt="Workflow: You → Lead plans → specialist panes build in parallel → qa / reviewer / critic verify → ship; failed checks loop back" width="100%">
</p>

```mermaid
sequenceDiagram
    actor User
    participant Lead as Lead Agent
    participant Cockpit as Cockpit Engine
    participant Spec as Specialist Pane(s)
    participant Git as Git Repository

    User->>Lead: "Build the login feature"
    Lead->>Cockpit: takkub assign --role frontend / backend (parallel)
    Cockpit->>Git: create isolated branch + worktree (optional)
    Cockpit->>Spec: spawn claude pane + inject task
    Note over Spec: teammates code & test independently
    Spec->>Cockpit: takkub done "report"
    Cockpit->>Lead: done notice → verify sequence (devops → QA last)
    Lead->>Git: review + merge branches, propose ship
```

---

## 📱 Mobile Remote Control (PWA)

<p align="center">
  <img src="https://raw.githubusercontent.com/takkub/agent-takkub/main/assets/mobile-remote.png" alt="Takkub Remote — drive your Lead from your phone" width="300">
</p>

<div align="center"><i>Step away from the desk — pair your phone once (link / QR) and watch <b>and steer</b> the Lead from anywhere, through an install-free PWA.</i></div>

- **📲 Install-free PWA** — open the paired link, *Add to Home Screen*, done. Offline-capable app shell, no store.
- **💬 Live Lead console** — the Lead's replies stream to your phone in real time (with a "still working…" indicator); type back to steer it.
- **📊 Pulse** — a glanceable, project-grouped view of which teammates are running and for how long.
- **🎛️ View vs. control** — read-only by default; flip to control mode to send prompts or open projects remotely.
- **🔒 Three-factor, off by default** — secret path + bearer token (never in the QR) + a password gate, on a loopback-only server behind a Cloudflare/ngrok tunnel, with per-client sessions & brute-force lockout. Data-minimized: never ships raw tool output, commands, or filesystem paths. Turn it on from **Remote** in the status menu at the bottom left.

> **Docker / headless:** `docker-compose.yml` publishes the remote-control port on `127.0.0.1` only, and the sandbox (`--profile sim`) will not start until you set your own `TAKKUB_SIM_PASSWORD` in `.env`. If another machine has to reach it, put an **authenticating reverse proxy** or a **VPN** in front — never publish the port straight to the internet. See [SECURITY.md](https://github.com/takkub/agent-takkub/blob/main/SECURITY.md).

---

## 🛠️ Everyday Commands

| Command | Purpose |
| :--- | :--- |
| `takkub assign --role backend "…"` | Spawn a specialist and assign a task |
| `takkub assign --role frontend --isolation worktree "…"` | Task on an isolated git branch + worktree |
| `takkub assign --role qa --plan --shards 4 "…"` | Plan-first parallel browser QA (auto fan-out) |
| `takkub worktree list / merge / clean` | Review + merge isolated branches |
| `takkub send --to qa "…"` | Message a teammate (Lead CC’d) |
| `takkub search "…"` | BM25-ranked search over session logs + role-memory archives (Thai + English) |
| `takkub goal "…"` | Set a session goal injected into every task |
| `takkub restart` | Restart the whole cockpit from the terminal |
| `takkub doctor --fix` | Diagnose the environment + auto-repair (add `--install-providers` to also install missing provider CLIs) |
| `takkub doctor --live` | Same checks, plus a live look at the running cockpit's spawn queue |
| `takkub provider list` | Show every provider CLI, whether it's installed, and its model |
| `takkub provider install <name>` | Install one provider CLI (Codex / OpenCode) |
| `takkub provider model <name> [<model>]` | Show or set the model a provider spawns with (`--clear` to reset) |
| `takkub provision` | Install / repair plugins + browser tools |
| `takkub qa-gate --only <step>` / `--list-steps` | Run just some gate steps (reported as `PARTIAL`, never as a pass) |
| `takkub verify-level` | Read-only: whether the changes since the last pass need a visual, targeted or full check |
| `takkub compose-changed --since <ref>` | Read-only: which compose services to rebuild, with the commands |

---

## 🕑 Earlier changes

| | Version | Change |
| :-- | :-- | :-- |
| ➕ | 2.2.63 | `takkub eval add / list / show / set / run / retire`: keep cases that failed before and re-run their checks, with pass→fail changes shown first. `eval run` prints the plan first and runs only with `--confirm <token>` |
| ➕ | 2.2.63 | A task that was called off is recorded as cancelled (`takkub done --cancelled`, `takkub close --role X --cancel`), not as FAILED |
| ➕ | 2.2.61 | Start the cockpit when the computer starts (Settings → General, off by default) |
| ➕ | 2.2.61 | Machine-load guard: a per-pane worker budget, and `takkub status` shows a `[machine]` line |
| ➕ | 2.2.49 | Docker compose stacks that a pane started are stopped when the work ends |
| ➕ | 2.2.47 | `takkub mcp add <name> --url <URL>` for HTTP MCP servers |
| ➕ | 2.2.35 · 2.2.45 | **PM** tab: one chat across all projects (`takkub pm summary / send`) |
| ➕ | 2.2.34 | `takkub report check <file.html>` captures a report at 360/390/768/1440 px and checks for overflow |
| ➕ | 2.2.32 | `takkub backups list \| prune` shows and clears what the cockpit set aside instead of deleting it |
| ➕ | 2.2.22 | New project → **Clone from repo** |
| ➖ | 2.2.61 | Default plugin set cut to `pordee` only. The others are still available to install |
| ➖ | 2.2.53 | **ccc** semantic search and the `takkub gemini` one-shot command removed |
| ➖ | 2.2.26 | **Figma** integration removed |

Every release is listed in [CHANGELOG.md](https://github.com/takkub/agent-takkub/blob/main/CHANGELOG.md).

---

## 📖 Deep Dives & Resources

- 🏗️ **Architecture & design** — [Architecture Guide](https://github.com/takkub/agent-takkub/blob/main/docs/ARCHITECTURE.md)
- ⚙️ **System overview & flow diagrams** — [docs/system-overview](https://github.com/takkub/agent-takkub/tree/main/docs/system-overview)
- 🛡️ **Performance & Reliability v2** — [configuration, invariants, diagnostics, and rollback](https://github.com/takkub/agent-takkub/blob/main/docs/performance-reliability.md)
- 🔧 **From source / one-shot installer** (Chrome, gh, Codex, Antigravity, rtk, …) — [INSTALL.md](https://github.com/takkub/agent-takkub/blob/main/docs/INSTALL.md)
- 🐙 **GitHub** — [takkub/agent-takkub](https://github.com/takkub/agent-takkub)
