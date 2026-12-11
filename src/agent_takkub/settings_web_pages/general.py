"""General page — theme, machine mode, autostart, languages, pane discard,
quota policy, auto bug reports. Every write goes through the Qt SettingsWindow
widgets, so its own handlers (_on_theme_mode_changed, _on_autostart_toggled,
auto_resume setters, ...) are the only save path."""

from __future__ import annotations

from typing import Any

from .. import theme_settings

_THEME_LABELS = {"dark": "มืด", "light": "สว่าง", "system": "ตามระบบ"}
_EXCLUDE = ("codex", "gemini", "opencode", "claude", "cursor")


def _combo(combo, labels: dict[str, str] | None = None) -> list[list[str]]:
    out = []
    for i in range(combo.count()):
        key = str(combo.itemData(i))
        out.append([key, (labels or {}).get(key) or combo.itemText(i)])
    return out


def schema(m) -> list[dict[str, Any]]:
    theme_opts = [o for o in _combo(m._theme_mode_combo, _THEME_LABELS)]
    # mockup order: มืด · สว่าง · ตามระบบ
    theme_opts.sort(
        key=lambda o: ("dark", "light", "system").index(o[0]) if o[0] in _THEME_LABELS else 9
    )
    return [
        {
            "title": "ธีมสี",
            "hint": "เปลี่ยนทันทีหลังบันทึก",
            "fields": [
                {"id": "theme", "type": "segmented", "options": theme_opts},
                {
                    "id": "term_mode",
                    "type": "segmented",
                    "options": [["follow", "terminal ตามธีม"], ["dark", "terminal มืดเสมอ"]],
                },
            ],
        },
        {
            "title": "โหมดเครื่อง",
            "hint": "สมดุล เหมาะกับการใช้งานทั่วไป · เงียบ ลดแรงกดเครื่อง · เต็มที่ เพิ่มจำนวนงานพร้อมกัน",
            "fields": [
                {"id": "machine_mode", "type": "select", "options": _combo(m._machine_mode_combo)}
            ],
        },
        {
            "title": "เปิดพร้อมเครื่อง",
            "hint": "Windows: ปิดได้ที่ Task Manager → Startup apps · macOS: Login Items"
            if m._autostart_chk.isEnabled()
            else "ระบบปฏิบัติการนี้ยังไม่รองรับการเปิดอัตโนมัติ",
            "fields": [
                {
                    "id": "autostart",
                    "type": "toggle",
                    "label": "เปิด cockpit อัตโนมัติเมื่อเปิดเครื่อง",
                    "enabled": m._autostart_chk.isEnabled(),
                }
            ],
        },
        {
            "title": "ภาษา",
            "hint": "ภาษาของหน้าจอ cockpit ยังไม่มีให้เลือก (ยังไม่มีระบบแปลภาษา)",
            "fields": [
                {
                    "id": "ui_lang",
                    "type": "readonly",
                    "label": "ภาษาหน้าจอ",
                    "value": "ไทย / English (ผสม)",
                },
                {
                    "id": "team_lang",
                    "type": "select",
                    "label": "ภาษาที่ agent ใช้ตอบ",
                    "options": _combo(m._team_lang_combo),
                    "hint": "มีผลกับ pane ที่ spawn ใหม่หลังบันทึก — pane ที่เปิดค้างอยู่ไม่เปลี่ยน",
                },
            ],
        },
        {
            "title": "หน่วยความจำ",
            "fields": [
                {
                    "id": "pane_discard",
                    "type": "toggle",
                    "label": "คืน RAM ของ pane ที่ซ่อนอยู่ (discard renderer)",
                    "hint": "เปิดอยู่โดยปริยาย — pane ที่ซ่อนนานจะปล่อย renderer แล้ว reload ให้ตอนกลับมาดู · Lead และ pane ที่เพิ่งมี output ไม่ถูกปล่อย",
                }
            ],
        },
        {
            "title": "นโยบายเมื่อชนโควตา / Token Limit",
            "hint": "มีผลเมื่อชน limit ครั้งถัดไป",
            "fields": [
                {
                    "id": "quota_policy",
                    "type": "segmented",
                    "options": [
                        ["reroute", "สลับ provider ต่องานอัตโนมัติ"],
                        ["park", "หยุดรอจน token reset"],
                    ],
                },
                {"id": "park_fallback", "type": "toggle", "label": "เมื่อสลับไม่ได้ → หยุดรอ reset"},
                {
                    "id": "park_account",
                    "type": "toggle",
                    "label": "ตอนหยุดรอ: ยังสลับไปบัญชีอื่นของ provider เดิมได้ (ไม่ย้าย provider)",
                },
                {
                    "id": "exclude",
                    "type": "checks",
                    "label": "ไม่ให้สลับไปหา provider เหล่านี้",
                    "options": [[p, p] for p in _EXCLUDE],
                },
            ],
        },
        {
            "title": "รายงานบั๊กอัตโนมัติ",
            "hint": "ปิดแล้ว cockpit จะไม่ส่งอะไรออกจากเครื่อง · เมื่อเปิด ส่งเฉพาะชนิด event + จำนวนครั้ง + เวอร์ชัน + platform (ไม่ส่งเนื้อ task, path หรือ token)",
            "fields": [
                {"id": "auto_issue", "type": "toggle", "label": "ส่งรายงานบั๊กของ cockpit อัตโนมัติ"}
            ],
        },
    ]


def get_values(m) -> dict[str, Any]:
    return {
        "theme": str(m._theme_mode_combo.currentData()),
        "term_mode": theme_settings.load_terminal(),
        "machine_mode": str(m._machine_mode_combo.currentData()),
        "autostart": m._autostart_chk.isChecked(),
        "team_lang": str(m._team_lang_combo.currentData()),
        "pane_discard": m._pane_discard_chk.isChecked(),
        "quota_policy": "park" if m._quota_park_rb.isChecked() else "reroute",
        "park_fallback": m._park_fallback_chk.isChecked(),
        "park_account": m._park_account_chk.isChecked(),
        "exclude": sorted(p for p, c in m._exclude_provider_chks.items() if c.isChecked()),
        "auto_issue": m._auto_issue_chk.isChecked(),
    }


def _set_combo(combo, key: str) -> None:
    i = combo.findData(key)
    if i >= 0:
        combo.setCurrentIndex(i)


def apply(m, ch: dict[str, Any]) -> None:
    if "theme" in ch:
        _set_combo(m._theme_mode_combo, str(ch["theme"]))
    if "term_mode" in ch:
        m._set_terminal_mode(str(ch["term_mode"]))
    if "machine_mode" in ch:
        _set_combo(m._machine_mode_combo, str(ch["machine_mode"]))
    if "autostart" in ch:
        m._autostart_chk.setChecked(bool(ch["autostart"]))
    if "team_lang" in ch:
        _set_combo(m._team_lang_combo, str(ch["team_lang"]))
    if "pane_discard" in ch:
        m._pane_discard_chk.setChecked(bool(ch["pane_discard"]))
    if "quota_policy" in ch:
        (m._quota_park_rb if ch["quota_policy"] == "park" else m._quota_reroute_rb).setChecked(True)
    if "park_fallback" in ch:
        m._park_fallback_chk.setChecked(bool(ch["park_fallback"]))
    if "park_account" in ch:
        m._park_account_chk.setChecked(bool(ch["park_account"]))
    if "exclude" in ch:
        want = set(ch["exclude"])
        for p, c in m._exclude_provider_chks.items():
            c.setChecked(p in want)
    if "auto_issue" in ch:
        m._auto_issue_chk.setChecked(bool(ch["auto_issue"]))
