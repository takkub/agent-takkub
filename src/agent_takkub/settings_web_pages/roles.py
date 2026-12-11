"""Roles & ตำแหน่ง page — team size presets, roster (provider / model / effort /
on-off per role), providers (on-off + default model), secondary brains, boot
provider-update choice.

Display layer only. Values are read from the Qt SettingsWindow widgets
(`_role_provider_combos`, `_role_model_combos`, `_role_effort_combos`,
`_role_toggles`, `_provider_toggles`, `_provider_model_combos`, ...) and written
by DRIVING those widgets, then the model's own `_on_save_apply_clicked`
(STAGED) persists everything in its one transaction. Nothing here saves."""

from __future__ import annotations

import logging
from typing import Any

_log = logging.getLogger(__name__)

STAGED = True

_EFFORT_LABELS = {
    "default": "(ตามค่าเริ่มต้นของ role)",
    "model": "model นี้ไม่มี effort",
    "provider": "provider นี้ยังไม่รองรับ effort",
}


def _sw():
    from .. import settings_window as sw

    return sw


def _ensure(m) -> None:
    m._ensure_view_built(_sw().VIEW_PROVIDERS_ROLES)


def _err_card(title: str, exc: Exception) -> dict[str, Any]:
    _log.exception("roles page: %s failed", title)
    return {
        "title": title,
        "fields": [
            {
                "id": "err_" + title,
                "type": "readonly",
                "label": "อ่านค่าไม่สำเร็จ",
                "value": str(exc)[:200],
            }
        ],
    }


# ── data helpers ────────────────────────────────────────────────────────
def _role_rows(m) -> list[dict[str, Any]]:
    """Every role row the Qt roster rendered (lead + positions + reviewers + extras)."""
    from .. import cockpit_theme, custom_roles, team_preset
    from .. import roles as roles_mod

    groups = team_preset.role_groups(m._project)
    order = [("lead", "positions")]
    order += [(r, "positions") for r in groups["positions"]]
    order += [(r, "reviewers") for r in groups["reviewer_modes"]]
    order += [(r, "extras") for r in groups["extra_positions"]]
    custom = set(custom_roles.list_role_names())
    reviewer_desc = {
        "reviewer": "ตรวจโค้ดและหาข้อผิดพลาด",
        "qa": "ทดสอบหน้าเว็บและการใช้งานจริง (e2e)",
        "critic": "ตรวจความสวยงามและความชัดเจนของ UI/ภาพหน้าจอ",
    }
    rows = []
    for role, grp in order:
        if role not in m._role_provider_combos:
            continue
        r = roles_mod.by_name(role)
        color = cockpit_theme.ROLE_COLORS.get(
            role, r.color if r else cockpit_theme.ROLE_COLOR_FALLBACK
        )
        if grp == "reviewers":
            label = team_preset.REVIEWER_MODE_LABELS.get(role, role.capitalize())
            desc = reviewer_desc.get(role, "")
        else:
            label = r.label if r else role.capitalize()
            desc = (
                "Cockpit coordinator — เปลี่ยน CLI ได้ (บาง feature หายเมื่อไม่ใช่ Claude)"
                if role == "lead"
                else ""
            )
        rows.append(
            {
                "role": role,
                "label": label,
                "color": color,
                "desc": desc,
                "group": grp,
                "toggle": role in m._role_toggles,
                "deletable": role in custom,
                "lead": role == "lead",
            }
        )
    return rows


def _provider_options(m) -> list[list[Any]]:
    from .. import provider_config

    sw = _sw()
    return [
        [p, p.capitalize(), bool(sw._provider_installed(p))]
        for p in sorted(provider_config.VALID_PROVIDERS)
    ]


def _preset_models(provider: str) -> list[str]:
    from .. import provider_model_catalog

    sw = _sw()
    return list(
        provider_model_catalog.merge_catalog(
            sw._MODELS_BY_PROVIDER.get(provider, ()), provider_model_catalog.cached_ids(provider)
        )
    )


