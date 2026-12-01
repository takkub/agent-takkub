"""Role-aware pane tools (MCPs + plugins) policy system.

Configurable via `v2/capabilities/mcp/permissions.json` under the cockpit's
data home (#504 cut half — direct V2 read/write, no V1 file, no dual-write
mirror): per-role allowlists for MCPs and plugins. Roles not in the policy
fall back to defaults. Enables cockpit operator to control which tools each
teammate sees without code edits.

Schema:
  {
    "version": 1,
    "roles": {
      "<role>": {
        "mcps": ["name", ...],
        "plugins": ["name", ...]
      }
    }
  }

Missing roles/keys default to built-in policy. Validation: role names must
match [a-z0-9][a-z0-9_-]*. Load/save are atomic (tmp+replace) and safe
against concurrent access.
"""

from __future__ import annotations

import logging
import pathlib
import re

from .roles import all_role_names

_log = logging.getLogger(__name__)


def known_roles_base() -> frozenset[str]:
    """Every built-in role name (controls which keys are valid in the policy
    file before any custom-role union). A function — not a hand-duplicated
    frozenset — so it always matches `roles.py`'s registry; a previous
    hand-maintained copy here drifted to include roles that were never
    actually registered anywhere (e.g. "analyst"/"security"/"docs") while
    missing real ones (e.g. "shell")."""
    return frozenset(all_role_names())


def path() -> pathlib.Path:
    """Where the policy lives (the V2 target). Function form lets tests
    patch it."""
    from .core.storage.layout import storage_layout_v2
    from .core.storage.v2_target import effective_data_home

    home = effective_data_home(None)
    return storage_layout_v2(home).capabilities / "mcp" / "permissions.json"


def __getattr__(name: str):
    # Back-compat for external readers (`settings_management.repositories.
    # mcps`/`relationships`, `settings_window`) that snapshot/watch this as
    # a plain path attribute — PEP 562 module `__getattr__` so it always
    # resolves the CURRENT V2 target instead of a value bound at import
    # time. Internal call sites in this module use `path()` directly.
    if name == "PANE_TOOLS_POLICY_FILE":
        return path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def known_roles() -> frozenset[str]:
    """`known_roles_base()` plus any A6 user-created custom role names.

    Custom roles register themselves in ``~/.takkub/custom-roles.json``, not
    in `known_roles_base()`'s built-in set — a dynamic union is what lets the
    Role Manager dialog's skill/tool checkboxes (and `takkub mcp/plugins
    allow|deny|reset --role <custom>`) write a policy entry for a role this
    module has never heard of at import time. Lazy import avoids a hard
    dependency on `custom_roles` for the common case where every caller only
    ever touches built-in roles.

    Note: `known_roles_base()` already includes any custom role registered
    in-process via `roles.register_role()` (e.g. right after the "New Role"
    dialog creates one) — this union additionally covers custom roles
    persisted to disk but not yet re-registered in THIS process (e.g. a
    second cockpit tab reading the same `custom-roles.json`).
    """
    try:
        from . import custom_roles

        return known_roles_base() | custom_roles.list_role_names()
    except Exception:
        return known_roles_base()


def _validate_name(name: str) -> bool:
    """Check if name matches [a-z0-9][a-z0-9._-]* without traversal or trailing dot."""
    if ".." in name or name.endswith("."):
        return False
    return bool(re.match(r"^[a-z0-9][a-z0-9._-]*$", name, re.IGNORECASE))


# 2 = written after graft left the built-in defaults (see `load_policy`).
_POLICY_VERSION = 2


def load_policy() -> dict[str, dict[str, list[str]]]:
    """Load role-specific MCP and plugin overrides from the V2 target.

    Returns { role: { "mcps": [...], "plugins": [...] }, ... }

    If the target is missing, corrupt, or empty → return {}. Never raises.
    Safe to call at any time; locks not needed (single JSON reader).
    """
    from .core.storage.legacy_reader import read_json

    data = read_json(path())

    if not isinstance(data, dict):
        _log.warning("load_policy: file root is not dict, treating as empty")
        return {}

    roles = data.get("roles")
    if not isinstance(roles, dict):
        _log.debug("load_policy: 'roles' key missing or not dict")
        return {}

    # A version-1 file lists `graft` for a role only because the first
    # allow/deny on that role copied the built-in default of the day into the
    # override (`_default_role_entry`) — nobody chose it. 2.2.67 took graft
    # out of the defaults (#1077) and such an override kept it on: prod
    # 2026-12-01 still spawned frontend with graft and built every project's
    # graph. A grant made since (`takkub mcp allow --role X graft`) is saved
    # as version 2 and is kept.
    version = data.get("version")
    legacy = not isinstance(version, int) or isinstance(version, bool) or version < _POLICY_VERSION

    # Filter to known roles only; log if unrecognized role in file.
    out: dict[str, dict[str, list[str]]] = {}
    for role, entry in roles.items():
        if not isinstance(role, str) or role not in known_roles():
            if isinstance(role, str):
                _log.debug("load_policy: skipping unknown role %r", role)
            continue
        if not isinstance(entry, dict):
            _log.debug("load_policy: role %r value is not dict, skipping", role)
            continue

        mcps = entry.get("mcps")
        plugins = entry.get("plugins")
        if not isinstance(mcps, list):
            mcps = []
        if not isinstance(plugins, list):
            plugins = []

        # Validate individual names.
        valid_mcps = [n for n in mcps if isinstance(n, str) and _validate_name(n)]
        valid_plugins = [n for n in plugins if isinstance(n, str) and _validate_name(n)]
        if len(valid_mcps) != len(mcps) or len(valid_plugins) != len(plugins):
            _log.debug("load_policy: role %r has invalid name(s), filtering", role)
        if legacy:
            valid_mcps = [n for n in valid_mcps if n != "graft"]

        out[role] = {
            "mcps": valid_mcps,
            "plugins": valid_plugins,
        }

    return out


