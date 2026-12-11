"""Task Ledger (A7): a markdown-first log of every `takkub assign` in a project.

One `INDEX.md` per project (`RUNTIME_DIR/tasks/<project>/INDEX.md`), grouped
📅 date+goal → ### feature → checkbox row per assignment, each row linking to
a per-task detail file. Every assign writes a row (not just long tasks) so a
role that never calls `takkub done` leaves a visible unfinished `[~]` row
behind instead of disappearing silently.

**Deliberately its own module** (not folded into `orchestrator_text.py`'s
`_task_handoff_pointer`): that mechanism exists solely to dodge the PTY
paste-swallow bug for long tasks (#22/#26) and must keep working unmodified.
This module's own per-task detail file always writes — short or long task —
and carries frontmatter/status the pointer file doesn't, so it uses a
`-ledger` filename suffix in the same `RUNTIME_DIR/tasks/<project>/<date>/`
directory (reusing the directory/date convention from
``orchestrator_text._task_handoff_dir``) to guarantee it never collides with
a pointer file written for the same role in the same second.

State is tracked in a small JSON sidecar (``.ledger-state.json``, not
rendered) so ``mark_done`` never has to parse markdown back into structured
data — ``INDEX.md`` is a pure regenerated view of the JSON, written
atomically (temp file + ``os.replace``) alongside every mutation.

**Orphan/double-count fix (A7-followup):** ``state["open"]`` is keyed by
``role`` alone. If ``create_assignment`` is called again for a role that
still has an open (``working``) row — a fresh re-assign before the previous
task ever called ``takkub done`` — the old open pointer used to be silently
overwritten, leaving the first row stuck at ``[~]`` forever (an orphan that
also double-counts against ``progress: done/total``). Fixed by having
``create_assignment`` resolve any stale open row for the role to a terminal
``superseded`` marker before opening the new one, so a role has at most one
open row at any time.

This does **not** touch crash-respawn replay: ``spawn_engine._auto_respawn``
re-sends the cached ``last_assigned_task`` via ``_send_when_ready`` directly
— it never calls ``create_assignment`` (only ``Orchestrator.assign`` /
``_assign_dispatch`` do, for a genuine fresh assign) — so the "unfinished
nag" row from a crashed pane is untouched by this fix. No ``is_replay`` flag
is needed: the two code paths already never collide.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import pathlib
import re
import threading
import time
from datetime import datetime

from .cached_read import invalidate, read_cached
from .config import RUNTIME_DIR
from .path_safe import safe_segment

logger = logging.getLogger(__name__)

_FALLBACK_GOAL = "(ไม่ระบุเป้าหมาย)"
_FALLBACK_FEATURE = "งานทั่วไป"

_ROW_SYMBOL = {
    "queued": " ",
    "working": "~",
    "ok": "x",
    "fail": "!",
    "closed": "-",
    "superseded": ">",
    "cancelled": "/",  # #1068: stopped on purpose — not a FAILED
}
_VALID_STATUSES = ("ok", "fail", "closed", "cancelled")
_TERMINAL_STATUSES = frozenset({"ok", "closed", "superseded", "cancelled"})
_STATUS_LINE_RE = re.compile(r"(?m)^status: \w+\n")


def _ledger_dir(project: str) -> pathlib.Path:
    return RUNTIME_DIR / "tasks" / safe_segment(project)


def _state_path(project: str) -> pathlib.Path:
    return _ledger_dir(project) / ".ledger-state.json"


def _index_path(project: str) -> pathlib.Path:
    return _ledger_dir(project) / "INDEX.md"


def _display_path(p: str) -> str:
    return str(p).replace(os.sep, "/")


_REPLACE_RETRIES = 8
_REPLACE_RETRY_SLEEP_S = 0.025


def _atomic_write(path: pathlib.Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(content, encoding="utf-8")
    # Windows: `os.replace` over a file another handle is momentarily reading
    # (a concurrent `_load_state`, the Explorer git-status thread, AV scan)
    # raises PermissionError/WinError 5 even though the rename would succeed
    # a few ms later — seen as a flake in CI (`test_orchestrator_shard`
    # late-complete notice replaced by a "[ledger] เขียน INDEX.md ไม่สำเร็จ"
    # warning). Bounded retry; the final attempt re-raises so callers' OSError
    # handling is unchanged. POSIX rename never hits this — the loop exits on
    # the first iteration there.
    for attempt in range(_REPLACE_RETRIES):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == _REPLACE_RETRIES - 1:
                raise
            time.sleep(_REPLACE_RETRY_SLEEP_S * (attempt + 1))


def _load_state(project: str) -> dict:
    # #386: stat-validated cache — the pending-projects poll re-reads every
    # project's ledger on the main thread every 6s; unchanged files cost one
    # stat instead of open+read+parse. Deep-copied so callers that mutate
    # the returned dict (the save path does) never edit the cached value.
    try:
        return copy.deepcopy(
            read_cached(_state_path(project), json.loads, missing={"groups": [], "open": {}})
        )
    except (OSError, ValueError):
        return {"groups": [], "open": {}}


def load_state(project: str) -> dict:
    """Public loader for the ledger's JSON state — the Task Tree dock (A8)
    reads this directly instead of parsing INDEX.md markdown, so the tree
    view can never drift from the ledger's own structured data."""
    return _load_state(project)


