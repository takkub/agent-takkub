"""Per-role CLI provider mapping.

The cockpit can spawn teammate panes backed by any CLI registered in
``provider_spec.PROVIDER_REGISTRY``. By default every role except the forced
provider-identity roles runs claude. This module lets the user override the mapping globally —
e.g. "backend always uses codex regardless of project" — by editing
a small JSON file under `~/.takkub/`.

Resolution rules:
- `lead`   → user config wins; default `claude` (issue #101, degraded-mode
             unlock: a codex/agy-backed Lead is now allowed. Default stays
             claude — unlock is opt-in, not a default change. Switching Lead
             off claude loses several claude-specific capabilities (mobile
             mirror, `--resume`, remote-control history/resume, JSONL token
             meter) — see docs/reviews/2026-07-11-101-lead-unlock.md and the
             `supports_*` capability flags on `provider_spec.ProviderSpec`
             that gate each of those call sites instead of crashing.)
- `codex`  → always `codex` (the role's whole point)
- `gemini` → always `gemini` (the role's whole point)
- `opencode` → always `opencode` (the role's whole point)
- `cursor` → always `cursor` (the role's whole point)
- everything else → user config wins; default `claude`

Config file: `~/.takkub/role-providers.json`. Created on first read
if missing (empty `{}`). Hand-edit to override:

    {"backend": "codex", "qa": "gemini"}

`provider_for("backend")` then returns `"codex"`. Restart cockpit
to pick up changes (no live reload in v1).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Iterable
from concurrent.futures import Future
from pathlib import Path

from .config import SETTINGS_HOME as _BASE_DIR
from .provider_spec import PROVIDER_REGISTRY

CLAUDE = "claude"
CODEX = "codex"
GEMINI = "gemini"
OPENCODE = "opencode"
CURSOR = "cursor"
# Dynamic — derived from the registry (issue #103 Phase 0) instead of a
# hand-maintained frozenset, so a new PROVIDER_REGISTRY entry is
# automatically a valid provider everywhere this constant is consulted.
VALID_PROVIDERS = frozenset(PROVIDER_REGISTRY.keys())

# Roles whose provider is hard-coded — cannot be overridden by config.
# Provider-named roles' whole identity IS that CLI — remapping them would be
# a contradiction (a "codex" pane not running codex). `lead` was
# forced here too until issue #101's degraded-mode unlock; it is now a
# regular (optional) override — see the module docstring's "Resolution
# rules" for what a non-claude Lead loses.
_FORCED_PROVIDER = {
    "codex": CODEX,
    "gemini": GEMINI,
    "opencode": OPENCODE,
    "cursor": CURSOR,
}

# Roles whose CLI is fixed and must not be offered as an override in the UI.
FORCED_ROLES = frozenset(_FORCED_PROVIDER)

# The substitute ring every picker walks — the pre-spawn quota/availability
# skip (`effective_provider_for`), the mid-task reroute
# (`limit_autoresume.AutoResumeMixin._pick_reroute_provider`) and the
# spawn-failure hop (`spawn_engine`). It is a RING, not a priority list:
# the walk starts just after the provider that hit/failed and wraps, so
# work spreads across whatever the operator has enabled+installed instead
# of every degrade landing on the same favourite. (Until 2.1.16 this was
# `(claude, …)` walked from the head, which made claude the universal
# fallback on any machine where it was merely present.) Candidates that
# are disabled, not installed or still quota-hit are skipped.
PROVIDER_RING: tuple[str, ...] = (CLAUDE, CODEX, GEMINI, OPENCODE, CURSOR)


def config_path(project: str | None = None) -> Path:
    """Where the role→provider mapping lives — the single V2 `routing.json`
    target (#504 cut half), global and every project merged into one file
    now, so ``project`` no longer selects a different physical file. Kept
    (ignoring ``project``) for callers that snapshot/watch this path
    (`settings_window`'s Save & Apply rollback, `FileTransaction`)."""
    return _routing_target()


def _routing_target() -> Path:
    from .core.storage.layout import storage_layout_v2
    from .core.storage.v2_target import effective_data_home

    home = effective_data_home(None, prefer_primary=True)
    return storage_layout_v2(home).config_dir / "routing.json"


def _read_routing() -> dict:
    """``{"global": {...}, "projects": {name: {...}}}`` — missing/corrupt
    target reads as both-empty, never raises."""
    from .core.storage.legacy_reader import read_json

    raw = read_json(_routing_target())
    global_data = raw.get("global") if isinstance(raw, dict) else None
    projects = raw.get("projects") if isinstance(raw, dict) else None
    return {
        "global": global_data if isinstance(global_data, dict) else {},
        "projects": projects if isinstance(projects, dict) else {},
    }


def _write_routing(global_data: dict, projects: dict) -> None:
    import time

    from .cached_read import invalidate
    from .core.storage.json_io import write_json_atomic

    target = _routing_target()
    write_json_atomic(
        target,
        {"schema": 1, "updated_at": time.time(), "global": global_data, "projects": projects},
    )
    invalidate(target)


def _sanitize_providers(data: dict) -> dict[str, str]:
    # Drop entries with unknown providers so a typo in the JSON doesn't
    # silently route a role to nothing.
    return {
        str(role).lower(): str(provider).lower()
        for role, provider in data.items()
        if str(provider).lower() in VALID_PROVIDERS
    }


_migrating_legacy_overrides = False


def _migrate_legacy_global_overrides_once() -> None:
    """#515 Settings diet: a plain role→provider override with no model/
    effort pinned belongs in `role-models.json` now too (`role_models.
    provider_for_role`/`set_provider` — a bare ``{"provider": p}`` entry),
    so a role's provider lives in exactly one place instead of two files
    that could disagree. One-time, idempotent, global scope only (the real
    per-project file — `config_path(project)` for a real project — is left
    untouched; #515 only retired the redundant *global* half, since
    `role-models.json` has always been global-only, same shape).

    Never touches the per-project files, and safe to call on every
    `load_providers(None)` — the global file only ever carries anything
    worth migrating once, on an upgrade from a pre-#515 install; the very
    next read finds `role-providers.json` already archived (or freshly
    recreated empty by the existence-check below it), so this is a no-op
    thereafter.

    Guarded against re-entry (B-H2 follow-up, 2026-09-07): defensive only
    since #504's cut — `role_models.set_provider` no longer calls back into
    `load_providers`, so nothing currently re-enters this function mid-loop,
    but the guard costs nothing to keep.
    """
    global _migrating_legacy_overrides
    if _migrating_legacy_overrides:
        return
    global_path = _BASE_DIR / "role-providers.json"
    if not global_path.exists():
        return
    _migrating_legacy_overrides = True
    try:
        try:
            data = json.loads(global_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        legacy = _sanitize_providers(data) if isinstance(data, dict) else {}
        if legacy:
            from . import role_models

            # The Providers & Roles override is the more explicit, more recent
            # action than whatever the model picker implied — it wins even when
            # `role-models.json` already has an entry for the same role (mirrors
            # `provider_for`'s old precedence: role-providers > role-models).
            for role, provider in legacy.items():
                role_models.set_provider(role, provider)
        from . import config as _config

        _config.archive_settings_file(global_path)
    finally:
        _migrating_legacy_overrides = False


def load_providers(project: str | None = None) -> dict[str, str]:
    """Return the role→provider mapping for ``project`` (or global when None).

    A ``project`` with no entry in `routing.json`'s ``projects`` bucket falls
    back to the global mapping, so a fresh tab inherits global overrides
    until it saves its own. A project WITH an entry (even ``{}``) resolves
    from it directly, no inheritance — `save_providers` always writes a key
    for a project it's ever been called with, so "no key" and "empty
    mapping" stay distinguishable (#480).
    """
    if project is None:
        _migrate_legacy_global_overrides_once()

    if project:
        routing = _read_routing()
        if project in routing["projects"]:
            return _sanitize_providers(routing["projects"][project])
        return load_providers(None)  # inherit global defaults

    # Global scope: role-models.json is the one store now (#515) — every
    # role with a `provider` field there, whether it came from a model pick
    # or a bare `role_models.set_provider` override.
    from . import role_models

    return _sanitize_providers(
        {role: entry["provider"] for role, entry in role_models.all_models().items()}
    )


def save_providers(mapping: dict[str, str], project: str | None = None) -> None:
    """Persist the mapping (this project's `routing.json` entry when
    ``project`` given, else every global role in ``role-models.json`` — see
    :func:`load_providers`). Best-effort: raises only if the target dir is
    unwritable (very rare). Caller passes the full desired mapping — partial
    updates aren't supported."""
    cleaned = {
        str(role).lower(): str(provider).lower()
        for role, provider in mapping.items()
        if str(provider).lower() in VALID_PROVIDERS
    }
    if project:
        routing = _read_routing()
        routing["projects"][project] = cleaned
        _write_routing(routing["global"], routing["projects"])
    else:
        from . import role_models

        existing = role_models.all_models()
        for role, entry in existing.items():
            # Only clear a bare provider-only entry no longer in `cleaned` —
            # a role_models entry that also carries a model/effort pick came
            # from the model picker, not this mapping, and is never this
            # call's to drop (Providers & Roles renders a subset of roles).
            if role not in cleaned and not entry.get("model") and not entry.get("effort"):
                role_models.set_provider(role, "")
        for role, provider in cleaned.items():
            role_models.set_provider(role, provider)
        # role_models._save() already refreshes routing.json's global
        # bucket on every one of the set_provider calls above.


def role_provider_map(roles: Iterable[str], project: str | None = None) -> dict[str, str]:
    """Return ``{role: provider_for(role)}`` for the given roles (scoped to
    ``project`` when given).

    Used to seed the Pipeline-Settings page's per-role CLI dropdowns with the
    currently-configured mapping (forced roles resolve to their fixed CLI).
    """
    return {r: provider_for(r, project) for r in roles}


def save_role_overrides(
    mapping: dict[str, str],
    project: str | None = None,
    *,
    scope: Iterable[str] | None = None,
) -> None:
    """Persist only real overrides from a page payload (per-project when
    ``project`` given, else global).

    Drops forced roles (codex/gemini — their CLI is fixed) and claude
    defaults (claude is the implicit default, storing it adds noise), then
    writes the result via :func:`save_providers`. Mirrors the old
    RoleProviderDialog save behavior so the file stays minimal.

    "Implicit default" means what `provider_for` resolves to with no
    override — since #338 that is the role-models pin, not claude. A claude
    pick for a role the model picker has on another CLI is therefore a real
    override and is persisted; dropping it made "Lead ใช้ provider → Claude"
    a silent no-op (Lead respawned on codex twice, 2026-09-22).

    ``scope`` — when given, this call only owns overrides for roles in
    ``scope``: any pre-existing override for a role OUTSIDE ``scope`` (e.g. a
    custom role a UI page doesn't render a control for) is preserved instead
    of being silently dropped. Omit (default ``None``) to keep the historic
    full-replace behavior, where ``mapping`` is the complete desired mapping
    and anything missing from it is deleted.
    """
    overrides: dict[str, str] = {}
    if scope is not None:
        scope_set = {str(r).lower().strip() for r in scope}
        overrides = {r: p for r, p in load_providers(project).items() if r not in scope_set}
    for role, provider in (mapping or {}).items():
        r = str(role).lower().strip()
        p = str(provider).lower().strip()
        if r in FORCED_ROLES or p not in VALID_PROVIDERS:
            continue
        if p == CLAUDE:
            if _provider_from_role_models(r, project) == CLAUDE:
                continue
            if not project:
                # Global scope: the role-models pin IS the global store, so
                # drop it (model/effort included — they were picked for the
                # CLI the user just moved off) and let the baseline apply,
                # instead of storing a claude entry beside a stale pin.
                from . import role_models

                role_models.clear_model(r)
                continue
        overrides[r] = p
    save_providers(overrides, project)


def provider_for(role: str, project: str | None = None) -> str:
    """Resolve which CLI backs the given role.

    Returns one of `"claude"`, `"codex"`, `"gemini"`, etc. Consulted from the
    per-project (or global) role-providers mapping for everything else;
    defaults to `"claude"` when the role isn't in the config.
    """
    key = re.sub(r"#\d+$", "", (role or "").lower().strip())
    if key in _FORCED_PROVIDER:
        return _FORCED_PROVIDER[key]
    mapping = load_providers(project)
    if key in mapping:
        return mapping[key]
    return _provider_from_role_models(key, project)


def _provider_from_role_models(key: str, project: str | None = None) -> str:
    """Fallback for a role that `role-providers.json` says nothing about:
    honour the provider recorded alongside its model in `role-models.json`
    before defaulting to claude (#338).

    Both files are written by the same Settings page, and `role-models.json`
    stores `{"frontend": {"provider": "codex", "model": ..., "effort": ...}}`
    — a shape that reads as "run frontend on codex". It was never consulted
    here, so a team that set up model diversity entirely through the model
    picker (leaving `role-providers.json` empty, which is its shipped state)
    silently ran EVERY role on claude. Measured on a real cockpit: six roles
    configured across codex/gemini/claude, all six resolving to claude, with
    no event saying so.

    Only a role with no explicit mapping reaches here, so this never
    overrides a provider the user chose in Providers & Roles — it fills in
    the case that used to be a silent claude default. Imported lazily to keep
    this module's import graph flat (same reason `_provider_available` does).
    """
    try:
        from . import role_models

        entry = role_models.raw_model_for(key, project)
    except Exception:
        return CLAUDE
    if not entry:
        return CLAUDE
    provider = (entry[0] or "").strip().lower()
    return provider if provider in PROVIDER_REGISTRY else CLAUDE


# `_provider_available`'s CLI-installed check (`custom_discovery_fn`) walks
# PATH doing a real filesystem probe per call (`shutil.which` under the
# hood) — cheap in isolation, but this is called every ~5s watchdog tick for
# every "working" codex/gemini pane across every open project
# (`Orchestrator._check_stuck_tool_panes`), fully uncached, directly on the
# Qt main thread. Confirmed root cause of recurring `main_thread_stall`
# events (0.7-2s+ each) via captured main-thread stack traces landing here
# through `_check_idle_teammates` → `_check_stuck_tool_panes` →
# `effective_provider_for` (2026-08-22 investigation). A short TTL cache is
# enough for THIS probe only — it only needs to be fresher than "the next
# watchdog tick", not real-time; a CLI (un)install takes effect within one
# TTL window instead of instantly, which is an acceptable trade for cutting
# a per-pane-per-tick disk probe down to once per TTL.
#
# The `is_disabled()` toggle check below is deliberately OUTSIDE this cache
# (#343 regression from the first cut of this fix): Settings → Providers &
# Roles' "→ Claude" substitute badge (`settings_window._sync_role_provider_badge`)
# calls `_provider_available()` synchronously on every combo change and
# expects the disable toggle to be reflected immediately, not up to
# `_PROVIDER_AVAILABLE_TTL_S` seconds late. `is_disabled()` is a small JSON-file
# read, not a PATH walk, so it doesn't need the cache the CLI probe does.
_PROVIDER_AVAILABLE_TTL_S = 15.0
_provider_cli_installed_cache: dict[str, tuple[float, bool]] = {}
_provider_discovery_ui = False
_provider_discovery_pending: dict[str, Future] = {}


def start_background_provider_discovery() -> None:
    """Prime discovery for the desktop; its main thread only reads the cache."""
    global _provider_discovery_ui
    _provider_discovery_ui = True
    for provider in PROVIDER_RING:
        _provider_cli_installed(provider)


def reset_provider_available_cache() -> None:
    """Clear the CLI-installed TTL cache. Test-only hook so one test's
    monkeypatched discovery result can't leak into the next via the
    module-global cache (production code relies on the TTL expiring on its
    own and never needs to call this)."""
    _provider_cli_installed_cache.clear()
    for future in _provider_discovery_pending.values():
        future.cancel()
    _provider_discovery_pending.clear()


def _provider_available(provider: str) -> bool | None:
    """True iff `provider` can run, or None while desktop discovery is cold.

    Two ways a provider becomes unusable:
      1. Toggled off in Settings → Providers & Roles (`disabled-providers.json`).
      2. Its CLI isn't installed (binary not on PATH).

    #639: `claude` used to short-circuit to True here, unconditionally. Since
    it is also first in `_REROUTE_PRIORITY`, that made it the universal
    fallback even for someone who never installed it or deliberately turned it
    off — the reported symptom was a Lead pinned to codex that opened as
    claude on every degrade, on a machine with no Claude subscription. It now
    goes through the same two checks as everyone else. The baseline role it
    used to play is preserved where it belongs instead: a role explicitly
    CONFIGURED as claude still spawns claude (`effective_provider_for`), and
    when nothing at all is available the caller keeps its configured provider
    and fails loudly at spawn rather than silently running the wrong CLI.
    Imports are lazy so this stays a thin per-role config module with no
    hard dependency on provider_state / the CLI helpers at import time.

    Discovery goes through the registered spec's ``custom_discovery_fn``
    (issue #103 Phase 0) instead of a hand-written per-provider branch —
    each wrapper (``provider_spec._discover_codex`` etc.) still does its
    ``from .codex_helper import find_codex_executable`` lazily *inside* the
    call, so a test that monkeypatches ``codex_helper.find_codex_executable``
    keeps working exactly as before.

    Only the CLI-installed probe is cached (per provider, for
    `_PROVIDER_AVAILABLE_TTL_S`) — see the module comment above this
    function for why the disable-toggle check below is deliberately not.
    """
    # (1) user-intent toggle — always read live, never cached.
    try:
        from .provider_state import is_disabled

        if is_disabled(provider):
            return False
    except Exception:
        pass

    return _provider_cli_installed(provider)


def _provider_cli_installed(provider: str) -> bool | None:
    """Refresh stale desktop results without waiting for a filesystem probe."""
    now = time.monotonic()
    on_desktop_thread = (
        _provider_discovery_ui and threading.current_thread() is threading.main_thread()
    )
    if on_desktop_thread:
        pending = _provider_discovery_pending.get(provider)
        if pending is not None and pending.done():
            del _provider_discovery_pending[provider]
            if not pending.cancelled():
                result = pending.result()
                if result[0] >= _provider_cli_installed_cache.get(provider, (0.0, False))[0]:
                    _provider_cli_installed_cache[provider] = result
    cached = _provider_cli_installed_cache.get(provider)
    if cached is not None and now - cached[0] < _PROVIDER_AVAILABLE_TTL_S:
        return cached[1]

    if on_desktop_thread:
        if provider not in _provider_discovery_pending:
            from . import bg_pool

            _provider_discovery_pending[provider] = bg_pool.submit(_probe_cli_installed, provider)
        return cached[1] if cached is not None else None

    result = _probe_cli_installed(provider)
    _provider_cli_installed_cache[provider] = result
    return result[1]


def _probe_cli_installed(provider: str) -> tuple[float, bool]:
    result = _provider_cli_installed_uncached(provider)
    return time.monotonic(), result


def _provider_cli_installed_uncached(provider: str) -> bool:
    try:
        spec = PROVIDER_REGISTRY.get(provider)
        if spec is not None and spec.custom_discovery_fn is not None:
            found = spec.custom_discovery_fn()
            if found is None:
                return False
            # #898: an npm placeholder (`opencode-ai` before its postinstall
            # ran) is on PATH but can never start — treat it as not installed
            # so roles (Lead included) substitute instead of spawn-failing.
            from ._pty_backend import _looks_like_valid_executable

            return _looks_like_valid_executable(str(found))
    except Exception:
        return False
    return True


_LOGGED_OUT_CACHE: dict[str, tuple[float, bool]] = {}
_LOGGED_OUT_TTL_S = 60.0


# Providers with a credential store we can read before spawning
# (`accounts_adapter.login_status`). opencode/cursor have no confirmed
# location: nothing is guessed for them, they are only skipped after their
# own screen showed a login wall (`mark_auth_failed`).
_PRESPAWN_AUTH_PROBES: tuple[str, ...] = (CLAUDE, CODEX, GEMINI)

# Env keys that authenticate a CLI without any credential file.
_AUTH_ENV_KEYS: dict[str, tuple[str, ...]] = {
    CLAUDE: (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
    ),
    CODEX: ("OPENAI_API_KEY", "CODEX_API_KEY"),
}

# provider -> time its own screen showed it was not signed in.
_AUTH_FAILED_SEEN: dict[str, float] = {}
_AUTH_FAILED_TTL_S = 600.0


def mark_auth_failed(provider: str) -> None:
    """Remember that *provider*'s pane just showed a login wall, so failover
    does not walk straight back onto it (#1083). In memory, expires after
    `_AUTH_FAILED_TTL_S`; touches no credential or setting."""
    name = str(provider or "").strip().lower()
    if name in VALID_PROVIDERS:
        _AUTH_FAILED_SEEN[name] = time.time()


def _seen_auth_failed(provider: str) -> bool:
    return time.time() - _AUTH_FAILED_SEEN.get(provider, 0.0) < _AUTH_FAILED_TTL_S


def _known_logged_out(provider: str) -> bool:
    """True only when we can PROVE *provider* has no login on this machine.

    #1083: a queued task fell over to gemini (agy) on a machine where it had
    never signed in, and sat on Google's OAuth menu. Anything short of proof
    (unreadable store, Credential Manager / Keychain only, API key or custom
    backend, no probe for this provider) answers False. Cached: the keyring
    read is a subprocess on macOS."""
    if provider not in _PRESPAWN_AUTH_PROBES:
        return False
    now = time.time()
    hit = _LOGGED_OUT_CACHE.get(provider)
    if hit is not None and now - hit[0] < _LOGGED_OUT_TTL_S:
        return hit[1]
    try:
        out = _probe_logged_out(provider)
    except Exception:
        out = False
    _LOGGED_OUT_CACHE[provider] = (now, out)
    return out


def _probe_logged_out(provider: str) -> bool:
    """Every account home of *provider* reports "no login" (read-only)."""
    from . import accounts_adapter

    if provider == GEMINI:
        return accounts_adapter.gemini_login_status().state == accounts_adapter.LOGGED_OUT
    if any(os.environ.get(k) for k in _AUTH_ENV_KEYS.get(provider, ())):
        return False
    from . import user_profile

    # The CLI's own home counts too: an installed cockpit's isolated home is
    # only filled from it at spawn time.
    native = Path.home() / f".{provider}"
    homes: list[tuple[str, bool]] = [("", True), (str(native), True)]
    homes += [
        (p["config_dir"], False)
        for p in user_profile.profiles_for_provider(provider)
        if p["name"] != user_profile.DEFAULT_PROFILE and p["config_dir"]
    ]
    for config_dir, is_default in homes:
        status = accounts_adapter.login_status(provider, config_dir, is_default=is_default)
        if status.state != accounts_adapter.LOGGED_OUT:
            return False
        if config_dir:
            home = Path(config_dir)
        elif provider == CODEX:
            from .codex_helper import codex_home

            home = codex_home()
        else:
            home = user_profile._DEFAULT_CONFIG_DIR
        if _has_custom_auth(provider, home):
            return False
    return True


def _has_custom_auth(provider: str, home: Path) -> bool:
    """A setup under *home* that logs in without the usual credential file."""
    if provider == CLAUDE and (home / "takkub-claude-auth.json").is_file():
        return True
    name, needles = (
        ("config.toml", ("cli_auth_credentials_store", "model_provider"))
        if provider == CODEX
        else ("settings.json", ("apiKeyHelper", "CLAUDE_CODE_USE_", "ANTHROPIC_"))
    )
    try:
        text = (home / name).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return any(n in text for n in needles)


def _configured_unusable(provider: str) -> bool:
    """A role's own CLI is known not to be signed in. The screen-observed
    memory is ignored for claude/codex: one account failing says nothing
    about the account another project spawns with."""
    if _known_logged_out(provider):
        return True
    return provider not in (CLAUDE, CODEX) and _seen_auth_failed(provider)


def pick_recovery_provider(failed: str, *, auth_failed: bool) -> str | None:
    """Choose a usable recovery provider, or keep the assignment pending."""
    failed = str(failed or "").strip().lower()
    retry_claude = failed == CLAUDE and not auth_failed
    claude_auth_failed = (auth_failed and failed == CLAUDE) or _seen_auth_failed(CLAUDE)
    if (
        (retry_claude or not claude_auth_failed)
        and _provider_available(CLAUDE)
        and not _known_logged_out(CLAUDE)
    ):
        return CLAUDE
    return pick_substitute_provider({failed, CLAUDE}, after=failed)


def pick_substitute_provider(exclude: Iterable[str], after: str | None = None) -> str | None:
    """The next provider on `PROVIDER_RING` after `after` (wrapping) that is
    not in `exclude`, is enabled+installed, not known to be signed out and not
    recorded quota-hit right now — or `None` when nothing qualifies. Pure aside from the
    `_provider_available`/`provider_state` reads: no logging, no notice;
    callers that need those wrap this (`effective_provider_for` for the
    silent substitution, `provider_quota_skip_info` for the one-shot
    log/notice detail, `_pick_reroute_provider` for the mid-task move)."""
    from . import provider_state

    excluded = {str(p or "").strip().lower() for p in exclude}
    ring = list(PROVIDER_RING)
    if after in ring:
        start = ring.index(after) + 1
        ring = ring[start:] + ring[:start]
    now = time.time()
    for candidate in ring:
        if candidate not in VALID_PROVIDERS or candidate in excluded:
            continue
        if not _provider_available(candidate):
            continue
        if not provider_state.is_quota_ready(candidate, now):
            continue
        if _known_logged_out(candidate) or _seen_auth_failed(candidate):
            continue
        return candidate
    return None


def configured_providers(project: str | None = None) -> set[str] | None:
    """CLIs the user's own settings map to some position (#1110), or ``None``
    when they never mapped anything — then every enabled CLI is fair game, as
    on a fresh install. Forced slots (codex/gemini/opencode/cursor as the role
    NAME) exist on every machine and say nothing about the user's choice."""
    mapping = load_providers(project)
    if not mapping and not load_providers(None):
        return None
    from .roles import all_role_names

    roles = (set(all_role_names()) | set(mapping)) - FORCED_ROLES - {"shell"}
    return {provider_for(role, project) for role in roles}


def effective_provider_for(role: str, project: str | None = None) -> str:
    """Resolve which CLI will *actually* back the role this spawn.

    Like `provider_for()` but degrades a role whose provider is unavailable
    — toggled off OR not installed — to the next enabled+installed provider
    on `PROVIDER_RING` (walked from just after the configured one, so no
    single CLI is everyone's fallback). The role keeps its identity (a
    "gemini" pane is still a "gemini" pane); only the engine behind it
    changes: an assigned slot never fails or refuses while any other
    provider is usable.

    `provider_for()` answers "which CLI is *configured* for this role"
    (static identity); this answers "which CLI is *usable* right now"
    (runtime). Spawn-time decisions should use this one.

    #572: also degrades away from a provider that's currently recorded
    quota-hit (`provider_state.is_quota_ready`) — the same signal
    `limit_autoresume`'s post-hit reroute (#514) already uses, just
    consulted BEFORE the spawn instead of after it burns a pane boot and
    immediately re-hits the same wall. Walks `_REROUTE_PRIORITY` for a
    ready substitute, same as the post-hit picker. A forced-identity role
    (the role name itself IS the CLI — `FORCED_ROLES`) is exempt: its whole
    point is that one provider, so it spawns onto it regardless and the
    existing park-on-hit behaviour (unchanged) takes over if it's still
    quota-hit when it actually runs.
    """
    # Pane shards (for example ``codex#2``) share their base role's provider.
    role = re.sub(r"#\d+$", "", role or "")
    desired = provider_for(role, project)
    if desired == CLAUDE:
        # Explicit configuration always wins over availability: a role set to
        # claude spawns claude and fails visibly if claude is broken, rather
        # than being quietly moved onto a CLI the user did not choose.
        return CLAUDE
    available = _provider_available(desired)
    if available is None:
        # A cold cache does not establish that the configured CLI is missing.
        # The native launch path still checks its executable before spawning.
        return desired
    if not available:
        # #639: was `return CLAUDE` unconditionally. Pick the next AVAILABLE
        # provider on the ring instead; `or desired` keeps the configured
        # provider (and a loud spawn failure) when nothing qualifies — never
        # a silent swap onto a CLI that is not installed or was switched off.
        return pick_substitute_provider({desired}, after=desired) or desired
    if role.lower().strip() != "lead" and _configured_unusable(desired):
        # #1083: a teammate pane on a signed-out CLI only sits on its login
        # menu. The Lead is interactive, so the user can sign in right there.
        return pick_substitute_provider({desired}, after=desired) or desired
    if role.lower().strip() in FORCED_ROLES:
        return desired
    from . import provider_state

    if provider_state.is_quota_ready(desired):
        return desired
    return pick_substitute_provider({desired}, after=desired) or desired


def provider_quota_skip_info(
    role: str, project: str | None = None
) -> tuple[str, str, float] | None:
    """`(desired_provider, fallback_provider, reset_at)` when resolving
    `role` right now would substitute away from its configured provider
    because that provider is recorded quota-hit, else `None`.

    Mirrors `effective_provider_for`'s quota branch exactly, but as a
    side-effect-free query instead of the resolution itself — callers that
    need to log/notify ONCE for an assign (`_assign_dispatch`, the single
    chokepoint every spawn passes through) call this once there, rather than
    `effective_provider_for` itself logging on every one of its many
    per-assign call sites (codex task-rewrite check, file-read capability
    lookup, model/effort validation, ...).
    """
    stripped = re.sub(r"#\d+$", "", role or "")
    desired = provider_for(stripped, project)
    if desired == CLAUDE or not _provider_available(desired):
        return None
    if stripped.lower().strip() != "lead" and _configured_unusable(desired):
        return None  # `provider_unavailable_substitution_info` reports it
    if stripped.lower().strip() in FORCED_ROLES:
        return None
    from . import provider_state

    if provider_state.is_quota_ready(desired):
        return None
    fallback = pick_substitute_provider({desired}, after=desired)
    if fallback is None:
        return None
    return desired, fallback, provider_state.quota_reset_at(desired)


def provider_unavailable_substitution_info(
    role: str, project: str | None = None
) -> tuple[str, str] | None:
    """`(desired_provider, substitute)` when `role`'s configured provider is
    not usable right now (switched off in Settings, or its CLI is not
    installed) and resolving it will therefore run a DIFFERENT CLI, else
    `None`.

    #639 proposal 3: the substitution used to be completely silent — the pane
    simply came up on another CLI and the operator had to notice by reading
    the header. Same side-effect-free query shape as
    `provider_quota_skip_info` so `_assign_dispatch` can notify once per
    assign instead of on every `effective_provider_for` call.

    Returns `None` when nothing is substituted, including the case where no
    substitute qualifies at all — there the role keeps its configured
    provider and fails at spawn, which is its own (louder) signal.
    """
    stripped = re.sub(r"#\d+$", "", role or "")
    desired = provider_for(stripped, project)
    if desired == CLAUDE:
        return None
    available = _provider_available(desired)
    if available is None or (
        available and (stripped.lower().strip() == "lead" or not _configured_unusable(desired))
    ):
        return None
    substitute = pick_substitute_provider({desired}, after=desired)
    if substitute is None or substitute == desired:
        return None
    return desired, substitute


# ── model-id family patterns (issue #127) ───────────────────────────────────
# Recognizable naming conventions for each provider's own model ids. Used to
# catch a --model override that is unambiguously from the WRONG provider (for
# example a claude-* id assigned to a role that maps to gemini/agy) instead of
# letting it through to spawn, where the CLI just warns "model ... is not
# recognized, using default" and silently falls back — the exact #127 report.
#
# Providers that route to many third-party backends by design (opencode's
# `-m provider/model` across 75+ integrations, cursor's multi-backend model
# picker) intentionally have NO entry here: almost any id can legitimately be
# valid for them, so they are never blocked or warned about by family.
_MODEL_ID_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    CLAUDE: (
        re.compile(r"^claude[-_]", re.IGNORECASE),
        re.compile(r"^(opus|sonnet|haiku|fable)([-_]|$)", re.IGNORECASE),
    ),
    CODEX: (
        re.compile(r"^gpt[-_]", re.IGNORECASE),
        re.compile(r"^o[1-9][a-z0-9-]*$", re.IGNORECASE),
        re.compile(r"^codex", re.IGNORECASE),
    ),
    GEMINI: (re.compile(r"^gemini[-_]", re.IGNORECASE),),
}


def _model_family(model: str) -> str | None:
    """Return the provider whose naming pattern ``model`` matches, else None.

    ``None`` means either the id is genuinely new/unrecognized, or it belongs
    to a router provider with no pattern table — both are non-findings here,
    not a family match.
    """
    for provider, patterns in _MODEL_ID_PATTERNS.items():
        if any(p.match(model) for p in patterns):
            return provider
    return None


def assign_provider_override_error(
    provider: str | None,
) -> str | None:
    """Return a user-facing error when ``--provider`` cannot be honored.

    Validates a Lead-issued PER-ASSIGN escape hatch (issue #270): when a
    role's configured provider is stuck (boot-stalled CLI, broken MCP
    config, auth wall, ...) and no auto-degrade has fired yet, Lead can
    force this ONE assign's fresh spawn onto a different, working CLI
    without hand-editing role-providers.json (which needs a cockpit
    restart to take effect — see the module docstring). Only fires for a
    genuinely unusable target: an unknown provider name, or a known one
    that's disabled/not installed right now (that override would just fail
    the exact same way). Deliberately does NOT special-case forced-identity
    roles (codex/gemini/...) — the same pane-scoped substitution already
    happens automatically via ``PaneState.provider_override`` when their
    own CLI is unavailable (see :func:`effective_provider_for`); this just
    lets Lead trigger the same substitution manually and earlier.
    """
    normalized = str(provider or "").strip().lower()
    if not normalized:
        return None
    if normalized not in VALID_PROVIDERS:
        from .removed_providers import is_removed_provider, removed_provider_message

        if is_removed_provider(normalized):
            return removed_provider_message(normalized)
        return (
            f"--provider '{normalized}' is not a known provider "
            f"(valid: {', '.join(sorted(VALID_PROVIDERS))})"
        )
    if _provider_available(normalized) is False:
        return (
            f"--provider '{normalized}' is not available right now (disabled in "
            "Settings → Providers & Roles, or its CLI isn't installed) — this "
            "override would just fail the same way; fix that first or pick a "
            "different provider"
        )
    return None


def assign_provider_override_warning(provider: str | None) -> str | None:
    """Return a non-blocking heads-up when an explicit ``--provider``
    (validated already by :func:`assign_provider_override_error`) is
    currently recorded quota-hit.

    #572: an explicit ``--provider`` is a deliberate Lead choice — unlike
    the automatic role→provider resolution (`effective_provider_for`), it is
    always honoured, never silently substituted. This only warns that the
    spawn will likely hit the same wall the pane is already recorded
    against, so Lead can decide with the reset time in hand instead of
    finding out from a burned pane boot.
    """
    normalized = str(provider or "").strip().lower()
    if not normalized or normalized == CLAUDE or normalized not in VALID_PROVIDERS:
        return None
    if _configured_unusable(normalized):
        return (
            f"--provider '{normalized}' ดูเหมือนยังไม่ได้ login — จะเปิดตามที่สั่ง แต่ pane น่าจะค้างที่หน้า login"
        )
    from . import provider_state

    if provider_state.is_quota_ready(normalized):
        return None
    reset_at = provider_state.quota_reset_at(normalized)
    human = _short_duration(max(0, reset_at - time.time())) if reset_at else "ไม่ทราบ"
    return (
        f"--provider '{normalized}' ยังไม่ reset (กลับ {human}) — จะ assign ไปที่ "
        f"'{normalized}' ตามที่สั่งอยู่ดี แต่คาดว่าจะชนโควตาซ้ำ"
    )


def _short_duration(total_seconds: float) -> str:
    """ "Xh Ym" / "Xm" / "Xs" — same coarse phrasing as `orchestrator_text.
    _human_duration`, duplicated (not imported) so this pure config leaf
    stays free of that module: `provider_config` sits under modules like
    `worktree_manager` (via `user_profile`) that the `worktree-manager-leaf`
    import-linter contract must keep free of `orchestrator_text`."""
    secs = max(0, int(total_seconds))
    hours, rem = divmod(secs, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours}h{minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def assign_model_override_error(
    role: str,
    model: str | None,
    project: str | None = None,
    provider_override: str | None = None,
) -> str | None:
    """Return a user-facing error when ``--model`` cannot reach this role.

    Validation is intentionally based on the provider that will *actually*
    spawn, including provider substitution.  This keeps a per-assign model id
    from being silently ignored by a current or future provider that has no
    :class:`ProviderSpec` ``model_flag``, and (issue #127) blocks a model id
    that unambiguously belongs to a DIFFERENT provider's naming scheme (for
    example a claude-* id sent to a role that maps to gemini/agy). A model id
    that simply isn't recognized by any known pattern is NOT blocked here —
    see :func:`assign_model_override_warning` for that softer case, since a
    provider can ship a brand-new model id at any time.

    ``provider_override`` — issue #270: when the SAME assign also carries a
    validated ``--provider``, that provider is what will actually spawn, not
    the role's normal config/availability resolution. Pass it through so
    ``--model claude-opus-5 --provider claude`` on a codex-mapped role is
    validated against claude (and succeeds) instead of against codex (and
    wrongly blocked as a cross-provider id).
    """
    normalized = str(model or "").strip()
    if not normalized:
        return None

    from .provider_spec import PROVIDER_REGISTRY

    provider = (provider_override or "").strip().lower() or effective_provider_for(role, project)
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None:
        return (
            f"--model cannot be used for role '{role}': "
            f"effective provider '{provider}' is not registered"
        )
    if spec.model_flag is None:
        return (
            f"--model is not supported by provider '{provider}' "
            f"(role '{role}' has no ProviderSpec.model_flag)"
        )
    family = _model_family(normalized)
    if family is not None and family != provider and provider in _MODEL_ID_PATTERNS:
        display = spec.display_name or provider.capitalize()
        # #270: when the caller didn't already pass a --provider override,
        # point at the actual escape hatch instead of leaving Lead stuck —
        # the old message only said what was wrong, never what to do about it.
        hint = (
            ""
            if provider_override
            else f" · add --provider {family} to the same assign to force this"
        )
        return (
            f"--model '{normalized}' looks like a {family} model id, but role "
            f"'{role}' → provider '{provider}' ({display}); use a {provider} "
            f"model id instead of a {family} one (role→provider mapping: "
            f"'{role}' → '{provider}'){hint}"
        )
    return None


def assign_model_override_warning(
    role: str,
    model: str | None,
    project: str | None = None,
    provider_override: str | None = None,
) -> str | None:
    """Return a non-blocking heads-up when ``--model`` isn't a recognized id
    for the effective provider, but also isn't confidently from a different
    one (that case is :func:`assign_model_override_error`'s hard block, not
    this warning).

    Only fires for providers with a KNOWN naming scheme in
    ``_MODEL_ID_PATTERNS`` — router providers (opencode/cursor) accept model
    ids from many backends by design and are never warned about here.

    ``provider_override`` — see :func:`assign_model_override_error`'s
    docstring (issue #270); same "this is what will actually spawn" reasoning.
    """
    normalized = str(model or "").strip()
    if not normalized:
        return None

    from .provider_spec import PROVIDER_REGISTRY

    provider = (provider_override or "").strip().lower() or effective_provider_for(role, project)
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None or spec.model_flag is None:
        return None
    if provider not in _MODEL_ID_PATTERNS:
        return None
    family = _model_family(normalized)
    if family == provider:
        return None
    if family is not None:
        # Belongs to a different provider's naming scheme — that's
        # assign_model_override_error's hard block, not this softer warning.
        return None
    return (
        f"--model '{normalized}' does not match any known {provider} model id "
        f"pattern (role '{role}' → provider '{provider}'); continuing — if this "
        f"is a new model that's fine, but if it was meant for another provider "
        f"the CLI may silently fall back to its own default instead of using it"
    )


def assign_effort_override_error(
    role: str,
    effort: str | None,
    project: str | None = None,
    provider_override: str | None = None,
) -> str | None:
    """Return a user-facing error when ``--effort`` (issue #323) cannot reach
    this role.

    Validated against the provider that will *actually* spawn (including a
    ``--provider`` override on the same assign — same "what actually spawns"
    reasoning as :func:`assign_model_override_error`, issue #270).

    A provider with no ``ProviderSpec.effort_flag`` at all (opencode/
    cursor today — #103 gap, no CLI knob to inject one) is NOT an error here:
    issue #323's own acceptance criteria requires it degrade silently,
    exactly like :func:`spawn_engine._append_provider_effort` already no-ops
    for such a provider. Only a level string the provider's CLI does NOT
    accept is blocked, mirroring the model id family mismatch that
    :func:`assign_model_override_error` blocks. gemini/agy gained a real
    ``--effort`` knob (#125 fixed upstream in agy 1.1.10 — see
    ``provider_spec.gemini_spec``'s own comment) and is validated the same
    way claude/codex are.
    """
    normalized = str(effort or "").strip().lower()
    if not normalized:
        return None

    from .provider_spec import PROVIDER_REGISTRY

    provider = (provider_override or "").strip().lower() or effective_provider_for(role, project)
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None:
        return (
            f"--effort cannot be used for role '{role}': "
            f"effective provider '{provider}' is not registered"
        )
    if spec.effort_flag is None:
        return None
    if spec.effort_levels and normalized not in spec.effort_levels:
        display = spec.display_name or provider.capitalize()
        return (
            f"--effort '{normalized}' is not accepted by provider '{provider}' "
            f"({display}); valid levels: {', '.join(spec.effort_levels)}"
        )
    return None


# Capability labels surfaced to the user when Lead is degraded off claude
# (issue #101). Keyed to the `ProviderSpec.supports_*` flag that gates the
# affected call site, so a future provider that gains one of these
# capabilities just flips its flag and drops off this list automatically —
# no hand-maintained enable list to forget to update.
_LEAD_CAPABILITY_LABELS: tuple[tuple[str, str], ...] = (
    ("supports_mirror", "mobile mirror (มือถือ mirror หน้าจอ Lead)"),
    ("supports_resume", "session resume (--resume · มือถือปุ่ม Resume)"),
    ("supports_remote_history", "remote-control history (มือถือดูประวัติแชท Lead ย้อนหลัง)"),
    (
        "supports_lead_questions",
        "question card (การ์ดคำถามในแถบพิมพ์ Lead — provider ไม่มี picker ที่ตรวจยืนยันได้)",
    ),
    ("supports_token_meter", "token/limit meter (usage แถบสถานะ อิง JSONL transcript)"),
    ("supports_hooks", "SessionStart hook (session-report auto session-uuid tracking)"),
    (
        "supports_auto_memory",
        "auto-memory (จดบทเรียนอัตโนมัติ /memory — Lead นี้ยังอ่าน memory กลางได้ "
        "ผ่าน AGENTS.md แต่ต้องจดเพิ่มเป็นไฟล์เอง #687)",
    ),
)


def lead_capability_gap_for_provider(provider: str) -> list[str]:
    """Missing Lead-only capability labels if Lead were backed by `provider`.

    Pure function of a provider name — no role/project lookup, no disk
    read — so callers can warn reactively on an unsaved selection (e.g. the
    Roles-page Access tab's provider combo while the user is still editing
    a draft) without touching provider-overrides.json.
    """
    from .provider_spec import PROVIDER_REGISTRY

    if provider == CLAUDE:
        return []
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None:
        return [label for _, label in _LEAD_CAPABILITY_LABELS]
    return [label for flag, label in _LEAD_CAPABILITY_LABELS if not getattr(spec, flag, False)]


def lead_missing_capability(flag: str, project: str | None = None) -> str | None:
    """Return the current Lead provider's name if it lacks `flag` (a
    `ProviderSpec.supports_*` attribute name), else `None` (claude, or a
    provider that actually has the flag).

    For call sites that only care about ONE capability — e.g. `remote/api.py`'s `resume_lead` gates
    specifically on `"supports_resume"` rather than blocking on ANY gap
    (a future provider could have mirror but not resume, or vice versa).
    """
    from .provider_spec import PROVIDER_REGISTRY

    provider = effective_provider_for("lead", project)
    if provider == CLAUDE:
        return None
    spec = PROVIDER_REGISTRY.get(provider)
    if spec is None or not getattr(spec, flag, False):
        return provider
    return None
