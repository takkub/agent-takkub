"""State for the web chrome's office 3D view: every team position and its panes.

Read-only over data the cockpit already holds; built only while the view is on.
:func:`build_office` runs on the Qt main thread on every state push, so it never
reads a file itself: team positions, ledger rows and the office look are
refreshed on ``bg_pool`` and the last result is served meanwhile."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from . import bg_pool, cockpit_theme, provider_config, provider_state, roles

_log = logging.getLogger(__name__)
_PROVIDERS = ("codex", "gemini", "opencode", "cursor")
_CHECKERS = ("reviewer", "qa", "critic")
# settings saves call `invalidate()`; the TTL only covers other writers (CLI)
_TEAM_TTL_S = 10.0
_TASKS_TTL_S = 2.0
_LOOK_TTL_S = 30.0
_BOARD_MAX = 4  # notes per whiteboard column (12 in all)
# same knob and default as orchestrator.STALL_THRESHOLD_SEC (it may not be imported here)
_STALL_S = int(os.environ.get("TAKKUB_STALL_THRESHOLD_SEC", "300"))

# what the owner may choose (the page sends indexes/keys, never colours)
HATS = ("none", "cap", "beanie", "headset", "crown")
WEAPONS = ("staff", "paper", "chicken")
PETS = ("cat", "dog")
HAIR_STYLES = 4
SHIRTS = 8
_NICK_MAX = 16

_cache: dict[tuple[str, str], tuple[float, Any]] = {}  # key -> (expires, value)
_inflight: set[tuple[str, str]] = set()
_ledger_seen: dict[str, tuple[int, str, dict]] = {}  # project -> (mtime_ns, day, view)
_EMPTY_LEDGER: dict = {"tasks": {}, "last": {}, "reviews": {}, "medals": {}}
_pending: dict[str, dict] = {}  # project -> office.json keys not yet on disk
_pending_lock = threading.Lock()
_write_lock = threading.Lock()  # one office.json read-merge-write at a time
_unreadable: set[str] = set()  # projects whose page is showing defaults


def invalidate() -> None:
    """Re-read on the next push (the old list is still served until then)."""
    for key, (_, value) in list(_cache.items()):
        _cache[key] = (0.0, value)


def _cached(kind: str, project: str, ttl: float, load: Callable[[str], Any], empty: Any) -> Any:
    key = (kind, project)
    expires, value = _cache.get(key, (0.0, empty))
    if time.monotonic() >= expires and key not in _inflight:
        _inflight.add(key)

        def _run() -> None:
            try:
                _cache[key] = (time.monotonic() + ttl, load(project))
            except Exception:
                _log.exception("office view: %s unavailable", kind)
                _cache[key] = (time.monotonic() + ttl, value)
            finally:
                _inflight.discard(key)

        bg_pool.submit(_run)
    return value


def positions(project: str) -> list[dict]:
    """Every position of the team, from the project's role settings."""
    from . import pipeline_config, role_models, team_preset

    preset = team_preset.snapshot(project)[0].get("roles", {})
    switched = pipeline_config.load(project).get("rolesEnabled", {})
    out = []
    for name in roles.all_role_names():
        if name == "shell":
            continue
        role = roles.by_name(name)
        enabled = switched.get(name, True) and preset.get(name, True)
        if name in _PROVIDERS:
            enabled = enabled and not provider_state.is_disabled(name)
        provider = provider_config.provider_for(name, project)
        out.append(
            {
                "role": name,
                "label": role.label,
                "color": cockpit_theme.ROLE_COLORS.get(name, role.color),
                "enabled": bool(enabled) or name == "lead",
                "provider": provider,
                "model": role_models.model_for(name, provider, project) or "ค่าเริ่มต้น",
            }
        )
    return out


# ── ledger ──────────────────────────────────────────────────────────
def ledger_view(state: dict, today: str) -> dict:
    """What the office shows from a ledger state:
    tasks   role -> summary of its newest still-working row
    last    role -> {"id", "status"} of its newest row
    reviews checking role -> the role whose work it is checking
    medals  role -> {"closed", "first"} for rows finished *today*"""
    tasks: dict[str, str] = {}
    last: dict[str, tuple[str, dict]] = {}
    reviews: dict[str, str] = {}
    medals: dict[str, dict[str, int]] = {}
    for group in state.get("groups", []):
        date = str(group.get("date") or "")
        for feature in group.get("features", []):
            rows = feature.get("rows", [])
            failed: set[str] = set()
            for row in rows:
                role, status = str(row.get("role")), row.get("status")
                stamp = f"{date} {row.get('assign_hhmmss') or ''}"
                if role not in last or stamp >= last[role][0]:
                    last[role] = (stamp, {"id": str(row.get("task_id")), "status": status})
                if status == "working":
                    tasks[role] = str(row.get("summary") or "")
                    if role.split("#")[0] in _CHECKERS:
                        for other in reversed(rows):
                            target = str(other.get("role"))
                            if target.split("#")[0] not in (*_CHECKERS, "lead"):
                                reviews[role] = target
                                break
                if status == "fail":
                    failed.add(role)
                elif status == "ok" and date == today:
                    medal = medals.setdefault(role, {"closed": 0, "first": 0})
                    medal["closed"] += 1
                    if role not in failed:
                        medal["first"] += 1
    return {
        "tasks": tasks,
        "last": {role: row for role, (_, row) in last.items()},
        "reviews": reviews,
        "medals": medals,
    }