def index_path(project: str) -> pathlib.Path:
    """Public accessor for *project*'s rendered INDEX.md path (A8's ↗ button)."""
    return _index_path(project)


def task_statuses(project: str) -> dict[str, str]:
    """``{task_id: status}`` for every ledger row that carries a task id — the
    backlog reconcile (#953) uses it to spot cards whose task ended without a
    usable done (pane closed / superseded)."""
    out: dict[str, str] = {}
    for group in _load_state(project).get("groups", []):
        for feat in group.get("features", []):
            for row in feat.get("rows", []):
                tid = row.get("task_id")
                if tid:
                    out[str(tid)] = str(row.get("status") or "")
    return out


def list_projects_with_ledger() -> list[str]:
    """Every project namespace with a ledger on disk — the startup reconcile
    scan (issue #166) walks this list rather than requiring a project arg."""
    base = RUNTIME_DIR / "tasks"
    try:
        return sorted(
            p.name for p in base.iterdir() if p.is_dir() and (p / ".ledger-state.json").is_file()
        )
    except OSError:
        return []


def _save_state(project: str, state: dict) -> None:
    path = _state_path(project)
    _atomic_write(path, json.dumps(state, ensure_ascii=False, indent=2))
    # cached_read's contract (#658): its ≤3s stat-free fast path makes this
    # save invisible to the next `_load_state` unless the writer invalidates
    # — a second assign in the same burst (chained CLI assigns, fan-out
    # shards 400ms apart) would otherwise load the pre-write state and save
    # over the first assign's row + open pointer (same class as backlog #684).
    invalidate(path)


def _find_group(state: dict, date: str, goal: str) -> dict | None:
    for g in state.get("groups", []):
        if g["date"] == date and g["goal"] == goal:
            return g
    return None


def _find_or_create_group(state: dict, date: str, goal: str) -> dict:
    g = _find_group(state, date, goal)
    if g is not None:
        return g
    g = {"date": date, "goal": goal, "features": []}
    state.setdefault("groups", []).insert(0, g)  # newest group on top
    return g


def _find_feature(group: dict, feature: str) -> dict | None:
    for f in group.get("features", []):
        if f["name"] == feature:
            return f
    return None


def _find_or_create_feature(group: dict, feature: str) -> dict:
    f = _find_feature(group, feature)
    if f is not None:
        return f
    f = {"name": feature, "rows": []}
    group.setdefault("features", []).append(f)
    return f


def _derive_summary(task: str) -> str:
    """Pick the task's meaningful line for the ledger row summary.

    Every task spec starts with a `[ROLE: ...]` declaration line and ends
    with a "รายงานกลับด้วย takkub done" trailer — neither is useful as a
    row summary. Skip both and take the first real content line instead.
    Falls back to the raw first line if the task is declaration-only.
    """
    stripped = task.strip()
    if not stripped:
        return ""
    lines = stripped.splitlines()
    summary = ""
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if line.lower().startswith("[role:"):
            continue
        if line.startswith("รายงานกลับด้วย"):
            continue
        summary = line
        break
    if not summary:
        summary = lines[0].strip()
    if len(summary) > 100:
        summary = summary[:100].rstrip() + "…"
    return summary


