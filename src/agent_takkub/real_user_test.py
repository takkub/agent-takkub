"""Real-user test rule: make every screen/flow test follow the shipped
`real-user-ux-qa` skill, whether or not anyone asked for it by name.

Two entry points, one block of task text:

* **Automatic** — `Orchestrator.assign` calls `with_block()` on every task.
  When the task is a test of a screen or user flow and the role can open a
  browser, the block is appended. Nobody has to know a command exists.
* **Explicit** — `takkub e2e "<what to test>"` builds a test task and sends it
  to the `qa` slot with the block already in place (`e2e_task()`).

The block only names the skill; the rules themselves live in
`capabilities/skills/real-user-ux-qa/SKILL.md`, which the cockpit seeds into
every project's skill list (`skill_store.GLOBAL_SHIPPED_SKILLS`), so every
provider reads the same text.

Opt out for one task with `[no-real-user-test]` in the task text.
"""

from __future__ import annotations

import re

from .shard_fanout import browser_is_the_work, is_browser_work

SKILL_NAME = "real-user-ux-qa"
MARKER = "━━ REAL-USER TEST"
OPT_OUT = "[no-real-user-test]"

BLOCK = (
    f"{MARKER} ━━\n"
    "This task tests a screen or user flow. Before you open the browser, load the skill "
    f"`{SKILL_NAME}` and follow it: walk the flow from the normal entry point as a user "
    "before reading its code, pick the personas, reproduce each finding twice, and report "
    "every finding with steps, expected vs observed, type, severity, confidence and "
    "evidence paths. List what you could not cover. "
    f"Put `[skill: {SKILL_NAME}]` in the done note."
)

# Roles whose job is checking someone else's work.
_CHECKER_ROLES = frozenset({"qa", "critic", "tester"})
# Roles that can open a browser but mostly build; they get the block only when
# testing IS the task, not for the closing self-verify of an implementation.
_BUILDER_ROLES = frozenset({"frontend", "mobile", "designer", "lead"})

_VERB = (
    r"(?:test|tests|testing|verify|check|review|smoke|walk\s*through|try\s+out|"
    r"เทส|ทดสอบ|ตรวจ|เช็ค|เช็ก|รีวิว|ลองใช้|ลองเล่น)"
)
_SCREEN = (
    r"(?:page|pages|screen|screens|ui|ux|form|button|menu|flow|journey|login|sign[\s-]?up|"
    r"checkout|dashboard|website|web\s*app|"
    r"หน้า|จอ|ปุ่ม|ฟอร์ม|เมนู|เว็บ|แอป|ล็อกอิน|สมัคร)"
)
# "test … the login page" / "เทสหน้า login" — a verb and a screen word close together.
_TEST_A_SCREEN_RE = re.compile(
    rf"(?<![A-Za-z]){_VERB}(?![A-Za-z])[^\n]{{0,40}}?(?<![A-Za-z]){_SCREEN}(?![A-Za-z])"
    rf"|(?<![A-Za-z]){_SCREEN}(?![A-Za-z])[^\n]{{0,40}}?(?<![A-Za-z]){_VERB}(?![A-Za-z])",
    re.IGNORECASE,
)
# Wording that asks for the user's point of view outright.
_AS_A_USER_RE = re.compile(
    r"usability|user\s+journey|real[\s-]?user|as\s+a\s+(?:real\s+)?user|"
    r"แบบผู้ใช้|เหมือนผู้ใช้|ผู้ใช้จริง|ใช้งานจริง|ประสบการณ์ผู้ใช้|ใช้ง่าย|ใช้ยาก",
    re.IGNORECASE,
)


def applies(base_role: str, task: str) -> bool:
    """True when *task* is a test of a screen or user flow for *base_role*."""
    task = task or ""
    role = (base_role or "").split("#", 1)[0].strip().lower()
    if not task.strip() or MARKER in task or OPT_OUT in task.lower():
        return False
    if _AS_A_USER_RE.search(task):
        return role in _CHECKER_ROLES or role in _BUILDER_ROLES
    if role in _CHECKER_ROLES:
        return is_browser_work(task) or bool(_TEST_A_SCREEN_RE.search(task))
    if role in _BUILDER_ROLES:
        return browser_is_the_work(task)
    return False


def with_block(base_role: str, task: str) -> str:
    """*task* with the rule appended when it applies; unchanged otherwise."""
    if not applies(base_role, task):
        return task
    return f"{task}\n\n{BLOCK}"


def e2e_task(what: str, *, url: str | None = None, personas: list[str] | None = None) -> str:
    """Task text for `takkub e2e`: always carries the block."""
    lines = [f"Real-user test: {what.strip()}"]
    if url:
        lines.append(f"Target: {url.strip()}")
    if personas:
        lines.append("Personas: " + ", ".join(p.strip() for p in personas if p.strip()))
    lines.append(
        "Finish with a 1–5 verdict and the findings list. Do not fix anything; report only."
    )
    body = "\n".join(lines)
    return body if MARKER in body else f"{body}\n\n{BLOCK}"
