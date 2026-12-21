"""Declarative per-provider CLI specs — Wave 3 #6 Phase 0 (issue #103).

Single source of truth for how the cockpit spawns/monitors each terminal CLI
provider. Pure data layer: no PyQt, no engine
imports — `provider_config.py` / `spawn_engine.py` / `pty_session.py` /
`orchestrator_text.py` read from `PROVIDER_REGISTRY`; never the reverse (see
the `provider-spec-pure` import-linter contract in pyproject.toml).

Phase 0 is a **behavior-neutral refactor**: every value below is copied
verbatim from the call site it replaces (cited in a comment on the field),
not retuned. See docs/plans/2026-07-09-providerspec-design.md (blueprint)
and docs/plans/2026-07-09-providerspec-review.md (constraints this file
honors — most notably: keep enter-delay/self-heal uniform across providers,
keep `_READY_RULES` an ORDERED concat not a set() union, and trust the
current code + test vectors over the design doc where the two disagree,
e.g. codex's post-#99 ready rules).

Only the fields actually wired into a call site in Phase 0 affect runtime
behavior (see the "wired in Phase 0" note on each spec below). The rest
document current reality for the claude branch — which design + review both
concluded should stay hardcoded in spawn_engine.py's Lead/teammate axis for
now (docs/plans/2026-07-09-providerspec-review.md Dimension 1b) — so a later
phase has a faithful starting point instead of having to rediscover it.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

# #717: provider-specific, field-captured question-picker screens. Keep these
# in this dependency-light module so both the UI question host and watchdogs
# can share the same trust boundary without an import cycle.
PICKER_SCREEN_MARKERS: dict[str, tuple[tuple[str, ...], ...]] = {
    "claude": (("Esc to cancel",), ("to navigate", "Enter to select")),
    "opencode": (("enter submit", "esc dismiss"),),
    "gemini": (
        ("Question 1/", "enter Select", "esc Skip"),
        ("Question 1/", "space Toggle", "enter Submit", "esc Skip"),
    ),
    "agy": (
        ("Question 1/", "enter Select", "esc Skip"),
        ("Question 1/", "space Toggle", "enter Submit", "esc Skip"),
    ),
}
PICKER_SCREEN_TAIL_LINES = 40

# #877: Claude Code's tool-permission dialog with a deny countdown ("Claude
# will automatically deny this request in 1:49" — the rm guard hook's
# deny-by-default prompt) renders the same "Esc to cancel" chrome as a
# question picker, so `picker_question_on_screen` reads it as "waiting for
# the user". Nobody has to answer it: it denies itself and the pane carries
# on. Claude wording only — codex/agy/opencode/cursor have no such countdown
# prompt the cockpit knows of (#103 gap, not assumed coverage).
AUTO_DENY_PROMPT_RE = re.compile(r"automatically\s+deny|auto-?deny", re.IGNORECASE)


def auto_deny_prompt_on_screen(session) -> str | None:
    """The countdown line of a self-denying permission prompt, or None."""
    try:
        lines = [line for line in session.display_lines() if line.strip()]
    except Exception:
        return None
    for line in reversed(lines[-PICKER_SCREEN_TAIL_LINES:]):
        if AUTO_DENY_PROMPT_RE.search(line):
            return line.strip()
    return None


def picker_question_on_screen(session, provider: str | None) -> bool:
    """Whether a known provider's interactive question picker is visible."""
    groups = PICKER_SCREEN_MARKERS.get((provider or "").casefold(), ())
    if not groups:
        return False
    try:
        lines = [line for line in session.display_lines() if line.strip()]
    except Exception:
        return False
    folded = "\n".join(lines[-PICKER_SCREEN_TAIL_LINES:]).casefold()
    if any(marker.casefold() in folded for marker in quota_markers_for(provider or "")):
        return False
    return any(all(marker.casefold() in folded for marker in group) for group in groups)


def _codex_trust_argv(*cwds: str) -> tuple[str, ...]:
    """One session-scoped `-c` override trusting every given project cwd.

    #1092/#1090: codex splits a `-c` KEY on every '.', quoted or not, so the
    path must live in the VALUE (an inline table, merged over config.toml's
    [projects]). A second `-c projects=` replaces the first — pass all paths
    in one call. Literal strings and the inner spaces are deliberate: the
    argument gets quoted on Windows with no embedded '"', so '&' survives the
    codex.cmd shim. Paths containing a single quote can't be a TOML literal
    string and are skipped.
    """
    paths: dict[str, None] = {}
    for cwd in cwds:
        try:
            path = os.path.realpath(cwd)
        except (OSError, TypeError, ValueError):
            continue
        if "'" not in path:
            paths[path] = None
            paths[path.lower()] = None
    if not paths:
        return ()
    entries = ", ".join(f"'{path}' = {{ trust_level = 'trusted' }}" for path in paths)
    return ("-c", f"projects={{ {entries} }}")


@dataclass(frozen=True)
class ReadyRule:
    """One ordered (marker, verdict) entry — first substring match wins.

    Mirrors the ``(ready_when, marker)`` tuples pty_session.py hand-wrote in
    its old ``_READY_RULES`` before this refactor."""

    marker: str
    ready_when: bool