def create_assignment(
    project: str,
    role: str,
    cwd: str | None,
    task: str,
    goal: str | None,
    feature: str | None,
    provider: str,
    status: str = "working",
    scope: str = "normal",
    mode: str = "pane",
    task_id: str = "",
) -> tuple[str, pathlib.Path | None]:
    """Record a fresh assignment: per-task detail `.md` + an upserted `INDEX.md` row.

    Called on every assign (write-on-assign rule), not just long tasks.
    Never raises — a write failure degrades to returning a Lead-facing
    warning string while the caller's assign proceeds unaffected. Returns
    ``(warning, detail_path)`` — ``warning`` is ``""`` on success;
    ``detail_path`` is the absolute per-task detail file (or ``None`` if
    that write itself failed).

    *status* defaults to ``"working"`` (a pane is about to receive the task
    right now). Callers still parked behind the resource-governor's
    admission queue (#303 — `Orchestrator.assign`'s gate-blocked branch)
    pass ``status="queued"`` instead: the detail file, and therefore the row
    in `INDEX.md`, exists from the moment the task is queued rather than
    only once a pane finally spawns for it — Lead can read *and edit* it
    (`takkub task show` / a plain text editor) while it's still waiting,
    where before there was nothing on disk to point at.
    """
    now = datetime.now()
    date = now.strftime("%Y-%m-%d")
    hhmmss = now.strftime("%H%M%S%f")
    goal_text = (goal or "").strip() or _FALLBACK_GOAL
    feature_text = (feature or "").strip() or _FALLBACK_FEATURE
    role = role.strip()
    cwd_disp = _display_path(cwd) if cwd else "—"
    summary = _derive_summary(task)
    scope = (scope or "normal").strip().lower()
    from .impact_contract import plan_digest, plan_from_task

    impact_plan, impact_error = plan_from_task(task, scope)
    if impact_error:
        return f"⚠️ [impact] {impact_error}", None

    detail_name = f"{hhmmss}-{role}-ledger.md"
    detail_rel = f"{date}/{detail_name}"
    detail_path = _ledger_dir(project) / detail_rel

    warning = ""
    detail_written = True
    try:
        _atomic_write(
            detail_path,
            f"---\n"
            f"date: {date}\n"
            f"role: {role}\n"
            f"cwd: {cwd_disp}\n"
            f"project: {project}\n"
            f"goal: {goal_text}\n"
            f"feature: {feature_text}\n"
            f"provider: {provider}\n"
            f"status: {status}\n"
            f"scope: {scope}\n"
            f"mode: {mode}\n"
            f"assign_ts: {now.strftime('%H:%M:%S')}\n"
            f"---\n\n{task}\n",
        )
    except OSError as exc:
        detail_written = False
        warning = f"⚠️ [ledger] เขียน detail file ของ {role} ไม่สำเร็จ: {exc}"
        logger.warning("task_ledger detail write failed for %s/%s: %s", project, role, exc)

    row = {
        "role": role,
        "cwd": cwd_disp,
        "summary": summary,
        "status": status,
        "scope": scope,
        "mode": mode,
        "impact_required": impact_plan is not None,
        "assign_hhmmss": now.strftime("%H:%M:%S"),
        "done_hhmmss": None,
        "detail_rel": detail_rel if detail_written else None,
        "task_id": task_id,
    }
    if impact_plan is not None:
        row["impact"] = {
            "plan": impact_plan,
            "plan_digest": plan_digest(impact_plan),
            "evidence": None,
        }

    state = _load_state(project)
    # Orphan/double-count fix: a re-assign to a role that still has an open
    # (never-`done`) row must resolve that stale row first, else its open
    # pointer is clobbered below and the old row is stuck at `[~]` forever
    # while also double-counting against `progress: done/total`.
    _, stale_warning = _resolve_open_row(state, project, role, "superseded", now)
    if stale_warning:
        warning = f"{warning}\n{stale_warning}" if warning else stale_warning

    group = _find_or_create_group(state, date, goal_text)
    feat = _find_or_create_feature(group, feature_text)
    feat["rows"].append(row)
    state.setdefault("open", {})[role] = {
        "date": date,
        "goal": goal_text,
        "feature": feature_text,
        "row_index": len(feat["rows"]) - 1,
        "scope": scope,
        "mode": mode,
        "task_id": task_id,
    }

    try:
        _save_state(project, state)
        _regen_index(project, state)
    except OSError as exc:
        w2 = f"⚠️ [ledger] เขียน INDEX.md ของ {project} ไม่สำเร็จ: {exc}"
        logger.warning("task_ledger INDEX write failed for %s: %s", project, exc)
        warning = f"{warning}\n{w2}" if warning else w2

    return warning, (detail_path if detail_written else None)


def open_impact(project: str, role: str) -> dict | None:
    """Read the active task's plan and identity from durable ledger state."""
    state = _load_state(project)
    ptr = state.get("open", {}).get(role)
    if not isinstance(ptr, dict):
        return None
    row, _rows = _open_row(state, ptr)
    if not isinstance(row, dict):
        return None
    return {
        "task_id": row.get("task_id", ""),
        "cwd": row.get("cwd", ""),
        "impact": row.get("impact"),
        "impact_required": row.get("impact_required"),
        "status": row.get("status"),
    }


