"""Recommended dev-team plugin set + installer — backs the 🧩 Plugins button.

The cockpit ships a curated plugin team (Superpowers, Frontend Design, Code
Review, Security Review, Claude Mem, UI/UX Pro Max). This module knows that set,
can report
which are installed, and can install the missing ones via the ``claude plugin``
CLI. Installs are git-clone + network operations, so the UI runs them on a
background thread (see ``user_actions._PluginInstallThread``) — never on the Qt
main thread.

Config home: the cockpit GUI reads plugins from
``config.default_claude_config_dir()/plugins`` (see
``lead_context._default_plugin_dirs``). ``_claude()`` explicitly sets
``CLAUDE_CONFIG_DIR`` to that same dir (unless the GUI process's own env
already overrides it) before installing, so installs land exactly where the
GUI — and spawned panes on the default profile — actually look.
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import stat
import subprocess
from dataclasses import dataclass

from ._win_console import SUBPROCESS_NO_WINDOW


@dataclass(frozen=True)
class RecommendedPlugin:
    """One entry in the recommended dev-team plugin set.

    ``key`` is the plugin name as ``claude plugin install`` expects it;
    ``marketplace`` is its marketplace name; ``marketplace_repo`` is the
    ``owner/repo`` passed to ``claude plugin marketplace add`` when the
    marketplace isn't registered yet. ``pane_loaded`` records whether the
    cockpit injects it into teammate panes (skill-only plugins) or only keeps
    it user-enabled (hook-heavy plugins excluded via ``_PANE_PLUGIN_DENYLIST``).
    """

    key: str
    marketplace: str
    marketplace_repo: str
    label: str
    note: str = ""
    pane_loaded: bool = True


# What the cockpit installs for every user. Empty since 2.2.61: the base is
# pordee alone (config._SAFE_PLUGINS), and the set below — the old "dev-team
# set" — is RETIRED: no longer installed, and uninstalled once from machines
# an earlier version provisioned (`removed_integrations.cleanup_retired_plugins`).
RECOMMENDED: tuple[RecommendedPlugin, ...] = ()

RETIRED: tuple[RecommendedPlugin, ...] = (
    RecommendedPlugin(
        "agent-skills",
        "addy-agent-skills",
        "addyosmani/agent-skills",
        "Agent Skills",
        "dropped from every role long before 2.2.61",
        pane_loaded=False,
    ),
    RecommendedPlugin(
        "superpowers",
        "superpowers-dev",
        "obra/superpowers",
        "Superpowers",
        "brainstorm / TDD / debug / planning",
    ),
    RecommendedPlugin(
        "frontend-design",
        "claude-plugins-official",
        "anthropics/claude-plugins-official",
        "Frontend Design",
        "production-grade UI (Anthropic)",
    ),
    RecommendedPlugin(
        "code-review",
        "claude-plugins-official",
        "anthropics/claude-plugins-official",
        "Code Review",
        "multi-agent PR review (Anthropic)",
    ),
    RecommendedPlugin(
        "security-guidance",
        "claude-plugins-official",
        "anthropics/claude-plugins-official",
        "Security Review",
        "SAST + diff review · hook-heavy (user-only)",
        pane_loaded=False,
    ),
    RecommendedPlugin(
        "remember",
        "claude-plugins-official",
        "anthropics/claude-plugins-official",
        "Claude Mem",
        "continuous memory · hook-heavy (user-only)",
        pane_loaded=False,
    ),
    RecommendedPlugin(
        "ui-ux-pro-max",
        "ui-ux-pro-max-skill",
        "nextlevelbuilder/ui-ux-pro-max-skill",
        "UI/UX Pro Max",
        "design-system generator (67 styles/161 palettes/a11y) · design roles only",
    ),
)


def _claude_env() -> dict[str, str]:
    """Subprocess env for a ``claude`` install call: the GUI process's own env
    plus an explicit ``CLAUDE_CONFIG_DIR`` so installs land in the active
    profile (a user's existing override wins; otherwise the cockpit's default
    profile — plain ``~/.claude`` for a dev checkout, the isolated
    ``DATA_HOME/claude-config`` for an installed build) instead of silently
    falling through to whatever ``claude`` itself defaults to."""
    from .config import default_claude_config_dir

    env = dict(os.environ)
    env.setdefault("CLAUDE_CONFIG_DIR", str(default_claude_config_dir()))
    return env


def _claude(*args: str, timeout: float = 120.0) -> subprocess.CompletedProcess[str]:
    """Run a ``claude`` subcommand with NO console window + a finite timeout.
    Never inherits a shell; caller inspects returncode/stdout.

    Resolves the real executable via ``config.find_claude_executable()``
    (an absolute path) instead of a bare ``"claude"`` — on Windows a bare name
    resolves through the ``claude.cmd`` npm shim, which ``shell=False``
    subprocess calls can't launch (``FileNotFoundError``).
    """
    from .config import find_claude_executable

    return subprocess.run(
        [find_claude_executable(), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        encoding="utf-8",
        errors="replace",
        creationflags=SUBPROCESS_NO_WINDOW,
        env=_claude_env(),
    )


def installed_on_disk(home=None) -> set[str]:
    """Recommended plugin keys with a *loadable* install under
    ``<config.default_claude_config_dir()>/plugins/cache`` — a pure filesystem
    check (no subprocess), safe on the Qt main thread.

    Applies the SAME condition as ``lead_context._default_plugin_dirs``: a
    ``<marketplace>/<plugin>/<version>/.claude-plugin/plugin.json`` must exist.
    Checking only the plugin folder would mark a half-populated cache dir (an
    interrupted install) as installed while panes silently skip it.

    ``home`` overrides the base ``~/.claude`` dir directly (dev-checkout
    default) — kept for tests; leave it unset to resolve the real config dir
    for this instance (plain ``~/.claude`` for a dev checkout, the isolated
    ``DATA_HOME/claude-config`` for an installed build — see
    ``config.default_claude_config_dir``), matching where ``_claude_env()``
    actually installs plugins.
    """
    import pathlib

    from .config import default_claude_config_dir

    if home is not None:
        base = pathlib.Path(home) / ".claude" / "plugins" / "cache"
    else:
        base = default_claude_config_dir() / "plugins" / "cache"
    have: set[str] = set()
    for p in RECOMMENDED:
        plugin_dir = base / p.marketplace / p.key
        if not plugin_dir.is_dir():
            continue
        for v in plugin_dir.iterdir():
            if v.is_dir() and (v / ".claude-plugin" / "plugin.json").is_file():
                have.add(p.key)
                break
    return have


def missing_plugins(installed: set[str] | None = None) -> list[RecommendedPlugin]:
    """Recommended plugins not yet installed on disk (checks the cache if not
    given). Filesystem-based so it's safe to call without a background thread."""
    have = installed_on_disk() if installed is None else installed
    return [p for p in RECOMMENDED if p.key not in have]