@dataclass(frozen=True)
class ProviderSpec:
    """Everything the cockpit knows about one CLI provider.

    Field groups mirror docs/plans/2026-07-09-providerspec-design.md §2.1.
    """

    name: str
    # Human-facing label (status-bar chip, tooltips). Empty → name.capitalize().
    display_name: str = ""

    # ─── 1. Binary discovery ───
    binary_names: list[str] = field(default_factory=list)
    install_instructions: str = ""
    custom_discovery_fn: Callable[[], str | None] | None = None
    # Machine-actionable installer (provider_install.py / doctor --fix /
    # Settings → Providers & Roles). None = manual install only (e.g.
    # agy ships as a GUI installer download, not a package command) — the
    # human `install_instructions` above is then the only guidance.
    # First token is resolved via shutil.which at run time (npm → npm.cmd on
    # Windows), so keep it a bare program name.
    install_command: list[str] | None = None
    # npm package names this provider used to be published under. They ship
    # the same bin name, so install/update removes one that is still
    # installed globally before running `install_command` (#1049).
    legacy_npm_packages: tuple[str, ...] = ()
    # One-time post-install step the cockpit can NOT do for the user
    # (interactive login/OAuth). Shown after a successful install.
    post_install_note: str = ""

    # ─── 2. Spawn argv builder ───
    autonomy_flags: dict[str, list[str]] = field(default_factory=dict)
    extra_static_args: list[str] = field(default_factory=list)
    trust_argv: Callable[..., tuple[str, ...]] | None = None

    # ─── 3. CLI argument mapping flags ───
    mcp_config_flag: str | None = None
    strict_mcp_flag: str | None = None
    # Must accept a FILE path and append it to the interactive session's
    # system prompt. spawn_engine uses this for a fresh pane's one-shot task.
    # A user-prompt string/positional argument is not equivalent: putting a
    # multi-KB task in argv reintroduces Windows length and escaping risk.
    # None keeps the reliable task-file pointer flow.
    system_prompt_flag: str | None = None
    session_id_flag: str | None = None
    session_resume_flag: str | None = None

    # ─── 4. Ready / busy / blocker markers ───
    ready_hard_blockers: tuple[str, ...] = field(default_factory=tuple)
    ready_rules: tuple[ReadyRule, ...] = field(default_factory=tuple)
    busy_markers: tuple[str, ...] = field(default_factory=tuple)
    ready_wait_ms: int = 45_000
    # #587 C2: lower-case substrings that, anywhere in the ready region,
    # prove the composer is genuinely idle EVEN THOUGH a `ready_hard_blockers`
    # entry ("esc to interrupt") also matches on the same footer-chrome line
    # — mirrors the existing background-segment ("for agents"/"N shell")
    # neutralization pty_session.py's `_blocker_scan_text` already does, but
    # as a per-provider spec field instead of a pty_session-hardcoded
    # constant (#103 shape), so a future provider can declare its own. Root
    # incident: claude's idle footer keeps showing "esc to interrupt" even
    # with zero background work whenever an earlier message is sitting in
    # its queued-message slot ("Press up to edit queued messages") — that
    # queue is a leftover composer state, not proof of an active turn, but
    # the hard blocker alone read it as busy forever, so Lead's queued
    # notices piled up unanswered and Lead itself sat idle. Empty by
    # default — never guess one for an unconfirmed provider.
    ready_blocker_neutralizers: tuple[str, ...] = field(default_factory=tuple)
    # Lower-case substrings this provider's CLI shows on screen while it is
    # actively running a shell/tool call (#308). Narrower than
    # ready_hard_blockers: a generic busy indicator ("esc to interrupt")
    # covers ANY generation, but this specifically identifies a tool call in
    # flight — orchestrator._check_stuck_tool_panes pairs it with
    # PtySession.seconds_since_output() to catch a pane wedged inside a
    # shell/tool call the CLI itself never returns from. Deliberately
    # independent of ready_hard_blockers/is_at_ready_prompt(): the real
    # incident (#308, agy transcript) showed the provider's own idle footer
    # ("? for shortcuts") staying visible on screen the whole time the tool
    # call was hung, so is_at_ready_prompt() read True throughout and never
    # suppressed the idle-reminder loop — this check must fire regardless of
    # what the ready-marker classifier says. Empty = no such marker confirmed
    # yet for this provider (never guess one from docs alone — same "prove
    # from a real screen first" policy as auth_error_markers above).
    tool_running_markers: tuple[str, ...] = field(default_factory=tuple)
    # tool_stuck_auto_esc (#308): whether the stuck-tool watchdog may send
    # ONE Esc automatically after TOOL_STUCK_TIMEOUT_SEC. Default False — a
    # legitimately long, silent tool call (full test suite, install, build)
    # on claude/codex would be interrupted by a blind Esc, which is worse
    # than the hang it tries to fix. Only a provider whose hang is
    # field-confirmed (gemini/agy, #308 incident) opts in; everyone else
    # gets the Lead notice + close recommendation without the keystroke.
    tool_stuck_auto_esc: bool = False

    # ─── 5. Context injection strategy ───
    context_strategy: str = "none"
    # Native SKILL.md discovery dir (auto-trigger from description). With
    # `native_skill_home_var` set it is relative to that env var's dir in the
    # pane (codex: $CODEX_HOME/skills); otherwise project-relative (claude:
    # .claude/skills). None = no verified native dir → AGENTS.md appendix and
    # a visible gap in `takkub skills effective`. See native_skills.py.
    native_skill_dir: str | None = None
    native_skill_home_var: str | None = None
    cheatsheet_filename: str | None = None
    # #961: how the pane's instructions reach it without writing into the
    # project (see pane_instructions.py for each channel's evidence). None =
    # the old agents_md_file plant into the cwd; every shipped non-claude
    # provider has a channel, so None is only for a future provider.
    instruction_channel: str | None = None
    inline_learned_notes: bool = False
    use_file_guards: bool = False

    # ─── 6. MCP adapter variants ───
    mcp_adapter_variant: str = "none"
    supports_browser_profiles: bool = False

    # ─── 7. Input quirks ───
    paste_threshold: int = 200
    enter_delay_base_ms: int = 800
    enter_delay_per_kb_ms: int = 150
    enter_delay_max_ms: int = 3000
    input_swallow_recovery: bool = True
    # #721: a provider whose TUI does NOT submit the composer with Enter while
    # a turn is in flight — instead it shows a footer hint telling the user to
    # press a different key to QUEUE the typed message until the current turn
    # ends. Seen live on codex 0.156 (footer "tab to queue message"): a task
    # pasted into a busy pane stayed as an unsubmitted draft and the pane went
    # back to its ready footer, so the old logic marked it "delivered". When
    # this marker string shows on the screen, lead_inbox._send_then_verify
    # presses `busy_queue_key` (a literal `\t` for codex) instead of Enter,
    # then treats one of `busy_queue_confirm_markers` ("Queued follow-up
    # inputs", "Messages to be submitted" on codex) as proof it arrived in the
    # queue. Providers WITHOUT a queue key (claude/agy/opencode: Enter submits
    # or interrupts while busy, never silently drops to a draft) leave all
    # three empty — verify-from-screen, never guess from docs alone.
    # Live probe 2026-10-07 (tools/steer_probe.py, Windows ConPTY; table in
    # docs/audit/2026-10-07-busy-input-steer-vs-queue.md) — Enter mid-turn:
    #   claude 2.1.292   queued, STEERS in after the next tool call
    #                    ("press up to edit queued messages")
    #   agy 1.3.1        queued, applied only AFTER the turn ends (no steer;
    #                    "▸ <msg>" + "press up to edit queued messages")
    #   opencode 1.18.34 queued, STEERS in after the next tool call ("QUEUED")
    #   codex 0.160      steers on Enter, Tab waits for turn end (#809, below)
    #   cursor           GAP — CLI not installed on the probe machine, unverified
    # None of the three leaves a draft, so they need no queue key.
    busy_queue_marker: str | None = None
    busy_queue_key: str | None = None
    busy_queue_confirm_markers: tuple[str, ...] = field(default_factory=tuple)
    # Last live audit: Enter applies at the next tool boundary (True), only
    # after the turn ends (False), or has not been verified (None).
    busy_steering_supported: bool | None = None
    # #424: split one big PTY paste into chunks of this many characters with
    # `paste_chunk_delay_ms` between them (0 = write the payload in one go).
    # Only needed for a provider WITHOUT `supports_agent_file_read` (so a long
    # task can't take the file-pointer handoff, #273) whose TUI drops the tail
    # of a multi-KB bracketed paste — codex's ratatui composer, seen live
    # with a ~1.5KB Thai task: text cut at "…ก", no Enter, pane stalled.
    paste_chunk_chars: int = 0
    paste_chunk_delay_ms: int = 0
    # Escape sequence terminal.html sends on Shift+Enter/Alt+Enter to request a
    # multiline newline instead of submitting (#149). Confirmed correct only
    # for Ink-based TUIs (claude, gemini/agy), which treat a bare ESC as a
    # harmless no-op immediately followed by CR. codex's ratatui UI treats ESC
    # as interrupt/clear-composer, so it — and every provider whose TUI toolkit
    # hasn't been confirmed (opencode/bubbletea, cursor) — stays at the
    # safe default None: terminal.html then does NOT intercept the keystroke,
    # so xterm.js sends its native '\r' (pre-#149 behavior, same as plain Enter).
    multiline_newline_seq: str | None = None
    # Whether this provider's TUI parses an OSC 10/11 color REPLY on stdin —
    # the pane answers its fg/bg theme query only when True (terminal_widget's
    # auto-reply). Confirmed for the Ink-based TUIs (claude, gemini/agy —
    # same toolkit-family reasoning as multiline_newline_seq above). codex's
    # crossterm/ratatui parser types the reply into the composer as literal
    # "]10;rgb:…\" text (seen live 2026-09-17, even with an immediate reply),
    # so it — and every unconfirmed TUI (opencode/bubbletea, cursor) —
    # stays at the safe default False: no reply is sent and the CLI falls
    # back to its default theme.
    handles_osc_color_reply: bool = False

    # ─── 8. Spawning capability flags ───
    # #422 item 2: explicit per-capability state overrides. `capability_matrix`
    # DERIVES every entry from the existing flags below (so the matrix can't
    # drift from what the engine actually branches on); this dict only wins
    # for a capability whose real-world state the flags can't express (e.g.
    # "experimental"). Values: supported | partial | unsupported | experimental.
    capability_overrides: dict[str, str] = field(default_factory=dict)
    supports_mirror: bool = False
    supports_resume: bool = False
    supports_slash_commands: bool = False
    supports_hooks: bool = False
    # Native auto-memory: the CLI itself records lessons across sessions
    # (claude's /memory → projects/<dir>/memory/). Providers without it get
    # the provider-neutral central memory injected read/write via AGENTS.md
    # instead (#687) — this flag drives the capability-gap warning so the
    # user knows auto-capture is manual there.
    supports_auto_memory: bool = False
    # Does this CLI's own agent harness expose a distinct structured
    # file-read tool, separate from raw shell/exec? (#273). Gates whether
    # `_task_handoff_pointer` may hand a long task off as "read this file
    # yourself" instead of pasting it inline — a pane whose ONLY file
    # access is a shell tool can't honor that instruction at all when shell
    # reads are also disallowed (#104's "never `cat`/`type` a long path"
    # convention, baked into the pointer text itself as "ห้ามรัน path เป็น
    # คำสั่ง shell"), so the pointer becomes an unopenable dead end and the
    # pane fails the assign before the actual work ever starts. Default
    # True (most agent CLIs — including claude — do have one); codex is the
    # one confirmed exception (real incident, issue #273: a codex pane
    # replied "[FAILED] ไม่มี file-read tool ใน pane นี้" and never began
    # the task). Never guess this False for an unconfirmed provider — an
    # unconfirmed provider defaults True and just risks the SAME (rare,
    # already-existing) paste-swallow class `_task_handoff_pointer` was
    # built to avoid, not a hard failure.
    supports_agent_file_read: bool = True

    # ─── 9. Claude/provider branch specific knobs ───
    plugin_dirs: tuple[str, ...] = field(default_factory=tuple)
    disallowed_tools: tuple[str, ...] = field(default_factory=tuple)
    # #641: one-line description of this CLI's native subagent tool, pasted
    # into a subagent fan-out task (`assign --shards N` on a non-browser
    # role = ONE pane + N native subagents). Empty = the CLI has no native
    # subagent the cockpit knows of → `shard_fanout.resolve_shard_fanout`
    # falls back to the legacy N-pane fan-out for that provider.
    native_subagent_hint: str = ""
    # #878: how the LEAD on this provider dispatches ONE native subagent for
    # `assign --mode subagent` — the tool + agent-type spelling its own CLI
    # accepts. The old message said `subagent_type='<role>'`, which no CLI
    # has (Claude Code's Agent tool knows general-purpose/Explore/Plan, not
    # 'reviewer'); the capsule defines the role, the dispatcher only needs a
    # type that exists. Empty = no native subagent (cursor) → the Lead runs
    # the capsule itself; see `subagent_dispatch_hint`.
    native_subagent_dispatch: str = ""
    model_flag: str | None = None
    # #1036: env var holding inline JSON config whose top-level ``model`` key
    # selects the model. When set, the interactive pane gets its model there
    # and `model_flag` is NOT put on its argv (it still marks "this provider
    # has per-role models" and is what one-shot subcommands take).
    model_config_env: str | None = None
    # #1056: regex a model id must fully match for this CLI to resolve it
    # (opencode: `provider/model`). An id that does not is not passed at all.
    model_id_pattern: str | None = None
    # #1056: argv that depends on the CLI version installed on this machine,
    # resolved at spawn (opencode 2.x: a private server per pane).
    runtime_argv: Callable[[], list[str]] | None = None
    tools_flag: str | None = None
    autocompact_flag: str | None = None
    # Slash command the idle-compact watchdog types to compact this CLI's
    # conversation (orchestrator._check_proactive_compact). None = no manual
    # command confirmed live, so the watchdog leaves the pane alone. Probed
    # 2026-10-07: claude/codex/opencode `/compact` work; agy 1.3.1 answers
    # "Unknown command" to /compact and /compress (it only self-compacts at
    # its own threshold); cursor not verified (CLI not installed).
    compact_command: str | None = None
    # Most CLIs accept effort as a regular ``flag value`` pair. Codex instead
    # exposes it through its generic config override:
    # ``-c model_reasoning_effort=<level>``. When effort_config_key is set,
    # spawn_engine prefixes the effort value with ``<key>=`` before passing it
    # to effort_flag. A provider with effort_flag=None receives no effort arg.
    effort_flag: str | None = None
    effort_config_key: str | None = None
    # Effort levels this provider's CLI actually accepts via effort_flag, in
    # UI-display order (lowest→highest). Single source of truth for the
    # Settings "Providers & Roles" per-role Effort dropdown (settings_window.py)
    # and the spawn-time resolver (spawn_engine.py) — neither hardcodes a
    # list. Empty for any provider with effort_flag=None (unsupported) and
    # for providers whose accepted levels are not yet confirmed from the
    # CLI's own --help/docs (see each spec's own note below).
    effort_levels: tuple[str, ...] = ()
    fallback_model_flag: str | None = None
    settings_flag: str | None = None
    task_notice_preamble: str | None = None

    # ─── 10. Read-side coupling capability flags ───
    produces_jsonl_transcript: bool = False
    supports_token_meter: bool = False
    supports_remote_history: bool = False
    supports_lead_questions: bool = False
    # Human-readable evidence for an explicit provider gap.  `takkub doctor`
    # includes this beside the capability matrix instead of silently treating
    # every unsupported question picker as equivalent.
    lead_question_gap: str | None = None

    # ─── 11. Generic non-claude spawn-branch knobs (#103 Phase 1) ───
    # These three encode the ONLY real divergences between the old
    # hand-written gemini/codex branches in spawn_engine.py, so the generic
    # spec-driven branch can replace both without behavior change.
    #
    # prepend_bin_dir_to_path — put the discovered binary's own directory on
    # the pane PATH (gemini: the Antigravity installer doesn't reliably
    # register agy on PATH, and agy shells out to itself / companion tools).
    prepend_bin_dir_to_path: bool = False
    # auto_trust — drive the provider's first-boot trust/onboarding prompt
    # after attach (gemini/codex; shell never, claude has its own inline path).
    auto_trust: bool = False
    # early_exit_watch — wire `_on_codex_exit`-style early-crash detection
    # (stamps codex_spawn_ts) instead of the stale-guarded `_on_session_exit`.
    early_exit_watch: bool = False

    # ─── 12. Project/session scoping (opt-in per provider, #132) ───
    # A CLI whose own conversation history isn't already keyed by cwd (agy
    # dumps everything into one shared pseudo-project without this) can plug
    # in a resolver here instead of spawn_engine.py hardcoding its name.
    # project_scope_flag     — argv flag that takes an existing scope/project
    #                          id as its value (None = provider not wired).
    # project_scope_resolver — cwd -> existing scope id, or None when nothing
    #                          matches. Lazy-imports its helper module inside
    #                          the call, mirroring custom_discovery_fn above,
    #                          so this stays a pure data layer.
    # project_scope_new_flag — fallback flag to request a fresh scope id when
    #                          the resolver finds no match (None = provider
    #                          has no such flag; scope arg is simply omitted).
    project_scope_flag: str | None = None
    project_scope_resolver: Callable[[str], str | None] | None = None
    project_scope_new_flag: str | None = None

    # ─── 13. Auth-failure detection (#248/#247 round 2) ───
    # Lower-case substrings that unambiguously mean "this provider's CLI is
    # NOT authenticated" when seen on the pane's footer region (_ready_region
    # — same scope as ready_hard_blockers, so conversation body text quoting
    # one of these can't poison the verdict). Checked instantly — no grace
    # period — via pty_session.PtySession.auth_failure_reason(), which ALSO
    # ORs in provider_spec.GENERIC_AUTH_ERROR_MARKERS below for every
    # provider. Empty here means no provider-specific text has been
    # confirmed yet; the generic table is the only signal until a real
    # failure screen is observed and captured (never guess a marker from a
    # provider's docs alone — a wrong guess either silently matches
    # conversation text or never fires).
    auth_error_markers: tuple[str, ...] = field(default_factory=tuple)
    # Markers that mean "still going through an auth/account-verification
    # step" — legitimately shown for the first few seconds of a normal cold
    # boot, so unlike auth_error_markers these are NOT an instant failure
    # signal. auth_failure_reason() only treats one of these as a failure
    # once the screen has been static (seconds_since_output(), the
    # spinner-normalized content-change clock — see pty_session.py's
    # #248/#247 module note) for AUTH_TRANSIENT_GRACE_SEC — i.e. "still
    # animating a spinner next to this text" reads as normal boot, "frozen
    # on this text" reads as stuck. gemini/agy is the confirmed case (#247:
    # observed hanging on "Signing in..." indefinitely); reuses the exact
    # text already in gemini_spec.ready_hard_blockers below by design (same
    # underlying CLI state, different question — "is it ready" vs "is it
    # stuck").
    auth_transient_markers: tuple[str, ...] = field(default_factory=tuple)
    # Markers that mean the provider's OWN backend is running an
    # account/eligibility check unrelated to login credentials — re-running
    # sign-in fixes nothing, unlike auth_transient_markers above (#346).
    # Distinguished from that field because the two need different Lead
    # wording: "please sign in again" is actionable by the user right now,
    # "we're still verifying your account, try again shortly" is not — the
    # only real remedies are wait-and-retry or switching provider. Same
    # grace-gating shape (seconds_since_output() >= AUTH_TRANSIENT_GRACE_SEC
    # via pty_session.PtySession.account_pending_reason()) so a normal
    # redrawing spinner next to this text still reads as ordinary boot.
    # gemini/agy's "Verifying your account..." is the confirmed case (#346:
    # a live-captured screen showed this banner frozen indefinitely, which a
    # since-fixed ready-marker bug — see gemini_spec.ready_rules comment —
    # was misreading as a normal idle composer and blind-delivering into).
    # No other provider has a confirmed account-verification-gate screen as
    # of this round (checked: claude/codex/opencode/cursor have no
    # auth_error_markers/auth_transient_markers entries either — nothing to
    # migrate; a provider's auth_error_markers (e.g. "send /login to login") is a genuine
    # instant login failure, not an account-pending gate, so it stays where
    # it is) — empty here until a real screen is observed for that provider,
    # never guessed from docs alone.
    account_pending_markers: tuple[str, ...] = field(default_factory=tuple)
    # #404: seconds `lead_inbox._send_when_ready` must see this provider
    # continuously at its ready prompt (no account_pending_markers hit
    # resetting the streak) before the FIRST task delivery after a fresh
    # spawn/respawn is allowed to paste. Distinct from
    # `account_pending_markers`/`account_pending_reason()` above — that gate
    # only fires once a real screen-text match is CONFIRMED; this is a blind
    # time buffer for the case those two rounds (#126/#346/#363) already
    # tried and still didn't fully cover: gemini/agy's composer reads READY
    # (`is_at_ready_prompt()` correctly True — nothing wrong with that
    # classifier) before backend account-eligibility verification has
    # actually settled, so a delivery landing in that window pastes straight
    # onto "Verifying your account... Please try again shortly." and the
    # task is silently dropped (real user report 2026-08-26, Antigravity CLI
    # 1.1.21 / Gemini 3.7 Flash — pane title showed the delivery header while
    # the screen still showed the verifying banner). 0 = no extra wait,
    # unchanged behavior (every provider except the one below). Read through
    # `post_boot_settle_s_for()`, which layers a per-provider env override on
    # top so this can be tuned without a code change.
    post_boot_settle_s: float = 0.0

    # (2026-08-27, codex "Starting MCP servers (0/3)" stall) seconds after the
    # pane's session came up that a delivery may paste+submit the task EVEN
    # THOUGH the screen still shows this provider's MCP boot splash. 0 = never
    # (unchanged: wait for the boot marker to clear, then the ready prompt).
    #
    # Why a provider needs this at all — root-caused live on the dev cockpit
    # 2026-08-27 (dev codex-cli 0.150.1, pywinpty ConPTY): codex's own log DB
    # (`CODEX_HOME/logs_2.sqlite`) proves every injected MCP server answers
    # `initialize` and all `mcpServer/startupStatus/updated` events fire
    # within ~2-3s of spawn, yet the TUI keeps painting "Starting MCP servers
    # (0/3): … (0s • esc to interrupt)" — its elapsed counter frozen — and
    # emits no ready prompt until EITHER any input reaches the pane (a single
    # `takkub send` keystroke at +30s flipped it to "Working" instantly, the
    # text landing in the composer and running) OR ~110s pass on its own.
    # Standalone reproductions outside the cockpit (same argv, env, cwd,
    # ConPTY backend, early resizes, DA/focus answers) never stall, so the
    # trigger is still unattributed; what IS proven is that the composer is
    # live behind the splash and accepts a task. Pasting after a short
    # settle therefore turns a 90-110s dead wait (and the blind-paste health
    # note it ends in) into a normal delivery. Pairs with, and does not
    # replace, the BOOT_STALL_GRACE/ceiling escalations — if the paste is
    # NOT accepted (cold `npx` cache still genuinely starting, #407) the
    # ordinary acceptance verification / re-deliver path (#404) still runs.
    # Read through `boot_splash_paste_after_s_for()` (env override).
    boot_splash_paste_after_s: float = 0.0

    # ─── 14. Close-time scaffolding filter (#272) ───
    # Process names (matched case-insensitively, `.exe` suffix ignored so one
    # entry covers both Windows and POSIX) that are THIS provider's own
    # CLI-launcher/runtime children — always present under a live pane's pid
    # right before close, never evidence of real unfinished work by
    # themselves. orchestrator._warn_if_live_children (#234) subtracts these
    # (plus the Windows-universal ConPTY baseline in
    # GENERIC_SCAFFOLDING_PROCESS_NAMES_WIN32 below) before deciding whether
    # to warn Lead, so a pane closing with only its own npm/uv shim tree left
    # standing stays silent instead of firing a warning with zero new
    # information (#272: was 100% of closes before this field existed).
    # Empty = no provider-specific scaffolding confirmed yet; the Windows
    # baseline still applies.
    scaffolding_process_names: tuple[str, ...] = field(default_factory=tuple)

    # ─── 15. Boot-stall diagnostic (#273) ───
    # Argv (relative to the discovered binary, via custom_discovery_fn) for a
    # quick, one-shot, non-interactive health-check command this CLI ships —
    # one that prints its OWN real config error on a single line instead of
    # cockpit only ever being able to say the generic "ค้างอยู่ที่ boot phase".
    # Real incident (#273): codex's actual failure was `Error: failed to
    # load bootstrap configuration / Caused by: invalid transport in ...`,
    # fully diagnosable via `codex mcp list` in under a second — but cockpit
    # had no way to surface it, costing ~40 minutes of manual guessing.
    # Run ASYNC (QProcess, never blocking the Qt main thread — mirrors
    # `Orchestrator._check_uncommitted_async`) by
    # `lead_inbox._run_boot_diagnostic_async`, fired once per boot-stall
    # notice, best-effort: a missing/timed-out/errored diagnostic just means
    # no follow-up appears — the original generic notice always still fires
    # unchanged. None = no such command confirmed for this provider yet
    # (never guess one from docs alone — a wrong argv could itself hang or,
    # worse, mutate state).
    boot_diagnostic_argv: tuple[str, ...] | None = None

    # ─── 16. Core V2 provider/account/routing vocabulary (Phase 3, epic #309) ───
    # REUSE_VS_REWRITE_MATRIX.md §2: "EXTEND — เติม transport/auth kinds/
    # adapter id/compatibility range". All four are additive with safe
    # defaults reproducing today's implicit reality (every registered
    # provider is a PTY-driven CLI with an unconfirmed auth story) — no
    # existing PROVIDER_REGISTRY entry needs to change, and nothing reads
    # these yet outside `core.providers`/`core.contracts.provider_adapter`.
    # transport      — how the cockpit talks to this CLI. Every current
    #                  provider is "cli" (PTY-driven interactive process);
    #                  "rest"/"openai_compatible"/"local" are placeholders
    #                  for a future non-PTY adapter (plan §1 module tree).
    transport: str = "cli"
    # auth_kinds     — credential mechanism(s) this provider's CLI uses,
    #                  informational only (doctor/Settings display) until a
    #                  SecretManager backend keys off it. Empty = not yet
    #                  confirmed (never guess — same policy as
    #                  auth_error_markers above).
    auth_kinds: tuple[str, ...] = field(default_factory=tuple)
    # adapter_id     — key `core.providers.registry.adapter_for()` uses to
    #                  pick a `ProviderAdapter` implementation. Defaults to
    #                  the provider's own `name` (1:1 today); only a future
    #                  provider that shares an adapter with another one
    #                  (e.g. two OpenAI-compatible backends) would override.
    adapter_id: str = ""
    # compat_range   — CLI version range this spec's fields were captured
    #                  against, `"<min>,<max-exclusive>"` (empty max = no
    #                  known ceiling). Empty = not yet tracked (doctor's
    #                  existing per-provider version check is the source of
    #                  truth until this is wired — see D3 schema-drift
    #                  lesson in docs/v2/CURRENT_ARCHITECTURE_AUDIT.md).
    compat_range: str = ""

    # ─── 17. Quota/usage-limit detection (#301) ───
    # Lower-case substrings that unambiguously mean "this provider just hit
    # its account-level quota/rate/usage limit" when seen anywhere on the
    # pane's screen — same REACHED-STATE-only discipline as
    # auth_error_markers above (never a bare topic word: the claude Fable-5
    # promo banner false-positived on the bare word "usage limit" while only
    # talking about limits hypothetically — see GENERIC_QUOTA_MARKERS below).
    # Checked by PtySession.rate_limit_reset_at()/quota_stall_marker() via
    # quota_markers_for(), which adds the legacy Claude marker table only for
    # Claude. Empty here means no provider-specific wording has been
    # confirmed yet — never guess a marker from a provider's docs alone (a
    # wrong guess either matches ordinary conversation text or never fires).
    quota_markers: tuple[str, ...] = field(default_factory=tuple)

    # ─── 18. In-session feedback/survey prompt detection (#509) ───
    # Substrings that unambiguously mean "this provider's CLI is presenting an
    # interactive feedback/survey prompt" (e.g. Antigravity/agy's "How's the
    # CLI experience so far? [1] Good [2] Fine [3] Bad [0] Skip"). When seen,
    # the orchestrator/spawn/delivery logic automatically skips it by sending
    # feedback_prompt_skip_key so the pane cannot stall waiting for input.
    feedback_prompt_markers: tuple[str, ...] = field(default_factory=tuple)
    feedback_prompt_skip_key: str = "0\r"
    auto_skip_feedback: bool = False