def impact_plan_is_durable(project: str, role: str, task_id: str, plan: dict) -> bool:
    """Check the exact plan and task identity survived the ledger write."""
    from .impact_contract import plan_digest

    active = open_impact(project, role)
    impact = active.get("impact") if isinstance(active, dict) else None
    return bool(
        active
        and active.get("task_id") == task_id
        and isinstance(impact, dict)
        and impact.get("plan_digest") == plan_digest(plan)
    )


def record_impact_evidence(project: str, role: str, task_id: str, evidence: dict) -> bool:
    """Persist checked evidence before the row is marked done."""
    state = _load_state(project)
    ptr = state.get("open", {}).get(role)
    if not isinstance(ptr, dict):
        return False
    row, _rows = _open_row(state, ptr)
    if not isinstance(row, dict) or row.get("task_id") != task_id:
        return False
    impact = row.get("impact")
    if not isinstance(impact, dict):
        return False
    impact["evidence"] = evidence
    # #1047: what the plan is still owed after this pane closed its own part.
    from .impact_contract import outstanding_checks

    plan = impact.get("plan")
    impact["outstanding"] = outstanding_checks(plan, evidence) if isinstance(plan, dict) else []
    try:
        _save_state(project, state)
        _regen_index(project, state)
    except OSError:
        return False
    return True


def record_model_switch(
    project: str, role: str, to_model: str, reason: str = "", ts: datetime | None = None
) -> bool:
    """#1031: stamp on *role*'s open row that its CLI moved the session to
    *to_model* mid-task, so the Lead can tell which part of the work ran on a
    lesser model. False when there is no open row (nothing to stamp)."""
    state = _load_state(project)
    ptr = state.get("open", {}).get(role)
    if not isinstance(ptr, dict):
        return False
    row, _rows = _open_row(state, ptr)
    if not isinstance(row, dict):
        return False
    switches = row.setdefault("model_switches", [])
    if not isinstance(switches, list):
        switches = row["model_switches"] = []
    switches.append(
        {
            "at": (ts or datetime.now()).strftime("%H:%M:%S"),
            "to": str(to_model)[:80],
            "reason": str(reason)[:120],
        }
    )
    try:
        _save_state(project, state)
        _regen_index(project, state)
    except OSError:
        return False
    return True


def impact_outstanding(project: str, role: str) -> list[str]:
    """`id (owner)` of the required checks still owed on *role*'s open task's
    impact plan after its own evidence was accepted (#1047). Empty when the
    task has no plan or everything passed."""
    active = open_impact(project, role)
    impact = active.get("impact") if active else None
    owed = impact.get("outstanding") if isinstance(impact, dict) else None
    return [str(x) for x in owed] if isinstance(owed, list) else []


def _impact_outstanding_suffix(row: dict) -> str:
    impact = row.get("impact")
    owed = impact.get("outstanding") if isinstance(impact, dict) else None
    if not isinstance(owed, list) or not owed:
        return ""
    return f" · 📋 impact plan ค้าง {len(owed)} check: {', '.join(str(x) for x in owed[:6])}"


def _model_switch_suffix(row: dict) -> str:
    switches = row.get("model_switches")
    if not isinstance(switches, list) or not switches:
        return ""
    parts = [
        f"{s.get('to', '?')} ตั้งแต่ `{s.get('at', '?')}`" for s in switches if isinstance(s, dict)
    ]
    return f" · 🔻 สลับรุ่นกลางงาน: {', '.join(parts)}" if parts else ""


def _sibling_passed_checks(project: str, role: str, task_id: str, impact: dict) -> frozenset[str]:
    """#1082: check IDs another pane of the same position (`frontend#2` for
    `frontend`) already passed on this exact plan — the pane closing now may
    report those as pending instead of re-proving them."""
    from .impact_contract import _owner_key

    digest = impact.get("plan_digest")
    if not digest:
        return frozenset()
    passed: set[str] = set()
    for group in _load_state(project).get("groups", []):
        for feat in group.get("features", []):
            for row in feat.get("rows", []):
                other = row.get("impact")
                if (
                    not isinstance(other, dict)
                    or other.get("plan_digest") != digest
                    or row.get("task_id") == task_id
                    or _owner_key(row.get("role")) != _owner_key(role)
                ):
                    continue
                checks = (other.get("evidence") or {}).get("checks")
                for res in checks if isinstance(checks, list) else []:
                    if isinstance(res, dict) and res.get("status") == "pass":
                        passed.add(str(res.get("id")))
    return frozenset(passed)


