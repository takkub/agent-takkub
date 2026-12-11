"""Desktop toast: who it is from (app identity) and what it says.

The text builders are pure (no Qt). Windows names a toast after the process's
AppUserModelID — without one it shows the interpreter ("Python" + its icon) —
so `set_windows_identity` gives this cockpit its own id, registered per user
under ``HKCU\\Software\\Classes\\AppUserModelId``. Prod and dev use different ids.

macOS gap: a notification from an unbundled Python process carries the
interpreter's bundle identity; only the in-process app name can be changed here.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

# Windows truncates NOTIFYICONDATA.szInfoTitle / szInfo past these.
_TITLE_MAX = 63
_BODY_MAX = 255
_SUMMARY_MAX = 140

_AUMID_KEY = r"Software\Classes\AppUserModelId"


def app_identity(dev: bool) -> tuple[str, str]:
    """(AppUserModelID, display name) for this instance."""
    if dev:
        return "Takkub.AgentTakkub.Dev", "agent-takkub [dev]"
    return "Takkub.AgentTakkub", "agent-takkub"


def set_windows_identity(dev: bool, icon: Path) -> None:
    """Claim this instance's AppUserModelID. Call before any window exists.

    Writes only this id's own registry key, and only when a value differs.
    """
    if sys.platform != "win32":
        return
    import ctypes
    import winreg

    aumid, name = app_identity(dev)
    values = {"DisplayName": name}
    if icon.exists():
        values["IconUri"] = str(icon)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{_AUMID_KEY}\{aumid}") as key:
        for value_name, wanted in values.items():
            try:
                current = winreg.QueryValueEx(key, value_name)[0]
            except FileNotFoundError:
                current = None
            if current != wanted:
                winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, wanted)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(aumid)


@dataclass(frozen=True)
class Toast:
    title: str
    body: str
    warning: bool = False


def _clip(text: str, limit: int) -> str:
    """Cut at a word boundary (Thai has few: then cut at the limit)."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:·—-") + "…"


# "[task ab12]", "[backend done]" and the like in front of a report.
_TAG_RE = re.compile(r"^(?:\s*\[[^\]\n]*\])+\s*")
_STATUS_RE = re.compile(
    r"^STATUS\s*:\s*(?P<word>[A-Za-z]+)\s*(?:\([^)]*\))?\s*[.:;,—–-]*\s*", re.IGNORECASE
)
_SENTENCE_RE = re.compile(r"\n+|(?<=[.!?])\s+|\s+·\s+|;\s+")
# Report fields that list paths rather than say what happened.
_FILE_LIST_RE = re.compile(r"^(?:CHANGED|REMOVED)\s*:", re.IGNORECASE)


def summarize(note: str, limit: int = _SUMMARY_MAX) -> str:
    """The first sentence of a done note that says what came out of it."""
    text = _TAG_RE.sub("", (note or "").strip())
    prefix = ""
    status = _STATUS_RE.match(text)
    if status:
        text = text[status.end() :]
        if status["word"].upper() == "PARTIAL":
            prefix = "ยังไม่ครบ: "
    parts = [p.strip() for p in _SENTENCE_RE.split(text) if p.strip()]
    told = [p for p in parts if not _FILE_LIST_RE.match(p)]
    first = (told or parts or ["ไม่มีรายละเอียดในรายงาน"])[0]
    return _clip(prefix + first.rstrip("."), limit)


def role_label(role: str) -> str:
    from .roles import by_name

    base, _, shard = (role or "").partition("#")
    found = by_name(base)
    label = found.label if found else base.capitalize()
    return f"{label} #{shard}" if shard else label


def _toast(
    project: str, role: str, event: str, body: str, *, warning: bool, runtime: str = ""
) -> Toast:
    tail = f" · {role_label(role)} {event}"
    title = _clip(project, max(8, _TITLE_MAX - len(tail))) + tail
    suffix = f"\n{runtime}" if runtime else ""
    return Toast(
        _clip(title, _TITLE_MAX), _clip(body, _BODY_MAX - len(suffix)) + suffix, warning=warning
    )


def done_toast(
    project: str,
    role: str,
    note: str,
    *,
    failed: bool = False,
    cancelled: bool = False,
    runtime: str = "",
) -> Toast:
    event = "ทำไม่สำเร็จ" if failed else "ถูกยกเลิก" if cancelled else "ทำงานเสร็จ"
    return _toast(project, role, event, summarize(note), warning=failed, runtime=runtime)


def lead_unavailable_toast(project: str, reason: str, *, runtime: str = "") -> Toast:
    body = f"Lead ใช้งานไม่ได้: {reason}"
    return _toast(project, "lead", "ไม่ตอบสนอง", body, warning=True, runtime=runtime)


def budget_toast(
    project: str, role: str, reason: str, elapsed_s: int, *, runtime: str = ""
) -> Toast:
    body = f"ถึงเพดาน {reason} หลังทำมา {elapsed_s // 60} นาที — ต้องตรวจและอนุมัติก่อนทำต่อ"
    return _toast(project, role, "หยุดงานถึงเพดาน", body, warning=True, runtime=runtime)


def idle_toast(
    project: str, role: str, notice_round: int, escalated: bool, *, runtime: str = ""
) -> Toast:
    followup = "ส่งข้อความเตือนเข้า pane ครั้งสุดท้ายแล้ว" if escalated else "ยังไม่ได้ส่งอะไรเข้า pane"
    body = f"หยุดนิ่งแต่ยังไม่รายงานผล (รอบที่ {notice_round}) — {followup}"
    return _toast(project, role, "รอรายงาน", body, warning=True, runtime=runtime)