# ── binary discovery wrappers ────────────────────────────────────────────────
# Each does its `from .<helper> import find_*` INSIDE the call (not at module
# scope) so a test monkeypatching e.g. `agent_takkub.codex_helper.find_codex_executable`
# still takes effect — the import re-reads the module's current attribute at
# call time instead of binding a stale reference at spec-construction time.
# Mirrors the lazy-import pattern provider_config._provider_available already
# used pre-refactor.
def _discover_claude() -> str | None:
    from .config import find_claude_executable

    return find_claude_executable()


def _discover_codex() -> str | None:
    from .codex_helper import find_codex_executable

    return find_codex_executable()


def _discover_gemini() -> str | None:
    from .gemini_helper import find_agy_executable

    return find_agy_executable()


def _resolve_gemini_project_id(cwd: str) -> str | None:
    from .gemini_helper import resolve_agy_project_id

    return resolve_agy_project_id(cwd)


def _discover_opencode() -> str | None:
    """Discovery for opencode CLI."""
    from .opencode_helper import find_opencode_executable

    return find_opencode_executable()


def _opencode_runtime_argv() -> list[str]:
    from .opencode_helper import private_server_argv

    return private_server_argv()


def _discover_cursor() -> str | None:
    """PATH lookup for the Cursor CLI, canonical name first.

    ``cursor-agent`` is the name Cursor's own install/parameter docs use, so it
    is tried before the bare ``agent`` alias — ``agent`` is generic enough that
    an unrelated program of that name can sit earlier on PATH and be mistaken
    for Cursor. Preferring the canonical name makes that misidentification much
    less likely (a full ``--version`` identity probe is still the real fix and
    is tracked as a follow-up).
    """
    import shutil

    for name in ("cursor-agent", "cursor-agent.exe", "agent", "agent.exe"):
        found = shutil.which(name)
        if found:
            return found
    return None


# Baseline set of built-in tools known to Claude Code CLI (#581).
CLAUDE_DEFAULT_BUILTIN_TOOLS: tuple[str, ...] = (
    "Bash",
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "PowerShell",
    "Skill",
    "WebFetch",
    "WebSearch",
    "AskUserQuestion",
    "EnterPlanMode",
    "ExitPlanMode",
    "BashOutput",
    "KillShell",
    "MultiEdit",
    "NotebookEdit",
    "SlashCommand",
    # #641: Claude Code renamed the subagent tool Task → Agent (2.1.268 ships
    # only `AgentInput`). Cut from the teammate allowlist below like before —
    # an ordinary teammate pane must not fan out; only a subagent fan-out
    # pane appends "Agent" at spawn (spawn_engine._fanout_tool_lists).
    # Verified live on 2.1.268: `--tools <teammate list>` → the model reports
    # the subagent tool blocked; the same list plus "Agent" → it dispatches.
    "Agent",
    "TodoWrite",
    "TaskCreate",
    "TaskGet",
    "TaskList",
    "TaskUpdate",
    "TaskStop",
    "TaskOutput",
    "ScheduleWakeup",
    "Monitor",
    "REPL",
    "JavaScript",
    # ⚠ DO NOT REMOVE — ToolSearch is what keeps deferred tool schemas OUT of
    # the prompt, so it PAYS FOR ITSELF many times over instead of costing.
    # Measured 2026-09-12 with this exact list: 33,779 tokens with it, 46,503
    # without — a 12.7k swing, and the without-it number is 7.8k WORSE than
    # passing no --tools flag at all (38,661). It looks like a rarely-called
    # tool in usage stats (188 calls in 14 days), which is exactly how someone
    # talks themselves into cutting it; the call count is irrelevant, its
    # presence in the allowlist is what enables deferral.
    # Pinned by tests/test_teammate_builtin_tools.py.
    "ToolSearch",
    "SendUserMessage",
    "SendUserFile",
    "SendFeedback",
    "Artifact",
    "ListAgents",
    "SendMessage",
    "PushNotification",
    # Seen in real sessions on Claude Code 2.1.346 (doctor tools_drift).
    "ReadNotifications",
)

# Tools hard-cut in Phase 1 (#581): never called in 14 days / 685 sessions /
# 70,104 tool calls, so cutting them cannot break a workflow that exists today.
#
# Measured saving is ~4.9k tok/turn, not the ~11k quoted on the issue: that
# figure came from a 9-tool probe, while the list below keeps 30 (including
# ListAgents, SendMessage, PushNotification from real session audits). The single
# most expensive survivor is `Skill` at +6,819 tok on its own (it carries the
# whole skill catalogue), which is why #580 — gating plugin skills per project
# — is the lever that shrinks this budget further, not cutting more tools.
# Probe used: `claude --print --output-format json --tools "<list>"`, summing
# input + cache_creation + cache_read. Floor (`--tools ""`) is 22,850;
# unrestricted baseline is 38,661.
TEAMMATE_CUT_TOOLS: tuple[str, ...] = (
    "BashOutput",
    "ExitPlanMode",
    "KillShell",
    "MultiEdit",
    "NotebookEdit",
    "SlashCommand",
    "Agent",  # was "Task" — Claude Code renamed the subagent tool (#641)
    "TodoWrite",
)

# Where a pane's own auto-compaction kicks in (#582) -- or rather, where it
# DOESN'T any more. None means "never pass `--autocompact`", i.e. every pane
# keeps the CLI's own default window (1M), which is what shipped for the whole
# life of this project before 2.1.2.
#
# History, so nobody re-derives this and re-breaks it. The saving was real on
# paper: across 417 real sessions the average turn already carried a 201k
# prefix and 91.5% of all prefix spend sat in sessions of 151+ turns, every
# token of which is re-read on every later turn, so a 200k window modelled out
# at ~22% of total prefix spend. 2.1.2 shipped that 200k window and the user
# reverted it within the day: panes compacted constantly, in EVERY role, and
# the interruptions made the panes unusable ("compact ไม่ถึง 200k มันทำให้
# สดุดไปหมด", 2026-09-12). Lead was explicitly told to run to 1M, and the
# other roles were put back the same way.
#
# So the lever stays built but stays OFF: `TAKKUB_AUTOCOMPACT=<100000-1000000>`
# still opts a machine in for anyone who wants to experiment. Do NOT give this
# constant a number again without the user asking for it -- the token maths was
# never the disputed part, the interruptions were.
TEAMMATE_AUTOCOMPACT_TOKENS: int | None = None


# Default teammate tools = baseline minus the 8 cut tools.
TEAMMATE_DEFAULT_BUILTIN_TOOLS: tuple[str, ...] = tuple(
    t for t in CLAUDE_DEFAULT_BUILTIN_TOOLS if t not in TEAMMATE_CUT_TOOLS
)


# ── claude ──────────────────────────────────────────────────────────────────
# NOT wired into spawn_engine.py's claude argv builder in Phase 0 (see module
# docstring) — fields below are faithful documentation of spawn_engine.py's
# claude branch (lines ~1439-1651) and pty_session.py's claude ready markers,
# for a future phase to consume without re-deriving them from scratch.
claude_spec = ProviderSpec(
    name="claude",
    busy_steering_supported=True,
    binary_names=["claude", "claude.exe"],  # config.py:542 find_claude_executable
    install_instructions=(
        "Install Anthropic Claude Code via npm: `npm install -g @anthropic-ai/claude-code`"
    ),
    native_skill_dir=".claude/skills",
    custom_discovery_fn=_discover_claude,
    autonomy_flags={"default": ["--dangerously-skip-permissions"]},  # spawn_engine.py:1441
    extra_static_args=["--setting-sources", "project,local"],  # spawn_engine.py:1442-1443
    mcp_config_flag="--mcp-config",  # spawn_engine.py:1566
    strict_mcp_flag="--strict-mcp-config",  # spawn_engine.py:1570
    system_prompt_flag="--append-system-prompt-file",  # spawn_engine.py:1538
    session_id_flag="--session-id",  # spawn_engine.py:1651
    session_resume_flag="--resume",  # spawn_engine.py:1630/1647
    ready_hard_blockers=(
        "trust this folder",
        "do you trust the contents of this directory",
        "press enter to continue",
        "esc to interrupt",
        "esc to cancel",
    ),  # pty_session.py:204-210 (full original 5 — claude is the provider observed
    # showing the folder-trust modal, so it keeps all of them)
    ready_rules=(
        ReadyRule("bypass permissions", True),  # pty_session.py:249
        ReadyRule("shift+tab to cycle", True),  # pty_session.py:250
    ),  # WIRED in Phase 0 — see provider_spec.READY_RULES compat concat below
    ready_wait_ms=45_000,  # lead_inbox.py:426 default (claude keeps it; not degraded)
    # #587 C2: "Press up to edit queued messages" — live capture of an idle
    # Lead pane whose footer still showed "esc to interrupt" with no
    # background work backing it (see ready_blocker_neutralizers' own
    # docstring on ProviderSpec).
    ready_blocker_neutralizers=("press up to edit queued messages",),
    context_strategy="append_system_prompt_file",
    cheatsheet_filename="CLAUDE.md",
    inline_learned_notes=True,
    use_file_guards=True,
    mcp_adapter_variant="strict",
    supports_browser_profiles=True,
    paste_threshold=200,  # orchestrator_text.py:112 BRACKETED_PASTE_THRESHOLD
    enter_delay_base_ms=800,  # orchestrator_text.py:152 _PASTE_ENTER_DELAY_MS
    enter_delay_per_kb_ms=150,  # orchestrator_text.py:158 _PASTE_PER_KB_DELAY_MS
    enter_delay_max_ms=3000,  # orchestrator_text.py:159 _PASTE_MAX_ENTER_DELAY_MS
    input_swallow_recovery=True,
    multiline_newline_seq="\x1b\r",  # Ink TUI: bare ESC is a no-op, so ESC+CR
    # inserts a newline instead of submitting (#149).
    handles_osc_color_reply=True,  # Ink parses the OSC 10/11 color reply cleanly
    supports_mirror=True,
    supports_resume=True,
    supports_slash_commands=True,
    supports_hooks=True,
    supports_auto_memory=True,  # /memory → projects/<dir>/memory/ (#687)
    plugin_dirs=("TAKKUB_EXTRA_PLUGINS",),  # spawn_engine.py:1529-1536 (env var name)
    # Claude Code renamed its subagent tool Task → Agent (2.1.268 ships only
    # `AgentInput` in sdk-tools.d.ts). Probed on 2.1.268 (#641): the permission
    # matcher still honours "Task" as an alias, so the old value was not
    # broken — but the tool's real name is what the fan-out allowlist has to
    # add back (`_fanout_tool_lists`), so both halves now use one spelling.
    disallowed_tools=("Agent",),  # spawn_engine._teammate_disallowed_tools() default
    native_subagent_hint=(
        "Agent tool — เรียกหลายตัวในเทิร์นเดียว (หรือ run_in_background=true) "
        'ไม่ใช้ subagent_type="fork" (fork copy context แม่ทั้งก้อน)'
    ),
    # Claude Code's Agent tool lists claude/general-purpose/Explore/Plan/...
    # — never a cockpit role name (#878, probed 2026-10-15).
    native_subagent_dispatch=(
        "the Agent tool with subagent_type='general-purpose' "
        "(no per-role agent type exists — the capsule defines the role)"
    ),
    tools_flag="--tools",  # #581 Phase 1: teammate built-in tool schema filtering
    autocompact_flag="--autocompact",  # #582: compact at 200k instead of ~1M
    compact_command="/compact",  # live 2.1.292: compact_boundary 50k → 4k
    # (AskUserQuestion is a SECOND, separate --disallowed-tools flag at
    # spawn_engine.py:1594-1608 — not collapsed into this one field in Phase 0)
    model_flag="--model",  # spawn_engine.py:1483
    effort_flag="--effort",  # spawn_engine.py:1486
    effort_levels=("low", "medium", "high", "xhigh", "max"),  # claude CLI's
    # documented --effort levels (matches the Claude Code agent()-tool effort
    # tiers already surfaced to this session — see the Workflow tool's own
    # opts.effort schema, same CLI underneath).
    fallback_model_flag="--fallback-model",  # spawn_engine.py:1500
    settings_flag="--settings",  # spawn_engine.py:1456
    task_notice_preamble=None,
    produces_jsonl_transcript=True,
    supports_token_meter=True,
    supports_remote_history=True,
    supports_lead_questions=True,
    # ⚠ NOT yet verified against a real claude auth-failure screen (#248/#247
    # round 2) — claude's own login flow runs mostly outside the pane (see
    # doctor.check_claude's credential-file check), so no confirmed in-pane
    # error text exists to list here. GENERIC_AUTH_ERROR_MARKERS is the only
    # signal for this provider until one is observed.
    auth_error_markers=(),
    # #308 mitigation task's own reference table ("claude: 'Running…'/tool
    # spinner") — claude's Ink TUI prints an ellipsis-suffixed status line
    # while a tool call is in flight. ⚠ Not yet confirmed against a captured
    # hang transcript the way gemini's marker below is (#308's own incident
    # was a gemini pane) — a wrong string here only costs a missed detection,
    # never a false one (still gated behind TOOL_STUCK_TIMEOUT_SEC + no other
    # content change), so it stays populated pending real-incident proof
    # rather than left empty like an unconfirmed auth marker would be.
    tool_running_markers=("running…", "running..."),
    # config.py's find_claude_executable() deliberately prefers the real
    # claude.exe over the claude.cmd npm shim specifically to avoid the
    # visible cmd.exe console window (see that function's own docstring) —
    # but claude.exe itself still runs on a bundled node runtime, so a plain
    # `node` child is the one scaffolding process actually confirmed under
    # it (#272).
    #
    # #619: the CLI's own process (claude.exe / claude) stands in this pane's
    # tree at every close BY CONSTRUCTION — a done pane auto-closes 2.5 s
    # after `takkub done` while the CLI that ran the whole turn is still
    # there, the exact self-reference #286 already documents for `takkub`
    # itself. Anything else would warn "about to be killed" on EVERY done.
    # Both spellings listed though normalize_process_name strips ".exe", so
    # the list is self-documenting.
    scaffolding_process_names=(
        "node.exe",
        "node",
        "claude.exe",
        "claude",
    ),
)