def check_impact_completion(
    project: str,
    role: str,
    task_id: str,
    note: str,
    revision: str | None = None,
    task_text: str = "",
) -> str:
    """Return a reason to keep the task open, or persist valid evidence."""
    active = open_impact(project, role)
    if active is not None and active["task_id"] != task_id:
        return "impact evidence does not match the active task"
    if active is None or not isinstance(active.get("impact"), dict):
        # #836: assignment classified the original brief. Provider delivery
        # wrappers and quoted policy must not impose new requirements at done.
        if active is not None and active.get("impact_required") is False:
            return ""
        from .impact_contract import plan_from_task

        expected_plan, error = plan_from_task(task_text)
        if expected_plan is not None or error:
            return "impact plan missing from durable task ledger"
        return ""
    from .impact_contract import evidence_from_note, git_revision, validate_evidence

    evidence, error = evidence_from_note(note)
    if error:
        return error
    current_revision = revision if revision is not None else git_revision(active["cwd"], project)
    error = validate_evidence(
        active["impact"]["plan"],
        evidence,
        task_id=task_id,
        revision=current_revision,
        role=role,
        sibling_passed=_sibling_passed_checks(project, role, task_id, active["impact"]),
    )
    if error:
        return error
    if not record_impact_evidence(project, role, task_id, evidence):
        return "could not persist impact evidence in the task ledger"
    return ""


def read_detail_task(path: pathlib.Path | str) -> str | None:
    """Read back a per-task detail file's task body (everything after the
    YAML frontmatter), skipping the frontmatter itself.

    Used at resource-gate admission time (#303) to pick up an edit Lead made
    to the still-queued file by hand — the in-memory copy captured at
    `assign()`'s enqueue time would otherwise always win, silently
    discarding the edit. Returns ``None`` if the file is missing/unreadable
    (caller falls back to its own in-memory copy).
    """
    try:
        text = pathlib.Path(path).read_text(encoding="utf-8")
    except OSError:
        return None
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return "\n".join(lines[i + 1 :]).strip("\n")
    return text


def _flip_detail_status(path: pathlib.Path, status: str) -> None:
    text = path.read_text(encoding="utf-8")
    new_text = _STATUS_LINE_RE.sub(f"status: {status}\n", text, count=1)
    if new_text != text:
        _atomic_write(path, new_text)


def _open_row(state: dict, ptr: dict) -> tuple[dict, list[dict]] | tuple[None, None]:
    """Resolve an `open[role]` pointer to its live row dict (read-only)."""
    group = _find_group(state, ptr["date"], ptr["goal"])
    feat = _find_feature(group, ptr["feature"]) if group is not None else None
    rows = feat["rows"] if feat is not None else []
    idx = ptr["row_index"]
    if not (0 <= idx < len(rows)):
        return None, None
    return rows[idx], rows


def batch_max_scope(project: str) -> str:
    """Highest scope tier among tasks in *project*'s **current batch** (#587 B3).

    "Batch" has no dedicated concept elsewhere in the app — this defines it
    purely from what the ledger already tracks: the most recently opened
    goal-group, ``state["groups"][0]``. `create_assignment` always inserts a
    brand-new group at index 0 and reuses the existing one for a repeated
    ``(date, goal)`` pair, so every task Lead hands out (any role) under one
    shared goal before the next goal starts lands in that same group — the
    same "one round of work" a human means by "batch" in
    `docs/qa-gate-policy.md`.

    Every row in that group counts, not just still-open ones: `qa-gate
    --auto` reads this *after* the batch's dev panes have already called
    `done`, so by then every row but qa's own is terminal — restricting to
    "working" rows would make this always report the wrong thing at the one
    moment it's actually read.

    Returns ``"normal"`` (never silently the "skip" tier) when *project* has
    no ledger yet or its newest group carries no rows, so a fresh project's
    first `qa-gate --auto` call doesn't read as "batch is tiny" by default.
    """
    from .task_scope import SCOPE_TIERS

    state = _load_state(project)
    groups = state.get("groups", [])
    if not groups:
        return "normal"
    rows = [r for f in groups[0].get("features", []) for r in f.get("rows", [])]
    if not rows:
        return "normal"
    best = SCOPE_TIERS[0]  # "tiny" — the lowest tier, so any real row raises it
    for row in rows:
        scope = (row.get("scope") or "normal").strip().lower()
        if scope not in SCOPE_TIERS:
            scope = "normal"
        if SCOPE_TIERS.index(scope) > SCOPE_TIERS.index(best):
            best = scope
    return best


