"""Auto-resume (🌙) — park panes that hit Claude's usage limit and wake them
automatically when the window resets, instead of just notifying the Lead.

#515 Settings diet: this used to be a status-bar toggle persisted to
``autoresume.json``, defaulting OFF. #514 replaced "park and wait for the
same provider" with "reroute to another provider immediately" as the only
correct behaviour, which made "notify-only" no longer a real alternative
worth a toggle — so `current()`/`is_enabled()` below are now always True,
with no on/off store left to keep in sync. The tuning constants below and
the actual detection/park/wake (fallback path when there is no other
provider to reroute to) logic live in the `AutoResumeMixin`
(`limit_autoresume.py`) mixed into `Orchestrator`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from . import cached_read
from .provider_config import PROVIDER_RING

_log = logging.getLogger(__name__)

# How many park→wake cycles are allowed per pane for its CURRENT assigned
# task before giving up and leaving it to the Lead. Reset whenever a fresh
# task is assign()ed. Guards against silently burning quota on a task that
# keeps re-hitting the limit for reasons unrelated to a normal usage window.
MAX_PARK_ROUNDS = 3

# Same budget shape for the #514 quota reroute: how many times ONE task may
# be moved to another provider before auto-resume stops and hands the
# decision to Lead. Reset on every fresh assign(). #699: the Lead reroute
# looped 300+ rounds in 25 minutes on prod (close ignored → spawn "already
# running" → takeover brief pasted into the same quota-hit pane every 5 s
# tick) — a cap turns any such regression into a bounded, visible stop.
# Four switches can visit every provider in the five-provider ring. Keep the
# guard for a provider that recovers and immediately fails again, but never
# stop before the last available provider has been tried.
MAX_REROUTE_ROUNDS = len(PROVIDER_RING) - 1

# If a pane hits the limit again this soon after being woken, the fresh
# window is already exhausted too (or the task itself is pathological) —
# stop retrying immediately instead of parking again.
RELIMIT_GRACE_S = 10 * 60

# #902: a pane that ran this long after its last wake before hitting a limit
# again is in a NEW usage episode, not a park loop — its round count starts
# over. Lead never gets the per-assign reset, so without this its count
# carried across days and the first limit of a morning gave up at once.
PARK_EPISODE_RESET_S = 2 * 60 * 60

# Extra delay past the banner's advertised reset time before waking — usage
# windows sometimes lag a few seconds/minutes past what the banner claims.
WAKE_BUFFER_S = 3 * 60

# #663: while a provider is recorded quota-hit, ask it (usage/rate-limit
# probe, no model turn) this often whether it has actually recovered instead
# of trusting the banner's "resets in Xh" until it expires — the banner is a
# provider estimate, not a contract. Field case 2026-09-17: codex was usable
# again mid-window but every new assign kept substituting claude all day.
QUOTA_REPROBE_INTERVAL_S = 20 * 60
# Utilization (percent) at or above which a probe still counts as exhausted.
QUOTA_REPROBE_EXHAUSTED_PERCENT = 95.0

# Signal (b): the profile's own limit_status telemetry must independently
# confirm the five-hour window is (near-)exhausted before we park. Guards
# against a false-positive banner match parking a pane that can still work.
CONFIRM_UTILIZATION_PCT = 95.0

# #595: how often `_maybe_auto_resume_park` is allowed to fire a fresh
# signal-(b) confirm fetch for the SAME episode — without this it re-fires
# on every IDLE_WATCHDOG_INTERVAL_MS tick (5s) regardless of whether the
# previous fetch even finished, spawning a new thread every tick.
CONFIRM_RETRY_INTERVAL_S = 30

# #595: how long the confirm loop may retry before giving up on signal (b)
# and rerouting on signal (a) (the banner) alone — real incident:
# `pane_limit_confirm_failed` fired every ~5s for 2h51m+ (1637 events) with
# zero reroute, because the profile's own usage telemetry never independently
# confirmed a banner that was, per the CLI's own text, real. A pane genuinely
# frozen on quota deserves to move to another provider well before 5 hours
# pass in silence; a handful of confirm attempts (CONFIRM_RETRY_INTERVAL_S
# apart) is enough to rule out a one-off fetch/network hiccup without
# guessing forever.
CONFIRM_FALLBACK_TIMEOUT_S = 3 * 60

# Give-up status dump (#158): how many trailing non-blank lines of the pane's
# visible screen to echo in the give-up notice, so the Lead can tell at a
# glance whether the task actually finished before the pane went quiet.
GIVE_UP_TAIL_LINES = 12

# How many leading characters of the assigned task text to preview in the
# give-up notice — enough to identify the task without dumping the whole
# spec into chat (the full text always survives in the progress-marker file
# and in PaneState.last_assigned_task / last_assigned_task_file).
GIVE_UP_TASK_PREVIEW_CHARS = 220


def _archive_legacy_file() -> None:
    """One-time cleanup of the pre-#515 ``autoresume.json`` toggle state —
    its value is meaningless now (`is_enabled()` is always True), so there is
    nothing to carry forward, just the file itself to keep around per the
    "never delete, archive" rule."""
    from . import config

    config.archive_settings_file(config.SETTINGS_HOME / "autoresume.json")


def current() -> bool:
    """Return whether auto-resume is enabled. Always True — see module docstring."""
    _archive_legacy_file()
    return True


def is_enabled() -> bool:
    """Alias for `current()` — reads more naturally at call sites."""
    return current()


# ── park-as-last-resort toggle (#514) ───────────────────────────────────────
# Reroute (see limit_autoresume.AutoResumeMixin._reroute_or_park) is always
# tried first and is not itself a toggle (see module docstring). This is a
# narrower knob: whether the OLD park-and-wait behaviour may still fire when
# reroute finds literally no other provider available right now. Defaults ON
# (park stays a safety net) — a team that would rather a stranded pane give
# up and hand the task back to Lead immediately, never silently sitting idle
# for hours, can turn this off in Settings. Resolved lazily (function, not a
# module-level constant) to keep this module import-light and so tests can
# monkeypatch `config.SETTINGS_HOME` freely.
def _park_fallback_path() -> Path:
    from .config import SETTINGS_HOME

    return SETTINGS_HOME / "park-fallback.json"


def _read_doc(path: Path) -> dict:
    """Parsed settings file, {} when missing/corrupt. Cached (#1085): these
    are read on the Qt main thread, which never waits on the disk here."""
    try:
        data = cached_read.read_cached(path, json.loads, missing={}, ui_nowait=True)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_doc(path: Path, data: dict) -> None:
    """Atomic write, then re-read so the new value is visible at once — also
    on the Qt thread, which would otherwise answer the default until the pool
    had read the file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    cached_read.invalidate(path)
    with cached_read.sync_reads():
        _read_doc(path)


def warm_cache() -> None:
    """Prime the settings reads at boot, before the Qt thread stops reading."""
    _read_doc(_park_fallback_path())
    _read_doc(_quota_policy_path())


def park_fallback_enabled() -> bool:
    """True unless the user has explicitly turned the park-as-last-resort
    fallback off in Settings. Missing/corrupt file -> True (safe default)."""
    return bool(_read_doc(_park_fallback_path()).get("enabled", True))


def set_park_fallback_enabled(flag: bool) -> None:
    """Persist the park-as-last-resort toggle."""
    _write_doc(_park_fallback_path(), {"enabled": bool(flag)})


# ── Quota policy & provider exclusions (#791, #798) ─────────────────────────
QUOTA_POLICY_REROUTE = "reroute"
QUOTA_POLICY_PARK = "park"


def _quota_policy_path() -> Path:
    from .config import SETTINGS_HOME

    return SETTINGS_HOME / "quota-policy.json"


def _set_policy_key(key: str, value: object, project: str | None) -> None:
    """Write one policy key: into the project's `quota_reroute` block when
    *project* is given, else into the global `quota-policy.json`. A project
    write never falls back to the global file — that would silently apply one
    project's choice to all of them."""
    if project:
        from .config import load_projects, save_projects_json

        with cached_read.sync_reads():  # read-modify-write: no stale base
            data = load_projects()
        proj = data.get("projects", {}).get(project)
        if not isinstance(proj, dict):
            _log.warning("quota %s not saved: unknown project %r", key, project)
            return
        block = proj.get("quota_reroute")
        if not isinstance(block, dict):
            block = proj["quota_reroute"] = {}
        block[key] = value
        if not save_projects_json(data):
            _log.warning("quota %s not saved for project %r", key, project)
        return
    path = _quota_policy_path()
    try:
        existing = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        existing = {}
    if not isinstance(existing, dict):
        existing = {}
    existing[key] = value
    _write_doc(path, existing)


def quota_policy(project: str | None = None) -> str:
    """Return 'reroute' (auto-switch provider) or 'park' (wait for token reset
    on the SAME account — no provider hop and, unless `account_failover` is
    opted in, no account hop either; #875).
    Checks per-project settings first, then global settings. Defaults to 'reroute'."""
    if project:
        try:
            from .config import _project_dict

            proj = _project_dict(project)
            p_cfg = proj.get("quota_reroute", {})
            if isinstance(p_cfg, dict) and p_cfg.get("policy") in (
                QUOTA_POLICY_REROUTE,
                QUOTA_POLICY_PARK,
            ):
                return p_cfg["policy"]
        except Exception:
            pass
    policy = _read_doc(_quota_policy_path()).get("policy")
    if policy in (QUOTA_POLICY_REROUTE, QUOTA_POLICY_PARK):
        return policy
    return QUOTA_POLICY_REROUTE


def set_quota_policy(policy: str, project: str | None = None) -> None:
    """Persist quota policy ('reroute' or 'park')."""
    if policy not in (QUOTA_POLICY_REROUTE, QUOTA_POLICY_PARK):
        policy = QUOTA_POLICY_REROUTE
    _set_policy_key("policy", policy, project)


def quota_exclude_providers(project: str | None = None) -> set[str]:
    """Return set of providers excluded from quota reroute."""
    excluded: set[str] = set()
    if project:
        try:
            from .config import _project_dict

            proj = _project_dict(project)
            p_cfg = proj.get("quota_reroute", {})
            if isinstance(p_cfg, dict):
                raw = p_cfg.get("exclude_providers") or []
                excluded.update(str(x).strip().lower() for x in raw if str(x).strip())
        except Exception:
            pass
    try:
        raw = _read_doc(_quota_policy_path()).get("exclude_providers") or []
        excluded.update(str(x).strip().lower() for x in raw if str(x).strip())
    except TypeError:  # hand-edited non-list value
        pass
    return excluded


def set_quota_exclude_providers(
    providers: list[str] | set[str], project: str | None = None
) -> None:
    """Persist excluded providers list."""
    p_list = sorted(list({str(x).strip().lower() for x in providers if str(x).strip()}))
    _set_policy_key("exclude_providers", p_list, project)


_PARK_MAX_WAIT_KEY = "park_max_wait_min"
_PARK_MAX_WAIT_DEFAULT_MIN = 30.0


def park_max_wait_s(project: str | None = None) -> float:
    """(#951) Longest reset a `park` policy waits out in place. A longer one
    reroutes to a free provider instead (parks only when none is free).
    `park_max_wait_min` per project (`quota_reroute`) or in the global
    `quota-policy.json`; default 30 min. 0 or less = always wait (old park)."""
    raw = None
    if project:
        try:
            from .config import _project_dict

            p_cfg = _project_dict(project).get("quota_reroute", {})
            if isinstance(p_cfg, dict):
                raw = p_cfg.get(_PARK_MAX_WAIT_KEY)
        except Exception:
            pass
    if raw is None:
        raw = _read_doc(_quota_policy_path()).get(_PARK_MAX_WAIT_KEY)
    try:
        minutes = float(raw) if raw is not None else _PARK_MAX_WAIT_DEFAULT_MIN
    except (TypeError, ValueError):
        minutes = _PARK_MAX_WAIT_DEFAULT_MIN
    return float("inf") if minutes <= 0 else minutes * 60.0


def effective_quota_policy(project: str | None = None) -> str:
    return quota_policy(project)


# #875: `park` promised "wait for token reset" but the limit handler still
# hopped to another logged-in account of the same provider first (the
# account-first rule of 2026-10-08 ran under every policy). A user who picked
# park wants the task to stay put — same CLI, same account, wake on reset —
# so under park the account hop is OFF unless `account_failover` is opted in
# (global `quota-policy.json` or per-project `quota_reroute`). The reroute
# policy ignores this flag: there, another account always comes before
# another provider.
_ACCOUNT_FAILOVER_KEY = "account_failover"


def park_account_failover_enabled(project: str | None = None) -> bool:
    """True when a parked pane may still hop to another account of the SAME
    provider. Per-project setting wins over the global file; default False."""
    if project:
        try:
            from .config import _project_dict

            p_cfg = _project_dict(project).get("quota_reroute", {})
            if isinstance(p_cfg, dict) and isinstance(p_cfg.get(_ACCOUNT_FAILOVER_KEY), bool):
                return p_cfg[_ACCOUNT_FAILOVER_KEY]
        except Exception:
            pass
    flag = _read_doc(_quota_policy_path()).get(_ACCOUNT_FAILOVER_KEY)
    return flag if isinstance(flag, bool) else False


def set_park_account_failover_enabled(flag: bool, project: str | None = None) -> None:
    """Persist the park-time account-hop opt-in (global, or per project)."""
    _set_policy_key(_ACCOUNT_FAILOVER_KEY, bool(flag), project)


def account_switch_allowed(project: str | None = None) -> bool:
    """May a limit-hit task move to ANOTHER ACCOUNT of the same provider?
    Always under `reroute`; under `park` only with the opt-in (#875)."""
    if effective_quota_policy(project) != QUOTA_POLICY_PARK:
        return True
    return park_account_failover_enabled(project)


def effective_quota_exclude_providers(project: str | None = None) -> set[str]:
    return quota_exclude_providers(project)
