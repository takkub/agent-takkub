"""SpawnEngineMixin — pane registry, spawn arbiter, session lifecycle.

Mixed into ``Orchestrator`` — never imported by main_window, app, or cli.
See ``docs/architecture/godfile-map.md`` 'spawn_engine' cluster.

STATE contract: all 7 spawn-engine dicts live in ``Orchestrator._registry``
(a ``PaneRegistry`` dataclass).  Backward-compat properties on this mixin
expose them as ``self._pane_state``, ``self._recent_exits``, etc. so every
access site works unchanged.  This mixin never creates ``_registry``; it is
created by ``Orchestrator.__init__``.
"""

from __future__ import annotations

import collections
import hashlib
import logging
import os
import pathlib
import re
import secrets
import sys
import threading
import time
import uuid as _uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from PyQt6.QtCore import QTimer

from . import memory_prompt
from ._pty_backend import SpawnTargetCorrupt
from .agent_browser import apply_env as apply_agent_browser_env
from .agent_pane import AgentPane
from .browser_chrome import (
    NativeChromeManager,
    apply_chrome_bin,
    should_manage_native_chrome,
)
from .claude_auth_config import apply_claude_auth_overrides
from .config import (
    CLI_BIN_DIR,
    DATA_HOME,
    REPO_ROOT,
    agent_role_dir,
    default_cwd_for_role,
    lead_cwd,
    role_needs_stale_file_guard,
    validate_name,
)
from .headless_pane import HeadlessPane
from .lead_context import (
    BIG_FILE_GUARD,
    STALE_FILE_GUARD,
    _allowed_project_roots,
    _default_plugin_dirs,
    _render_lead_context,
    build_lead_agents_text,
    render_lead_agents_md_with_reason,
)
from .orchestrator_text import (
    _cwd_within_project,
    _describe_valid_project_cwds,
    _exit_key,
    _lead_model_override,
    _log_event,
    _resolve_pane_pretrust_root,
    _resolve_project_memory,
    _teammate_tier,
    exit_error_line,
    pane_output_tail,
)
from .pane_env import (
    apply_default_model,
    inject_claude_project_dir_name_env,
    inject_curated_claude_config_dir,
    inject_provider_home_env,
    inject_provider_no_autoupdate_env,
    inject_user_profile_env,
    share_takkub_env_with_wsl,
)
from .pipeline_executor import _split_shard
from .pty_session import PtySession
from .roles import LEAD

if TYPE_CHECKING:
    from .provider_spec import ProviderSpec

_log = logging.getLogger(__name__)


def _linked_worktree_common_dir(cwd: str | None) -> str | None:
    """(#947) The main repo's `.git` dir when *cwd* is a linked git worktree
    (its `.git` is a file `gitdir: <main>/.git/worktrees/<name>`), else None.
    Pure file reads — spawn must not shell out to git."""
    if not cwd:
        return None
    try:
        dot_git = pathlib.Path(cwd) / ".git"
        if not dot_git.is_file():
            return None
        text = dot_git.read_text(encoding="utf-8", errors="replace").strip()
        if not text.startswith("gitdir:"):
            return None
        gitdir = pathlib.Path(text[len("gitdir:") :].strip())
        if not gitdir.is_absolute():
            gitdir = (pathlib.Path(cwd) / gitdir).resolve()
        common_file = gitdir / "commondir"
        if common_file.is_file():
            common = pathlib.Path(common_file.read_text(encoding="utf-8").strip())
            if not common.is_absolute():
                common = (gitdir / common).resolve()
        else:
            common = gitdir.parent.parent
        return str(common) if common.is_dir() else None
    except (OSError, ValueError):
        return None


# ── test-mockability shim ────────────────────────────────────────
# Tests written before the spawn_engine extraction patch symbols at
# agent_takkub.orchestrator.* (e.g. `patch("agent_takkub.orchestrator.PtySession")`).
# This helper looks up these names from orchestrator's module-dict at CALL TIME
# so those patches still take effect inside spawn_engine methods.
# No static `import orchestrator` → no circular import; import-linter safe.
_SENTINEL = object()


def _from_orch(name: str):
    """Return `name` from orchestrator's live module dict (respects mock.patch),
    falling back to spawn_engine's own module-level binding."""
    import sys

    _orch = sys.modules.get("agent_takkub.orchestrator")
    if _orch is not None:
        val = getattr(_orch, name, _SENTINEL)
        if val is not _SENTINEL:
            return val
    return globals()[name]


# Native pty-constructor duration past which spawn_native_ms stops being
# routine noise and becomes worth a LOUD, separately-greppable log line
# (#139 — a 3,412,178 ms / 56.9-minute spawn sat buried in events.log next to
# every normal sub-second entry until someone went looking for it by hand).
# The call just creates a process handle; anything over a few seconds already
# signals contention (AV scan, disk I/O stall, a wedge in the making).
SPAWN_NATIVE_SLOW_MS = int(os.environ.get("TAKKUB_SPAWN_NATIVE_SLOW_MS", "5000"))

# Escape hatch for the spawn FIFO queue (#139/#140): if the head of
# ``_spawn_queue`` has been waiting longer than this, whatever set
# ``_spawn_in_progress = True`` is wedged well past the native-spawn timeout
# (``pty_session.PTY_SPAWN_TIMEOUT_SEC``) that should have released it on its
# own — force the arbiter open and warn Lead rather than let the queue (and
# every assign behind it) stay stuck indefinitely.
SPAWN_QUEUE_STUCK_SEC = int(os.environ.get("TAKKUB_SPAWN_QUEUE_STUCK_SEC", "120"))


def _spawn_pending_for(orch, project_ns: str, role_name: str) -> bool:
    """True while spawn() has accepted a request for (project, role) without
    attaching a session yet — parked in the spawn gate's deferred set or the
    FIFO arbiter's queue. Every such early return reports ok=True, so a
    caller that must act only once the session exists asks this instead of
    trusting ok. Module-level (not a mixin method) so the stuck-recover path
    can ask it of the minimal orchestrator stubs its tests drive it with."""
    key = f"{project_ns}::{role_name}"
    deferred = getattr(orch, "_spawn_deferred", None)
    if deferred and key in deferred:
        return True
    queue = getattr(orch, "_spawn_queue", None)
    if not queue:
        return False
    resolve = getattr(orch, "_resolve_project", None)
    for item in queue:
        if item[0] != role_name:
            continue
        item_ns = resolve(item[2]) if resolve is not None else item[2]
        if item_ns == project_ns:
            return True
    return False


def _log_spawn_native_ms(_log_event, *, role: str, project: str, ms: int) -> None:
    """Emit the routine ``spawn_native_ms`` timing plus a separate, louder
    event when it ran unusually slow (#139) — the routine event is high-volume
    (one per spawn) and gets lost in events.log even at pathological durations."""
    _log_event("spawn_native_ms", role=role, project=project, ms=ms)
    if ms >= SPAWN_NATIVE_SLOW_MS:
        _log_event(
            "spawn_native_slow",
            role=role,
            project=project,
            ms=ms,
            threshold_ms=SPAWN_NATIVE_SLOW_MS,
        )


def _append_provider_effort(
    argv: list[str],
    spec: ProviderSpec,
    effort: str,
) -> None:
    """Append one provider's session-scoped reasoning-effort override.

    ``effort_flag=None`` is the explicit unsupported-provider contract. Most
    providers receive ``<flag> <effort>``; config-backed providers such as
    Codex receive ``<flag> <config-key>=<effort>``.
    """
    if not effort or not spec.effort_flag:
        return
    value = f"{spec.effort_config_key}={effort}" if spec.effort_config_key is not None else effort
    argv.extend([spec.effort_flag, value])


def _resolve_teammate_effort(
    base_role: str,
    spec: ProviderSpec,
    model: str,
    override: str = "",
    project: str | None = None,
) -> str:
    """Resolve the effort value a teammate pane should spawn with for
    *base_role* on *spec*, spawning *model* (empty string when no explicit
    model override applies — see the two call sites).

    Precedence (highest wins):
      0. *override* — the per-assign ``takkub assign --effort`` value
         (issue #323), threaded in via ``PaneState.effort_override``. The
         narrowest, most explicit choice, same as ``model_override``'s
         precedence over the role/env/tier layers below it.
      1. the role's own Settings -> Providers & Roles effort override
         (:func:`role_models.effort_for`, already resolved against the
         provider ACTUALLY spawning so a re-pointed/substituted role never
         inherits an effort meant for a different CLI — same contract as
         `role_models.model_for`)
      2. the ``TAKKUB_TEAMMATE_EFFORT`` env escape hatch (pre-existing,
         process-wide) — its mere *presence* in the environment wins over
         the tier default, even set to ``""`` to force no ``--effort``
      3. the role's tier default (:func:`_teammate_tier`)

    Whichever wins is then gated by
    :func:`provider_spec.effort_levels_for`: a provider with no
    ``effort_flag`` at all, or a *model* in that provider's
    ``_MODELS_WITHOUT_EFFORT`` (e.g. claude-haiku-4-5), always resolves to
    ``""`` regardless of which tier picked a value — callers never need to
    re-check provider/model support themselves. (`cli_server`/`orchestrator`
    already reject a per-assign ``--effort`` the effective provider's CLI
    doesn't accept before spawn ever reaches this resolver, via
    `provider_config.assign_effort_override_error` — this gate is the
    second, unconditional line of defense.)
    """
    from .provider_spec import effort_levels_for
    from .role_models import effort_for as role_effort_for

    if not effort_levels_for(spec.name, model):
        return ""
    if override:
        return override
    role_effort = role_effort_for(base_role, spec.name, project)
    if role_effort:
        return role_effort
    if "TAKKUB_TEAMMATE_EFFORT" in os.environ:
        return os.environ["TAKKUB_TEAMMATE_EFFORT"].strip()
    return _teammate_tier(base_role)[1]


def _pane_cli_bin_dir() -> str:
    """The directory prepended to every pane's PATH (and exported as
    ``TAKKUB_CLI_BIN_DIR``) so `takkub` dials back into THIS cockpit.

    #696: for an installed build this is no longer the venv's own
    ``Scripts/``/``bin/`` (that put the cockpit's ``python`` first on every
    pane's PATH — the #341 clobber landed there — and launched a broken
    interpreter through the bare console script with no diagnostic). It is
    ``<DATA_HOME>/bin``, holding only the `cli_shim` launcher pair that
    checks the interpreter file before spawning it. A dev checkout keeps
    ``REPO_ROOT/bin``. Falls back to the venv script dir (the pre-#696
    behaviour) only when the shim dir cannot be written, with a breadcrumb."""
    from . import cli_shim

    bin_dir = cli_shim.pane_bin_dir(DATA_HOME, REPO_ROOT)
    if DATA_HOME == REPO_ROOT:
        return str(bin_dir)
    from .venv_integrity import resolve_cockpit_python

    py = resolve_cockpit_python()
    try:
        cli_shim.ensure_cli_shims(bin_dir, py)
    except OSError as exc:
        from .orchestrator_text import _log_event

        _log_event("cli_shim_write_failed", bin_dir=str(bin_dir), error=str(exc))
        return str(CLI_BIN_DIR)
    return str(bin_dir)


def _log_pane_exit_diagnostic(
    engine, role_name: str, project: str, exit_code: int | None, provider: str, session
) -> str:
    """`pane_exit_diagnostic` event for an unexpected exit (#1083: the cause of
    an exit 1 right after a queued handoff could not be reconstructed). Returns
    the CLI's own error line, "" when there is none. Never raises."""
    try:
        key = _exit_key(project, role_name)
        ps = getattr(engine, "_pane_state", {}).get(key)
        tail = pane_output_tail(session)
        error_line = exit_error_line(tail)
        done_ts = getattr(engine, "_last_done_ts", {}).get(key)
        assign_ts = getattr(ps, "assign_ts", None)
        now = time.time()
        _from_orch("_log_event")(
            "pane_exit_diagnostic",
            role=role_name,
            project=project,
            provider=provider,
            exit_code=exit_code,
            task_id=str(getattr(ps, "task_id", None) or "")[:8],
            backlog_id=str(getattr(ps, "backlog_id", None) or "")[:8],
            task_delivered=bool(getattr(ps, "task_delivered", False)),
            resumed=bool(getattr(ps, "last_spawn_resumed", False)),
            since_assign_s=int(now - assign_ts) if assign_ts else None,
            since_done_s=int(now - done_ts) if done_ts else None,
            error_line=error_line,
            tail=tail,
        )
        return error_line
    except Exception:
        _log.exception("pane exit diagnostic failed")
        return ""


# #1083: how long after taking a task off the queue an exit still counts as the
# handoff failing, and how many screen dumps of such exits are kept.
QUEUED_HANDOFF_EXIT_WINDOW_S = 60
_PANE_CRASH_DUMP_KEEP = 30


def _log_queued_handoff_exit(
    engine, role_name: str, project: str, exit_code: int | None, provider: str, session
) -> None:
    """Evidence for a pane (any provider) that died non-zero, without a done,
    just after taking a queued task: `queued_handoff_exit` event plus a screen
    dump in runtime/pane_crash_dumps/. Never raises."""
    try:
        key = _exit_key(project, role_name)
        ps = getattr(engine, "_pane_state", {}).get(key)
        queued_ts = getattr(ps, "queued_assign_ts", None)
        now = time.time()
        if not exit_code or not queued_ts or now - queued_ts > QUEUED_HANDOFF_EXIT_WINDOW_S:
            return
        if getattr(engine, "_last_done_ts", {}).get(key, 0) >= queued_ts:
            return
        pane = getattr(engine, "_panes_by_project", {}).get(project, {}).get(role_name)
        spawn_ts = getattr(getattr(pane, "model", None), "spawn_ts", 0)
        facts = {
            "role": role_name,
            "project": project,
            "provider": provider,
            "exit_code": exit_code,
            "time_to_exit_s": round(now - spawn_ts, 1) if spawn_ts else None,
            "since_queued_s": round(now - queued_ts, 1),
            "session_generation": getattr(session, "session_generation", None),
            "killed_by_us": getattr(session, "exit_was_requested", False) is True,
            "resumed": bool(getattr(ps, "last_spawn_resumed", False)),
            "task_id": str(getattr(ps, "task_id", None) or "")[:8],
        }
        dump = ""
        try:
            from .secret_redact import redact_screen

            screen = "\n".join(str(ln).rstrip() for ln in session.display_lines()).rstrip()
            # The env/.env values this pane held (#853) never reach disk.
            pairs = getattr(session, "__dict__", {}).get("_transcript_redaction_pairs", [])
            screen = redact_screen(screen, pairs)
            _from_orch("ensure_runtime")()
            dump_dir = _from_orch("RUNTIME_DIR") / "pane_crash_dumps"
            dump_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%dT%H%M%S%f")
            safe_project = project.replace("/", "_").replace("\\", "_")
            path = dump_dir / f"{stamp}-{safe_project}-{role_name}.log"
            head = "\n".join(f"{k}: {v}" for k, v in facts.items())
            path.write_text(f"{head}\n\n## last screen\n{screen}\n", encoding="utf-8")
            dump = str(path)
            for old in sorted(dump_dir.glob("*.log"))[:-_PANE_CRASH_DUMP_KEEP]:
                old.unlink(missing_ok=True)
        except Exception:
            _log.exception("pane crash dump failed")
        _from_orch("_log_event")("queued_handoff_exit", **facts, dump=dump)
    except Exception:
        _log.exception("queued handoff exit evidence failed")


def _account_for_spawn(project_ns: str, provider: str) -> str | None:
    """Another logged-in account while the project's own is still spent
    (`limit_autoresume.account_for_spawn`); never blocks a spawn."""
    try:
        from .limit_autoresume import account_for_spawn

        return account_for_spawn(project_ns, provider)
    except Exception:
        return None


def _apply_v2_account_env_override(
    env: dict, provider_id: str, project_ns: str, role_name: str
) -> None:
    """epic #309 Phase 3b: when `TAKKUB_V2_ROUTER` is on, resolve which
    `ProviderAccount` should back this spawn (`core.accounts.resolve_account_for`
    — a real V2 pool if one is registered, else the same legacy profile
    `inject_user_profile_env`/`inject_provider_home_env` already used) and
    let it override `CLAUDE_CONFIG_DIR`/`CODEX_HOME` in *env*.

    Flag off: this function isn't called at all (both call sites gate on
    `v2_router_enabled()` first) — zero behavior change, same as
    `core.routing.facade`'s pattern. Flag on with no V2 pool configured:
    resolves to the SAME account the legacy injectors already picked, so
    `env` ends up unchanged in practice until a pool actually exists.
    Fail-open: any exception leaves *env* exactly as the legacy injectors
    left it — this must never block a spawn.
    """
    try:
        from .core.accounts import resolve_account_for
        from .core.providers import account_env_overrides

        account = resolve_account_for(provider_id, project_ns, role_name)
        env.update(account_env_overrides(provider_id, account))
    except Exception:
        _log.exception(
            "core.accounts env override failed for provider=%r role=%r (fail-open)",
            provider_id,
            role_name,
        )


_CURRENT_TASK_BEGIN = "\n\n<!-- takkub-current-spawn-task:start -->"
_CURRENT_TASK_END = "<!-- takkub-current-spawn-task:end -->"
_CURRENT_TASK_TRIGGER = "Start the current task from the one-shot system-prompt block now."


def _prepare_spawn_system_prompt(
    role_md_file: str | None,
    task: str | None,
    *,
    output_file: str | None = None,
) -> str | None:
    """Regenerate one spawn's appended system-prompt file.

    The role/Lead context file is rebuilt by the caller on every spawn.  This
    helper still strips its own prior block defensively before optionally
    appending *task*, so a retry/resume can never inherit an old task if a
    context renderer stops rewriting the file in the future.

    ``output_file`` receives a pane-scoped copy so concurrent shards sharing
    one role staging directory cannot overwrite each other's task. Rewriting
    that deterministic copy on every spawn also removes the prior task before
    a respawn/resume. The returned path is safe to pass to
    ``--append-system-prompt-file``.
    ``None`` means the file could not be prepared and the caller must use the
    existing pointer delivery.
    """
    if not role_md_file:
        return None
    path = pathlib.Path(role_md_file)
    try:
        existing = path.read_text(encoding="utf-8")
        base = existing.split(_CURRENT_TASK_BEGIN, 1)[0].rstrip()
        if task is None:
            rendered = base + ("\n" if base else "")
        else:
            rendered = (
                base
                + _CURRENT_TASK_BEGIN
                + "\n\n"
                + "## Current task for this spawn (one-shot)\n\n"
                + "The block below is the current task for this newly spawned pane. "
                + "Execute it now. It is not a standing instruction and must not be "
                + "reused on a later respawn/resume unless that spawn explicitly "
                + "contains a new block.\n\n"
                + "------ task ------\n"
                + task
                + "\n\n"
                + _CURRENT_TASK_END
                + "\n"
            )
        target = pathlib.Path(output_file) if output_file else path
        if target != path or rendered != existing:
            target.write_text(rendered, encoding="utf-8")
        return str(target)
    except OSError:
        _log.exception("could not prepare one-shot spawn task in %s", role_md_file)
        return None


# One short contract in the pane's native context. Task text and the handoff
# threshold stay untouched; both Claude and AGENTS.md providers get the same text.
_TASK_EXECUTION_CONTEXT = """
\n## Task execution and report contract
Confirm the requested outcome and inspect prior failure evidence before changing code.
State the assumptions you are acting on; when the task has two readings that
lead to different changes, ask Lead before picking one.
Write the least code that meets the task: no features, options or abstractions
nobody asked for. Change only what the task needs — every changed line must
trace to it; leave nearby code, style and comments alone and report unrelated
problems under REMAINING without fixing them.
Do not repeat an edit or test with no new hypothesis. After two attempts with
the same symptom, send Lead the observed facts and the next diagnostic check.
Verify the outcome where possible. Report: STATUS; CHANGED paths; EVIDENCE from
a real run; REMOVED paths (or None); REMAINING work. Use these field names in
the takkub done note. Check takkub messages before done and incorporate Lead's
follow-ups. Never claim an unrun check passed.
`takkub done --cancelled "<reason>"` is only for: Lead/user told you to stop,
or you proved the task needs no work. Tried and it does not pass? That is
`--fail`, never --cancelled — a self-cancel is flagged to Lead as one.
"""


# Filename shape written above via `output_file=str(role_md_path.with_name(
# f"{stem}.spawn-{pane_scope}{suffix}"))`: `CLAUDE.spawn-<16 hex chars>.md`.
# `pane_scope` is `sha256(f"{project_ns}\0{role_name}")[:16]` (see spawn()) —
# deterministic per (project, role_name), so the SAME live pane overwrites its
# own snapshot on every respawn. Only snapshots belonging to a pane that has
# since closed, been reshaped (shard count changed), or whose project was
# retired ever go stale (token-reduction task, 2026-08).
_SPAWN_SNAPSHOT_RE = re.compile(r"^CLAUDE\.spawn-([0-9a-f]{16})\.md$")

# How many stale (no-longer-active) snapshots to keep per role dir as a short
# buffer for a pane that just closed and might still resume soon.
_SPAWN_SNAPSHOT_KEEP_STALE = 3


def _active_spawn_scope_hashes(panes_by_project: dict) -> set[str]:
    """The pane-scope hashes of every currently-registered pane, across all
    projects — the set `_prune_stale_spawn_snapshots` must never delete."""
    hashes: set[str] = set()
    for project_ns, roles in panes_by_project.items():
        for role_name in roles:
            hashes.add(hashlib.sha256(f"{project_ns}\0{role_name}".encode()).hexdigest()[:16])
    return hashes


def _prune_stale_spawn_snapshots(
    role_dir: pathlib.Path,
    active_hashes: set[str],
    *,
    keep_stale: int = _SPAWN_SNAPSHOT_KEEP_STALE,
) -> None:
    """Delete `CLAUDE.spawn-<hash>.md` snapshots that no longer belong to a
    live pane, keeping the `keep_stale` most-recently-modified stale ones as a
    buffer. Never touches a file whose hash is in *active_hashes*. Best-effort
    — any filesystem error (locked file, race with another process) is
    swallowed so a bad file can never block a spawn.
    """
    try:
        stale: list[tuple[float, pathlib.Path]] = []
        for f in role_dir.glob("CLAUDE.spawn-*.md"):
            m = _SPAWN_SNAPSHOT_RE.match(f.name)
            if not m or m.group(1) in active_hashes:
                continue
            try:
                stale.append((f.stat().st_mtime, f))
            except OSError:
                continue
        stale.sort(key=lambda t: t[0], reverse=True)
        for _mtime, f in stale[keep_stale:]:
            try:
                f.unlink()
            except OSError:
                pass
    except OSError:
        pass


# ── spawn constants ──────────────────────────────────────────────

# Respawn/re-assign within this window → claude --resume <uuid>. (#683)
# Close-on-done is now the default, so this window is what preserves the
# boot-cost saving that 2.1.17's keep-alive used to buy: a follow-up assign
# for the role rejoins the same conversation instead of cold-booting. The
# default matches the API prompt-cache TTL (5 min) — raising it past the
# cache TTL means a resume pays full input cost for the whole transcript,
# which for a long conversation is MORE than a fresh boot.
RESUME_WINDOW_SEC = max(0.0, float(os.environ.get("TAKKUB_RESUME_WINDOW_S", "300")))


def _normalize_cwd_for_compare(cwd: str) -> str:
    """Normalize a cwd string for the 5-min auto-resume equality check (L5).

    Windows case-insensitivity + multiple string spellings of the same
    directory (`/` vs `\\`, trailing slash, short/long name), or a POSIX
    symlink, can make a raw string compare miss two paths that are actually
    the same directory — silently disabling `--resume` recovery (a fresh
    session starts instead) even though this is genuinely the same pane
    respawning into the same cwd. `Path.resolve()` collapses separators/
    relative segments/symlinks; `os.path.normcase()` folds case (Windows
    only — a no-op on POSIX, where case is significant). Falls back to a
    normcase'd raw string on any resolve failure (e.g. the dir no longer
    exists) rather than raising — a transient FS hiccup should degrade to
    the old exact-match behaviour for that one comparison, not crash a spawn.
    """
    try:
        return os.path.normcase(str(pathlib.Path(cwd).resolve()))
    except (OSError, ValueError):
        return os.path.normcase(cwd)


_SAFE_SESSION_UUID_RE = re.compile(r"^[0-9A-Za-z_-]+$")


def _skill_roots_for_project(project_ns: str, pane_cwd: str | None = None) -> list[pathlib.Path]:
    """Where to look for real `.claude/skills/` at spawn time — every
    configured path of `project_ns` first (project-specific skills win a
    name collision), plus the cockpit's own checkout as a fallback (same
    roots `settings_window._new_role_skill_roots` scans, so the Skill
    Matrix and the actual spawn-time injection agree on what "exists").

    Best-effort (re)creates the shipped-skill surface first (Phase 5a,
    epic #309): the cockpit's own checkout's real skill files now live
    under `capabilities/skills/`, and `scan_skills` — called against
    `REPO_ROOT` below, unchanged — still only ever looks under
    `.claude/skills/`, so every spawn must repair that junction/symlink
    surface before scanning or a moved/renamed skill would silently stop
    being discovered. Never blocks a spawn on a link failure.
    """
    try:
        from .core.capabilities.skill_store import (
            ensure_shipped_skill_surface,
            seed_global_shipped_skills,
        )

        ensure_shipped_skill_surface()
        seed_global_shipped_skills()
    except Exception:
        _log.exception("could not repair shipped-skill surface; spawning without it")
    roots = list(_allowed_project_roots(project_ns)) if project_ns else []
    if roots and project_ns != "default":
        # #419: (re)link central project + global skills into the project's
        # `.claude/skills/` at spawn time too — tab-open already does this,
        # but a global skill created AFTER the tab opened (in another
        # project's Settings, or by a delegated pane) must reach this pane
        # without a restart. Cheap (no git), best-effort, never blocks.
        try:
            from .skill_scan import ensure_project_skill_links

            # #816: every configured path, not just the first — a qa pane
            # working in the project's second repo saw "Unknown skill".
            for root in roots:
                ensure_project_skill_links(root, project_ns)
            # #913: a `--isolation worktree` pane's cwd is a fresh checkout
            # under the managed worktree root, where the gitignored
            # `.claude/skills/` links do not exist — claude answered
            # "Unknown skill" for a skill the task block named.
            # #958: copies, not junctions — git walks into a junction, so
            # `git worktree remove` / `reset --hard` there deleted the store.
            wt = _managed_worktree_cwd(project_ns, pane_cwd)
            if wt is not None:
                _copy_worktree_skills_bounded(wt, project_ns)
        except Exception:
            _log.exception("could not repair project skill links; spawning without them")
    roots.append(REPO_ROOT)
    return roots


_WT_SKILL_COPY_WAIT_S = 2.0
_wt_skill_copies: dict[str, threading.Thread] = {}


def _copy_worktree_skills_bounded(wt: pathlib.Path, project_ns: str) -> None:
    """Copy the skills into a worktree checkout without holding the Qt thread.

    #1363: a fresh worktree gets every skill copied, and on a busy disk that
    copytree held the Qt thread 11.7s during spawn. The copy runs on a worker
    and the caller waits at most `_WT_SKILL_COPY_WAIT_S`; past that the pane
    boots while the copy finishes (a CLI takes longer than that to start).
    One copy per worktree at a time, so two spawns never write the same tree."""
    key = str(wt)
    worker = _wt_skill_copies.get(key)
    if worker is None or not worker.is_alive():

        def _run() -> None:
            try:
                from .skill_scan import ensure_project_skill_links

                ensure_project_skill_links(wt, project_ns, copy=True)
            except Exception:
                _log.exception("could not copy skills into worktree %s", wt)

        worker = threading.Thread(target=_run, name="wt-skill-copy", daemon=True)
        _wt_skill_copies[key] = worker
        worker.start()
    worker.join(_WT_SKILL_COPY_WAIT_S)
    if worker.is_alive():
        _log.warning(
            "worktree skill copy still running after %.0fs; pane boots while it finishes: %s",
            _WT_SKILL_COPY_WAIT_S,
            wt,
        )


def _managed_worktree_cwd(project_ns: str, pane_cwd: str | None) -> pathlib.Path | None:
    """*pane_cwd* when it is a checkout under the project's managed worktree
    root (#913), else None. Path-string comparison only."""
    if not pane_cwd:
        return None
    from .worktree_manager import worktree_root

    cwd = os.path.normcase(os.path.abspath(pane_cwd))
    root = os.path.normcase(os.path.abspath(worktree_root(project_ns)))
    if cwd.startswith(root.rstrip(os.sep) + os.sep):
        return pathlib.Path(pane_cwd)
    return None


def _learned_skill_index(project_ns: str, provider: str) -> str:
    """Skill Learning index for a teammate's boot context (any provider).
    "" when nothing was learned yet or on any failure — never blocks a spawn."""
    if not project_ns:
        return ""
    try:
        from .skill_learning.index import render

        return render(project_ns, provider)
    except Exception:
        _log.exception("could not render learned-skill index; spawning without it")
        return ""


def _resume_uuid_matches_cwd(
    project_ns: str, session_uuid: str, cwd: str, base_role: str | None = None
) -> bool:
    """W3: verify a caller-chosen resume session (mobile session picker)
    actually belongs to `cwd` before handing it to `--resume`.

    `base_role` (#516 F1) must match whatever was passed to
    `inject_claude_project_dir_name_env` at spawn time for a non-Lead role —
    otherwise this reconstructs the OLD (unsuffixed) directory name and misses
    a resumable session that actually lives under the role-suffixed one.

    Same cwd-disambiguation guarantee the 5-min auto-resume path enforces via
    the in-memory pane-state cache — but this checks the JSONL store instead,
    since a user-picked session may belong to a pane that closed long ago (not
    something this run's `_pane_state` cache would still know about). Claude
    Code encodes a session's launch cwd into its jsonl parent directory name,
    so this checks for `<session_uuid>.jsonl` inside the exact encoded dir for
    `cwd` (`token_meter.session_project_dir_for_cwd`) — a read-only, forgery-
    proof check with no dependency on any in-memory state. Encoding `cwd`
    forward and checking the exact dir (rather than globbing every project
    dir and reverse-decoding names to compare) avoids `decode_project_dir()`'s
    lossiness: it maps every non-alnum char to '-', so a cwd containing '-',
    '_', '.', or a space can't be told apart from an encoded separator once
    decoded.

    `session_uuid` may originate from an unvalidated remote request (F1 fix:
    the old `base.glob(f"*/{session_uuid}.jsonl")` treated a `..` segment as a
    literal child name to match, so it was traversal-safe; the `Path / str`
    join below is not, so any path-separator/`..` shaped value is rejected
    up front before it ever reaches the filesystem).
    """
    if not _SAFE_SESSION_UUID_RE.match(session_uuid):
        return False

    from .pane_env import claude_project_dir_name
    from .token_meter import session_project_dirs_for_cwd
    from .user_profile import config_dir_for

    try:
        project_dirs = session_project_dirs_for_cwd(
            config_dir_for(project_ns),
            cwd,
            project_ns=project_ns,
            project_dir_name=claude_project_dir_name(project_ns, base_role),
        )
    except OSError:
        return False
    return any((proj_dir / f"{session_uuid}.jsonl").is_file() for proj_dir in project_dirs)


def _resume_uuid_matches_provider_cwd(
    project_ns: str, provider: str, session_uuid: str, cwd: str, base_role: str | None = None
) -> bool:
    """Validate a caller-selected conversation against its provider store."""
    if not _SAFE_SESSION_UUID_RE.fullmatch(session_uuid):
        return False
    if provider == "claude":
        return _resume_uuid_matches_cwd(project_ns, session_uuid, cwd, base_role)
    if provider == "gemini":
        from .gemini_helper import resolve_gemini_jsonl_for_cwd

        return resolve_gemini_jsonl_for_cwd(cwd, session_uuid) is not None
    if provider == "codex":
        from .codex_helper import resolve_codex_jsonl_for_cwd

        return (
            resolve_codex_jsonl_for_cwd(cwd, session_uuid, project=project_ns, allow_subagent=False)
            is not None
        )
    if provider == "opencode":
        from .opencode_helper import resolve_opencode_session

        return resolve_opencode_session(cwd, session_uuid) is not None
    return False


# Continue-nudge injected after a *resumed* stuck-recovery. `--resume` restores
# the conversation but leaves claude idle at the ready prompt — it does NOT
# auto-continue the interrupted turn, so without a prompt the recovered pane
# silently stalls. Short by design: the full task is already in the restored
# history, and re-pasting it would double the work (Bug-5 gate).
_STUCK_RESUME_NUDGE = (
    "[auto-recovered] pane นี้ถูก restart อัตโนมัติเพราะค้างนานเกิน threshold — "
    "conversation เดิมถูกโหลดกลับมาแล้ว ทำงานต่อจากจุดที่ค้างไว้ได้เลย "
    "เสร็จแล้วรายงานด้วย takkub done"
)

# Auto-respawn on unexpected pane crash. The orchestrator notices when a
# pane exits without a corresponding takkub close/done (claude crashed,
# OOM, parent killed it) and gives it a clean respawn with --resume <uuid>
# so the conversation survives. AUTO_RESPAWN_MAX caps consecutive attempts
# per pane so a deterministically-crashing claude doesn't spawn-loop.
AUTO_RESPAWN_DELAY_MS = 2_500
AUTO_RESPAWN_MAX = 2

