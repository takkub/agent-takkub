# Graft removed (2026-12-09)

Follow-up to `2026-12-01-token-audit-1074-1077.md` (#1077), where graft went
off by default. The open question was whether a forced use (a hook that hands
back `graft skeleton` when a pane reads a big code file whole) would pay.

## Measurement

Claude Code transcripts of the installed cockpit, last 30 days: 2,698
sessions, 155,333 requests, 29,955M cache-read tokens. Script and raw output:
`runtime/exports/2026-12-09/agent-takkub/graft-skeleton/` (`scan_reads.py`,
`reads30.json`).

| | |
|---|---|
| Read calls | 22,323 |
| whole-file Read of a code file, result ≥ 20k chars | 288 (1.3 %) |
| … of those, the file was edited later in the same session | 139 (48 %) |
| … result ≥ 50k chars | 2 |
| cost of the 288, counting every later request that re-reads them from cache | ~0.57G chars ≈ 160M tokens ≈ 0.5 % |

The ceiling for a skeleton hook is 0.5 % of tokens, and about half of it is
files the pane then edits, so it needs the real text anyway. Panes already
read big files in ranges.

Limits: tokens are chars / 3.5; Claude only (codex, agy, opencode, cursor not
scanned); the 94 % skeleton ratio is the pilot's one-file figure, not re-measured.

## What was removed (2.3.0)

`graft_autobuild.py`, `graft_store.py`, `static/graft-cli/`, the MCP
definition and per-pane templating in `shared_dev_tools.py`, the 🧠 chip and
graph viewer in `status_header.py`, `doctor.check_graft`, the Settings status
row, the prompt caveats block, the boot/tab-switch/done/idle-tick hooks, the
resilience table entry.

## What a machine that ran an older version keeps

- `removed_integrations.py` drops `mcpServers.graft` and role grants once at
  boot, with a backup under `backups/graft-removed-<date>/`.
- `graft-graphs/` and `graft-staging/` stay on disk. `takkub disk` lists them
  as `graft-graphs`; `takkub prune --category graft-graphs --yes` deletes both.