def _effort_table(providers: list[str], models: dict[str, list[str]]) -> dict[str, Any]:
    from .. import provider_spec

    out: dict[str, Any] = {}
    for p in providers:
        per: dict[str, Any] = {}
        for mod in ["", *models.get(p, [])]:
            levels = list(provider_spec.effort_levels_for(p, mod))
            reason = "" if levels else (provider_spec.effort_unsupported_reason(p, mod) or "model")
            per[mod] = {"levels": levels, "reason": reason}
        out[p] = per
    return out


def _preview_maps(m, rows: list[dict[str, Any]]) -> tuple[dict, dict, dict]:
    """Per preset: role -> would-spawn switch state, # positions active, exec line."""
    from .. import team_preset

    ids = list(team_preset.QUICK_PRESET_IDS)
    cur = team_preset.current_preset_id(m._project)
    if cur not in ids:
        ids.append(cur)
    switch: dict[str, dict[str, bool]] = {}
    active: dict[str, int] = {}
    execs: dict[str, str] = {}
    positions = [r["role"] for r in rows if r["group"] == "positions" and not r["lead"]]
    for pid in ids:
        cfg = team_preset.resolve(pid, m._project)
        switch[pid] = {
            r["role"]: bool(team_preset._can_spawn_from_cfg(r["role"], cfg, m._project)[0])
            for r in rows
            if not r["lead"]
        }
        active[pid] = sum(1 for r in positions if cfg["roles"].get(r, False))
        execs[pid] = "แตกหลายคน" if cfg["exec_mode"] == "parallel" else "1 คน/ตำแหน่ง"
    return switch, active, execs