# ── codex ────────────────────────────────────────────────────────────────────
# WIRED in Phase 0: autonomy_flags + install_instructions feed spawn_engine.py's
# codex branch; ready_hard_blockers/ready_rules feed pty_session.py's compat
# concat; task_notice_preamble feeds orchestrator_text.py's codex task rewrite.
codex_spec = ProviderSpec(
    name="codex",
    busy_steering_supported=True,
    binary_names=["codex", "codex.cmd", "codex.bat"],
    # codex 0.154: `multi_agent` feature = stable/on by default; tools
    # spawn_agent / wait_agent / send_input / close_agent / list_agents
    # (verified by grepping the shipped codex.exe, 2026-09-16).
    native_subagent_hint=(
        "spawn_agent ทีละตัวจนครบ แล้ว wait_agent รวมผล (multi_agent เปิดอยู่แล้วใน codex 0.154)"
    ),
    native_subagent_dispatch="spawn_agent (then wait_agent for its result)",
    install_instructions=(
        "codex binary not on PATH. Install with "
        "`npm install -g @openai/codex`, then run `codex login` once."
    ),  # spawn_engine.py:1097-1100 (byte-identical to codex_helper.py:69-72)
    install_command=["npm", "install", "-g", "@openai/codex"],
    post_install_note="run `codex login` once to sign in",
    custom_discovery_fn=_discover_codex,
    # `--disable apps` (#283): codex's own built-in `codex_apps` MCP (feature
    # flag `apps`, stable and ON by default) takes minutes to boot AND paints
    # "esc to interrupt" in the status bar the whole time — while its composer
    # is already accepting input. That string is this spec's own
    # `ready_hard_blockers`, so the cockpit reads the pane as busy and refuses
    # to deliver until the delivery times out. Measured on the reporter's
    # machine, same task, same box:
    #
    #     apps ON  → pane reaches ready 342s / 388s (2 trials); task NEVER
    #                delivered (boot-timeout every round)
    #     apps OFF → ready 0s; task delivered in 1s; work starts immediately
    #
    # This is not something the cockpit can route around from the outside:
    # `codex_apps` is internal to codex, so removing it from the injected
    # `shared-mcp-*.json` does nothing. Disabling the feature at spawn is the
    # only lever, and it is session-scoped — `~/.codex/config.toml` is never
    # touched, matching the same rule `mcp_adapter_variant="session_override"`
    # already follows for MCP config.
    autonomy_flags={
        # #990: `check_for_update_on_startup=false` — codex's "Update
        # available → 1. Update now" menu took the task-delivery Enter, ran
        # `npm install -g`, printed "restart Codex" and exited before reading
        # the task. Session-scoped; the user's config.toml is untouched. Key
        # confirmed present in the codex-cli 0.166.0 binary.
        "win32": [
            "--dangerously-bypass-approvals-and-sandbox",
            "--disable",
            "apps",
            "-c",
            "check_for_update_on_startup=false",
        ],  # spawn_engine.py:1140-1143
        "default": [
            "--ask-for-approval",
            "never",
            "-s",
            "workspace-write",
            "-c",
            "sandbox_workspace_write.network_access=true",
            "--disable",
            "apps",
            "-c",
            "check_for_update_on_startup=false",
        ],  # spawn_engine.py:1144-1153
    },
    # GAP (CLI 0.145.0 --help, checked 2026-07-24): only positional [PROMPT];
    # no file-backed append-system-prompt option. Keep task pointer delivery.
    system_prompt_flag=None,
    # GAP (#103, #581): no tool allowlist flag (like claude's --tools).
    tools_flag=None,
    # GAP (#103, #582): no auto-compact window flag (like claude's --autocompact).
    autocompact_flag=None,
    # Documented + already driven by the Lead cached-input policy (#775);
    # prod rollouts record `compacted` items after it (2026-09-29).
    compact_command="/compact",
    ready_hard_blockers=("esc to interrupt", "esc to cancel"),  # pty_session.py:208-209
    ready_rules=(
        # Current-code truth (post-#99 fix): the banner-alone rule
        # ("openai codex (v", True) that an earlier design draft listed was
        # deliberately REMOVED by issue #99 (see pty_session.py's #99 comment
        # by the old _READY_RULES) and must NOT come back — the banner paints
        # before codex finishes auto-booting its MCP servers, so treating it
        # alone as ready raced task delivery into a still-busy composer.
        ReadyRule("update available!", False),  # pty_session.py:225
        ReadyRule("fast off", True),  # pty_session.py:247
        ReadyRule("fast on", True),  # pty_session.py:248
        ReadyRule("% left", True),  # model context/quota status bar on accounts without Fast mode
        ReadyRule("? for help", True),
        ReadyRule("ask codex", True),
    ),
    # #738: both markers are real codex 0.15x screen captures, not guesses.
    #   "working ("           — the turn's own status line, "• Working (1s • esc
    #                          to interrupt)", from a live 0.157.1 pane
    #                          (2026-09-26). It renders ~8 rows ABOVE the last
    #                          painted row, so it is only visible to
    #                          `shows_busy_marker`'s taller window
    #                          (_BUSY_MARKER_TAIL_ROWS) — under the old
    #                          `_ready_region` scan this marker could never fire
    #                          and a working codex pane read idle.
    #   "tab to queue message" — codex's composer status row while a turn runs
    #                          with a draft in the box, from the real footers in
    #                          runtime/events.log (2026-09-24 13:44:02 codex,
    #                          14:50:57 lead). It sits INSIDE the ready window,
    #                          so this one is caught by any scan width; it is the
    #                          signal that survives a narrow terminal.
    # Kept lowercase (the region is lowercased before matching).
    busy_markers=("working (", "tab to queue message"),
    trust_argv=_codex_trust_argv,
    # #271: 90s was set before codex grew the `code_mode`/`codex_apps`
    # feature — measured cold-boot on real hardware now runs 90-150s EVERY
    # spawn (4/4 trials, 2026-08-16), so the old window routinely expired
    # mid-boot. 180s covers the observed spread with margin; the
    # shows_startup_marker() guard in lead_inbox.py's _check() (#271) is the
    # actual blind-paste backstop, this just keeps the common case from
    # relying on that extension at all.
    ready_wait_ms=180_000,  # lead_inbox.py:434-435 (cold-boot + MCP-boot allowance)
    # Composer is live behind the "Starting MCP servers (n/N)" splash while the
    # TUI sits frozen on it (see ProviderSpec.boot_splash_paste_after_s):
    # paste the task 10s after the session is up instead of waiting ~110s.
    # 10s sits in the user-directed 5-10s settle band (same band as gemini's
    # #404 window) — enough for a warm-cache MCP boot (measured 2-7s for
    # playwright/chrome-devtools/graft) to have genuinely finished.
    boot_splash_paste_after_s=10.0,
    # codex >= 0.157 discovers $CODEX_HOME/skills/<name>/SKILL.md natively
    # (auto-trigger; `.system` is codex's own bundle — never overwritten).
    native_skill_dir="skills",
    native_skill_home_var="CODEX_HOME",
    context_strategy="agents_md_file",
    cheatsheet_filename="AGENTS.md",
    # Verified live on codex-cli 0.164 (2026-11-02): `-c developer_instructions`
    # reaches the model; 15k chars of multi-line Thai/quotes survive argv.
    instruction_channel="codex_developer_instructions",
    inline_learned_notes=False,
    use_file_guards=False,
    mcp_adapter_variant="session_override",  # issue #100 — native `-c mcp_servers.<name>.<key>=…`
    # dotted overrides, wired per-pane in spawn_engine.py via mcp_bridge.py.
    # Additive/session-scoped only — never touches ~/.codex/config.toml
    # (confirmed empirically against codex-cli 0.144.1, 2026-07-11).
    supports_browser_profiles=False,
    paste_threshold=200,  # orchestrator_text.py:112 (shared/uniform — Phase 0 behavior-neutral)
    enter_delay_base_ms=800,  # orchestrator_text.py:152 (kept uniform — review action item 2-C:
    enter_delay_per_kb_ms=150,  # do NOT tune codex lower than claude in Phase 0, it would
    enter_delay_max_ms=3000,  # regress the #99 enter-swallow fix. Tuning is a separate change.)
    input_swallow_recovery=True,  # review action item 2-D: keep True (self-heal stays active)
    # #721: while a codex turn is running, Enter does NOT submit the composer —
    # it just leaves the typed draft sitting there and the ready-footer takes
    # over when the turn ends, so send() would mis-report "delivered". Codex
    # instead shows the footer hint "tab to queue message" while busy; pressing
    # Tab queues the draft and it submits when the turn ends, then "Queued
    # follow-up inputs" / "Messages to be submitted" appears above the input
    # line. All confirmed live on codex-cli 0.156 (2026-09-24, the #721
    # incident). #809, re-probed live on 0.160 (2026-10-06): Enter mid-turn
    # now STEERS — "Messages to be submitted after next tool call", applied
    # inside the running turn — while Tab still waits for the turn to end;
    # task corrections and human instructions use Enter on every retry
    # (steer=True, #841); automatic notices may use Tab. The strings below are lowercase because
    # PtySession._ready_region() normalizes the screen to lowercase before
    # matching.
    busy_queue_marker="tab to queue message",
    busy_queue_key="\t",
    busy_queue_confirm_markers=(
        "queued follow-up inputs",
        "messages to be submitted",
        # #843: with several messages queued the header above scrolls out of
        # the 6-row ready window; this hint stays next to the composer
        # (52× in the 2026-10-11 ai-vdo Lead transcript, "shift+← edit …").
        "edit last queued message",
    ),
    # multiline_newline_seq left at default None: codex's ratatui UI treats a
    # bare ESC as interrupt/clear-composer, not a no-op, so ESC+CR would clear
    # the composer and submit an empty line instead of inserting a newline
    # (#149). Shift+Enter on a codex pane falls back to xterm's native '\r'.
    supports_mirror=False,
    # Codex CLI stable contract: ``codex resume <SESSION_ID>``.  The generic
    # provider spawn path appends this subcommand + the UUID selected by the
    # Remote Mobile picker after all global flags, avoiding Codex's cwd-wide
    # native picker entirely.
    supports_resume=True,
    session_resume_flag="resume",
    supports_slash_commands=False,
    supports_hooks=False,
    # #273: confirmed False by a live incident — a codex pane replied
    # "[FAILED] ไม่มี file-read tool ใน pane นี้ จึงเปิด task spec ตามข้อห้าม
    # shell ไม่ได้" when handed a `_task_handoff_pointer` pointer. Codex's
    # tool set is shell/apply_patch only; it has no structured read-file
    # tool distinct from the shell exec the pointer explicitly forbids
    # using on the path (#104). Long tasks fall back to an inline paste for
    # this provider instead (see `_task_handoff_pointer` callers).
    supports_agent_file_read=False,
    # #424: codex has no file-read tool for the pointer handoff, so long
    # tasks are pasted inline — chunked so the composer never sees more than
    # ~300 chars (≈900 bytes of Thai) per write. 300/60ms ≈ 1.5KB in ~0.3s.
    paste_chunk_chars=300,
    paste_chunk_delay_ms=60,
    # #273: `codex mcp list` prints the real config error on one line
    # (confirmed: "Error: failed to load bootstrap configuration / Caused
    # by: invalid transport in ...") when ~/.codex/config.toml's
    # [mcp_servers.*] table is malformed. `codex --help` confirms `mcp list`
    # is read-only (lists configured servers) — safe to run unconditionally.
    #
    # ⚠ #281: it does NOT see the MCPs the cockpit itself injects. Those go in
    # session-scoped as `-c mcp_servers.<name>.<key>=…` (see
    # `mcp_adapter_variant="session_override"` below) and never touch
    # ~/.codex/config.toml, so `mcp list` answers "No MCP servers configured
    # yet" while three of them are visibly loading on screen. A whole session
    # was lost to that answer, concluding codex had no MCPs and disabling an
    # unrelated plugin. When a codex pane hangs at boot, the authoritative
    # source is the pane's own "Starting MCP servers (n/N): …" line — which
    # `PtySession.boot_phase_detail()` now captures — plus the role's
    # runtime/shared-mcp-<role>.json.
    boot_diagnostic_argv=("mcp", "list"),
    task_notice_preamble=(
        "[orchestrator note] อ่านก่อนเริ่มงาน:\n"
        "- กฎ `ห้าม spawn subagent เอง` ใน ROLE prefix ห้าม native child\n"
        "  เว้นแต่ Lead สั่ง task นี้ด้วย `--mode subagent` หรือ task มีบล็อก\n"
        "  `━━ SUBAGENT FAN-OUT N ━━` (#641 — ให้ spawn_agent ตามบล็อกนั้น);\n"
        "  ไม่รวม shell command ที่คุณรันเองในเทอร์มินัลนี้\n"
        "- เมื่อเสร็จงาน ต้อง **รัน shell command** ผ่าน Bash tool:\n"
        '      takkub done "<one-line summary>"\n'
        '  ห้ามพิมพ์ "takkub done" เป็นข้อความตอบในแชท (orchestrator\n'
        "  มองไม่เห็น → Lead ไม่ทราบว่างานเสร็จ → pane idle ตลอด)\n"
        "- review / analysis tasks: save findings ลงไฟล์ docs/ ก่อน\n"
        "  แล้วค่อย `takkub done` (pane auto-close ~2.5s หลัง done)\n"
        "\n"
        "------ task ------\n"
    ),  # WIRED in Phase 0 — byte-identical to the pre-refactor
    # orchestrator_text.py _CODEX_TASK_NOTICE constant, which now sources
    # this field instead of owning the text (single source of truth).
    model_flag="--model",  # verified against the installed binary: `codex --help`
    # documents `-m, --model <MODEL>` for the interactive TUI (and
    # codex_helper.py:118 already passes `--model` to `codex exec`).
    effort_flag="-c",
    effort_config_key="model_reasoning_effort",
    # Codex has no direct --effort option. Its documented session-scoped config
    # override accepts `-c model_reasoning_effort=<low|medium|high>`, so role
    # tier effort can be wired without mutating the user's config.toml.
    effort_levels=("low", "medium", "high"),  # what `model_reasoning_effort` accepts
    # Codex writes structured rollout JSONL under ~/.codex/sessions. Remote
    # consumes only the user/agent messages — `event_msg.item_completed` items
    # on 0.147+, the legacy flat `event_msg.agent_message`/`.user_message` pair
    # below it; tool/reasoning records stay
    # local. The session id in the rollout metadata is also the stable id used
    # by ``codex resume <SESSION_ID>`` and the Remote picker.
    produces_jsonl_transcript=True,
    # #103 (2026-08-31): confirmed real `event_msg.payload.type=="token_count"`
    # rollout events against codex-cli 0.151.0 — see
    # docs/audit/2026-08-31-token-meter-providers.md. token_meter.read_pane_usage
    # dispatches to codex_helper.read_codex_token_usage for this provider.
    supports_token_meter=True,
    supports_remote_history=True,
    # Codex 0.156.1 exposes request_user_input only in Plan mode. Cockpit
    # sessions run the default mode with approval_policy=never and
    # default_mode_request_user_input=false; 801 sampled rollouts contained no
    # request_user_input call. There is therefore no live picker/store record
    # to parse under this configuration (#715).
    supports_lead_questions=False,
    lead_question_gap=(
        "request_user_input is Plan-mode-only; cockpit runs default mode with "
        "approval_policy=never and default_mode_request_user_input=false"
    ),
    auto_trust=True,  # spawn_engine.py codex branch: auto_trust=True
    early_exit_watch=True,  # spawn_engine.py codex branch: codex_exit=True
    # ⚠ NOT yet verified against a real codex auth-failure screen (#248/#247
    # round 2 — #248's report was "spawns and produces zero output", which
    # points at the no-content watchdog, not necessarily a rendered auth
    # error) — no confirmed in-pane error text exists to list here.
    # GENERIC_AUTH_ERROR_MARKERS is the only signal until one is observed.
    auth_error_markers=(),
    # #301: NOT yet verified against a real codex quota banner either — no
    # screenshot/transcript evidence exists yet the way gemini's "Individual
    # quota reached" text below does. Deliberately REACHED-STATE phrasing
    # (never the bare "rate limit"/"usage limit" topic words #301 itself
    # suggested) — a bare topic word is the exact false-positive class
    # GENERIC_QUOTA_MARKERS's own module note documents (claude's Fable-5
    # promo banner). Revise once a real codex limit screen is captured.
    quota_markers=(
        "rate limit reached",
        "you've hit your rate limit",
        "usage limit reached",
        "you have reached your usage limit",
        "hit your usage limit",
    ),
    # #308 mitigation task's own reference table ("codex: 'running command'")
    # — codex's shell-tool call renders this in its ratatui status area.
    # ⚠ Same confidence caveat as claude_spec's tool_running_markers above:
    # not yet confirmed against a captured hang transcript for THIS provider
    # (#308's own incident was a gemini pane) — kept populated because a
    # miss just means a missed detection, never a false stuck report (still
    # gated behind TOOL_STUCK_TIMEOUT_SEC with no other content change).
    tool_running_markers=("running command",),
    # codex is an npm-installed CLI on a node runtime (same shim shape as
    # claude/opencode) plus its own `code_mode`/`codex_apps` sandbox host
    # process — both confirmed always-present under a live codex pane at
    # close time, not evidence of unfinished work (#272).
    #
    # #286: PowerShell is codex's shell-tool host on Windows and it outlives
    # the individual command, so it is standing under the pane at every
    # close. Evidence (prod events.log, 2026-08-17): all 10 codex-pane closes
    # that day fired `close_kills_live_children` with exactly
    # `count: 1, names: ["pwsh.exe"]` — a constant, across tasks as unrelated
    # as a pg_dump, a full test suite and a frontend build, where genuinely
    # unfinished work would vary. The day before, `pwsh.exe` appears paired
    # with `codex-code-mode-host.exe` on every codex close; once #283's
    # `--disable apps` removed the host from that same tree, `pwsh.exe` was
    # what remained. `powershell.exe` is listed alongside because
    # spawn_engine's own PowerShell discovery falls back to it when `pwsh` is
    # absent from PATH — a machine without PowerShell 7 must get the same
    # silence, not a warning every close.
    #
    # #619: the CLI's own process (codex.exe / codex) is in this pane's tree
    # at every close by construction (same self-reference as #286/takkub and
    # claude's entry above) — without it, every codex `done` close warned
    # "about to be killed" once psutil enumerates the real EXE (not the .cmd
    # shim that resolves to cmd.exe/node.exe anyway).
    scaffolding_process_names=(
        "node.exe",
        "node",
        "codex-code-mode-host.exe",
        "codex-code-mode-host",
        "pwsh.exe",
        "pwsh",
        "powershell.exe",
        "powershell",
        "codex.exe",
        "codex",
    ),
)