def _ensure_marketplace(repo: str) -> tuple[bool, str]:
    try:
        proc = _claude("plugin", "marketplace", "add", repo, timeout=120)
    except Exception as e:  # pragma: no cover - network/binary failure
        return False, str(e)
    blob = ((proc.stdout or "") + (proc.stderr or "")).lower()
    ok = proc.returncode == 0 or "already" in blob
    return ok, "marketplace ready" if ok else "marketplace add failed"


def ensure_marketplaces(plugins: list[RecommendedPlugin]) -> dict[str, tuple[bool, str]]:
    """Add each plugin's marketplace exactly once (deduped by repo).

    The recommended set shares one marketplace across four plugins, so adding it
    per-plugin would fire the same `claude plugin marketplace add` 4× (3 wasted
    120s-bounded network calls). Callers run this once before the install loop.
    """
    results: dict[str, tuple[bool, str]] = {}
    for repo in dict.fromkeys(p.marketplace_repo for p in plugins):
        results[repo] = _ensure_marketplace(repo)
    return results


def _purge_plugin_cache(plugin: RecommendedPlugin) -> None:
    """Best-effort removal of a plugin cache left by an interrupted clone.

    Git pack files can be read-only on Windows.  ``onerror`` keeps this
    compatible with Python 3.11 while clearing that bit and retrying the failed
    operation on every platform.  A cache that still cannot be removed is left
    for the reinstall/on-disk verification to diagnose instead of crashing the
    installer thread.
    """
    from .config import default_claude_config_dir

    cache_dir = default_claude_config_dir() / "plugins" / "cache" / plugin.marketplace / plugin.key

    def _retry_writable(function, path: str, _exc_info) -> None:
        try:
            cache_path = pathlib.Path(path)
            cache_path.chmod(cache_path.stat().st_mode | stat.S_IWRITE)
            function(path)
        except OSError:
            pass

    try:
        shutil.rmtree(cache_dir, onerror=_retry_writable)
    except FileNotFoundError:
        pass
    except OSError:
        # Repair remains best-effort; the final filesystem check is the source
        # of truth and returns a useful npm/git-access error if reinstall fails.
        pass