# Initial PTY geometry every pane session spawns with (FitAddon resizes it to the
# real widget once the page loads). Named so the four provider spawn branches
# can't drift apart. (M5#25)
_PANE_COLS = 110
_PANE_ROWS = 36

# Codex early-crash detection. If a codex pane exits within this many seconds
# of spawning, the orchestrator treats it as a suspicious early crash, logs a
# `codex_early_crash` event, and writes a diagnostic dump to
# runtime/codex_crash_dumps/<ts>-<project>-<role>.log containing the exit
# code, time-to-exit, last PTY output tail, and the filtered env keys.  Dumps
# let us falsify the MCP-boot-race vs env-missing hypotheses without needing a
# live debugger session.
CODEX_EARLY_CRASH_WINDOW_SEC = 90

# #397: how many trailing on-screen lines `_write_pane_exit_snapshot` keeps
# for a pane that exited unexpectedly (any provider) — a post-mortem aid,
# not a full transcript (the raw byte-stream transcript already covers
# that), so kept small.
_PANE_EXIT_SNAPSHOT_LINES = 40

# #492: how many trailing non-blank PTY lines `_spawn_failure_reason` folds
# into a spawn-failed reason string, when the failing session managed to
# render anything before dying (most spawn failures — e.g. a missing cwd —
# raise before the PTY ever starts, so this is usually empty).
_SPAWN_FAILURE_TAIL_LINES = 3


def _spawn_failure_reason(
    exc: Exception, *, role_name: str, project_ns: str, session: object | None
) -> str:
    """Build the full-detail reason string surfaced to the Lead on a spawn
    failure (#492).

    Previously this was just ``f"failed to spawn claude: {exc}"`` — enough to
    log, but not enough to diagnose without also having `events.log` open:
    the Lead notice carried no pointer back to the matching
    `spawn_native_failed` record, and no hint of whatever the PTY had already
    rendered (rare, since most failures — e.g. a missing cwd — raise before
    the PTY starts, but real when a later step in the spawn try-block throws
    after the process is already up). This keeps *exc*'s own text whole
    (never truncated) and appends both, best-effort, so the live notice is
    self-contained.
    """
    parts = [f"failed to spawn claude: {exc}"]
    tail = ""
    if session is not None:
        try:
            lines = [ln for ln in session.display_lines() if ln.strip()]
            if lines:
                tail = " / ".join(lines[-_SPAWN_FAILURE_TAIL_LINES:])
        except Exception:
            tail = ""
    if tail:
        parts.append(f"pty output ล่าสุดก่อนตาย: {tail}")
    ts = datetime.now().isoformat(timespec="seconds")
    parts.append(
        f"รายละเอียดเต็ม: events.log (event=spawn_native_failed, role={role_name}, "
        f"project={project_ns}, ts={ts})"
    )
    return " | ".join(parts)


# Tier 2: tight re-samples of InSendMessageEx immediately before each native
# ConPTY call to narrow the TOCTOU window between the early gate check and the
# actual winpty.PtyProcess.spawn().  Not a temporal quiet guarantee — use Tier 1
# event-loop-turn streak for that.
_TOCTOU_RESAMPLE_N = 3

# Dedup spawn_still_blocked log entries: only emit once per episode, then once
# every SPAWN_BLOCK_WARN_AFTER_S seconds while the block persists (#64).
SPAWN_BLOCK_WARN_AFTER_S = 5.0
# #1066: after this long parked behind the gate, Lead gets one notice + cause.
SPAWN_BLOCK_NOTIFY_AFTER_S = 60.0

# #313: SpawnTargetCorrupt retry/backoff. An npm self-update finishes
# rewriting a provider binary in low single-digit seconds; linear backoff
# (300ms, 600ms, ... ) across 5 attempts covers ~4.5s of retries before
# giving up and surfacing the failure like any other spawn error.
_CORRUPT_SPAWN_MAX_RETRIES = 5
_CORRUPT_SPAWN_BACKOFF_MS = 300


# `_auto_trust` used to press Enter ONCE and then stop polling entirely
# (#330). If that keypress landed mid-render and was swallowed — the same
# swallow that makes task paste unreliable — nobody was left watching and the
# pane sat on the modal forever (observed: 2 of 3 fan-out panes cleared, the
# third never did). It now keeps watching until the modal is confirmed GONE,
# re-pressing at most `_AUTO_TRUST_MAX_PRESSES` times and no more often than
# `_AUTO_TRUST_RETRY_EVERY_MS` apart, so the modal has time to process one
# keypress before the next arrives. The cap matters: `is_at_trust_prompt()` is
# a screen-scrape, and a future TUI whose ordinary screen happened to match it
# would otherwise take an Enter every 500 ms forever.
_AUTO_TRUST_MAX_PRESSES = 5
_AUTO_TRUST_RETRY_EVERY_MS = 1_500

# (#330 item 2) Once `_auto_trust` gives up and warns Lead the pane "never
# received a task", nothing was left watching for the modal to clear anyway
# (a human answering it in the pane, or — before the #330 root-cause fix
# above — a slow real clear that simply outlasted the budget). Poll far more
# gently than the main watcher (this is a long-tail safety net, not the
# primary responder) for a generous window: long enough to cover a human
# actually noticing the `trust-prompt-stuck` notice and clicking through.
_TRUST_LATE_CLEAR_POLL_MS = 3_000
_TRUST_LATE_CLEAR_MAX_MS = 300_000


@dataclass
class PaneState:
    """Per-pane transient state, keyed ``"{project}::{role}"`` in
    ``Orchestrator._pane_state``.

    Consolidates the ~15 per-pane dicts that used to live as separate
    ``dict[str, T]`` attributes on Orchestrator.  Created lazily by
    ``_ps(key)`` and popped atomically by ``close()`` / ``done()`` so
    teardown is a single ``_pane_state.pop(key)`` instead of ~15 individual
    dict pops (the root cause of state-divergence bugs).

    ``_idle_state`` and ``_recent_exits`` are intentionally **not** merged here:

    * ``_idle_state``: key-presence semantics (absent = "not tracking") relied
      on by the watchdog and tests.
    * ``_recent_exits``: persists through ``close()`` (needed for crash-resume
      logic); close() must NOT clear it so ``_do_respawn`` can still find the
      entry even when ``_on_session_exit`` fires after the 2 s delay.
    """

    # _session_uuids: uuid+cwd for the current/last session
    session_uuid: str | None = None
    session_uuid_cwd: str = ""
    session_provider: str = ""
    # #964: unique marker carried in this codex pane's developer_instructions.
    # The rollout that contains it IS this pane's session — binds the real
    # thread id instead of guessing "newest rollout for the cwd".
    codex_session_marker: str = ""
    codex_marker_scan_ts: float = 0.0
    # Stable identity for the current assign intent. Completion notification
    # idempotency derives from this instead of terminal text/timing heuristics.
    task_id: str | None = None
    # #812: ts of a done() that cited a different task and so did NOT close
    # task_id. The pane did report finishing — a later assign that finds it
    # idle at the prompt dispatches instead of queueing behind task_id forever.
    unmatched_done_ts: float | None = None
    # _blocked_on_lead: ts when teammate last sent to Lead (suppresses idle nag)
    blocked_on_lead_ts: float | None = None
    # #463 follow-up: ts of the last Stop hook that passed (turn genuinely
    # ended) for this pane. `waiting-lead` display_state requires this to be
    # >= blocked_on_lead_ts — a progress() call mid-turn stamps
    # blocked_on_lead_ts but the pane keeps working, so that alone must not
    # read as "waiting on Lead" (see orchestrator._derive_display_state).
    last_turn_end_ts: float | None = None
    # _rate_limited_until: epoch at which the usage-rate limit resets (0 = no limit)
    rate_limited_until: float = 0.0
    # quota_marker / quota_provider (#301): which phrase + provider tripped
    # rate_limited_until above, captured at detection time so the immediate
    # Lead notice and takkub status/list's "stalled:quota" display_state can
    # quote the real screen text instead of a bare "quota hit". Cleared
    # implicitly whenever rate_limited_until returns to 0 (no separate reset
    # needed — nothing reads these unless rate_limited_until is set).
    quota_marker: str = ""
    quota_provider: str = ""
    # #1031: the CLI's own "Switched to <model> …" line last acted on (so one
    # switch is announced once) and the model it named — what the pane is
    # really running on now, shown in the done digest beside the spawn model.
    model_switch_seen: str = ""
    model_switched_to: str = ""
    # _auto_respawn_attempts: consecutive crash-respawn count (capped at AUTO_RESPAWN_MAX)
    auto_respawn_attempts: int = 0
    # #313: consecutive SpawnTargetCorrupt count (capped at
    # _CORRUPT_SPAWN_MAX_RETRIES) — a self-update racing this pane's binary
    # mid-write finishes in seconds, so a few retries clear it; reset to 0
    # on the next successful spawn.
    corrupt_spawn_retries: int = 0
    # #407: how many cockpit-injected MCP servers this pane's argv carries
    # (from `mcp_bridge.describe_mcp_handshake` at spawn) — widens the
    # boot-stall ceiling by MCP_STARTUP_TIMEOUT_SEC each, see
    # `LeadInboxMixin._boot_stall_ceiling_sec`.
    mcp_server_count: int = 0
    # _last_assigned_task: FULL composed task text (never a pointer); replayed
    # after crash-respawn regardless of whether the pane was only pasted a
    # pointer at assign time (issue #1 — file-based task handoff).
    last_assigned_task: str | None = None
    # last_assigned_task_file: path to the on-disk task-handoff file written
    # by _assign_dispatch when the composed payload was long enough to paste
    # a pointer instead of the full text. None when the task pasted directly
    # (short task, or the write failed and we fell back to inline). Forward
    # slashes always (`takkub task show` and the pointer text share this
    # value verbatim).
    last_assigned_task_file: str | None = None
    # #585: task scope budget tier ("tiny" | "normal" | "deep")
    last_assigned_scope: str | None = None
    # #762: backlog card this assignment runs under — the stable work identity
    # the fix-loop ledger keys failure sequences on (survives role/provider swap).
    backlog_id: str = ""
    # #641: N > 0 when the current assign is a subagent fan-out (`--shards N`
    # on a non-browser role = ONE pane + N native subagents). Consulted at
    # spawn to allow the CLI's subagent tool for THIS pane only (claude:
    # `Agent` added to --tools and dropped from --disallowedTools) and to stamp
    # TAKKUB_SUBAGENT_FANOUT. Same one-shot contract as model_override: set by
    # assign() before a fresh spawn, cleared by the next fan-out-less assign,
    # carried through spawn gate/FIFO retries and crash auto-respawn.
    subagent_fanout: int = 0
    # #484: True once `last_assigned_task`'s text has actually been written
    # into the pane's session at least once (set by lead_inbox._deliver's
    # real paste branch — never by the confirmed-prompt-block give-up path,
    # nor merely by `assign()` accepting the task). `close()` consults this
    # before popping this PaneState: a task that was accepted but never
    # delivered (pane parked on a trust modal the whole time, then closed)
    # must stay recoverable via `takkub task show`, not silently vanish as
    # if the role had simply finished and been torn down normally.
    task_delivered: bool = False
    # Per-assign model override. Set only when assign() is about to spawn a
    # fresh pane; an assign sent to an already-live pane leaves this unchanged
    # because CLI argv cannot be changed after process start. Keeping it in
    # PaneState carries the choice through spawn gate/FIFO and auto-respawn.
    model_override: str | None = None
    # #248/#247 round 2 (extended #269): per-pane provider override, set by
    # lead_inbox._recover_broken_pane's degrade step — either when a
    # provider's CLI never rendered any content across a spawn + one retry
    # (the no-content watchdog), or immediately when the CLI shows its own
    # auth-failure marker (#269 — no non-degraded retry there, since a login
    # wall doesn't clear itself on retry) — consulted ahead of
    # provider_config.effective_provider_for's normal config/availability
    # resolution (see spawn()'s effective_provider assignment below), same
    # idea as that function's own "unavailable provider -> claude
    # substitute" fallback, just pane-scoped instead of global. Clears
    # naturally the next time this PaneState is popped (close()/done()), so
    # a later fresh assign() for this role tries the real provider again
    # instead of staying degraded forever. Mirrors model_override's
    # shape/precedent immediately above.
    provider_override: str | None = None
    # #719: one notice per visible question-picker episode; reset when the
    # screen returns to ordinary provider output.
    picker_wait_notice_active: bool = False
    # Provider ring: how many times an assign already re-ran on the next
    # ring provider after a spawn failure (0 = never; capped at 1 by
    # `Orchestrator._spawn_failure_provider_hop`). Reset on a successful
    # spawn+delivery.
    spawn_provider_hops: int = 0
    # Pane reuse: wall-clock since this pane finished (`done`) and was kept
    # alive for the role's next task (0.0 = not kept / got a new task).
    # `_reap_done_panes` closes it after DONE_PANE_TTL_S.
    done_kept_since: float = 0.0
    # #664: last time the idle-drain tick tried to dispatch this role's
    # pending queue (once a minute at most).
    queue_drain_attempt_ts: float = 0.0
    # #323: per-assign reasoning-effort override, set the same way as
    # model_override immediately above (`_assign_dispatch`, cleared on a
    # fresh assign that doesn't repeat it, ignored on an already-running
    # pane since CLI argv can't change after process start). Read by
    # `_resolve_teammate_effort` as the highest-precedence layer, ABOVE the
    # role's own Settings -> Providers & Roles effort and the
    # TAKKUB_TEAMMATE_EFFORT env escape hatch — narrowest choice wins, same
    # rule model_override already follows.
    effort_override: str | None = None
    # #248/#247 round 2 (extended #269): how many times
    # lead_inbox._recover_broken_pane has already closed+respawned this pane
    # for EITHER reason — no-content OR auth-failure (0 = never). For the
    # no-content watchdog specifically: 1 = one plain retry used; >= 2 = the
    # degrade-to-claude respawn also used, after which the watchdog gives up
    # and lets the ordinary elapsed[0] >= max_wait_ms path in
    # lead_inbox._check take over as the final safety net. An auth-failure
    # recovery always degrades on its first call (see
    # lead_inbox._recover_auth_failed_pane) and does not itself branch on
    # this counter — it only bumps it, same as the no-content path, so a
    # later no-content check on the same pane degrades sooner rather than
    # spending a redundant plain retry. Cleared on a deliberate fresh spawn
    # (see spawn()'s fresh-spawn-clear block), kept across the watchdog's
    # own _from_auto_respawn=True respawns — same split as
    # stuck_recover_attempts immediately above.
    no_content_recover_attempts: int = 0
    # #630: announce auth recovery once the replacement accepts the task.
    # (original provider, auth reason); never announce success at close time.
    pending_auth_recovery: tuple[str, str] | None = None
    # #404: consecutive count of "delivered, then the pane's own account-
    # pending banner (e.g. gemini/agy 'Verifying your account...') came back
    # up right after" — proof the paste was swallowed by the gate rather than
    # accepted, distinct from no_content_recover_attempts above (that one
    # never saw a ready prompt at all; this one saw ready, delivered, and the
    # gate re-asserted itself). Bumped by lead_inbox's post-deliver settle
    # check each time it re-fires `_send_when_ready`; capped at
    # `_POST_BOOT_REDELIVER_MAX` so a provider stuck verifying forever gets
    # ONE loud Lead notice instead of polling silently forever. Cleared on a
    # deliberate fresh spawn, same as no_content_recover_attempts.
    post_boot_redeliver_attempts: int = 0
    # One-shot delivery staged by _assign_dispatch before spawn(). Claude can
    # preload it through --append-system-prompt-file; providers without an
    # equivalent file-backed system-prompt flag keep the pointer/PTY flow.
    # State: "" (none), "requested" (assign prepared it), "pending" (spawn
    # accepted it), "delivered" (system prompt), "fallback" (pointer).
    spawn_initial_task: str | None = None
    spawn_initial_task_fallback: str | None = None
    spawn_initial_prompt_file: str | None = None
    spawn_initial_task_state: str = ""
    # #621 M3: set by the generic-provider branch when ensure_agents_md()
    # found a user-owned AGENTS.md (our response-language directive never
    # landed there). `assign()` reads + clears this right after spawn()
    # returns, prepending it to the initial task paste as a fallback so the
    # directive still reaches the pane by some route.
    pending_lang_directive: str | None = None
    # PR #761: if a project-owned AGENTS.md prevents managed context injection,
    # carry the execution/report contract through the one-shot task paste.
    pending_task_execution_context: str | None = None
    # #690: same fallback channel for the project/role memory pointers when a
    # non-claude pane's AGENTS.md is user-owned (they never landed there).
    pending_memory_note: str | None = None
    # #830: if a project-owned AGENTS.md prevents Lead policy injection on non-Claude,
    # carry the cockpit policy through the first turn/prompt fallback.
    pending_lead_context: str | None = None
    lead_readiness_file: str = ""
    lead_enforcement_mode: str = ""
    # assign_ts: wall-clock when this pane's current task was dispatched
    # (_assign_dispatch). done() reads this BEFORE popping the PaneState so it
    # can scan the artifacts dir for screenshots newer than the assignment
    # (issue #5 — screenshot evidence auto-attach). 0.0 = never assigned.
    assign_ts: float = 0.0
    # Wall-clock of the last task this pane took off the pending-assignment
    # queue (#1083, the `queued_handoff_exit` evidence window).
    queued_assign_ts: float = 0.0
    # Per-task hard elapsed-time limit (#655512b2); no token cap (user 2026-10-24).
    task_budget_halted: bool = False
    # Seconds of the current task the machine spent asleep (#1059) — taken
    # off the elapsed time the budget compares against its cap. `assign_ts`
    # itself is never shifted: the evidence scan needs the real dispatch time.
    task_asleep_s: float = 0.0
    budget_task_text: str = ""
    task_spec_confirmation_digest: str = ""
    lead_cached_compact_marker: int = 0
    # _requires_commit_on_done: warns Lead of uncommitted changes when done() fires
    requires_commit_on_done: bool = False
    # _auto_chain_panes: pane is tagged --auto-chain; done() fires verify-hop when last
    auto_chain: bool = False
    # _last_stuck_recover: cooldown ts for the stuck-pane auto-recover watchdog
    last_stuck_recover: float = 0.0
    # _stuck_recover_attempts: consecutive stuck-recover count (capped at STUCK_RECOVER_MAX, #41)
    stuck_recover_attempts: int = 0
    # _stuck_recover_gave_up: True once STUCK_RECOVER_MAX hit — watchdog stops recovering this pane
    stuck_recover_gave_up: bool = False
    # #970: screen tail (spinner-filtered) of the previous stuck-recover of
    # this pane — a respawn that wedges on the SAME screen is deterministic,
    # so another respawn only repeats the task; hand it to Lead instead.
    last_stuck_tail: tuple = ()
    # #288: wall-clock of the first tick where the stuck watchdog wanted to
    # recover this pane but found real (non-scaffolding) child processes still
    # running under it — a QA pane running `node playwright.js` prints nothing
    # for minutes, so a static screen is not proof of a wedge. Cleared whenever
    # the children go away or the pane produces content; a defer that outlasts
    # STUCK_LIVE_CHILD_GRACE_S stops protecting the pane so a genuinely hung
    # child can't hold the slot forever.
    live_child_defer_since: float = 0.0
    last_live_child_defer_log_ts: float = 0.0
    # tty_blocked_since / last_tty_block_surface_ts: TTY-prompt block tracking (issue #54).
    # tty_blocked_since is set on first detection; last_tty_block_surface_ts gates re-surface.
    tty_blocked_since: float | None = None
    last_tty_block_surface_ts: float = 0.0
    # malformed_xml_notice_ts: last time a malformed-tool-call nudge was injected (issue #59).
    malformed_xml_notice_ts: float = 0.0
    # done_text_notice_ts: last `takkub done`-typed-as-text nudge (#435).
    done_text_notice_ts: float = 0.0
    # _codex_spawn_times: wall-clock at spawn for early-crash detection (None = not set)
    codex_spawn_ts: float | None = None
    # _last_send_ts: last delivery ts for stall detection
    last_send_ts: float = 0.0
    # _shard_total: total shards in the fan-out group (0 = not a shard pane)
    shard_total: int = 0
    # _plan_fanout: pending QA plan-then-fan-out config on a PLANNER pane
    # (None = not a planner). Set by assign(..., plan=True); read in done() to
    # spawn the shard fan-out from the plan file the planner just wrote.
    # Shape: {"shards": int, "cwd": str|None, "task": str, "plan_file": str}
    plan_fanout: dict | None = None
    # _harvest_hint_ts: cooldown for harvest-hint injection to Lead
    harvest_hint_ts: float = 0.0
    # _last_content_hash + _last_content_change_ts: content-delta stuck detection
    last_content_hash: str | None = None
    last_content_change_ts: float | None = None
    # #570: one-shot latch for the `pane_idle_no_progress` Lead notice — set
    # once IDLE_NO_PROGRESS_NOTICE_S is crossed with no real progress signal,
    # cleared as soon as progress resumes so the NEXT stale episode notices
    # again instead of staying silently latched forever.
    idle_no_progress_notified: bool = False
    # #570: wall-clock of the last tick `PtySession.tool_running_marker` saw
    # this pane actually running a tool. Deliberately NOT folded into
    # `_compute_last_progress_ts` (that method's content-hash signal is
    # exactly what a rotating status-word/marquee animation games — content
    # keeps "changing" every tick with nothing real happening, so a max()
    # over that signal would always read as fresh). Combined with
    # `last_send_ts` (a genuine Lead dispatch or `takkub progress()` call)
    # as the narrower, harder-to-fake evidence the idle-no-progress watchdog
    # (`_check_stuck_panes`) needs.
    last_tool_marker_seen_ts: float = 0.0
    # #627: edge-trigger latch for the tool-marker stamp above — the watchdog
    # only stamps `last_tool_marker_seen_ts` on the no-marker → marker
    # transition, so a pane whose screen PERSISTENTLY renders a tool-call
    # banner (a stuck marquee / repaint loop) can't keep the clock fresh
    # forever (see `_check_stuck_panes`).
    _tool_marker_was_active: bool = False
    # #655: streaming-token-counter progress signal. `stream_tokens_sig` is
    # the signature (joined regex matches) of every "N tokens" counter
    # visible on the pane's screen last watchdog tick;
    # `last_stream_tokens_ts` is the wall-clock of the last tick that
    # signature CHANGED. A provider spinner's token counter ("↓ 109.5k
    # tokens") only moves when tokens actually stream from the API — a
    # 40-minute extended-thinking turn has no tool marker, no file write and
    # no child process, but its counter climbs the whole time, while the
    # #570 marquee's counter (if any) stays frozen. Field case 2026-09-17:
    # watchdog killed two panes mid-think at exactly IDLE_NO_PROGRESS_ESCALATE_S
    # with "↓ 109.5k tokens / ↓ 206.8k tokens" sitting right in the kill
    # event's own snapshot.
    stream_tokens_sig: str | None = None
    last_stream_tokens_ts: float = 0.0
    # #661: wall-clock of the first consecutive watchdog tick on which this
    # *working* pane read as sitting at its ready prompt with no background
    # work (0.0 = not currently at the prompt). Repaint-proof by
    # construction — the classification stays True across footer redraws,
    # unlike the content hash — so `takkub status` can stop calling a pane
    # that died mid-response ("API Error: Connection lost" → empty `>`)
    # "working" just because Claude Code keeps redrawing its hint bar.
    ready_since_ts: float = 0.0
    # #994: continuous "at the ready prompt, only a background job running,
    # screen unchanged" clock + whether this episode's Lead notice went out.
    bg_wait_since_ts: float = 0.0
    bg_wait_notified: bool = False
    # #1094: CPU of the pane's child processes across samples of that wait.
    bg_cpu_sample_ts: float = 0.0
    bg_cpu_snapshot: dict | None = None
    bg_cpu_busy: bool = False
    # #1016 progress throttle: when the last progress notice went to Lead,
    # and the latest update held since (with how many it stands for).
    progress_notice_ts: float = 0.0
    progress_held_note: str = ""
    progress_held_count: int = 0
    # #655: throttle for the `stuck_recover_deferred_real_activity` log line
    # (the escalate-time last-chance probe fires every watchdog tick while
    # real activity persists — log the episode, not every 5s tick).
    idle_defer_log_ts: float = 0.0
    # #968: throttle for the deep-scope "not auto-killed" Lead notice.
    deep_defer_notice_ts: float = 0.0
    # _last_spawn_resumed: True when the last spawn used --resume (not --session-id)
    last_spawn_resumed: bool = False
    # respawn_replay_task / respawn_replay_nudge: an auto-respawn (crash or
    # stuck-recover) whose spawn() was only deferred/queued (spawn gate, FIFO
    # arbiter) parks its replay decision here instead of reading
    # last_spawn_resumed — which at that point still describes the dead
    # session — and pasting the full task on top of the conversation the
    # eventual --resume brings back with the task already in it. The attach
    # site settles it (`_fire_parked_respawn_replay`): task when the session
    # came up blank, nudge (if any) when it resumed.
    respawn_replay_task: str | None = None
    respawn_replay_nudge: str | None = None
    # throughput watchdog (issue #35) — snapshot of pane._tp_total_bytes taken
    # each watchdog tick, plus the wall-clock of that snapshot.
    tp_last_total: int = 0
    tp_last_ts: float = 0.0
    # Wall-clock when throughput first exceeded RUNAWAY_BYTES_S (None = not over)
    tp_runaway_since: float | None = None
    # Last time Lead was warned about this pane's runaway throughput
    tp_warn_ts: float = 0.0
    # pipeline_run_id: set when this pane was spawned as part of a pipeline hop
    pipeline_run_id: str | None = None
    # splash_dismiss_ts: last time Enter was sent to dismiss an update-splash modal (#62)
    splash_dismiss_ts: float = 0.0
    # feedback_prompt_dismiss_ts / attempts: auto-skip tracking for in-session CLI feedback/survey (#509)
    feedback_prompt_dismiss_ts: float = 0.0
    feedback_prompt_dismiss_attempts: int = 0
    # stop_gate_notified: True once the Stop-hook done-gate has already blocked
    # this pane once for its CURRENT assignment. stop_hook_active alone only
    # stops Claude Code from recursively re-entering the same Stop event — it
    # does NOT stop a fresh Stop event a few seconds later if the model ignores
    # the nudge and stops again, which would otherwise block forever (codex
    # cross-check 2026-07-02, docs/reviews/2026-07-02-claude-hooks-design-crosscheck.md).
    # Reset on every fresh spawn (see spawn()'s fresh-spawn-clear block), on a
    # new assign(), and on a Lead→teammate send() that starts new real work —
    # each gets exactly one nudge. done()/close() pop the whole PaneState, which
    # implicitly clears this too.
    stop_gate_notified: bool = False
    # Stuck-paste reaper: a "working" pane sitting at the ready prompt with a
    # "[Pasted text +N lines]" placeholder never submitted (Enter swallowed at
    # spawn under parallel load and the delivery self-heal exhausted).
    # pending_input_since = when the stuck state was first observed;
    # last_pending_submit_ts gates the recovery-CR cadence;
    # pending_submit_attempts caps recovery so a pane a CR can't fix
    # doesn't get poked forever.
    pending_input_since: float | None = None
    last_pending_submit_ts: float = 0.0
    pending_submit_attempts: int = 0
    # worktree: set by assign(..., isolation="worktree") when a per-pane git
    # worktree was created (issue #81). Shape = WorktreeInfo.as_dict()
    # {"path","branch","base_sha","git_root"}; None = shared cwd (default).
    # Read (captured before the pop) in done()/close() to finalize the worktree:
    # propose a merge to Lead if the branch has commits, else safe-remove it.
    worktree: dict | None = None
    # assign_base_sha: HEAD sha of the pane's cwd, snapshotted right after
    # spawn() resolves it, ONLY for a SHARED-tree pane (worktree above is
    # None — an isolated worktree already carries the equivalent baseline in
    # WorktreeInfo.base_sha, so this stays None there). #245 (follow-up to
    # #244): a shared-tree pane has no per-pane git identity to diff "files
    # touched" against without a baseline like this. Best-effort — None when
    # the cwd isn't a git repo or HEAD is unborn; done()'s digest fact table
    # then reports "ตรวจไม่ได้" rather than a misleading 0. Refreshed on
    # every fresh task dispatch, same "one baseline per assign" semantic as
    # assign_ts just above.
    assign_base_sha: str | None = None
    # #251: HEAD alone cannot distinguish this pane's assignment interval
    # from dirty files that were already sitting in a shared checkout.  Keep
    # the repo root plus a cheap snapshot of ONLY porcelain paths:
    # ``path -> (XY status, mtime_ns, size)``.  No tracked-tree walk or content
    # hashing.  None means the baseline was unverifiable; {} means the tree was
    # successfully observed clean.  Isolated worktrees leave both fields unset
    # and continue using WorktreeInfo.base_sha exactly as before.
    assign_git_root: str | None = None
    assign_dirty_snapshot: dict[str, tuple[str, int | None, int | None]] | None = None
    # #560: True when assign() found the pane's cwd is not inside any git
    # work tree at all (a bare `rev-parse --show-toplevel` failure), checked
    # ONCE right here rather than re-probed by done() every single report.
    # Distinct from the assign_base_sha=None cases above (git repo present
    # but HEAD unborn, or a status read failed) — those are transient/
    # per-repo-state, while "not a git repo" is a static fact about the
    # project (real non-git projects.json dirs exist, seen
    # 2026-08-06). Lets done()'s digest fact table print one clean "non-git
    # project" line instead of the old nested "ตรวจไม่ได้ (ตรวจไม่ได้ ...)"
    # caveat repeating on every done() (#560).
    assign_non_git: bool = False
    # ── auto-resume (🌙, limit_autoresume.py) — park/wake bookkeeping ────────
    # limit_parked: True while this pane is currently parked awaiting its
    # usage-limit window to reset (auto-resume ON path only).
    limit_parked: bool = False
    # limit_confirm_pending: True while a background fetch is confirming
    # signal (b) (limit_status utilization) before parking — guards against
    # firing a second confirm fetch on every watchdog tick while one is
    # already in flight for the same episode.
    limit_confirm_pending: bool = False
    # limit_confirm_first_attempt_ts / limit_confirm_last_attempt_ts (#595):
    # episode-scoped bookkeeping for the signal-(b) confirm loop. First is
    # stamped once per rate-limit episode (reset in `_rate_limit_suppressed`
    # alongside quota_marker) and used to bound how long the loop may retry
    # before falling back to signal (a) alone; last throttles how often a
    # fresh confirm fetch actually fires. Real incident: with no bound here,
    # `pane_limit_confirm_failed` fired every ~5s watchdog tick for 2h51m+
    # straight (1637 events, events.log 2026-09-14 20:34-23:25) and the pane
    # never rerouted — see `AutoResumeMixin._maybe_auto_resume_park`.
    limit_confirm_first_attempt_ts: float = 0.0
    limit_confirm_last_attempt_ts: float = 0.0
    # limit_park_rounds: park→wake cycles used so far for the CURRENT
    # assigned task (capped at auto_resume.MAX_PARK_ROUNDS). Reset to 0 on
    # every fresh assign() — a new task gets a fresh budget.
    limit_park_rounds: int = 0
    # limit_park_wake_ts: epoch of the last auto-resume wake injection, or 0.0
    # if never woken for this task. Used to detect "hit the limit again
    # within auto_resume.RELIMIT_GRACE_S of waking" — a signal the window
    # (or the task) is systemically stuck, at which point we stop retrying.
    limit_park_wake_ts: float = 0.0
    # limit_park_stopped: True once the round cap or the re-limit grace
    # tripped — the watchdog leaves auto-resume alone for this pane (falls
    # back to the pre-existing notify-only behaviour) until a new task is
    # assigned.
    limit_park_stopped: bool = False
    # ── quota-hit reroute (#514) ──────────────────────────────────────────
    # distinct_from: role name this pane's task was assigned with
    # `--distinct-from ROLE` — a cross-check pairing that must never end up
    # running the same model as ROLE. Consulted by the reroute picker
    # (`AutoResumeMixin._pick_reroute_provider`) to exclude ROLE's current
    # provider from this pane's fallback candidates. None = no constraint.
    # Reset on every fresh assign() to whatever that assign specifies (a new
    # task is a new pairing decision, not inherited from the previous one).
    distinct_from: str | None = None
    # quota_reroute_count: how many times THIS pane's current task has been
    # moved to a different provider after a quota hit (0 = never). Reset to
    # 0 on every fresh assign(), same budget shape as limit_park_rounds.
    quota_reroute_count: int = 0
    # quota_reroute_from: the provider this pane was rerouted AWAY from most
    # recently ("" = never rerouted this task) — diagnostic only, surfaced
    # in `takkub status`/progress markers so a human can tell a pane running
    # on claude is there because its configured provider got substituted at
    # spawn time (provider_override/effective_provider_for) vs. because it
    # fled a quota hit mid-task.
    quota_reroute_from: str = ""
    # account_override: the provider account (user_profile name) THIS pane
    # runs on instead of the project's selection — set when a usage limit
    # moved the task to another logged-in account of the same provider
    # (claude/codex). None = the project's account. Survives respawns of the
    # same task; cleared on a fresh assign().
    account_override: str | None = None
    # quota_reroute_pending: a #514 reroute has closed (or tried to close)
    # this pane and its 2 s respawn timer has not run yet. The watchdog
    # tick keeps calling `_maybe_auto_resume_park` on the still-visible
    # quota banner meanwhile; without this latch a close that was refused
    # (#699: Lead is close-protected) re-entered the reroute every tick.
    quota_reroute_pending: bool = False
    # quota_false_positive_armed (#704): the usage probe explicitly denied
    # the banner the screen scrape matched (the text was a quoted notice or
    # log, not this pane's own limit). While the same text is still on
    # screen `_rate_limit_suppressed` must not re-detect it every 5 s tick;
    # the latch clears itself the first tick the scrape no longer matches.
    quota_false_positive_armed: bool = False
    # #1009: this episode's hit was confirmed and recorded for the audit
    # trail (once). Reset by the detector at the start of every episode.
    quota_hit_announced: bool = False
    # quota_banner_recorded: True from the tick the banner on this pane's
    # screen was recorded as an episode until the tick the scrape no longer
    # matches. The provider never repaints the banner away, so once the
    # episode ends (reset time passed, reset timer, auto-resume wake) the
    # same text is still there and re-parses to a NEW reset — the clock form
    # rolls to tomorrow, the duration form re-adds its countdown — which
    # `_rate_limit_suppressed` would record as a phantom second episode.
    quota_banner_recorded: bool = False
    # shell_open_dialog_notified: True once the transcript watchdog has
    # warned Lead that this pane's transcript shows the Windows "How do you
    # want to open this file?" ShellExecute marker (issue #104) — a shell
    # one-liner mangled a bare file path into command position. One nudge
    # per pane's current assignment is enough; the dialog doesn't repeat the
    # marker text, so re-scanning after the first hit is just wasted I/O.
    shell_open_dialog_notified: bool = False
    # last_dialog_scan_ts / dialog_scan_in_flight (issue #194): throttle +
    # coalesce state for the transcript-tail scan above. The blocking
    # open()+read() runs on a background thread and at most once every
    # _SHELL_DIALOG_SCAN_INTERVAL_S per pane — was every 5s watchdog tick,
    # which is what turned a slow (often AV-scanned) file open into a
    # repeating Qt main-thread stall.
    last_dialog_scan_ts: float = 0.0
    dialog_scan_in_flight: bool = False
    # ── proactive idle compaction (prompt-cache TTL cost control) ────────────
    # proactive_compact_idle_since: monotonic-ish wall clock (time.time()) when
    # this pane was first observed continuously idle at its ready prompt; None
    # while busy/booting/blocked. proactive_compact_sent_ts: wall clock of the
    # last `/compact` this watchdog injected — compared against
    # proactive_compact_idle_since so the SAME idle episode never gets a
    # second `/compact` (a fresh episode only starts once the pane goes busy
    # and idles again). See orchestrator._check_proactive_compact.
    proactive_compact_idle_since: float | None = None
    proactive_compact_sent_ts: float = 0.0
    # proactive_compact_baseline_bytes: the session's `output_bytes_total`
    # observed when the last `/compact` settled (pane back at ready), OR
    # (#450) the first `output_bytes_total` this watchdog ever observed for
    # the pane if no `/compact` has settled yet — seeded on the watchdog's
    # very first tick for this pane so a freshly-spawned, still-idle pane
    # (never assigned anything) isn't read as "never compacted" and doesn't
    # bypass the min-new-output gate below on its first idle episode. -1 =
    # not yet seeded. A later idle episode only earns another `/compact` when
    # the pane produced at least PROACTIVE_COMPACT_MIN_NEW_OUTPUT_BYTES past
    # this — nothing new in the conversation means nothing new to compact,
    # however many idle episodes the footer redraws split it into.
    proactive_compact_baseline_bytes: int = -1
    # proactive_compact_pending: True from the moment `/compact` is injected
    # until the pane is next observed back at its ready prompt. While True,
    # the watchdog's not-ready branch must NOT null out
    # proactive_compact_idle_since — the pane going busy right now is our OWN
    # `/compact` running, not new work, so nulling it would make the pane's
    # return-to-ready look like the start of a fresh idle episode and let the
    # SAME idle stretch re-fire `/compact` roughly one threshold later,
    # forever (issue #190). Cleared (without touching idle_since) the first
    # time the pane is seen ready again — a genuinely new not-ready
    # afterwards is real work and resets idle_since as before. If the pane
    # is never observed ready again before real work keeps it busy, this
    # would stay True forever — bounded by
    # orchestrator.PROACTIVE_COMPACT_PENDING_CEILING_S, past which it's
    # treated as stale and cleared like any other new-work not-ready.
    proactive_compact_pending: bool = False
    # proactive_compact_skip_logged_bytes (#465): the `output_bytes_total`
    # value the "nothing new since last compact" gate last logged a skip
    # for. Dedupes `proactive_idle_compact_skipped` logging to once per
    # distinct byte count instead of every 5s watchdog tick while the gate
    # keeps failing — WITHOUT stamping proactive_compact_sent_ts the way an
    # actual `/compact` does, so real output arriving later in the SAME
    # idle episode is still re-evaluated fresh and can still fire (a prior
    # version stamped sent_ts on skip too, which made the skip permanent
    # for the rest of the episode no matter how much new output arrived —
    # see orchestrator._check_proactive_compact). -1 = nothing logged yet.
    proactive_compact_skip_logged_bytes: int = -1
    # proactive_compact_busy_logged (#465): the reason string last logged
    # for "Lead is still orchestrating" / "specialist is waiting-lead" —
    # dedupes proactive_idle_compact_skipped logging to once per busy
    # stretch (not every 5s tick a specialist stays working) while still
    # giving `takkub ma` one line per stretch to explain the skip. Cleared
    # back to "" the moment the pane is no longer in either blocked state.
    proactive_compact_busy_logged: str = ""
    # proactive_compact_draft_logged_since: the idle episode (its
    # proactive_compact_idle_since) whose draft-blocked skip was already
    # logged — one line per episode instead of one per 5s tick.
    proactive_compact_draft_logged_since: float = -1.0
    # proactive_compact_not_ready_since (#614): wall-clock when the CURRENT
    # not-ready stretch for this pane began (seeded on the first
    # not-ready tick of a stretch, cleared the first tick the pane is
    # observed back at its ready prompt). Lets the proactive-compact
    # watchdog tell "went not-ready right after an injection the cockpit
    # itself made into Lead" (hold the idle clock) apart from "genuinely
    # started new work" (reset it) — see orchestrator._check_proactive_compact
    # and PROACTIVE_COMPACT_INJECT_HOLD_AFTER_S. None = no active stretch.
    proactive_compact_not_ready_since: float | None = None
    # ── stuck-tool watchdog (#308) ───────────────────────────────────────
    # tool_stuck_escalated: True from the tick a ProviderSpec.tool_running_
    # markers hit has sat on screen for TOOL_STUCK_TIMEOUT_SEC with no other
    # content change, until the marker clears or the pane is closed/done.
    # Set together with the one-shot Esc send (both happen on the SAME tick,
    # see orchestrator._check_stuck_tool_panes) — never True without an Esc
    # already having been sent for this episode.
    tool_stuck_escalated: bool = False
    # tool_stuck_esc_sent_ts: wall-clock the one-shot Esc was written, or 0.0.
    # Gates the TOOL_STUCK_ESC_GRACE_S wait before recommending a manual
    # close+respawn to Lead when the marker still hasn't cleared.
    tool_stuck_esc_sent_ts: float = 0.0
    # tool_stuck_close_recommended: True once Lead has already been told the
    # Esc recovery didn't clear it — stops that specific notice from
    # repeating every tick while still allowing a later natural recovery to
    # be reported (see the "not stuck any more" branch, which checks
    # tool_stuck_escalated, not this flag).
    tool_stuck_close_recommended: bool = False