def get_open_scope(project: str, role: str) -> str | None:
    """Read the scope tier of *role*'s currently-open assignment in *project*, or None."""
    state = _load_state(project)
    ptr = state.get("open", {}).get(role)
    if ptr is None:
        return None
    if "scope" in ptr:
        return ptr["scope"]
    row, _ = _open_row(state, ptr)
    if row is not None:
        return row.get("scope")
    return None


def open_subagent_roles(project: str) -> tuple[str, ...]:
    """Roles with a registered, unfinished native-subagent capsule (#744)."""
    state = _load_state(project)
    return tuple(
        role
        for role, ptr in state.get("open", {}).items()
        if isinstance(ptr, dict) and ptr.get("mode") == "subagent"
    )


def _resolve_open_row(
    state: dict, project: str, role: str, status: str, ts: datetime, reason: str | None = None
) -> tuple[bool, str]:
    """Pop *role*'s open-row pointer (if any) and flip that row to *status*.

    Shared by `mark_done` (external ok/fail/closed) and `create_assignment`'s
    stale-open resolution (a fresh re-assign superseding a still-open row
    left by a previous assignment that never called `takkub done`), and by
    `reconcile_orphaned`/`close_role` (issue #166). Mutates `state` in place
    but does not persist it — callers save + regen the index themselves, and
    only when this returns `True` (a row actually changed), matching the
    prior no-op-on-missing-pointer behavior. *reason*, when given, is
    stamped on the row (e.g. `"orphaned"`) so the rendered index can explain
    *why* it closed, distinct from an ordinary `takkub done`/close.
    """
    open_map = state.get("open", {})
    ptr = open_map.pop(role, None)
    if ptr is None:
        return False, ""

    row, _rows = _open_row(state, ptr)
    if row is None:
        return False, ""

    row["status"] = status
    row["done_hhmmss"] = ts.strftime("%H:%M:%S")
    if reason:
        row["reason"] = reason

    warning = ""
    detail_rel = row.get("detail_rel")
    if detail_rel:
        try:
            _flip_detail_status(_ledger_dir(project) / detail_rel, status)
        except OSError as exc:
            warning = f"⚠️ [ledger] อัปเดต detail file ของ {role} ไม่สำเร็จ: {exc}"
            logger.warning("task_ledger detail flip failed for %s/%s: %s", project, role, exc)

    return True, warning


def mark_done(
    project: str, role: str, status: str, ts: datetime | None = None, reason: str | None = None
) -> str:
    """Flip the currently-open ledger row for *role* to *status*.

    `status` is one of ``"ok"`` (clean done), ``"fail"`` (`takkub done
    --fail`), ``"cancelled"`` (`takkub done --cancelled` / `close --cancel`,
    #1068), or ``"closed"`` (pane closed without ever calling done).
    Looks up the role's open row via the state's `open` index (set by
    `create_assignment`) — a role with no open row (ledger write failed
    earlier, or this is a second close after done already flipped it) is a
    no-op, never a crash. Returns `""` on success, else a Lead-facing
    warning.
    """
    if status not in _VALID_STATUSES:
        raise ValueError(f"invalid status: {status!r}")
    ts = ts or datetime.now()
    state = _load_state(project)
    changed, warning = _resolve_open_row(state, project, role, status, ts, reason=reason)
    if not changed:
        return ""

    try:
        _save_state(project, state)
        _regen_index(project, state)
    except OSError as exc:
        w2 = f"⚠️ [ledger] เขียน INDEX.md ของ {project} ไม่สำเร็จ: {exc}"
        logger.warning("task_ledger INDEX write failed for %s: %s", project, exc)
        warning = f"{warning}\n{w2}" if warning else w2

    return warning


def _orphan_candidates(state: dict, live_roles: frozenset[str], today: str) -> list[str]:
    """Roles whose open row is safe to auto-reconcile (issue #166).

    A row qualifies only when BOTH hold:
      1. its assign *date* is strictly before *today* — a same-day row is
         left alone because `spawn_engine._auto_respawn` can still bring
         that exact pane back a few seconds after a restart (it re-sends
         the cached task directly and never calls `create_assignment`, so a
         respawned pane's row legitimately stays "working" and must not be
         closed out from under it); and
      2. *role* has no live pane right now (`live_roles`) — belt-and-
         suspenders for the rare case a stale-dated row's pane is somehow
         still alive (cockpit left running across midnight).
    Two cockpit instances never collide here: each instance's RUNTIME_DIR
    (and therefore its `.ledger-state.json`) is already instance-scoped, so
    this only ever sees its own process's panes.
    """
    return [
        role
        for role, ptr in state.get("open", {}).items()
        if ptr["date"] < today and role not in live_roles
    ]


