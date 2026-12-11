"""Pipeline page — saved templates (list, duplicate, delete) and the hop builder
for the selected template.

Display layer only. Templates/hops come from the Qt SettingsWindow's
`_pipeline_payload`; Duplicate/Delete run the model's own handlers (they write
through, exactly as in Qt). Hop edits are staged on the page and, on Save, put
into the model's `_pb_hops` so `_on_save_apply_clicked` writes them in its one
transaction (STAGED)."""

from __future__ import annotations

import logging
from typing import Any

_log = logging.getLogger(__name__)

STAGED = True

# live pre-run summary requested by the page for hops that differ from disk
_LIVE: dict[str, dict[str, Any]] = {}
# after Duplicate: tell the page which template to select
_FOCUS: dict[str, Any] = {"tid": "", "n": 0}


def _sw():
    from .. import settings_window as sw

    return sw


def _ensure(m) -> None:
    m._ensure_view_built(_sw().VIEW_PIPELINE_BUILDER)


def _templates(m) -> dict[str, list[list[dict]]]:
    return {
        t["id"]: [[dict(e) for e in hop] for hop in t.get("hops", [])]
        for t in m._pipeline_payload.get("templates", [])
    }


def _summary_lines(m, hops: list[list[dict]], preset: str | None) -> list[str]:
    from .. import team_preset

    cfg = None
    if preset and preset in (*team_preset.QUICK_PRESET_IDS, "custom"):
        try:
            cfg = team_preset.resolve(preset, m._project)
        except Exception:
            cfg = None
    return team_preset.pipeline_hop_summary_lines(
        hops, m._project, cfg=cfg or m._current_team_cfg()
    )


def schema(m) -> list[dict[str, Any]]:
    from .. import cockpit_theme, pipeline_config, team_preset
    from .. import roles as roles_mod

    _ensure(m)
    sw = _sw()
    try:
        tpls = [
            {"id": t["id"], "name": t["name"], "builtin": bool(t.get("builtin"))}
            for t in m._pipeline_payload.get("templates", [])
        ]
        all_roles = list(pipeline_config.valid_roles())
        labels, colors, en_base, en_preset = {}, {}, {}, {}
        presets = list(team_preset.QUICK_PRESET_IDS)
        cfgs = {pid: team_preset.resolve(pid, m._project) for pid in presets}
        for role in all_roles:
            r = roles_mod.by_name(role)
            labels[role] = sw._hop_role_label(role)
            colors[role] = cockpit_theme.ROLE_COLORS.get(
                role, r.color if r else cockpit_theme.ROLE_COLOR_FALLBACK
            )
            en_base[role] = bool(m._pipeline_role_enabled(role))
            en_preset[role] = {
                pid: bool(team_preset._can_spawn_from_cfg(role, cfgs[pid], m._project)[0])
                for pid in presets
            }
        templates = _templates(m)
        summaries = {}
        for tid, hops in templates.items():
            try:
                summaries[tid] = _summary_lines(m, hops, None) if hops else []
            except Exception as exc:  # a bad role in a saved template must not blank the page
                summaries[tid] = [f"สรุปไม่ได้: {exc}"]
        return [
            {
                "title": "Pipeline",
                "hint": "template ที่บันทึกไว้ (ซ้าย) และลำดับ hop ของ template ที่เลือก (ขวา) — Duplicate / Delete มีผลทันที ส่วนการแก้ hop มีผลเมื่อกด บันทึกและใช้",
                "fields": [
                    {
                        "id": "builder",
                        "type": "p_builder",
                        "label": "Pipeline",
                        "templates": tpls,
                        "palette": [r for r in sw._pipeline_palette_roles(m._project)],
                        "sections": [
                            {"label": lab, "roles": list(rs)}
                            for lab, rs in sw._hop_add_role_sections(m._project)
                        ],
                        "labels": labels,
                        "colors": colors,
                        "en_base": en_base,
                        "en_preset": en_preset,
                        "brains": list(team_preset.SECONDARY_BRAIN_ROLES),
                        "summaries": summaries,
                    },
                    {"id": "summary", "type": "p_noop"},
                    {"id": "focus", "type": "p_noop"},
                ],
            }
        ]
    except Exception as exc:
        _log.exception("pipeline page schema failed")
        return [
            {
                "title": "Pipeline",
                "fields": [
                    {
                        "id": "err",
                        "type": "readonly",
                        "label": "อ่านค่าไม่สำเร็จ",
                        "value": str(exc)[:200],
                    }
                ],
            }
        ]


def get_values(m) -> dict[str, Any]:
    _ensure(m)
    first = next(iter(_templates(m)), "")
    return {
        "builder": {"templates": _templates(m)},
        "summary": dict(_LIVE),
        "focus": dict(_FOCUS),
        "selected": getattr(m, "_tpl_selected_id", None) or first,
    }


def apply(m, ch: dict[str, Any]) -> None:
    _ensure(m)
    if "builder" not in ch:
        return
    want = (ch["builder"] or {}).get("templates") or {}
    have = _templates(m)
    changed = [tid for tid, hops in want.items() if tid in have and hops != have[tid]]
    if not changed:
        return
    for tid in changed[:-1]:  # extra templates: the model's own write-through persist
        for t in m._pipeline_payload["templates"]:
            if t["id"] == tid:
                t["hops"] = [[dict(e) for e in hop] for hop in want[tid]]
    if len(changed) > 1:
        m._persist_pipeline_payload()
    last = changed[-1]
    m._load_pb_hops(last)  # sets _pb_template_id; _on_save_apply_clicked writes _pb_hops for it
    m._pb_hops = [[dict(e) for e in hop] for hop in want[last]]


def _select(m, tid: str) -> bool:
    lst = m._tpl_list
    from PyQt6.QtCore import Qt

    for i in range(lst.count()):
        if lst.item(i).data(Qt.ItemDataRole.UserRole) == tid:
            lst.setCurrentRow(i)
            return True
    return False


def act(m, name: str, args: dict[str, Any]) -> None:
    _ensure(m)
    if name == "summary":
        tid = str(args.get("tid") or "")
        try:
            lines = (
                _summary_lines(m, args.get("hops") or [], args.get("preset"))
                if args.get("hops")
                else []
            )
        except Exception as exc:
            lines = [f"สรุปไม่ได้: {exc}"]
        _LIVE[tid] = {"key": str(args.get("key") or ""), "lines": lines}
    elif name == "duplicate":
        before = set(_templates(m))
        if _select(m, str(args.get("tid") or "")):
            m._on_template_duplicate_clicked()
            new = [t for t in _templates(m) if t not in before]
            if new:
                _FOCUS["tid"] = new[0]
                _FOCUS["n"] += 1
    elif name == "delete":
        if _select(m, str(args.get("tid") or "")):
            m._on_template_delete_clicked()  # asks to confirm, builtin refused
    _trim_live(m)


def _trim_live(m) -> None:
    have = set(_templates(m))
    for k in [k for k in _LIVE if k not in have]:
        _LIVE.pop(k, None)