# ── schema ──────────────────────────────────────────────────────────────
def schema(m) -> list[dict[str, Any]]:
    from .. import provider_state, team_preset

    _ensure(m)
    sw = _sw()
    cards: list[dict[str, Any]] = []

    # 1. team size
    try:
        switch, active, execs = _preview_maps(m, _role_rows(m))
        cur_id = team_preset.current_preset_id(m._project)
        cards.append(
            {
                "title": "ขนาดทีมของโปรเจคนี้",
                "hint": "โหมดทำเอง Lead ยังต้องรัน test/screenshot ก่อนปิดงาน และ qa-gate ยังตรวจก่อน push",
                "fields": [
                    {
                        "id": "team_preset",
                        "type": "r_presets",
                        "label": "ขนาดทีม",
                        "options": [
                            {
                                "id": pid,
                                "label": team_preset.label(pid),
                                "desc": team_preset.description(pid),
                                "note": team_preset.pane_note(pid),
                                "exec": execs.get(pid, ""),
                            }
                            for pid in team_preset.QUICK_PRESET_IDS
                        ],
                        "standing": cur_id,
                        "standing_label": team_preset.label(cur_id),
                        "exec": execs,
                    }
                ],
            }
        )
    except Exception as exc:
        cards.append(_err_card("ขนาดทีมของโปรเจคนี้", exc))
        switch, active = {}, {}

    # 2. roster (+ reviewers + extras share one value `roles`)
    try:
        rows = _role_rows(m)
        provs = _provider_options(m)
        provider_ids = [p[0] for p in provs]
        models = {p: _preset_models(p) for p in provider_ids}
        tiers = {r["role"]: sw._teammate_tier(r["role"])[1] for r in rows}
        mdef = {
            r["role"]: {p: sw._model_default_label(r["role"], p, m._project) for p in provider_ids}
            for r in rows
        }
        common = {
            "providers": provs,
            "models": models,
            "efforts": _effort_table(provider_ids, models),
            "tiers": tiers,
            "mdef": mdef,
            "effort_labels": _EFFORT_LABELS,
            "switch": switch,
            "active": active,
        }
        cards.append(
            {
                "title": "ตำแหน่งในทีม",
                "hint": "ไม่มีตำแหน่งไหนรันเอง — รันเมื่อ Lead สั่ง หรือสั่งรัน Pipeline",
                "fields": [
                    {
                        "id": "new_role",
                        "type": "button",
                        "label": "ตำแหน่งเฉพาะโปรเจค",
                        "text": "+ ตำแหน่งเฉพาะโปรเจค",
                        "hint": "เปิดฟอร์มสร้างตำแหน่งใหม่ (หน้าต่างเดิม) — สร้างเสร็จรายการนี้อัปเดตเอง",
                    },
                    {
                        "id": "roles",
                        "type": "r_roster",
                        "label": "ตำแหน่งในทีม",
                        "group": "positions",
                        "bulk": True,
                        "rows": [r for r in rows if r["group"] == "positions"],
                        **common,
                    },
                ],
            }
        )
        cards.append(
            {
                "title": "ตรวจสอบคุณภาพ",
                "hint": "แยกหน้าที่และตั้งค่าแต่ละตำแหน่งได้อิสระ — Reviewer ตรวจโค้ด · QA ทดสอบการใช้งาน · Design Critic ตรวจ UI/ภาพหน้าจอ",
                "fields": [
                    {
                        "id": "roles",
                        "type": "r_roster",
                        "label": "ตรวจสอบคุณภาพ",
                        "group": "reviewers",
                        "rows": [r for r in rows if r["group"] == "reviewers"],
                        **common,
                    }
                ],
            }
        )
        cards.append(
            {
                "title": "ตำแหน่งเสริม",
                "hint": "ปิดอยู่โดยดีฟอลต์ในทุก preset — เปิดได้เมื่อต้องใช้",
                "fields": [
                    {
                        "id": "roles",
                        "type": "r_roster",
                        "label": "ตำแหน่งเสริม",
                        "group": "extras",
                        "collapsible": True,
                        "rows": [r for r in rows if r["group"] == "extras"],
                        **common,
                    }
                ],
            }
        )
    except Exception as exc:
        cards.append(_err_card("ตำแหน่งในทีม", exc))

    # 3. secondary brains + providers
    try:
        from .. import cockpit_theme
        from .. import roles as roles_mod

        plist = []
        for p in sorted(provider_state.TOGGLABLE):
            r = roles_mod.by_name(p)
            plist.append(
                {
                    "provider": p,
                    "label": p.capitalize(),
                    "color": cockpit_theme.ROLE_COLORS.get(
                        p, r.color if r else cockpit_theme.ROLE_COLOR_FALLBACK
                    ),
                    "desc": sw._PROVIDER_DESC.get(p, ""),
                    "installed": bool(sw._provider_installed(p)),
                    "models": _preset_models(p),
                    "mdefault": sw._model_default_label(None, p, m._project),
                }
            )
        cards.append(
            {
                "title": "สมองเสริม",
                "hint": "ความเห็นที่สอง — ไม่ใช่ตำแหน่งในทีม · เปิด/ปิดที่การ์ด Providers ด้านล่าง",
                "fields": [
                    {"id": "providers", "type": "r_brains", "label": "สมองเสริม", "providers": plist}
                ],
            }
        )
        cards.append(
            {
                "title": "Providers",
                "hint": "provider ที่ปิดหรือยังไม่ติดตั้ง -> provider ถัดไปที่เปิดอยู่รับตำแหน่งแทนอัตโนมัติ (role เดิม, engine เปลี่ยน — วนตามลำดับ claude → codex → gemini → opencode → cursor)",
                "fields": [
                    {
                        "id": "providers",
                        "type": "r_providers",
                        "label": "Providers",
                        "providers": plist,
                    }
                ],
            }
        )
    except Exception as exc:
        cards.append(_err_card("Providers", exc))

    # 4. boot provider update (write-through on the model)
    try:
        combo = m._boot_provider_choice
        cards.append(
            {
                "title": "ตอนเปิดโปรแกรม: อัพเดต provider",
                "hint": "การตั้งค่านี้ใช้กับ provider เท่านั้น — ถ้ามี Cockpit เวอร์ชันใหม่ จะถามทุกครั้งไม่ว่าเลือกอะไร",
                "fields": [
                    {
                        "id": "boot_choice",
                        "type": "select",
                        "options": [
                            [str(combo.itemData(i)), combo.itemText(i)]
                            for i in range(combo.count())
                        ],
                    }
                ],
            }
        )
    except Exception as exc:
        cards.append(_err_card("ตอนเปิดโปรแกรม: อัพเดต provider", exc))
    return cards