# ── gemini (agy / Antigravity) ────────────────────────────────────────────────
# WIRED in Phase 0: autonomy_flags + install_instructions feed spawn_engine.py's
# gemini branch; ready_hard_blockers/ready_rules feed pty_session.py's compat
# concat.
gemini_spec = ProviderSpec(
    name="gemini",
    busy_steering_supported=False,
    binary_names=["agy", "agy.exe"],
    # agy 1.2.3 ships subagents (run_subagent + custom subagent frontmatter,
    # per `agy changelog`); the fan-out block tells the pane to fall back to
    # sequential work if its build exposes no subagent tool.
    native_subagent_hint="subagent ของ agy (run_subagent) — ถ้า build นี้ไม่มี ให้ทำทีละชิ้นเอง",
    native_subagent_dispatch=(
        "run_subagent (agy) — if this build has no subagent tool, run the capsule yourself"
    ),
    install_instructions=(
        "agy binary not on PATH. Install the Antigravity CLI from "
        "https://antigravity.google/download, then run `agy` once to sign in."
    ),  # spawn_engine.py:1050-1053
    install_command=None,  # GUI installer download only — no package command
    post_install_note="run `agy` once to sign in",
    custom_discovery_fn=_discover_gemini,
    autonomy_flags={"default": ["--dangerously-skip-permissions"]},  # spawn_engine.py:1073
    # GAP (agy 1.1.5 --help, checked 2026-07-24): --prompt-interactive accepts
    # a prompt string, not a system-prompt file. Keep task pointer delivery.
    system_prompt_flag=None,
    # GAP (#103, #581): no tool allowlist flag (like claude's --tools).
    tools_flag=None,
    # GAP (#103, #582): no auto-compact window flag (like claude's --autocompact).
    autocompact_flag=None,
    # GAP: agy 1.3.1 has no manual compact command ("Unknown command" for
    # /compact and /compress, live 2026-10-07). It compacts itself at its own
    # threshold (changelog: "compaction trigger threshold"), so compact_command
    # stays None and the idle watchdog never types into an agy pane.
    ready_hard_blockers=(
        "esc to interrupt",
        "esc to cancel",
        "press enter to continue",
        # agy 1.1.6 can render its idle footer while these startup/account
        # checks are still swallowing submit. Keep task delivery behind the
        # ready gate until the transient check clears (#126).
        "signing in",
        "verifying your account",
        # #509: in-session CLI feedback survey prompt blocks ready until skipped
        "cli experience so far",
    ),  # pty_session.py:205-209 (agy's own trust/account gates observed on first boot)
    ready_rules=(
        ReadyRule("? for shortcuts", True),  # pty_session.py:222 (agy idle footer)
        ReadyRule("type your message or", True),  # pty_session.py:223 (legacy gemini CLI)
        ReadyRule("gemini cli update available!", True),  # pty_session.py:224 (#51)
        # REMOVED (#346): `ReadyRule("please try again shortly", True)` used
        # to live here on the assumption that this phrase means the account
        # check FAILED and dropped back to a normal idle composer. A live
        # incident (2026-08-22) proved that wrong — the CLI can show this
        # exact phrase while genuinely frozen, accepting no input at all.
        # The rule made `is_at_ready_prompt()` return True for that screen,
        # which made the delivery loop blind-paste a task into it (the task
        # was silently lost, later reported as `delivery-uncertain`). See
        # account_pending_markers below for the correct handling of this text.
    ),
    # "thinking..." / "thinking ("  -- kept: the legacy `gemini` CLI's own
    #   thinking line ("Thinking... (esc to cancel, 12s)"), unverified live here
    #   because this machine resolves `gemini` to the agy binary below.
    # "generating..."  -- #738, real agy capture (own PtySession, 110x36,
    #   2026-09-26, agy via find_agy_executable): while a turn runs, agy paints
    #       row21  ⣻  Generating...
    #       row25  esc to cancel                            Gemini 3.8 Flash · high
    #   so "generating..." is the word agy actually uses, and the two
    #   "thinking" markers never fire for it -- the busy probe reported False on
    #   6/6 genuinely-working agy frames. row21 sits ABOVE the 6-row ready
    #   window, so it is only reachable via `_BUSY_MARKER_TAIL_ROWS`; the
    #   trailing ellipsis is matched rather than the bare word so ordinary prose
    #   about "generating" cannot fake a busy pane.
    busy_markers=("thinking...", "thinking (", "generating..."),
    ready_wait_ms=90_000,  # lead_inbox.py:431-435 (agy cold-boot allowance)
    context_strategy="agents_md_file",
    cheatsheet_filename="AGENTS.md",
    # Verified live on agy 1.4.12 TUI (2026-11-02): `--agent <name>` with
    # ~/.gemini/config/agents/<name>/agent.md is obeyed. In the TUI it does NOT
    # keep the default tools — the agent.md must list them (`tools:`, #969,
    # pane_instructions.AGY_AGENT_TOOLS) or the pane has no shell. Removed
    # when the pane closes (pane_instructions.remove_agy_agent).
    instruction_channel="agy_custom_agent",
    inline_learned_notes=False,
    use_file_guards=False,
    mcp_adapter_variant="plugin_import",  # issue #100 — `agy plugin import <path>` DOES bridge
    # MCP servers from a claude-style plugin's `.mcp.json` (confirmed empirically against
    # agy 1.1.1), but stages them into a GLOBAL `~/.gemini/config/plugins/<name>/` registry
    # with no per-session/per-cwd scope — mcp_bridge.py leaves this variant a documented
    # no-op rather than auto-driving a machine-wide side effect on every spawn. Existing
    # global AGY MCP/plugin config can therefore still leak into an explicit-empty Takkub
    # policy; no startup flag that prevents MCP boot is exposed by agy 1.1.6 (#103/#121).
    supports_browser_profiles=False,
    paste_threshold=200,
    enter_delay_base_ms=800,  # kept uniform — see codex_spec note above (review 2-C/2-D)
    enter_delay_per_kb_ms=150,
    enter_delay_max_ms=3000,
    input_swallow_recovery=True,
    # #831: agy queues messages while a turn is running ("Press up to edit queued messages").
    # Submitting with Enter adds it to agy's internal queue; confirming either marker
    # proves the message arrived and avoids repetitive Enter resend bursts.
    busy_queue_marker="press up to edit queued messages",
    busy_queue_key="\r",
    busy_queue_confirm_markers=(
        "queued messages",
        "press up to edit queued messages",
    ),
    multiline_newline_seq="\x1b\r",  # agy is Ink-based like claude — same ESC+CR
    # multiline newline behavior (#149).
    handles_osc_color_reply=True,  # Ink-based like claude — same clean OSC reply parse
    supports_mirror=False,
    supports_resume=True,
    session_resume_flag="--conversation",
    supports_slash_commands=False,
    supports_hooks=False,
    model_flag="--model",  # agy 1.0.5 changelog + confirmed `agy models` subcommand
    # #125 (agy 1.1.6, 2026-07-25): a mismatched --model/--effort pair (e.g.
    # --model gemini-3.1-pro-low --effort high) made agy silently DISCARD the
    # explicit --model and fall back to a different one — full trace in
    # docs/reviews/2026-07-25-125-agy-effort-fallback.md. That regression was
    # why this field was set to None.
    #
    # Fixed upstream, agy 1.1.10 changelog: "Fixed --model and --effort being
    # ignored in interactive sessions and in headless -p runs... Fixed a bare
    # --effort resolving against the default model instead of the model you
    # actually have selected, which could silently move you to a different
    # model." Re-verified live against the installed 1.1.15 binary (review
    # #323 follow-up, 2026-08-20):
    #   agy --model gemini-3.1-pro-low --effort high -p "..."
    #     => exit 1: Error: invalid model selection (--model
    #        "gemini-3.1-pro-low" --effort "high"): --model
    #        gemini-3.1-pro-low conflicts with --effort=high
    #   agy --model gemini-3.1-pro-low --effort low -p "..."   => succeeds
    #   agy --effort high -p "..." (no --model)                 => succeeds
    # A conflicting pair now hard-fails the spawn with an explicit CLI error
    # instead of silently swapping models. Takkub does not itself cross-
    # validate an explicit --model against the resolved tier/assign effort
    # before spawn, so a role pinned to an effort-suffixed gemini model (e.g.
    # "gemini-3.1-pro-low") whose effort resolves to a different level will
    # now fail to boot with agy's own error instead of a silent misroute —
    # narrow, self-explaining failure mode, not the silent one #125 fixed.
    # See docs/reviews/2026-08-20-323-agy-effort-restored.md.
    effort_flag="--effort",  # agy --help: "Reasoning effort for the current
    # CLI session (low|medium|high)" — same tokens `agy models` advertises
    # baked into gemini's own model slugs (gemini-3.1-pro-high, etc.).
    effort_levels=("low", "medium", "high"),
    produces_jsonl_transcript=True,
    # #103 (2026-08-31): armed True even though agy/Antigravity is CONFIRMED
    # to carry no token/usage field anywhere (neither transcript layout, nor
    # the sqlite conversation store — opaque protobuf blobs) — see
    # docs/audit/2026-08-31-token-meter-providers.md. token_meter.read_pane_usage
    # always answers "unsupported" with a reason for this provider, so the
    # pane badge shows an explicit "tokens n/a" instead of staying silently
    # blank the way an armed=False provider does.
    supports_token_meter=True,
    supports_remote_history=True,
    supports_lead_questions=True,
    prepend_bin_dir_to_path=True,  # spawn_engine.py gemini branch: agy_dir on PATH
    auto_trust=True,  # spawn_engine.py gemini branch: auto_trust=True
    project_scope_flag="--project",  # agy 1.1.6 --help: "Project ID for the
    # current CLI session" — without it every spawn falls into agy's shared
    # 'default-cli-project' pseudo-project, mixing every takkub project's
    # conversation history together (#132).
    project_scope_resolver=_resolve_gemini_project_id,
    project_scope_new_flag="--new-project",  # agy 1.1.6 --help: mint a fresh
    # project id when the resolver finds no existing match for this cwd.
    # No confirmed hard auth-FAILURE text observed yet (#248/#247 round 2) —
    # GENERIC_AUTH_ERROR_MARKERS is the only instant-fail signal.
    # #1083: agy's sign-in menu, as reported from a logged-out macOS pane
    # (from the issue text, not from a captured transcript).
    auth_error_markers=("use a google cloud project",),
    # CONFIRMED transient state (#247's exact report): agy can sit on
    # "Signing in..." indefinitely instead of completing the boot-time OAuth
    # check. Same text as ready_hard_blockers above (still not ready either
    # way) — listed again here because auth_failure_reason() answers a
    # different question ("stuck", gated on sustained staleness) than
    # is_at_ready_prompt() ("not yet ready", true from frame one).
    #
    # "not signed in" (#256): agy's own cold-start banner reads "You are
    # currently not signed in." on EVERY spawn, before the CLI has even
    # started its OAuth check — confirmed by a same-day transcript
    # (gemini-090814.transcript.log) showing banner -> "Signing in..." ->
    # signed-in header (email + model) -> normal task execution, all while
    # GENERIC_AUTH_ERROR_MARKERS's old instant-fail listing of this phrase
    # convicted the pane mid-boot. Moved here instead of staying a
    # zero-grace instant marker (see GENERIC_AUTH_ERROR_MARKERS's #256 note
    # below for why it left the generic table entirely rather than being
    # provider-excluded there): grace-gating on `seconds_since_output()`
    # means it only convicts once the screen has gone STATIC on this text
    # for AUTH_TRANSIENT_GRACE_SEC — a normal cold boot keeps producing new
    # output (banner -> spinner -> signed-in header) so the clock never
    # accumulates that long, and once the header/task output scrolls the
    # banner out of `_ready_region`'s 6-row tail the marker stops matching
    # at all — the same tail-scoping that already protects every other
    # check in this module (module note above `_ready_region`) doubles as
    # the "override a stale marker once a newer identity is on screen"
    # mechanism #256 asked for, with no separate identity-parsing needed.
    # "verifying your account" moved OUT of this tuple (#346) — it is not a
    # sign-in/credentials step, it's Google's own account-eligibility check,
    # so it gets its own account_pending_markers tier below with distinct
    # Lead wording instead of being lumped in with the two genuine sign-in
    # markers here.
    auth_transient_markers=("signing in", "not signed in"),
    # CONFIRMED transient (#346, live-captured 2026-08-22): agy can sit on
    # "Verifying your account..." / "We're finishing verifying your account
    # eligibility... Please try again shortly." indefinitely — an
    # account-eligibility check on Google's side, not a login failure.
    # Grace-gated the same way as auth_transient_markers (see
    # PtySession.account_pending_reason()) so the first few seconds of a
    # normal cold boot never false-positives.
    account_pending_markers=("verifying your account",),
    # #404: confirmed live 2026-08-26 (Antigravity CLI 1.1.21 / Gemini 3.7
    # Flash) — the composer reads ready and a task gets pasted+submitted
    # (delivery header shown) while the screen is STILL on the "Verifying
    # your account..." banner above, which then swallows it. 8s sits in the
    # user-directed 5-10s band; see `post_boot_settle_s_for()` for the env
    # override if a slower/faster machine needs retuning.
    post_boot_settle_s=8.0,
    # #301: field-verified 2026-08-18 19:06, frontend#2 pane — the pane
    # printed exactly "⚠ Individual quota reached. Please upgrade your
    # subscription to increase your limits. Resets in 1h53m57s." before
    # auto-downgrading itself Pro→Flash. Duration-style reset ("Resets in
    # XhYmZs"), not claude's clock-time ("resets 3pm") — see
    # _parse_duration_reset in pty_session.py.
    quota_markers=("individual quota reached",),
    # CONFIRMED (#308, 2026-08-19): the exact incident transcript quote — an
    # agy pane called a shell tool and its screen showed "Running command..."
    # (verbatim, from `gemini-135008.transcript.log`) permanently, for ~13
    # minutes, until Lead closed it by hand. Matched without the trailing
    # ellipsis so both the ASCII "..." and a rendered unicode "…" hit.
    tool_running_markers=("running command",),
    tool_stuck_auto_esc=True,
    # CONFIRMED (#509, 2026-09-08): agy raises an interactive survey modal
    # ("How's the CLI experience so far? Help us improve: [1] Good [2] Fine [3] Bad [0] Skip")
    # that stalls waiting for stdin. Auto-skip by sending '0\r'.
    feedback_prompt_markers=("how's the cli experience so far", "cli experience so far"),
    feedback_prompt_skip_key="0\r",
    auto_skip_feedback=True,
    # #619: the CLI's own process (agy.exe / agy) is in this pane's tree at
    # every close by construction (same self-reference as #286/takkub and
    # claude's entry above). No other helper process has been confirmed under
    # a live agy pane yet (#272 evidence discipline — the CLI is a static Go
    # binary with no bundled runtime).
    scaffolding_process_names=("agy.exe", "agy"),
)