@dataclass
class PaneRegistry:
    """Groups all 7 spawn-engine state dicts under one object.

    ``Orchestrator.__init__`` creates a single ``self._registry = PaneRegistry()``
    instead of 7 separate dict attributes.  Backward-compat properties on
    ``SpawnEngineMixin`` (``_pane_state``, ``_recent_exits``, …) delegate to the
    fields here so every existing access site works unchanged.

    Lifecycle notes (preserved from the original per-attribute comments):
    - ``pane_state``: popped atomically by close()/done(); NOT persisted across restart.
    - ``recent_exits``: NOT cleared by close() — persists so _do_respawn can find the
      cwd entry after close() fires during stuck-recover; only cleared by spawn().
    - ``pane_tokens``: entries removed when pane is closed; never written to disk.
    - ``spawn_in_progress``: True while a ConPTY session.spawn() is executing.
    - ``spawn_deferred``: per-(project::role) set; prevents duplicate QTimer callbacks.
    - ``spawn_queue``: FIFO — serialises ConPTY construction so only one runs at a time.
    - ``panes_by_project``: project-namespaced pane registry (multi-tab isolation).
    """

    pane_state: dict = field(default_factory=dict)
    recent_exits: dict = field(default_factory=dict)
    pane_tokens: dict = field(default_factory=dict)
    spawn_queue: collections.deque = field(default_factory=collections.deque)
    spawn_deferred: set = field(default_factory=set)
    spawn_in_progress: bool = False
    panes_by_project: dict = field(default_factory=dict)


def _teammate_disallowed_tools() -> list[str]:
    """Tools hard-blocked for teammate panes via claude ``--disallowedTools``.

    Pane-mode teammates still block ``Agent`` (Claude Code's subagent tool —
    renamed from ``Task`` upstream, #641; the CLI still honours the old name
    as an alias, so this is a spelling change, not a behaviour change) so they
    cannot create untracked invisible children. ``assign --mode
    subagent`` never enters this pane spawn path: the Lead's native child runs
    in the parent provider process and reports through ``subagent-done``
    instead. A subagent fan-out pane (``assign --shards N``, #641) lifts this
    per pane via `_fanout_tool_lists`, not here.

    Override or clear via ``TAKKUB_TEAMMATE_DISALLOWED_TOOLS`` (space/comma-
    separated tool names; empty string disables the block entirely). Only
    teammates are restricted — the Lead orchestrates via the ``takkub`` CLI, not
    the Agent tool, and is left unrestricted.
    """
    raw = os.environ.get("TAKKUB_TEAMMATE_DISALLOWED_TOOLS", "Agent").strip()
    return raw.replace(",", " ").split()


#: Claude Code's native subagent tool name (was ``Task`` before 2.1.x).
CLAUDE_SUBAGENT_TOOL = "Agent"


def _stamp_subagent_fanout_env(env: dict[str, str], subagent_fanout: int) -> None:
    """Stamp ``TAKKUB_SUBAGENT_FANOUT=N`` on a fan-out pane (#641); every
    other pane gets the key removed so a stale inherited value can't leak in
    from the cockpit's own environment."""
    from .shard_fanout import ENV_SUBAGENT_FANOUT

    if subagent_fanout > 0:
        env[ENV_SUBAGENT_FANOUT] = str(subagent_fanout)
    else:
        env.pop(ENV_SUBAGENT_FANOUT, None)


def _fanout_tool_lists(
    tools: list[str], disallowed: list[str], subagent_fanout: int
) -> tuple[list[str], list[str]]:
    """Adjust a teammate pane's ``--tools`` allowlist and ``--disallowedTools``
    deny list for a subagent fan-out pane (#641).

    ``subagent_fanout <= 0`` (every ordinary pane) returns both lists
    unchanged. A fan-out pane gets ``Agent`` appended to the allowlist (it is
    deliberately absent from ``TEAMMATE_DEFAULT_BUILTIN_TOOLS``) and removed
    from the deny list — the two places an ordinary pane is kept from
    spawning children. Pure so tests can pin it without a spawn.
    """
    if subagent_fanout <= 0:
        return tools, disallowed
    out_tools = list(tools)
    if out_tools and CLAUDE_SUBAGENT_TOOL not in out_tools:
        out_tools.append(CLAUDE_SUBAGENT_TOOL)
    out_disallowed = [t for t in disallowed if t not in {CLAUDE_SUBAGENT_TOOL, "Task"}]
    return out_tools, out_disallowed


def _skill_catalog_unused(env: dict, plugin_dir_argv: list[str]) -> bool:
    """#666: True when this pane demonstrably has NO skills to load — its
    (curated, #563/#580) ``CLAUDE_CONFIG_DIR`` has an empty/absent ``skills``
    dir AND no ``--plugin-dir`` is being passed (plugins can also ship
    skills). The ``Skill`` tool then carries a catalogue of nothing for
    +6.8k tokens of prompt (measured 2026-09-12), so the caller drops it.
    Anything uncertain (no config dir in env, unreadable dir) keeps the
    tool — dropping it wrongly would break real skill use."""
    if plugin_dir_argv:
        return False
    cfg = env.get("CLAUDE_CONFIG_DIR")
    if not cfg:
        return False
    skills_dir = pathlib.Path(cfg) / "skills"
    try:
        if not skills_dir.is_dir():
            return True
        return next(iter(skills_dir.iterdir()), None) is None
    except OSError:
        return False


def _teammate_builtin_tools() -> list[str]:
    """Tools allowlisted for teammate panes via provider's ``tools_flag`` (e.g. claude ``--tools``).

    Phase 1 (#581): removes unused built-in tool schemas from the system
    prompt. Measured ~4.9k cached tokens per turn with the current 27-name
    list (38,661 -> 33,780 on a `claude --print` probe), charged again on
    every turn because the system prompt sits in the cached prefix.

    Override or disable via ``TAKKUB_TEAMMATE_TOOLS`` (space/comma-separated tool names;
    empty string disables passing the flag entirely). Only teammates are restricted —
    the Lead is left unrestricted.
    """
    if "TAKKUB_TEAMMATE_TOOLS" in os.environ:
        raw = os.environ["TAKKUB_TEAMMATE_TOOLS"].strip()
        if not raw:
            return []
        return raw.replace(",", " ").split()
    from .provider_spec import TEAMMATE_DEFAULT_BUILTIN_TOOLS

    return list(TEAMMATE_DEFAULT_BUILTIN_TOOLS)


def _teammate_autocompact() -> int | None:
    """Token window after which a pane auto-compacts itself (#582).

    ``None`` -- the shipped default -- means the ``--autocompact`` flag is not
    passed at all, so every pane keeps the CLI's own 1M window. 2.1.2 shipped a
    200k window and it was reverted the same day: panes compacted constantly in
    every role and the interruptions made them unusable, with Lead explicitly
    told to run to 1M. See ``provider_spec.TEAMMATE_AUTOCOMPACT_TOKENS`` for the
    full history before changing this.

    Whatever the window is, this only moves WHEN the CLI's own compaction runs,
    never how it runs, so it is not the "cockpit injects /compact mid-task"
    design that `main_window._on_session_cap_exceeded` deliberately refuses.

    ``TAKKUB_AUTOCOMPACT`` opts a machine back in; empty (or an unparseable /
    out-of-range value) means "do not pass the flag", same as the default. The
    CLI accepts 100k-1M.
    """
    raw = os.environ.get("TAKKUB_AUTOCOMPACT")
    if raw is not None:
        raw = raw.strip()
        if not raw:
            return None
        try:
            value = int(raw)
        except ValueError:
            return None
        return value if 100_000 <= value <= 1_000_000 else None

    from .provider_spec import TEAMMATE_AUTOCOMPACT_TOKENS

    return TEAMMATE_AUTOCOMPACT_TOKENS


#: #1031: the Lead's fallback when nothing is configured — the newest Sonnet,
#: same generation as the role tier table in `orchestrator_text`.
_LEAD_FALLBACK_DEFAULT = "claude-sonnet-5-5"


def _resolve_fallback_model(env_var: str, default: str, main_model: str, env: dict) -> str:
    """The ``--fallback-model`` for a claude pane, or ``""`` for none (#1031).

    Precedence: the operator's env force (an explicitly empty value disables
    the fallback) > the provider's saved fallback (`takkub provider model
    claude --fallback …`) > *default*. A fallback equal to the pane's own
    model is dropped — falling back to the model that is overloaded does
    nothing.

    The defaults used to be hardcoded one generation behind
    (`claude-haiku-4-5`, `claude-sonnet-5`): a pane on Sonnet 5.5 was moved
    mid-task to Haiku 4.5 with a context window a fifth the size.
    """
    if env_var in os.environ:
        chosen = os.environ[env_var].strip()
    else:
        try:
            from .provider_models import fallback_for

            chosen = (fallback_for("claude") or default or "").strip()
        except Exception:
            chosen = (default or "").strip()
    chosen = _remap_pinned_model(chosen, env)
    if chosen and chosen == _remap_pinned_model((main_model or "").strip(), env):
        return ""
    return chosen


def _remap_pinned_model(model: str, env: dict[str, str]) -> str:
    """Translate a concrete ``claude-*`` model pin through the profile's remap.

    When a pane's Claude auth profile defines an ``ANTHROPIC_DEFAULT_<TIER>_MODEL``
    remap (proxy setups that only serve non-Anthropic model ids — e.g. a gateway
    exposing ``ocg/deepseek-v4-pro``), an explicit ``--model claude-sonnet-5``
    *bypasses* that remap: the remap only rewrites the bare ``sonnet``/``opus``/
    ``haiku`` tier alias, whereas a concrete id is sent verbatim. The proxy then
    sees a ``claude-*`` model, routes it to provider ``anthropic``, and — having
    no Anthropic credentials — returns ``404 model_not_found``. That killed every
    teammate pane (each pinned a tier model) while the Lead (no ``--model``,
    rides the alias) kept working.

    So classify the pinned model's tier by name and, if this pane's ``env`` (post
    ``apply_claude_auth_overrides``) carries the matching remap var, return the
    remapped value. With no remap present (the normal, non-proxy case) the pin is
    returned unchanged, so behavior is identical off-proxy.
    """
    if not model:
        return model
    lowered = model.lower()
    if "opus" in lowered:
        tier = "OPUS"
    elif "sonnet" in lowered:
        tier = "SONNET"
    elif "haiku" in lowered:
        tier = "HAIKU"
    else:
        # Already a proxy-native / non-Anthropic id (e.g. ocg/deepseek-v4-pro).
        return model
    remapped = env.get(f"ANTHROPIC_DEFAULT_{tier}_MODEL", "").strip()
    return remapped or model