# ── values ──────────────────────────────────────────────────────────────
def get_values(m) -> dict[str, Any]:
    from .. import provider_state, team_preset

    _ensure(m)
    sw = _sw()
    roles: dict[str, Any] = {}
    for role, pc in m._role_provider_combos.items():
        entry = {
            "provider": str(pc.currentData() or ""),
            "model": sw._combo_model(m._role_model_combos[role]),
            "effort": sw._combo_effort(m._role_effort_combos[role]),
        }
        if role in m._role_toggles:
            entry["enabled"] = bool(m._role_toggles[role].isChecked())
        roles[role] = entry
    providers = {
        p: {
            "on": bool(m._provider_toggles[p].isChecked()),
            "model": sw._combo_model(m._provider_model_combos[p]),
        }
        for p in sorted(provider_state.TOGGLABLE)
        if p in m._provider_toggles
    }
    return {
        "team_preset": str(
            getattr(m, "_selected_team_preset_id", None)
            or team_preset.current_preset_id(m._project)
        ),
        "roles": roles,
        "providers": providers,
        "boot_choice": str(m._boot_provider_choice.currentData() or "ask"),
    }


# ── apply (drive the model's widgets) ───────────────────────────────────
def _set_combo(combo, key: str) -> None:
    i = combo.findData(key)
    if i >= 0 and i != combo.currentIndex():
        combo.setCurrentIndex(i)


def apply(m, ch: dict[str, Any]) -> None:
    from .. import team_preset

    sw = _sw()
    _ensure(m)
    if "boot_choice" in ch:
        _set_combo(m._boot_provider_choice, str(ch["boot_choice"]))  # handler writes through

    # the preset click rebuilds the roster panel (fresh widgets) — do it FIRST so the
    # per-role edits below land on the widgets that Save & Apply will read.
    if "team_preset" in ch and str(ch["team_preset"]) in team_preset.QUICK_PRESET_IDS:
        m._on_team_preset_card_clicked(str(ch["team_preset"]))

    if "providers" in ch:
        for p, v in (ch["providers"] or {}).items():
            tg = m._provider_toggles.get(p)
            if tg is not None and "on" in v and tg.isChecked() != bool(v["on"]):
                tg.setChecked(bool(v["on"]))
            mc = m._provider_model_combos.get(p)
            if mc is not None and "model" in v and sw._combo_model(mc) != (v["model"] or ""):
                sw._select_model(mc, v["model"] or "")

    if "roles" in ch:
        for role, v in (ch["roles"] or {}).items():
            pc = m._role_provider_combos.get(role)
            if pc is None:  # role deleted / not rendered any more
                continue
            if v.get("provider"):
                _set_combo(pc, str(v["provider"]))  # handlers refill model + effort
            mc = m._role_model_combos[role]
            if "model" in v and sw._combo_model(mc) != (v["model"] or ""):
                sw._select_model(mc, v["model"] or "")
            ec = m._role_effort_combos[role]
            if "effort" in v and sw._combo_effort(ec) != (v["effort"] or "") and ec.isEnabled():
                _set_combo(ec, v["effort"] or "")
            tg = m._role_toggles.get(role)
            if tg is not None and v.get("en_set") and tg.isChecked() != bool(v.get("enabled")):
                tg.setChecked(bool(v["enabled"]))


# ── one-off actions ─────────────────────────────────────────────────────
def act(m, name: str, args: dict[str, Any]) -> None:
    _ensure(m)
    if name == "new_role":
        m._open_new_role_dialog()  # the original New Role form; roster refreshes itself
    elif name == "delete_role":
        role = str(args.get("role") or "")
        pc = m._role_provider_combos.get(role)
        if pc is not None and pc.parentWidget() is not None:
            m._on_delete_custom_role_clicked(role, pc.parentWidget())  # asks to confirm