# ── opencode ──────────────────────────────────────────────────────────────────
# First provider added through the generic spec-driven spawn branch (#103
# Phase 1) — no hand-written branch of its own. opencode is sst's open-source
# multi-provider TUI (https://opencode.ai): one integration exposes 75+ model
# backends (Anthropic, OpenAI, z.ai GLM, local Ollama, ...) selected via
# `-m provider/model` or the user's opencode config. Requires a one-time
# `opencode auth login` (or /connect in the TUI) per backend.
opencode_spec = ProviderSpec(
    name="opencode",
    busy_steering_supported=True,
    display_name="OpenCode",
    binary_names=["opencode", "opencode.cmd", "opencode.exe"],
    # opencode 1.18: built-in subagents `general` + `explore` via the task
    # tool (`opencode agent list`, 2026-09-16).
    native_subagent_hint='task tool subagent_type="general" (opencode agent list มี general/explore)',
    native_subagent_dispatch="the task tool with subagent_type='general'",
    install_instructions=(
        "opencode binary not on PATH. Install with `npm install -g @opencode/cli`, "
        "then run `opencode auth login` once to connect a model provider."
    ),
    # opencode 2.x is published as `@opencode/cli`; `opencode-ai` is the
    # frozen 1.x line. Both ship a bin named `opencode`, so the old package
    # is removed before the new one goes in (#1049).
    install_command=["npm", "install", "-g", "@opencode/cli"],
    legacy_npm_packages=("opencode-ai",),
    post_install_note="run `opencode auth login` once to connect a model provider",
    custom_discovery_fn=_discover_opencode,
    # `--auto` = auto-approve permissions not explicitly denied (opencode
    # docs /docs/permissions) — parity with claude's
    # --dangerously-skip-permissions / codex's --ask-for-approval never.
    autonomy_flags={"default": ["--auto"]},
    # GAP (opencode 1.18.4 --help, checked 2026-07-24): --prompt is a string;
    # there is no file-backed append-system-prompt option.
    system_prompt_flag=None,
    # GAP (#103, #581): no tool allowlist flag (like claude's --tools).
    tools_flag=None,
    # GAP (#103, #582): no auto-compact window flag (like claude's --autocompact).
    autocompact_flag=None,
    # live 1.18.35 (2026-10-07): "Compaction · 5.0s", context 15.6K → 895.
    compact_command="/compact",
    ready_hard_blockers=("esc interrupt",),  # opencode shows "esc interrupt" without "to"
    # #738: same string, second consumer. Real opencode 1.18.32 capture (own
    # PtySession, 110x36, 2026-09-26) of a live turn — the composer footer row
    # swaps from the context line to the spinner + interrupt hint and back:
    #     working: row34 "  ■■⬝⬝⬝⬝⬝⬝  esc interrupt    tab agents  ctrl+p commands"
    #     idle:    row34 "  ~\cap2    12.9K (6%)  ctrl+p commands"
    # so "esc interrupt" is busy-only for opencode and is already the ready
    # hard blocker; registering it here too makes `shows_busy_marker("opencode")`
    # answer for itself instead of silently reporting False on a working pane
    # (#729's guard only escaped this because the blocker also fired).
    busy_markers=("esc interrupt",),
    ready_rules=(
        # Idle composer markers across OpenCode versions and terminal layouts:
        # - Full TUI idle footer: "tab agents  ctrl+p commands" / "tab agents"
        # - Compact / mini mode: "ctrl+p cmd"
        # - Input box placeholder: "ask anything..."
        ReadyRule("ctrl+p commands", True),
        ReadyRule("ctrl+p cmd", True),
        ReadyRule("tab agents", True),
        ReadyRule("ask anything...", True),
    ),
    ready_wait_ms=90_000,  # cold-boot allowance, parity with codex/gemini
    context_strategy="agents_md_file",  # opencode reads AGENTS.md natively
    cheatsheet_filename="AGENTS.md",
    # Verified live on opencode 1.19.4 (2026-11-02): an `instructions` file
    # in OPENCODE_CONFIG_CONTENT is followed, merged over the user's config.
    instruction_channel="opencode_config_instructions",
    inline_learned_notes=False,
    use_file_guards=False,
    mcp_adapter_variant="none",  # opencode's MCP lives in opencode.json config;
    # merged global/project config can therefore leak MCPs into an explicit-empty role.
    # `--pure` suppresses external plugins, not configured MCPs, and no generic
    # per-session MCP-disable CLI surface exists in opencode 1.18.4 (#103/#121).
    supports_browser_profiles=False,
    paste_threshold=200,  # uniform defaults — retune only with pty evidence
    enter_delay_base_ms=800,
    enter_delay_per_kb_ms=150,
    enter_delay_max_ms=3000,
    input_swallow_recovery=True,
    supports_mirror=False,
    supports_resume=True,
    # auto-resume via the generic spawn branch (#723): `opencode --session <id>`
    # (session id from opencode.db, see opencode_helper.resolve_opencode_session).
    session_resume_flag="--session",
    supports_slash_commands=False,
    supports_hooks=False,
    model_flag="--model",  # `-m provider/model` — per-role model selection hook
    # #1036: opencode 2.3.2 moved `--model` under `opencode run`; the TUI
    # exits 1 on it ("Unrecognized flag: --model"), twice, then respawn-capped.
    # The config `model` key works on both lines — verified on 1.19.5 and on
    # 2.4.2 (`opencode debug config` shows the env value merged). On 2.x it
    # only reaches a server the pane starts itself, hence `runtime_argv`
    # (#1056, docs/audit/2026-11-26-opencode-2x-model-effort.md).
    model_config_env="OPENCODE_CONFIG_CONTENT",
    model_id_pattern=r"[^/\s]+/\S+",
    runtime_argv=_opencode_runtime_argv,
    # GAP (#103/#1052): no reasoning-effort flag on 1.19.5 or 2.4.2. 2.x
    # `opencode run -m provider/model#variant` names a variant syntax, but
    # `opencode models` lists no `#variant` for any model (2.4.2, 2026-11-26),
    # so there is nothing verified to offer. Keep None so the generic spawn
    # path cannot pass an invented option.
    effort_flag=None,
    produces_jsonl_transcript=False,
    # #103 (2026-08-31): confirmed real `message.data.tokens` block
    # ({total,input,output,reasoning,cache:{write,read}}) on a live
    # `opencode.db` — see docs/audit/2026-08-31-token-meter-providers.md.
    # token_meter.read_pane_usage dispatches to
    # opencode_helper.read_opencode_token_usage for this provider.
    supports_token_meter=True,
    supports_remote_history=True,
    supports_lead_questions=True,
    prepend_bin_dir_to_path=False,
    auto_trust=False,  # no folder-trust modal observed on first boot (1.18.3)
    early_exit_watch=False,
    # ⚠ NOT yet verified — no authenticated opencode session was available
    # for calibration (#103/#248/#247). GENERIC_AUTH_ERROR_MARKERS only.
    auth_error_markers=(),
    # #988: captured 2026-11-06 on three free-model panes at once —
    # "⚠ Retrying in 310s · attempt 4 · Free usage limit reached. Free models
    # work in OpenCode…" — the panes retried for 40+ min with no reroute.
    # REACHED-STATE wording only (#301/#743).
    quota_markers=("free usage limit reached",),
    # opencode-ai is npm-installed (same shim shape as claude/codex), so a
    # `node` child is expected scaffolding, not evidence of unfinished work
    # (#272).
    #
    # #619 (ORIGINAL report): the CLI's own process (opencode.exe / opencode)
    # was flagged as "still running" on EVERY opencode `done` close — it is
    # in this pane's tree by construction (same self-reference as
    # #286/takkub). Live evidence 2026-09-15: `done_close_deferred_live_children`
    # children=["opencode.exe"], notice "ยังมี 1 subprocess (opencode.exe)
    # เลื่อนปิดสูงสุด 15 นาที", then "about to be killed (opencode.exe)" —
    # two false negatives for zero real unfinished work.
    #
    # #627: on Windows opencode runs every shell/Bash tool through PowerShell,
    # exactly like #286 showed for codex — the shell host outlives each tool
    # call and stands under the pane for the whole session. A pane mid-task is
    # CONSTANTLY under a live `pwsh.exe`; the real 12:47 false-suppression case
    # (#619) is the same mechanism — the idle-no-progress watchdog sees "a live
    # subprocess" and suppresses the ⏳ notice while the pane genuinely idles
    # for 38 minutes. `pwsh.exe` must be scaffolding, not live-child evidence,
    # on the same constancy grounds as `codex-code-mode-host` above; the
    # `normalize_process_name` filter below strips `.exe` and lowercases, so
    # `pwsh` is listed explicitly for POSIX parity with the other entries.
    scaffolding_process_names=(
        "node.exe",
        "node",
        "opencode.exe",
        "opencode",
        "pwsh.exe",
        "pwsh",
        "powershell.exe",
        "powershell",
    ),
)


# ── cursor ──────────────────────────────────────────────────────────────────
# Cursor CLI / cursor-agent uses the same generic spec-driven spawn branch as
# opencode (#103 Phase 1), with no hand-written spawn branch. Its
# executable is the unusually generic name `agent`, so PATH discovery can
# collide with unrelated programs; see _discover_cursor above.
cursor_spec = ProviderSpec(
    name="cursor",
    display_name="Cursor",
    binary_names=["cursor-agent", "cursor-agent.exe", "agent", "agent.exe"],
    install_instructions=(
        "Cursor CLI binary `agent` not on PATH. Install manually on Windows "
        "PowerShell with `irm 'https://cursor.com/install?win32=true' | iex`; "
        "on macOS/Linux with `curl https://cursor.com/install -fsS | bash`."
    ),
    # Official installation is a remote script, not a package-manager command.
    # Never auto-execute curl/irm installers from takkub; require an explicit
    # user-run manual install instead.
    install_command=None,
    post_install_note="run `agent` once to sign in via browser OAuth",
    custom_discovery_fn=_discover_cursor,
    # `-f/--force` ("Force allow commands unless explicitly denied", alias
    # `--yolo`) per cursor.com/docs/cli/reference/parameters — the documented
    # full-autonomy flag, parity with claude's --dangerously-skip-permissions.
    # Without it every terminal command stops on a y/n prompt and the pane is
    # unusable as an unattended teammate.
    autonomy_flags={"default": ["--force"]},
    # GAP (official CLI parameter help, checked 2026-07-24; binary unavailable
    # locally): only a positional initial user prompt is documented, with no
    # file-backed append-system-prompt option. Keep task pointer delivery.
    system_prompt_flag=None,
    # GAP (#103, #581): no tool allowlist flag (like claude's --tools).
    tools_flag=None,
    # GAP (#103, #582): no auto-compact window flag (like claude's --autocompact).
    autocompact_flag=None,
    # GAP: compact command not verified (cursor-agent not installed on the
    # 2026-10-07 probe machine) — no idle compact until probed live.
    ready_hard_blockers=(),
    # ⚠ NOT yet calibrated: no Cursor TUI idle/busy markers have been observed.
    # Keep this empty rather than guessing markers that could misroute tasks.
    ready_rules=(),
    ready_wait_ms=90_000,
    # AGENTS.md discovery CONFIRMED (cursor.com/docs/cli/using: "The CLI also
    # reads AGENTS.md and CLAUDE.md at the project root (if present) and applies
    # them as rules"). Needed so a cursor teammate learns to call `takkub done`.
    context_strategy="agents_md_file",
    cheatsheet_filename="AGENTS.md",
    # No CLI flag verified (not installed on the probe machine, 2026-11-02):
    # the whole text rides the first task paste instead of a repo AGENTS.md.
    instruction_channel="first_task_paste",
    inline_learned_notes=False,
    use_file_guards=False,
    mcp_adapter_variant="none",  # Cursor auto-detects the IDE's mcp.json config.
    # Current docs expose interactive enable/disable after launch, but no verified
    # deny-all startup flag; explicit-empty role isolation remains a #103/#121 gap.
    supports_browser_profiles=False,
    paste_threshold=200,
    enter_delay_base_ms=800,
    enter_delay_per_kb_ms=150,
    enter_delay_max_ms=3000,
    input_swallow_recovery=True,
    supports_mirror=False,
    # Cursor supports `--resume [thread-id]`, but cockpit resume is based on a
    # session UUID with different semantics. Keep disabled until adapted.
    supports_resume=False,
    supports_slash_commands=False,
    supports_hooks=False,
    # Cursor CLI parameter reference: `--model <model>`; `agent models` lists ids.
    model_flag="--model",
    # GAP (#103): Cursor's official CLI parameter reference lists no reasoning
    # effort option. Keep None until Cursor documents a session-scoped surface.
    effort_flag=None,
    # Cursor CLI writes conversation JSONL transcripts under
    # ~/.cursor/projects/<encoded-cwd>/agent-transcripts/<session-uuid>/<session-uuid>.jsonl.
    # The cursor_helper module resolves and parses these records for Remote Mobile mirroring.
    produces_jsonl_transcript=True,
    # #103 (2026-08-31): armed True despite no confirmed schema — no cursor
    # session exists on any machine checked (binary not installed here) to
    # verify a token/usage field name against, and this codebase's policy is
    # never to guess one from docs alone (same discipline every other
    # ⚠ NOT yet verified marker in this file follows). token_meter.read_pane_usage
    # always answers "unsupported" with that reason, so the pane badge shows
    # an explicit "tokens n/a" instead of staying silently blank. Flip to a
    # real parser once a live cursor-agent transcript is captured — see
    # docs/audit/2026-08-31-token-meter-providers.md.
    supports_token_meter=True,
    supports_remote_history=True,
    prepend_bin_dir_to_path=False,
    auto_trust=False,
    early_exit_watch=False,
    # #1086 (real screen, Cursor Agent v2026.11.22, 2026-12-06): a logged-out
    # CLI sits on "Press any key to log in" + a browser URL forever. A
    # failover that landed here did nothing for 10+ min.
    auth_error_markers=("press any key to log in",),
    # TODO(#103/#301): Cursor's quota/rate-limit wording is unconfirmed — no
    # authenticated session hit a limit during calibration. Leave empty
    # (GENERIC_QUOTA_MARKERS only) rather than guess. Note cursor is also in
    # uncalibrated_providers() (empty ready_rules), so display_state already
    # reads "unknown" for it ahead of any quota tier anyway.
    quota_markers=(),
    # #619: the CLI's own process is in this pane's tree at every close by
    # construction (same self-reference as #286/takkub). Cursor's installer
    # installs the binary literally as `agent`, so both that and the
    # `cursor-agent` alias the spec discovers are cut here. ⚠ `agent` is a
    # dangerously generic name — listed anyway because CONSTANCY is the #272
    # discriminator: under a live cursor pane it is THE CLI, present on every
    # single close, while genuine finished-work leftovers vary. A real worker
    # process that happened to be literally named `agent` would be masked,
    # but no such child has been observed under a cursor pane (and the value
    # side — no false "about to be killed" on cursor closes — outweighs the
    # theoretical miss).
    scaffolding_process_names=(
        "agent.exe",
        "agent",
        "cursor-agent.exe",
        "cursor-agent",
    ),
)


