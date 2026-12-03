# Browser tools: agent-browser and the Playwright MCP

The cockpit hands browser roles (`qa`, `critic`, `designer`, `frontend`, `mobile`) and the Lead two
ways to drive a page. This file says which one to use and what the cockpit does for each.
Source of truth for the short rule in the role files: `agent_browser.RULE_TEXT`.

## Which one

| Situation | Tool |
|---|---|
| Click-through checks: open, click, fill, wait, read text, screenshot | **agent-browser** |
| Sharded runs (`qa#1..N`) | **agent-browser** (each shard has its own session and browser) |
| `$TAKKUB_AGENT_BROWSER` is unset, or `agent-browser` fails twice | Playwright MCP |
| One call must run a multi-step Playwright script, or two browser contexts (`browser_run_code`) | Playwright MCP |
| A login has to persist in the cockpit-managed browser profile across tasks | Playwright MCP |
| Firefox or WebKit is required | Playwright MCP |
| An `agent-browser` action reported success but the page did not change | Repeat that step with the Playwright MCP and say so in the done note |

How to test (not which tool): the shipped skill `real-user-ux-qa` is in every project's skill list —
walk the flow as a user before reading code, pick personas, report findings with steps and evidence.
The cockpit adds the rule to the task by itself when a screen or flow test goes to a role with a
browser (`real_user_test.py`: any such test for qa/critic/tester; for frontend/mobile/designer only
when testing is the task). `takkub e2e "<what to test>" [--url U] [--persona P]` sends one directly.
`[no-real-user-test]` in the task skips it.

Close a browser as soon as its flow is done, not at the end of the task; one session per flow.

Never drive one flow with both: they are separate browsers and share no cookies or page state.
Never install either tool from a pane. `mb` is unchanged.

## agent-browser in one screen

```bash
agent-browser open http://localhost:3000/login
agent-browser snapshot -i                 # interactive elements only, each with a ref
agent-browser snapshot -i -s "#checkout"  # scope to a CSS selector on a big page
agent-browser fill @e3 "user@example.com"
agent-browser click @e5
agent-browser wait --text "Welcome"
agent-browser screenshot "$TAKKUB_ARTIFACTS_DIR/screenshots/login-1440.png"
agent-browser set viewport 390 844        # mobile check
agent-browser console                     # page console; `errors` for page errors
agent-browser close                       # when the flow is done
```

Refs (`@e3`) come from the last snapshot. Take a new snapshot after a navigation or when the page
changed a lot. On a long list always scope with `-s`: an unscoped snapshot of a 200-row table is
about 24,000 characters, the scoped one a few hundred.

## What the cockpit does

- Installs one pinned version (`agent_browser.AGENT_BROWSER_VERSION`) under
  `DATA_HOME/runtime/agent-browser/<version>` in the background at boot. Needs `npm` on PATH.
- Uses the Chrome already on the machine (`AGENT_BROWSER_EXECUTABLE_PATH`). With no Chrome the
  variable stays unset and panes use the Playwright MCP.
- Gives each pane its own session (`<project>-<role>`, shard `qa#2` → `...-qa-2`) inside its own
  namespace, so panes and dev/prod cockpits never share a browser, even when two panes add a
  `--session` with the same name.
- Closes every session the pane opened (its own and any `--session <name>` it added) when the task
  is reported; a session left idle for 5 minutes also closes by itself (#1079).
- Runs both browser MCPs headless (`--headless`), so no Chrome window lands on the desktop
  (#1079). To watch the windows, or to sign in by hand in the cockpit-managed profile, start the
  cockpit with `TAKKUB_BROWSER_HEADED=1`. agent-browser is always headless.
- Denies `agent-browser` to every other role in the claude pane guard, the same as `npx playwright`.
- Off switch: start the cockpit with `TAKKUB_AGENT_BROWSER=0`.

Works on Windows and macOS and with every provider that has a shell (claude, codex, gemini/agy,
opencode, cursor). The pane guard is a Claude Code hook; other providers have the role prose only,
as with every other guard rule.

## Measured (2026-12-02, Windows 11, headless, one fixture page)

Same flow through both tools: login, select, checkbox, a button that keeps moving, row 150 of a
200-row table, a button below the fold, a dialog, screenshot, console. Three rounds, then four
flows in parallel. agent-browser 0.45.0, Playwright MCP 0.0.75.

| | agent-browser | Playwright MCP |
|---|---|---|
| Clicks that landed | 8/8 every run | 8/8 every run |
| Time per flow | 3.7–4.9 s | 10.6–11.3 s |
| Text returned per flow | 49,989 chars | 92,795 chars |
| Snapshot of the table page | 24,555 chars | 44,126 chars |
| Fixed context | manual 18,292 chars, read on demand | 23 tool schemas, 17,084 chars |
| Four flows in parallel | 13.6–18.1 s (`close` takes ~9 s each) | 14.6 s |

Not measured: macOS, a real agent choosing the refs, pages behind a real login, uploads, tabs.