def preview_reconcile(
    project: str, live_roles: frozenset[str], today: str | None = None
) -> list[dict]:
    """Read-only preview of what `reconcile_orphaned` would close — for
    `takkub task reconcile --dry-run`. Never mutates state on disk."""
    today = today or datetime.now().strftime("%Y-%m-%d")
    state = _load_state(project)
    out = []
    for role in _orphan_candidates(state, live_roles, today):
        ptr = state["open"][role]
        row, _rows = _open_row(state, ptr)
        out.append(
            {
                "role": role,
                "date": ptr["date"],
                "summary": row.get("summary", "") if row else "",
            }
        )
    return out


def reconcile_orphaned(
    project: str, live_roles: frozenset[str], today: str | None = None
) -> tuple[list[str], str]:
    """Close every ledger row still marked "working" whose owning session is
    provably gone (issue #166 — a row used to stick at "working" forever
    once the cockpit process that owned it exited, since `mark_done` is only
    ever called from live pane-close/done handlers). See
    `_orphan_candidates` for the safety gate. Rows are flipped to `"closed"`
    with `reason="orphaned"` (never deleted — history stays visible in
    INDEX.md, tagged distinctly from an ordinary close). Returns the list of
    role names actually closed, plus any non-fatal write warning."""
    ts = datetime.now()
    today = today or ts.strftime("%Y-%m-%d")
    state = _load_state(project)
    candidates = _orphan_candidates(state, live_roles, today)
    if not candidates:
        return [], ""

    closed: list[str] = []
    warnings: list[str] = []
    for role in candidates:
        changed, warning = _resolve_open_row(state, project, role, "closed", ts, reason="orphaned")
        if changed:
            closed.append(role)
        if warning:
            warnings.append(warning)

    if closed:
        try:
            _save_state(project, state)
            _regen_index(project, state)
        except OSError as exc:
            w2 = f"⚠️ [ledger] เขียน INDEX.md ของ {project} ไม่สำเร็จ: {exc}"
            logger.warning("task_ledger INDEX write failed for %s: %s", project, exc)
            warnings.append(w2)

    return closed, "\n".join(warnings)


def close_role(
    project: str, role: str, live_roles: frozenset[str], force: bool = False
) -> tuple[bool, str]:
    """Manually close *role*'s open ledger row (`takkub task close --role`).

    Unlike `reconcile_orphaned` this is an explicit, user-directed action, so
    it isn't date-gated — but it still refuses a role with a currently live
    pane (real work in progress) unless *force* is passed, so it can never
    be used to accidentally paper over an active task."""
    state = _load_state(project)
    ptr = state.get("open", {}).get(role)
    if ptr is None:
        return False, f"no open ledger row for role '{role}'"
    if role in live_roles and not force:
        return (
            False,
            f"'{role}' has a live pane right now — close the pane first "
            f"(`takkub close --role {role}`), or pass --force to override",
        )

    ts = datetime.now()
    changed, warning = _resolve_open_row(state, project, role, "closed", ts, reason="manual")
    if not changed:
        return False, f"no open ledger row for role '{role}'"

    try:
        _save_state(project, state)
        _regen_index(project, state)
    except OSError as exc:
        w2 = f"⚠️ [ledger] เขียน INDEX.md ของ {project} ไม่สำเร็จ: {exc}"
        logger.warning("task_ledger INDEX write failed for %s: %s", project, exc)
        warning = f"{warning}\n{w2}" if warning else w2

    msg = f"closed ledger row for '{role}'"
    if warning:
        msg = f"{msg}\n{warning}"
    return True, msg


def _status_suffix(row: dict) -> str:
    status = row["status"]
    done_hhmm = row.get("done_hhmmss") or ""
    if status == "queued":
        return "🕓 อยู่ในคิว (รอ resource slot ว่าง)"
    if status == "working":
        return "⏳ กำลังทำ"
    if status == "ok":
        return f"✅ done `{done_hhmm}`"
    if status == "fail":
        if row.get("reason") == "verdict":  # #1047: review done, result negative
            return f"🔎 ตรวจเสร็จ — ผลไม่ผ่าน `{done_hhmm}`"
        return f"❌ FAILED `{done_hhmm}`"
    if status == "cancelled":
        return f"🚫 ยกเลิก `{done_hhmm}`"
    if status == "closed":
        reason = row.get("reason")
        tag = " (orphaned — session ไม่มีแล้ว)" if reason == "orphaned" else ""
        return f"➖ ปิด{tag} `{done_hhmm}`"
    if status == "superseded":
        return f"🔁 แทนที่ด้วยงานใหม่ `{done_hhmm}`"
    return ""


