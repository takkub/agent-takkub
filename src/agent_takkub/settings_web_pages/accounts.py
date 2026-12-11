"""Accounts page (VIEW_USERS) — provider rows + account cards, and the advanced
per-profile Claude API tab. Display layer only: data comes from the Qt model
(``_accounts_rows_cache`` = the adapter rows its own background worker fills,
``_up_*`` widgets for the API tab); every write goes through the model's own
methods / the same ``accounts_adapter`` calls its handlers use.

No stored secret ever reaches the page: API key / auth token / secret-looking
env values are reported only as "set" and an untouched field keeps the stored
value (the model's widgets already hold it).

"Opens original Qt dialog": ``login`` -> ``model._on_accounts_login_clicked``
(the ``_LoginPaneDialog`` terminal window, reused untouched).
"""

from __future__ import annotations

import re
from typing import Any

_SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASS|AUTH|CRED|BEARER", re.I)
_TAB_HINT = "บัญชี Accounts การเชื่อมต่อ API ขั้นสูง login เข้าสู่ระบบ แชร์ session"


def _sw():
    from .. import settings_window

    return settings_window


def _ensure(m) -> None:
    """Build the (lazy) Accounts view in the hidden model once."""
    m._ensure_view_built(_sw().VIEW_USERS)


def schema(m) -> list[dict[str, Any]]:
    return [
        {
            "title": "Accounts",
            "hint": "",
            "fields": [
                {
                    "id": "accounts",
                    "type": "accounts_root",
                    "label": _TAB_HINT,
                }
            ],
        }
    ]


def _account_dict(m, a, adapter) -> dict[str, Any]:
    from ..settings_accounts import _login_dot_and_text

    _color, text = _login_dot_and_text(a.login)
    state = {adapter.LOGGED_IN: "ok", adapter.LOGGED_OUT: "off"}.get(a.login.state, "wa")
    launch = adapter.login_launch(a.provider, a.config_dir)
    profile = a.origin == "profile"
    return {
        "name": a.name,
        "origin": a.origin,
        "provider": a.provider,
        "is_default": bool(a.is_default),
        "plan": a.login.plan or "",
        "plan_note": a.login.plan_note or "",
        "state": state,
        "status": text,
        "usage": m._accounts_usage_text(a),
        "dir": a.config_dir or "",
        "can_login": launch is not None and profile,
        "can_remove": (not a.is_default) and profile,
        "can_share": (not a.is_default) and profile and a.provider == "claude",
    }


def _accounts_value(m) -> dict[str, Any]:
    from .. import accounts_adapter as adapter

    rows = getattr(m, "_accounts_rows_cache", None)
    busy = bool(getattr(m, "_accounts_refresh_busy", False))
    login_open = False
    for dlg in list(getattr(m, "_accounts_login_dialogs", ())):
        try:
            login_open = login_open or dlg.isVisible()
        except RuntimeError:
            pass  # the login window was already destroyed
    if rows is None:
        return {"loading": True, "providers": [], "busy": True, "watch": True}
    providers = []
    for r in rows:
        try:
            home_pattern = str(adapter.default_account_home(r.provider, "{name}"))
        except ValueError:
            home_pattern = ""
        providers.append(
            {
                "provider": r.provider,
                "home_pattern": home_pattern,
                "name": r.display_name,
                "gap": bool(r.gap_reason),
                "can_add": bool(r.can_add),
                "note": (
                    "ยังแยกบัญชีไม่ได้ — ใช้บัญชีของเครื่องทั้งเครื่อง"
                    if r.gap_reason
                    else ("" if r.can_add else "ใช้บัญชี default ได้บัญชีเดียว (ยังเพิ่มบัญชีที่สองไม่ได้)")
                ),
                "note_tip": r.gap_reason or r.add_hint or "",
                "accounts": [_account_dict(m, a, adapter) for a in r.accounts],
            }
        )
    return {"loading": False, "providers": providers, "busy": busy, "watch": busy or login_open}


def _api_value(m) -> dict[str, Any]:
    env = []
    for name_ed, value_ed, _row in m._up_env_rows:
        name = name_ed.text().strip()
        raw = value_ed.text()
        if not name and not raw:
            continue
        secret = bool(_SECRET_NAME.search(name))
        env.append(
            {
                "name": name,
                "secret": secret,
                "set": bool(raw),
                # a secret-looking value never leaves Python
                "value": "" if secret else raw,
            }
        )
    return {
        "profiles": [p["name"] for p in m._up_profiles],
        "profile": m._up_auth_combo.currentText(),
        "base_url": m._up_base_url.text(),
        "api_key_set": bool(m._up_api_key.text()),
        "auth_token_set": bool(m._up_auth_token.text()),
        "env": env,
    }


def get_values(m) -> dict[str, Any]:
    _ensure(m)
    return {
        "accounts": {
            "accounts": _accounts_value(m),
            "api": _api_value(m),
            "status": m._up_status.text(),
        }
    }


