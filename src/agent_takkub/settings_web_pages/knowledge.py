"""Knowledge page — Context Strategy, Skill Learning, Knowledge sources (Brain)
and the Design Tools tab (integration status, credential, test, role permissions).

Not ``STAGED``: every control writes through the model's own handler, exactly as
in the Qt window (``_on_kd_ctx_strategy_clicked``, ``_on_kd_skill_learning_clicked``,
``_on_kd_design_save_credential_clicked``, ``_RolePermissionsDialog._on_toggled``).
``apply`` drives those handlers for the staged segmented values; the buttons are
``act`` handlers. Status probes run on the model's own ``_CallableThread`` and the
page re-reads the model's labels (``refresh`` act while a probe is running).
Secrets: the token is only ever sent in through the ``save_cred`` act and is
cleared from the model widget right after; no stored secret is read.
"""

from __future__ import annotations

import os
import re
from typing import Any

_BG = re.compile(r"background:\s*([^;]+);")


def _sw():
    from .. import settings_window as sw

    return sw


def _kd():
    from .. import settings_knowledge_design as kd

    return kd


def _ensure(m) -> None:
    m._ensure_view_built(_sw().VIEW_KNOWLEDGE)


def _dot_ok(dot) -> bool | None:
    from .. import cockpit_theme

    mt = _BG.search(dot.styleSheet() or "")
    col = mt.group(1).strip().lower() if mt else ""
    if col == cockpit_theme.STATE_OK.lower():
        return True
    if col == cockpit_theme.STATE_WARN.lower():
        return False
    return None


def _rows(rows: dict) -> list[dict[str, Any]]:
    out = []
    for name, (dot, detail) in rows.items():
        out.append({"name": name, "ok": _dot_ok(dot), "text": detail.text()})
    return out


def _checked(buttons: dict) -> str:
    for v, b in buttons.items():
        if b.isChecked():
            return v
    return ""


def _permissions() -> dict[str, Any]:
    from .. import pane_tools_policy as pt
    from .. import roles as roles_mod

    kd, sw = _kd(), _sw()
    out_roles = []
    granted: dict[str, list[str]] = {}
    for role in sw._matrix_roles():
        r = roles_mod.by_name(role)
        out_roles.append({"id": role, "label": r.label if r else role})
        g = pt.effective_mcps(role, frozenset()) or frozenset()
        granted[role] = sorted(i for i, _l in kd._DESIGN_MCPS if i in g)
    return {
        "tools": [[i, lab] for i, lab in kd._DESIGN_MCPS],
        "roles": out_roles,
        "granted": granted,
    }


def schema(m) -> list[dict[str, Any]]:
    try:
        _ensure(m)
        kd = _kd()
        ctx_env = os.environ.get("TAKKUB_CONTEXT_STRATEGY")
        ctx_locked = not all(b.isEnabled() for b in m._kd_ctx_strategy_buttons.values())
        sl_mode_locked = not all(b.isEnabled() for b in m._kd_sl_buttons["mode"].values())
        field: dict[str, Any] = {
            "id": "knowledge_ui",
            "type": "knowledge_ui",
            "label": "Knowledge",
            "ctx_options": [[v, lab, desc] for v, lab, desc in kd._CONTEXT_STRATEGY_CHOICES],
            "ctx_locked": ctx_locked,
            "ctx_env": ctx_env if ctx_locked else "",
            "sl_mode_options": [[v, b.text()] for v, b in m._kd_sl_buttons["mode"].items()],
            "sl_mode_locked": sl_mode_locked,
            "sl_provider_options": [[v, b.text()] for v, b in m._kd_sl_buttons["provider"].items()],
            "sl_status": m._kd_sl_status.text(),
            "brain": _rows(m._kd_knowledge_rows),
            "brain_busy": kd._is_running(m._kd_knowledge_thread),
            "design": _rows(m._kd_design_rows),
            "design_busy": kd._is_running(m._kd_design_thread),
            "test_busy": not m._kd_design_test_btn.isEnabled(),
            "cred_tools": [
                [m._kd_design_target_combo.itemData(i), m._kd_design_target_combo.itemText(i)]
                for i in range(m._kd_design_target_combo.count())
            ],
            "cred_status": m._kd_design_cred_status.text(),
            "test_result": m._kd_design_result.toPlainText(),
            "perms": _permissions(),
        }
    except Exception as exc:
        return [
            {
                "title": "Knowledge",
                "fields": [
                    {
                        "id": "knowledge_error",
                        "type": "readonly",
                        "label": "อ่านหน้านี้ไม่สำเร็จ",
                        "value": str(exc)[:300],
                    }
                ],
            }
        ]
    return [
        {
            "title": "Knowledge · Context Strategy · Skill Learning · Design Tools",
            "hint": "วิธีเลือก context · การเรียนรู้ skill จากงานจริง · สถานะ Brain · "
            "เครื่องมือ design (Storybook / 21st.dev / Penpot) — ค่าที่ไม่ใช่ปุ่มกด "
            "บันทึกด้วย “บันทึกและใช้” ส่วนปุ่มต่างๆ เขียนทันที",
            "fields": [field],
        }
    ]


def get_values(m) -> dict[str, Any]:
    _ensure(m)
    return {
        "ctx_strategy": _checked(m._kd_ctx_strategy_buttons),
        "sl_mode": _checked(m._kd_sl_buttons["mode"]),
        "sl_provider": _checked(m._kd_sl_buttons["provider"]),
    }


def apply(m, ch: dict[str, Any]) -> None:
    _ensure(m)
    if "ctx_strategy" in ch:
        v = str(ch["ctx_strategy"])
        b = m._kd_ctx_strategy_buttons.get(v)
        if b is not None and b.isEnabled():
            m._on_kd_ctx_strategy_clicked(v)
    if "sl_mode" in ch:
        v = str(ch["sl_mode"])
        b = m._kd_sl_buttons["mode"].get(v)
        if b is not None and b.isEnabled():
            m._on_kd_skill_learning_clicked("mode", v)
    if "sl_provider" in ch:
        v = str(ch["sl_provider"])
        b = m._kd_sl_buttons["provider"].get(v)
        if b is not None and b.isEnabled():
            m._on_kd_skill_learning_clicked("provider", v)


def act(m, name: str, args: dict[str, Any]) -> None:
    _ensure(m)
    if name == "refresh":
        return  # the page re-reads the model's labels after every act
    if name == "brain_refresh":
        m._on_kd_knowledge_refresh_clicked()
    elif name == "design_refresh":
        m._on_kd_design_refresh_clicked()
    elif name == "design_test":
        m._on_kd_design_test_clicked()
    elif name == "save_cred":
        i = m._kd_design_target_combo.findData(str(args.get("tool", "")))
        if i >= 0:
            m._kd_design_target_combo.setCurrentIndex(i)
        m._kd_design_token_edit.setText(str(args.get("token", "")))
        m._kd_design_base_url_edit.setText(str(args.get("base_url", "")))
        try:
            m._on_kd_design_save_credential_clicked()
        finally:
            m._kd_design_token_edit.clear()  # never leave the secret in a widget
            m._kd_design_base_url_edit.clear()
    elif name == "perm":
        # same write-through the Qt "Permissions" dialog does: drive its checkbox,
        # its own _on_toggled handler writes pane_tools_policy immediately
        kd = _kd()
        dlg = kd._RolePermissionsDialog(m, fonts=m._fonts)
        try:
            cb = dlg._checks.get((str(args.get("role")), str(args.get("tool"))))
            if cb is not None:
                cb.setChecked(bool(args.get("on")))
        finally:
            dlg.deleteLater()