def _load_ledger(project: str) -> dict:
    from . import task_ledger

    try:
        mtime = os.stat(task_ledger._state_path(project)).st_mtime_ns
    except OSError:
        return _EMPTY_LEDGER
    today = datetime.now().strftime("%Y-%m-%d")
    seen = _ledger_seen.get(project)
    if seen is not None and seen[:2] == (mtime, today):
        return seen[2]
    view = ledger_view(task_ledger.load_state(project), today)
    _ledger_seen[project] = (mtime, today, view)
    return view


# ── office look (dress-up, toggles) ─────────────────────────────────
def look_path(project: str) -> Path:
    from .config import validate_name
    from .core.storage.layout import storage_layout_v2

    project_dir = storage_layout_v2().project(validate_name(project, "project")).root
    return project_dir / "office" / "office.json"


def clean_look(raw: Any) -> dict:
    """The page is a trust boundary: keep only known keys with known values."""
    raw = raw if isinstance(raw, dict) else {}

    def pick(value: Any, allowed: tuple) -> str:
        return value if value in allowed else allowed[0]

    def index(value: Any, size: int) -> int:
        return value if isinstance(value, int) and 0 <= value < size else -1  # -1 = default

    out_roles = {}
    source = raw.get("roles") if isinstance(raw.get("roles"), dict) else {}
    for name, item in list(source.items())[:64]:
        if not isinstance(item, dict) or not isinstance(name, str) or len(name) > 40:
            continue
        nick = item.get("nick")
        out_roles[name] = {
            "hat": pick(item.get("hat"), HATS),
            "hair": index(item.get("hair"), HAIR_STYLES),
            "shirt": index(item.get("shirt"), SHIRTS),
            "nick": nick.strip()[:_NICK_MAX] if isinstance(nick, str) else "",
        }
    corner = raw.get("pipCorner")
    return {
        "roles": out_roles,
        "weapon": pick(raw.get("weapon"), WEAPONS),
        "pet": pick(raw.get("pet"), PETS),
        "follow": raw.get("follow") is True,
        "sound": raw.get("sound") is True,
        "pipCorner": corner if corner in (0, 1, 2, 3) else 3,
    }


def _read_office(project: str) -> dict:
    """``{}`` only when there is no file; raises when one exists but is unreadable."""
    try:
        text = look_path(project).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("office.json is not an object")
    return data


def _flush_office(project: str) -> None:
    """Merge what is queued into office.json. Whichever worker runs first writes
    the latest values, so two quick clicks cannot land out of order."""
    from .core.storage.json_io import write_json_atomic

    with _write_lock:
        with _pending_lock:
            patch = _pending.pop(project, None)
        if not patch:
            return
        try:
            data = _read_office(project)
            write_json_atomic(look_path(project), {**data, **patch}, durable=False)
        except (OSError, ValueError):
            # an unreadable file is left as it is rather than replaced
            _log.warning("office.json of %s not written", project, exc_info=True)


def _queue_office(project: str, patch: dict) -> None:
    with _pending_lock:
        _pending.setdefault(project, {}).update(patch)
    bg_pool.submit(_flush_office, project)


def load_look(project: str) -> dict:
    try:
        data = _read_office(project)
    except (OSError, ValueError):
        _unreadable.add(project)
        raise
    _unreadable.discard(project)
    return clean_look(data)


def save_look(project: str, raw: Any) -> dict:
    """Update the served value at once; the write itself runs off the Qt thread."""
    look = clean_look(raw)
    _cache[("look", project)] = (time.monotonic() + _LOOK_TTL_S, look)
    # built on defaults because the load failed: keep it for the session only
    if project not in _unreadable:
        _queue_office(project, look)
    return look


def stored_view_mode(project: str) -> str:
    """``text`` / ``3d`` / ``pip``; per instance, since it lives under DATA_HOME."""
    try:
        mode = _read_office(project).get("viewMode")
    except (OSError, ValueError):
        return "text"
    return mode if mode in ("3d", "pip") else "text"