def apply(m, changes: dict) -> None:
    """Nothing is staged on this page — it writes through ``act``."""
    return None


# ── actions ─────────────────────────────────────────────────────────────


def _find(m, args: dict):
    prov, name, origin = args.get("provider"), args.get("name"), args.get("origin")
    for row in getattr(m, "_accounts_rows_cache", None) or []:
        if row.provider != prov:
            continue
        for a in row.accounts:
            if a.name == name and (origin is None or a.origin == origin):
                return a
    return None


def act(m, name: str, args: dict) -> None:
    from .. import accounts_adapter

    _ensure(m)
    if name in ("poll", "refresh"):
        if name == "refresh":
            m._accounts_refresh()
        return
    if name == "add":
        prov = str(args.get("provider") or "")
        acc_name = str(args.get("name") or "").strip()
        if not acc_name:
            m._users_status("ใส่ชื่อบัญชีก่อน")
            return
        try:
            home, linked = accounts_adapter.add_account(
                prov,
                acc_name,
                str(args.get("dir") or "").strip(),
                share_sessions=bool(args.get("share", True)),
            )
        except (ValueError, OSError) as exc:
            m._users_status(f"เพิ่มบัญชีไม่สำเร็จ: {exc}")
            return
        note = f"บัญชี '{acc_name}' สร้างแล้ว ({home})"
        if linked:
            note += f" — แชร์ {', '.join(linked)} กับ default"
        m._users_status(note + " · กด “เข้าสู่ระบบ” บนการ์ดเพื่อ login")
        m._accounts_reload_shared_state()
        return
    if name == "remove":
        acc = _find(m, args)
        if acc is None:
            m._users_status("ไม่พบบัญชีนี้แล้ว — รีเฟรชแล้วลองใหม่")
            return
        try:
            accounts_adapter.remove_account(acc)
        except (ValueError, OSError) as exc:
            m._users_status(f"ลบไม่ได้: {exc}")
            return
        m._users_status(f"ลบบัญชี '{acc.name}' แล้ว")
        m._accounts_reload_shared_state()
        return
    if name == "share":
        acc = _find(m, args)
        if acc is None or acc.provider != "claude" or acc.origin != "profile" or acc.is_default:
            m._users_status("แชร์ session ได้เฉพาะบัญชี Claude ที่เพิ่มเอง")
            return
        from .. import user_profile

        results = user_profile.convert_profile_to_shared(acc.config_dir)
        m._users_status(
            f"แชร์ session '{acc.name}' แล้ว — " + " · ".join(f"{k}: {v}" for k, v in results.items())
        )
        m._accounts_refresh()
        return
    if name == "login":
        acc = _find(m, args)
        if acc is None:
            m._users_status("ไม่พบบัญชีนี้แล้ว — รีเฟรชแล้วลองใหม่")
            return
        if accounts_adapter.login_launch(acc.provider, acc.config_dir) is None:
            m._users_status(f"ยังเปิดหน้าต่าง login ของ {acc.provider} จากตรงนี้ไม่ได้")
            return
        # opens the ORIGINAL Qt login window (settings_accounts._LoginPaneDialog)
        m._on_accounts_login_clicked(acc)
        return
    if name == "api_select":
        _select_profile(m, str(args.get("profile") or ""))
        return
    if name == "api_save":
        _api_save(m, args)
        return


def _select_profile(m, profile: str) -> None:
    combo = m._up_auth_combo
    idx = combo.findText(profile)
    if idx < 0:
        return
    if combo.currentIndex() != idx:
        combo.setCurrentIndex(idx)  # its own signal reloads the form
    else:
        m._load_users_auth_profile(profile)


def _api_save(m, a: dict) -> None:
    """Drive the model's API-tab widgets, then its own Save handler. A field the
    user did not touch arrives as None and keeps the stored value (secrets never
    round-trip through the page)."""
    profile = str(a.get("profile") or "")
    if m._up_auth_combo.findText(profile) < 0:
        m._users_status("ไม่พบโปรไฟล์นี้แล้ว")
        return
    _select_profile(m, profile)
    m._load_users_auth_profile(profile)  # start from the stored state
    stored = {n.text().strip(): v.text() for n, v, _r in m._up_env_rows if n.text().strip()}
    m._up_base_url.setText(str(a.get("base_url") or ""))
    if a.get("api_key") is not None:
        m._up_api_key.setText(str(a["api_key"]))
    if a.get("auth_token") is not None:
        m._up_auth_token.setText(str(a["auth_token"]))
    m._clear_users_env_rows()
    for item in a.get("env") or []:
        nm = str(item.get("name") or "").strip()
        if not nm:
            continue
        val = item.get("value")
        m._add_users_env_row(nm, stored.get(nm, "") if val is None else str(val))
    if not m._up_env_rows:
        m._add_users_env_row()
    m._on_users_save_auth_clicked()