def _feature_emoji(feat: dict) -> str:
    statuses = {r["status"] for r in feat["rows"]}
    if not statuses:
        return "⏳"
    if "working" in statuses:
        return "🔨"
    if "fail" in statuses:
        return "⚠️"
    if statuses <= _TERMINAL_STATUSES:
        return "✅"
    return "⏳"


def _render_group(group: dict) -> str:
    rows_all = [r for f in group["features"] for r in f["rows"]]
    total = len(rows_all)
    done_ct = sum(1 for r in rows_all if r["status"] == "ok")
    working_ct = sum(1 for r in rows_all if r["status"] == "working")
    lines = [
        f"## 📅 {group['date']} — 🎯 เป้าหมาย: {group['goal']}",
        "",
        f"`progress: {done_ct}/{total} เสร็จ · {working_ct} กำลังทำ`",
        "",
    ]
    for i, feat in enumerate(group["features"], start=1):
        lines.append(f"### {_feature_emoji(feat)} {i}. {feat['name']}")
        for row in feat["rows"]:
            sym = _ROW_SYMBOL.get(row["status"], " ")
            link = (
                f" → [{pathlib.Path(row['detail_rel']).name}]({row['detail_rel']})"
                if row.get("detail_rel")
                else ""
            )
            lines.append(
                f"- [{sym}] `{row['assign_hhmmss']}` **{row['role']}** · {row['cwd']} · "
                f"{row['summary']}{link} — {_status_suffix(row)}{_model_switch_suffix(row)}"
                f"{_impact_outstanding_suffix(row)}"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _regen_index(project: str, state: dict) -> None:
    header = (
        f"# 📋 Task Ledger — {project}\n\n"
        "> สารบัญงานทั้งหมด · เปิดไฟล์เดียวเห็นว่า **สั่งอะไร · ใครทำ · เสร็จยัง** · "
        "คลิกชื่อไฟล์อ่าน detail เต็ม\n"
        "> สถานะ: `[ ]` รอคิว · `[~]` กำลังทำ · `[x]` เสร็จ · `[!]` FAILED · "
        "`[/]` ยกเลิก · `[-]` ปิดโดยไม่มี done · `[>]` แทนที่ด้วยงานใหม่ (re-assign ก่อน done)\n\n"
        "---\n\n"
    )
    body = "\n---\n\n".join(_render_group(g) for g in state.get("groups", []))
    _write_index_text(_index_path(project), header + body)


# #640: INDEX.md is a human-readable summary rebuilt on every assign/done —
# the rendering is cheap string work, but the write went to disk on the Qt
# main thread (a 1.6s stall recorded at `_regen_index` → `_atomic_write` →
# `pathlib.open` inside `orchestrator.assign`). The ledger state JSON stays a
# synchronous write (it is the source of truth later reads depend on); only
# this derived file is written by a background writer that coalesces bursts
# to the latest text per path. `TAKKUB_LEDGER_INDEX_SYNC=1` keeps it inline
# (the test suite sets it, since many tests read INDEX.md straight after).
_INDEX_PENDING: dict[pathlib.Path, str] = {}
_INDEX_LOCK = threading.Lock()
_INDEX_WRITER_RUNNING = False


def _write_index_text(path: pathlib.Path, text: str) -> None:
    global _INDEX_WRITER_RUNNING
    if os.environ.get("TAKKUB_LEDGER_INDEX_SYNC", "").strip() == "1":
        _atomic_write(path, text)
        return
    with _INDEX_LOCK:
        _INDEX_PENDING[path] = text
        if _INDEX_WRITER_RUNNING:
            return
        _INDEX_WRITER_RUNNING = True
    threading.Thread(target=_drain_index_writes, daemon=True, name="ledger-index-writer").start()


def _drain_index_writes() -> None:
    global _INDEX_WRITER_RUNNING
    while True:
        with _INDEX_LOCK:
            if not _INDEX_PENDING:
                _INDEX_WRITER_RUNNING = False
                return
            path, text = _INDEX_PENDING.popitem()
        try:
            _atomic_write(path, text)
        except OSError as exc:
            logger.warning("task_ledger INDEX write failed for %s: %s", path, exc)


def flush_index_writes(timeout: float = 5.0) -> bool:
    """Wait for pending INDEX.md writes (shutdown / tests). True when drained."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _INDEX_LOCK:
            if not _INDEX_PENDING and not _INDEX_WRITER_RUNNING:
                return True
        time.sleep(0.02)
    return False