def save_view_mode(project: str, mode: str) -> None:
    _queue_office(project, {"viewMode": mode})


def look_of(project: str) -> dict:
    return _cached("look", project, _LOOK_TTL_S, load_look, clean_look({}))


# ── per-push snapshot (in-memory reads only) ────────────────────────
def context_pct(pane: Any) -> int | None:
    from .token_meter import effective_context_limit

    try:
        usage = pane.current_usage()
        if not usage:
            return None
        limit = effective_context_limit(
            usage["model"], usage["prompt"], base=getattr(pane, "_context_limit", None)
        )
        return round(100 * usage["prompt"] / limit) if limit else None
    except Exception:
        return None


def provider_quota(usage: dict) -> dict[str, int]:
    """provider -> % used, from the usage popup model. With several accounts the
    pane's account is unknown, so take the one with the most room left."""
    from .usage_meter import PROVIDER_LABELS

    keys = {label: key for key, label in PROVIDER_LABELS.items()}
    out = {}
    for zone in usage.get("zones", []):
        worst = [
            max(bars)
            for account in zone.get("accounts", [])
            if (bars := [row[2] for row in account.get("rows", []) if row[0] == "bar"])
        ]
        if worst:
            out[keys.get(zone.get("title"), zone.get("title"))] = round(min(worst))
    return out


def _stalled(orch: Any, project: str, role: str, now: float, threshold: float) -> bool:
    """The cockpit's stall bar (`takkub status`), from its in-memory clocks only."""
    ps = getattr(orch, "_pane_state", {}).get(f"{project}::{role}")
    if ps is None:
        return False
    last = max(ps.last_content_change_ts or 0.0, ps.last_send_ts or 0.0)
    return bool(last) and now - last >= threshold


def _board(project: str) -> dict:
    from . import backlog
    from .web_chrome import _short_title

    columns: dict[str, list] = {"todo": [], "doing": [], "done": []}
    counts = {"todo": 0, "doing": 0, "done": 0}
    where = {"doing": "doing", "review": "doing", "done": "done"}
    where.update(dict.fromkeys(("todo", "waiting", "blocked"), "todo"))
    try:
        items = backlog.list_items_shared(project)
    except Exception:
        items = []
    for item in items:
        column = where.get(item.get("status"))
        if column is None:
            continue
        counts[column] += 1
        if len(columns[column]) < _BOARD_MAX:
            title = _short_title(str(item.get("title") or ""), str(item.get("detail") or ""))
            columns[column].append({"title": title[:60], "status": item.get("status")})
    return {"columns": columns, "counts": counts}


def build_office(mw: Any, tab: Any, attn: dict[str, str], state: dict) -> dict:
    from .web_chrome import _pane_status, _short_title

    project = tab.project_name
    ledger = _cached("tasks", project, _TASKS_TTL_S, _load_ledger, _EMPTY_LEDGER)
    backlog = state.get("tasks", {})
    questions = {q["role"]: q for q in backlog.get("questions", [])}
    now = time.time()
    panes = []
    for role, pane in {"lead": tab.lead_pane, **tab.teammate_panes}.items():
        if pane is None or not getattr(getattr(pane, "session", None), "is_alive", False):
            continue
        status, text = _pane_status(pane, attn.get(role, ""))
        disp = pane.provider_model_display()
        summary = ledger["tasks"].get(role, "")
        question = questions.get(role)
        panes.append(
            {
                "role": role,
                "status": status,
                "statusText": text or "ว่าง",
                "task": _short_title(summary)[:60],
                "note": os.fspath(pane.last_note or "")[:120],
                "model": disp.short_text if disp else "",
                "ctx": context_pct(pane),
                "stalled": status == "running"
                and _stalled(getattr(mw, "orch", None), project, role, now, _STALL_S),
                "question": str(question["text"])[:80] if question else "",
                "inCard": bool(question and question["inCard"]),
            }
        )
    usage = state.get("usage") or {}
    chip = getattr(getattr(mw, "_usage_meter", None), "chip", None)
    team = _cached("team", project, _TEAM_TTL_S, positions, [])
    return {
        "project": project,
        "positions": team,
        "panes": panes,
        "last": ledger["last"],
        "openTasks": sorted(ledger["tasks"]),
        "reviews": ledger["reviews"],
        "medals": ledger["medals"],
        "quota": provider_quota(usage),
        "board": _board(project),
        "look": look_of(project),
        "projects": [
            {k: p.get(k) for k in ("index", "name", "active", "alive", "running")}
            for p in state.get("projects", [])
        ],
        "tv": {
            "panes": len(panes),
            "running": sum(1 for p in panes if p["status"] == "running"),
            "pending": backlog.get("total", 0),
            "quota": usage.get("chip") or (chip[0] if chip else "—"),
        },
    }