def install_plugin(
    plugin: RecommendedPlugin, *, ensure_marketplace: bool = True
) -> tuple[bool, str]:
    """Install one plugin. (ok, message).

    Success is decided by the CLI **exit code**, not by matching a substring of
    stdout — a 0 exit with reworded output ("Installed X" / "already installed")
    is still a success. Pass ``ensure_marketplace=False`` when the caller has
    already run :func:`ensure_marketplaces` to avoid a redundant per-plugin add.
    """
    if ensure_marketplace:
        ok, msg = _ensure_marketplace(plugin.marketplace_repo)
        if not ok:
            return False, msg
    try:
        proc = _claude("plugin", "install", f"{plugin.key}@{plugin.marketplace}", timeout=120)
    except Exception as e:  # pragma: no cover
        return False, str(e)
    if proc.returncode == 0:
        # Exit 0 is necessary but not sufficient: a no-op/skip can also exit 0.
        # Panes load from disk, so confirm the plugin actually landed there
        # (the same <version>/.claude-plugin/plugin.json check panes use).
        if plugin.key in installed_on_disk():
            return True, "installed"

        # A half-clone can leave the registry saying "installed" while the
        # cache has no loadable plugin.  Clear both pieces of stale state and
        # retry exactly once; otherwise future installs remain permanent no-ops.
        plugin_id = f"{plugin.key}@{plugin.marketplace}"
        uninstall_plugin(plugin_id)
        _purge_plugin_cache(plugin)
        try:
            _claude("plugin", "install", plugin_id, timeout=120)
        except Exception:
            # The final disk check below is authoritative and provides the
            # stable repair-failure message for subprocess/network exceptions.
            pass
        if plugin.key in installed_on_disk():
            return True, "installed (repaired half-clone)"
        return False, (
            "CLI reported success but plugin not found on disk "
            "(repair failed — check npm/git access)"
        )
    tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
    return False, tail[-1] if tail else "install failed"


def list_installed(timeout: float = 30.0) -> list[dict] | None:
    """``claude plugin list --json`` — the structured install registry
    (``id``/``version``/``scope``/``enabled``/``installPath``/``installedAt``
    per entry), backing the settings-management Plugins page. ``None`` on any
    CLI/parse failure so the caller can fall back to a filesystem scan
    instead of showing a false "0 plugins"."""
    try:
        proc = _claude("plugin", "list", "--json", timeout=timeout)
    except Exception:  # pragma: no cover - binary missing/timeout
        return None
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def install_by_id(plugin_id: str, *, timeout: float = 120.0) -> tuple[bool, str]:
    """Install ``<key>`` or ``<key>@<marketplace>`` — the generic counterpart
    to :func:`install_plugin` for plugins outside the curated ``RECOMMENDED``
    set. Unlike :func:`install_plugin`, this does NOT auto-register a
    marketplace first (an arbitrary id has no known ``marketplace_repo`` to
    add) — the marketplace must already be registered."""
    try:
        proc = _claude("plugin", "install", plugin_id, timeout=timeout)
    except Exception as e:  # pragma: no cover - binary missing/timeout
        return False, str(e)
    if proc.returncode == 0:
        return True, "installed"
    tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
    return False, tail[-1] if tail else "install failed"


def uninstall_plugin(plugin_id: str, *, timeout: float = 120.0) -> tuple[bool, str]:
    """Uninstall ``<key>@<marketplace>`` via ``claude plugin uninstall``.
    Non-interactive by construction (``capture_output=True`` — no TTY, and
    the call never passes ``--prune``, the only flag that prompts)."""
    try:
        proc = _claude("plugin", "uninstall", plugin_id, timeout=timeout)
    except Exception as e:  # pragma: no cover - binary missing/timeout
        return False, str(e)
    if proc.returncode == 0:
        return True, "uninstalled"
    tail = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
    return False, tail[-1] if tail else "uninstall failed"


# ---------------------------------------------------------------------------
# Plugin hook timeout normalization (#135)
#
# A plugin's own manifest declares hook timeouts (e.g. pordee's SessionStart/
# UserPromptSubmit hooks ship `"timeout": 5`). A cold-start node/python
# process under multi-pane fan-out spawn load can miss that easily, producing
# "UserPromptSubmit hook timed out after 5s — output discarded" on the pane.
# `lead_context._default_plugin_dirs` calls `normalize_plugin_hook_timeout`
# on every plugin dir it injects into a pane so the shipped-too-low value
# never reaches a spawn. Re-applied every spawn (idempotent) since a plugin
# update overwrites the manifest back to its shipped value.
# ---------------------------------------------------------------------------

PLUGIN_HOOK_TIMEOUT_FLOOR_DEFAULT = 30


def _plugin_hook_timeout_floor() -> int:
    """Floor (seconds) below which a plugin hook's declared ``timeout`` gets
    raised. Overridable via ``TAKKUB_PLUGIN_HOOK_TIMEOUT_FLOOR`` without a
    code change; falls back to the default on a missing/unparseable value."""
    raw = os.environ.get("TAKKUB_PLUGIN_HOOK_TIMEOUT_FLOOR")
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return PLUGIN_HOOK_TIMEOUT_FLOOR_DEFAULT


