"""AutoResumeMixin — limit-aware auto-resume (🌙).

Mixed into ``Orchestrator``. Builds on the existing rate-limit watchdog
(``_rate_limit_suppressed`` in orchestrator.py) which already detects
**signal (a)** — the usage-limit banner text on the pane, via
``pty_session.rate_limit_reset_at()`` and its marker list — and records the
reset epoch in ``PaneState.rate_limited_until``. This module adds:

* **signal (b)** — for Claude panes, an independent confirmation via the
  profile's ``limit_status`` telemetry (every limit window it reports —
  five-hour AND the weekly ones), fetched off the Qt thread so a slow/offline
  network call never blocks the watchdog tick. Both signals must agree before
  a Claude pane is parked. Other providers go through their own usage probe
  the same way (#704) and fall back to the banner (signal (a)) alone when
  that probe stays inconclusive.
* **park** — once confirmed, notify the Lead once and stop poking the pane
  (the idle-reminder suppression already in ``_rate_limit_suppressed``
  handles the "stop nagging" half).
* **wake** — a one-shot ``QTimer`` fires at the reported reset time (+
  buffer) and injects a "continue the pending task" nudge directly into the
  TEAMMATE pane — not just a Lead notice — so work actually resumes. #322:
  right before injecting, re-checks the limit banner is still showing — a
  Claude Code 2.1.234+ pane may have already auto-continued the interrupted
  turn on its own by wake time, and pasting a nudge on top of live
  generation would race it (same class as the A3 draft-hold incident). If
  the banner already cleared, the wake is a no-op beyond clearing state and
  notifying Lead that the CLI resumed itself.
* **caps** — at most ``auto_resume.MAX_PARK_ROUNDS`` park→wake cycles per
  pane per assigned task, and an immediate permanent stop if the pane
  re-hits the limit within ``auto_resume.RELIMIT_GRACE_S`` of waking (the
  fresh window is exhausted too, or the task itself is pathological) —
  either way auto-resume hands the decision back to the Lead instead of
  looping.

Entirely inert when ``auto_resume.is_enabled()`` is False (the default): the
pre-existing notify-only behaviour is completely unchanged.

Scope guard: only ever acts on a pane that has an outstanding assigned task
(``PaneState.last_assigned_task`` truthy) — never generates new work.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QTimer

from . import auto_resume
from .agent_pane import AgentPane
from .config import RUNTIME_DIR
from .lead_inbox import _delayed_enter
from .limit_status import UsageData, fetch_usage_shared
from .orchestrator_text import _human_duration, _log_event, defang_quota_markers
from .provider_config import CLAUDE, effective_provider_for
from .roles import LEAD
from .spawn_engine import PaneState

# #930: QTimer takes a signed 32-bit ms delay (~24.8 days); a monthly meter
# reset overflows it. Longer waits re-arm in hops of at most this size.
_MAX_TIMER_HOP_MS = 2_000_000_000


def _single_shot_at(fire_at: float, callback) -> None:
    """Run ``callback`` at wall-clock ``fire_at`` however far away it is."""
    delay_ms = max(0, int((fire_at - time.time()) * 1000))
    if delay_ms > _MAX_TIMER_HOP_MS:
        QTimer.singleShot(_MAX_TIMER_HOP_MS, lambda: _single_shot_at(fire_at, callback))
    else:
        QTimer.singleShot(delay_ms, callback)


def quota_reprobe_verdict(usage, recorded_reset_at: float, now: float) -> tuple[str, float]:
    """#663: classify one usage probe of a quota-hit provider. Pure.

    Returns `("clear", 0.0)` when the provider is usable again (active
    status AND utilization below `QUOTA_REPROBE_EXHAUSTED_PERCENT`, or its
    own reset time already passed), `("extend", ts)` when the provider
    reports a LATER reset than the banner did (so the stall self-corrects
    upward too), else `("keep", 0.0)` — including every error/unsupported
    probe, which must never clear a stall on its own."""
    from .provider_usage import STATUS_ACTIVE

    if usage is None or getattr(usage, "status", None) != STATUS_ACTIVE:
        return "keep", 0.0
    resets_at = getattr(usage, "resets_at", None)
    resets_ts = 0.0
    if resets_at is not None:
        try:
            resets_ts = float(resets_at.timestamp())
        except Exception:
            resets_ts = 0.0
    if resets_ts and resets_ts <= now:
        return "clear", 0.0
    # Every window the probe reports must be under the threshold — codex's
    # headline `utilization` is its 5h `primary` window only, so a weekly
    # (`secondary`) exhaustion used to read as "usable again" here.
    verdict, _ = _classify_utilizations(
        _window_utilizations(usage), auto_resume.QUOTA_REPROBE_EXHAUSTED_PERCENT
    )
    if verdict == "denied":
        return "clear", 0.0
    if resets_ts > recorded_reset_at + 60:
        return "extend", resets_ts
    return "keep", 0.0


# #514/#572: the reroute picker walks `provider_config.PROVIDER_RING` starting
# just after the provider that hit — no fixed favourite. Candidates that are
# disabled/uninstalled/still quota-hit/the --distinct-from counterpart's
# provider get skipped; see AutoResumeMixin._pick_reroute_provider. One ring
# shared with `effective_provider_for`'s pre-spawn skip and the spawn-failure
# hop so a fresh assign, a post-hit reroute and a failed launch all agree.


def _window_utilizations(usage) -> list[float | None]:
    """Every utilization figure *usage* reports, one entry per window, in
    one shape for claude's `UsageData` (`LimitWindow` objects: five_hour /
    seven_day / seven_day_sonnet) and a provider probe's `ProviderUsage`
    (dict rows: codex primary / secondary, gemini's per-tier groups) plus
    the probe's headline `utilization`. A `None` entry is a window the API
    listed without a figure — "unknown", never 0%."""
    if usage is None:
        return []
    utils: list[float | None] = []
    for window in getattr(usage, "windows", None) or ():
        util = (
            window.get("utilization")
            if isinstance(window, dict)
            else getattr(window, "utilization", None)
        )
        utils.append(float(util) if isinstance(util, (int, float)) else None)
    headline = getattr(usage, "utilization", None)
    if isinstance(headline, (int, float)):
        utils.append(float(headline))
    return utils


def _classify_utilizations(utils: list[float | None], threshold: float) -> tuple[str, float]:
    """Pure tri-state over `_window_utilizations` output: `"confirmed"` when
    ANY known window is at/over *threshold* (a single exhausted window —
    the weekly one included — blocks the pane for as long as IT lasts),
    `"denied"` only when there is at least one figure and EVERY window is
    known and under it, else `"unknown"`. Second item is the highest known
    figure (0.0 when none) — the window that matters for the Lead notice."""
    known = [u for u in utils if u is not None]
    worst = max(known) if known else 0.0
    if any(u >= threshold for u in known):
        return "confirmed", worst
    if known and len(known) == len(utils):
        return "denied", worst
    return "unknown", worst


def _usage_denies_limit(
    usage: UsageData | None, threshold: float = auto_resume.CONFIRM_UTILIZATION_PCT
) -> tuple[bool, float]:
    """#704 counterpart of `_usage_confirms_limit`: `(True, pct)` only when
    the profile's telemetry POSITIVELY says EVERY limit window is far from
    exhausted — a known utilization figure under *threshold* for each of
    them. None / no windows / any window without a figure / any window at
    or over the threshold → `(False, 0.0)`: "can't tell" is never "not
    limited", and a weekly window at 100% with a fresh five-hour window is
    a real hit, not a false positive (review 2026-09-23)."""
    verdict, pct = _classify_utilizations(_window_utilizations(usage), threshold)
    return (True, pct) if verdict == "denied" else (False, 0.0)


# ── same-provider account switch ──────────────────────────────────────────
# (provider, account profile name) → epoch its usage window resets. Process
# memory only: a restart forgets, and the next hit simply records it again.
_ACCOUNT_LIMIT_UNTIL: dict[tuple[str, str], float] = {}
# Providers whose accounts the cockpit can point a single pane at
# (CLAUDE_CONFIG_DIR / CODEX_HOME). agy/opencode/cursor have no per-pane
# account knob — a quota hit there goes straight to the provider reroute.
ACCOUNT_SWITCH_PROVIDERS = frozenset({"claude", "codex"})


# Usage meter as the PRIMARY limit signal (user 2026-10-08: "why read the
# screen instead of the meter?"). The on-screen banner stays as the fallback
# for the gap between meter polls (5 min) or with auto-fetch switched off.
METER_SPENT_PCT = 100.0  # a working pane on this account is blocked now
METER_PRESPAWN_PCT = 95.0  # don't START new work on an account this close
METER_MAX_AGE_S = 900.0  # older snapshots are not trusted to block anything


# #931: the provider rejected the pinned model for this account (codex prints
# its 400 JSON; "not supported when using Codex with a ChatGPT account").
_MODEL_UNSUPPORTED_RE = re.compile(
    r"\"code\"\s*:\s*\"model_not_found\"|model is not supported when using", re.IGNORECASE
)


def model_unsupported_shown(lines: list[str]) -> bool:
    """The pane's latest output is the provider refusing its pinned model."""
    return any(_MODEL_UNSUPPORTED_RE.search(line) for line in lines[-30:])


def codex_footer_spent(lines: list[str]) -> bool:
    """The active Codex status footer reports no remaining quota in a window."""
    return any(
        re.search(r"\b(?:5h|weekly)\s+0%\s+left\b", line, re.IGNORECASE) for line in lines[-8:]
    )


def _parse_iso_epoch(raw: object) -> float | None:
    if not raw:
        return None
    try:
        from datetime import datetime

        return datetime.fromisoformat(str(raw)).timestamp()
    except ValueError:
        return None


def meter_reset_at(
    provider: str, home: Path | None, threshold: float, now: float | None = None
) -> float | None:
    """When the account in *home* is at/over *threshold* % in any window per
    the cached usage meter: the epoch it frees up (latest reset among the
    spent windows). None = not spent, unknown, or the snapshot is too old.
    Cache read only — safe on the Qt main thread."""
    if home is None:
        return None
    now = time.time() if now is None else now
    try:
        from .provider_usage import STATUS_ACTIVE, get_store

        usage = get_store().get_account_usage(provider, home)
    except Exception:
        return None
    if usage is None or usage.status != STATUS_ACTIVE:
        return None
    fetched = usage.fetched_at.timestamp() if usage.fetched_at else 0.0
    if not fetched or now - fetched > METER_MAX_AGE_S:
        return None
    windows = list(usage.windows or [])
    raw = (usage.raw_data or {}).get("windows")
    if not windows and isinstance(raw, list):
        windows = [w for w in raw if isinstance(w, dict)]
    has_windows = bool(windows)
    # Model-scoped windows (claude's seven_day_sonnet) don't block the whole
    # account — a full Sonnet week still runs Opus.
    windows = [
        w
        for w in windows
        if not any(tag in str(w.get("name", "")).lower() for tag in ("sonnet", "opus"))
    ]
    # A spent window whose reset time has already passed is free again (the
    # snapshot just predates the reset); one with no reset time still blocks.
    spent_resets: list[float] = []
    for w in windows:
        pct = w.get("utilization")
        if isinstance(pct, (int, float)) and pct >= threshold:
            reset = _parse_iso_epoch(w.get("resets_at"))
            if reset is None or reset > now:
                spent_resets.append(reset or 0.0)
    if not has_windows and isinstance(usage.utilization, (int, float)):
        if usage.utilization >= threshold:
            reset = usage.resets_at.timestamp() if usage.resets_at else None
            if reset is None or reset > now:
                spent_resets.append(reset or 0.0)
    if not spent_resets:
        return None
    latest = max(spent_resets)
    # A spent window without a usable reset time still blocks — back off an
    # hour rather than claiming it is free.
    return latest if latest > now else now + 3600.0


def pane_account_home(project: str, provider: str, account: str | None) -> Path | None:
    """Home of the account a pane runs on (its override, else the project's)."""
    try:
        from .user_profile import profile_for, profile_home

        return profile_home(provider, account or profile_for(project, provider))
    except Exception:
        return None


def account_limited(provider: str, name: str, now: float | None = None) -> bool:
    until = _ACCOUNT_LIMIT_UNTIL.get((provider, name), 0.0)
    return until > (time.time() if now is None else now)


def _account_logged_in(provider: str, home: Path) -> bool:
    """A login exists in *home* itself (never the OS-wide fallback files)."""
    try:
        if provider == "codex":
            return (home / "auth.json").is_file()
        if (home / ".credentials.json").is_file():
            return True
        # macOS keeps the token in the keychain; the dir still records the
        # signed-in account.
        data = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
        return bool((data or {}).get("oauthAccount"))
    except (OSError, ValueError, AttributeError):
        return False


def _account_identity(provider: str, home: Path) -> str:
    try:
        from . import usage_shared

        if provider == "codex":
            return usage_shared.codex_identity(home) or ""
        return usage_shared.claude_identity(home) or ""
    except Exception:
        return ""


def _account_exhausted(provider: str, home: Path) -> bool:
    """Best-effort: does *home*'s own cached telemetry show a spent window?
    Unknown → False (the switch is cheap to undo: a hit there just moves on)."""
    try:
        if provider == CLAUDE:
            verdict, pct = confirm_verdict_for_provider(CLAUDE, home)
            return verdict == "confirmed" or pct >= auto_resume.QUOTA_REPROBE_EXHAUSTED_PERCENT
        from .provider_usage import get_store

        usage = get_store().get_account_usage(provider, home)
        if usage is None:
            return False
        verdict, _pct = _classify_utilizations(
            _window_utilizations(usage), auto_resume.QUOTA_REPROBE_EXHAUSTED_PERCENT
        )
        return verdict == "confirmed"
    except Exception:
        return False


def pick_reroute_account(
    project: str, hit_provider: str, current: str | None, reset_at: float
) -> str | None:
    """Another logged-in, not-spent account of *hit_provider* to move a
    limit-hit task to, or None. Records *current* as limited until
    *reset_at* so the pick never bounces back to it, and skips profiles that
    are the same account under another name."""
    if hit_provider not in ACCOUNT_SWITCH_PROVIDERS:
        return None
    from .user_profile import profile_for

    current = current or profile_for(project, hit_provider)
    now = time.time()
    _ACCOUNT_LIMIT_UNTIL[(hit_provider, current)] = reset_at if reset_at > now else now + 3600.0
    return _first_usable_account(hit_provider, current, now)


def account_with_fresh_headroom(provider: str, now: float | None = None) -> str | None:
    """A logged-in account of *provider* whose FRESH meter snapshot shows
    room below the pre-spawn line and that isn't recorded spent; None when
    no account can prove it is usable (a stale/missing snapshot proves
    nothing — never clear a stall on a guess)."""
    now = time.time() if now is None else now
    try:
        from .provider_usage import STATUS_ACTIVE, get_store
        from .user_profile import profile_home, profiles_for_provider

        store = get_store()
        for prof in profiles_for_provider(provider):
            name = str(prof.get("name") or "")
            home = profile_home(provider, name) if name else None
            if home is None or account_limited(provider, name, now):
                continue
            if not _account_logged_in(provider, home):
                continue
            usage = store.get_account_usage(provider, home)
            fetched = usage.fetched_at.timestamp() if usage and usage.fetched_at else 0.0
            if usage is None or usage.status != STATUS_ACTIVE or now - fetched > METER_MAX_AGE_S:
                continue
            if meter_reset_at(provider, home, METER_PRESPAWN_PCT, now) is None:
                return name
    except Exception:
        return None
    return None


def account_for_spawn(project: str, provider: str) -> str | None:
    """The account a NEW pane should start on instead of the project's own,
    while the project's account is still known to be spent (a done() closes
    the switched pane, so the next task would otherwise boot straight back
    onto the limit). None = use the project's account.

    Under the `park` policy (no `account_failover` opt-in) this is always
    None (#875): the user asked to wait on their own account, so a fresh
    pane starts there too and parks like the one before it."""
    if provider not in ACCOUNT_SWITCH_PROVIDERS:
        return None
    if not auto_resume.account_switch_allowed(project):
        return None
    try:
        from .user_profile import profile_for, profile_home

        current = profile_for(project, provider)
        now = time.time()
        # Spent = a recorded hit, or the usage meter already at the
        # pre-spawn line — start elsewhere instead of walking into the wall.
        if not account_limited(provider, current, now) and (
            meter_reset_at(provider, profile_home(provider, current), METER_PRESPAWN_PCT, now)
            is None
        ):
            return None
        # Spawn runs on the Qt main thread: no live probe here (a claude
        # probe is a network call) — memory + the meter's cached numbers.
        return _first_usable_account(provider, current, now, check_telemetry=False)
    except Exception:
        return None


def _first_usable_account(
    provider: str, current: str, now: float, *, check_telemetry: bool = True
) -> str | None:
    from .user_profile import profile_home, profiles_for_provider

    hit_provider = provider
    cur_home = profile_home(hit_provider, current)
    cur_id = _account_identity(hit_provider, cur_home) if cur_home else ""
    for prof in profiles_for_provider(hit_provider):
        name = str(prof.get("name") or "")
        if not name or name == current or account_limited(hit_provider, name, now):
            continue
        home = profile_home(hit_provider, name)
        if home is None or not _account_logged_in(hit_provider, home):
            continue
        try:
            if cur_home is not None and home.resolve() == cur_home.resolve():
                continue
        except OSError:
            pass
        if cur_id and _account_identity(hit_provider, home) == cur_id:
            continue
        meter_until = meter_reset_at(hit_provider, home, METER_PRESPAWN_PCT, now)
        if meter_until is not None:
            _ACCOUNT_LIMIT_UNTIL[(hit_provider, name)] = meter_until
            continue
        if check_telemetry and _account_exhausted(hit_provider, home):
            _ACCOUNT_LIMIT_UNTIL[(hit_provider, name)] = now + 1800.0
            continue
        return name
    return None


def confirm_verdict_for_provider(
    provider: str, config_dir: Path | None, *, fresh_after: float = 0.0
) -> tuple[str, float]:
    """Blocking (network) tri-state probe of *provider* for the auto-resume
    confirm loop (#704): `("confirmed", pct)` — exhausted per its own
    telemetry; `("denied", pct)` — demonstrably not exhausted, the banner
    match was a false positive; `("unknown", 0.0)` — no probe / error /
    unsupported provider. Every error path is "unknown" on purpose: a
    network hiccup must neither park a pane nor clear a real stall."""
    if provider == CLAUDE:
        try:
            # Shared-state-aware: reuses a recent poller result and honours a
            # persisted 429 backoff instead of firing an extra request that
            # would re-arm the endpoint's penalty (see limit_status module
            # comment). A pane that just banner-reported a limit makes fresh
            # telemetry likely cached moments ago anyway.
            usage = fetch_usage_shared(config_dir, max_age_s=300.0) if config_dir else None
        except Exception:
            usage = None
        if _usage_confirms_limit(usage):
            return "confirmed", 100.0
        denied, pct = _usage_denies_limit(usage)
        return ("denied", pct) if denied else ("unknown", 0.0)
    try:
        from .provider_usage import STATUS_ACTIVE, fetch_provider_usage, get_store

        # A pre-hit snapshot cannot disprove a new banner. Probe the pane's
        # own account after the hit, never the provider-wide default account.
        p_usage = None
        if config_dir is not None:
            cached = get_store().get_account_usage(provider, config_dir)
            fetched = cached.fetched_at.timestamp() if cached and cached.fetched_at else 0.0
            if (
                cached is not None
                and time.time() - fetched <= METER_MAX_AGE_S
                and fetched >= fresh_after
            ):
                p_usage = cached
        if p_usage is None:
            p_usage = fetch_provider_usage(
                provider, config_dir=config_dir, max_age_s=0.0 if fresh_after else 290.0
            )
    except Exception:
        return "unknown", 0.0
    if p_usage is None or getattr(p_usage, "status", None) != STATUS_ACTIVE:
        return "unknown", 0.0
    if fresh_after:
        fetched = p_usage.fetched_at.timestamp() if p_usage.fetched_at else 0.0
        if fetched < fresh_after:
            return "unknown", 0.0
    # All windows, not the headline alone: codex's `utilization` is its 5h
    # `primary` window, so a weekly (`secondary`) exhaustion read "denied".
    verdict, pct = _classify_utilizations(
        _window_utilizations(p_usage), auto_resume.QUOTA_REPROBE_EXHAUSTED_PERCENT
    )
    return (verdict, pct) if verdict != "unknown" else ("unknown", 0.0)


def cached_verdict_for_provider(provider: str) -> tuple[str, float]:
    """`confirm_verdict_for_provider` without the network: reads only what
    the usage store already holds. For callers on the Qt thread (#1112 — the
    reroute picker ran a live Codex usage round trip there and froze the UI
    for 10.6 s). No figure yet → "unknown", and a background refresh is
    kicked so the next pick has one."""
    try:
        from .provider_usage import STATUS_ACTIVE, get_store

        store = get_store()
        usage = store.get(provider)
        if usage is None or getattr(usage, "status", None) != STATUS_ACTIVE:
            store.refresh_now(provider)
            return "unknown", 0.0
        verdict, pct = _classify_utilizations(
            _window_utilizations(usage), auto_resume.QUOTA_REPROBE_EXHAUSTED_PERCENT
        )
    except Exception:
        return "unknown", 0.0
    return (verdict, pct) if verdict != "unknown" else ("unknown", 0.0)


def _usage_confirms_limit(
    usage: UsageData | None, threshold: float = auto_resume.CONFIRM_UTILIZATION_PCT
) -> bool:
    """Pure signal-(b) check: does the profile's own usage telemetry agree
    that a limit window — five-hour OR weekly — is (near-)exhausted?

    None (offline / no credentials / fetch error) or no window with a figure
    at/over *threshold* → False. Conservative on purpose: an unconfirmed
    signal (a) alone must never park a pane."""
    return _classify_utilizations(_window_utilizations(usage), threshold)[0] == "confirmed"


# ── status-dump helpers (#158) — pure, no Qt/network, safe on a mock pane ──


def _pane_mid_turn(pane) -> bool:
    """#938: the pane is streaming a turn right now (fresh output, not at its
    ready prompt) — proof its provider is still serving it. Any doubt → False."""
    try:
        sess = getattr(pane, "session", None)
        if sess is None:
            return False
        quiet = sess.seconds_since_output()
        if not isinstance(quiet, (int, float)) or quiet > 10.0:
            return False
        return sess.is_at_ready_prompt() is False
    except Exception:
        return False


def _pane_cwd(pane: AgentPane | None) -> str | None:
    """Best-effort task cwd for *pane* — used to locate the working tree for
    the git-status half of the give-up dump. None on anything unexpected
    (no pane, torn-down pane, a bare mock in tests) rather than raising."""
    if pane is None:
        return None
    cwd = getattr(pane, "_session_cwd", None)
    return cwd if isinstance(cwd, str) and cwd else None


def _pane_output_tail(
    pane: AgentPane | None, *, max_lines: int = auto_resume.GIVE_UP_TAIL_LINES
) -> str:
    """Last non-blank lines of *pane*'s visible screen, newest at the bottom.

    Diagnostic only: this is what the Lead sees when auto-resume gives up, to
    judge whether the task actually finished before the pane went quiet.
    Never raises — a dead session or a bare mock pane in tests just yields ""."""
    if pane is None or pane.session is None:
        return ""
    try:
        lines = [ln.rstrip() for ln in pane.session.display_lines() if ln.strip()]
    except Exception:
        return ""
    # #704: this tail is quoted into the Lead pane (takeover brief, give-up
    # dump) — a quota-hit pane's own banner must not re-trigger detection
    # there.
    return defang_quota_markers("\n".join(lines[-max_lines:]))


def _progress_marker_path(project: str, role: str) -> Path:
    """``RUNTIME_DIR/progress/<project>/<role>.json`` — one file per pane,
    overwritten on every park/give-up/wake transition."""
    day_dir = RUNTIME_DIR / "progress" / project
    try:
        day_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return day_dir / f"{role}.json"


def _write_progress_marker(
    project: str,
    role: str,
    ps: PaneState,
    pane: AgentPane | None,
    *,
    status: str,
    reason: str = "",
) -> Path | None:
    """Persist a recovery snapshot of the parked task to disk (#158).

    Written by the orchestrator itself — never depends on the agent process
    cooperating — so the pending task's last-known state (task text, cwd,
    visible output) survives even if the pane later dies mid-park without
    ever reporting `takkub done`. Returns the path on success, None on a
    write failure (disk full, permissions) — diagnostic only, never fatal."""
    marker = {
        "status": status,  # "parked" | "gave_up" | "resumed" | "rerouted"
        "reason": reason,
        "role": role,
        "project": project,
        "ts": time.time(),
        "task": ps.last_assigned_task or "",
        "task_file": ps.last_assigned_task_file,
        "cwd": _pane_cwd(pane),
        "output_tail": _pane_output_tail(pane),
        "park_rounds": ps.limit_park_rounds,
        # #495: the wake QTimer + PaneState.rate_limited_until only live in
        # memory — a cockpit restart drops both. Persisting the reset epoch
        # (and which provider tripped it) here lets `_restore_parked_pane`
        # re-arm the same wake after a restart instead of the park silently
        # vanishing. Only meaningful while status == "parked"; left at 0.0
        # for "gave_up"/"resumed" writes since nothing should resume those.
        "reset_at": ps.rate_limited_until if status == "parked" else 0.0,
        "quota_provider": ps.quota_provider or "",
    }
    path = _progress_marker_path(project, role)
    try:
        path.write_text(json.dumps(marker, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        return None
    return path


def _read_progress_marker(project: str, role: str) -> dict | None:
    """Best-effort read-back of the marker `_write_progress_marker` writes.

    None on anything unexpected — no marker written yet, corrupt JSON, or a
    permissions error — never raises."""
    path = _progress_marker_path(project, role)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


_TAKEOVER_BRIEF_HEAD = "[system] Lead provider takeover"
_TAKEOVER_BRIEF_TAIL = "queued durably and delivered to this current Lead."


def _strip_takeover_briefs(tail: str) -> str:
    """Drop any earlier takeover brief still visible on the old Lead's
    screen, so the next brief quotes real output instead of nesting the
    previous brief (which nests the one before it, ...) — the #699 loop
    grew one level per 5 s tick."""
    if _TAKEOVER_BRIEF_HEAD not in tail:
        return tail
    kept: list[str] = []
    skipping = False
    for line in tail.splitlines():
        if _TAKEOVER_BRIEF_HEAD in line:
            skipping = True
            continue
        if skipping:
            if _TAKEOVER_BRIEF_TAIL in line:
                skipping = False
            continue
        kept.append(line)
    return "\n".join(kept)


def _lead_provider_takeover_brief(
    project: str,
    pane: AgentPane | None,
    hit_provider: str,
    new_provider: str,
    panes: dict,
    *,
    manual: bool = False,
    cause: str = "",
) -> str:
    """Build the cross-provider context a replacement Lead can safely use.

    *cause* (#1032): why the Lead moved when it was not a quota hit (its CLI
    died at bootstrap) — the brief must not tell the new Lead a quota story.

    CLI session ids are provider-specific, so a quota reroute cannot use
    ``--resume``. The managed Lead context covers durable project memory;
    this brief supplies the missing live layer: the old Lead's transcript
    location/output tail and every teammate that may report while the new
    Lead is booting.
    """
    lines = [
        "[system] Lead provider takeover",
        (
            f"The previous Lead ({hit_provider}) was replaced by the user. "
            if manual
            else (
                f"The previous Lead ({hit_provider}) could not start: {cause}. "
                if cause
                else f"The previous Lead ({hit_provider}) hit its quota. "
            )
        )
        + f"You are the replacement Lead on {new_provider}; continue coordinating the same unfinished work.",
        f"You are still the agent-takkub Lead for project {project}. Only the account/provider "
        "has changed; your cockpit role, unfinished tasks and team policy have not. "
        "This is a fresh CLI session, so before substantive action run `takkub context read` "
        "and read its complete output, then `takkub context status` and `takkub team status`. "
        "If bootstrap fails, stop substantive work and report the actual failure; use "
        "`takkub doctor` for diagnostics rather than continuing as an independent coding agent.",
        "Honor the effective team setting: solo-lead permits direct implementation and "
        "self-verification; auto follows task sizing; full delegates through enabled visible "
        "positions using `takkub assign --mode pane`. Do not change the team setting or "
        "substitute provider-native subagents for requested cockpit positions. Inspect "
        "`takkub list`, `takkub inbox` and the sources below before deciding or assigning work. "
        "Specialists report with `takkub progress` / `takkub done`; Lead coordinates and "
        "must not call `takkub done` as a specialist or silently duplicate an active task.",
    ]
    transcript = getattr(pane, "_transcript_path", None) if pane is not None else None
    if isinstance(transcript, str) and transcript:
        lines.append(f"Previous Lead transcript: {transcript}")
    tail = _strip_takeover_briefs(_pane_output_tail(pane))
    if tail:
        lines.extend(["Previous Lead's latest visible output:", "```text", tail, "```"])
    active: list[str] = []
    for role, teammate in panes.items():
        if role == LEAD.name:
            continue
        state = getattr(teammate, "state", "unknown")
        provider = getattr(getattr(teammate, "model", None), "provider_name", None)
        active.append(f"- {role}: {state}" + (f" ({provider})" if provider else ""))
    if active:
        lines.extend(["Roles still in flight:", *active])
    else:
        lines.append("No other live role is registered right now.")
    lines.append(
        "Reports that finish during this handover are queued durably and delivered to this current Lead."
    )
    return "\n\n".join(lines)


class AutoResumeMixin:
    """Methods assume `self` is an `Orchestrator` (SpawnEngineMixin's
    `_ps`/`_pane_state`/`_panes_by_project`, LeadInboxMixin's `_notify_lead`,
    and the `limitUsageConfirmed` signal declared on the class)."""

    # ── entry point — called from the idle watchdog once signal (a) fired ──
    def _maybe_auto_resume_park(self, project: str, role: str, pane: AgentPane, now: float) -> None:
        """Called on every watchdog tick while `pane` is already known
        rate-limited (`_rate_limit_suppressed` returned True this tick).

        No-op unless auto-resume is ON, the pane has an outstanding task,
        and this episode hasn't already been parked/confirmed/given up."""
        if not auto_resume.is_enabled():
            return
        key = f"{project}::{role}"
        ps = self._ps(key)
        is_lead = role == LEAD.name
        if not ps.last_assigned_task and not is_lead:
            return  # scope guard: never touch a pane with no pending task
        if (
            not ps.limit_parked
            and (ps.limit_park_rounds or ps.limit_park_stopped)
            and ps.limit_park_wake_ts
            and (now - ps.limit_park_wake_ts) >= auto_resume.PARK_EPISODE_RESET_S
        ):
            # #902: a new usage episode, not a park loop — fresh budget.
            _log_event(
                "pane_limit_rounds_reset",
                role=role,
                project=project,
                rounds=ps.limit_park_rounds,
                since_wake_s=int(now - ps.limit_park_wake_ts),
            )
            ps.limit_park_rounds = 0
            ps.limit_park_stopped = False
            ps.limit_park_wake_ts = 0.0
        if ps.limit_park_stopped or ps.limit_parked or ps.limit_confirm_pending:
            return  # already parked, already confirming, or already gave up
        if ps.quota_reroute_pending:
            return  # #699: a reroute is mid-flight (close → 2 s respawn timer)

        # Re-limited soon after being woken → the fresh window is exhausted
        # too (or the task is pathological). Stop for good instead of
        # looping park→wake forever.
        if ps.limit_park_wake_ts and (now - ps.limit_park_wake_ts) < auto_resume.RELIMIT_GRACE_S:
            self._give_up_auto_resume(project, role, ps, reason="relimit_within_grace")
            return

        if ps.limit_park_rounds >= auto_resume.MAX_PARK_ROUNDS:
            self._give_up_auto_resume(project, role, ps, reason="round_cap")
            return

        if not ps.rate_limited_until:
            return  # signal (a) not actually recorded yet on this pane state

        # #704: every provider goes through the confirm loop now.
        # `_do_confirm_usage_fetch` picks the probe per the provider that
        # actually hit (`ps.quota_provider`, stamped by the detector from the
        # pane's live model — a rerouted Lead running codex is "codex" here
        # even though `effective_provider_for("lead")` still says claude):
        # claude → the profile's limit_status window, codex/gemini → the
        # #663 `fetch_provider_usage` probe. A provider with no usable probe
        # (opencode/cursor, or a fetch error) answers "unknown", and the
        # pane's own screen decides (`_on_limit_usage_unknown`). An explicit
        # "not exhausted" answer clears the episode as a false positive
        # (`_on_limit_usage_denied`).
        if ps.limit_confirm_first_attempt_ts == 0.0:
            ps.limit_confirm_first_attempt_ts = now
        elif (now - ps.limit_confirm_first_attempt_ts) >= auto_resume.CONFIRM_FALLBACK_TIMEOUT_S:
            # #595: signal (b) never confirmed within the bound — real
            # incident had this retry every ~5s tick for 2h51m+ (1637
            # `pane_limit_confirm_failed` events) with zero reroute. Fall
            # back to signal (a) alone rather than sit silent indefinitely.
            screen = self._screen_quota_verdict(project, role, ps)
            _log_event(
                "pane_limit_confirm_timeout_fallback",
                role=role,
                project=project,
                waited_s=int(now - ps.limit_confirm_first_attempt_ts),
                screen=screen,
            )
            if screen == "blocked":
                self._reroute_or_park(project, role, ps)
            else:
                # Three minutes on, the pane has printed past the banner or
                # scrolled it away: it was never stopped by it (#1009).
                self._clear_quota_false_positive(project, role, ps, None)
            return

        if (now - ps.limit_confirm_last_attempt_ts) < auto_resume.CONFIRM_RETRY_INTERVAL_S:
            return  # last fetch too recent — wait before firing another
        ps.limit_confirm_last_attempt_ts = now

        ps.limit_confirm_pending = True
        self._confirm_limit_via_usage_async(project, role)

    def _give_up_auto_resume(self, project: str, role: str, ps: PaneState, *, reason: str) -> None:
        ps.limit_park_stopped = True
        if reason == "relimit_within_grace":
            why = "ชน limit ซ้ำเร็วเกินไปหลังปลุก"
        elif reason == "no_fallback_park_disabled":
            why = "ชนโควตา, ไม่มี provider อื่นให้ reroute และ park-fallback ปิดอยู่ใน Settings"
        elif reason == "reroute_round_cap":
            why = f"ย้าย provider ครบ {auto_resume.MAX_REROUTE_ROUNDS} รอบแล้วยังชนโควตา"
        elif reason == "respawn_noop":
            why = "reroute ปิด pane เดิมไม่สำเร็จ (pane ยังรันอยู่) — หยุดก่อนจะวน"
        else:
            why = f"park/wake ครบ {auto_resume.MAX_PARK_ROUNDS} รอบแล้ว"
        pane = self._panes_by_project.get(project, {}).get(role)
        cwd = _pane_cwd(pane)
        tail = _pane_output_tail(pane)
        marker_path = _write_progress_marker(
            project, role, ps, pane, status="gave_up", reason=reason
        )

        task = ps.last_assigned_task or ""
        task_preview = task[: auto_resume.GIVE_UP_TASK_PREVIEW_CHARS].strip()
        if len(task) > auto_resume.GIVE_UP_TASK_PREVIEW_CHARS:
            task_preview += "…"

        # #158: a pane that gave up mid-task isn't proof the task failed — it
        # may well have finished and just never got to run `takkub done`
        # before the window ran out again. Dump enough state (task, last
        # visible output, and — async below — a git-status check of its cwd)
        # for the Lead to verify before discarding or reassigning the work.
        dump = [
            f"🌙⚠️ [auto-resume] {role} ({project}) หยุด auto-resume ให้ task นี้ "
            f"({why}) — ตัดสินใจต่อเอง (nudge ต่อ/มอบงานใหม่)",
            "⚠️ hint: งานอาจเสร็จสมบูรณ์แล้วแต่ยังไม่ได้รายงานผ่าน `takkub done` "
            "(ชน limit ก่อนได้รายงาน) — ตรวจสอบสถานะจริงก่อน discard/reassign",
        ]
        if task_preview:
            dump.append(f"📋 task ที่ค้าง: {task_preview}")
        if tail:
            dump.append(f"🖥️ output ท้าย pane:\n{tail}")
        if marker_path is not None:
            dump.append(f"📄 status dump เต็ม: {marker_path}")
        msg = "\n".join(dump)

        self._notify_lead(
            project, msg, from_role=role, note=reason, kind="limit-autoresume-stopped"
        )
        _log_event("pane_limit_autoresume_stopped", role=role, project=project, reason=reason)
        if cwd:
            # Non-blocking (QProcess, not subprocess.run) — reuses the same
            # git-status-in-cwd check `done()` already runs for the
            # requires-commit warning, so a dirty tree gets its own follow-up
            # Lead message instead of racing the notice above.
            self._check_uncommitted_async(project, role, cwd)

    # ── quota-hit reroute (#514) ─────────────────────────────────────────
    # A quota-hit pane's task moves to another available provider
    # immediately instead of waiting out the window — the pre-#514 park
    # behaviour above is now only the fallback when NOTHING else can take
    # the task right now (forced-identity role, every other provider
    # disabled/uninstalled/itself still quota-hit, or the only remaining
    # candidate is the --distinct-from counterpart's own provider).
    def _running_account(self, project: str, role: str, ps: PaneState | None) -> str | None:
        """Account the live pane runs on (`Orchestrator._pane_running_account`),
        falling back to PaneState on hosts/test doubles without it."""
        probe = getattr(self, "_pane_running_account", None)
        if callable(probe):
            try:
                return probe(project, role)
            except Exception:
                pass
        override = getattr(ps, "account_override", None)
        return override if isinstance(override, str) and override else None

    def _reroute_unsupported_model(self, project: str, role: str, pane, provider: str) -> bool:
        """#931: a pane whose provider refuses its pinned model never starts
        the task — it used to be closed with the task lost. Move it to another
        provider (which drops the provider-specific pin) like a quota reroute.
        True when a reroute was started."""
        ps = self._pane_state.get(f"{project}::{role}")
        if ps is None or role == LEAD.name or ps.quota_reroute_pending:
            return False
        if not ps.last_assigned_task:
            return False
        try:
            lines = pane.session.display_lines()
        except Exception:
            return False
        if not model_unsupported_shown(lines):
            return False
        from .provider_config import pick_substitute_provider

        candidate = pick_substitute_provider({provider}, after=provider)
        _log_event(
            "pane_model_unsupported",
            role=role,
            project=project,
            provider=provider,
            to_provider=candidate,
        )
        if not candidate:
            return False
        self._reroute_pane_to_provider(
            project,
            role,
            ps,
            candidate,
            provider,
            0.0,
            cause=f"{provider} ไม่รองรับโมเดลที่ตั้งไว้กับบัญชีนี้ (model not supported)",
        )
        return True

    def _announce_quota_hit(self, project: str, role: str, ps: PaneState) -> None:
        """Record a hit the moment it is acted on — once per episode, and
        only for a hit that got this far (#1009: never announce a banner
        match that the confirm loop then takes back)."""
        if ps.quota_hit_announced:
            return
        ps.quota_hit_announced = True
        announce = getattr(self, "_notify_quota_hit", None)  # absent on bare doubles
        if announce is None:
            return
        pane = getattr(self, "_panes_by_project", {}).get(project, {}).get(role)
        try:
            announce(
                project,
                role,
                ps.quota_provider or "claude",
                ps.rate_limited_until,
                ps.quota_marker,
                pane,
            )
        except Exception:
            pass

    def _reroute_or_park(self, project: str, role: str, ps: PaneState) -> None:
        hit_provider = ps.quota_provider or "claude"
        reset_at = ps.rate_limited_until
        AutoResumeMixin._announce_quota_hit(self, project, role, ps)

        # Another logged-in account of the SAME provider first (user request
        # 2026-10-08): same CLI, same model/effort, only the quota changes —
        # the provider ring below is the fallback when every account is spent.
        # NOT under "park" (#875): park means "wait for MY reset, right
        # here" — an account hop is still the task moving somewhere the user
        # did not ask for. `account_switch_allowed` carries the opt-in.
        if ps.quota_reroute_count < auto_resume.MAX_REROUTE_ROUNDS and (
            auto_resume.account_switch_allowed(project)
        ):
            account = pick_reroute_account(
                project, hit_provider, self._running_account(project, role, ps), reset_at
            )
            if account is not None:
                self._reroute_pane_to_provider(
                    project, role, ps, hit_provider, hit_provider, reset_at, account=account
                )
                return

        # Only now is the PROVIDER out: no other account of it can take the
        # task. Recording it before the account pick marked codex "quota-hit"
        # while another codex account was free, and the provider-level
        # reprobe then announced a bogus "codex quota reset" off the default
        # account (prod 2026-10-08).
        if reset_at:
            from . import provider_state

            provider_state.set_quota_reset_at(hit_provider, reset_at)
            self._schedule_provider_quota_reset_notice(project, hit_provider, reset_at)

        policy = auto_resume.effective_quota_policy(project)
        park_wait_s = max(0.0, reset_at - time.time()) if reset_at else 0.0
        if (
            policy == auto_resume.QUOTA_POLICY_PARK
            and park_wait_s > auto_resume.park_max_wait_s(project)
            and ps.quota_reroute_count < auto_resume.MAX_REROUTE_ROUNDS
        ):
            # #951: "park" was meant for a short wait. A 5 h / 44 h reset left
            # the task frozen and the Lead re-assigning by hand — past the
            # limit the task moves to a free provider (#514); it parks only
            # when no other provider can take it.
            far_candidate = self._pick_reroute_provider(project, role, ps, hit_provider)
            if far_candidate is not None:
                _log_event(
                    "pane_quota_park_too_long_reroute",
                    role=role,
                    project=project,
                    hit_provider=hit_provider,
                    to_provider=far_candidate,
                    wait_s=int(park_wait_s),
                )
                self._reroute_pane_to_provider(
                    project, role, ps, far_candidate, hit_provider, reset_at
                )
                return
        if policy == auto_resume.QUOTA_POLICY_PARK:
            _log_event(
                "pane_quota_policy_park",
                role=role,
                project=project,
                hit_provider=hit_provider,
                account_failover=auto_resume.park_account_failover_enabled(project),
            )
            self._park_pane_for_limit(project, role, ps)
            return

        candidate = self._pick_reroute_provider(project, role, ps, hit_provider)
        if candidate is not None and ps.quota_reroute_count >= auto_resume.MAX_REROUTE_ROUNDS:
            # #699: bounded like park rounds — a task that keeps hitting a
            # wall on every provider stops here, visibly, instead of cycling.
            self._give_up_auto_resume(project, role, ps, reason="reroute_round_cap")
            return

        if candidate is not None:
            self._reroute_pane_to_provider(project, role, ps, candidate, hit_provider, reset_at)
            return

        if auto_resume.park_fallback_enabled():
            self._park_pane_for_limit(project, role, ps)
            return

        _log_event(
            "pane_quota_reroute_no_fallback",
            role=role,
            project=project,
            hit_provider=hit_provider,
        )
        self._give_up_auto_resume(project, role, ps, reason="no_fallback_park_disabled")

    def _pick_reroute_provider(
        self, project: str, role: str, ps: PaneState, hit_provider: str
    ) -> str | None:
        """The next available CLI this role's task can move to right now, or
        None when nothing qualifies.

        Forced-identity roles (`codex`/`gemini`/`opencode`/`cursor` as
        the role NAME — `provider_config.FORCED_ROLES`) never reroute: the
        role's whole identity IS that one CLI (see `provider_config`'s
        module docstring — "always X, the role's whole point"), so there is
        no other provider it could legitimately run as. Every other role
        (lead, backend, frontend, qa, reviewer, critic, custom roles, ...)
        can move to any registered provider that's actually usable."""
        from .provider_config import (
            FORCED_ROLES,
            PROVIDER_RING,
            configured_providers,
            pick_substitute_provider,
        )

        base_role = role.split("#", 1)[0].strip().lower()
        if base_role in FORCED_ROLES:
            return None

        exclude = {hit_provider}
        # #1110: an installed CLI the user never mapped to any position is not
        # a place to move their work to without asking.
        allowed = configured_providers(project)
        if allowed is not None:
            exclude.update(set(PROVIDER_RING) - allowed)
        if ps.distinct_from:
            counterpart_key = f"{project}::{ps.distinct_from}"
            counterpart_ps = self._pane_state.get(counterpart_key)
            counterpart_provider = None
            if counterpart_ps is not None:
                counterpart_provider = counterpart_ps.provider_override or (
                    counterpart_ps.quota_provider or None
                )
            if not counterpart_provider:
                counterpart_provider = effective_provider_for(ps.distinct_from, project)
            exclude.add(counterpart_provider)

        # Exclude configured providers (#791)
        exclude.update(auto_resume.effective_quota_exclude_providers(project))

        # #798: Find next substitute provider that is neither excluded nor critically low on quota
        ring = list(PROVIDER_RING)
        if hit_provider in ring:
            start = ring.index(hit_provider) + 1
            ordered_candidates = ring[start:] + ring[:start]
        else:
            ordered_candidates = ring

        for _ in range(len(ordered_candidates)):
            cand = pick_substitute_provider(exclude, after=hit_provider)
            if cand is None:
                break
            # Check if candidate has <10% quota remaining or is confirmed quota-hit (#798)
            try:
                # Qt thread: cached figures only, never a live probe (#1112).
                verdict, pct = cached_verdict_for_provider(cand)
                if verdict == "confirmed" or pct >= 90.0:
                    _log_event("reroute_candidate_low_quota", provider=cand, util=pct)
                    exclude.add(cand)
                    continue
            except Exception:
                pass
            return cand
        return None

    def _reroute_pane_to_provider(
        self,
        project: str,
        role: str,
        ps: PaneState,
        new_provider: str,
        hit_provider: str,
        reset_at: float,
        *,
        manual: bool = False,
        account: str | None = None,
        cause: str = "",
    ) -> None:
        """Close the quota-hit pane and respawn the SAME role on
        `new_provider`, resending its outstanding task with a short
        progress note. ``account`` (same provider): respawn on that
        user_profile account instead — `PaneState.account_override`. Mirrors `Orchestrator._auto_recover_stuck`'s
        close→snapshot→respawn shape — the closest existing precedent for
        "the pane itself is fine, only the provider under it needs to
        change" (no `--resume`, unlike that path: a different CLI can't
        resume another provider's session)."""
        pane = self._panes_by_project.get(project, {}).get(role)
        cwd = _pane_cwd(pane)
        task = ps.last_assigned_task or ""
        is_lead = role == LEAD.name
        progress_tail = _pane_output_tail(pane)
        transcript_path = getattr(pane, "_transcript_path", None)
        lead_takeover = (
            _lead_provider_takeover_brief(
                project,
                pane,
                hit_provider,
                new_provider,
                self._panes_by_project.get(project, {}),
                manual=manual,
                cause=cause,
            )
            if is_lead
            else ""
        )
        if is_lead and pane is not None and getattr(pane, "session", None) is not None:
            try:
                killed_children = self._live_non_scaffolding_children(
                    project, role, pane.session, sync=True
                )
            except Exception:
                killed_children = []
            if killed_children:
                lead_takeover += (
                    "\n\nProcesses killed with the previous Lead during replacement: "
                    + ", ".join(killed_children[:10])
                    + ("…" if len(killed_children) > 10 else "")
                    + ". Check whether any work needs to be restarted."
                )
        if is_lead and not manual:
            # Keep the original quota provider available for reset recovery
            # even though close() intentionally pops PaneState.
            self.__dict__.setdefault("_lead_quota_recovery", {}).setdefault(
                project, (hit_provider, cwd, lead_takeover, reset_at)
            )
        elif is_lead:
            self.__dict__.get("_lead_quota_recovery", {}).pop(project, None)
            self.__dict__.get("_lead_quota_recovery_spawned_at", {}).pop(project, None)
        key = f"{project}::{role}"
        reroute_count = 0 if manual else ps.quota_reroute_count + 1

        # Snapshot everything close() pops that must survive the respawn —
        # same fields _auto_recover_stuck snapshots, minus the session uuid
        # (not reusable across providers).
        snap_auto_chain = ps.auto_chain
        snap_requires_commit = ps.requires_commit_on_done
        snap_shard_total = ps.shard_total
        snap_pipeline_run_id = ps.pipeline_run_id
        snap_assign_base_sha = ps.assign_base_sha
        snap_assign_git_root = ps.assign_git_root
        snap_assign_dirty_snapshot = ps.assign_dirty_snapshot
        snap_assign_non_git = bool(ps.assign_non_git)
        snap_distinct_from = ps.distinct_from
        # #1017: a QA planner (`--plan --shards N`) rerouted mid-plan must still
        # fan out when the replacement reports its plan.
        snap_plan_fanout = ps.plan_fanout
        # This is the same registered assignment, not a fresh assign. Losing
        # its identity/scope here disconnects delivery and done from the
        # durable ledger, and resets its work budget on every quota switch.
        snap_assignment = {
            name: getattr(ps, name)
            for name in (
                "task_id",
                "last_assigned_task_file",
                "last_assigned_scope",
                "backlog_id",
                "assign_ts",
                "budget_task_text",
                "task_spec_confirmation_digest",
                "worktree",
            )
        }
        # A CLI-specific model/effort from the exhausted provider can make
        # the replacement fail at launch (e.g. Claude's model sent to Codex).
        # Same-provider manual replacement may keep those explicit choices.
        snap_model_override = ps.model_override if new_provider == hit_provider else None
        snap_effort_override = ps.effort_override if new_provider == hit_provider else None
        # Accounts belong to one provider: keep the pane's account only while
        # the provider stays the same, or take the one just picked.
        running_account = self._running_account(project, role, ps)
        snap_account = account or (running_account if new_provider == hit_provider else None)
        from_label = f"{hit_provider}/{running_account or 'project account'}"
        to_label = f"{new_provider}/{account}" if account else new_provider

        _write_progress_marker(
            project,
            role,
            ps,
            pane,
            status="rerouted",
            reason="manual_lead_replace" if manual else f"{from_label}->{to_label}",
        )
        human = _human_duration(max(0, reset_at - time.time())) if reset_at else "ไม่ทราบ"
        _log_event(
            "lead_manually_replaced" if manual else "pane_quota_rerouted",
            role=role,
            project=project,
            from_provider=hit_provider,
            to_provider=new_provider,
            round=reroute_count,
            **({"to_account": account} if account else {}),
        )
        if not is_lead and cause:
            # #931: a non-quota reroute says what actually happened.
            self._notify_lead(
                project,
                f"🔀 [auto-resume] {role}: {cause} → ย้ายไป {to_label} ทำงานเดิมต่อ",
                from_role=role,
                note="quota_rerouted",
                kind="quota-rerouted",
            )
        elif not is_lead:
            lead_msg = (
                (
                    f"🔀 [auto-resume] {hit_provider} บัญชี {running_account or 'ของโปรเจค'} "
                    f"ชนโควตา → {role} สลับไปบัญชี {account} ทำต่อจาก progress ล่าสุด, "
                    f"บัญชีเดิมกลับ {human}"
                )
                if account
                else (
                    f"🔀 [auto-resume] {hit_provider} ชนโควตา → {role} ย้ายไป {new_provider} "
                    f"ต่อจาก progress ล่าสุด, {hit_provider} กลับ {human}"
                )
            )
            self._notify_lead(
                project, lead_msg, from_role=role, note="quota_rerouted", kind="quota-rerouted"
            )

        ps.quota_reroute_pending = True
        close_kwargs: dict = {
            "project": project,
            "suppress_pipeline": True,
            "suppress_auto_chain": True,
            "keep_queue": True,
            # #1115: the cockpit is the one closing this pane. The warning
            # tells Lead to "use `takkub progress` instead of `done`", which
            # is wrong here — the reroute notice above already says why.
            "suppress_live_children_warning": True,
        }
        if is_lead:
            # #699: Lead is close-protected (`close()` ignores it without
            # force). The pre-2.1.30 reroute never passed force, so the
            # quota-hit Lead stayed up, `spawn` answered "already running"
            # and the takeover brief was pasted into the SAME pane every
            # 5 s tick — 300+ rounds on prod before anyone noticed.
            close_kwargs["force"] = True
            close_kwargs["reason"] = "manual_lead_replace" if manual else "quota_reroute"
        self.close(role, **close_kwargs)
        # close() pops PaneState. Keep the handover latch on the fresh state
        # until the timer runs, so another × click cannot queue a second
        # replacement while the old Lead is shutting down.
        recovering = self._ps(key)
        recovering.quota_reroute_pending = True
        recovering.last_assigned_task = task
        for name, value in snap_assignment.items():
            setattr(recovering, name, value)
        if is_lead and not manual:
            try:
                self.leadUnavailable.emit(
                    project,
                    (
                        f"Lead is moving to {new_provider}: {cause}"
                        if cause
                        else f"Lead is restarting after {hit_provider} quota reroute"
                    ),
                )
            except RuntimeError:  # bare __new__ test fixture has no Qt C++ base
                pass

        def _do_reroute_respawn() -> None:
            _ps_r = self._ps(key)
            _ps_r.quota_reroute_pending = False
            _ps_r.provider_override = new_provider
            _ps_r.account_override = snap_account
            _ps_r.model_override = snap_model_override
            _ps_r.effort_override = snap_effort_override
            _ps_r.last_assigned_task = task
            for name, value in snap_assignment.items():
                setattr(_ps_r, name, value)
            _ps_r.quota_reroute_count = reroute_count
            _ps_r.quota_reroute_from = "" if manual else hit_provider
            _ps_r.distinct_from = snap_distinct_from
            if snap_auto_chain:
                _ps_r.auto_chain = snap_auto_chain
            if snap_requires_commit:
                _ps_r.requires_commit_on_done = snap_requires_commit
            if snap_shard_total:
                _ps_r.shard_total = snap_shard_total
            if snap_pipeline_run_id is not None:
                _ps_r.pipeline_run_id = snap_pipeline_run_id
            if snap_assign_base_sha is not None:
                _ps_r.assign_base_sha = snap_assign_base_sha
            if snap_assign_git_root is not None:
                _ps_r.assign_git_root = snap_assign_git_root
            if snap_assign_dirty_snapshot is not None:
                _ps_r.assign_dirty_snapshot = snap_assign_dirty_snapshot
            _ps_r.assign_non_git = snap_assign_non_git
            if snap_plan_fanout is not None:
                _ps_r.plan_fanout = snap_plan_fanout

            ok, msg = self.spawn(
                role,
                cwd=cwd,
                project=project,
                _from_auto_respawn=True,
                _shard_total=snap_shard_total,
            )
            # #1116: a spawn parked behind the gate returns ok with "deferred"
            # — no session exists yet, so the log must not read as a success.
            deferred = ok and "deferred" in msg
            _log_event(
                "quota_reroute_respawn",
                role=role,
                project=project,
                ok=ok and not deferred,
                deferred=deferred,
                msg=msg[:160],
                to_provider=new_provider,
            )
            if ok and msg.endswith("already running"):
                # #699: the close above did not take — the quota-hit pane is
                # still the one running, so nothing moved provider. Sending
                # the task/takeover brief into it would just repeat forever;
                # stop this episode and let Lead decide.
                _log_event(
                    "quota_reroute_respawn_noop",
                    role=role,
                    project=project,
                    to_provider=new_provider,
                )
                _ps_r.limit_parked = False
                self._give_up_auto_resume(project, role, _ps_r, reason="respawn_noop")
                return
            if not ok:
                self._pane_state.pop(key, None)
                if is_lead:
                    try:
                        self.leadUnavailable.emit(project, f"replacement spawn failed: {msg}")
                    except RuntimeError:
                        pass
                self._notify_lead(
                    project,
                    f"⚠️ [auto-resume] ย้าย {role} ไป {new_provider} ไม่สำเร็จ: {msg} — "
                    "ต้อง assign ใหม่เอง",
                    from_role=role,
                    note="quota_reroute_failed",
                    kind="quota-reroute-failed",
                )
                # The reroute-close suppressed the pipeline fail/advance
                # assuming the role would come back on the new provider. It
                # didn't — mark it failed + advance the hop now, mirroring
                # `Orchestrator._auto_recover_stuck`'s own respawn-failure
                # branch, or a pipeline hop stalls forever waiting on a pane
                # that's gone.
                if snap_pipeline_run_id is not None:
                    pl_key = f"{project}::{snap_pipeline_run_id}"
                    pl_run = self._pipeline_runs.get(pl_key)
                    if pl_run is not None and not pl_run.closed:
                        pl_run.hop_pending.discard(role)
                        pl_run.hop_failed.add(role)
                        if not pl_run.hop_pending:
                            self._advance_pipeline(project, pl_key, pl_run)
                return
            if is_lead:
                self.__dict__.setdefault("_lead_quota_recovery_spawned_at", {})[project] = (
                    time.time()
                )
            if is_lead:
                self._send_when_ready(role, lead_takeover, project=project)
            elif task:
                note = (
                    f"\n\n[system] งานนี้ย้ายจาก {from_label} ({cause or 'ชนโควตา'}) มาที่ "
                    f"{to_label} — ทำต่อจากจุดที่ค้างไว้ (ถ้าเพิ่งเริ่มงานให้เริ่มใหม่ได้เลย), "
                    "ถ้าเสร็จแล้วรายงานด้วย `takkub done`"
                )
                if isinstance(transcript_path, str) and transcript_path:
                    note += f"\nPrevious transcript: {transcript_path}"
                if progress_tail:
                    note += "\nPrevious pane's latest output (context):\n" + progress_tail
                note += "\nInspect the current diff and pending messages before continuing."
                self._send_when_ready(role, task + note, project=project)

        QTimer.singleShot(2_000, _do_reroute_respawn)

    def _handle_lead_quota_replacement_exit(self, project: str, role: str) -> bool:
        """Recover a dead quota-rerouted Lead without waiting for operator input.

        Returns True when the original provider's reset timer now owns the
        fallback. If another provider is available, immediately reroutes the
        saved takeover context there. Called for unexpected exits across every
        provider, not just Codex.
        """
        recovery = self.__dict__.get("_lead_quota_recovery", {}).get(project)
        if role != LEAD.name or recovery is None:
            return False
        hit_provider, _cwd, _takeover, reset_at = recovery
        spawned_at = getattr(self, "_lead_quota_recovery_spawned_at", {}).get(project, 0.0)
        if not spawned_at or time.time() - spawned_at > 120.0:
            # This is an ordinary later Lead exit, not a failed replacement;
            # retain the reset snapshot only while quota is still outstanding.
            if reset_at and time.time() >= reset_at:
                self._lead_quota_recovery.pop(project, None)
            return False
        ps = self._pane_state.get(f"{project}::{role}")
        if ps is None:
            ps = self._ps(f"{project}::{role}")
        current = ps.provider_override or ps.session_provider or ps.quota_reroute_from
        if not current:
            current = hit_provider
        from .provider_config import pick_substitute_provider

        candidate = pick_substitute_provider({hit_provider, current}, after=current)
        if candidate:
            _log_event(
                "lead_quota_replacement_failed_over",
                project=project,
                from_provider=current,
                to_provider=candidate,
                reset_at=ps.rate_limited_until,
            )
            self._reroute_pane_to_provider(
                project,
                role,
                ps,
                candidate,
                current,
                ps.rate_limited_until,
            )
        else:
            _log_event(
                "lead_quota_replacement_parked",
                project=project,
                provider=hit_provider,
                reset_at=ps.rate_limited_until,
            )
            # Before reset, leave the Lead parked for the saved timer. After
            # reset, hand a failed replacement to the ordinary bounded crash
            # respawn path so a provider that keeps exiting gets another try.
            if reset_at and time.time() >= reset_at:
                return False
        return True

    def _schedule_provider_quota_reset_notice(
        self, project: str, provider: str, reset_at: float
    ) -> None:
        """After the reset buffer, clear the hit and restore a fallback Lead."""
        _single_shot_at(
            reset_at + auto_resume.WAKE_BUFFER_S,
            lambda: self._on_provider_quota_window_reset(project, provider, reset_at),
        )

    def _on_provider_quota_window_reset(self, project: str, provider: str, reset_at: float) -> None:
        from . import provider_state

        # De-dupe: only the timer for the CURRENTLY recorded reset fires the
        # notice — a later quota-hit on the same provider overwrites
        # set_quota_reset_at with a newer reset_at, and that newer timer
        # owns the notice instead.
        if provider_state.quota_reset_at(provider) != reset_at:
            return
        self._clear_provider_quota_stall(project, provider, reason="window_elapsed")

    def _clear_provider_quota_stall(self, project: str, provider: str, *, reason: str) -> None:
        """Clear the provider's recorded hit. A live Lead that fled this
        provider is left running where it is (#1012)."""
        from . import provider_state

        provider_state.clear_quota_reset(provider)
        # #916: a reprobe clears the PROVIDER (some account is free), but a
        # pane parked under the `park` policy does not switch accounts — it
        # still sleeps until its own reset_at. "กลับมาใช้ปกติได้" was false
        # for it; say what actually happens instead.
        still_parked = self._panes_parked_on(project, provider) if reason == "reprobe" else []
        if still_parked:
            roles = ", ".join(r for r, _ in still_parked)
            wake = max(t for _, t in still_parked)
            wake_txt = time.strftime("%H:%M", time.localtime(wake)) if wake else "เวลา reset"
            msg = (
                f"ℹ️ [auto-resume] {provider} มีบัญชีที่ยังว่าง แต่ {roles} ยัง park ตามนโยบาย "
                f"park (ไม่สลับบัญชี) — จะปลุกทำงานต่อเองตอน {wake_txt}"
            )
        else:
            roles = ""
            how = (
                " (probe จาก usage meter: มีบัญชีที่ยังว่าง)"
                if reason == "reprobe" and provider in ACCOUNT_SWITCH_PROVIDERS
                else " (probe ยืนยันว่าใช้ได้ก่อนเวลาที่ banner บอก)"
                if reason == "reprobe"
                else ""
            )
            msg = f"⏰ [auto-resume] {provider} quota reset แล้ว{how} — กลับมาใช้ปกติได้"
        self._notify_lead(project, msg, note="quota_provider_reset", kind="quota-reset")
        _log_event(
            "provider_quota_reset",
            project=project,
            provider=provider,
            reason=reason,
            still_parked=roles,
        )
        recovery = self.__dict__.get("_lead_quota_recovery", {}).get(project)
        if recovery is None or recovery[0] != provider:
            return
        pane = self._project_panes(project).get(LEAD.name)
        if pane is None or pane.session is None or not pane.session.is_alive:
            return  # the existing reset/respawn path handles a dead Lead
        # #1012: a live Lead stays where it is. Quota coming back on the
        # configured provider is not consent to close a healthy session the
        # user is talking to (prod 2026-11-11: a working Claude Lead was
        # force-closed mid-conversation to go back to Codex, and the task
        # being delivered to it was lost). The configured provider is used
        # again the next time a Lead is started for this project.
        live_provider = getattr(getattr(pane, "model", None), "provider_name", None)
        self._lead_quota_recovery.pop(project, None)
        self.__dict__.get("_lead_quota_recovery_spawned_at", {}).pop(project, None)
        if live_provider != provider:
            _log_event(
                "lead_quota_restore_skipped_live_lead",
                project=project,
                current_provider=live_provider,
                configured_provider=provider,
            )

    def _panes_parked_on(self, project: str, provider: str) -> list[tuple[str, float]]:
        """(role, reset_at) for live panes of *project* parked for a usage
        limit while running on *provider* (#916)."""
        out: list[tuple[str, float]] = []
        for role, pane in list(self._project_panes(project).items()):
            ps = self._pane_state.get(f"{project}::{role}")
            if ps is None or not ps.limit_parked:
                continue
            live = getattr(getattr(pane, "model", None), "provider_name", None)
            if live and live != provider:
                continue
            out.append((role, float(ps.rate_limited_until or 0.0)))
        return out

    # ── #663: periodic re-probe of quota-stalled providers ─────────────
    def _maybe_reprobe_quota_stalls(self, now: float) -> None:
        """Rides the 5 s idle-watchdog tick. For every provider still
        recorded quota-hit whose banner window has NOT elapsed yet (the
        reset timer owns the elapsed case), fire one background usage probe
        per `QUOTA_REPROBE_INTERVAL_S`. Hooked on the tick rather than on a
        rate-limited pane because after a #514 reroute no such pane exists —
        which is exactly why nothing re-probed before. Also re-arms after a
        cockpit restart, where the in-memory reset timer is gone."""
        from . import provider_state

        try:
            stalls = provider_state.load_quota_resets()
        except Exception:
            return
        if not stalls:
            return
        probe_ts: dict[str, float] = self.__dict__.setdefault("_quota_probe_ts", {})
        for provider, reset_at in stalls.items():
            if reset_at <= now:
                continue
            if now - probe_ts.get(provider, 0.0) < auto_resume.QUOTA_REPROBE_INTERVAL_S:
                continue
            probe_ts[provider] = now
            threading.Thread(
                target=self._do_quota_reprobe,
                args=(provider, reset_at),
                daemon=True,
                name=f"quota-reprobe-{provider}",
            ).start()

    def _do_quota_reprobe(self, provider: str, reset_at: float) -> None:
        """Background thread — network I/O. Verdict is marshalled back to
        the Qt thread through `quotaReprobed` (declared on Orchestrator)."""
        if provider in ACCOUNT_SWITCH_PROVIDERS:
            # Multi-account provider: it is usable again only when SOME
            # logged-in account has fresh meter headroom — the provider-wide
            # fetch reads the default account alone, which may never have
            # been the spent one.
            free = account_with_fresh_headroom(provider)
            _log_event("provider_quota_reprobe", provider=provider, free_account=free or "")
            if free is not None:
                self.quotaReprobed.emit(provider, float(reset_at), "clear", float(reset_at))
            return
        from .provider_usage import fetch_provider_usage

        try:
            usage = fetch_provider_usage(provider)
        except Exception:
            return
        verdict, new_reset_at = quota_reprobe_verdict(usage, reset_at, time.time())
        _log_event(
            "provider_quota_reprobe",
            provider=provider,
            verdict=verdict,
            status=getattr(usage, "status", None),
            utilization=getattr(usage, "utilization", None),
        )
        if verdict == "keep":
            return
        self.quotaReprobed.emit(provider, float(reset_at), verdict, float(new_reset_at))

    def _on_quota_reprobed(
        self, provider: str, reset_at: float, verdict: str, new_reset_at: float
    ) -> None:
        from . import provider_state

        if provider_state.quota_reset_at(provider) != reset_at:
            return  # a newer quota-hit superseded the one we probed
        project = self._resolve_project(None)
        if verdict == "clear":
            self._clear_provider_quota_stall(project, provider, reason="reprobe")
        elif verdict == "extend" and new_reset_at > reset_at:
            provider_state.set_quota_reset_at(provider, new_reset_at)
            self._schedule_provider_quota_reset_notice(project, provider, new_reset_at)
            _log_event(
                "provider_quota_reset_extended",
                project=project,
                provider=provider,
                reset_at=new_reset_at,
            )

    # ── signal (b) confirmation (background thread → Qt signal) ─────────
    def _confirm_limit_via_usage_async(self, project: str, role: str) -> None:
        from . import user_profile

        # The account this pane actually runs on — a pane switched to another
        # account must be confirmed against THAT account, not the project's.
        ps = getattr(self, "_pane_state", {}).get(f"{project}::{role}")
        provider = (ps.quota_provider if ps is not None else "") or effective_provider_for(
            role, project
        )
        config_dir = pane_account_home(
            project, provider, self._running_account(project, role, ps)
        ) or user_profile.config_dir_for(project)
        threading.Thread(
            target=self._do_confirm_usage_fetch,
            args=(project, role, config_dir),
            daemon=True,
            name=f"auto-resume-confirm-{role}",
        ).start()

    def _do_confirm_usage_fetch(self, project: str, role: str, config_dir: Path) -> None:
        """Runs in a background thread — network I/O, must never touch a Qt
        widget directly. Emits `limitUsageConfirmed`, `limitUsageDenied`
        (#704) or `limitUsageUnknown` so the park decision itself runs back
        on the Qt thread."""
        key = f"{project}::{role}"
        ps = getattr(self, "_pane_state", {}).get(key)
        provider = (ps.quota_provider if ps is not None else "") or effective_provider_for(
            role, project
        )
        verdict, utilization = confirm_verdict_for_provider(
            provider, config_dir, fresh_after=ps.limit_confirm_first_attempt_ts if ps else 0.0
        )
        if verdict == "denied":
            self.limitUsageDenied.emit(project, role, float(utilization))
            return
        if verdict == "confirmed":
            self.limitUsageConfirmed.emit(project, role, True)
            return
        self.limitUsageUnknown.emit(project, role)

    def _screen_quota_verdict(self, project: str, role: str, ps: PaneState) -> str:
        """What the pane's own screen says about a recorded quota hit, for
        when the usage probe cannot answer (no probe for opencode/cursor, a
        per-model quota the meter does not carry, a failed fetch):

        - ``"blocked"`` — the banner is the pane's latest output and nothing
          is moving, or the CLI's own retry line carries it.
        - ``"working"`` — the banner is still the latest output, but the
          pane is streaming right now: too early to call.
        - ``"past"``    — the pane printed well past the banner and carried on.
        - ``"gone"``    — the banner is no longer on screen.

        A screen that cannot be read answers "blocked": the detector's own
        banner match stands, as it did before this check existed."""
        pane = getattr(self, "_panes_by_project", {}).get(project, {}).get(role)
        session = getattr(pane, "session", None)
        if session is None:
            return "blocked"
        if ps.quota_marker == "usage-meter":
            return "working" if _pane_mid_turn(pane) else "blocked"
        try:
            state = session.quota_banner_state(ps.quota_provider or CLAUDE)
        except Exception:
            return "blocked"
        if state == "none":
            return "gone"
        if state == "stale":
            return "past"
        if state == "latest" and _pane_mid_turn(pane):
            return "working"
        return "blocked"

    def _on_limit_usage_unknown(self, project: str, role: str) -> None:
        """Qt-thread slot for `limitUsageUnknown`: the usage probe had no
        answer. That used to be read as "not a quota hit — probably quoted
        text" and the episode was cleared on the spot, so an agy pane showing
        "Individual quota reached" (#1008) and opencode panes stuck in a
        "Free usage limit reached" retry loop (#1010, #1020 — 40 min of zero
        work) were never moved. The screen decides instead."""
        ps = self._pane_state.get(f"{project}::{role}")
        if ps is None:
            return
        ps.limit_confirm_pending = False
        if ps.limit_park_stopped or ps.limit_parked or ps.quota_reroute_pending:
            return
        if (not ps.last_assigned_task and role != LEAD.name) or not ps.rate_limited_until:
            return  # task finished, or the limit already cleared meanwhile
        verdict = self._screen_quota_verdict(project, role, ps)
        _log_event(
            "pane_limit_confirm_unknown",
            role=role,
            project=project,
            provider=ps.quota_provider,
            screen=verdict,
        )
        if verdict in ("gone", "past"):
            # #1009: it scrolled the banner away or worked on past it (agy
            # dropping to another model) — it was never stopped by it.
            self._clear_quota_false_positive(project, role, ps, None)
        elif verdict == "blocked" and (ps.quota_provider or CLAUDE) != CLAUDE:
            # No usable probe for this provider: its own banner, sitting as
            # the last thing on a pane that stopped moving, is the evidence.
            self._reroute_or_park(project, role, ps)
        # claude + "blocked": its probe normally answers, so this is a fetch
        # error — keep retrying; `_maybe_auto_resume_park` falls back to the
        # banner alone after CONFIRM_FALLBACK_TIMEOUT_S (#595).
        # "working": the pane is still producing output under the banner.
        # Re-judged on the next confirm round, once it either scrolls the
        # banner away or stops on it.

    def _on_limit_usage_denied(self, project: str, role: str, utilization: float | None) -> None:
        """Qt-thread slot for `limitUsageDenied` (#704): the provider's own
        telemetry says it is NOT exhausted, so the banner match was quoted
        text (a cockpit notice, a log the pane printed, a teammate's banner
        echoed in a report) rather than this pane's limit. Undo everything
        the detector recorded and arm the re-detect latch for as long as
        that text stays on screen."""
        key = f"{project}::{role}"
        ps = self._pane_state.get(key)
        if ps is None:
            return
        ps.limit_confirm_pending = False
        if not ps.rate_limited_until or ps.limit_parked or ps.quota_reroute_pending:
            return  # already cleared, or a park/reroute already committed
        if ps.quota_provider == "codex":
            pane = getattr(self, "_panes_by_project", {}).get(project, {}).get(role)
            try:
                lines = pane.session.display_lines() if pane and pane.session else []
            except Exception:
                lines = []
            if codex_footer_spent(lines):
                # The live Codex footer is newer than a lagging usage API.
                self._reroute_or_park(project, role, ps)
                return
        if (ps.quota_provider or CLAUDE) not in (CLAUDE, "codex") and (
            self._screen_quota_verdict(project, role, ps) == "blocked"
        ):
            # The meter reads the account; agy's "Individual quota reached"
            # is per model and opencode's free tier has no meter at all
            # (#1008/#1010/#1020). A pane stopped on its own banner is hit.
            self._reroute_or_park(project, role, ps)
            return
        self._clear_quota_false_positive(project, role, ps, utilization)

    def _clear_quota_false_positive(
        self, project: str, role: str, ps: PaneState, utilization: float | None
    ) -> None:
        """Undo a detection that turned out not to be this pane's limit and
        latch it so the same on-screen text is not re-detected. Nothing was
        announced for it (#1009), so nothing is retracted either."""
        marker = ps.quota_marker
        ps.rate_limited_until = 0.0
        ps.quota_marker = ""
        ps.limit_confirm_first_attempt_ts = 0.0
        ps.limit_confirm_last_attempt_ts = 0.0
        ps.quota_false_positive_armed = True
        _log_event(
            "rate_limit_false_positive",
            role=role,
            project=project,
            provider=ps.quota_provider,
            marker=marker,
            utilization=utilization,
        )
        try:
            self.statusChanged.emit()
        except (RuntimeError, AttributeError):
            pass

    def _on_limit_usage_confirmed(self, project: str, role: str, confirmed: bool) -> None:
        """Qt-thread slot for `limitUsageConfirmed`. Re-validates against
        current state since time passed while the fetch was in flight."""
        key = f"{project}::{role}"
        ps = self._pane_state.get(key)
        if ps is None:
            return  # pane torn down (done()/close()) while the fetch ran
        ps.limit_confirm_pending = False
        if ps.limit_park_stopped or ps.limit_parked:
            return
        if (not ps.last_assigned_task and role != LEAD.name) or not ps.rate_limited_until:
            return  # task finished, or the limit already cleared meanwhile

        if not confirmed:
            self._on_limit_usage_unknown(project, role)
            return

        self._reroute_or_park(project, role, ps)

    # ── park ──────────────────────────────────────────────────────────────
    def _park_pane_for_limit(self, project: str, role: str, ps: PaneState) -> None:
        ps.limit_parked = True
        ps.limit_park_rounds += 1
        reset_at = ps.rate_limited_until
        # #158: snapshot task/cwd/output to disk while parked, so a pane that
        # crashes (rather than cleanly waking) still leaves a recoverable
        # trail instead of silently losing the in-progress task.
        pane = self._panes_by_project.get(project, {}).get(role)
        _write_progress_marker(project, role, ps, pane, status="parked")
        _log_event(
            "pane_limit_parked",
            role=role,
            project=project,
            reset_at=reset_at,
            round=ps.limit_park_rounds,
        )
        msg = (
            f"🌙 [auto-resume] {role} ({project}) ชน usage limit — park ไว้ "
            f"(รอบ {ps.limit_park_rounds}/{auto_resume.MAX_PARK_ROUNDS}) "
            "ปลุกทำงานต่ออัตโนมัติตอน quota reset"
            # #1033: say WHEN, and that nothing is owed — the Lead closed two
            # parked panes a minute before their wake, reading silence as stuck.
            + (
                f" ราว {time.strftime('%H:%M', time.localtime(reset_at + auto_resume.WAKE_BUFFER_S))}"
                " — ไม่ต้องปิดหรือ assign ซ้ำ (โปรเจคนี้ตั้งนโยบายโควตาเป็น park); "
                "ถ้าต้องการให้ทำต่อทันทีให้ assign ใหม่ด้วย --provider ตัวอื่น"
                if reset_at
                else ""
            )
        )
        self._notify_lead(project, msg, from_role=role, note="limit_parked", kind="limit-parked")
        _single_shot_at(
            reset_at + auto_resume.WAKE_BUFFER_S, lambda: self._wake_parked_pane(project, role)
        )

    # ── wake ──────────────────────────────────────────────────────────────
    def _wake_parked_pane(self, project: str, role: str) -> None:
        key = f"{project}::{role}"
        ps = self._pane_state.get(key)
        if ps is None or not ps.limit_parked:
            return  # torn down, or already handled by another path
        pane = self._panes_by_project.get(project, {}).get(role)
        if pane is None or pane.session is None or not pane.session.is_alive:
            ps.limit_parked = False
            _log_event("pane_limit_wake_skipped", role=role, project=project, reason="pane_gone")
            return
        if not ps.last_assigned_task and role != LEAD.name:
            ps.limit_parked = False
            _log_event("pane_limit_wake_skipped", role=role, project=project, reason="task_done")
            return

        # #322: Claude Code 2.1.234+ auto-continues the session on its own
        # once the usage window resets — if the limit banner is already gone
        # by the time our WAKE_BUFFER_S-delayed timer fires, the CLI beat us
        # to it and the pane may already be mid-turn again. Blindly writing
        # our own nudge + Enter on top of that risks landing inside live
        # generation (same class of race as the A3 draft-hold incident).
        # Re-check signal (a) right before injecting instead of trusting the
        # stale rate_limited_until snapshot. Fails safe (still_limited=True,
        # legacy nudge path) if the re-check itself errors.
        try:
            still_limited = (
                pane.session.rate_limit_reset_at(ps.quota_provider or "claude") is not None
            )
        except Exception:
            still_limited = True
        ps.limit_parked = False
        ps.limit_park_wake_ts = time.time()
        ps.rate_limited_until = 0.0  # let the rate-limit watchdog run normally again
        ps.last_content_change_ts = time.time()  # #53: don't false-trigger the stuck detector
        # #1033: parked time is not idle time — the no-progress clock (#570)
        # restarts at the wake, or the first tick after it reports "20 minutes
        # without progress" for a pane that was not allowed to work.
        ps.last_tool_marker_seen_ts = time.time()
        ps.idle_no_progress_notified = False
        if not still_limited:
            # #158: mark the on-disk snapshot resumed rather than deleting it —
            # cheap audit trail of the park→wake cycle, harmless if it's
            # overwritten again by the next park.
            _write_progress_marker(
                project, role, ps, pane, status="resumed", reason="cli_auto_continued"
            )
            _log_event(
                "pane_limit_resumed_by_cli",
                role=role,
                project=project,
                round=ps.limit_park_rounds,
            )
            lead_msg = (
                f"🌙 [auto-resume] {role} ({project}) — Claude ทำงานต่อเองแล้วก่อน cockpit ปลุก "
                "(auto-continue, claude 2.1.234+) — ไม่ต้อง nudge ซ้ำ"
            )
            self._notify_lead(
                project, lead_msg, from_role=role, note="limit_resumed_self", kind="limit-resumed"
            )
            return
        # #158: mark the on-disk snapshot resumed rather than deleting it —
        # cheap audit trail of the park→wake cycle, harmless if it's
        # overwritten again by the next park.
        _write_progress_marker(project, role, ps, pane, status="resumed")

        msg = (
            "⏰ quota reset แล้ว — กลับมาคุมงานต่อจากบริบทเดิมและตรวจรายงาน role ที่ค้างอยู่"
            if role == LEAD.name
            else "⏰ quota reset แล้ว — ทำงานต่อจาก task ที่ค้างไว้ ถ้าเสร็จแล้วรายงานด้วย `takkub done`"
        )
        _wake_sess = pane.session
        _wake_sess.write(msg)
        _delayed_enter(pane, _wake_sess, 150)
        _log_event("pane_limit_resumed", role=role, project=project, round=ps.limit_park_rounds)

        lead_msg = f"🌙 [auto-resume] {role} ({project}) ปลุกทำงานต่อแล้ว (task ค้าง resume)"
        self._notify_lead(
            project, lead_msg, from_role=role, note="limit_resumed", kind="limit-resumed"
        )

    # ── restore across cockpit restart (#495) ───────────────────────────
    def _restore_parked_pane(self, project: str, role: str, last_task: str) -> dict | None:
        """Called by `restore_teammates()` (orchestrator.py) right before it
        would otherwise immediately re-send *last_task* to a freshly
        respawned pane.

        #495: `_park_pane_for_limit`'s wake `QTimer` and
        `PaneState.limit_parked`/`rate_limited_until` live only in memory —
        a cockpit restart drops both silently even though the on-disk
        progress marker still says "parked" and still knows the original
        reset time. This reads that marker back and, if the parked window
        hasn't actually elapsed yet, re-arms the same wake the pane would
        have gotten had cockpit never restarted — instead of either
        blasting the task at a pane that is still rate-limited, or the park
        just vanishing with no trace.

        Returns None when there is nothing to do (no marker for this pane,
        the marker isn't a "parked" one, or its task text no longer matches
        *last_task* — e.g. the role got reassigned to something else before
        crashing) — caller proceeds exactly as before. Otherwise returns
        ``{"skip_resend": bool, "notice": str}``: ``skip_resend`` True means
        the caller must NOT `_send_when_ready` right now — a QTimer has been
        armed to do that later; False means the window already reset (or
        can't be trusted) so the caller should resend immediately as usual,
        using ``notice`` in place of its own generic restore text."""
        marker = _read_progress_marker(project, role)
        if not marker or marker.get("status") != "parked":
            return None
        marker_task = marker.get("task")
        if marker_task and marker_task != last_task:
            return None  # stale marker from an earlier, unrelated task

        key = f"{project}::{role}"
        ps = self._ps(key)
        ps.last_assigned_task = last_task
        ps.quota_provider = marker.get("quota_provider") or ps.quota_provider
        try:
            ps.limit_park_rounds = max(ps.limit_park_rounds, int(marker.get("park_rounds") or 0))
        except (TypeError, ValueError):
            pass
        reset_at = float(marker.get("reset_at") or 0.0)
        now = time.time()

        if not auto_resume.is_enabled() or reset_at <= 0:
            _log_event(
                "pane_limit_park_restore_dropped",
                role=role,
                project=project,
                reason="disabled" if not auto_resume.is_enabled() else "no_reset_at",
            )
            return {
                "skip_resend": False,
                "notice": (
                    f"⚠️ [cockpit restart] {role} pane เจอ park ค้างจาก session ก่อนหน้า "
                    "(auto-resume ปิดอยู่ตอนนี้ หรือ marker เก่าไม่มีเวลา reset บันทึกไว้) "
                    "— ส่ง task ต่อทันทีแทนที่จะรอ ถ้ายังติด usage limit จริงให้ "
                    "park/มอบงานใหม่เอง"
                ),
            }

        if now >= reset_at + auto_resume.WAKE_BUFFER_S:
            # Quota already reset while cockpit was down — nothing to wait
            # for, just resend now (normal flow) with an explanatory note.
            _log_event("pane_limit_park_restored_elapsed", role=role, project=project)
            return {
                "skip_resend": False,
                "notice": (
                    f"🌙 [auto-resume] {role} pane เจอ park ค้างจาก session ก่อนหน้า — "
                    "quota reset ไปแล้วระหว่าง cockpit ปิดอยู่ ส่ง task ต่อทันที"
                ),
            }

        ps.rate_limited_until = reset_at
        ps.limit_parked = True
        _single_shot_at(
            reset_at + auto_resume.WAKE_BUFFER_S, lambda: self._wake_parked_pane(project, role)
        )
        _log_event(
            "pane_limit_park_restored",
            role=role,
            project=project,
            reset_at=reset_at,
            round=ps.limit_park_rounds,
        )
        return {
            "skip_resend": True,
            "notice": (
                f"🌙 [auto-resume] {role} pane ยัง park ค้างจาก session ก่อน cockpit "
                f"restart — quota ยังไม่ reset (รอบ {ps.limit_park_rounds}/"
                f"{auto_resume.MAX_PARK_ROUNDS}) ปลุกทำงานต่ออัตโนมัติตามเวลาเดิม "
                "ไม่ต้องสั่งเอง"
            ),
        }