def _regen_role_variants_best_effort() -> None:
    """Regenerate the on-disk per-role `shared-mcp-<role>.json` variants
    right after a policy write (#364 lever 4).

    `shared_mcp_config_path_for_role()` — what every claude/codex spawn's
    `--mcp-config` actually reads — resolves from these variant FILES, not
    from a live `load_policy()` call. Before this, every `save_policy()`
    caller had to remember to call `shared_dev_tools.regen_role_variants()`
    itself afterward (some do — `cli.py`'s `mcp allow/deny/reset`,
    `settings_window.py`'s Role Manager dialog, `relationships.py`'s
    apply-draft — but a `pane-tools.json` write reaching this function
    through any other or future path silently left the OLD variant on
    disk). A stale variant is not just wrong config — it is real spawned
    RAM: a role whose policy was edited to DROP a browser MCP (playwright/
    chrome-devtools) keeps spawning that MCP's node + Chromium subprocess
    tree (measured ~180-980MB, see #364 lever 4 audit) until *something
    else* happens to trigger a regen.

    Local import: `shared_dev_tools` imports `pane_tools_policy.
    effective_mcps` at module level (browser-profile / graft templating),
    so a module-level import here would be circular — the existing
    `_default_role_entry()` in this same file already uses this pattern.
    Best-effort / never raises: `regen_role_variants()` itself only logs on
    a per-role write failure, and a policy write that already succeeded
    must not be reported as failed over a variant-file regen hiccup.
    """
    try:
        from .shared_dev_tools import regen_role_variants

        regen_role_variants()
    except Exception as e:
        _log.warning("save_policy: could not regen role variants: %s", e)


def save_policy(policy: dict[str, dict[str, list[str]]]) -> bool:
    """Atomically write policy to the V2 target (`path()`).

    policy: { role: { "mcps": [...], "plugins": [...] }, ... }

    Validates all role names and item names before writing. Returns True
    on success, False on validation error or I/O failure. Never raises.
    If policy is empty, deletes the file and returns True (idempotent).
    """
    # Empty policy is ok; delete the target and return success.
    if not policy:
        try:
            path().unlink(missing_ok=True)
        except OSError as e:
            _log.warning("save_policy: could not delete %s: %s", path(), e)
            return False
        # cached_read's ≤3s stat-free fast path never sees the unlink (it
        # skips the stat entirely); without this the regen below and the
        # CLI's verify read the deleted policy. The write branch gets the
        # same invalidate from `write_json_atomic` itself.
        from .cached_read import invalidate

        invalidate(path())
        _regen_role_variants_best_effort()
        return True

    # Validate input.
    for role, entry in policy.items():
        if not isinstance(role, str) or role not in known_roles():
            _log.warning("save_policy: rejecting invalid role %r", role)
            return False
        if not isinstance(entry, dict):
            _log.warning("save_policy: role %r value is not dict", role)
            return False

        for kind in ("mcps", "plugins"):
            items = entry.get(kind)
            if items is None:
                _log.warning("save_policy: role %r missing %r key", role, kind)
                return False
            if not isinstance(items, list):
                _log.warning("save_policy: role %r %r is not list", role, kind)
                return False
            for item in items:
                if not isinstance(item, str) or not _validate_name(item):
                    _log.warning("save_policy: role %r %r has invalid name %r", role, kind, item)
                    return False

    payload = {
        "version": _POLICY_VERSION,
        "roles": policy,
    }
    try:
        from .core.storage.json_io import write_json_atomic

        write_json_atomic(path(), payload)
        _regen_role_variants_best_effort()
        return True
    except OSError as e:
        _log.warning("save_policy: could not write %s: %s", path(), e)
        return False