class SpawnEngineMixin:
    """Pane registry and session spawn/lifecycle mixin.

    Mixed into ``Orchestrator(SpawnEngineMixin, ...)``.  All state lives in
    ``Orchestrator.__init__`` — this mixin only provides the methods that
    operate on that state.
    """

    # ── PaneRegistry backward-compat properties ──────────────────────────────
    # Delegate to self._registry so every existing access site
    # (self._pane_state[...], self._spawn_in_progress = True, …) works unchanged.
    # Setters handle all reassignment patterns found in spawn() and _ps().
    # If _registry doesn't exist yet (test fixtures using Orchestrator.__new__
    # without __init__), the setter creates it on first write.

    @property
    def _pane_state(self):  # type: ignore[override]
        return self._registry.pane_state

    @_pane_state.setter
    def _pane_state(self, v):
        try:
            self._registry.pane_state = v
        except (AttributeError, RuntimeError):
            object.__setattr__(self, "_registry", PaneRegistry())
            self._registry.pane_state = v

    @property
    def _recent_exits(self):  # type: ignore[override]
        return self._registry.recent_exits

    @_recent_exits.setter
    def _recent_exits(self, v):
        try:
            self._registry.recent_exits = v
        except (AttributeError, RuntimeError):
            object.__setattr__(self, "_registry", PaneRegistry())
            self._registry.recent_exits = v

    @property
    def _pane_tokens(self):  # type: ignore[override]
        return self._registry.pane_tokens

    @_pane_tokens.setter
    def _pane_tokens(self, v):
        try:
            self._registry.pane_tokens = v
        except (AttributeError, RuntimeError):
            object.__setattr__(self, "_registry", PaneRegistry())
            self._registry.pane_tokens = v

    @property
    def _spawn_queue(self):  # type: ignore[override]
        return self._registry.spawn_queue

    @_spawn_queue.setter
    def _spawn_queue(self, v):
        try:
            self._registry.spawn_queue = v
        except (AttributeError, RuntimeError):
            object.__setattr__(self, "_registry", PaneRegistry())
            self._registry.spawn_queue = v

    @property
    def _spawn_deferred(self):  # type: ignore[override]
        return self._registry.spawn_deferred

    @_spawn_deferred.setter
    def _spawn_deferred(self, v):
        try:
            self._registry.spawn_deferred = v
        except (AttributeError, RuntimeError):
            object.__setattr__(self, "_registry", PaneRegistry())
            self._registry.spawn_deferred = v

    @property
    def _spawn_in_progress(self):  # type: ignore[override]
        return self._registry.spawn_in_progress

    @_spawn_in_progress.setter
    def _spawn_in_progress(self, v):
        try:
            self._registry.spawn_in_progress = v
        except (AttributeError, RuntimeError):
            object.__setattr__(self, "_registry", PaneRegistry())
            self._registry.spawn_in_progress = v

    @property
    def _panes_by_project(self):  # type: ignore[override]
        return self._registry.panes_by_project

    @_panes_by_project.setter
    def _panes_by_project(self, v):
        try:
            self._registry.panes_by_project = v
        except (AttributeError, RuntimeError):
            object.__setattr__(self, "_registry", PaneRegistry())
            self._registry.panes_by_project = v

    # ──────────────────────────────────────────────────────────────
    # per-pane state helpers
    # ──────────────────────────────────────────────────────────────
    def _ps(self, key: str) -> PaneState:
        """Get-or-create the PaneState for *key* (``"{project}::{role}"``).

        Callers that only need to *read* without creating an entry should use
        ``self._pane_state.get(key)`` and guard against None.

        Lazily initialises ``_registry`` (and thus ``_pane_state``) so test
        fixtures that create a bare ``Orchestrator.__new__`` instance without
        running ``__init__`` still work.
        """
        try:
            d = self._pane_state
        except (AttributeError, RuntimeError):
            d = {}
            self._pane_state = d  # setter creates _registry on first write
        try:
            return d[key]
        except KeyError:
            ps = PaneState()
            d[key] = ps
            return ps

    def _resolve_teammate_memory(
        self,
        project_ns: str,
        base_role: str,
        spawn_cwd: str,
        role_name: str,
        provider: str,
    ) -> tuple[pathlib.Path | None, pathlib.Path | None]:
        """(project MEMORY.md, this role's learned-notes file) for a
        non-claude teammate (#690), either may be None.

        Never raises — a memory lookup must not block a spawn — but a failure
        is logged as a `provider_capability_fallback` rather than swallowed:
        the whole point of #690 was a gap nobody could see.
        """
        mem_path: pathlib.Path | None = None
        role_mem: pathlib.Path | None = None
        try:
            mem_path = _resolve_project_memory(
                lead_cwd(project_ns) or spawn_cwd, project_ns=project_ns
            )
        except Exception:
            _log.exception("could not resolve project memory for %s (%s)", base_role, provider)
        try:
            from .role_memory import ensure_role_memory

            role_mem = ensure_role_memory(project_ns, base_role)
        except Exception:
            _log.exception("could not prepare role memory for %s (%s)", base_role, provider)
        if role_mem is None:
            # Same live-namespace lookup spawn() itself uses, so one patch of
            # `agent_takkub.orchestrator._log_event` sees every event here.
            _from_orch("_log_event")(
                "provider_capability_fallback",
                role=role_name,
                project=project_ns,
                provider=provider,
                capability="role_memory",
                state="missing",
                fallback="none",
            )
        return mem_path, role_mem

    # ──────────────────────────────────────────────────────────────
    # registration (main_window builds panes and registers them)
    # ──────────────────────────────────────────────────────────────
    def register_pane(self, pane: AgentPane | HeadlessPane, project: str | None = None) -> None:
        self._project_panes(project)[pane.role.name] = pane
        if pane.role.name == LEAD.name:
            # #1015: when this project's session began in this cockpit run —
            # compose auto-down only stops stacks that came up after it.
            self.__dict__.setdefault("_project_session_start", {}).setdefault(
                self._resolve_project(project), time.time()
            )
        pane.spawnRequested.connect(self._on_pane_spawn_clicked)
        pane.closeRequested.connect(self._on_pane_close_clicked)
        pane.inputBytes.connect(self._on_pane_input)
        # #365 phase 2: HeadlessPane has no terminal/editor affordance, so
        # this signal only exists on the real (display-backed) AgentPane.
        open_editor_signal = getattr(pane, "openInEditorRequested", None)
        if open_editor_signal is not None:
            open_editor_signal.connect(
                lambda path, proj=self._resolve_project(project): (
                    self.openFileInEditorRequested.emit(proj, path)
                )
            )
        # Display-backed panes own the Claude JSONL poller and expose the
        # edge-triggered cap signal. HeadlessPane intentionally has no poller
        # yet, so capability-check the signal instead of inventing usage.
        cap_signal = getattr(pane, "sessionCapExceeded", None)
        if cap_signal is not None:
            cap_signal.connect(
                lambda prompt, threshold, p=pane: self._on_session_cap_exceeded(
                    p, prompt, threshold
                )
            )
        self.statusChanged.emit()

    def unregister_pane(
        self, role_name: str, project: str | None = None, force: bool = False
    ) -> None:
        # registry never wipes Lead unless cockpit tearing down (tab close → force=True)
        if role_name == LEAD.name and not force:
            _log_event("unregister_pane_lead_refused")
            return
        # no paneClosed signal — caller (_remove_teammate_pane / tab close) coordinates UI removal
        pane = self._project_panes(project).pop(role_name, None)
        if pane is None:
            return
        if pane.session is not None:
            pane.session.terminate()
        self.statusChanged.emit()

    # ──────────────────────────────────────────────────────────────
    # spawn-gate helpers (injected predicate + deferred retry)
    # ──────────────────────────────────────────────────────────────

    def set_spawn_guard(self, pred: Callable[[], bool] | None) -> None:
        """Inject the Qt modal/popup predicate from main_window.

        pred() == True  → ConPTY spawn is unsafe (modal or popup active).
        Pass None to disable the guard (tests, headless).
        """
        self._spawn_gate_pred = pred  # type: ignore[assignment]

    def _is_spawn_blocked(self) -> bool:
        """3-layer gate: True when ConPTY spawn is unsafe right now."""
        from .spawn_gate import is_spawn_blocked

        return is_spawn_blocked(getattr(self, "_spawn_gate_pred", None))

    def spawn_block_reason(self) -> str:
        """#1066: why spawns are parked right now ("" when the gate is clear)."""
        from .spawn_gate import describe_spawn_block

        return describe_spawn_block(getattr(self, "_spawn_gate_pred", None))

    def _preserve_pending_spawn_initial_task(self, role_name: str, project_ns: str) -> None:
        """Keep an accepted one-shot payload pending across queue callbacks.

        The payload deliberately lives on ``PaneState`` rather than in a timer
        closure or FIFO tuple.  Normal ``spawn()`` entry changes ``requested``
        to ``pending`` before either gate/FIFO early return; accepting
        ``requested`` here as well makes retry/drain robust to a callback queued
        by an older caller that did not pass through that transition.
        """
        ps = getattr(self, "_pane_state", {}).get(_exit_key(project_ns, role_name))
        if (
            ps is not None
            and ps.spawn_initial_task is not None
            and ps.spawn_initial_task_state in {"requested", "pending"}
        ):
            ps.spawn_initial_task_state = "pending"

    def _fire_parked_respawn_replay(
        self, project_ns: str, role_name: str, *, resumed: bool, from_auto_respawn: bool
    ) -> None:
        """Settle the replay an auto-respawn parked because its spawn() was
        deferred/queued (PaneState.respawn_replay_task). Runs at the attach
        site — the first point `resumed` is known for the session that
        actually came up. A spawn that is not the auto-respawn's own retry
        (manual spawn, fresh assign) supersedes the dead session's task, so
        the parked replay is dropped rather than pasted into it."""
        ps = getattr(self, "_pane_state", {}).get(_exit_key(project_ns, role_name))
        if ps is None or ps.respawn_replay_task is None:
            return
        task, nudge = ps.respawn_replay_task, ps.respawn_replay_nudge
        ps.respawn_replay_task = None
        ps.respawn_replay_nudge = None
        if not from_auto_respawn:
            _log_event(
                "auto_respawn_replay_dropped",
                role=role_name,
                project=project_ns,
                reason="superseded_by_manual_spawn",
            )
            return
        payload = nudge if resumed else task
        _log_event(
            "auto_respawn_replay",
            role=role_name,
            project=project_ns,
            resumed=resumed,
            task_preview=(payload or "")[:120],
        )
        if not payload:
            return
        # Called from inside the spawn try-block: a delivery error must not
        # be misread as a failed native spawn (which tears the session down).
        try:
            self._send_when_ready(role_name, payload, project=project_ns)
        except Exception as e:
            _log_event(
                "auto_respawn_replay_failed",
                role=role_name,
                project=project_ns,
                err=f"{type(e).__name__}: {e}",
            )

    def _retry_deferred_spawn(
        self,
        role_name: str,
        cwd: str | None,
        project: str | None,
        _from_auto_respawn: bool,
        _shard_total: int,
        resume_uuid: str | None = None,
    ) -> None:
        """QTimer callback: re-evaluate gate and spawn when safe, or re-defer."""
        project_ns = self._resolve_project(project)
        deferred_key = f"{project_ns}::{role_name}"
        _deferred = getattr(self, "_spawn_deferred", None)
        if _deferred is not None:
            _deferred.discard(deferred_key)

        def _end_block_episode() -> None:
            # Every exit that is not "still blocked" ends the episode (#1066):
            # a key left behind made the next episode notify at once with a
            # stale age, or never again once its flag was already set.
            _bts2: dict | None = getattr(self, "_spawn_blocked_first_ts", None)  # type: ignore[assignment]
            if _bts2 is not None:
                _bts2.pop(deferred_key, None)
            self.__dict__.get("_spawn_block_since", {}).pop(deferred_key, None)

        pane = self._project_panes(project_ns).get(role_name)
        if pane is not None and pane.session is not None and pane.session.is_alive:
            _end_block_episode()
            _log_event("spawn_deferred_already_alive", role=role_name, project=project_ns)
            return
        if pane is None:
            _end_block_episode()
            _log_event("spawn_deferred_pane_gone", role=role_name, project=project_ns)
            return
        self._preserve_pending_spawn_initial_task(role_name, project_ns)

        if self._is_spawn_blocked():
            if _deferred is not None:
                _deferred.add(deferred_key)
            # Dedup: log once per episode, then every SPAWN_BLOCK_WARN_AFTER_S (#64).
            _now = time.time()
            _bts: dict = getattr(self, "_spawn_blocked_first_ts", None)  # type: ignore[assignment]
            if _bts is None:
                _bts = {}
                self._spawn_blocked_first_ts = _bts
            if deferred_key not in _bts or (_now - _bts[deferred_key]) >= SPAWN_BLOCK_WARN_AFTER_S:
                _log_event("spawn_still_blocked", role=role_name, project=project_ns)
                _bts[deferred_key] = _now
            # #1066: a parked spawn used to stay silent forever (30+ min with a
            # dialog left open). Tell Lead once per episode, with the cause.
            _since: dict = self.__dict__.setdefault("_spawn_block_since", {})
            _first = _since.setdefault(deferred_key, [_now, False])
            _notify = getattr(self, "_notify_lead", None)
            if not _first[1] and _now - _first[0] >= SPAWN_BLOCK_NOTIFY_AFTER_S and _notify:
                _first[1] = True
                reason = SpawnEngineMixin.spawn_block_reason(self) or "spawn gate ปิดอยู่"
                _log_event("spawn_blocked_notified", role=role_name, project=project_ns)
                _notify(
                    project_ns,
                    f"⚠️ [spawn-blocked] pane {role_name} ยังไม่เปิดมา "
                    f"{int(_now - _first[0])}s — {reason} · งานยังรอคิวอยู่ "
                    "จะ spawn เองทันทีที่ปิด",
                    from_role=role_name,
                    note="spawn_blocked",
                    kind="spawn-blocked",
                )
            QTimer.singleShot(
                50,
                lambda r=role_name, c=cwd, p=project, a=_from_auto_respawn, s=_shard_total, u=resume_uuid: (
                    self._retry_deferred_spawn(r, c, p, a, s, u)
                ),
            )
            return

        # Gate cleared: clear the block-episode tracker for this key.
        _end_block_episode()

        # Gate cleared: wait ~35 ms (1 event-loop turn) then re-check to
        # close the check-to-call race, then re-enter spawn() which verifies once more.
        QTimer.singleShot(
            35,
            lambda r=role_name, c=cwd, p=project, a=_from_auto_respawn, s=_shard_total, u=resume_uuid: (
                self.spawn(r, cwd=c, project=p, _from_auto_respawn=a, _shard_total=s, resume_uuid=u)
            ),
        )

    def _drain_spawn_queue(self) -> None:
        """Pop and schedule the next queued spawn after the current one finishes."""
        _queue = getattr(self, "_spawn_queue", None)
        if not _queue:
            return
        # Tolerate a legacy 5-item entry (no resume_uuid) — some call sites /
        # tests still push the pre-W3 shape.
        item = _queue.popleft()
        resume_uuid = item[5] if len(item) > 5 else None
        role, cwd, project, from_auto_respawn, shard_total = item[:5]
        project_ns = self._resolve_project(project)
        pane = self._project_panes(project_ns).get(role)
        if pane is not None and pane.session is not None and pane.session.is_alive:
            self._drain_spawn_queue()
            return
        self._preserve_pending_spawn_initial_task(role, project_ns)
        _log_event("spawn_queue_drain", role=role, project=project_ns)
        QTimer.singleShot(
            0,
            lambda r=role, c=cwd, p=project, a=from_auto_respawn, s=shard_total, u=resume_uuid: (
                self.spawn(r, cwd=c, project=p, _from_auto_respawn=a, _shard_total=s, resume_uuid=u)
            ),
        )

    def _check_spawn_queue_stuck(self, now: float) -> None:
        """Escape hatch for the spawn FIFO queue (#139/#140).

        Called from the idle watchdog's 5 s tick (see
        Orchestrator._check_idle_teammates) so a wedged arbiter is detected
        even without another spawn() call arriving to trip over it. Since
        pty_session.PTY_SPAWN_TIMEOUT_SEC already bounds the native call every
        spawn goes through, ``_spawn_in_progress`` should never legitimately
        stay True anywhere close to SPAWN_QUEUE_STUCK_SEC — reaching it means
        something outside that bounded call is wedged (or, defensively, a
        future code path that doesn't go through it). Forcing the arbiter
        open is safe either way: it's a no-op if `_spawn_in_progress` already
        cleared on its own, and unwedges the queue if it didn't.

        Only inspects the head of the queue — one stuck item implies every
        item behind it is equally starved, so a single check per tick is
        enough; draining re-queues the rest to run (or re-queue again) below.
        """
        _queue = getattr(self, "_spawn_queue", None)
        if not _queue:
            return
        head = _queue[0]
        enqueued_ts = head[6] if len(head) > 6 else None
        if enqueued_ts is None:
            return
        age = now - enqueued_ts
        if age < SPAWN_QUEUE_STUCK_SEC:
            return
        role_name, _cwd, project, _from_auto_respawn, _shard_total = head[:5]
        project_ns = self._resolve_project(project)
        _log_event(
            "spawn_queue_stuck",
            role=role_name,
            project=project_ns,
            age_sec=round(age, 1),
            queue_len=len(_queue),
        )
        # Whatever held the arbiter is wedged well past its own bound —
        # release it by hand so this item (and everything queued behind it)
        # isn't stuck forever.
        self._spawn_in_progress = False
        warn = getattr(self, "_warn_lead_spawn_stuck", None)
        if warn is not None:
            try:
                warn(role_name, project, age)
            except Exception:
                pass
        self._drain_spawn_queue()

    # ──────────────────────────────────────────────────────────────
    # Tier 2 final re-sample gate helpers
    # ──────────────────────────────────────────────────────────────

    def _final_gate_clear(self) -> bool:
        """Tight TOCTOU re-sample: True when InSendMessageEx stays clear for
        _TOCTOU_RESAMPLE_N consecutive synchronous reads in the same callback.

        Call immediately before session.spawn() (after all env/argv/transcript
        setup) and only proceed with the native call when this returns True.
        No yield, no QTimer, no processEvents between the check and the call.
        """
        from .spawn_gate import is_in_send_stable

        return is_in_send_stable(_TOCTOU_RESAMPLE_N)

    def _toctou_redefer(
        self,
        role_name: str,
        cwd: str | None,
        project: str | None,
        project_ns: str,
        _from_auto_respawn: bool,
        _shard_total: int,
        pane_tok: str | None = None,
        resume_uuid: str | None = None,
    ) -> None:
        """Clean re-defer after Tier 2 final-gate failure.

        Revokes the pane token so it cannot be used by the abandoned attempt,
        re-adds the role to _spawn_deferred, and schedules _retry_deferred_spawn.
        _spawn_in_progress is reset by the calling try/finally block.
        """
        if pane_tok is not None:
            getattr(self, "_pane_tokens", {}).pop(pane_tok, None)
        _deferred = getattr(self, "_spawn_deferred", None)
        if _deferred is None:
            self._spawn_deferred = _deferred = set()
        _dk = f"{project_ns}::{role_name}"
        _deferred.add(_dk)
        _log_event(
            "spawn_toctou_redeferred",
            role=role_name,
            project=project_ns,
        )
        QTimer.singleShot(
            50,
            lambda r=role_name, c=cwd, p=project, a=_from_auto_respawn, s=_shard_total, u=resume_uuid: (
                self._retry_deferred_spawn(r, c, p, a, s, u)
            ),
        )

    def _session_held_by_other_slot(self, key: str, session_id: str) -> bool:
        """#983: True when another pane slot (any project) has *session_id* as
        its own conversation. Auto-resuming it would put this pane inside a
        sibling's thread — codex shows "open in another app" while the sibling
        lives, and once it closes the pane silently inherits its history."""
        if not session_id:
            return False
        for other_key, ps in getattr(self, "_pane_state", {}).items():
            if other_key != key and getattr(ps, "session_uuid", None) == session_id:
                _log_event("auto_resume_skipped_foreign_session", key=key, held_by=other_key)
                return True
        return False

    # ──────────────────────────────────────────────────────────────
    # high-level operations
    # ──────────────────────────────────────────────────────────────
    def _mint_pane_token(self, env: dict, project_ns: str, role_name: str) -> str:
        """Mint a fresh per-pane auth token for ``(project_ns, role_name)``.

        Revokes any prior token for the same pair that is NOT bound to a
        still-alive session (#594/#M5-24 follow-up) — a token left over from
        a crashed or never-bound spawn must not keep working, but a token
        already bound to a live session (the successor side of a replacement
        spawn's mint-before-bind race, #594) must survive. Session teardown
        separately revokes exactly that session's own token via
        `_revoke_session_tokens`. Registers the new token and stamps it into
        ``env["TAKKUB_PANE_TOKEN"]``. Returns the token; callers keep it to
        revoke explicitly if the spawn then fails. M5#24: this minting
        boilerplate was copy-pasted across all four provider branches of spawn().

        Also stamps ``_pane_token_minted_at[tok]`` (#315) — a plain, unpersisted
        dict, deliberately NOT routed through the same ``_registry``-backed
        property as ``_pane_tokens``: it's soft heuristic metadata for
        `_provenance_stale`'s respawn-vs-queued-time comparison, not auth
        state, so it doesn't need to survive a restart or be revoked in lock
        step with the token itself — a few stray floats for long-revoked
        tokens are harmless and get GC'd with the whole orchestrator anyway.
        """
        if not hasattr(self, "_pane_tokens"):
            self._pane_tokens: dict[str, tuple[str, str]] = {}
        if not hasattr(self, "_pane_token_minted_at"):
            self._pane_token_minted_at: dict[str, float] = {}
        if not hasattr(self, "_retired_pane_tokens"):
            self._retired_pane_tokens = {}
        bindings = getattr(self, "_pane_token_sessions", {})
        for old_tok, identity in list(self._pane_tokens.items()):
            if identity != (project_ns, role_name):
                continue
            bound_session = bindings.get(old_tok)
            if bound_session is not None and bound_session.is_alive:
                continue
            self._retired_pane_tokens[old_tok] = self._pane_tokens.pop(old_tok)
            bindings.pop(old_tok, None)
        while len(self._retired_pane_tokens) > 256:
            self._retired_pane_tokens.pop(next(iter(self._retired_pane_tokens)))
        tok = secrets.token_urlsafe(32)
        self._pane_tokens[tok] = (project_ns, role_name)
        self._pane_token_minted_at[tok] = time.time()
        env["TAKKUB_PANE_TOKEN"] = tok
        return tok

    def _bind_pane_token(self, token: str | None, session) -> None:
        if token:
            if not hasattr(self, "_pane_token_sessions"):
                self._pane_token_sessions = {}
            self._pane_token_sessions[token] = session

    def _revoke_session_tokens(self, project: str, role: str, session) -> None:
        """Revoke by object identity; a role slot can already hold its successor."""
        bindings = getattr(self, "_pane_token_sessions", {})
        tokens = getattr(self, "_pane_tokens", {})
        if not hasattr(self, "_retired_pane_tokens"):
            self._retired_pane_tokens = {}
        for token, identity in list(tokens.items()):
            # A token with no recorded session binding has no living owner
            # to protect — revoke it on any exit of its (project, role) slot
            # rather than only a session-identity match (2026-09-15 batch
            # review L1: mint-without-bind left it un-revocable forever).
            if identity == (project, role) and (
                token not in bindings or bindings.get(token) is session
            ):
                self._retired_pane_tokens[token] = tokens.pop(token)
                bindings.pop(token, None)
        # Retired credentials may only send a recovery message to Lead.
        while len(self._retired_pane_tokens) > 256:
            self._retired_pane_tokens.pop(next(iter(self._retired_pane_tokens)))

    def _current_pane_identity(self, project_ns: str, role_name: str) -> str | None:
        """Return the auth token currently minted for ``(project_ns, role_name)``,
        or None if no live pane is registered under that role right now.

        This is the same token `_mint_pane_token` stamps into a fresh pane's
        env and revokes on the pane's next respawn — so it doubles as a
        spawn-instance identity: two calls returning different (non-None)
        values mean the role slot was respawned in between. Used to detect a
        done-report that was queued while one pane instance was alive but is
        only delivered after a later instance took over the same role name
        (#228 — phantom done reports attributed to the wrong pane instance).
        """
        for tok, (p, r) in reversed(list(getattr(self, "_pane_tokens", {}).items())):
            if p == project_ns and r == role_name:
                return tok
        return None

    def _current_pane_mint_ts(self, project_ns: str, role_name: str) -> float | None:
        """When the CURRENT live token for ``(project_ns, role_name)`` was
        minted, or None if there is no live pane or no record of its mint
        time (#315 — legacy/test-constructed ``_pane_tokens`` entries that
        never went through `_mint_pane_token`)."""
        tok = self._current_pane_identity(project_ns, role_name)
        if tok is None:
            return None
        return getattr(self, "_pane_token_minted_at", {}).get(tok)

    def _finish_spawn_initial_task(
        self,
        role_name: str,
        project_ns: str,
        *,
        preloaded: bool,
        resumed: bool = False,
    ) -> None:
        """Finalize a one-shot task accepted by this native spawn.

        A resumed conversation may keep its original system prompt even when
        the new process was launched with a new append-system-prompt file.
        Deliver the new task through the verified paste path in that case;
        a tiny trigger would leave the pane looking at its old task (#769).

        A successful system-prompt preload needs only a tiny turn-start trigger,
        never the task body or pointer. If the prompt file could not be
        prepared, or the effective provider changed while a spawn was deferred,
        deliver the already-created handoff pointer through the established
        ready-polling path instead. Clearing the payload here prevents a later
        manual respawn from seeing a stale task.
        """
        ps = self._ps(_exit_key(project_ns, role_name))
        if ps.spawn_initial_task_state != "pending":
            return
        fallback = ps.spawn_initial_task_fallback
        ps.spawn_initial_task = None
        ps.spawn_initial_task_fallback = None
        ps.spawn_initial_prompt_file = None
        if preloaded and not resumed:
            ps.spawn_initial_task_state = "delivered"
            _log_event(
                "spawn_initial_task_preloaded",
                role=role_name,
                project=project_ns,
            )
            # A system-prompt block supplies context but does not itself create
            # a user turn. Submit one tiny trigger so the first inference acts
            # on the task directly instead of spending a round-trip deciding
            # to read the handoff file.
            #
            # #134: production disables automated repaste globally. The trigger is short, single-line,
            # and never bracket-pasted (below BRACKETED_PASTE_THRESHOLD), so
            # a "ready + empty box" verify reading is genuinely ambiguous
            # between "already submitted" and "still sitting unsent" (no
            # placeholder / no is_at_ready_prompt() busy transition to
            # disambiguate on) — trusting it enough to repaste risked writing
            # a second copy straight after the first with no separator
            # (observed: the trigger doubled and got submitted as one garbled
            # turn). A genuinely lost trigger still recovers: the pane sits
            # at ready with the preloaded system prompt and an empty
            # composer, which the idle watchdog's `[auto-reminder]` nudge
            # (IDLE_REMINDER_TEXT) picks up.
            trigger = _CURRENT_TASK_TRIGGER
            self._send_when_ready_no_repaste(role_name, trigger, project=project_ns)
            return
        ps.spawn_initial_task_state = "fallback"
        _log_event(
            "spawn_initial_task_pointer_fallback",
            role=role_name,
            project=project_ns,
            reason="resumed-session" if resumed else "fallback-after-fail",
        )
        if fallback:
            self._send_when_ready_no_repaste(role_name, fallback, project=project_ns)

    def _launch_session(
        self,
        *,
        pane,
        role_name: str,
        project_ns: str,
        spawn_cwd: str,
        argv: list[str],
        env: dict,
        pane_tok: str,
        label: str,
        cwd: str | None,
        project: str | None,
        _from_auto_respawn: bool,
        _shard_total: int,
        codex_exit: bool = False,
        auto_trust: bool = False,
        auto_trust_wait_ms: int = 30_000,
        resume_uuid: str | None = None,
        paste_chunking: tuple[int, int] = (0, 0),
    ) -> tuple[bool, str]:
        """Common ConPTY launch tail for the non-claude spawn branches (shell,
        gemini, codex). Creates the PtySession, runs the final TOCTOU re-sample
        gate, does the native spawn under the _spawn_in_progress arbiter, attaches
        the pane, wires the exit handler, clears recent-exit state, and returns
        spawn()'s (ok, msg). M5#23: was copy-pasted ~50 lines x3 with real drift —
        the divergences are now explicit params:

          codex_exit : stamp ``codex_spawn_ts`` + wire ``_on_codex_exit`` (codex
                       early-crash detection) instead of the stale-guarded
                       ``_on_session_exit`` used by shell/gemini.
          auto_trust : call ``_auto_trust`` after attach (gemini/codex; NOT shell).
          auto_trust_wait_ms : how long ``_auto_trust`` keeps polling for the
                       modal (#186) — pass the provider's own cold-boot
                       allowance (``spec.ready_wait_ms``) so a slow-booting
                       provider's trust prompt isn't missed by a watcher that
                       already gave up.

        The claude branch is intentionally NOT routed through here — it adds
        resume / session-uuid / MCP wiring and stays inline.
        """
        PtySession = _from_orch("PtySession")
        _build_pane_env = _from_orch("_build_pane_env")
        _build_transcript_path = _from_orch("_build_transcript_path")
        session = PtySession(cols=_PANE_COLS, rows=_PANE_ROWS, parent=self)
        self._bind_pane_token(pane_tok, session)
        if paste_chunking and paste_chunking[0] > 0:
            # #424: provider-specific paste chunking (codex today).
            session.set_paste_chunking(*paste_chunking)
        _t_path = _build_transcript_path(project_ns, role_name)
        pane._transcript_path = _t_path
        self._spawn_in_progress = True
        try:
            # Tier 2 final re-sample: check InSendMessageEx immediately before the
            # native ConPTY call to narrow the TOCTOU window.
            if not self._final_gate_clear():
                session.setParent(None)
                session.deleteLater()
                # resume_uuid omitted (defaults None) if not passed.
                # Only providers with supports_resume=True carry it here.
                self._toctou_redefer(
                    role_name,
                    cwd,
                    project,
                    project_ns,
                    _from_auto_respawn,
                    _shard_total,
                    pane_tok=pane_tok,
                )
                return True, f"{role_name} spawn deferred (final re-sample blocked)"
            _t0 = time.time()
            share_takkub_env_with_wsl(env)  # #716: codex→bash→WSL keeps pane identity
            session.spawn(argv=argv, cwd=spawn_cwd, env=env, transcript_path=_t_path)
            _log_spawn_native_ms(
                _log_event,
                role=role_name,
                project=project_ns,
                ms=int((time.time() - _t0) * 1000),
            )
            pane.attach_session(session, cwd=spawn_cwd, provider_name=label)
            if label == "opencode":
                # OpenCode can keep a live PTY while rendering no TUI at all
                # on macOS. Make that state visible in the pane instead of
                # leaving a silent blank screen indefinitely (#758).
                def _warn_blank_opencode() -> None:
                    if pane.session is not session or not session.is_alive:
                        return
                    if session.first_content_ts() is not None:
                        return
                    pane.set_state(
                        "active",
                        note="OpenCode ไม่แสดงผล 45 วินาที — ลอง opencode --pure และตรวจ log",
                    )
                    _log_event(
                        "opencode_blank_startup",
                        role=role_name,
                        project=project_ns,
                        transcript=_t_path,
                    )
                    self.statusChanged.emit()

                QTimer.singleShot(45_000, _warn_blank_opencode)
            _ekey = _exit_key(project_ns, role_name)
            self._ps(_ekey).corrupt_spawn_retries = 0
            # Record if this spawn used resume (important for auto-respawn logic).
            self._ps(_ekey).last_spawn_resumed = bool(resume_uuid)
            if resume_uuid:
                self._ps(_ekey).session_uuid = resume_uuid
                self._ps(_ekey).session_uuid_cwd = spawn_cwd
            else:
                self._ps(_ekey).session_uuid = None
                self._ps(_ekey).session_uuid_cwd = ""
                getattr(self, "_recent_exits", {}).pop(_ekey, None)
            self._ps(_ekey).session_provider = label
            self._fire_parked_respawn_replay(
                project_ns,
                role_name,
                resumed=bool(resume_uuid),
                from_auto_respawn=_from_auto_respawn,
            )
            _sess = session
            # #540: staleness is decided by the pane's OWN session generation
            # (bumped only by attach_session), captured right now — NOT by
            # `pane.session is _sess`. AgentPane/HeadlessPane's own exit
            # handler is connected earlier (inside attach_session above) and
            # always runs first, nulling `pane.session` via detach_session()
            # on EVERY exit, a genuinely stale one (session already replaced)
            # or not. A `pane.session is _sess` check therefore read every
            # ordinary exit as stale too — including a cold-spawn pane that
            # dies right after its banner, before anything ever replaced its
            # session — so auto-respawn and the unexpected-exit notice
            # silently never fired and an in-flight delivery just sat until
            # the stale-reap TTL cancelled it with no retry (issue #540).
            _pane_gen = pane._session_generation
            if codex_exit:
                self._ps(_ekey).codex_spawn_ts = time.time()
                session.processExited.connect(
                    lambda code, r=role_name, c=spawn_cwd, p=project_ns, sess=_sess, g=_pane_gen: (
                        self._on_codex_exit(code, r, c, p, sess, g)
                    )
                )
            else:
                session.processExited.connect(
                    lambda code, r=role_name, c=spawn_cwd, p=project_ns, s=_sess, g=_pane_gen: (
                        self._on_session_exit(r, c, p, session=s, exit_code=code)
                        if (pp := self._panes_by_project.get(p, {}).get(r)) is not None
                        and getattr(pp, "_session_generation", None) == g
                        else None
                    )
                )
            if _ekey in self._recent_exits:
                del self._recent_exits[_ekey]
            if auto_trust:
                self._auto_trust(role_name, project=project_ns, max_ms=auto_trust_wait_ms)
            # Non-Claude providers currently have no file-backed append-system-
            # prompt capability. This is normally a no-op because assign() keeps
            # them on pointer delivery; it only fires if the provider changed
            # while a Claude-capable spawn was deferred.
            self._finish_spawn_initial_task(role_name, project_ns, preloaded=False)
            self.statusChanged.emit()
            # #558: this tail (shell/gemini/codex/...) used to skip the
            # `takkub send` no-pane flush that the claude branch does below
            # (see the matching block near the end of `spawn()`'s claude
            # path) — a bare `takkub spawn` for a non-claude role left any
            # message queued while it had no pane stuck "will be delivered
            # as soon as it spawns" forever, since nothing ever scheduled
            # the actual flush. `takkub assign` never hit this because it
            # dispatches its own task text directly instead of relying on
            # the queued-message path.
            try:
                from . import role_messages

                _runtime_dir = _from_orch("RUNTIME_DIR")
                pending, _expired = role_messages.queued_no_pane_for_role(
                    _runtime_dir, project_ns, role_name
                )
                if pending:
                    QTimer.singleShot(
                        5_000,
                        lambda p=project_ns, r=role_name: self._flush_queued_no_pane_messages(p, r),
                    )
            except Exception:
                pass
            _log_event("spawn", role=role_name, cwd=spawn_cwd, resumed=bool(resume_uuid))
            return True, f"{label} spawned in {spawn_cwd}"
        except SpawnTargetCorrupt as e:
            # #313: the resolved spawn target failed its pre-flight header
            # check — most commonly an npm self-update rewriting the binary
            # mid-spawn. That write finishes in seconds, so retry with a
            # short capped backoff through the existing deferred-spawn queue
            # instead of failing the pane outright; only fall through to the
            # normal failure path once retries are exhausted.
            try:
                session.setParent(None)
                session.deleteLater()
            except Exception:
                pass
            _ps_corrupt = self._ps(_exit_key(project_ns, role_name))
            _ps_corrupt.corrupt_spawn_retries += 1
            if (
                not getattr(e, "permanent", False)
                and _ps_corrupt.corrupt_spawn_retries <= _CORRUPT_SPAWN_MAX_RETRIES
            ):
                delay_ms = _CORRUPT_SPAWN_BACKOFF_MS * _ps_corrupt.corrupt_spawn_retries
                _log_event(
                    "spawn_target_corrupt_retry",
                    role=role_name,
                    project=project_ns,
                    attempt=_ps_corrupt.corrupt_spawn_retries,
                    delay_ms=delay_ms,
                )
                self._pane_tokens.pop(pane_tok, None)
                _deferred = getattr(self, "_spawn_deferred", None)
                if _deferred is None:
                    self._spawn_deferred = _deferred = set()
                _deferred.add(f"{project_ns}::{role_name}")
                QTimer.singleShot(
                    delay_ms,
                    lambda r=role_name, c=cwd, p=project, a=_from_auto_respawn, s=_shard_total, u=resume_uuid: (
                        self._retry_deferred_spawn(r, c, p, a, s, u)
                    ),
                )
                return (
                    True,
                    f"{role_name} spawn deferred (target failed pre-flight check, retrying)",
                )
            _log_event(
                "spawn_native_failed",
                role=role_name,
                project=project_ns,
                ms=int((time.time() - _t0) * 1000) if "_t0" in locals() else None,
                err=f"{type(e).__name__}: {e}",
            )
            self._pane_tokens.pop(pane_tok, None)
            return (
                False,
                f"failed to spawn {label}: {e} (gave up after {_CORRUPT_SPAWN_MAX_RETRIES} retries)",
            )
        except Exception as e:
            # #139: make a native-spawn failure's actual elapsed time visible
            # even though it never reached the success log line above — this
            # is the one place a PtySpawnTimeout (or any other native-call
            # failure) surfaces its duration.
            _log_event(
                "spawn_native_failed",
                role=role_name,
                project=project_ns,
                ms=int((time.time() - _t0) * 1000) if "_t0" in locals() else None,
                err=f"{type(e).__name__}: {e}",
            )
            _ps_failed = self._ps(_exit_key(project_ns, role_name))
            if _ps_failed.spawn_initial_task_state == "pending":
                _ps_failed.spawn_initial_task = None
                _ps_failed.spawn_initial_task_fallback = None
                _ps_failed.spawn_initial_prompt_file = None
                _ps_failed.spawn_initial_task_state = ""
            try:
                session.terminate(wait=False)
            except Exception:
                pass
            try:
                session.setParent(None)
                session.deleteLater()
            except Exception:
                pass
            self._pane_tokens.pop(pane_tok, None)
            return False, f"failed to spawn {label}: {e}"
        finally:
            self._spawn_in_progress = False
            self._drain_spawn_queue()

    def _ensure_native_chrome(self, role_name: str, project_ns: str) -> None:
        """Start/reuse the cockpit-owned mb Chrome for a browser role's pane.

        Called on spawn, and again when a task is handed to a pane that is
        already running (#1011): that Chrome is released once every browser
        pane has reported done, so the next task has to bring it back."""
        base_role, shard_idx = _split_shard(role_name.lower().strip())
        if (
            not should_manage_native_chrome(base_role, shard_idx)
            or os.environ.get("TAKKUB_SKIP_NATIVE_CHROME", "") == "1"
        ):
            return
        manager = getattr(self, "_native_chrome", None)
        if manager is None:
            manager = self._native_chrome = NativeChromeManager()
        chrome_ok, chrome_msg = manager.ensure_started()
        _log_event(
            "native_chrome",
            role=role_name,
            project=project_ns,
            ok=chrome_ok,
            msg=chrome_msg,
        )
        from .browser_chrome import CDP_HELD_ELSEWHERE

        if not chrome_ok and chrome_msg.startswith(CDP_HELD_ELSEWHERE):
            # #807: a pane told to attach to the user's browser must not
            # find a cockpit Chrome at the same "localhost:9222" instead.
            self._notify_lead(
                project_ns,
                f"⚠️ [{role_name}] {chrome_msg}",
                from_role=role_name,
                note="native_chrome_cdp_conflict",
                kind="native-chrome-cdp-conflict",
            )

    def spawn(
        self,
        role_name: str,
        cwd: str | None = None,
        project: str | None = None,
        _from_auto_respawn: bool = False,
        _shard_total: int = 0,
        resume_uuid: str | None = None,
    ) -> tuple[bool, str]:
        if role_name == LEAD.name and resume_uuid is None and not _from_auto_respawn:
            # #977: the first Lead spawn after a crash rejoins its conversation.
            take = getattr(self, "take_crash_resume_lead", None)
            if callable(take):
                try:
                    resume_uuid = take(self._resolve_project(project))
                except Exception:
                    resume_uuid = None
                if resume_uuid:
                    _from_orch("_log_event")(
                        "crash_resume_lead",
                        project=self._resolve_project(project),
                        session_uuid=resume_uuid[:12],
                    )
        ok, msg = self._spawn_once(
            role_name,
            cwd=cwd,
            project=project,
            _from_auto_respawn=_from_auto_respawn,
            _shard_total=_shard_total,
            resume_uuid=resume_uuid,
        )
        if (
            not ok
            and role_name == LEAD.name
            and resume_uuid
            and resume_uuid in (getattr(self, "_crash_resume_uuids", None) or ())
        ):
            # #977: a crash-resume the provider can't open (transcript gone,
            # provider switched) must never leave the tab without a Lead.
            self._crash_resume_uuids.discard(resume_uuid)
            _from_orch("_log_event")(
                "crash_resume_lead_fallback",
                project=self._resolve_project(project),
                msg=str(msg)[:200],
            )
            ok, msg = self._spawn_once(
                role_name,
                cwd=cwd,
                project=project,
                _from_auto_respawn=_from_auto_respawn,
                _shard_total=_shard_total,
                resume_uuid=None,
            )
        if not ok and role_name == LEAD.name:
            # A refused Lead spawn used to leave only a 30 s status-bar line:
            # 2.2.15 prod had no Lead and nothing in events.log said why.
            _from_orch("_log_event")(
                "lead_spawn_failed", project=self._resolve_project(project), msg=str(msg)[:300]
            )
            # #898: a Lead that never boots left the pane blank with no
            # dialog/banner (`_warn_lead_spawn_failed` skips Lead by design).
            retry_in = self._schedule_lead_mcp_retry(self._resolve_project(project), cwd, str(msg))
            unavailable = getattr(self, "leadUnavailable", None)
            if unavailable is not None:
                hint = (
                    f"จะลองเปิดใหม่เองใน {retry_in} วิ"
                    if retry_in
                    else "เปลี่ยน provider ของ Lead ใน Settings"
                )
                unavailable.emit(
                    self._resolve_project(project),
                    f"Lead spawn failed: {str(msg)[:200]} — {hint}",
                )
        elif ok and role_name == LEAD.name and "deferred" not in str(msg):
            getattr(self, "_lead_mcp_retries", {}).pop(self._resolve_project(project), None)
        return ok, msg

    _LEAD_MCP_RETRY_DELAYS_S = (10, 30, 60)

    def _schedule_lead_mcp_retry(self, project_ns: str, cwd: str | None, msg: str) -> int:
        """#1116: the provider's MCP list could not be read (a slow or busy
        `codex`), so the Lead was refused. That is usually temporary: try
        again by itself a few times instead of leaving the tab without a Lead
        until the user notices. Returns the delay in seconds, 0 = not retrying.
        The refusal itself stays: nothing is spawned while the list is unknown."""
        if "inherited MCP servers" not in msg:
            return 0
        retries = getattr(self, "_lead_mcp_retries", None)
        if retries is None:
            retries = self._lead_mcp_retries = {}
        n = retries.get(project_ns, 0)
        if n >= len(self._LEAD_MCP_RETRY_DELAYS_S):
            return 0
        retries[project_ns] = n + 1
        delay = self._LEAD_MCP_RETRY_DELAYS_S[n]
        _from_orch("_log_event")(
            "lead_spawn_retry_scheduled", project=project_ns, attempt=n + 1, delay_s=delay
        )

        def _retry() -> None:
            try:
                lead = self._project_panes(project_ns).get(LEAD.name)
                if lead is not None and lead.session is not None and lead.session.is_alive:
                    return  # the user (or a reroute) already brought one up
                self.spawn(LEAD.name, cwd=cwd, project=project_ns)
            except Exception:
                _log.debug("lead MCP retry failed", exc_info=True)

        QTimer.singleShot(delay * 1000, _retry)
        return delay

    def _spawn_once(
        self,
        role_name: str,
        cwd: str | None = None,
        project: str | None = None,
        _from_auto_respawn: bool = False,
        _shard_total: int = 0,
        resume_uuid: str | None = None,
    ) -> tuple[bool, str]:
        # Resolve test-mockable deps from orchestrator's live namespace so that
        # tests using `patch("agent_takkub.orchestrator.PtySession")` etc. work.
        PtySession = _from_orch("PtySession")
        find_claude_executable = _from_orch("find_claude_executable")
        _build_pane_env = _from_orch("_build_pane_env")
        _build_lead_env = _from_orch("_build_lead_env")
        _build_transcript_path = _from_orch("_build_transcript_path")
        _log_event = _from_orch("_log_event")
        try:
            role_name = validate_name(role_name, "role")
        except ValueError as exc:
            return False, str(exc)
        # Separate instance key from behaviour key.
        # base_role ("qa") → role file / provider / cwd / env config
        # role_name ("qa#1") → registry key, pane_state key, TAKKUB_ROLE env
        base_role, shard_idx = _split_shard(role_name)
        project_ns = self._resolve_project(project)
        # #590: qa/critic (reviewer --mode e2e/ui's legacy dispatch targets)
        # resolve provider/model/effort against whichever role the Settings
        # roster actually shows a row for — reviewer's, unless a custom
        # preset's checker is explicitly qa itself. See
        # team_preset.settings_role_for's docstring for the full rationale.
        # Deliberately NOT used for base_role's other jobs (role file, env,
        # MCP policy via mcp_argv_for_provider) — only the three settings
        # lookups below.
        from .team_preset import settings_role_for as _settings_role_for

        settings_role = _settings_role_for(base_role, project_ns)
        project_panes = self._project_panes(project_ns)
        pane = project_panes.get(role_name)
        if pane is None:
            # ask main_window to create + register the pane, then retry
            self.paneRequested.emit(role_name, project_ns)
            pane = project_panes.get(role_name)
            if pane is None:
                # Pane never landed in this project's registry — usually a
                # main_window routing desync (the pane got created under the
                # wrong tab, or a stale entry blocked creation). Log it instead
                # of failing silently so the assign drop is visible (#26).
                _log_event(
                    "spawn_failed",
                    role=role_name,
                    project=project_ns,
                    reason="pane not registered after paneRequested",
                )
                return False, f"could not create pane for {role_name} (registry desync)"

        if pane.session is not None and pane.session.is_alive:
            return True, f"{role_name} already running"

        # #510/#512 H6: `assign`/`cli_server`/`pipeline_executor` check
        # is_role_enabled + can_spawn before *calling* spawn(), but several
        # routes call spawn() directly — session restore (restore_teammates),
        # stuck-pane recovery (_auto_recover_stuck), and the deferred-spawn /
        # queue-drain retries in this file. A role disabled (or dropped from
        # the active team preset) after it was scheduled must not get a new
        # pane through any of those routes, so the same two policies are
        # re-checked here, at the actual point a NEW session gets launched
        # (an already-alive pane above is reconnected, never blocked).
        from .pipeline_config import is_role_enabled
        from .team_preset import can_spawn as _team_can_spawn

        if not is_role_enabled(role_name, project_ns):
            base_role_disabled = role_name.split("#", 1)[0].strip().lower()
            _log_event("spawn_blocked_role_disabled", role=role_name, project=project_ns)
            return False, (
                f"role {base_role_disabled} ถูกปิดใน Settings ของโปรเจคนี้ "
                f"({project_ns}) — เปิดที่ Providers & Roles หรือใช้ role อื่น"
            )
        _team_spawn_ok, _team_spawn_msg = _team_can_spawn(role_name, project_ns)
        if not _team_spawn_ok:
            _log_event("spawn_blocked_team_preset", role=role_name, project=project_ns)
            return False, _team_spawn_msg

        # A task-bearing assign stages a one-shot payload before entering
        # spawn(). Accept it only for a provider with a confirmed file-backed
        # append-system-prompt flag. Marking it pending above the gate/FIFO
        # returns lets deferred spawns retain the task without adding it to a
        # long PTY paste or command-line argument.
        from .core.routing import effective_provider_for_v2
        from .provider_config import CLAUDE
        from .provider_spec import PROVIDER_REGISTRY

        _ps_initial = self._ps(_exit_key(project_ns, role_name))
        # #248/#247 round 2: a pane-scoped degrade (no-content watchdog gave
        # up on this role's real provider after a retry) wins over the
        # normal config/availability resolution — see PaneState.provider_override.
        # epic #309 Phase 3: routed through core.routing's façade instead of
        # calling provider_config.effective_provider_for directly — this is
        # THE single connection point TAKKUB_V2_ROUTER gates (on by default
        # since 1.0.84; `=0` is byte-identical to the direct call, see
        # core/routing/facade.py).
        effective_provider = _ps_initial.provider_override or effective_provider_for_v2(
            settings_role, project=project_ns
        )
        if (
            _ps_initial.spawn_initial_task_state == "requested"
            and PROVIDER_REGISTRY[effective_provider].system_prompt_flag is not None
        ):
            _ps_initial.spawn_initial_task_state = "pending"

        # Fresh teammate spawn — flag machine oversubscription to Lead before we
        # construct the session (best-effort, non-blocking; the warn method
        # excludes Lead panes and is wrapped so it can never break spawning).
        # See docs/reviews/2026-06-30-queue-gap.md (no central cap; advisory only).
        _warn_over_cap = getattr(self, "_warn_lead_over_cap", None)
        if _warn_over_cap is not None and not _from_auto_respawn:
            try:
                _warn_over_cap(role_name, project_ns)
            except Exception:
                pass

        # Fresh spawn — clear any stale watchdog tracking from a prior
        # session so the new claude conversation starts with a clean slate
        # (no leftover "blocked on lead" flag, no leftover idle streak).
        # Auto-respawn attempts are cleared on manual spawns so a pane that
        # was deliberately revived after working fine gets a clean recovery
        # budget.  Auto-respawn paths pass _from_auto_respawn=True to keep
        # the counter so a deterministically-crashing claude can't loop.
        key = f"{project_ns}::{role_name}"
        self._idle_state.pop(key, None)
        _ps_spawn_clear = getattr(self, "_pane_state", {}).get(key)
        if _ps_spawn_clear is not None:
            _ps_spawn_clear.blocked_on_lead_ts = None
            _ps_spawn_clear.last_turn_end_ts = None
            # A fresh session (manual spawn OR auto-respawn) gets its own
            # one-shot Stop-hook done-gate budget — a prior session's block
            # must not suppress a nudge in the new one.
            _ps_spawn_clear.stop_gate_notified = False
            if not _from_auto_respawn:
                _ps_spawn_clear.auto_respawn_attempts = 0
                # #41: a deliberate (manual / fresh-assign) spawn also clears the
                # stuck-recover cap — a pane revived to do new work gets a clean
                # recovery budget. NOT cleared on the _from_auto_respawn path (the
                # stuck-recover respawn itself) or the cap would reset every
                # recovery and never bite a genuinely-wedged pane.
                _ps_spawn_clear.stuck_recover_attempts = 0
                _ps_spawn_clear.stuck_recover_gave_up = False
                _ps_spawn_clear.last_stuck_tail = ()
                # #248/#247 round 2: same reasoning — a deliberate fresh
                # assign gets a clean no-content-watchdog budget too;
                # NOT cleared on the _from_auto_respawn path (the
                # watchdog's own retry/degrade respawns) or the 1-retry
                # cap would reset every time and never reach degrade.
                _ps_spawn_clear.no_content_recover_attempts = 0
                _ps_spawn_clear.post_boot_redeliver_attempts = 0
                # A stale PaneState that survived a crash without a clean
                # close()/done() (which would otherwise have popped it) must
                # not keep a role pinned to claude forever. Note this clears
                # it for the NEXT spawn, not this one — effective_provider
                # above already read the pre-clear value for THIS call, so a
                # crash-while-degraded pane spawns as claude one more time
                # before self-healing; harmless, and simpler than reordering
                # the two blocks for an edge-within-an-edge case. Kept across
                # _from_auto_respawn=True (the watchdog's own degrade respawn
                # sets this immediately after this block runs, on the SAME
                # call).
                _ps_spawn_clear.provider_override = None
            # Auto-respawn path: recover shard_total so TAKKUB_SHARD_TOTAL is
            # re-injected correctly when _shard_total wasn't passed explicitly.
            if _shard_total == 0 and _ps_spawn_clear.shard_total > 0:
                _shard_total = _ps_spawn_clear.shard_total

        # Fix 1: validate explicit cwd stays within the project's configured paths.
        # "default" namespace (unit-test / no-project) is exempt since it has no
        # configured paths to validate against. The cockpit repo itself is always
        # allowed so Lead can self-edit cockpit files (CLAUDE.md, projects.json, …).
        # This is a defense-in-depth backstop — the same `_cwd_within_project`
        # check runs synchronously in cli_server.py's dispatch, BEFORE the
        # "task queued" ack, for callers that go through the socket (#143). This
        # branch still matters for callers that reach spawn()/assign() directly
        # (worktree finalize, auto-respawn replay, tests).
        if cwd and project_ns != "default" and not _cwd_within_project(cwd, project_ns, role_name):
            return False, (
                f"cwd '{cwd}' is outside project '{project_ns}' paths. "
                f"valid paths: {_describe_valid_project_cwds(project_ns)}"
            )

        # ── Spawn gate + FIFO arbiter ────────────────────────────────
        # Prevent RPC_E_CANTCALLOUT_ININPUTSYNCCALL (Windows fatal 0x8001010d):
        # ConPTY construction is illegal when the Qt main thread is inside an
        # input-synchronous call context (modal dialog, QMenu, COM SendMessage).
        # Gate is checked at ONE point above all four spawn branches.
        # Callers receive True so _send_when_ready keeps polling until the
        # session becomes alive (see updated _check() below).
        _deferred = getattr(self, "_spawn_deferred", None)
        if _deferred is None:
            self._spawn_deferred = _deferred = set()
        _deferred_key = f"{project_ns}::{role_name}"

        if _deferred_key in _deferred:
            # A retry timer is already in flight for this role; don't add another.
            return True, f"{role_name} spawn already pending"

        if self._is_spawn_blocked():
            _deferred.add(_deferred_key)
            _log_event("spawn_deferred_gate", role=role_name, project=project_ns)
            QTimer.singleShot(
                50,
                lambda r=role_name, c=cwd, p=project, a=_from_auto_respawn, s=_shard_total, u=resume_uuid: (
                    self._retry_deferred_spawn(r, c, p, a, s, u)
                ),
            )
            return True, f"{role_name} spawn deferred (gate blocked)"

        # Gate clear — discard any stale deferred marker from a prior retry cycle.
        _deferred.discard(_deferred_key)

        # FIFO serialisation: if another ConPTY session.spawn() is already
        # executing (GIL may be released, Qt can dispatch further timers),
        # queue this request and return True so callers start polling.
        if getattr(self, "_spawn_in_progress", False):
            _queue = getattr(self, "_spawn_queue", None)
            if _queue is None:
                self._spawn_queue = _queue = collections.deque()
            # Trailing enqueue timestamp (7th element) feeds the queue-age
            # escape hatch (_check_spawn_queue_stuck, #139/#140) — a caller
            # unpacking with item[:5] (the pre-existing shape) is unaffected.
            _queue.append(
                (
                    role_name,
                    cwd,
                    project,
                    _from_auto_respawn,
                    _shard_total,
                    resume_uuid,
                    time.time(),
                )
            )
            _log_event("spawn_queued_fifo", role=role_name, project=project_ns)
            return True, f"{role_name} spawn queued (arbiter busy)"
        # ── /Spawn gate + FIFO arbiter ──────────────────────────────

        # Windows only: mb's launcher wrapper falls through to WSL and fails,
        # while the mb client itself works once native Chrome exposes its
        # hardcoded CDP endpoint. Start/reuse one cockpit-owned Chrome before
        # every provider branch so qa/critic/designer behave identically under
        # Claude, Codex, and Gemini. Shards deliberately skip this path: mb
        # cannot target a per-shard port and would make every shard drive the
        # same browser (#92); their isolated Playwright MCP remains available.
        SpawnEngineMixin._ensure_native_chrome(self, role_name, project_ns)

        # ── shell pane: plain PowerShell, no agent ──────────────────
        # The "Open Shell" status-bar button drops the user into a raw
        # pwsh prompt inside the cockpit grid — handy for one-off git
        # pokes / log tails without losing context to another window.
        # Skips every claude/codex/gemini flag, every CLAUDE.md inject,
        # and every MCP/plugin wiring. The pane still emits processExited
        # through the generic _on_session_exit handler so a closed shell
        # leaves the slot in the same "exited" state as any other pane.
        if role_name == "shell":
            import shutil as _shutil

            # L1 (cross-platform audit 2026-07-10): _pty_backend.py's
            # _WinptyBackend.spawn now passes argv as a list (not a
            # pre-quoted cmdline string), so a spaced full path like
            # `C:\Program Files\PowerShell\7\pwsh.EXE` spawns fine — repro'd
            # fixed on this machine. This basename+PATH indirection predates
            # that fix and is kept as-is (still correct, zero behaviour
            # change, one less thing to touch in the same audit pass) rather
            # than swapped for the full path now that both work.
            #
            # Detect the binary so we fail fast with a clear message if
            # PowerShell isn't installed at all, then hand the **basename**
            # to winpty and let it resolve via PATH — which the cockpit
            # controls via _build_pane_env() + the bin/ prepend below.
            if sys.platform == "win32":
                pwsh_full = _shutil.which("pwsh") or _shutil.which("powershell")
                if pwsh_full is None:
                    return False, "PowerShell not on PATH (looked for pwsh / powershell)"
                pwsh_basename = (
                    "pwsh.exe" if pwsh_full.lower().endswith("pwsh.exe") else "powershell.exe"
                )
                shell_argv = [pwsh_basename, "-NoLogo"]
            else:
                # POSIX (macOS/Linux): use the user's login shell, falling back
                # to zsh (macOS default) then bash. Interactive (-i) so it loads
                # rc files and behaves like a normal terminal.
                posix_shell = (
                    os.environ.get("SHELL")
                    or _shutil.which("zsh")
                    or _shutil.which("bash")
                    or "/bin/sh"
                )
                shell_argv = [posix_shell, "-i"]
            spawn_cwd = cwd or default_cwd_for_role(role_name, project=project_ns) or str(DATA_HOME)
            env = _build_pane_env(project_ns)
            env["TAKKUB_ROLE"] = role_name
            env["TAKKUB_PROJECT"] = project_ns
            inject_user_profile_env(env, project_ns)
            # #353: a shell pane is still inside the cockpit grid — a user
            # who types `codex`/`opencode` at this raw prompt expects the
            # SAME isolated home the teammate pane of that provider uses
            # (`config.provider_home_env`'s "everything on a prod cockpit
            # stays in DATA_HOME" directive, same as `inject_user_profile_env`
            # above already does for claude's CLAUDE_CONFIG_DIR). Without
            # this the shell pane silently fell through to each provider's
            # OS-wide default home, so a hand-run `codex` here read/wrote a
            # DIFFERENT config.toml than the one the user's isolated codex
            # teammate pane used — edits made against one never took effect
            # against the other. Loop comes from `config.isolated_providers()`
            # (codex/opencode today) — the providers with a proven
            # isolation knob; gemini/cursor have none (PROVIDER_ISOLATION_GAPS)
            # so injecting for them would be a no-op anyway.
            from .config import isolated_providers as _isolated_providers

            for _isolated_provider in _isolated_providers():
                inject_provider_home_env(env, _isolated_provider, project_ns)
            bin_dir = _pane_cli_bin_dir()
            env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
            env["TAKKUB_CLI_BIN_DIR"] = bin_dir  # #642
            _shell_tok = self._mint_pane_token(env, project_ns, role_name)
            return self._launch_session(
                pane=pane,
                role_name=role_name,
                project_ns=project_ns,
                spawn_cwd=spawn_cwd,
                argv=shell_argv,
                env=env,
                pane_tok=_shell_tok,
                label="shell",
                cwd=cwd,
                project=project,
                _from_auto_respawn=_from_auto_respawn,
                _shard_total=_shard_total,
            )

        # ── non-claude providers (codex / gemini / future CLIs) ─────
        # These TUIs speak different protocols and understand none of the
        # claude flags below — build a minimal spec-driven argv and
        # short-circuit so we never pass `--dangerously-skip-permissions`,
        # MCP configs, plugin dirs, or `--session-id`/`--resume` (all
        # claude-only) to them.
        #
        # Entry condition uses `effective_provider_for(role_name)` so the
        # user can remap any teammate role (e.g. "backend") to another CLI
        # via `~/.takkub/role-providers.json`. The `codex`/`gemini` roles
        # themselves are forced toward their CLIs by provider_config's
        # `_FORCED_PROVIDER` table.
        #
        # `effective_provider_for` (not plain `provider_for`) degrades a
        # non-claude role to claude when that provider is unavailable —
        # toggled off in the status bar OR its CLI isn't installed. When
        # that happens the branch below doesn't match and execution falls
        # through to the claude spawn path *with role_name unchanged*, so
        # a "gemini"/"codex" pane keeps its slot/identity but is powered by
        # claude ("Claude รับตำแหน่งแทน"). The in-branch discovery
        # None-guard is belt-and-suspenders (we only enter the branch when
        # the binary resolved), but kept in case PATH changes between the
        # availability probe and the spawn.
        # Per-project role→CLI mapping (project_ns resolved at spawn entry):
        # the same role can be backed by a different CLI in different tabs.
        # #101 degraded-mode unlock: `lead` is no longer forced to claude, so
        # it can enter the non-claude branch below too. It needs a
        # Lead-specific cwd (project root, not a teammate staging dir) and
        # Lead-specific context content (BLOCKED_DIRS/session-brief, not the
        # generic teammate cheatsheet) — see the `_is_lead` forks inside.
        _is_lead = role_name == LEAD.name
        if _is_lead:
            # One common bootstrap for every registered provider and failover.
            # Missing/partial policy refuses launch instead of generic coding.
            from . import lead_readiness

            try:
                readiness = lead_readiness.prepare(
                    project_ns,
                    effective_provider,
                    cwd or lead_cwd(project=project_ns) or str(DATA_HOME),
                )
                _ps_initial.lead_readiness_file = str(readiness)
            except Exception as exc:
                return False, f"Lead context bootstrap failed: {exc}"
            from .lead_enforcement import RESTRICTED_LEAD_PROVIDERS, lead_is_restricted

            if (
                lead_is_restricted(project_ns)
                and effective_provider not in RESTRICTED_LEAD_PROVIDERS
            ):
                return False, (
                    f"restricted Lead cannot start with {effective_provider}: "
                    "no enforceable read-only execution boundary"
                )

        if effective_provider != CLAUDE:
            return SpawnEngineMixin._spawn_generic_provider(
                self,
                PROVIDER_REGISTRY,
                _build_lead_env,
                _build_pane_env,
                _from_auto_respawn,
                _is_lead,
                _log_event,
                _ps_initial,
                _shard_total,
                base_role,
                cwd,
                effective_provider,
                pane,
                project,
                project_ns,
                resume_uuid,
                role_name,
                settings_role,
                shard_idx,
            )

        _initial_task_preloaded, role_md_file, spawn_cwd = (
            SpawnEngineMixin._spawn_claude_resolve_cwd(
                self, PROVIDER_REGISTRY, _ps_initial, base_role, cwd, project_ns, role_name
            )
        )

        # LOW (codex full-system review 2026-07-11): validate an explicit
        # resume_uuid BEFORE minting the per-pane capability token below.
        # spawn_cwd is settled for both the Lead and teammate branches above,
        # so this can reject a mismatched uuid without ever registering a
        # token that a later early-return would leave orphaned in
        # self._pane_tokens (the token is never revoked because it was never
        # minted in the first place).
        if resume_uuid and not _resume_uuid_matches_cwd(
            project_ns, resume_uuid, spawn_cwd, base_role
        ):
            return False, f"resume_uuid does not match cwd for {role_name}"

        try:
            claude = find_claude_executable()
        except RuntimeError as e:
            return False, str(e)

        env, pane_tok = SpawnEngineMixin._spawn_claude_build_env(
            self,
            CLAUDE,
            _build_lead_env,
            _build_pane_env,
            _ps_initial,
            _shard_total,
            base_role,
            claude,
            pane,
            project_ns,
            role_name,
            shard_idx,
        )

        # H1: MCP timeout / non-interactive env / truecolor term are applied
        # inside _build_pane_env()/_build_lead_env() itself now (pane_env.py)
        # so every branch (shell/codex/gemini/claude) gets them, not just
        # this claude path.
        apply_claude_auth_overrides(env)

        settings_argv, sources = SpawnEngineMixin._spawn_claude_settings_flags(
            self, CLAUDE, _log_event, _ps_initial, project_ns, role_name
        )

        (
            CLAUDE,
            _claude_mcp_argv,
            denied_tools_argv,
            disallowed_tools_argv,
            effort_argv,
            fallback_argv,
            model_argv,
            plugin_dir_argv,
            system_prompt_argv,
        ) = SpawnEngineMixin._spawn_claude_model_and_tools(
            self,
            CLAUDE,
            PROVIDER_REGISTRY,
            _log_event,
            _ps_initial,
            base_role,
            env,
            pane,
            project_ns,
            role_md_file,
            role_name,
            settings_role,
            shard_idx,
            spawn_cwd,
        )

        CLAUDE, _ekey_spawn, _spawned_session_uuid, argv, resumed = (
            SpawnEngineMixin._spawn_claude_resume_and_trust(
                self,
                CLAUDE,
                _claude_mcp_argv,
                _log_event,
                _ps_initial,
                base_role,
                claude,
                denied_tools_argv,
                disallowed_tools_argv,
                effective_provider,
                effort_argv,
                env,
                fallback_argv,
                model_argv,
                plugin_dir_argv,
                project_ns,
                resume_uuid,
                role_name,
                settings_argv,
                sources,
                spawn_cwd,
                system_prompt_argv,
            )
        )

        session = PtySession(cols=_PANE_COLS, rows=_PANE_ROWS, parent=self)
        self._bind_pane_token(pane_tok, session)
        _t_path = _build_transcript_path(project_ns, role_name)
        pane._transcript_path = _t_path
        self._spawn_in_progress = True
        try:
            # Tier 2 final re-sample: check InSendMessageEx immediately
            # before the native ConPTY call to narrow the TOCTOU window.
            if not self._final_gate_clear():
                session.setParent(None)
                session.deleteLater()
                self._toctou_redefer(
                    role_name,
                    cwd,
                    project,
                    project_ns,
                    _from_auto_respawn,
                    _shard_total,
                    pane_tok=pane_tok,
                    resume_uuid=resume_uuid,
                )
                return True, f"{role_name} spawn deferred (final re-sample blocked)"
            _t0 = time.time()
            share_takkub_env_with_wsl(env)  # #716: codex→bash→WSL keeps pane identity
            session.spawn(argv=argv, cwd=spawn_cwd, env=env, transcript_path=_t_path)
            _log_spawn_native_ms(
                _log_event,
                role=role_name,
                project=project_ns,
                ms=int((time.time() - _t0) * 1000),
            )
            pane.attach_session(
                session,
                cwd=spawn_cwd,
                provider_name="claude",
                session_uuid=_spawned_session_uuid,
            )
            self._ps(_ekey_spawn).corrupt_spawn_retries = 0
            self._ps(_ekey_spawn).session_provider = CLAUDE
            self._finish_spawn_initial_task(
                role_name,
                project_ns,
                preloaded=_initial_task_preloaded,
                resumed=resumed,
            )
            # Record exits so the auto-respawn watcher knows which project
            # namespace owned the pane that just died.  Capture the session so
            # stale exit signals from an old session don't trigger respawn on a
            # replacement that's already attached.
            _sess_claude = session
            # #540: generation-based staleness check — see the matching
            # comment in _launch_session for why `pane.session is s` always
            # reads as stale (AgentPane's own exit handler, connected inside
            # attach_session just above, nulls pane.session on every exit,
            # not only a replaced one).
            _pane_gen_claude = pane._session_generation
            session.processExited.connect(
                lambda code, r=role_name, c=spawn_cwd, p=project_ns, s=_sess_claude, g=_pane_gen_claude: (
                    self._on_session_exit(r, c, p, session=s, exit_code=code)
                    if (pp := self._panes_by_project.get(p, {}).get(r)) is not None
                    and getattr(pp, "_session_generation", None) == g
                    else None
                )
            )
            # forget the prior exit record now that we've spawned successfully
            if _ekey_spawn in self._recent_exits:
                del self._recent_exits[_ekey_spawn]

            # The TAKKUB_PANE_TOKEN was already injected into env (above the
            # session.spawn call) and registered in self._pane_tokens at that time.
            # Nothing more to do here.

            self._auto_trust(role_name, project=project_ns)
            self.statusChanged.emit()
            # (The /remote-control auto-bridge was removed 2026-07-10 — it kept
            # racing claude's /resume picker. Type /remote-control by hand.)
            # Flush any CC messages queued while Lead was offline.
            # Give the session a few seconds to reach the ready prompt before
            # trying to write; if Lead isn't ready yet, _flush_pending_lead_cc
            # is a no-op and we rely on the next send() or a future spawn to retry.
            if role_name == LEAD.name and self._pending_lead_cc.get(project_ns):
                QTimer.singleShot(
                    5_000,
                    lambda p=project_ns: self._flush_pending_lead_cc(p),
                )
            if role_name == LEAD.name and self._pending_done_notices.get(project_ns):
                QTimer.singleShot(
                    5_000,
                    lambda p=project_ns: self._flush_pending_done_notices(p),
                )
            # #303 item 3: deliver any `takkub send` aimed at this role while
            # it had no pane open yet. Any role, not just Lead — unlike the
            # two queues above this one isn't Lead-specific, since a teammate
            # can `takkub send` a peer that hasn't spawned. Cheap to check
            # unconditionally (a single small JSONL read); only schedules the
            # flush timer when there's actually something queued.
            try:
                from . import role_messages

                _runtime_dir = _from_orch("RUNTIME_DIR")
                pending, _expired = role_messages.queued_no_pane_for_role(
                    _runtime_dir, project_ns, role_name
                )
                if pending:
                    QTimer.singleShot(
                        5_000,
                        lambda p=project_ns, r=role_name: self._flush_queued_no_pane_messages(p, r),
                    )
            except Exception:
                pass
            _log_event(
                "spawn",
                role=role_name,
                cwd=spawn_cwd,
                resumed=resumed,
            )
            # Record resume decision as a structured flag so _auto_respawn and
            # _do_respawn can read it directly without parsing the message string.
            # (Fix 1: eliminates the "(resumed)" in msg string-coupling fragility.)
            self._ps(_ekey_spawn).last_spawn_resumed = resumed
            self._fire_parked_respawn_replay(
                project_ns, role_name, resumed=resumed, from_auto_respawn=_from_auto_respawn
            )
            suffix = " (resumed)" if resumed else ""
            # If a forced non-claude role (codex/gemini/...) reached the claude
            # spawn path, its provider was unavailable (toggled off or not
            # installed) and claude is standing in. Surface that so the user
            # isn't surprised the pane talks like Claude.
            from .provider_config import FORCED_ROLES

            if role_name in FORCED_ROLES:
                suffix += " — claude substitute (provider unavailable)"
            return True, f"{role_name} spawned in {spawn_cwd}{suffix}"
        except SpawnTargetCorrupt as e:
            # #313: the resolved spawn target failed its pre-flight header
            # check — most commonly an npm self-update rewriting the binary
            # mid-spawn. That write finishes in seconds, so retry with a
            # short capped backoff through the existing deferred-spawn queue
            # instead of failing the pane outright; only fall through to the
            # normal failure path once retries are exhausted.
            try:
                session.setParent(None)
                session.deleteLater()
            except Exception:
                pass
            _ps_corrupt = self._ps(_exit_key(project_ns, role_name))
            _ps_corrupt.corrupt_spawn_retries += 1
            if (
                not getattr(e, "permanent", False)
                and _ps_corrupt.corrupt_spawn_retries <= _CORRUPT_SPAWN_MAX_RETRIES
            ):
                delay_ms = _CORRUPT_SPAWN_BACKOFF_MS * _ps_corrupt.corrupt_spawn_retries
                _log_event(
                    "spawn_target_corrupt_retry",
                    role=role_name,
                    project=project_ns,
                    attempt=_ps_corrupt.corrupt_spawn_retries,
                    delay_ms=delay_ms,
                )
                if role_name != LEAD.name:
                    getattr(self, "_pane_tokens", {}).pop(pane_tok, None)
                _deferred = getattr(self, "_spawn_deferred", None)
                if _deferred is None:
                    self._spawn_deferred = _deferred = set()
                _deferred.add(f"{project_ns}::{role_name}")
                QTimer.singleShot(
                    delay_ms,
                    lambda r=role_name, c=cwd, p=project, a=_from_auto_respawn, s=_shard_total, u=resume_uuid: (
                        self._retry_deferred_spawn(r, c, p, a, s, u)
                    ),
                )
                return (
                    True,
                    f"{role_name} spawn deferred (target failed pre-flight check, retrying)",
                )
            _log_event(
                "spawn_native_failed",
                role=role_name,
                project=project_ns,
                ms=int((time.time() - _t0) * 1000) if "_t0" in locals() else None,
                err=f"{type(e).__name__}: {e}",
            )
            if role_name != LEAD.name:
                getattr(self, "_pane_tokens", {}).pop(pane_tok, None)
            _reason = _spawn_failure_reason(
                e, role_name=role_name, project_ns=project_ns, session=None
            )
            return (
                False,
                f"{_reason} (gave up after {_CORRUPT_SPAWN_MAX_RETRIES} retries)",
            )
        except Exception as e:
            # #139: make a native-spawn failure's actual elapsed time visible
            # even though it never reached the success log line above — this
            # is the one place a PtySpawnTimeout (or any other native-call
            # failure) surfaces its duration.
            _log_event(
                "spawn_native_failed",
                role=role_name,
                project=project_ns,
                ms=int((time.time() - _t0) * 1000) if "_t0" in locals() else None,
                err=f"{type(e).__name__}: {e}",
            )
            # #492: capture the reason (incl. any PTY tail) BEFORE tearing
            # the session down below — display_lines() needs it alive.
            _reason = _spawn_failure_reason(
                e, role_name=role_name, project_ns=project_ns, session=session
            )
            _ps_failed = self._ps(_exit_key(project_ns, role_name))
            if _ps_failed.spawn_initial_task_state == "pending":
                _ps_failed.spawn_initial_task = None
                _ps_failed.spawn_initial_task_fallback = None
                _ps_failed.spawn_initial_prompt_file = None
                _ps_failed.spawn_initial_task_state = ""
            try:
                session.terminate(wait=False)
            except Exception:
                pass
            try:
                session.setParent(None)
                session.deleteLater()
            except Exception:
                pass
            # Revoke the token if spawn failed — it was registered before the
            # try block so the pane never actually came up to use it.
            if role_name != LEAD.name:
                getattr(self, "_pane_tokens", {}).pop(pane_tok, None)
            return False, _reason
        finally:
            self._spawn_in_progress = False
            self._drain_spawn_queue()

    def _spawn_generic_provider(
        self,
        PROVIDER_REGISTRY,
        _build_lead_env,
        _build_pane_env,
        _from_auto_respawn,
        _is_lead,
        _log_event,
        _ps_initial,
        _shard_total,
        base_role,
        cwd,
        effective_provider,
        pane,
        project,
        project_ns,
        resume_uuid,
        role_name,
        settings_role,
        shard_idx,
    ):
        """Spawn a non-claude provider pane from its ProviderSpec (#103 Phase 1) (extracted from `_spawn_once`, 2026-10-24)."""
        # ── generic non-claude provider branch (#103 Phase 1) ──────
        # One spec-driven path replaces the old hand-written GEMINI and
        # CODEX branches (which had drifted into ~110 nearly identical
        # lines each). Everything provider-specific now lives on the
        # ProviderSpec: binary discovery, autonomy flags (platform-keyed
        # — codex's Windows sandbox-helper escape hatch #5 vs the
        # workspace-write + network_access loopback unblock #26 Mode B),
        # PATH handling (gemini: agy's installer doesn't reliably
        # register it on PATH → prepend_bin_dir_to_path), first-boot
        # trust driving (auto_trust), and early-crash detection
        # (early_exit_watch → _on_codex_exit wiring). Adding a NEW
        # provider = a PROVIDER_REGISTRY entry + ready markers; this
        # branch should not need to change.
        #
        # Providers with confirmed native AGENTS.md discovery share one
        # cheatsheet file and manager marker, avoiding write races in a
        # shared cwd. A provider whose discovery is still unconfirmed
        # uses context_strategy="none"; context is skipped with a log line
        # so the #103 gap stays visible instead of being guessed.
        from .codex_agents_md import ensure_agents_md

        spec = PROVIDER_REGISTRY[effective_provider]
        provider_bin = spec.custom_discovery_fn() if spec.custom_discovery_fn else None
        if provider_bin is None:
            return False, spec.install_instructions
        if _is_lead:
            _project_root = cwd or lead_cwd(project=project_ns)
            spawn_cwd = _project_root or str(DATA_HOME)
        else:
            spawn_cwd = cwd or default_cwd_for_role(role_name, project=project_ns) or str(DATA_HOME)
        if resume_uuid:
            if not spec.supports_resume or not spec.session_resume_flag:
                _log_event(
                    "provider_capability_fallback",
                    role=role_name,
                    project=project_ns,
                    provider=spec.name,
                    capability="resume",
                    state="unsupported",
                    fallback="refused",
                )
                return False, f"resume unavailable for provider {spec.name}"
            if not _resume_uuid_matches_provider_cwd(
                project_ns, spec.name, resume_uuid, spawn_cwd, base_role
            ):
                return False, f"resume_uuid does not match cwd for {role_name}"
        # #961: text for spec.instruction_channel, delivered once env exists
        # (below) instead of an AGENTS.md in the project.
        _channel_text: str | None = None
        _channel_lead_brief: str | None = None
        if _is_lead:
            # Lead-specific AGENTS.md content (cockpit CLAUDE.md +
            # BLOCKED_DIRS + session brief) — NOT the teammate cheatsheet
            # ensure_agents_md() plants for every other role (#101).
            # A dev checkout has DATA_HOME == the repo, so a Lead on that
            # project spawns IN DATA_HOME. The channel never writes into the
            # cwd, so that is no reason to withhold the policy: skipping it
            # left codex/gemini/opencode/cursor Leads with no cockpit rules
            # at all (they answered `takkub ma` as if it were a greeting).
            if spec.instruction_channel:
                try:
                    _channel_lead_brief = self._build_post_compact_brief(project_ns)
                    _channel_text = build_lead_agents_text(
                        project_ns, spawn_cwd, post_compact_brief=_channel_lead_brief
                    )
                except Exception:
                    _log.exception(
                        "could not render %s Lead context; spawning without it",
                        spec.name,
                    )
                if not _channel_text:
                    _log_event(
                        "lead_policy_degraded",
                        role=role_name,
                        project=project_ns,
                        provider=spec.name,
                        reason="policy_text_unavailable",
                        fallback="none",
                        is_resume=bool(resume_uuid),
                    )
            elif spawn_cwd != str(DATA_HOME):
                try:
                    post_compact_brief = self._build_post_compact_brief(project_ns)
                    _lead_md_path, _lead_md_reason, _lead_md_text = (
                        render_lead_agents_md_with_reason(
                            project_ns, spawn_cwd, post_compact_brief=post_compact_brief
                        )
                    )
                    _ps_lead = self._ps(_exit_key(project_ns, role_name))
                    if _lead_md_path:
                        _log_event(
                            "lead_policy_delivered",
                            role=role_name,
                            project=project_ns,
                            provider=spec.name,
                            delivery="agents_md",
                            path=_lead_md_path,
                            is_resume=bool(resume_uuid),
                        )
                    else:
                        if _lead_md_text:
                            _ps_lead.pending_lead_context = _lead_md_text
                        _log_event(
                            "provider_capability_fallback",
                            role=role_name,
                            project=project_ns,
                            provider=spec.name,
                            capability="lead_policy",
                            state="partial" if _lead_md_text else "unsupported",
                            fallback="pending_lead_context" if _lead_md_text else "none",
                            reason=_lead_md_reason,
                            is_resume=bool(resume_uuid),
                        )
                        _log_event(
                            "lead_policy_degraded",
                            role=role_name,
                            project=project_ns,
                            provider=spec.name,
                            reason=_lead_md_reason,
                            fallback="pending_lead_context" if _lead_md_text else "none",
                            is_resume=bool(resume_uuid),
                        )
                except Exception:
                    _log.exception(
                        "could not render %s Lead context; spawning without it",
                        spec.name,
                    )
        elif spec.context_strategy == "agents_md_file":
            # Plant the takkub cheatsheet so the provider auto-discovers
            # it on boot and knows how to call `takkub send/done`. Safe:
            # only writes when the file is absent or already
            # takkub-managed (marker check inside the helper). `extra`
            # bridges this role's Skill Matrix assignment (#103 phase 4)
            # as an instruction-style block (non-claude CLIs have no
            # Skill tool).
            try:
                from . import skill_policy

                _skill_extra = skill_policy.render_skill_appendix(
                    base_role,
                    _skill_roots_for_project(project_ns, spawn_cwd),
                    spec.context_strategy,
                )
                # Native SKILL.md discovery (codex $CODEX_HOME/skills):
                # link the central store; on success the appendix is
                # redundant. Any failure keeps the appendix + warns.
                from .native_skills import link_native_skills, project_has_skills

                _nat, _nat_err = link_native_skills(spec, project_ns)
                # Only global skills are linked (shared home); project
                # skills still need the per-project appendix.
                if _nat == "linked" and not project_has_skills(project_ns):
                    _skill_extra = ""
                elif _nat != "not_native":
                    _log_event(
                        "provider_capability_fallback",
                        role=role_name,
                        project=project_ns,
                        provider=spec.name,
                        capability="skills",
                        state="partial",
                        fallback="native_link_" + _nat,
                        errors=_nat_err[:3],
                    )
                # Keep the shared task contract even when native global
                # skills made their appendix redundant.
                _skill_extra = _TASK_EXECUTION_CONTEXT + _skill_extra
                _skill_extra += _learned_skill_index(project_ns, spec.name)
                if _skill_extra:
                    # #422 item 2: this role HAS Skill Matrix skills and
                    # this provider only gets them as instruction text
                    # (no Skill tool) — say so in events.log instead of
                    # silently doing less than a claude pane would.
                    _log_event(
                        "provider_capability_fallback",
                        role=role_name,
                        project=project_ns,
                        provider=spec.name,
                        capability="skills",
                        state="partial",
                        fallback="instruction_bridge",
                    )
                # Permission-gate awareness (#243): this provider has no
                # persistent, bypass-proof "ask" mechanism the cockpit
                # can enumerate yet (see permission_gates.py module
                # docstring) — state that gap explicitly instead of
                # silently only covering claude, and still tell the pane
                # to report FAILED rather than stall on an unanswered
                # prompt.
                from .permission_gates import render_generic_gate_note

                _skill_extra += render_generic_gate_note(
                    spec.display_name or spec.name.capitalize(),
                    list(
                        spec.autonomy_flags.get(
                            sys.platform, spec.autonomy_flags.get("default", [])
                        )
                    ),
                )
                # #621: same team response-language directive claude
                # specialists and Lead get — `None` under "as-typed" omits it.
                from .response_language import prompt_directive as _lang_directive

                _lang_line = _lang_directive()
                if _lang_line:
                    _skill_extra += f"""

---

## ภาษาที่ตอบ (#621)

{_lang_line}"""
                # #690: project memory (#33/#687) + role learned notes used
                # to reach claude teammates only. AGENTS.md is one file per
                # cwd, so the role part is a directory + naming rule keyed
                # on TAKKUB_BASE_ROLE (see memory_prompt's docstring) —
                # never one role's concrete file.
                _mem_path, _role_mem = self._resolve_teammate_memory(
                    project_ns, base_role, spawn_cwd, role_name, spec.name
                )
                if _mem_path is not None:
                    _skill_extra += memory_prompt.project_memory_block(_mem_path)
                if _role_mem is not None:
                    _skill_extra += memory_prompt.shared_role_memory_block(_role_mem.parent)
                if spec.instruction_channel:
                    from .codex_agents_md import TEAMMATE_INSTRUCTIONS

                    _channel_text = TEAMMATE_INSTRUCTIONS + _skill_extra
                    _planted, _agents_md_reason = True, "channel"
                else:
                    _planted, _agents_md_reason = ensure_agents_md(spawn_cwd, extra=_skill_extra)
                if not _planted:
                    _ps_fallback = self._ps(_exit_key(project_ns, role_name))
                    _ps_fallback.pending_task_execution_context = _TASK_EXECUTION_CONTEXT
                    _log_event(
                        "provider_capability_fallback",
                        role=role_name,
                        project=project_ns,
                        provider=spec.name,
                        capability="task_execution_context",
                        state="partial",
                        fallback="initial_task_paste",
                        reason=_agents_md_reason,
                    )
                    if _agents_md_reason == "user-owned" and _lang_line:
                        # #621 M3: user-owned AGENTS.md means _skill_extra
                        # (directive included) never gets written — carry
                        # the directive through the initial-task paste
                        # fallback instead (read + cleared by
                        # orchestrator.assign() right after spawn()).
                        _ps_fallback.pending_lang_directive = _lang_line
                    # #690: same fallback for memory. The paste is
                    # per-pane, so naming this role's concrete file is
                    # safe here (unlike the shared AGENTS.md).
                    _mem_note = (
                        memory_prompt.paste_memory_note(_mem_path, _role_mem)
                        if _agents_md_reason == "user-owned"
                        else ""
                    )
                    if _mem_note:
                        _ps_fallback.pending_memory_note = _mem_note
                        _log_event(
                            "provider_capability_fallback",
                            role=role_name,
                            project=project_ns,
                            provider=spec.name,
                            capability="memory",
                            state="partial",
                            fallback="initial_task_paste",
                        )
            except Exception:
                _log.exception(
                    "could not render %s role context for %s; spawning without it",
                    spec.name,
                    base_role,
                )
        else:
            _log.warning(
                "provider %s has context_strategy=%r — teammate cheatsheet skipped (#103)",
                spec.name,
                spec.context_strategy,
            )
        env = _build_lead_env(project_ns) if _is_lead else _build_pane_env(project_ns)
        env["TAKKUB_ROLE"] = role_name
        env["TAKKUB_PROJECT"] = project_ns
        if _is_lead:
            env["TAKKUB_LEAD_READINESS_FILE"] = _ps_initial.lead_readiness_file
        # #690: claude panes already get this (see the claude env block);
        # non-claude teammates need it to find THEIR role-memory file from
        # the per-cwd AGENTS.md rule (memory_prompt.shared_role_memory_block)
        # — TAKKUB_ROLE alone would be "qa#1" for a shard, not the file name.
        env["TAKKUB_BASE_ROLE"] = base_role
        _stamp_subagent_fanout_env(env, int(_ps_initial.subagent_fanout or 0))
        apply_chrome_bin(env, base_role)
        apply_agent_browser_env(env, base_role, role_name, project_ns)
        _account = _ps_initial.account_override or _account_for_spawn(project_ns, spec.name)
        _ps_initial.account_override = _account
        inject_user_profile_env(env, project_ns)
        # Prod isolation for this provider's own state (sessions/auth/
        # config) — the non-claude counterpart of CLAUDE_CONFIG_DIR above.
        # Must run for every non-claude spawn, including a Lead pane.
        # Seed first: the pane must find its credentials and recent Lead
        # sessions already in place, or isolation reads as data loss.
        # One-time and bounded (see provider_bootstrap); a no-op on every
        # later spawn, so this stays off the hot path.
        try:
            from .provider_bootstrap import ensure_provider_home

            if ensure_provider_home(spec.name):
                _log_event("provider_home_seeded", provider=spec.name)
        except Exception:
            _log.exception("provider home seeding failed for %s", spec.name)
        inject_provider_home_env(env, spec.name, project_ns, account=_account)
        inject_provider_no_autoupdate_env(env, spec.name)
        from .core.routing.flag import v2_router_enabled

        # A limit-driven account switch wins over the V2 router's pick:
        # the router resolves the PROJECT's account and used to write its
        # CODEX_HOME straight back over the switched one, so the pane
        # respawned on the spent account in a loop (prod 2026-10-08).
        if v2_router_enabled() and not _account:
            _apply_v2_account_env_override(env, spec.name, project_ns, role_name)
        # The account this pane really runs on — what the meter watchdog
        # and the limit confirm check, even after PaneState is rebuilt.
        pane._spawn_account = _account
        bin_dir = _pane_cli_bin_dir()
        if spec.prepend_bin_dir_to_path:
            provider_dir = os.path.dirname(provider_bin)
            env["PATH"] = bin_dir + os.pathsep + provider_dir + os.pathsep + env.get("PATH", "")
        else:
            env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
        env["TAKKUB_CLI_BIN_DIR"] = bin_dir  # #642
        # Lead gets the Lead capability token (authorises Lead-only
        # takkub CLI commands) instead of a per-pane teammate token —
        # mirrors the claude branch below (#101).
        if _is_lead:
            env["TAKKUB_LEAD_TOKEN"] = self._lead_token
            _prov_tok = None
        else:
            _prov_tok = self._mint_pane_token(env, project_ns, role_name)
        instruction_argv: list[str] = []
        if _channel_text and spec.instruction_channel:
            import uuid as _uuid

            from . import pane_instructions

            _marker = ""
            if spec.instruction_channel == pane_instructions.CODEX_DEVELOPER_INSTRUCTIONS:
                _marker = pane_instructions.session_marker(_uuid.uuid4().hex)
            try:
                instruction_argv, _instr_path, _instr_mode = pane_instructions.deliver(
                    spec.instruction_channel,
                    _channel_text,
                    project_ns,
                    role_name,
                    env,
                    marker=_marker,
                )
                _ps_marker = self._ps(_exit_key(project_ns, role_name))
                _ps_marker.codex_session_marker = _marker
                _ps_marker.codex_marker_scan_ts = 0.0
                if _instr_mode == "first_task_paste":
                    # No per-process channel (cursor): the whole text rides
                    # the first paste, read + cleared by assign()/lead_inbox.
                    if _is_lead:
                        _ps_marker.pending_lead_context = _channel_text
                    else:
                        _ps_marker.pending_task_execution_context = _channel_text
                _log_event(
                    "lead_policy_delivered" if _is_lead else "pane_instructions_delivered",
                    role=role_name,
                    project=project_ns,
                    provider=spec.name,
                    delivery=spec.instruction_channel,
                    mode=_instr_mode,
                    path=_instr_path,
                    is_resume=bool(resume_uuid),
                )
            except (OSError, ValueError) as _instr_err:
                # Never spawn a pane blind: fall back to the pre-#961 cwd file.
                _log_event(
                    "provider_capability_fallback",
                    role=role_name,
                    project=project_ns,
                    provider=spec.name,
                    capability="instruction_channel",
                    state="partial",
                    fallback="agents_md_file",
                    reason=str(_instr_err)[:200],
                )
                if _is_lead:
                    _p, _r, _t = render_lead_agents_md_with_reason(
                        project_ns, spawn_cwd, post_compact_brief=_channel_lead_brief
                    )
                    if not _p and _t:
                        self._ps(_exit_key(project_ns, role_name)).pending_lead_context = _t
                else:
                    ensure_agents_md(spawn_cwd, extra=_skill_extra)
        autonomy_argv = list(
            spec.autonomy_flags.get(sys.platform, spec.autonomy_flags.get("default", []))
        )
        if spec.runtime_argv is not None:
            # Flags that depend on the CLI version actually installed (#1056).
            try:
                autonomy_argv.extend(spec.runtime_argv())
            except Exception:
                _log.exception("runtime_argv failed for %s; spawning without it", spec.name)
        if _is_lead:
            # A Codex Lead runs with the same autonomy flags as every
            # Codex pane. The #842 OS sandbox for a restricted Lead was
            # removed (2026-10-14): its Windows admin setup popped a UAC
            # prompt on every new machine and a Mac Lead never opened.
            # A restricted policy now reaches it through the Lead policy
            # text only — recorded truthfully as `codex_prompt`. Gemini/agy,
            # OpenCode and Cursor Leads are held the same way (`policy_prompt`).
            from . import lead_enforcement

            _mode = (
                (
                    lead_enforcement.MODE_CODEX_PROMPT
                    if spec.name == "codex"
                    else lead_enforcement.MODE_POLICY_PROMPT
                )
                if lead_enforcement.lead_is_restricted(project_ns)
                else lead_enforcement.MODE_NONE
            )
            _ps_lead = self._pane_state.get(_exit_key(project_ns, role_name))
            _readiness_file = getattr(_ps_lead, "lead_readiness_file", None)
            if _readiness_file:
                from . import lead_readiness

                lead_readiness.record_enforcement(_readiness_file, _mode)
            if _ps_lead is not None:
                _ps_lead.lead_enforcement_mode = _mode
            _log_event("lead_enforcement", project=project_ns, provider=spec.name, mode=_mode)
        if spec.name == "gemini":
            # #966: same linked-worktree gitdir as codex below — agy only
            # treats --add-dir paths as part of the workspace.
            _agy_common = _linked_worktree_common_dir(spawn_cwd)
            if _agy_common:
                autonomy_argv.extend(["--add-dir", _agy_common])
        if spec.name == "codex":
            # #784: central evidence/docs live outside the workspace.
            # Grant only this project's two directories, including resume.
            for env_key in ("TAKKUB_ARTIFACTS_DIR", "TAKKUB_DOCS_DIR"):
                writable_dir = env.get(env_key)
                if writable_dir:
                    autonomy_argv.extend(["--add-dir", writable_dir])
            # #947: in a linked worktree, `git add/commit` writes the index
            # under <main>/.git/worktrees/<name> and objects/refs under
            # <main>/.git — all outside the workspace-write sandbox, so the
            # pane could edit but never commit on its wt/ branch.
            common_git_dir = _linked_worktree_common_dir(spawn_cwd)
            if common_git_dir:
                autonomy_argv.extend(["--add-dir", common_git_dir])
        if spec.trust_argv is not None and spawn_cwd:
            # #730: Pass trusted folder config via session-scoped argv override (-c).
            # Codex 0.157.1 prompts "Trust this folder?" on untrusted directories,
            # which causes non-interactive panes to exit code 0 or stall.
            try:
                _cwd_resolved = pathlib.Path(spawn_cwd).resolve()
                _pretrust_root = _resolve_pane_pretrust_root(spawn_cwd, project_ns)
                if _pretrust_root is not None:
                    _root_resolved = pathlib.Path(_pretrust_root).resolve()
                    # Always trust the actual session cwd. Lead commonly
                    # launches at the registered root itself, where the
                    # old ancestor-only branch omitted trust_argv entirely.
                    # #1092: one call — a second `-c projects=` would
                    # replace the first.
                    _trusted = [str(_cwd_resolved)]
                    if _root_resolved != _cwd_resolved:
                        _trusted.insert(0, str(_root_resolved))
                    autonomy_argv.extend(spec.trust_argv(*_trusted))
            except Exception:
                pass
        # Default for providers with no model_flag (none currently in the
        # registry, but ProviderSpec allows it) — _resolve_teammate_effort
        # below still needs a value to check against
        # provider_spec._MODELS_WITHOUT_EFFORT.
        provider_model = ""
        model_argv: list[str] = []
        if spec.model_flag:
            from .core.routing import effective_model_for_v2
            from .provider_config import assign_model_override_error

            # A per-role model wins over the provider-level default; empty
            # falls through to the provider default, then the CLI's own.
            # The role model is resolved against the provider ACTUALLY
            # spawning (spec.name == effective_provider here), so a role
            # re-pointed at another CLI — or substituted to claude because
            # its own CLI is off/missing — never inherits a model id that
            # belongs to a different CLI.
            # Per-assign override is the narrowest choice and therefore
            # wins over the role setting, provider setting, and CLI default.
            # epic #309 Wave C: routed through core.routing's façade
            # instead of calling role_models/provider_models directly —
            # see core/routing/facade.py's effective_model_for_v2.
            provider_model = _ps_initial.model_override or (
                effective_model_for_v2(settings_role, spec.name, project=project_ns) or ""
            )
            if provider_model and (
                assign_model_override_error(settings_role, provider_model, project_ns, spec.name)
                or (
                    spec.model_id_pattern
                    and not re.fullmatch(spec.model_id_pattern, provider_model)
                )
            ):
                # #1056: an id this CLI cannot resolve (opencode needs
                # `provider/model`) would be handed over as is and the pane
                # would come up on some other model, or not at all. Leave the
                # CLI on its own default and say so.
                _log_event(
                    "spawn_model_id_rejected",
                    role=role_name,
                    project=project_ns,
                    provider=spec.name,
                    model=provider_model,
                )
                provider_model = ""
            if provider_model and spec.model_config_env:
                # #1036: this CLI's TUI takes its model from config, not argv.
                from .pane_instructions import merge_config_value

                env[spec.model_config_env] = merge_config_value(
                    env.get(spec.model_config_env), "model", provider_model
                )
            elif provider_model:
                model_argv.extend([spec.model_flag, provider_model])
        effort_argv: list[str] = []
        provider_effort = ""
        if not _is_lead:
            # Role tiers are provider-neutral for effort: a pane mapped to
            # agy or Codex should retain the role's low/medium/high setting
            # just like a Claude-backed pane. _resolve_teammate_effort
            # applies the full role-setting > env > tier precedence and
            # gates the result against what this provider/model actually
            # accepts — _append_provider_effort is then a no-op whenever
            # that resolves to "".
            provider_effort = _resolve_teammate_effort(
                settings_role,
                spec,
                provider_model,
                override=_ps_initial.effort_override or "",
                project=project_ns,
            )
            _append_provider_effort(effort_argv, spec, provider_effort)
        # #591: remember what this pane actually resolved to spawn with
        # for the header/tab "provider · model" display — a live-reported
        # model (when the CLI exposes one) takes precedence over this at
        # render time, see pane_provider_label.py.
        pane.model.spawn_model = provider_model
        pane.model.switched_model = ""
        pane.model.spawn_effort = provider_effort
        pane.model.spawn_model_explicit = bool(_ps_initial.model_override)
        # MCP injection (#100): dispatched per spec.mcp_adapter_variant —
        # codex gets native `-c mcp_servers.<name>.<key>=…` session
        # overrides; agy's "plugin_import" resolves to a documented no-op
        # (see mcp_bridge.py). Called for every provider so each branch
        # goes through the same adapter dispatch.
        #
        # codex's "session_override" variant is deny-by-default via an
        # unconditional `-c mcp_servers={}` prefix, verified sufficient
        # on its own against real codex-cli binaries 0.144.1/0.145.0/
        # 0.146.0 (mcp_bridge.py docstring). Only for an older/unparseable
        # codex build does it also need to resolve codex's own inherited
        # MCP set to disable each by name; if THAT resolution fails,
        # silently continuing would spawn the pane with whatever MCPs are
        # already sitting in ~/.codex/config.toml unfiltered — the exact
        # leak #100/#121 closed. Fail closed instead: refuse the spawn
        # with a message the Lead can see (mirrors the binary-discovery
        # failure return a few lines above), same as any other
        # pre-launch spawn abort. A recent, detected codex-cli never
        # reaches this failure mode at all — see McpResolutionError.
        from .mcp_bridge import McpResolutionError, mcp_argv_for_provider

        try:
            mcp_argv = mcp_argv_for_provider(
                spec.name,
                base_role,
                shard_idx,
                project_ns,
                provider_bin=provider_bin,
                cwd=spawn_cwd,
                env=env,
            )
        except McpResolutionError as exc:
            return False, (
                f"could not verify {spec.name}'s inherited MCP servers, so "
                f"{role_name} was not spawned (refusing to guess a deny-list): {exc}"
            )
        # #304 point 2: log what actually made it into this pane's argv —
        # separate from whether the provider binary goes on to connect it
        # (unobservable from here, see mcp_bridge.describe_mcp_handshake's
        # docstring) — so a shard whose spawn never got a browser MCP at
        # all is distinguishable from one that did but still failed to
        # connect at runtime.
        from .mcp_bridge import describe_mcp_handshake

        _handshake = describe_mcp_handshake(spec.name, mcp_argv)
        _log_event(
            "mcp_handshake_argv",
            role=role_name,
            base_role=base_role,
            shard=shard_idx,
            provider=spec.name,
            project=project_ns,
            **_handshake,
        )
        # #407: remember how many MCP servers this boot has to bring up so
        # the delivery boot-stall ceiling can scale with it.
        try:
            self._ps(f"{project_ns}::{role_name}").mcp_server_count = len(
                _handshake.get("server_names") or []
            )
        except Exception:
            pass
        # Project/session scoping (#132): opt-in per provider via
        # ProviderSpec.project_scope_flag — currently only gemini/agy,
        # whose own conversation history isn't keyed by cwd otherwise.
        # Never hardcode a provider name here; a future provider plugs
        # in by setting the three project_scope_* fields on its own spec.
        project_scope_argv: list[str] = []
        if spec.project_scope_flag and spec.project_scope_resolver:
            try:
                _scope_id = spec.project_scope_resolver(spawn_cwd)
            except Exception:
                _log.exception("project scope resolver failed for %s", spec.name)
                _scope_id = None
            if _scope_id:
                project_scope_argv.extend([spec.project_scope_flag, _scope_id])
                _log_event(
                    "provider_project_scope",
                    provider=spec.name,
                    resolved=_scope_id,
                )
            elif spec.project_scope_new_flag:
                project_scope_argv.append(spec.project_scope_new_flag)
                _log_event(
                    "provider_project_scope",
                    provider=spec.name,
                    resolved=None,
                    fallback=spec.project_scope_new_flag,
                )

        resume_argv: list[str] = []
        _ekey_spawn = _exit_key(project_ns, role_name)
        if not resume_uuid and spec.supports_resume and spec.session_resume_flag:
            _ps_pre = self._pane_state.get(_ekey_spawn)
            _prior_uuid = _ps_pre.session_uuid if _ps_pre is not None else None
            _prior_cwd = _ps_pre.session_uuid_cwd if _ps_pre is not None else ""
            _prior_exit = self._recent_exits.get(_ekey_spawn)
            _prior_provider = (_prior_exit.get("provider") if _prior_exit else None) or (
                getattr(_ps_pre, "session_provider", None) if _ps_pre is not None else None
            )
            if (
                _prior_uuid
                and _prior_cwd
                and _normalize_cwd_for_compare(_prior_cwd) == _normalize_cwd_for_compare(spawn_cwd)
                and _prior_exit is not None
                and (time.time() - _prior_exit.get("ts", 0)) < RESUME_WINDOW_SEC
                and _prior_provider == spec.name
                and not self._session_held_by_other_slot(_ekey_spawn, str(_prior_uuid))
            ):
                # #817: the remembered uuid can belong to ANOTHER provider
                # (a role that ran claude, then codex: done() paired the
                # stale claude uuid with provider=codex) or to a session
                # the CLI no longer has. `codex resume <missing>` exits 1
                # before the task lands → respawn crash-loop. Resume only
                # what this provider's own store can actually open.
                if _resume_uuid_matches_provider_cwd(
                    project_ns, spec.name, _prior_uuid, spawn_cwd, base_role
                ):
                    resume_uuid = _prior_uuid
                else:
                    _log_event(
                        "auto_resume_session_missing",
                        role=role_name,
                        project=project_ns,
                        provider=spec.name,
                        session_uuid=str(_prior_uuid)[:12],
                    )
                    _ps_pre.session_uuid = None
                    self._recent_exits.pop(_ekey_spawn, None)
                    getattr(self, "_last_session_uuid", {}).pop(_ekey_spawn, None)

        if resume_uuid:
            resume_argv.extend([spec.session_resume_flag, resume_uuid])
            _ps_new = self._ps(_ekey_spawn)
            _ps_new.session_uuid = resume_uuid
            _ps_new.session_uuid_cwd = spawn_cwd
            _ps_new.session_provider = spec.name
        else:
            # #817: a fresh conversation supersedes whatever this slot
            # last reported. Providers without a SessionStart report
            # (codex) would otherwise inherit the previous provider's
            # uuid via `_session_uuid_for` and done() would re-seed it.
            getattr(self, "_last_session_uuid", {}).pop(_ekey_spawn, None)

        tools_argv: list[str] = []
        if role_name != LEAD.name and spec.tools_flag:
            _tools = _teammate_builtin_tools()
            if _tools:
                tools_argv.extend([spec.tools_flag, ",".join(_tools)])

        autocompact_argv: list[str] = []
        if spec.autocompact_flag:
            _window = _teammate_autocompact()
            if _window:
                autocompact_argv.extend([spec.autocompact_flag, str(_window)])

        from .core.providers.plan import assemble_generic_argv

        provider_argv = assemble_generic_argv(
            provider_bin,
            provider_id=spec.name,
            cwd=spawn_cwd,
            autonomy_argv=autonomy_argv,
            model_argv=model_argv,
            effort_argv=effort_argv,
            mcp_argv=mcp_argv,
            instruction_argv=instruction_argv,
            project_scope_argv=project_scope_argv,
            resume_argv=resume_argv,
            autocompact_argv=autocompact_argv,
            tools_argv=tools_argv,
        )

        return self._launch_session(
            pane=pane,
            role_name=role_name,
            project_ns=project_ns,
            spawn_cwd=spawn_cwd,
            argv=provider_argv,
            env=env,
            pane_tok=_prov_tok,
            label=spec.name,
            cwd=cwd,
            project=project,
            _from_auto_respawn=_from_auto_respawn,
            _shard_total=_shard_total,
            codex_exit=spec.early_exit_watch,
            paste_chunking=(spec.paste_chunk_chars, spec.paste_chunk_delay_ms),
            auto_trust=spec.auto_trust,
            # #186: watch at least as long as this provider's own
            # cold-boot ready allowance, so a trust modal rendered late
            # in a slow boot (multi-role fan-out contention) still gets
            # auto-answered instead of outliving the watcher.
            auto_trust_wait_ms=max(30_000, spec.ready_wait_ms),
            resume_uuid=resume_uuid,
        )

    def _spawn_claude_resolve_cwd(
        self, PROVIDER_REGISTRY, _ps_initial, base_role, cwd, project_ns, role_name
    ):
        """Claude branch: resolve cwd/role file and regenerate the role context (extracted from `_spawn_once`, 2026-10-24)."""
        _initial_task_preloaded = None
        role_md_file = None
        # Resolve cwd:
        #   Lead          → repo root (so CLAUDE.md auto-discovery picks up the
        #                   Lead instructions at agent-takkub/CLAUDE.md)
        #   teammate      → explicit --cwd, else active project's role-matched
        #                   path (frontend→web, backend→api, ...), else the
        #                   role's runtime staging dir
        role_md_file: str | None = None
        if role_name == LEAD.name:
            # Lead works *on* the active project, not on the cockpit's own
            # source. cwd defaults to the project's root (common parent of
            # its `paths`) so claude reads the project's CLAUDE.md, runs
            # `git status` against the right repo, and tools land in the
            # user's actual codebase. The cockpit's CLAUDE.md (takkub
            # cheatsheet + role guide) is appended as system prompt so
            # Lead still knows about `takkub assign / send / done / ...`.
            _project_root = cwd or lead_cwd(project=project_ns)
            spawn_cwd = _project_root or str(DATA_HOME)
            # Render Lead's system prompt fresh each spawn so BLOCKED_DIRS
            # tracks whatever project is active in projects.json right now.
            # Skip injection when Lead has no project root at all (anchored at
            # the data home). A project whose root IS the data home — the dev
            # checkout working on itself — still gets its context: comparing
            # paths left that Lead with no policy and a denied first tool call.
            if _project_root:
                try:
                    post_compact_brief = self._build_post_compact_brief(project_ns)
                    # #903: the Required policy docs ride in the system prompt
                    # too — it survives compaction, so `takkub context read`
                    # at an unchanged revision no longer reprints ~60 KB.
                    # Any failure here just leaves the read printing in full.
                    from . import lead_readiness as _lr

                    _policy_docs, _policy_rev = "", ""
                    _readiness_path = getattr(_ps_initial, "lead_readiness_file", None)
                    if _readiness_path:
                        try:
                            _policy_docs, _policy_rev = _lr.docs_for_system_prompt(_readiness_path)
                        except Exception:
                            _log.exception("could not embed Lead policy docs; read stays full")
                            _policy_docs, _policy_rev = "", ""
                    role_md_file = _render_lead_context(
                        project_ns,
                        post_compact_brief=post_compact_brief,
                        claude_cwd=spawn_cwd,
                        extra_text=_policy_docs,
                    )
                    if role_md_file and _policy_docs and _readiness_path:
                        _lr.mark_embedded(_readiness_path, _policy_rev)
                except Exception:
                    _log.exception("could not render Claude Lead context; spawning without it")
                    role_md_file = None
        else:
            try:
                staging = agent_role_dir(base_role)
                role_context_available = True
                _prune_stale_spawn_snapshots(
                    staging, _active_spawn_scope_hashes(self._panes_by_project)
                )
            except OSError:
                _log.exception(
                    "could not prepare role context for %s; spawning without it", base_role
                )
                staging = DATA_HOME
                role_context_available = False
            spawn_cwd = cwd or default_cwd_for_role(base_role, project=project_ns) or str(staging)
            # When cwd is a project path, claude auto-discovers the project's
            # CLAUDE.md, not the role's specialist override. Pass the role's
            # markdown to --append-system-prompt-file so the specialist rules
            # always apply regardless of where we land. (Using the *file*
            # variant avoids command-line escaping problems with multiline
            # markdown containing backticks, asterisks, and Thai text.)
            role_md_path = staging / "CLAUDE.md"
            try:
                role_context_exists = role_context_available and role_md_path.exists()
            except Exception:
                _log.exception(
                    "could not inspect role context for %s; spawning without it", base_role
                )
                role_context_exists = False
                role_md_file = None
            if role_context_exists:
                # agent_role_dir() always rewrites CLAUDE.md fresh from the source
                # .claude/agents/<role>.md, so these injections never accumulate.
                # Build the whole appendix, then write once.
                try:
                    _existing_md = role_md_path.read_text(encoding="utf-8")
                except Exception:
                    _log.exception(
                        "could not read role context for %s; spawning without it", base_role
                    )
                    _existing_md = ""
                    role_context_available = False
                _appendix = _TASK_EXECUTION_CONTEXT
                # Issue #33: pointer to Lead's project-memory so the teammate can
                # read domain rules (package manager, ports, vendor patterns) on
                # demand without relying on Lead to echo them in every task spec.
                try:
                    _mem_path = _resolve_project_memory(
                        lead_cwd(project_ns) or spawn_cwd, project_ns=project_ns
                    )
                except Exception:
                    _log.exception(
                        "could not resolve project memory for %s; spawning without role context",
                        base_role,
                    )
                    _mem_path = None
                    role_context_available = False
                    role_md_file = None
                if _mem_path is not None:
                    # #690: one wording shared with the non-claude AGENTS.md path.
                    _appendix += memory_prompt.project_memory_block(_mem_path)
                # Per-(role × project) learned memory: this role's OWN accumulated
                # notes for THIS project (conventions, gotchas, decisions; qa: test
                # login/flow). Read-on-spawn + append-on-learn so each role grows
                # into its project instead of starting cold every spawn.
                try:
                    from .role_memory import ensure_role_memory

                    _role_mem = ensure_role_memory(project_ns, base_role)
                except Exception:
                    _role_mem = None
                if _role_mem is not None:
                    # Inline the learned-notes CONTENT (not just a pointer) so the
                    # pane literally sees its project knowledge from token 0 and
                    # cannot skip a Read() under an urgent "เริ่มทันที" task — the
                    # root cause of teammates re-discovering known facts every spawn.
                    # Capped so a large accumulated file can't bloat the prompt; the
                    # pane is told to Read() the full file when truncated.
                    # NOTE: the notes text is *concatenated*, never f-string-
                    # interpolated, because role-memory legitimately contains literal
                    # braces (e.g. Go templates `{{.State.Health.Status}}`) that
                    # would raise on an f-string.
                    try:
                        _mem_text = _role_mem.read_text(encoding="utf-8", errors="replace")
                    except Exception:
                        _mem_text = ""
                    # tok-5: a freshly-seeded file is just the skeleton (bare `-`
                    # placeholders, no learned bullets). Inlining the whole empty
                    # skeleton + the long "อย่าเดา/ค้นใหม่" wrapper costs ~100-150
                    # tok/spawn for zero knowledge. When there's no real content
                    # yet, emit a one-line pointer instead; the full inline block
                    # returns the moment the role appends its first note.
                    try:
                        from .role_memory import has_learned_content

                        has_role_memory = has_learned_content(_mem_text, project_ns, base_role)
                    except Exception:
                        _log.exception(
                            "could not render learned role context for %s; spawning without it",
                            base_role,
                        )
                        has_role_memory = False
                        role_context_available = False
                        role_md_file = None

                    if not has_role_memory:
                        # No real notes yet — a one-line pointer instead of dumping
                        # the empty skeleton + long wrapper. The full inline block
                        # below returns the moment this role appends its first note.
                        _appendix += (
                            "\n\n---\n\n"
                            f"## 🧠 Your learned notes ({base_role} · this project)\n\n"
                            "ยังไม่มี learned notes สำหรับโปรเจคนี้ — เมื่อเจอสิ่งที่ไม่ obvious "
                            "(pattern, pitfall, login/flow, decision) → **append สั้นๆ** ลงไฟล์ "
                            f"`{_role_mem}` ด้วย Edit/Write เพื่อให้รอบหน้าเร็วขึ้น "
                            "(เก็บเฉพาะของจริงที่มีค่า อย่าซ้ำ code/git)\n"
                        )
                    else:
                        _MEM_MAX_LINES = 200
                        _mem_all = _mem_text.splitlines()
                        # Keep the TAIL (newest) — notes are appended at the bottom,
                        # so a head slice would drop the freshest learnings first
                        # (#43). role_memory curation normally keeps the file under
                        # this cap; this slice is just a safety net for a large file.
                        _mem_shown = "\n".join(_mem_all[-_MEM_MAX_LINES:])
                        _trunc = (
                            f"\n\n> ⚠️ ตัดมา {_MEM_MAX_LINES}/{len(_mem_all)} บรรทัดท้ายสุด — "
                            f'อ่านเต็มด้วย `Read("{_role_mem}")`'
                            if len(_mem_all) > _MEM_MAX_LINES
                            else ""
                        )
                        _appendix += (
                            "\n\n---\n\n"
                            f"## 🧠 Your learned notes ({base_role} · this project)\n\n"
                            f"ความรู้ที่ **คุณ ({base_role}) สะสมไว้กับโปรเจคนี้** "
                            "(สะสมข้ามรอบงาน) — **นี่คือสิ่งที่คุณรู้เกี่ยวกับโปรเจคนี้แล้ว "
                            "อย่าเดา/ค้นใหม่ในสิ่งที่อยู่ด้านล่างนี้:**\n\n"
                            "<learned-notes>\n"
                            + _mem_shown
                            + "\n</learned-notes>"
                            + _trunc
                            + "\n\n"
                            "**เมื่อเจอสิ่งที่ไม่ obvious** (pattern, pitfall, login/flow, "
                            "decision) ที่ยังไม่มีด้านบน → **append สั้นๆ** ลงไฟล์ "
                            f"`{_role_mem}` ด้วย Edit/Write เพื่อให้รอบหน้าเร็วขึ้น "
                            "เก็บเฉพาะของจริงที่มีค่า อย่าซ้ำ code/git\n"
                        )
                    # One-shot distill nudge (#distill): curation already had to
                    # cut real entries out to the L2 archive since last spawn —
                    # ask THIS pane (it just read the notes above and has full
                    # project context) to consolidate before appending more,
                    # instead of letting age-based trimming keep quietly
                    # discarding knowledge from the L1 spawn-prompt inject.
                    try:
                        from .role_memory import consume_distill_pending

                        if consume_distill_pending(project_ns, base_role):
                            _appendix += (
                                "\n> ⚠️ **memory ใกล้เต็ม — เพิ่งตัดความรู้เก่าบางรายการออกไป "
                                "archive แล้ว (เนื้อเต็มยังค้นได้ด้วย `takkub search`).** ก่อน append "
                                "ใหม่ ลองกลั่นของเดิมด้านบนก่อน: รวม bullet เรื่องเดียวกันเป็นข้อเดียว "
                                "ตัดคำฟุ่มเฟือย เก็บใจความเดิมในเนื้อที่น้อยลง แล้ว Write ทับไฟล์เดิม.\n"
                            )
                    except Exception:
                        _log.exception(
                            "could not check distill-pending flag for %s; spawning without it",
                            base_role,
                        )
                # Skill Matrix (#103 phase 4): a role's own Skill tool already
                # auto-discovers .claude/skills/ project-wide regardless of
                # this policy — this appendix just names which ones the
                # operator flagged as relevant to THIS role, so it reads them
                # proactively instead of waiting to stumble onto them.
                try:
                    from . import skill_policy

                    _appendix += skill_policy.render_skill_appendix(
                        base_role,
                        _skill_roots_for_project(project_ns, spawn_cwd),
                        PROVIDER_REGISTRY["claude"].context_strategy,
                    )
                    _appendix += _learned_skill_index(project_ns, "claude")
                except Exception:
                    _log.exception(
                        "could not render skill role context for %s; spawning without it",
                        base_role,
                    )
                    role_context_available = False
                    role_md_file = None
                # Big-file hygiene: every teammate gets the same guard the Lead
                # does — a teammate assigned to port a 2.7MB game file would
                # otherwise Read it wholesale and balloon its own per-turn
                # context (re-charged as cache_read each turn). Always-on.
                _appendix += BIG_FILE_GUARD
                # #621: same team response-language directive Lead gets —
                # `None` under "as-typed" (no override) omits the block.
                try:
                    from .response_language import prompt_directive as _lang_directive

                    _lang_line = _lang_directive()
                    if _lang_line:
                        _appendix += f"""

---

## 🗣️ ภาษาที่ตอบ (#621)

{_lang_line}"""
                except Exception:
                    _log.exception(
                        "could not resolve response-language directive for %s", base_role
                    )
                # Stale-file race guard (teammate-only): recognise the
                # "File has been modified since read" loop caused by a running
                # dev-server/IDE watcher and stop it instead of retry-looping
                # for minutes. Lead delegates and rarely bulk-edits, so it's
                # omitted there to save spawn tokens. Also gated per-role
                # (#250) on `role_needs_stale_file_guard` — a role proven to
                # never hold an Edit/Write tool (see config.py's
                # `_NO_FILE_EDIT_ROLES`) can never hit this race in the first
                # place; fail-safe default keeps the guard for every other
                # (including unrecognised/custom) role name.
                if role_needs_stale_file_guard(base_role):
                    _appendix += STALE_FILE_GUARD
                # Permission-gate awareness (#243): surface this project's
                # `.claude/settings.json` permissions.ask rules + gate-free
                # alternatives so the pane reports FAILED instead of typing a
                # gated command and stalling on an unanswered y/N prompt —
                # fatal in an unattended overnight run. No-op appendix when
                # the project sets no ask rules.
                try:
                    from .permission_gates import render_claude_gate_appendix

                    _appendix += render_claude_gate_appendix(spawn_cwd)
                except Exception:
                    _log.exception(
                        "could not resolve permission gates for %s; omitting gate guard",
                        base_role,
                    )
                if role_context_available:
                    try:
                        if _appendix:
                            role_md_path.write_text(_existing_md + _appendix, encoding="utf-8")
                        role_md_file = str(role_md_path)
                    except Exception:
                        _log.exception(
                            "could not write role context for %s; spawning without it", base_role
                        )
                        role_md_file = None

        _ps_prompt = self._ps(_exit_key(project_ns, role_name))
        _pending_spawn_task = (
            _ps_prompt.spawn_initial_task
            if _ps_prompt.spawn_initial_task_state == "pending"
            else None
        )
        # Always run the regeneration helper, even with no pending task: its
        # strip-first contract guarantees respawn/resume never inherits a task
        # block left by a prior spawn.
        _prepared_prompt_file = None
        _cached_prompt_file = _ps_prompt.spawn_initial_prompt_file
        if (
            _pending_spawn_task is not None
            and _cached_prompt_file
            and pathlib.Path(_cached_prompt_file).is_file()
        ):
            # A Tier-2 gate retry is still the same pending native spawn; reuse
            # its immutable per-spawn file instead of leaking one copy per poll.
            _prepared_prompt_file = _cached_prompt_file
        else:
            _spawn_prompt_output = None
            if role_md_file:
                _role_prompt_path = pathlib.Path(role_md_file)
                _pane_scope = hashlib.sha256(f"{project_ns}\0{role_name}".encode()).hexdigest()[:16]
                _spawn_prompt_output = str(
                    _role_prompt_path.with_name(
                        f"{_role_prompt_path.stem}.spawn-{_pane_scope}{_role_prompt_path.suffix}"
                    )
                )
            _prepared_prompt_file = _prepare_spawn_system_prompt(
                role_md_file,
                _pending_spawn_task,
                output_file=_spawn_prompt_output,
            )
            if _pending_spawn_task is not None and _prepared_prompt_file is not None:
                _ps_prompt.spawn_initial_prompt_file = _prepared_prompt_file
        _initial_task_preloaded = (
            _pending_spawn_task is not None and _prepared_prompt_file is not None
        )
        if _prepared_prompt_file is not None:
            role_md_file = _prepared_prompt_file
        return _initial_task_preloaded, role_md_file, spawn_cwd

    def _spawn_claude_build_env(
        self,
        CLAUDE,
        _build_lead_env,
        _build_pane_env,
        _ps_initial,
        _shard_total,
        base_role,
        claude,
        pane,
        project_ns,
        role_name,
        shard_idx,
    ):
        """Claude branch: account/shard/project/capability env for the pane (extracted from `_spawn_once`, 2026-10-24)."""
        pane_tok = None
        env = _build_lead_env(project_ns) if role_name == LEAD.name else _build_pane_env(project_ns)
        env["TAKKUB_ROLE"] = role_name
        if role_name == LEAD.name:
            env["TAKKUB_LEAD_READINESS_FILE"] = _ps_initial.lead_readiness_file
        apply_chrome_bin(env, base_role)
        apply_agent_browser_env(env, base_role, role_name, project_ns)
        # A pane moved to another Claude account after a usage limit runs on
        # that account (its own curated dir — never the project's).
        _claude_account = _ps_initial.account_override or _account_for_spawn(project_ns, CLAUDE)
        _ps_initial.account_override = _claude_account
        inject_user_profile_env(env, project_ns, account=_claude_account)
        inject_curated_claude_config_dir(env, project_ns, account=_claude_account)
        inject_claude_project_dir_name_env(env, project_ns, claude, base_role)
        inject_provider_no_autoupdate_env(env, CLAUDE)
        from .core.routing.flag import v2_router_enabled

        # Same rule as the generic branch: a switched account beats the V2
        # router's project-account pick.
        if v2_router_enabled() and not _claude_account:
            _apply_v2_account_env_override(env, CLAUDE, project_ns, role_name)
        pane._spawn_account = _claude_account
        # Shard env: let the agent know its instance identity vs behaviour identity.
        # TAKKUB_BASE_ROLE = base role name (loads qa.md, correct Chrome config, etc.)
        # TAKKUB_SHARD     = this shard's 1-based index (None-string when not a shard)
        # TAKKUB_SHARD_TOTAL = total shards in the fan-out group
        env["TAKKUB_BASE_ROLE"] = base_role
        if shard_idx is not None:
            env["TAKKUB_SHARD"] = str(shard_idx)
            if _shard_total > 0:
                env["TAKKUB_SHARD_TOTAL"] = str(_shard_total)
        _stamp_subagent_fanout_env(env, int(_ps_initial.subagent_fanout or 0))
        # Tag the pane with its project so the `takkub` CLI inside the
        # session can stamp every JSON request with `from_project`. The
        # cli_server uses that to scope routing to panes in the *same*
        # project — under the multi-tab refactor a Lead in project-a
        # mustn't accidentally send to a backend pane that belongs to project-b.
        env["TAKKUB_PROJECT"] = project_ns
        # pane_tok is only assigned in the else branch (non-Lead).  Pre-bind to
        # None so the Lead path through _toctou_redefer can pass it safely
        # without triggering UnboundLocalError on a Tier 2 final-gate block.
        pane_tok = None
        # Inject the Lead capability token only into the Lead pane so its
        # takkub CLI can authenticate Lead-only server commands. Teammates
        # don't get this env var — the server will reject their Lead-only
        # requests even if they dial the TCP socket directly.
        if role_name == LEAD.name:
            env["TAKKUB_LEAD_TOKEN"] = self._lead_token
        else:
            # Per-pane capability token — injected into every non-Lead pane so its
            # takkub CLI can authenticate send/done requests. The IPC server derives
            # caller identity from this token instead of trusting the caller-supplied
            # `from`/`from_project` fields, preventing a compromised or forged pane
            # from impersonating another role or project.
            pane_tok = self._mint_pane_token(env, project_ns, role_name)
        bin_dir = _pane_cli_bin_dir()
        env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
        # #642: a pane whose shell is WSL/git-bash resolves `takkub` to the
        # npm shim and then fails with "exec: node: not found" because that
        # shim needs the Windows node on ITS OWN path — the pane then loops
        # on `takkub done --fail` and never picks up another task. Hand every
        # pane the absolute CLI location so a shell that cannot use PATH can
        # still reach it (the role prompts point at this variable).
        env["TAKKUB_CLI_BIN_DIR"] = bin_dir

        # If rtk lives somewhere `shutil.which` can't see (typical when
        # pythonw inherits a thinner PATH than the cmd that spawned the
        # cockpit), prepend its directory so the Bash PreToolUse hook that
        # may sit in the project's .claude/settings.json can still execute
        # `rtk hook claude` from within the pane.
        try:
            from .rtk_helper import find_rtk_binary

            rtk_path = find_rtk_binary()
        except Exception:
            rtk_path = None
        if rtk_path:
            rtk_dir = str(pathlib.Path(rtk_path).resolve().parent)
            if rtk_dir not in env["PATH"].split(os.pathsep):
                env["PATH"] = rtk_dir + os.pathsep + env["PATH"]
        return env, pane_tok

    def _spawn_claude_settings_flags(self, CLAUDE, _log_event, _ps_initial, project_ns, role_name):
        """Claude branch: --setting-sources and permission-mode flags (extracted from `_spawn_once`, 2026-10-24)."""
        settings_argv = None
        sources = None
        # --setting-sources controls which settings.json layers claude loads.
        # We default to `project,local` (skip ~/.claude/settings.json) because
        # the claude-obsidian plugin currently ships a SessionStart hook that
        # crashes with `ToolUseContext is required for prompt hooks. This is a
        # bug.` whenever it fires inside a cockpit-spawned session.
        #
        # To still give agents access to superpowers + agent-skills, we hand
        # those plugins to claude *explicitly* via --plugin-dir (see below).
        # Override the whole policy with TAKKUB_SETTING_SOURCES env var.
        sources = os.environ.get("TAKKUB_SETTING_SOURCES", "project,local")
        # Both Lead and teammates run with --dangerously-skip-permissions.
        # The write-boundary for Lead (don't touch project paths) is now a
        # soft policy in CLAUDE.md only — the previous deny-rule guard was
        # removed because the per-Bash / per-tool permission prompts it
        # exposed broke flow ("ต้องกด enter ตลอด ๆ งานไม่จบ").
        # Wire Stop/Notification hooks → `takkub _hook` so the orchestrator gets
        # an authoritative turn-end/idle signal for THIS pane instead of relying
        # solely on PTY-scraping's next poll tick. `--settings` takes a file path
        # here (not inline JSON) to sidestep Windows argv-quoting risk for a
        # JSON string (see hook_wiring.py docstring). Applies to every claude-
        # backed pane (Lead + teammates); codex/gemini/shell panes returned
        # earlier and never reach this branch. Same file also stamps
        # `remoteControlAtStartup` (#458) — without it Claude Code 2.1.251
        # defaults rc to on for every pane, not just Lead.
        settings_argv: list[str] = []
        try:
            from .hook_wiring import (
                ensure_hook_settings_file,
                role_wants_concise,
                role_wants_remote_control,
            )

            _is_lead_role = role_name == LEAD.name
            _concise = role_wants_concise(role_name, is_lead=_is_lead_role)
            _remote_control = role_wants_remote_control(role_name, is_lead=_is_lead_role)
            settings_argv.extend(
                [
                    "--settings",
                    ensure_hook_settings_file(
                        concise=_concise,
                        remote_control=_remote_control,
                    ),
                ]
            )
        except Exception:
            # hook wiring must never block an ordinary spawn
            pass
        if role_name == LEAD.name:
            from . import lead_enforcement, lead_readiness

            # The Lead edit guard and pane_guard are wired through
            # --settings; without that file the Lead has no guard at all.
            _claude_mode = (
                lead_enforcement.MODE_CLAUDE_HOOKS if settings_argv else lead_enforcement.MODE_NONE
            )
            if _ps_initial.lead_readiness_file:
                lead_readiness.record_enforcement(_ps_initial.lead_readiness_file, _claude_mode)
            _ps_initial.lead_enforcement_mode = _claude_mode
            _log_event("lead_enforcement", project=project_ns, provider=CLAUDE, mode=_claude_mode)
        return settings_argv, sources

    def _spawn_claude_model_and_tools(
        self,
        CLAUDE,
        PROVIDER_REGISTRY,
        _log_event,
        _ps_initial,
        base_role,
        env,
        pane,
        project_ns,
        role_md_file,
        role_name,
        settings_role,
        shard_idx,
        spawn_cwd,
    ):
        """Claude branch: model tier, plugin allowlist, MCP config, tool deny-list (extracted from `_spawn_once`, 2026-10-24)."""
        _claude_mcp_argv = None
        denied_tools_argv = None
        disallowed_tools_argv = None
        fallback_argv = None
        plugin_dir_argv = None
        system_prompt_argv = None
        # Teammate model tier — picked PER ROLE (see _ROLE_MODEL_TIERS above),
        # not one flat tier for everyone. Lead does orchestration and stays on
        # the user's default model + effort. Teammates default to Sonnet 4.6
        # medium (roughly 1.5-2x Opus speed with enough reasoning for refactors
        # / integrations without subtle-bug rework), except where a miss is
        # expensive: gate roles (reviewer, critic) run Opus high, and
        # correctness-sensitive impl (backend, devops) runs Sonnet high. The
        # cockpit owner is on Claude Max (per-token cost irrelevant), so the
        # only tradeoff for spending a bigger tier is latency — which we accept
        # on the low-frequency gate/correctness roles and avoid on the
        # high-frequency execution roles. The global env vars below override
        # the per-role default for ALL roles at once when explicitly set:
        #
        #   TAKKUB_TEAMMATE_MODEL=""                   → no --model (user default)
        #   TAKKUB_TEAMMATE_MODEL="claude-haiku-4-5"   → force fastest tier everywhere
        #   TAKKUB_TEAMMATE_MODEL="claude-opus-4-8"    → force Opus everywhere
        #   TAKKUB_TEAMMATE_EFFORT=""                  → no --effort
        #   TAKKUB_TEAMMATE_EFFORT="high"              → force high effort everywhere
        model_argv: list[str] = []
        effort_argv: list[str] = []
        fallback_argv: list[str] = []
        disallowed_tools_argv: list[str] = []
        if role_name != LEAD.name:
            # effort's own tier default is looked up inside
            # _resolve_teammate_effort below (needs the role, not this tuple).
            tier_model, _tier_effort, tier_fallback = _teammate_tier(base_role)
            if _ps_initial.model_override:
                # --model on this assign is narrower than every persistent or
                # process-wide setting, including TAKKUB_TEAMMATE_MODEL — a
                # deliberate one-off override, so it goes on the argv flag
                # (highest precedence, beats even a saved /model choice) and
                # not through the ANTHROPIC_DEFAULT_MODEL pin below (#318).
                teammate_model = _ps_initial.model_override
                teammate_model = _remap_pinned_model(teammate_model, env)
                if teammate_model:
                    model_argv.extend(["--model", teammate_model])
            elif "TAKKUB_TEAMMATE_MODEL" in os.environ:
                # An explicitly empty value means "use the Claude CLI default"
                # and must not be replaced by provider configuration. Same
                # explicit-operator-force reasoning as model_override above.
                teammate_model = os.environ["TAKKUB_TEAMMATE_MODEL"].strip()
                teammate_model = _remap_pinned_model(teammate_model, env)
                if teammate_model:
                    model_argv.extend(["--model", teammate_model])
            else:
                from .core.routing import effective_model_for_v2
                from .provider_config import CLAUDE

                # Precedence: per-role model > claude provider-level model >
                # the role's tier default. Reaching this branch means claude is
                # the effective provider (a non-claude role that degraded to a
                # claude substitute lands here too), so the role model only
                # applies when it was chosen FOR claude.
                #
                # #318: this persistent pin is injected as ANTHROPIC_DEFAULT_MODEL
                # (see pane_env.apply_default_model), not --model — --model would
                # win over a model the user saved with /model on every spawn AND
                # every crash-respawn --resume, so a teammate could never actually
                # keep a model its own session picked.
                #
                # epic #309 Wave C: routed through core.routing's façade
                # instead of calling role_models/provider_models directly —
                # see core/routing/facade.py's effective_model_for_v2.
                teammate_model = (
                    effective_model_for_v2(settings_role, CLAUDE, project=project_ns) or tier_model
                ).strip()
                teammate_model = _remap_pinned_model(teammate_model, env)
                apply_default_model(env, teammate_model)
            # Precedence + provider/model gating: see _resolve_teammate_effort's
            # own docstring (same resolver the generic provider branch above
            # uses — role setting > TAKKUB_TEAMMATE_EFFORT > tier default,
            # then gated so e.g. claude-haiku-4-5 never gets --effort).
            teammate_effort = _resolve_teammate_effort(
                settings_role,
                PROVIDER_REGISTRY[CLAUDE],
                teammate_model,
                override=_ps_initial.effort_override or "",
                project=project_ns,
            )
            _append_provider_effort(
                effort_argv,
                PROVIDER_REGISTRY[CLAUDE],
                teammate_effort,
            )
            # #591: same bookkeeping as the generic provider branch above —
            # explicit covers both the per-assign override and the
            # TAKKUB_TEAMMATE_MODEL env force (model_argv branches).
            pane.model.spawn_model = teammate_model
            pane.model.switched_model = ""
            pane.model.spawn_effort = teammate_effort
            pane.model.spawn_model_explicit = bool(_ps_initial.model_override) or (
                "TAKKUB_TEAMMATE_MODEL" in os.environ
            )
            # Graceful degradation under load. When the teammate's model is
            # overloaded (HTTP 529) or not found, claude switches to this
            # model for the rest of the session instead of hard-failing the
            # turn (CC 2.1.152 made the switch session-wide; 2.1.144 made it
            # survive /bg + detach). Matters in a multi-pane cockpit where
            # 4-8 panes can hit the Max rate ceiling at the same instant —
            # a falling-back pane keeps working one tier down (per _teammate_tier:
            # Sonnet roles → Haiku, Opus gate roles → Sonnet) rather than
            # erroring mid-task and forcing a respawn. Set
            # TAKKUB_TEAMMATE_FALLBACK="" to disable, or to another model id.
            teammate_fallback = _resolve_fallback_model(
                "TAKKUB_TEAMMATE_FALLBACK", tier_fallback, teammate_model, env
            )
            if teammate_fallback:
                fallback_argv.extend(["--fallback-model", teammate_fallback])
            # Hard-enforce the pane-mode side of #268 at the CLI level. Native
            # subagent mode runs under Lead and never reaches this spawn branch.
            # Teammate panes stay restricted; the Lead remains unrestricted. Override/clear via
            # TAKKUB_TEAMMATE_DISALLOWED_TOOLS (see _teammate_disallowed_tools).
            _disallowed_tools = _teammate_disallowed_tools()
            # #641: a subagent fan-out pane is the one teammate allowed to
            # spawn native children — drop the Agent deny for it only.
            _, _disallowed_tools = _fanout_tool_lists(
                [], _disallowed_tools, int(_ps_initial.subagent_fanout or 0)
            )
            if _disallowed_tools:
                disallowed_tools_argv.extend(["--disallowedTools", *_disallowed_tools])
        else:
            # Lead normally rides the user's default model (Opus on this
            # install) with no --model flag. Under a Pro plan that default may
            # be the [1m] 1M-context variant, which Pro can't reach (usage
            # credits required) and which hard-errors the turn. Pin the Lead
            # to a standard-context model in that case (see plan_tier).
            #
            # Settings renders a model picker for Lead like any other role, so
            # honour it here with the same precedence teammates use — role >
            # provider > plan-tier pin — otherwise choosing a Lead model is a
            # silent no-op on a claude Lead while it works on a non-claude one
            # (that path goes through the generic branch above).
            from .core.routing import effective_model_for_v2
            from .provider_config import CLAUDE as _CLAUDE

            if _ps_initial.model_override:
                # Deliberate one-off override — same argv-flag reasoning as
                # the teammate branch above (#318).
                lead_model = _remap_pinned_model(_ps_initial.model_override, env)
                if lead_model:
                    model_argv.extend(["--model", lead_model])
            else:
                # #318: a role/provider pin or the Pro [1m]-avoidance safety
                # net (_lead_model_override) is a *default*, not a forced
                # override, so it goes through ANTHROPIC_DEFAULT_MODEL — same
                # reasoning as the teammate branch — instead of --model, which
                # would clobber a model the Lead's operator saved with /model.
                #
                # epic #309 Wave C: routed through core.routing's façade
                # instead of calling role_models/provider_models directly —
                # see core/routing/facade.py's effective_model_for_v2.
                lead_model = (
                    effective_model_for_v2(role_name, _CLAUDE, project=project_ns)
                    or _lead_model_override()
                )
                if lead_model:
                    lead_model = _remap_pinned_model(lead_model, env)
                    apply_default_model(env, lead_model)
            # Degrade to Sonnet on overload/not-found so orchestration keeps
            # moving during peak load instead of the Lead turn erroring out
            # — the Lead is the single pane the user is actually talking to,
            # so a hard failure there stalls the whole session. Set
            # TAKKUB_LEAD_FALLBACK="" to disable.
            lead_fallback = _resolve_fallback_model(
                "TAKKUB_LEAD_FALLBACK", _LEAD_FALLBACK_DEFAULT, lead_model or "", env
            )
            if lead_fallback:
                fallback_argv.extend(["--fallback-model", lead_fallback])
            # #591: Lead never gets --effort (rides the user's own default).
            pane.model.spawn_model = lead_model
            pane.model.switched_model = ""
            pane.model.spawn_effort = ""
            pane.model.spawn_model_explicit = bool(_ps_initial.model_override)

        # Explicit plugin allowlist (skip the broken claude-obsidian hook).
        # Set TAKKUB_EXTRA_PLUGINS env var to a `;`-separated list of plugin
        # root dirs (must each contain `.claude-plugin/plugin.json`) to add
        # more, or set it to empty string to suppress the defaults.
        plugin_default = ";".join(_default_plugin_dirs(base_role, project=project_ns))
        plugin_dirs_raw = os.environ.get("TAKKUB_EXTRA_PLUGINS", plugin_default)
        plugin_dir_argv: list[str] = []
        for pdir in [p.strip() for p in plugin_dirs_raw.split(";") if p.strip()]:
            if (pathlib.Path(pdir) / ".claude-plugin" / "plugin.json").exists():
                plugin_dir_argv.extend(["--plugin-dir", pdir])
        _claude_system_prompt_flag = PROVIDER_REGISTRY[CLAUDE].system_prompt_flag
        system_prompt_argv: list[str] = []
        if role_md_file and _claude_system_prompt_flag:
            system_prompt_argv.extend([_claude_system_prompt_flag, role_md_file])

        # (Lead write-boundary used to inject a per-project deny-rule
        # settings file here. Removed when Lead switched to
        # --dangerously-skip-permissions: deny rules are bypassed under
        # that flag anyway, so the file would have been ignored. The
        # write boundary is now a soft policy in CLAUDE.md.)

        # Inject the cockpit's shared MCP config so every spawned claude
        # session has the right MCPs available regardless of what the
        # project's own `.claude/settings.json` contains. Uses role-aware
        # filter so browser MCPs (~15k tokens of tool schemas) only load
        # for roles that actually do UI work (qa/critic/designer). Lead and
        # other roles get a smaller filtered config. Roles with no policy
        # fall back to the full master file. Skipped silently if there's
        # no config yet.
        #
        # Every pane: browser roles (qa/critic/designer) get a PERSISTENT
        # per-(project, role[, shard]) browser profile so the browser remembers
        # its session/cookies across runs (no more re-login every test) and
        # parallel shards don't collide on one Chrome profile lock (#39).
        # Non-browser roles fall through to their plain role-variant config.
        #
        # Routed through mcp_bridge.py (issue #100) — same adapter call every
        # provider branch uses, dispatched by PROVIDER_REGISTRY's
        # mcp_adapter_variant; claude's own resulting argv is byte-identical
        # to the pre-#100 inline `--mcp-config`/`--strict-mcp-config` code.
        from .mcp_bridge import describe_mcp_handshake, mcp_argv_for_provider

        _claude_mcp_argv = mcp_argv_for_provider(
            "claude", base_role, shard_idx, project_ns, cwd=spawn_cwd
        )
        # #304 point 2 — see the matching call in the generic provider branch
        # above for why this is argv-time evidence, not a live connect probe.
        _log_event(
            "mcp_handshake_argv",
            role=role_name,
            base_role=base_role,
            shard=shard_idx,
            provider="claude",
            project=project_ns,
            **describe_mcp_handshake("claude", _claude_mcp_argv),
        )

        # Hard-deny built-in tools that don't fit the cockpit's
        # delegation model:
        #
        #   Task             — every pane. Lead delegates via `takkub
        #                      assign`, never via the built-in subagent
        #                      dispatcher. Teammates are already
        #                      specialists and don't need to fan out
        #                      further. Override with TAKKUB_ALLOW_TASK=1
        #                      for workflows that genuinely need
        #                      superpowers' parallel-agents skill.
        #
        #   AskUserQuestion  — *teammate* panes only. The tool opens a
        #                      blocking interactive dropdown in the
        #                      pane, which the cockpit owner has to
        #                      click through manually. The whole point
        #                      of teammate panes is that *Lead* talks
        #                      to the user; teammates should bounce
        #                      questions to Lead via
        #                      `takkub send --to lead "..."`. Lead's
        #                      own pane keeps AskUserQuestion enabled
        #                      because that's the legitimate channel to
        #                      the cockpit owner.
        denied: list[str] = []
        # #641: the tool is `Agent` on current Claude Code (`Task` still works
        # as an alias); a subagent fan-out pane keeps it instead of denying it.
        # Teammates only: the Lead's own `assign --mode subagent` flow needs
        # the tool (lead_context "CONDITIONAL SUBAGENT RULE").
        if (
            role_name != LEAD.name
            and os.environ.get("TAKKUB_ALLOW_TASK", "0") != "1"
            and int(_ps_initial.subagent_fanout or 0) <= 0
        ):
            denied.append(CLAUDE_SUBAGENT_TOOL)
        if role_name != LEAD.name:
            denied.append("AskUserQuestion")
        denied_tools_argv: list[str] = []
        if denied:
            # Comma-join, NOT space: a space inside this single argv element
            # makes subprocess.list2cmdline (pty_session.spawn) wrap the value
            # in double quotes, and the ConPTY → claude.exe argument round-trip
            # on Windows leaks those quotes into the rule names — claude then
            # warns `Permission deny rule "Task / AskUserQuestion" matches no
            # known tool` on every spawn. The names themselves are valid; only
            # the leaked quotes break the match. Comma needs no quoting and
            # --disallowed-tools accepts comma- or space-separated lists.
            denied_tools_argv.extend(["--disallowed-tools", ",".join(denied)])
        return (
            CLAUDE,
            _claude_mcp_argv,
            denied_tools_argv,
            disallowed_tools_argv,
            effort_argv,
            fallback_argv,
            model_argv,
            plugin_dir_argv,
            system_prompt_argv,
        )

    def _spawn_claude_resume_and_trust(
        self,
        CLAUDE,
        _claude_mcp_argv,
        _log_event,
        _ps_initial,
        base_role,
        claude,
        denied_tools_argv,
        disallowed_tools_argv,
        effective_provider,
        effort_argv,
        env,
        fallback_argv,
        model_argv,
        plugin_dir_argv,
        project_ns,
        resume_uuid,
        role_name,
        settings_argv,
        sources,
        spawn_cwd,
        system_prompt_argv,
    ):
        """Claude branch: session resume/continue, context flags, workspace pre-trust (extracted from `_spawn_once`, 2026-10-24)."""
        _spawned_session_uuid = None
        argv = None
        resumed = None
        # Session resume: if this same role exited recently from the same
        # cwd and we have its session UUID, use --resume <uuid> so claude
        # rejoins the exact conversation without CWD-based disambiguation.
        # This avoids bleed where Lead and a teammate sharing the same cwd
        # could each inherit the other's history via --continue.
        # On a fresh spawn (no prior UUID or expired window), generate a new
        # UUIDv4 and pass --session-id so claude tracks the session from the start.
        #
        # W3: `resume_uuid` is a caller-chosen override (mobile Resume/session
        # picker) that bypasses the 5-min auto-resume window entirely — it can
        # rejoin a session from hours/days ago. Validated against the JSONL
        # store (not the in-memory pane-state cache, which only knows sessions
        # from panes that were open *this run*) so a forged/mismatched uuid can
        # never bleed another project's conversation into this cwd, same
        # cwd-disambiguation guarantee the auto-resume path below relies on.
        # (Actual validation now happens earlier, before pane-token minting —
        # see the resume_uuid check above find_claude_executable(). By this
        # point resume_uuid is already known-valid or None.)
        resumed = False
        resume_argv: list[str] = []
        _ekey_spawn = _exit_key(project_ns, role_name)
        if resume_uuid:
            resume_argv.extend(["--resume", resume_uuid])
            resumed = True
            _ps_new = self._ps(_ekey_spawn)
            _ps_new.session_uuid = resume_uuid
            _ps_new.session_uuid_cwd = spawn_cwd
            _ps_new.session_provider = CLAUDE
        else:
            _ps_pre = self._pane_state.get(_ekey_spawn)
            prior_uuid = _ps_pre.session_uuid if _ps_pre is not None else None
            prior_uuid_cwd = _ps_pre.session_uuid_cwd if _ps_pre is not None else ""
            prior_exit = self._recent_exits.get(_ekey_spawn)
            prior_provider = (
                (prior_exit.get("provider") if prior_exit else None)
                or (getattr(_ps_pre, "session_provider", None) if _ps_pre is not None else None)
                or CLAUDE
            )
            # L5: normalize both sides before comparing — see
            # _normalize_cwd_for_compare's docstring for why a raw string
            # compare can miss two spellings of the same directory.
            can_resume = (
                prior_uuid is not None
                and bool(prior_uuid_cwd)
                and _normalize_cwd_for_compare(prior_uuid_cwd)
                == _normalize_cwd_for_compare(spawn_cwd)
                and prior_exit is not None
                and (time.time() - prior_exit.get("ts", 0)) < RESUME_WINDOW_SEC
                and prior_provider == CLAUDE
                and effective_provider == CLAUDE
            )
            if can_resume and not _resume_uuid_matches_provider_cwd(
                project_ns, CLAUDE, prior_uuid, spawn_cwd, base_role
            ):
                # #817: never `--resume` a uuid claude can't open (another
                # provider's id, or a transcript that is gone) — start fresh.
                _log_event(
                    "auto_resume_session_missing",
                    role=role_name,
                    project=project_ns,
                    provider=CLAUDE,
                    session_uuid=str(prior_uuid)[:12],
                )
                self._recent_exits.pop(_ekey_spawn, None)
                can_resume = False
            if can_resume:
                resume_argv.extend(["--resume", prior_uuid])
                resumed = True
                _ps_new = self._ps(_ekey_spawn)
                _ps_new.session_provider = CLAUDE
            else:
                new_uuid = str(_uuid.uuid4())
                resume_argv.extend(["--session-id", new_uuid])
                _ps_new = self._ps(_ekey_spawn)
                _ps_new.session_uuid = new_uuid
                _ps_new.session_uuid_cwd = spawn_cwd
                _ps_new.session_provider = CLAUDE

        # Whichever branch above ran, `_ps(_ekey_spawn).session_uuid` now
        # holds the exact uuid this spawn is using — pass it straight to the
        # pane so the token meter resolves this pane's own JSONL by uuid,
        # never by newest-mtime-in-cwd (issue #129: peer panes sharing a cwd).
        _spawned_session_uuid = self._ps(_ekey_spawn).session_uuid

        tools_argv: list[str] = []
        if role_name != LEAD.name:
            from .provider_config import CLAUDE
            from .provider_spec import PROVIDER_REGISTRY

            _claude_tools_flag = PROVIDER_REGISTRY[CLAUDE].tools_flag
            if _claude_tools_flag:
                _tools = _teammate_builtin_tools()
                # #641: fan-out pane gets the Agent tool appended.
                _tools, _ = _fanout_tool_lists(_tools, [], int(_ps_initial.subagent_fanout or 0))
                # #666: the `Skill` tool carries the whole skill catalogue
                # (+6.8k tokens, measured 2026-09-12) — drop it for a pane
                # whose curated config dir has no skills and no plugins.
                if "Skill" in _tools and _skill_catalog_unused(env, plugin_dir_argv):
                    _tools = [t for t in _tools if t != "Skill"]
                    _log_event("spawn_skill_tool_dropped", role=role_name, project=project_ns)
                if _tools:
                    tools_argv.extend([_claude_tools_flag, ",".join(_tools)])

        # Applies to the Lead too, unlike --tools: a Lead pane accumulates the
        # longest transcripts of any role, so exempting it would skip the
        # biggest single beneficiary (#582).
        autocompact_argv: list[str] = []
        from .provider_config import CLAUDE as _CLAUDE_FOR_AUTOCOMPACT
        from .provider_spec import PROVIDER_REGISTRY as _REGISTRY_FOR_AUTOCOMPACT

        _autocompact_flag = _REGISTRY_FOR_AUTOCOMPACT[_CLAUDE_FOR_AUTOCOMPACT].autocompact_flag
        if _autocompact_flag:
            _window = _teammate_autocompact()
            if _window:
                autocompact_argv.extend([_autocompact_flag, str(_window)])

        from .core.providers.claude_plan import assemble_claude_argv

        argv = assemble_claude_argv(
            claude,
            setting_sources=sources,
            settings_argv=settings_argv,
            model_argv=model_argv,
            effort_argv=effort_argv,
            fallback_argv=fallback_argv,
            disallowed_tools_argv=disallowed_tools_argv,
            plugin_dir_argv=plugin_dir_argv,
            system_prompt_argv=system_prompt_argv,
            mcp_argv=_claude_mcp_argv,
            denied_tools_argv=denied_tools_argv,
            resume_argv=resume_argv,
            autocompact_argv=autocompact_argv,
            tools_argv=tools_argv,
            # #966: in a linked worktree `git add/commit` writes the index
            # under <main>/.git/worktrees/<name> and objects/refs in <main>/.git,
            # outside the workspace a sandboxed claude Bash may write to.
            add_dir_argv=(
                ["--add-dir", _wt_common]
                if (_wt_common := _linked_worktree_common_dir(spawn_cwd))
                else []
            ),
        )

        # #476: generalizes #444's worktree-only pre-trust to any claude cwd —
        # a plain `assign --cwd` into a subfolder of an already-open project
        # the pane has never spawned into before hits the same folder-trust
        # modal, and auto_trust's live keypress race is not the only defence
        # that should exist against it. Best-effort; never blocks the spawn.
        _pretrust_root = _resolve_pane_pretrust_root(spawn_cwd, project_ns)
        if _pretrust_root is not None:
            from .worktree_manager import pre_trust_pane_cwd

            pre_trust_pane_cwd(project_ns, _pretrust_root, role_name)
            # #484: trusting only the narrowest registered ANCESTOR root
            # relies on Claude Code walking up parent directories to decide
            # a subfolder is trusted — live-captured 2026-09-04 (`assign
            # --cwd .../pms-api` / `.../pms-web`, both subfolders of an
            # already-registered monorepo root) showed `.claude.json` still
            # carrying `hasTrustDialogAccepted: false` for the EXACT subfolder
            # entries Claude Code itself created on first launch, so panes
            # parked on the trust modal despite the root already being
            # trusted. `spawn_cwd` was already validated against this
            # project's paths above (Fix 1) — always ALSO pre-trust the exact
            # cwd this pane is actually about to launch into, so the fix
            # doesn't depend on that ancestor-walk assumption holding.
            try:
                _exact_pretrust_cwd = pathlib.Path(spawn_cwd).resolve()
            except OSError:
                pass
            else:
                pre_trust_pane_cwd(project_ns, _exact_pretrust_cwd, role_name)
        return CLAUDE, _ekey_spawn, _spawned_session_uuid, argv, resumed

    def _on_codex_exit(
        self,
        exit_code: int,
        role_name: str,
        cwd: str,
        project: str,
        session: PtySession,
        gen: int | None = None,
    ) -> None:
        """Codex-specific exit handler. Detects early crashes and writes a
        diagnostic dump before delegating to the generic _on_session_exit.

        An 'early crash' is any exit within CODEX_EARLY_CRASH_WINDOW_SEC of
        spawning — exactly the pattern observed (codex dies ~50s after boot
        without any visible error).  The dump captures enough context to
        falsify the two top hypotheses: env-missing vars and MCP-boot race.
        """
        ekey = _exit_key(project, role_name)
        _ps_cx = self._pane_state.get(ekey)
        spawn_ts = _ps_cx.codex_spawn_ts if _ps_cx is not None else None

        # Guard: drop stale exit BEFORE resetting codex_spawn_ts — by
        # `_session_generation` (#540), not `pane.session is session`.
        # AgentPane/HeadlessPane's own exit handler runs first (connected
        # inside attach_session, before this one is wired) and always nulls
        # `pane.session` via detach_session() on its way out, for an
        # ordinary exit exactly as much as a genuinely stale one — so a
        # `pane.session is session` check read every exit as stale and
        # returned here before _on_session_exit ever got a chance to
        # auto-respawn or notify Lead. `gen` (captured at connect time) only
        # changes on a NEW attach_session, so it still tells a truly stale
        # signal (session already replaced) apart from an ordinary one
        # (session merely detached on its own exit).
        _pane_cdx = self._panes_by_project.get(project, {}).get(role_name)
        if (
            _pane_cdx is not None
            and gen is not None
            and getattr(_pane_cdx, "_session_generation", None) != gen
        ):
            return

        if _ps_cx is not None:
            _ps_cx.codex_spawn_ts = None
        time_to_exit = (time.time() - spawn_ts) if spawn_ts is not None else None

        # Our own kill (close / shutdown), or a clean exit after this session
        # already reported done, is not a crash.
        done_ts = (vars(self).get("_last_done_ts") or {}).get(ekey)
        intentional = getattr(session, "exit_was_requested", None) is True or (
            exit_code == 0 and done_ts is not None and done_ts >= (spawn_ts or 0)
        )

        if (
            not intentional
            and time_to_exit is not None
            and time_to_exit <= CODEX_EARLY_CRASH_WINDOW_SEC
        ):
            self._write_codex_crash_dump(
                role_name=role_name,
                project=project,
                cwd=cwd,
                exit_code=exit_code,
                time_to_exit=time_to_exit,
                session=session,
            )

        self._on_session_exit(role_name, cwd, project, session=session, exit_code=exit_code)

    def _write_codex_crash_dump(
        self,
        *,
        role_name: str,
        project: str,
        cwd: str,
        exit_code: int,
        time_to_exit: float,
        session: PtySession,
    ) -> None:
        """Write a plaintext diagnostic dump for a codex early-crash to
        runtime/codex_crash_dumps/<ts>-<project>-<role>.log.

        The dump is human-readable (not JSONL) because the main consumer is
        a developer reading it in a text editor after a repro.
        """
        ensure_runtime = _from_orch("ensure_runtime")
        RUNTIME_DIR = _from_orch("RUNTIME_DIR")
        _log_event = _from_orch("_log_event")
        _build_pane_env = _from_orch("_build_pane_env")
        try:
            ensure_runtime()
            dump_dir = RUNTIME_DIR / "codex_crash_dumps"
            dump_dir.mkdir(parents=True, exist_ok=True)
            ts_str = datetime.now().strftime("%Y%m%dT%H%M%S")
            safe_project = project.replace("/", "_").replace("\\", "_")
            dump_path = dump_dir / f"{ts_str}-{safe_project}-{role_name}.log"

            # Last visible screen content from the pyte buffer (best-effort).
            try:
                output_tail = "\n".join(session.display_lines())
            except Exception:
                output_tail = "(unavailable)"

            # Env keys the filtered pane env would have contained at spawn time.
            # Re-build from _build_pane_env(project) — same logic as spawn,
            # including the central artifacts/docs stamps; values omitted.
            env_keys = sorted(_build_pane_env(project).keys())

            lines = [
                f"# Codex early-crash dump — {ts_str}",
                f"role:         {role_name}",
                f"project:      {project}",
                f"cwd:          {cwd}",
                f"exit_code:    {exit_code}",
                f"time_to_exit: {time_to_exit:.1f}s",
                f"threshold:    {CODEX_EARLY_CRASH_WINDOW_SEC}s",
                "",
                "## env keys present in pane",
                ", ".join(env_keys) if env_keys else "(unavailable)",
                "",
                "## last PTY output (tail)",
                output_tail,
                "",
            ]
            dump_path.write_text("\n".join(lines), encoding="utf-8")

            _log_event(
                "codex_early_crash",
                role=role_name,
                project=project,
                exit_code=exit_code,
                time_to_exit_s=round(time_to_exit, 1),
                dump=str(dump_path),
            )
        except Exception:
            pass  # crash dump must never crash the orchestrator

    def _maybe_reroute_bootstrap_failure(
        self, project: str, role_name: str, ps, provider: str, session
    ) -> bool:
        """#991: the provider CLI died in its own bootstrap (codex
        "account/read failed during TUI bootstrap") — respawning the same CLI
        fails the same way until the respawn cap, and the task never starts.
        Move the pane's outstanding task to the next usable provider instead
        (same path as a quota reroute). True when a reroute was started."""
        from .provider_spec import bootstrap_failure_marker

        is_lead = role_name == LEAD.name
        if is_lead:
            # #1032: a Lead has no "outstanding task" — it IS the session. One
            # ordinary respawn first (the routing lookup that fails here is
            # the provider's own service and often answers on the next try);
            # a second bootstrap death moves the Lead instead of looping to
            # the respawn cap and leaving the project with no Lead at all.
            if int(getattr(ps, "auto_respawn_attempts", 0) or 0) < 1:
                return False
        elif not (getattr(ps, "last_assigned_task", None) or ""):
            return False
        elif int(getattr(ps, "auto_respawn_attempts", 0) or 0) < 1:
            # #1110: a bootstrap timeout is usually transient — retry the CLI
            # the user chose once (the respawn replays the task) before moving.
            return False
        try:
            lines = session.display_lines() if session is not None else []
        except Exception:
            return False
        marker = bootstrap_failure_marker(provider, lines)
        if marker is None:
            return False
        picker = getattr(self, "_pick_reroute_provider", None)
        reroute = getattr(self, "_reroute_pane_to_provider", None)
        new_provider = picker(project, role_name, ps, provider) if callable(picker) else None
        _log_event(
            "bootstrap_failure_exit",
            role=role_name,
            project=project,
            provider=provider,
            marker=marker,
            reroute_to=new_provider,
        )
        if not new_provider or not callable(reroute):
            return False  # nothing usable — the ordinary respawn path decides
        reroute(
            project,
            role_name,
            ps,
            new_provider,
            provider,
            0.0,
            cause=f"{provider} เปิดไม่ขึ้นตอน bootstrap ({marker})",
        )
        return True

    def _write_pane_exit_snapshot(
        self, role_name: str, project: str, session: PtySession | None
    ) -> None:
        """(#397) Best-effort: persist a pane's last on-screen lines to
        ``runtime/sessions/<date>/<project>/<role>-last-output.txt`` the
        moment an unexpected process exit is detected, for ANY provider —
        not just codex's own early-crash dump above. Overwritten on every
        exit (last-known-state, not a history archive).

        *session* is the closure-captured `PtySession` object from the
        `processExited` connection, not `pane.session` — by the time this
        runs, the pane's OWN exit handler (connected earlier, at
        `attach_session` time) has typically already detached and cleared
        `pane.session`. The captured session's in-memory pyte screen buffer
        survives that teardown regardless (same assumption
        `_write_codex_crash_dump` already relies on for `display_lines()`),
        so this only needs the object identity, not pane wiring.
        """
        if session is None:
            return
        try:
            ensure_runtime = _from_orch("ensure_runtime")
            RUNTIME_DIR = _from_orch("RUNTIME_DIR")
            ensure_runtime()
            day = RUNTIME_DIR / "sessions" / datetime.now().strftime("%Y-%m-%d") / project
            day.mkdir(parents=True, exist_ok=True)
            lines = session.display_lines()[-_PANE_EXIT_SNAPSHOT_LINES:]
            path = day / f"{role_name}-last-output.txt"
            path.write_text("\n".join(lines), encoding="utf-8")
        except Exception:
            pass  # diagnostics must never break the exit-handling path

    def _on_session_exit(
        self,
        role_name: str,
        cwd: str,
        project: str,
        *,
        session: PtySession | None = None,
        exit_code: int | None = None,
    ) -> None:
        """Track recent exits so a quick respawn can pass --resume <uuid>, then
        decide whether to auto-respawn.

        Auto-respawn fires only when the pane is in the `exited` state —
        that's the marker AgentPane sets when claude vanished without a
        matching `mark_expected_exit()` from `orchestrator.close()` /
        `done()`. Capped by AUTO_RESPAWN_MAX so a deterministically-
        crashing claude can't spawn-loop.

        #397: before deciding whether/how to auto-respawn, ALWAYS tell Lead
        right away that this exit happened at all — previously the only
        proactive notice was `_warn_lead_respawn_capped`, fired solely once
        the respawn budget was fully exhausted, so a crash that
        auto-respawned successfully (or one that orphaned an in-flight
        delivery via `task_delivery_failed reason=pane_closed`) was silently
        absorbed with no signal reaching Lead at all until the operator
        happened to check `takkub list`. *session* (best-effort, may be
        None from an older/partial caller) also gets its last on-screen
        lines snapshotted to disk for post-mortem — see
        `_write_pane_exit_snapshot`.
        """
        _pane_exit = getattr(self, "_panes_by_project", {}).get(project, {}).get(role_name)
        _prov = (
            getattr(getattr(_pane_exit, "model", None), "provider_name", "")
            or getattr(self._pane_state.get(_exit_key(project, role_name)), "session_provider", "")
            or "claude"
        )
        self._recent_exits[_exit_key(project, role_name)] = {
            "cwd": cwd,
            "ts": time.time(),
            "provider": _prov,
        }

        # #406: an unexpected exit (crash/OOM/`/exit`) never goes through
        # `close()`, so check here too whether this was the last pane keeping
        # the cockpit-owned mb Chrome alive. getattr: tests drive this
        # handler on bare fakes without the orchestrator mixin.
        _chrome_idle = getattr(self, "_schedule_native_chrome_idle_release", None)
        if callable(_chrome_idle):
            try:
                _chrome_idle()
            except Exception:
                pass
        # Same for the planted AGENTS.md: an unexpected exit is the last
        # moment this cwd is known to be ours to clean.
        _release_ctx = getattr(self, "_release_planted_context_if_unused", None)
        if callable(_release_ctx):
            try:
                _release_ctx(cwd, exclude=(project, role_name))
            except Exception:
                pass

        # Revoke pane token on session death so a crashed or exited pane cannot
        # continue to authenticate send/done after it terminates. Dispatched
        # via the class (not `self._revoke_session_tokens(...)`) so a bare
        # test double for `self` — including a MagicMock, which would silently
        # swallow the call behind an auto-mocked attribute instead of running
        # the real revocation — still gets the genuine token-store mutation;
        # the function only ever touches plain dicts hung off `self` via
        # `getattr(..., {})`, so it's safe on any fake.
        SpawnEngineMixin._revoke_session_tokens(self, project, role_name, session)

        pane = self._panes_by_project.get(project, {}).get(role_name)
        if (
            session is not None
            and pane is not None
            and pane.session is not None
            and pane.session is not session
        ):
            return
        # Before the state check: an exit the pane filed as expected still counts.
        _log_queued_handoff_exit(self, role_name, project, exit_code, _prov, session)
        if pane is None or pane.state != "exited":
            return

        self._write_pane_exit_snapshot(role_name, project, session)
        # #1083/#1092: record what the dead CLI printed and what it was doing.
        error_line = _log_pane_exit_diagnostic(self, role_name, project, exit_code, _prov, session)
        # A Lead replacement created by a quota reroute must never disappear
        # into the ordinary crash-respawn path. Try another provider now; if
        # none is usable, the original provider's reset timer owns recovery.
        if role_name == LEAD.name:
            try:
                if self._handle_lead_quota_replacement_exit(project, role_name):
                    self.leadUnavailable.emit(project, "Lead exited unexpectedly; recovering")
                    self.statusChanged.emit()
                    return
            except Exception:
                _log.exception("Lead quota replacement recovery failed")
        if role_name == LEAD.name:
            self.leadUnavailable.emit(project, f"Lead exited unexpectedly (code {exit_code})")
            self.statusChanged.emit()
        if error_line:
            self._warn_lead_pane_exited(role_name, project, exit_code, error_line=error_line)
        else:
            self._warn_lead_pane_exited(role_name, project, exit_code)

        key = f"{project}::{role_name}"
        ps = self._ps(key)
        if self._maybe_reroute_bootstrap_failure(project, role_name, ps, _prov, session):
            return
        attempts = ps.auto_respawn_attempts
        if attempts >= AUTO_RESPAWN_MAX:
            _log_event(
                "auto_respawn_capped",
                role=role_name,
                project=project,
                attempts=attempts,
            )
            # Bug-3 fix: notify Lead so the operator knows the pane gave up and
            # auto-chain doesn't deadlock waiting for a done event that never comes.
            if error_line:
                self._warn_lead_respawn_capped(role_name, project, error_line=error_line)
            else:
                self._warn_lead_respawn_capped(role_name, project)
            _had_ac_cap = ps.auto_chain
            ps.auto_chain = False
            if not (ps.queued_assign_ts and not ps.task_delivered):
                ps.last_assigned_task = None
            # A capped pane never sends done; if it was the last auto-chain
            # blocker, release the chain so completed siblings still get verified
            # instead of the verify hop deadlocking forever (bug-1 orch).
            self._maybe_fire_auto_chain_handoff(project, _had_ac_cap)
            # Pipeline: a capped pane is gone for good. If it belonged to a
            # pipeline hop (e.g. a stuck-recovered hop role that then crash-looped
            # to the cap), mark it failed + advance so the hop doesn't stall
            # forever on a pane that will never report done. Mirrors the re-honor
            # in the stuck-recovery respawn-fail path (_do_respawn).
            pl_run_id = ps.pipeline_run_id
            if pl_run_id:
                pl_key = f"{project}::{pl_run_id}"
                pl_run = self._pipeline_runs.get(pl_key)
                if pl_run is not None and not pl_run.closed:
                    pl_run.hop_pending.discard(role_name)
                    pl_run.hop_failed.add(role_name)
                    if not pl_run.hop_pending:
                        self._advance_pipeline(project, pl_key, pl_run)
            # (#683) A capped pane used to stay registered forever — dead
            # session, no further respawn attempts, but never removed from
            # the layout/UI, so it sat as a permanent zombie slot. Pipeline
            # and auto-chain were already resolved manually above (suppress
            # both here so close() doesn't re-fire them).
            self.close(
                role_name,
                project=project,
                suppress_pipeline=True,
                suppress_auto_chain=True,
                keep_queue=True,
            )
            return
        ps.auto_respawn_attempts = attempts + 1
        # Exponential back-off: a pane that keeps crashing (deterministic bug
        # triggered by its replayed task) shouldn't re-spawn at a fixed fast
        # interval and burn tokens. Each attempt waits 2x longer (issue #23).
        backoff_ms = AUTO_RESPAWN_DELAY_MS * (2**attempts)
        _log_event(
            "auto_respawn_scheduled",
            role=role_name,
            project=project,
            attempt=attempts + 1,
            delay_ms=backoff_ms,
        )
        QTimer.singleShot(
            backoff_ms,
            lambda r=role_name, c=cwd, p=project: self._auto_respawn(r, c, p),
        )

    def _auto_respawn(self, role_name: str, cwd: str, project: str) -> None:
        """Schedule a fresh spawn for a pane that crashed unexpectedly.
        `--resume <uuid>` is picked automatically by `spawn()` because the
        previous exit is still inside RESUME_WINDOW_SEC and UUID is cached."""
        # If the pane was already manually respawned during the delay,
        # bail. The new session would have already cleared `state`.
        pane = self._panes_by_project.get(project, {}).get(role_name)
        if pane is None or (pane.session is not None and pane.session.is_alive):
            return
        ok, msg = self.spawn(role_name, cwd=cwd, project=project, _from_auto_respawn=True)
        _log_event("auto_respawn_done", role=role_name, project=project, ok=ok, msg=msg[:160])
        if ok:
            _ps_ar = self._pane_state.get(_exit_key(project, role_name))
            cached_task = _ps_ar.last_assigned_task if _ps_ar is not None else None
            # A restored conversation may predate the queued handoff. If the
            # previous pane died before receiving it, replay is still needed.
            queued_undelivered = bool(
                _ps_ar is not None and _ps_ar.queued_assign_ts and not _ps_ar.task_delivered
            )
            if cached_task and _spawn_pending_for(self, project, role_name):
                # spawn() only deferred/queued this respawn (gate blocked /
                # arbiter busy): no session exists yet and last_spawn_resumed
                # still describes the crashed one. Park the replay for the
                # attach site — deciding here would paste the full task on top
                # of the conversation the eventual --resume brings back with it.
                _ps_ar.respawn_replay_task = cached_task
                _ps_ar.respawn_replay_nudge = cached_task if queued_undelivered else None
                _log_event(
                    "auto_respawn_replay_parked",
                    role=role_name,
                    project=project,
                    msg=msg[:160],
                )
                return
            # Bug-5 fix: a resumed session already holds the task in claude's
            # conversation history — re-pasting it risks duplicate work on
            # non-idempotent steps (file creates, migrations, etc.).
            # Fix 1: read structured flag set by spawn() instead of parsing msg.
            spawn_resumed = _ps_ar.last_spawn_resumed if _ps_ar is not None else False
            if cached_task and (not spawn_resumed or queued_undelivered):
                _log_event(
                    "auto_respawn_replay",
                    role=role_name,
                    project=project,
                    task_preview=cached_task[:120],
                )
                self._send_when_ready(role_name, cached_task, project=project)
        else:
            self._warn_lead_spawn_failed(role_name, project, msg)

    # ──────────────────────────────────────────────────────────────
    def _auto_trust(self, role_name: str, project: str | None = None, max_ms: int = 30_000) -> None:
        """Watch the pane and auto-press Enter on a trust/folder-onboarding
        modal (claude, codex, agy — see ``is_at_trust_prompt()``).

        Polls every 500ms for up to ``max_ms``. Stops as soon as the prompt
        is accepted (or the session dies / never shows it).

        The default 30s window is fine for claude/codex, whose trust modal
        renders essentially immediately at spawn. It is NOT enough for a
        provider with a slow cold boot (agy's own ``ready_wait_ms`` allows up
        to 90s, see provider_spec.gemini_spec) — under multi-role fan-out
        contention the modal can render after this watcher would already
        have given up, leaving it stuck with no one left polling to answer
        it (issue #186). Callers spawning a cold-boot provider should pass
        that provider's own ready allowance here instead of relying on the
        default.
        """
        pane = self._project_panes(project).get(role_name)
        if pane is None:
            return
        elapsed = [0]
        presses = [0]
        last_press_ms = [-_AUTO_TRUST_RETRY_EVERY_MS]

        def _check() -> None:
            if pane.session is None or not pane.session.is_alive:
                return
            try:
                from .provider_config import effective_provider_for
                from .provider_spec import feedback_prompt_skip_key_for

                _prov = effective_provider_for(role_name, project=project)
                _at_fb = getattr(pane.session, "is_at_feedback_prompt", None)
                if callable(_at_fb):
                    _fb_val = _at_fb(_prov)
                    if isinstance(_fb_val, bool) and _fb_val:
                        _skip_key = feedback_prompt_skip_key_for(_prov) or "0\r"
                        pane.session.write(_skip_key)
                        _key = f"{self._resolve_project(project)}::{role_name}"
                        _ps_fb = self._ps(_key)
                        _ps_fb.feedback_prompt_dismiss_ts = time.time()
                        _ps_fb.feedback_prompt_dismiss_attempts += 1
                        _log_event(
                            "feedback_prompt_auto_skipped",
                            role=role_name,
                            project=self._resolve_project(project),
                            provider=_prov,
                            at="spawn_auto_trust",
                        )
            except Exception:
                pass
            at_prompt = pane.session.is_at_trust_prompt()
            if at_prompt:
                due = elapsed[0] - last_press_ms[0] >= _AUTO_TRUST_RETRY_EVERY_MS
                if due and presses[0] < _AUTO_TRUST_MAX_PRESSES:
                    if pane.session.trust_prompt_selects_no():
                        # Claude parks the cursor on "No, exit" when the
                        # folder pre-approves permissions via
                        # .claude/settings.local.json — Enter there would
                        # EXIT the CLI. Move down to "Yes"; the next tick
                        # confirms once the redraw shows it selected.
                        pane.session.write("\x1b[B")
                    else:
                        # option 1 (Yes) is preselected; just hit Enter
                        pane.session.write("\r")
                    presses[0] += 1
                    last_press_ms[0] = elapsed[0]
            elif presses[0]:
                # Confirmed gone. Seeing the modal disappear is the ONLY
                # success signal there is — "we pressed Enter" is not one.
                _log_event(
                    "auto_trust_cleared",
                    role=role_name,
                    project=self._resolve_project(project),
                    presses=presses[0],
                    after_ms=elapsed[0],
                )
                return
            elapsed[0] += 500
            if elapsed[0] >= max_ms:
                if at_prompt:
                    self._warn_lead_trust_prompt_stuck(role_name, project, elapsed[0] / 1000.0)
                    self._watch_for_late_trust_clear(role_name, project)
                return
            QTimer.singleShot(500, _check)

        QTimer.singleShot(1_000, _check)

    def _warn_lead_trust_prompt_stuck(
        self, role_name: str, project: str | None, seconds: float
    ) -> None:
        """(#330) `_auto_trust` spent its whole budget and the modal is STILL
        up — say so, instead of leaving a pane that looks busy but never got a
        task.

        The Lead's last word on this pane was `[delivery-blocked-prompt] …
        cockpit is auto-answering` (#186), which reads as "handled". When
        auto-answer then gives up, nothing retracts that: the pane shows
        `working`, has never received a task, and the Lead only finds out by
        reading events.log by hand. This is the retraction."""
        project_ns = self._resolve_project(project)
        _log_event(
            "auto_trust_gave_up", role=role_name, project=project_ns, after_s=round(seconds, 1)
        )
        if role_name == LEAD.name:
            return
        lead = self._project_panes(project_ns).get(LEAD.name)
        if not (lead and lead.session and lead.session.is_alive):
            return
        self._notify_lead(
            project_ns,
            f"⛔ [trust-prompt-stuck] {role_name} pane ยังติด trust/onboarding modal หลัง "
            f"auto-answer พยายามมา {seconds:.0f}s แล้วเลิก — pane นี้ "
            f"**ยังไม่เคยได้รับใบงาน** (ไม่ใช่กำลังทำงานอยู่) กดตอบใน pane เอง หรือ close "
            f"แล้ว assign ใหม่ (เปลี่ยน provider ก็ได้) — issue #330",
            kind="trust-prompt-stuck",
        )

    def _watch_for_late_trust_clear(
        self, role_name: str, project: str | None, max_ms: int = _TRUST_LATE_CLEAR_MAX_MS
    ) -> None:
        """(#330 item 2, regression 2026-09-02→03) `_auto_trust` just spent its
        whole budget and gave up — but the pane's session is still alive, and
        the modal it was watching can still clear afterward (a human answers
        it directly in the pane, or — for a case the #330 root-cause fix
        above does not cover — a genuinely slow-clearing modal that simply
        outlasts the budget). Nothing was left polling for that: the Lead's
        last word stayed "pane never received a task" forever, even once the
        pane reached a perfectly idle ready prompt, and the observed recovery
        (production, 2026-09-02) was a human closing the pane and reassigning
        the work from scratch.

        Gentler cadence and a much longer window than `_auto_trust` itself —
        this is a long-tail safety net, not the primary responder, and by the
        time it is even running the pane has already been sitting stuck for
        `max_ms` (the give-up budget) once.
        """
        if role_name == LEAD.name:
            return
        project_ns = self._resolve_project(project)
        pane = self._project_panes(project_ns).get(role_name)
        if pane is None:
            return
        elapsed = [0]

        def _check() -> None:
            cur_pane = self._project_panes(project_ns).get(role_name)
            if cur_pane is not pane:
                return  # pane closed/replaced — a fresh spawn owns delivery now
            if pane.session is None or not pane.session.is_alive:
                return
            if pane.session.is_at_ready_prompt() and not pane.session.is_at_trust_prompt():
                _log_event(
                    "trust_prompt_cleared_late",
                    role=role_name,
                    project=project_ns,
                    after_s=round(elapsed[0] / 1000.0, 1),
                )
                self._notify_lead(
                    project_ns,
                    f"✅ [trust-prompt-cleared-late] {role_name} pane เคลียร์ trust/onboarding "
                    f"modal ได้แล้ว (หลังจาก auto-answer เลิกเฝ้าไปก่อนหน้านี้) — "
                    f"resume ส่งใบงานเดิมให้อัตโนมัติ — issue #330",
                    kind="trust-prompt-cleared-late",
                )
                self._resume_blocked_delivery(role_name, project_ns)
                return
            elapsed[0] += _TRUST_LATE_CLEAR_POLL_MS
            if elapsed[0] >= max_ms:
                return
            QTimer.singleShot(_TRUST_LATE_CLEAR_POLL_MS, _check)

        QTimer.singleShot(_TRUST_LATE_CLEAR_POLL_MS, _check)

    def _resume_blocked_delivery(self, role_name: str, project: str | None) -> None:
        """(#330 item 2) Re-deliver the task cached for *role_name* once its
        pane's trust modal is confirmed cleared late (see
        `_watch_for_late_trust_clear`).

        Same source of truth `_auto_respawn`'s post-crash replay already
        trusts (`PaneState.last_assigned_task`) — the pane never got far
        enough to paste it (the whole point of being stuck on the modal), so
        there is nothing to supersede. `_send_when_ready` re-checks the live
        screen itself and only pastes once genuinely ready, so a narrow race
        against a delivery that landed by some other path in the meantime
        costs at most a harmless duplicate paste — never a silent second
        loss, the failure mode this whole path exists to close."""
        project_ns = self._resolve_project(project)
        ps = self._pane_state.get(_exit_key(project_ns, role_name))
        cached_task = ps.last_assigned_task if ps is not None else None
        if not cached_task:
            return
        _log_event(
            "trust_prompt_resume_delivery",
            role=role_name,
            project=project_ns,
            task_preview=cached_task[:120],
        )
        self._send_when_ready(role_name, cached_task, project=project_ns)