# ─── #422 item 2: provider capability contract ───
# Lead delegates by ROLE, not by provider — so every place the engine has to
# do less for one provider must be visible, never a silent branch. This is
# the closed list of capabilities the cockpit knows how to talk about; each
# maps to one state per provider (`capability_matrix`), derived from the
# very flags the engine branches on. `takkub doctor` prints the matrix and
# the engine logs `provider_capability_fallback` whenever it takes the
# degraded path for a `partial`/`unsupported` capability.
CAPABILITY_STATES: tuple[str, ...] = ("supported", "partial", "unsupported", "experimental")
CAPABILITY_NAMES: tuple[str, ...] = (
    "skills",  # Skill Matrix reaches the pane: native Skill tool vs instruction bridge
    "mcp",  # cockpit-managed MCP servers reach the pane
    "resume",  # --resume <uuid> after respawn
    "multiline_input",  # Shift+Enter newline sequence known
    "slash_commands",  # provider TUI accepts /commands the cockpit sends
    "remote_mirror",  # Remote/PWA mirror of the pane
    "token_meter",  # per-pane token accounting
    "remote_history",  # transcript readable from Remote
    "lead_questions",  # Lead composer can detect and answer provider picker
    "file_read_tool",  # structured file-read tool (long-task handoff pointer)
    "modal_detection",  # ready/blocker markers known (permission/modal prompts)
    "tool_stuck_detection",  # shell-tool running markers known
    "feedback_prompt_skip",  # in-session feedback/survey prompt detection and auto-skip (#509)
    "provider_isolation",  # provider home isolated under DATA_HOME
    "spec_confirmation",  # assign blocks numeric/business-rule work pending user confirmation
    "task_time_budget",  # hard elapsed-time task stop
    "quota_reroute",  # quota hit moves work to an available provider
    "lead_context_recovery",  # proactive context reduction for an idle Lead
    "native_tool_interception",  # capability to intercept native child tools/edits via hooks
)


def capability_matrix(spec: ProviderSpec) -> dict[str, str]:
    """State of every `CAPABILITY_NAMES` entry for *spec*, derived from its
    flags (see the comment above). `capability_overrides` wins per key."""
    m: dict[str, str] = {}
    if spec.context_strategy == "append_system_prompt_file" or spec.native_skill_dir:
        m["skills"] = "supported"
    elif spec.context_strategy == "agents_md_file":
        m["skills"] = "partial"  # instruction bridge: no auto-trigger / bundled scripts
    else:
        m["skills"] = "unsupported"
    m["mcp"] = "supported" if spec.mcp_adapter_variant != "none" else "partial"
    m["resume"] = (
        "supported" if spec.supports_resume and spec.session_resume_flag else "unsupported"
    )
    m["multiline_input"] = "supported" if spec.multiline_newline_seq else "partial"
    m["slash_commands"] = "supported" if spec.supports_slash_commands else "unsupported"
    m["remote_mirror"] = "supported" if spec.supports_mirror else "unsupported"
    m["token_meter"] = "supported" if spec.supports_token_meter else "unsupported"
    m["spec_confirmation"] = "supported"
    m["task_time_budget"] = "supported"
    m["quota_reroute"] = "supported"
    m["lead_context_recovery"] = {
        "claude": "partial",  # idle-age compact only, no cached-input threshold
        "codex": "supported",  # cached-input threshold drives /compact
        "opencode": "partial",  # idle-age /compact only
    }.get(spec.name, "unsupported")
    m["remote_history"] = "supported" if spec.supports_remote_history else "unsupported"
    m["lead_questions"] = "supported" if spec.supports_lead_questions else "unsupported"
    m["file_read_tool"] = "supported" if spec.supports_agent_file_read else "unsupported"
    m["modal_detection"] = "supported" if spec.ready_hard_blockers else "partial"
    m["tool_stuck_detection"] = "supported" if spec.tool_running_markers else "unsupported"
    m["feedback_prompt_skip"] = "supported" if spec.auto_skip_feedback else "unsupported"
    m["native_tool_interception"] = "supported" if spec.supports_hooks else "unsupported"
    try:
        from .config import PROVIDER_ISOLATION_GAPS

        # GAPS is the single authority on "no isolation knob upstream";
        # everything else has one (claude/codex/opencode) — state of
        # the knob, not whether this checkout currently applies it.
        m["provider_isolation"] = (
            "unsupported" if spec.name in PROVIDER_ISOLATION_GAPS else "supported"
        )
    except Exception:
        m["provider_isolation"] = "partial"
    for key, value in spec.capability_overrides.items():
        if key in CAPABILITY_NAMES and value in CAPABILITY_STATES:
            m[key] = value
    return m


def capability_state(provider: str, capability: str) -> str:
    """One cell of `capability_matrix`; "unsupported" for an unknown provider
    or capability name so a caller can never mistake "unknown" for "works"."""
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None or capability not in CAPABILITY_NAMES:
        return "unsupported"
    return capability_matrix(spec)[capability]


PROVIDER_REGISTRY: dict[str, ProviderSpec] = {
    "claude": claude_spec,
    "codex": codex_spec,
    "gemini": gemini_spec,
    "opencode": opencode_spec,
    "cursor": cursor_spec,
}


def subagent_dispatch_hint(provider: str | None, role: str) -> str:
    """How the Lead on *provider* should dispatch the `assign --mode subagent`
    capsule for *role* (#878) — its own CLI's tool + an agent type that
    exists there, never `subagent_type='<role>'`. A provider with no native
    subagent gets told to run the capsule itself, so the Lead never guesses."""
    spec = PROVIDER_REGISTRY.get((provider or "").strip().casefold())
    text = (getattr(spec, "native_subagent_dispatch", "") or "").strip() if spec else ""
    if text:
        return text
    return (
        f"no native subagent tool on {provider or 'this provider'} — read the capsule and do "
        f"the '{role}' work yourself in this session, then run its completion command"
    )


# ── legacy compat layer: ordered concat, NOT set() (design §5.5 + review 2-A) ──
# CONCATENATION ORDER IS CRITICAL: gemini rules MUST precede codex rules so the
# substring collision (gemini's "gemini cli update available!" CONTAINS codex's
# bare "update available!") resolves to gemini's ready=True verdict instead of
# matching codex's ready=False rule first. Reproduces the exact order
# pty_session.py hand-wrote before this refactor (gemini rules, then codex
# rules, then claude rules).
_READY_RULES_BY_PROVIDER: tuple[tuple[str, ProviderSpec], ...] = (
    ("gemini", gemini_spec),
    ("codex", codex_spec),
    ("claude", claude_spec),
    # opencode appended last: its single marker ("ctrl+p commands") shares no
    # substring with any rule above, so position carries no precedence weight —
    # last keeps the historical gemini→codex→claude table byte-identical.
    ("opencode", opencode_spec),
    # Cursor intentionally contributes no rules until its TUI has been
    # observed; keep the entry explicit so calibration remains data-only.
    ("cursor", cursor_spec),
)

READY_RULES: tuple[tuple[bool, str], ...] = tuple(
    (rule.ready_when, rule.marker)
    for _, spec in _READY_RULES_BY_PROVIDER
    for rule in spec.ready_rules
)

# Hard blockers: order is irrelevant (`any(...)` short-circuit, no precedence
# to preserve) so a plain dedup — not a real set() reorder — reconstructs the
# exact original 5-item table.
READY_HARD_BLOCKERS: tuple[str, ...] = tuple(
    dict.fromkeys(
        blocker for spec in PROVIDER_REGISTRY.values() for blocker in spec.ready_hard_blockers
    )
)

# #587 C2: same compat-concat shape as READY_HARD_BLOCKERS above, for the
# per-provider `ready_blocker_neutralizers` field — order is irrelevant here
# too (`any(...)` short-circuit over the union).
READY_BLOCKER_NEUTRALIZERS: tuple[str, ...] = tuple(
    dict.fromkeys(
        marker for spec in PROVIDER_REGISTRY.values() for marker in spec.ready_blocker_neutralizers
    )
)


# ── auth-failure detection (#248/#247 round 2) ──────────────────────────────
# Cross-provider fallback markers: unambiguous "not authenticated" phrasing a
# CLI might show regardless of which provider it is. Applied to EVERY
# provider in addition to that provider's own (currently mostly empty, see
# each spec's auth_error_markers comment above) confirmed list — a new
# provider therefore gets at least this baseline coverage with zero data
# entry required. Deliberately narrow substrings (not just "sign in", which
# would false-match a spinner-adjacent "Signing in..." on gemini/agy — that
# case is handled separately by auth_transient_markers/AUTH_TRANSIENT_GRACE_SEC
# below since it is legitimately transient, not an instant failure) to keep
# the false-positive risk low against ordinary conversation text scrolling
# through the footer region. UNVERIFIED against a real failure screen for any
# provider as of this round — a best-effort baseline pending a live #248/#247
# repro, not a confirmed table like READY_HARD_BLOCKERS above.
#
# Narrowed in the #248/#247 round-2 follow-up: a first pass included several
# phrases that are common HTTP/test-framework vocabulary, NOT CLI-chrome —
# ordinary backend dev output routinely prints these while testing an
# unrelated auth *feature* in the pane's own project, and this table is
# scoped to the footer tail rows (`_ready_region`, 6 lines), not the whole
# scrollback, so a long test run's final lines can easily still be sitting
# there when a poll lands. Dropped: "unauthorized" (any HTTP 401 log line),
# "invalid credentials" / "invalid api key" (typical login-test assertion
# text), "session expired" (common app-level error string), "login
# required" (common 401 body text), "authentication required" /
# "authentication failed" (generic app error strings), and especially "not
# authenticated" — FastAPI's own default 401 detail is the literal string
# "Not authenticated", so keeping it here would auto-fail every FastAPI
# backend pane the moment its own test suite exercised an authless request.
# What remains reads only as first-person CLI chrome telling an operator to
# re-auth — text no unrelated dev-output string plausibly reproduces.
#
# Dropped in the #256 follow-up: "not signed in". Proven UNSAFE as a
# zero-grace, every-provider instant marker — gemini/agy prints "You are
# currently not signed in." in its own cold-start banner on every single
# spawn, before it has even begun the OAuth check that normally follows
# (transcript gemini-090814.transcript.log, same day). That is exactly the
# "plausibly reproduces" failure this table's own design note above warns
# against; unlike the HTTP/test-framework phrases dropped in round 2, this
# one is real first-person CLI chrome, just transient rather than a
# failure. It was NOT re-added per-provider-excluded here (no such
# mechanism exists on this generic table, and building one for a single
# known offender would be premature) — it now lives solely as gemini_spec's
# own auth_transient_markers entry (see that field's comment), which is the
# tier built for exactly this "normal for the first few seconds, only a
# real problem if it never clears" shape. No other provider has confirmed
# this phrase as either an instant failure or a normal boot artifact, so it
# is simply absent from the generic baseline until one does — that
# provider's own `auth_error_markers` is the place to add it, confirmed
# against a real screen, not a guess re-added here.
GENERIC_AUTH_ERROR_MARKERS: tuple[str, ...] = (
    "please sign in again",
    "please log in again",
    "please authenticate",
)

# Gate for auth_transient_markers (#247): a marker in that list only counts
# as "stuck" once the screen has been static (PtySession.seconds_since_output
# — spinner-normalized, so an animating spinner next to the same text does
# NOT reset this) for at least this long. Short relative to
# orchestrator.BUSY_WAIT_CEILING_SEC (1800s default) — the whole point is
# surfacing this to Lead far sooner than that ceiling — but long enough that
# the first few seconds of a completely normal sign-in on a fresh spawn never
# false-positives. Overrideable for slow/loaded machines.
AUTH_TRANSIENT_GRACE_SEC = float(os.environ.get("TAKKUB_AUTH_TRANSIENT_GRACE_SEC", "45"))


def auth_error_markers_for(provider: str) -> tuple[str, ...]:
    """Instant-failure auth markers for `provider`: its own confirmed list
    (``ProviderSpec.auth_error_markers``) plus the generic cross-provider
    baseline, deduped. Unknown provider name → generic markers only."""
    spec = PROVIDER_REGISTRY.get(provider)
    own = spec.auth_error_markers if spec is not None else ()
    return tuple(dict.fromkeys((*own, *GENERIC_AUTH_ERROR_MARKERS)))