def effective_mcps(role: str, default: frozenset[str] | None = None) -> frozenset[str] | None:
    """Get effective MCP allowlist for role: file override or default.

    Reads pane-tools.json once per call. If role has an override in the
    policy file, returns a frozenset of MCP names — possibly EMPTY, which
    means "this role gets no MCPs" and must stay distinguishable from
    "no policy". Otherwise returns `default` verbatim, so a None default
    propagates as None = "no policy anywhere" (callers fall back to the
    master passthrough). Collapsing both cases to frozenset() inverted
    the semantics: an empty allowlist read as falsy and the role received
    the FULL master config instead of none.
    """
    policy = load_policy()
    if role in policy:
        mcps = policy[role].get("mcps") or []
        return frozenset(mcps)
    return default


def effective_plugins(role: str, default: frozenset[str] | None = None) -> frozenset[str] | None:
    """Get effective plugin allowlist for role: file override or default.

    Same None-vs-empty contract as `effective_mcps`: an override returns a
    (possibly empty) frozenset; no override returns `default` verbatim,
    including None.
    """
    policy = load_policy()
    if role in policy:
        plugins = policy[role].get("plugins") or []
        return frozenset(plugins)
    return default


def set_role_items(role: str, kind: str, names: list[str]) -> bool:
    """Update MCP or plugin allowlist for a role in the policy file.

    kind: "mcps" or "plugins"
    names: list of item names to allow for this role

    Returns True on success, False on validation/I/O error.
    Never raises.
    """
    if kind not in ("mcps", "plugins"):
        _log.warning("set_role_items: invalid kind %r", kind)
        return False
    if role not in known_roles():
        _log.warning("set_role_items: invalid role %r", role)
        return False
    if not all(isinstance(n, str) and _validate_name(n) for n in names):
        _log.warning("set_role_items: role %r %r has invalid name(s)", role, kind)
        return False

    policy = load_policy()
    if role not in policy:
        # Materialising one kind also makes the other kind explicit in the
        # on-disk schema, so preserve that kind's built-in effective default.
        policy[role] = _default_role_entry(role)
    policy[role][kind] = names
    return save_policy(policy)


def allow_item(role: str, kind: str, name: str) -> bool:
    """Add an MCP or plugin to a role's allowlist (idempotent).

    Returns True on success, False on validation/I/O error.
    """
    if kind not in ("mcps", "plugins") or role not in known_roles():
        return False
    if not _validate_name(name):
        _log.warning("allow_item: invalid name %r", name)
        return False

    policy = load_policy()
    if role not in policy:
        # A policy entry makes both kinds explicit. Seed both from their
        # built-in effective values so allowing one item cannot accidentally
        # erase the untouched kind (or the touched kind's existing defaults).
        policy[role] = _default_role_entry(role)

    items = list(policy[role].get(kind) or [])
    if name not in items:
        items.append(name)
    policy[role][kind] = items
    return save_policy(policy)


def _default_role_entry(role: str) -> dict[str, list[str]]:
    """Materialise the built-in effective policy for both persisted kinds."""
    from .lead_context import _ROLE_PLUGIN_POLICY, _TEAMMATE_PLUGINS
    from .shared_dev_tools import default_role_mcp_policy

    default_mcps = default_role_mcp_policy().get(role)
    default_plugins = _ROLE_PLUGIN_POLICY.get(role, _TEAMMATE_PLUGINS)
    return {
        "mcps": sorted(default_mcps or ()),
        "plugins": sorted(default_plugins),
    }


def deny_item(role: str, kind: str, name: str) -> bool:
    """Remove an MCP or plugin from a role's allowlist (idempotent).

    Returns True on success, False on validation/I/O error.

    A role with no existing `pane-tools.json` override is NOT "already
    denied" just because there is no file entry yet — its effective
    allowlist still comes from the built-in default (`_ROLE_MCP_POLICY` /
    `_ROLE_PLUGIN_POLICY`), which may well grant `name`. The old code
    returned True here without writing anything, so `takkub mcp deny` on a
    role's first-ever override was a silent no-op: `effective_mcps()` kept
    returning the untouched default and every consumer (claude's per-role
    variant file, codex's `mcp_bridge.py` session-scoped injection) kept
    granting the "denied" server (issue #414). Materialise the built-in
    default first — same as `allow_item` already does — so removing `name`
    from it actually shrinks the effective set instead of doing nothing.
    """
    if kind not in ("mcps", "plugins") or role not in known_roles():
        return False
    if not _validate_name(name):
        _log.warning("deny_item: invalid name %r", name)
        return False

    policy = load_policy()
    if role not in policy:
        policy[role] = _default_role_entry(role)

    items = list(policy[role].get(kind) or [])
    if name in items:
        items.remove(name)
    # Always preserve the role's other items
    policy[role][kind] = items
    # Preserve the complete policy when saving
    return save_policy(policy)


def reset_role(role: str) -> bool:
    """Remove all overrides for a role (reverts to built-in defaults).

    Returns True on success, False on I/O error.
    """
    if role not in known_roles():
        _log.warning("reset_role: invalid role %r", role)
        return False

    policy = load_policy()
    if role in policy:
        del policy[role]
    # save_policy handles empty policies gracefully (deletes file)
    return save_policy(policy)
