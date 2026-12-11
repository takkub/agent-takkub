"""Tools page — role x MCP server and role x plugin (marketplace) allow-matrices,
estimated plugin boot cost, and "Add MCP server".

Display layer only. The matrices are the Qt SettingsWindow's own toggles
(`_mcp_toggles`, `_plugin_toggles`); Save drives them and the model's
`_on_save_apply_clicked` writes the tools policy in its one transaction (STAGED).
Add MCP server uses the same two library calls the Qt dialog uses
(`pane_tools_dialog.parse_install_form` + `shared_dev_tools.add_mcp_server`) and
then the model's own `_reload_mcp_matrix`."""

from __future__ import annotations

import logging
import threading
from typing import Any

_log = logging.getLogger(__name__)

STAGED = True

_STATE: dict[str, Any] = {"msg": "", "ok": True}
_COSTS: dict[str, Any] = {"key": None, "costs": None, "running": False}
_LOCK = threading.Lock()


def _sw():
    from .. import settings_window as sw

    return sw


def _ensure(m) -> None:
    m._ensure_view_built(_sw().VIEW_MCP_MATRIX)


def _costs_for(items: list[str]) -> dict[str, int] | None:
    """Boot-token cost per marketplace. Read off the UI thread (same as the Qt
    window's _PluginCostsThread); None while it is still being computed."""
    key = tuple(items)
    with _LOCK:
        if _COSTS["key"] == key and _COSTS["costs"] is not None:
            return dict(_COSTS["costs"])
        if _COSTS["running"] and _COSTS["key"] == key:
            return None
        if not items:
            return {}
        _COSTS.update(key=key, costs=None, running=True)

    def _work() -> None:
        from .. import pane_tools_dialog

        try:
            costs = pane_tools_dialog.marketplace_token_costs(list(key))
        except Exception:
            costs = {}
        with _LOCK:
            if _COSTS["key"] == key:
                _COSTS.update(costs=costs, running=False)

    threading.Thread(target=_work, daemon=True, name="settings-plugin-costs").start()
    return None


def _role_meta(roles: tuple[str, ...]) -> list[dict[str, str]]:
    from .. import cockpit_theme
    from .. import roles as roles_mod

    out = []
    for role in roles:
        r = roles_mod.by_name(role)
        out.append(
            {
                "role": role,
                "label": r.label if r else role.capitalize(),
                "color": cockpit_theme.ROLE_COLORS.get(
                    role, r.color if r else cockpit_theme.ROLE_COLOR_FALLBACK
                ),
            }
        )
    return out


def _matrix(toggles: dict) -> dict[str, list[str]]:
    return {
        role: sorted(i for i, t in items.items() if t.isChecked())
        for role, items in toggles.items()
    }


def schema(m) -> list[dict[str, Any]]:
    _ensure(m)
    try:
        roles = _role_meta(tuple(m._mcp_toggles) or tuple(m._plugin_toggles))
        mcp_items = list(next(iter(m._mcp_toggles.values()), {}))
        plugin_items = list(next(iter(m._plugin_toggles.values()), {}))
        return [
            {
                "title": "สิทธิ์ MCP / Plugin ของแต่ละตำแหน่ง",
                "hint": "ตำแหน่งไหนใช้ MCP server / plugin ตัวไหนได้ · Security policy จะถูก validate ก่อน Apply",
                "fields": [
                    {
                        "id": "matrix",
                        "type": "t_matrix",
                        "label": "MCP / Plugins",
                        "roles": roles,
                        "mcp_items": mcp_items,
                        "plugin_items": plugin_items,
                        "mcp_empty": "ยังไม่มี MCP server — กด “+ Add MCP server” ด้านบนเพื่อเริ่ม",
                        "plugin_empty": "ไม่พบ marketplace plugin — ยังไม่มีอะไรใน installed_plugins.json",
                        "plugin_banner": "security-guidance และ remember ถูก denylist ปิดเสมอทุก pane (hook หนัก ทำ spawn ช้า) — policy นี้เปิดให้ไม่ได้",
                        "plugin_cost_hint": "plugin ที่เปิดถูกโหลดเข้าทุก pane ของตำแหน่งนี้ตอนเริ่ม — ตัวเลขใต้ชื่อคือ token cost โดยประมาณต่อการเปิด (#516)",
                        "add_labels": {"name": "ชื่อ", "command": "Command", "args": "Args"},
                        "args_placeholder": "-y some-mcp-package (เว้นวรรคคั่น)",
                    }
                ],
            }
        ]
    except Exception as exc:
        _log.exception("tools page schema failed")
        return [
            {
                "title": "สิทธิ์ MCP / Plugin ของแต่ละตำแหน่ง",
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
    from .. import token_estimate

    _ensure(m)
    items = list(next(iter(m._plugin_toggles.values()), {}))
    costs = _costs_for(items)
    return {
        "matrix": {"mcp": _matrix(m._mcp_toggles), "plugins": _matrix(m._plugin_toggles)},
        "costs": None
        if costs is None
        else {k: token_estimate.format_tokens(v) for k, v in costs.items()},
        "msg": dict(_STATE),
    }


def apply(m, ch: dict[str, Any]) -> None:
    _ensure(m)
    mx = ch.get("matrix")
    if not mx:
        return
    for kind, toggles in (("mcp", m._mcp_toggles), ("plugins", m._plugin_toggles)):
        want_by_role = mx.get(kind) or {}
        for role, items in toggles.items():
            if role not in want_by_role:
                continue
            want = set(want_by_role[role])
            for item, tg in items.items():
                if tg.isChecked() != (item in want):
                    tg.setChecked(item in want)


def act(m, name: str, args: dict[str, Any]) -> None:
    from .. import pane_tools_dialog, shared_dev_tools

    _ensure(m)
    if name == "add_mcp":
        _STATE.update(msg="", ok=True)
        parsed = pane_tools_dialog.parse_install_form(
            str(args.get("name") or ""), str(args.get("command") or ""), str(args.get("args") or "")
        )
        if parsed is None:
            _STATE.update(msg="กรอกชื่อและ command ให้ครบ", ok=False)
            return
        mcp_name, cfg = parsed
        try:
            if not shared_dev_tools.add_mcp_server(mcp_name, cfg):
                _STATE.update(msg=f"เพิ่ม '{mcp_name}' ไม่ได้", ok=False)
                return
        except Exception as exc:
            _STATE.update(msg=f"Add MCP server ไม่สำเร็จ: {exc}", ok=False)
            return
        m._reload_mcp_matrix()
        _STATE.update(msg=f"เพิ่ม '{mcp_name}' แล้ว", ok=True)
    elif name == "costs_poll":
        pass  # the page re-reads state; costs may have arrived