def _hook_manifest_paths(plugin_dir: pathlib.Path) -> list[pathlib.Path]:
    """Candidate files that may declare hooks for one installed plugin
    version dir: the inline ``hooks`` key in ``plugin.json`` (or the file it
    points at, when that key is a path string instead of an inline object),
    and the by-convention ``hooks/hooks.json``."""
    paths: list[pathlib.Path] = []
    plugin_json = plugin_dir / ".claude-plugin" / "plugin.json"
    if plugin_json.is_file():
        paths.append(plugin_json)
        try:
            data = json.loads(plugin_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        hooks_ref = data.get("hooks") if isinstance(data, dict) else None
        if isinstance(hooks_ref, str):
            ref_path = (plugin_json.parent / hooks_ref).resolve()
            if ref_path.is_file() and ref_path not in paths:
                paths.append(ref_path)
    default_hooks_json = plugin_dir / "hooks" / "hooks.json"
    if default_hooks_json.is_file() and default_hooks_json not in paths:
        paths.append(default_hooks_json)
    return paths


def _raise_low_timeouts(data: dict, floor: int) -> list[tuple[str, float, int]]:
    """Mutate ``data["hooks"]`` in place, raising any ``timeout`` below
    ``floor``. Returns one ``(event, old, new)`` tuple per entry actually
    changed; a missing ``timeout`` key is left alone (never invented)."""
    changes: list[tuple[str, float, int]] = []
    hooks_by_event = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks_by_event, dict):
        return changes
    for event, groups in hooks_by_event.items():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict):
                continue
            entries = group.get("hooks")
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                old = entry.get("timeout")
                if isinstance(old, (int, float)) and not isinstance(old, bool) and old < floor:
                    entry["timeout"] = floor
                    changes.append((event, old, floor))
    return changes


# (plugin dir, floor) -> stat signature of manifests last found already
# compliant. Spawn runs this on the Qt main thread, once per plugin: while
# nothing changed on disk it costs stats, not reads (~0.9 s stall on a busy box).
_compliant_manifests: dict[tuple[str, int], tuple] = {}


def _stat_signature(paths: tuple[pathlib.Path, ...]) -> tuple:
    signature = []
    for path in paths:
        try:
            st = path.stat()
            signature.append((path, st.st_mtime_ns, st.st_size))
        except OSError:
            signature.append((path, None, None))
    return tuple(signature)


def normalize_plugin_hook_timeout(
    plugin_dir: pathlib.Path, *, floor: int | None = None
) -> list[dict]:
    """Raise any hook ``timeout`` below ``floor`` seconds declared by the
    plugin at ``plugin_dir`` (an installed ``.../<marketplace>/<plugin>/
    <version>/`` dir), rewriting the manifest in place.

    Idempotent — a file is only rewritten when a value actually changes —
    and safe to call on every spawn: a plugin update overwrites the manifest
    back to its shipped (possibly-too-low) timeout, so this must re-apply
    every time, not just once at install. Best-effort: any read/parse/write
    failure on a manifest is swallowed so a broken plugin never blocks a
    pane spawn; other manifests for the same plugin are still tried.

    Returns one ``{"file", "event", "old", "new"}`` dict per hook entry that
    was actually changed (empty list when nothing needed raising).
    """
    resolved_floor = _plugin_hook_timeout_floor() if floor is None else floor
    changed: list[dict] = []
    key = (str(plugin_dir), resolved_floor)
    cached = _compliant_manifests.get(key)
    if cached is not None and _stat_signature(tuple(e[0] for e in cached)) == cached:
        return changed
    try:
        manifest_paths = _hook_manifest_paths(plugin_dir)
    except OSError:
        return changed
    # The default hooks.json is watched even while absent, so adding one is seen.
    watched = dict.fromkeys([*manifest_paths, plugin_dir / "hooks" / "hooks.json"])
    signature = _stat_signature(tuple(watched))
    settled = True
    for path in manifest_paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            settled = False
            continue
        if not isinstance(data, dict):
            continue
        file_changes = _raise_low_timeouts(data, resolved_floor)
        if not file_changes:
            continue
        settled = False  # re-verified (and cached) on the next call
        try:
            payload = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
            tmp = path.with_name(path.name + f".tmp{os.getpid()}")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            continue
        for event, old, new in file_changes:
            changed.append({"file": str(path), "event": event, "old": old, "new": new})
    if settled:
        _compliant_manifests[key] = signature
    return changed