def auth_transient_markers_for(provider: str) -> tuple[str, ...]:
    """Sustained-only auth-stall markers for `provider` (see
    ``ProviderSpec.auth_transient_markers``). Empty for a provider with none
    confirmed, or an unknown provider name — never falls back to a generic
    table, unlike ``auth_error_markers_for``, because a transient marker only
    makes sense paired with the exact wording of that provider's own
    boot-time account-check text."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.auth_transient_markers if spec is not None else ()


def account_pending_markers_for(provider: str) -> tuple[str, ...]:
    """Account/eligibility-gate markers for `provider` (see
    ``ProviderSpec.account_pending_markers``, #346). Empty for a provider
    with none confirmed, or an unknown provider name — no generic fallback,
    same reasoning as ``auth_transient_markers_for``: this is exact CLI
    wording for a specific provider-side gate, not a cross-provider phrase."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.account_pending_markers if spec is not None else ()


def boot_splash_paste_after_s_for(provider: str) -> float:
    """Seconds after which delivery may paste onto `provider`'s MCP boot
    splash (see ``ProviderSpec.boot_splash_paste_after_s``).
    ``TAKKUB_BOOT_SPLASH_PASTE_AFTER_S_<NAME>`` overrides the spec value
    (same shape as `post_boot_settle_s_for`); 0.0 disables. 0.0 for an
    unknown provider or an unparseable override — never a crash on the
    delivery path."""
    spec = PROVIDER_REGISTRY.get(provider)
    default = spec.boot_splash_paste_after_s if spec is not None else 0.0
    override = os.environ.get(f"TAKKUB_BOOT_SPLASH_PASTE_AFTER_S_{provider.upper()}")
    if override is None:
        return default
    try:
        return max(0.0, float(override))
    except ValueError:
        return default


def post_boot_settle_s_for(provider: str) -> float:
    """Post-boot settle window for `provider` (#404, see
    ``ProviderSpec.post_boot_settle_s``). ``TAKKUB_POST_BOOT_SETTLE_S_<NAME>``
    (name upper-cased, e.g. ``TAKKUB_POST_BOOT_SETTLE_S_GEMINI``) overrides
    the spec value when set, so this can be tuned per-machine without a code
    change. 0.0 for an unknown provider name or an unparseable override
    (never let a typo'd env var turn into a crash on the delivery path)."""
    spec = PROVIDER_REGISTRY.get(provider)
    default = spec.post_boot_settle_s if spec is not None else 0.0
    override = os.environ.get(f"TAKKUB_POST_BOOT_SETTLE_S_{provider.upper()}")
    if override is None:
        return default
    try:
        return float(override)
    except ValueError:
        return default


# ── quota/usage-limit detection (#301) ──────────────────────────────────────
# Legacy Claude REACHED-STATE baseline, field-verified against real Claude
# usage-limit banners. Other providers use only their own captured wording
# (#743). Never a bare topic word ("usage limit", "rate limit") — a v2.1.198
# Fable-5 promo notice false-positived on the bare phrase because it merely
# *talked about* limits hypothetically ("if you hit your limit"); a real
# banner declares the limit HIT or names the reset.
GENERIC_QUOTA_MARKERS: tuple[str, ...] = (
    "usage limit reached",
    "limit reached",
    "limit will reset",
    "reached your usage",
    "hit your usage limit",
    "hit your session limit",
    "hit your weekly limit",
    "out of usage",
)


# #991: a provider CLI that dies during its own bootstrap for a reason on ITS
# side (account/routing service down) will die the same way on every respawn —
# the crash-respawn loop just burns the budget ("respawn-capped", task never
# started). Seen on screen right before such an exit, the pane is rerouted to
# another provider like a quota hit. Captured wording only, per provider:
# claude/gemini(agy)/opencode/cursor have no confirmed bootstrap-failure text
# yet (gap — they keep the ordinary crash-respawn path).
BOOTSTRAP_FAILURE_MARKERS: dict[str, tuple[str, ...]] = {
    # codex 0.167.0, 2026-11-06 (#991): "Error: account/read failed during TUI
    # bootstrap: account/read failed: workspace routing discovery timed out
    # (code -32603)" — exit 1 three times in 40 s.
    # codex 0.167.1, 2026-11-16 (#1032): same line ending "workspace routing
    # discovery failed (code -32603)" — two Lead panes at once.
    "codex": (
        "account/read failed during tui bootstrap",
        "workspace routing discovery failed",
        "workspace routing discovery timed out",
    ),
}


def bootstrap_failure_marker(provider: str, lines) -> str | None:
    """The #991 bootstrap-failure marker found in *lines*, or None.

    Compared with all whitespace removed: the message is one long line that a
    narrow pane wraps wherever the column ends, mid-phrase or mid-word."""
    markers = BOOTSTRAP_FAILURE_MARKERS.get(provider or "", ())
    if not markers:
        return None
    try:
        text = "".join("".join(str(line) for line in lines).casefold().split())
    except Exception:
        return None
    return next((m for m in markers if "".join(m.split()) in text), None)


# #1031: the line a provider's CLI prints when it moves a RUNNING session to
# another model. The pane keeps working, on a different (often lesser) model
# with a different context window — the cockpit must say so. Captured wording
# only, per provider:
#   claude 2.1.322, 2026-11-16: "Switched to Haiku 4.5 due to high demand for
#     Sonnet 5.5 · context window 1M → 200K tokens"
#   gemini (agy): no switch line — its footer always names the live model, read
#     by `PtySession.current_model_label` (#301).
#   codex / opencode / cursor: no captured wording yet (gap — a switch there
#     is not detected).
MODEL_SWITCH_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "claude": (
        re.compile(
            r"^[\s⎿●•*>-]*Switched to (?P<to>[A-Za-z][\w .\-]*?) due to (?P<why>[^·\n]+?)"
            r"(?:\s*·\s*context window (?P<ctx>\S+\s*(?:→|->)\s*\S+)(?:\s*tokens)?)?\s*$",
            re.MULTILINE,
        ),
    ),
}


def model_switch_in(provider: str, lines) -> dict[str, str] | None:
    """The most recent model-switch line of *provider* in *lines*, as
    ``{"to", "from", "why", "context", "text"}``, or None (#1031)."""
    patterns = MODEL_SWITCH_PATTERNS.get(provider or "", ())
    if not patterns:
        return None
    try:
        text = "\n".join(str(line).rstrip() for line in lines)
    except Exception:
        return None
    found = None
    for pattern in patterns:
        for match in pattern.finditer(text):
            if found is None or match.start() >= found.start():
                found = match
    if found is None:
        return None
    why = " ".join(found.group("why").split())
    came_from = re.search(r"\bfor (?P<model>[A-Za-z][\w .\-]*)$", why)
    return {
        "to": " ".join(found.group("to").split()),
        "from": came_from.group("model").strip() if came_from else "",
        "why": why,
        "context": " ".join((found.group("ctx") or "").split()),
        "text": " ".join(found.group(0).split()),
    }


def quota_markers_for(provider: str) -> tuple[str, ...]:
    """Quota markers for this provider only.

    The historical generic table contains Claude banner wording. Applying it
    to another provider lets quoted Claude/Codex output stall that pane (#743).
    Unknown providers have no trusted banner wording yet.
    """
    spec = PROVIDER_REGISTRY.get(provider)
    own = spec.quota_markers if spec is not None else ()
    return tuple(dict.fromkeys((*own, *(GENERIC_QUOTA_MARKERS if provider == "claude" else ()))))


def tool_stuck_auto_esc_for(provider: str) -> bool:
    """Whether the stuck-tool watchdog may auto-send Esc for `provider`
    (``ProviderSpec.tool_stuck_auto_esc``, #308). Unknown provider → False."""
    spec = PROVIDER_REGISTRY.get(provider)
    return bool(spec.tool_stuck_auto_esc) if spec is not None else False


def tool_running_markers_for(provider: str) -> tuple[str, ...]:
    """Tool-running markers for `provider` (see
    ``ProviderSpec.tool_running_markers``, #308). Empty for a provider with
    none confirmed, or an unknown provider name — same "no generic fallback"
    reasoning as ``auth_transient_markers_for``: this is exact CLI wording,
    not a cross-provider phrase."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.tool_running_markers if spec is not None else ()


def feedback_prompt_markers_for(provider: str) -> tuple[str, ...]:
    """In-session feedback/survey prompt markers for `provider` (see
    ``ProviderSpec.feedback_prompt_markers``, #509). Empty for providers with
    none confirmed (or an unknown provider name)."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.feedback_prompt_markers if spec is not None else ()


def feedback_prompt_skip_key_for(provider: str) -> str:
    """Keystroke sequence to auto-skip an interactive feedback/survey prompt for
    `provider` (default '0\r', #509)."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.feedback_prompt_skip_key if spec is not None else "0\r"


def auto_skip_feedback_for(provider: str) -> bool:
    """Whether feedback prompts should be automatically skipped for `provider`
    (#509)."""
    spec = PROVIDER_REGISTRY.get(provider)
    return bool(spec.auto_skip_feedback) if spec is not None else False


def compact_command_for(provider: str) -> str | None:
    """Slash command that compacts `provider`'s conversation, or None when no
    manual command is confirmed (see ProviderSpec.compact_command)."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.compact_command if spec is not None else None


def busy_steering_warning_for(provider: str) -> str:
    """Explain a known/unknown active-turn gap without promising application.

    Based on the dated live audit above, not an assumption that every CLI's
    Enter key has Codex's behaviour. Never interrupt an executing tool here.
    """
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is not None and spec.busy_steering_supported is True:
        return ""
    if spec is not None and spec.busy_steering_supported is False:
        return f"{provider}: active-turn steering unsupported; this CLI applies new input after the turn ends"
    return f"{provider or 'provider'}: active-turn steering unverified; CLI receipt does not prove the instruction was applied"


def busy_input_waits_for_turn_end(provider: str) -> bool:
    """True when input the cockpit writes into a working `provider` pane
    WITHOUT steering only reaches the model after the turn ends (#1041):
    codex's Tab queue ("Queued follow-up inputs"), or a CLI with no
    active-turn steering at all (agy). Information-only notices are kept in
    the cockpit for these instead of piling up as native follow-up turns.
    Unknown provider or unverified steering → False (unchanged delivery)."""
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None:
        return False
    return spec.busy_steering_supported is False or bool(
        spec.busy_queue_key and spec.busy_queue_key != "\r"
    )


def busy_queue_marker_for(provider: str) -> str | None:
    """Footer hint `provider` shows while a turn is running telling the user to
    press a dedicated key to queue a typed message (#721). None when the
    provider has no busy-queue pattern confirmed — its Enter always submits.
    Unknown provider name → None."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.busy_queue_marker if spec is not None else None


def busy_queue_key_for(provider: str) -> str:
    """Keystroke to queue a typed message on `provider` while its current turn
    is running (#721). Only meaningful when ``busy_queue_marker_for`` is set;
    defaults to plain Enter when the provider has no busy-queue pattern
    confirmed (or an unknown provider name)."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.busy_queue_key if spec is not None and spec.busy_queue_key else "\r"


def busy_queue_confirm_markers_for(provider: str) -> tuple[str, ...]:
    """On-screen proof a busy-queued message actually joined `provider`'s
    submit queue (#721). Empty for a provider with none confirmed, or an
    unknown provider name — a busy-submit must never be deemed delivered from a
    generic phrase."""
    spec = PROVIDER_REGISTRY.get(provider)
    return spec.busy_queue_confirm_markers if spec is not None else ()


def busy_markers_for(provider: str | None) -> tuple[str, ...]:
    """Lower-case substrings that unambiguously prove `provider`'s CLI is actively
    executing a turn or running a tool/command (#729).
    """
    if not provider:
        return ()
    spec = PROVIDER_REGISTRY.get(provider.strip().lower())
    return spec.busy_markers if spec is not None else ()


# ── ready-marker calibration status (#257) ──────────────────────────────────
# A provider spawned with an empty `ready_rules` can NEVER satisfy
# is_at_ready_prompt() (no rule can ever match ()), so task delivery silently
# stalls until orchestrator's busy-wait ceiling (1800s default) — proven
# empirically for a provider whose rules were captured later. This predicate is a pure
# data-layer query only: no spawn-time Lead warning is wired to it yet — that
# requires touching spawn_engine.py/lead_inbox.py, both out of scope for this
# change (see this task's file boundaries). Whoever wires that follow-up
# should call this instead of re-deriving "empty tuple" as the calibration
# signal, so a future provider only needs a ProviderSpec entry to go green.
def is_ready_marker_calibrated(provider: str) -> bool:
    """True when `provider` has at least one ready rule, so
    `is_at_ready_prompt()` can ever return True for it. False for an unknown
    provider name too — no rules to match means the same "task can never be
    delivered" outcome regardless of the reason."""
    spec = PROVIDER_REGISTRY.get(provider)
    return bool(spec and spec.ready_rules)


def uncalibrated_providers() -> tuple[str, ...]:
    """Every registered provider name whose `ready_rules` is still empty, in
    `PROVIDER_REGISTRY` iteration order. Empty tuple = every provider can, at
    minimum, ever reach a ready verdict (says nothing about busy-marker
    accuracy — see each spec's own busy-marker calibration notes)."""
    return tuple(name for name, spec in PROVIDER_REGISTRY.items() if not spec.ready_rules)


# ── per-model effort exceptions ────────────────────────────────────────────
# A model that rejects its own provider's effort flag even though the
# provider generally supports one — narrower than a whole ProviderSpec field,
# so it lives as a small model-keyed table instead of another dataclass
# field. claude-haiku-4-5 (and the "haiku" alias): confirmed against the
# installed claude CLI — passing `--effort` errors, this tier has no
# extended-thinking/reasoning-effort mode. Keyed by provider so two CLIs that
# happen to share a model id string can't collide.
_MODELS_WITHOUT_EFFORT: dict[str, frozenset[str]] = {
    "claude": frozenset({"claude-haiku-4-5", "haiku"}),
}


def effort_levels_for(provider: str, model: str | None) -> tuple[str, ...]:
    """Effort levels selectable when *provider* spawns *model*.

    Single source of truth for both the spawn-time effort resolver
    (spawn_engine.py) and the Settings "Effort" dropdown
    (settings_window.py) — neither hardcodes level lists or the
    per-model exception table. Empty when the provider has no
    ``effort_flag`` at all, or when *model* is one of that provider's
    ``_MODELS_WITHOUT_EFFORT`` entries.
    """
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None or not spec.effort_flag:
        return ()
    if model and model.strip() in _MODELS_WITHOUT_EFFORT.get(provider, frozenset()):
        return ()
    return spec.effort_levels


def effort_unsupported_reason(provider: str, model: str | None) -> str:
    """Why `effort_levels_for` is empty: ``"provider"`` (the CLI takes no
    effort argument for any model — changing the model will not help),
    ``"model"`` (only this model lacks it), or ``""`` when effort is
    selectable. Lets the Settings label say which one it is (#1053)."""
    if effort_levels_for(provider, model):
        return ""
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None or not spec.effort_flag:
        return "provider"
    return "model"


# ── close-time scaffolding filter (#272) ────────────────────────────────────
# Windows-only: ConPTY hosting itself surfaces a cmd.exe/conhost.exe pair
# under a live pane's pid regardless of which provider is running (the npm
# `.cmd` shim most providers install through spawns cmd.exe, which pywinpty
# gives its own conhost) — confirmed present on every provider's close in
# #272's evidence, so unlike scaffolding_process_names above this is not
# provider-specific. POSIX has no equivalent console-host process, so this
# stays empty there; leave it that way rather than guessing a shell name that
# may not actually appear (#272's evidence is Windows-only).
GENERIC_SCAFFOLDING_PROCESS_NAMES_WIN32: tuple[str, ...] = ("cmd.exe", "conhost.exe")

# #286: every platform, every provider — the cockpit's OWN CLI. The close
# this warning fires from is, on the overwhelmingly common path, the 2.5s
# auto-close that `done()` scheduled, and the `takkub done` process that
# asked for it is still standing in the pane's tree at that moment BY
# CONSTRUCTION. Warning Lead that the cockpit is about to kill the very
# call that triggered the warning is pure self-reference, and it is the
# only child guaranteed to be there on every single done-close.
# #635: Scaffolding processes that are safe to terminate on done-close.
# Generic node/chrome/chromium/playwright removed — these names catch too
# much real work (npm test, vitest, jest all run as node; Playwright tests
# as playwright). MCP helpers are now distinguished by cmdline/ppid via
# is_mcp_helper_process() instead.
GENERIC_SCAFFOLDING_PROCESS_NAMES: tuple[str, ...] = (
    "takkub",
    "takkub.exe",
)


def normalize_process_name(name: str) -> str:
    """Lowercase a process name and drop a trailing ``.exe`` so the same
    scaffolding entry matches both the Windows and POSIX spelling."""
    normalized = name.strip().lower()
    if normalized.endswith(".exe"):
        normalized = normalized[: -len(".exe")]
    return normalized


def scaffolding_process_names_for(provider: str) -> frozenset[str]:
    """Normalized (``normalize_process_name``) set of process names that are
    *expected* scaffolding under a live ``provider`` pane — this provider's
    own confirmed ``scaffolding_process_names``, the all-platform cockpit
    baseline (``GENERIC_SCAFFOLDING_PROCESS_NAMES``) and the Windows-universal
    ConPTY baseline (``GENERIC_SCAFFOLDING_PROCESS_NAMES_WIN32``) when running
    on Windows. Unknown provider name → baselines only, same as an
    unrecognized name having no provider-specific scaffolding confirmed.
    """
    spec = PROVIDER_REGISTRY.get(provider)
    own = spec.scaffolding_process_names if spec is not None else ()
    win32 = GENERIC_SCAFFOLDING_PROCESS_NAMES_WIN32 if sys.platform == "win32" else ()
    return frozenset(
        normalize_process_name(n) for n in (*own, *GENERIC_SCAFFOLDING_PROCESS_NAMES, *win32)
    )


def spec_for(provider: str) -> ProviderSpec | None:
    """Return the ProviderSpec for *provider*, or None if not registered."""
    return PROVIDER_REGISTRY.get((provider or "").strip().lower())
