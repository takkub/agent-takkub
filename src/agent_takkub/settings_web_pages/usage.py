"""Usage page (VIEW_USAGE) — read-only token / quota report + the Scope sizing
(TypeSafe/Jev) panel. Display layer only: numbers come from the model's last
``usage_ledger.query_usage`` result (the model re-queries on its own range
change and on its own background import — never here), and every control writes
through the model's own widgets/handlers. Nothing is staged (no footer).

The TypeSafe API key never reaches the page: only "มี key / ยังไม่มี".
"""

from __future__ import annotations

from typing import Any

from ..token_meter import format_tokens


def _sw():
    from .. import settings_window

    return settings_window


def _ensure(m) -> None:
    m._ensure_view_built(_sw().VIEW_USAGE)


def schema(m) -> list[dict[str, Any]]:
    return [
        {
            "title": "ช่วงเวลา & การดึงข้อมูล",
            "hint": "token / quota ที่ provider รายงานจริง แยก provider → บัญชี → model · Refresh import ข้อมูลล่าสุดเบื้องหลัง",
            "fields": [
                {"id": "ctl", "type": "usage_ctl", "label": "ดึงข้อมูลโควตาอัตโนมัติ ช่วงเวลา Refresh"}
            ],
        },
        {
            "title": "รวมต่อ provider",
            "fields": [{"id": "totals", "type": "usage_totals", "label": "provider token"}],
        },
        {
            "title": "แนวโน้ม 14 วัน (รวมทุก provider ที่นับได้)",
            "fields": [{"id": "trend", "type": "usage_trend", "label": "แนวโน้ม"}],
        },
        {
            "title": "Provider → Account → Model",
            "fields": [
                {"id": "table", "type": "usage_table", "label": "Turns Input Cache Output Total"}
            ],
        },
        {
            "title": "% โควตาที่หักในช่วง",
            "fields": [{"id": "quota", "type": "usage_quota", "label": "Window Δ% Samples"}],
        },
        {
            "title": "Scope sizing — TypeSafe (Jev)",
            "hint": "ให้โมเดล Jev ช่วยตัดสินขนาดงาน (tiny/normal/deep) แทนตาราง keyword — ตารางเดิมเป็นตัวสำรองเสมอ พังก็ตกกลับอัตโนมัติ · เสียเงินต่อครั้งที่ถาม (วัดจริง ~0.1 สตางค์/ใบ) · โหมด Shadow = ตารางเดิมตัดสินตามปกติ แต่เก็บผลเทียบลง events.log เพื่อดูว่าโมเดลเก่งกว่าจริงไหมก่อนกดเปิด",
            "fields": [{"id": "decide", "type": "usage_decide", "label": "โหมด API key ทดสอบ"}],
        },
    ]


def _busy_refresh(m) -> bool:
    try:
        t = m._usage_import_thread
        return t is not None and t.isRunning()
    except RuntimeError:
        return False


def _busy_decide(m) -> bool:
    try:
        t = m._decide_test_thread
        return t is not None and t.isRunning()
    except RuntimeError:
        return False


def get_values(m) -> dict[str, Any]:
    _ensure(m)
    result = getattr(m, "_usage_last_result", None)
    if result is None:
        return {
            k: {"loading": True} for k in ("ctl", "totals", "trend", "table", "quota", "decide")
        }
    rows = result.get("rows") or []
    per: dict[str, int] = {}
    for r in rows:
        per[r["provider"]] = per.get(r["provider"], 0) + r["total"]
    from ..settings_usage import _short_reason

    quota = result.get("quota") or []
    q_rows = [q for q in quota if q.get("window") is not None]
    q_unc = [q for q in quota if q.get("window") is None]
    points = getattr(m, "_usage_last_sparkline_points", None) or []
    busy = _busy_refresh(m)
    return {
        "ctl": {
            "range": m._usage_range_combo.currentData() or "week",
            "ranges": [
                [m._usage_range_combo.itemData(i), m._usage_range_combo.itemText(i)]
                for i in range(m._usage_range_combo.count())
            ],
            "autofetch": bool(m._usage_autofetch_check.isChecked()),
            "status": m._usage_status_label.text(),
            "busy": busy,
            "rtk": m._usage_rtk_label.text(),
        },
        "totals": {
            "items": [{"provider": p, "total": format_tokens(t)} for p, t in sorted(per.items())]
        },
        "trend": {"points": [[str(d), int(v)] for d, v in points]},
        "table": {
            "rows": [
                [
                    r["provider"],
                    r["account"],
                    r["model"],
                    r["turns"],
                    r["input"],
                    r["cache_creation"],
                    r["cache_read"],
                    r["output"],
                    r["total"],
                ]
                for r in rows
            ],
            "unc": [
                f"{u['provider']}: นับไม่ได้ ({_short_reason(u['reason'])})"
                for u in (result.get("uncountable") or [])
            ],
            "diag": m._usage_diagnostics_raw or "",
        },
        "quota": {
            "rows": [
                [q["provider"], q["account"], q["window"], q.get("delta_pct"), q.get("samples", 0)]
                for q in q_rows
            ],
            "unc": [
                f"{q['provider']}: นับไม่ได้ ({_short_reason(q.get('reason') or '')})" for q in q_unc
            ],
        },
        "decide": {
            "mode": m._decide_mode_combo.currentData() or "off",
            "modes": [
                [m._decide_mode_combo.itemData(i), m._decide_mode_combo.itemText(i)]
                for i in range(m._decide_mode_combo.count())
            ],
            "key_set": bool(m._decide_key_edit.text().strip()),
            "status": m._decide_status_label.text(),
            "busy": _busy_decide(m) or not m._decide_test_btn.isEnabled(),
        },
    }


def apply(m, changes: dict) -> None:
    """Read-only page — nothing is staged."""
    return None


def act(m, name: str, args: dict) -> None:
    _ensure(m)
    if name == "poll":
        return
    if name == "range":
        idx = m._usage_range_combo.findData(str(args.get("value")))
        if idx >= 0:
            m._usage_range_combo.setCurrentIndex(idx)  # model re-renders from the ledger
        return
    if name == "autofetch":
        m._usage_autofetch_check.setChecked(bool(args.get("value")))  # persists via toggled
        return
    if name == "refresh":
        m._on_usage_refresh_clicked()  # background import, same guards as Qt
        return
    if name == "decide_mode":
        idx = m._decide_mode_combo.findData(str(args.get("value")))
        if idx >= 0:
            m._decide_mode_combo.setCurrentIndex(idx)
        return
    if name == "decide_key_save":
        m._decide_key_edit.setText(str(args.get("key") or ""))
        m._on_decide_key_save_clicked()
        return
    if name == "decide_key_clear":
        m._decide_key_edit.setText("")
        m._on_decide_key_save_clicked()
        return
    if name == "decide_test":
        m._on_decide_test_clicked()  # one tiny network call, background thread
        return
