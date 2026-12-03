"""routing_planner — CLAUDE.md auto-routing rules as testable Python.

Encodes every section of the "Auto-routing (propose-then-fire)" spec so
Lead's classification logic can be unit-tested independently of prompt
context. If the prompt description and this module ever diverge, the
module is authoritative (it has tests; the prompt does not).

Public API
----------
classify(user_message, context=None) -> RoutingAction
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

# ─────────────────────────────────────────────────────────────────────
# Public types
# ─────────────────────────────────────────────────────────────────────


class ActionKind(Enum):
    PROPOSE = "propose"  # show plan table, wait for user confirm
    FIRE_ASSIGN = "fire_assign"  # execute takkub assign immediately
    FIRE_ONESHOT = "fire_oneshot"  # execute takkub codex/gemini (no pane spawn)
    ASK_CLARIFY = "ask_clarify"  # ambiguous — need more info before acting
    INFORMATIONAL = "info"  # pure question/explanation, just respond
    EXPLAIN_SYSTEM = "explain_system"  # "review/explain the system" → produce HTML explainer
    GENERATE_GUIDE_HTML = (
        "generate_guide_html"  # user-facing guide/setup/how-to/checklist → md source + HTML
    )


@dataclass
class RoutingAction:
    kind: ActionKind
    role: str | None = None  # primary role (single-role proposal)
    roles: list[str] | None = None  # multi-role parallel proposal
    task_hint: str | None = None  # key fragment from user message
    cross_check: list[str] | None = None  # extra roles to auto-fire (codex/gemini)
    reason: str = ""  # human-readable explanation
    mixed: bool = False  # has both informational + actionable intent
    # #513: sub-mode when role == "reviewer" — "code" | "e2e" | "ui" (None for
    # every other role). See REVIEWER_MODE_ALIASES / resolve_role_alias below.
    mode: str | None = None
    # Tier 2c: ordered execution when the message signals a data dependency
    # between the multi-role split (e.g. "form ตาม schema ที่ backend ส่ง").
    # None = independent, parallel dispatch is fine. Non-None = dispatch in
    # THIS order, waiting for each done (Multi-mode must not fan these out).
    sequence: list[str] | None = None
    suggested_mode: str = "pane"  # advisory only; Lead chooses at dispatch time
    mode_reason: str = ""
    provider: str | None = None
    scope: str | None = None
    scope_reason: str = ""


# ─────────────────────────────────────────────────────────────────────
# Pattern tables  (compiled once at import time)
# ─────────────────────────────────────────────────────────────────────

_ACTIONABLE_EN = re.compile(
    r"\b(add|build|implement|fix|refactor|migrate|setup|set.up|deploy|rollout|"
    r"test|create|make|write|update|change|delete|remove|rename|extract|"
    r"scaffold|install|configure|integrate|connect|seed|review|audit|run|"
    r"debug|analyze|verify|optimi[sz]e|investigate|upgrade|enable|patch|"
    r"port|moderni[sz]e|convert|replace|"
    r"init(?:ialise|ialize)?|ลอง)\b",  # 'ลอง' (try/attempt) = Thai actionable
    re.IGNORECASE,
)
_IMPLEMENTATION_EN = re.compile(
    r"\b(add|build|implement|create|make|write|scaffold|setup|set.up)\b",
    re.IGNORECASE,
)
_IMPLEMENTATION_TH = re.compile(r"(ทำ|สร้าง|เพิ่ม|เขียน|จัด)")
_ACTIONABLE_TH = re.compile(
    # ทำ(?!งาน|ไม) — "ทำงาน" means "work/function" (informational);
    # "ทำไม" means "why" (informational). Plain "ทำ" = do/make = actionable.
    # "รีวิว" (review) + "ออกแบบ" (design) added so design-critic triggers
    # like "รีวิว UI หน้า X" or "ออกแบบ flow X" classify as actionable.
    r"(ทำ(?!งาน|ไม)|สร้าง|แก้|เพิ่ม|ลบ|ปรับ|เขียน|อัพ|แก้ไข|ติดตั้ง|ตั้งค่า|"
    r"เชื่อม|รัน|ลอง|จัด|ฝาก|รบกวน|เช็ค|รีวิว|ออกแบบ)"
)

_INFORMATIONAL_EN = re.compile(
    # "do/does/is/are" are too broad — "do a code review" is actionable.
    # Keep only clearly non-actionable question words.
    r"\b(explain|why|show|read|list|what|how|describe|tell|where|when)\b",
    re.IGNORECASE,
)
_INFORMATIONAL_TH = re.compile(
    r"(ดู|อธิบาย|ทำไม|สรุป|บอก|อ่าน|คือ|หมายถึง|ยังไง|อย่างไร|ทำงานยังไง|ทำงานอย่างไร)"
)

# ─────────────────────────────────────────────────────────────────────
# UI / API keyword cores  — single source of truth for both the routing
# table (single-role rules) and the multi-role _HAS_UI/_HAS_API detectors.
#
# Pre-refactor these patterns were duplicated inline; adding a keyword to
# the routing entry but forgetting to mirror it in _HAS_UI/_HAS_API caused
# silent drift (e.g. `migration`/`ORM` lived in the backend route but not
# in _HAS_API, so "add migration to login form" missed multi-role).  Now
# the base tuples drive both — the _MULTIROLE_EXTRA tuples add signals
# that are too weak to route a single role on their own but help when
# paired with the other side (UI + API simultaneous-work intent).
# ─────────────────────────────────────────────────────────────────────

_UI_EN_BASE: tuple[str, ...] = (
    "UI",
    "page",
    "form",
    "component",
    "button",
    "style",
    "CSS",
    "layout",
    "modal",
    "dialog",
    "sidebar",
    "navbar",
    "widget",
    "React",
    "Vue",
    r"Next\.js",
    "Tailwind",
    "HTML",
)
_UI_EN_MULTIROLE_EXTRA: tuple[str, ...] = ("frontend", r"login\.page", r"signup\.page")
_UI_TH_FRAGMENT = r"หน้าจอ|(?<!ก่อน)(?<!ข้าง)(?<!ด้าน)(?<!เบื้อง)หน้า(?=\s*[/a-zA-Z])|ปุ่ม"

_API_EN_BASE: tuple[str, ...] = (
    "endpoint",
    "API",
    "route",
    "handler",
    "schema",
    "database",
    "db",
    "migration",
    "model",
    "ORM",
    "query",
    "controller",
    "service",
    "REST",
    "GraphQL",
)
_API_EN_MULTIROLE_EXTRA: tuple[str, ...] = ("backend", "server")
_API_EN_AMBIGUOUS: frozenset[str] = frozenset({"model", "query", "service"})
_API_EN_MULTIROLE_BASE: tuple[str, ...] = tuple(
    token for token in _API_EN_BASE if token.lower() not in _API_EN_AMBIGUOUS
)
_API_TH_FRAGMENT = r"ฐานข้อมูล|หลังบ้าน"


def _build_ui_regex(extra: tuple[str, ...] = ()) -> re.Pattern:
    en_alt = "|".join(_UI_EN_BASE + extra)
    return re.compile(rf"(?:\b({en_alt})\b|{_UI_TH_FRAGMENT})", re.IGNORECASE)


def _build_api_regex(
    extra: tuple[str, ...] = (), *, base: tuple[str, ...] = _API_EN_BASE
) -> re.Pattern:
    en_alt = "|".join(base + extra)
    return re.compile(rf"(?:\b({en_alt})\b|{_API_TH_FRAGMENT})", re.IGNORECASE)


# Explicit role — four patterns, each captures the role in its own group.
# _detect_explicit_role() returns the first non-None group.
_EXPLICIT_ROLE = re.compile(
    r"(?:"
    # Pattern 1 (original): ให้ <role> <action-verb>
    r"ให้\s*(frontend|backend|mobile|devops|qa|reviewer|critic|designer|codex|gemini)"
    r"\s*(?:ทำ|สร้าง|แก้|build|implement|fix|test|review|deploy|refactor)"
    r"|"
    # Pattern 2: <role> ช่วย <action-verb>  — e.g. "backend ช่วยแก้ X"
    r"(frontend|backend|mobile|devops|qa|reviewer|critic|designer|codex|gemini)"
    r"\s*ช่วย\s*(?:ทำ|สร้าง|แก้|build|implement|fix|test|review|deploy|refactor)"
    r"|"
    # Pattern 3: ฝาก <role> <verb>  — e.g. "ฝาก devops ดู pipeline"
    r"ฝาก\s*(frontend|backend|mobile|devops|qa|reviewer|critic|designer|codex|gemini)"
    r"\s*(?:ทำ|แก้|ดู|review|check|build|implement|fix|test|deploy|refactor)"
    r"|"
    # Pattern 4: <non-ai-role> review/check/ดู  — exclude codex/gemini (handled by _ONESHOT)
    # \b only on English words; ดู is Thai so no \b needed
    r"(frontend|backend|mobile|devops|qa|reviewer|critic|designer)"
    r"\s*(?:review\b|check\b|ดู)"
    r")",
    re.IGNORECASE,
)

# "Explain / review the SYSTEM (how it works)" → produce an HTML system
# explainer (not a chat answer, not a code review). Distinguished from
# code-review / design-review by the system/architecture + understand-how
# signal. Examples: "รีวิวระบบหน่อย ทำงานยังไง", "อธิบายระบบ",
# "how does the system work", "explain the architecture", "system overview".
_EXPLAIN_SYSTEM = re.compile(
    r"(?:"
    r"รีวิว\s*ระบบ"
    r"|อธิบาย\s*(?:ระบบ|โครงสร้าง|สถาปัตยกรรม|โค้?ด|codebase)"
    r"|(?:ระบบ|โค้?ด|codebase)\s*(?:นี้|ตัวนี้)?\s*(?:ทำงาน|เป็น)\s*(?:ยังไง|อย่างไร|ยัง)"
    r"|(?:ภาพรวม|โครงสร้าง|สถาปัตยกรรม)\s*(?:ระบบ|โปรเจ[คก]ต?|code|app)"
    r"|\b(?:explain|describe|walk\s*me\s*through|overview\s*of|map\s*out)\b"
    r"[^.\n]{0,25}\b(?:system|architecture|codebase|how\s*it\s*works)\b"
    r"|\bhow\s+(?:does|do)\b[^.\n]{0,25}\b(?:system|architecture|the\s*app|everything)\b"
    r"[^.\n]{0,15}\bwork"
    r"|\b(?:system|architecture)\s+(?:overview|explainer|diagram|map|walkthrough)\b"
    r")",
    re.IGNORECASE,
)

# "Write a setup guide / how-to / checklist / คู่มือ" for users → produce md source + HTML.
# Requires an explicit doc-indicator word or combination so bare "setup docker"
# and "add checklist component" don't false-positive.
#
# Positive: เขียน setup guide สำหรับ LINE · คู่มือการใช้งาน · วิธีตั้งค่า X
#           installation guide · getting started guide · checklist for deploy
# Negative: setup docker compose · setup CI pipeline · add checklist component
_GENERATE_GUIDE = re.compile(
    r"(?:"
    # ── Thai standalone doc-indicator words ──────────────────────────────────
    r"คู่มือ"  # "user manual / guide"
    r"|วิธีตั้งค่า"  # "how to configure"
    r"|วิธีใช้"  # "how to use"
    r"|เอกสาร(?:ติดตั้ง|การใช้งาน|สำหรับผู้ใช้)"  # "installation/usage docs"
    r"|เขียน\s*(?:docs?|เอกสาร)\s*(?:ให้|สำหรับ)"  # "write docs for"
    # ── Thai checklist with doc-writing context ───────────────────────────────
    r"|(?:เขียน|สร้าง|ทำ)\s*checklist"  # "write/create checklist"
    r"|checklist\s*(?:สำหรับ|ของ|ให้)"  # "checklist for/of X"
    # ── English: "<topic> guide/tutorial/manual/how-to/checklist" ────────────
    r"|\b(?:setup|install(?:ation)?|getting[- ]started|onboarding|usage|user)"
    r"\s+(?:guide|tutorial|manual|how.to|instructions?|walkthrough|checklist)\b"
    # ── English: "write/create/draft <...> guide/tutorial/manual/how-to" ─────
    r"|\b(?:write|create|make|draft|build|produce)\b[^.\n]{0,30}"
    r"\b(?:guide|how.to|tutorial|manual|walkthrough)\b"
    # ── Other English doc-intent patterns ────────────────────────────────────
    r"|\bhow.to\s+guide\b"
    r"|\bstep.by.step\s+(?:guide|instructions?|tutorial)\b"
    r"|\bchecklist\s+for\b"  # "checklist for X"
    r")",
    re.IGNORECASE,
)

# One-shot codex/gemini: "ถาม codex ว่า...", "ขอ codex review", "ให้ gemini ดู"
# Also direct: "codex review function นี้", "gemini check plan"
_ONESHOT = re.compile(
    r"(?:"
    r"(?:ถาม|ขอ|ให้)\s*(codex|gemini)\s*(?:ว่า|review|check|cross.check|ดู|ช่วย)?"
    r"|"
    r"(codex|gemini)\s*(?:review\b|check\b|ลอง)"
    r")",
    re.IGNORECASE,
)

# Codex diff comparison: "ให้ codex เทียบ diff", "codex เทียบ diff", etc. (#561)
# Routes to reviewer pane running on codex rather than oneshot query or role named codex.
_CODEX_DIFF = re.compile(
    r"(?:"
    r"(?:ให้|ขอ|วาน|ฝาก)?\s*codex\s*(?:ช่วย)?\s*(?:เทียบ|ตรวจ|เช็ค|check|compare|ดู|รีวิว|review)?\s*diff"
    r"|(?:เทียบ|ตรวจ|เช็ค|check|compare|ดู|รีวิว|review)\s*diff\s*(?:ด้วย|โดย|ใช้|ผ่าน|with|using|via)?\s*codex"
    r")",
    re.IGNORECASE,
)

# ─────────────────────────────────────────────────────────────────────
# #513 (backend half): qa + reviewer + critic merged into one `reviewer`
# role taking `--mode code|e2e|ui`. The route table below already emits
# `role="reviewer"` directly for all three; REVIEWER_MODE_ALIASES exists so
# an EXPLICIT mention of the old role names ("qa"/"critic" — still real,
# still-spawnable role files, per the "keep the slot, alias it" pattern
# `_sub_note` already uses for a disabled codex/gemini provider) resolves to
# the same canonical (role, mode) pair instead of two parallel routing
# tables silently drifting. Deletion of the old `.claude/agents/qa.md` /
# `critic.md` files is explicitly OUT of scope for at least one release —
# see their deprecation banners.
# ─────────────────────────────────────────────────────────────────────
REVIEWER_MODE_ALIASES: dict[str, str] = {"qa": "e2e", "critic": "ui"}
# Reverse of the above, plus reviewer's own default — used to translate a
# `mode` back to the legacy role name a Settings `disabled_roles` toggle (or
# a human) still refers to it by.
_MODE_TO_LEGACY_ROLE: dict[str, str] = {"e2e": "qa", "ui": "critic", "code": "reviewer"}


def resolve_role_alias(role: str) -> tuple[str, str | None]:
    """Map *role* to its canonical ``(role, mode)`` per the #513 merge.

    ``"qa"`` -> ``("reviewer", "e2e")``, ``"critic"`` -> ``("reviewer", "ui")``,
    ``"reviewer"`` -> ``("reviewer", "code")``. Any other role name passes
    through unchanged with ``mode=None`` — this function only knows about the
    three roles #513 folded together.
    """
    r = (role or "").strip().lower()
    if r in REVIEWER_MODE_ALIASES:
        return "reviewer", REVIEWER_MODE_ALIASES[r]
    if r == "reviewer":
        return "reviewer", "code"
    return role, None


def pane_role_resolution_chain(role: str) -> list[str]:
    """Return a list of pane role names to search for when resolving *role*.

    Used by CLI commands and orchestrator to find the actual pane when a
    role name (particularly "reviewer") doesn't specify which mode variant.
    Searches in order: if role is an alias (qa/critic), returns the
    corresponding mode's pane; if role is reviewer (or unresolvable),
    returns [reviewer, qa, critic] search chain.
    """
    r = (role or "").strip().lower()
    base_role = r.split("#", 1)[0]
    shard_suffix = ("#" + r.split("#", 1)[1]) if "#" in r else ""
    if base_role in REVIEWER_MODE_ALIASES:
        mode = REVIEWER_MODE_ALIASES[base_role]
        legacy = _MODE_TO_LEGACY_ROLE.get(mode, "reviewer")
        return [f"{legacy}{shard_suffix}"]
    if base_role == "reviewer":
        return [f"reviewer{shard_suffix}", f"qa{shard_suffix}", f"critic{shard_suffix}"]
    return [r]


def _deprecation_note(old_role: str, mode: str) -> str:
    """Explain the compatible reviewer syntax without deprecating a role."""
    return (
        f"'{old_role}' ใช้ค่าตำแหน่งตัวเอง — เรียกด้วย --role reviewer --mode {mode} "
        "ได้เช่นกัน (#513 compatibility)"
    )


# Routing table: (pattern, primary_role_or_None, cross_check_list_or_None, mode)
# Order matters — earlier entries win.  None role means "derive from content".
# mode is non-None only for the three reviewer sub-modes (#513).
_ROUTE_TABLE: list[tuple[re.Pattern, str | None, list[str] | None, str | None]] = [
    # Rollout / strategy → gemini (checked before generic "deploy")
    (
        re.compile(
            r"\b(rollout|deployment.strategy|migration.plan|phase.plan|safe.deploy|strategy)\b",
            re.IGNORECASE,
        ),
        "gemini",
        None,
        None,
    ),
    # Refactor / extract / rename / migrate (verb form) → primary + codex
    (
        re.compile(r"\b(refactor|extract|rename|restructure|migrate)\b", re.IGNORECASE),
        None,  # derived from content keywords below
        ["codex"],
        None,
    ),
    # Design / UI critique — routed to `reviewer --mode ui` (#513; formerly
    # the standalone `critic` role, still the post-QA visual reviewer).
    # MUST come before the generic `review` rule below or "design review"
    # / "UI review" would land on mode=code instead of mode=ui.
    # Triggers: "design review", "UI review", "UX review", "visual review",
    # "heuristic" (Nielsen), "look and feel", and Thai equivalents:
    # "รีวิว UI / หน้าตา / ดีไซน์", "ดู UI", "ดู หน้าตา".
    # Cross-check: gemini pane spawned in parallel so the ui-mode pipeline can
    # immediately `takkub send --to gemini` shot paths without waiting for a
    # fresh pane — same as critic's pipeline before the merge.
    (
        re.compile(
            r"(?:"
            r"\b(design.review|UI.review|UX.review|visual.review|heuristic|look.and.feel|"
            r"design.critique|design.critic|critique.UI|review.UI|review.design)\b"
            r"|รีวิว\s*(?:UI|หน้าตา|ดีไซน์|design|ux)"
            r"|ดู\s*(?:UI|หน้าตา|ดีไซน์)"
            r"|ปรับ(?:ปรุง)?\s*(?:UI|หน้าตา|ดีไซน์)\s*(?:หน่อย|ให้)?"
            r")",
            re.IGNORECASE,
        ),
        "reviewer",
        ["gemini"],
        "ui",
    ),
    # Code review / security audit → reviewer --mode code (unchanged default)
    (
        re.compile(r"\b(review|code.review|security.review|audit)\b", re.IGNORECASE),
        "reviewer",
        None,
        "code",
    ),
    # Test / e2e / regression → reviewer --mode e2e (#513; formerly `qa`) —
    # browser shard workflow (--plan --shards N, Playwright MCP) unchanged.
    (
        re.compile(
            r"\b(test|smoke.test|e2e|end.to.end|regression|unit.test|integration.test)\b",
            re.IGNORECASE,
        ),
        "reviewer",
        None,
        "e2e",
    ),
    # DevOps (checked before backend so "deploy pipeline" stays devops)
    (
        re.compile(
            r"\b(docker|compose|pipeline|infra|k8s|kubernetes|nginx|helm|terraform|CI|CD)\b",
            re.IGNORECASE,
        ),
        "devops",
        None,
        None,
    ),
    # Mobile
    (
        re.compile(r"\b(mobile|iOS|Android|Capacitor|React.Native|expo)\b", re.IGNORECASE),
        "mobile",
        None,
        None,
    ),
    # Backend (API / db / schema) — Thai: ฐานข้อมูล (database), หลังบ้าน (server-side)
    # Pattern built from _API_EN_BASE so the routing rule and multi-role
    # detection (_HAS_API below) stay in sync automatically.
    (_build_api_regex(), "backend", None, None),
    # Frontend (UI / page / form / component …) — Thai: หน้าจอ/หน้า (screen/page), ปุ่ม (button)
    # หน้า uses lookbehind (ก่อน/ข้าง/ด้าน/เบื้อง) + lookahead (\s*[/a-zA-Z]) inside
    # _UI_TH_FRAGMENT to avoid false positives from compound words: ก่อนหน้า,
    # ข้างหน้า, หน้าหนาว, หน้าฝน, etc.
    (_build_ui_regex(), "frontend", None, None),
]

# Confirm / abort / ambiguous signals
_CONFIRM_FIRE = re.compile(
    r"^(ok|ลุย|ลุยเลย|go|เอาเลย|ยืนยัน|confirm|proceed|ดำเนินการ)[\s!.]*$",
    re.IGNORECASE,
)
_CONFIRM_ABORT = re.compile(
    r"^(ไม่เอา|stop|หยุด|ยกเลิก|cancel|abort|no+)[\s!.]*$",
    re.IGNORECASE,
)
_EDIT_SIGNAL = re.compile(r"(แก้|ใช้.{1,30}แทน|change|swap|replace|switch)", re.IGNORECASE)
_FIRE_SIGNAL = re.compile(r"(ลุย|ลุยเลย|แล้วลุย|go|เอาเลย)", re.IGNORECASE)
_AMBIGUOUS_CONFIRM = re.compile(r"(เออๆ|เออ\s|ok\s*แต่|but\b|แต่)", re.IGNORECASE)

# Multi-role detection helpers (UI + API co-presence). Built from the same
# base tuples as the routing-table entries above plus _MULTIROLE_EXTRA terms
# ("frontend"/"backend"/"server" etc. — too weak alone to route a single role
# but useful for pair detection). Drift between the two layers is now
# impossible: change the base, both update.
_HAS_UI = _build_ui_regex(_UI_EN_MULTIROLE_EXTRA)
_HAS_API = _build_api_regex(_API_EN_MULTIROLE_EXTRA, base=_API_EN_MULTIROLE_BASE)


# ─────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────


def _is_actionable(msg: str) -> bool:
    return bool(_ACTIONABLE_EN.search(msg) or _ACTIONABLE_TH.search(msg))


def _is_informational(msg: str) -> bool:
    return bool(
        _INFORMATIONAL_EN.search(msg) or _INFORMATIONAL_TH.search(msg) or msg.strip().endswith("?")
    )


def _detect_explicit_role(msg: str) -> str | None:
    m = _EXPLICIT_ROLE.search(msg)
    if not m:
        return None
    for g in m.groups():
        if g is not None:
            return g.lower()
    return None


def _detect_oneshot(msg: str) -> str | None:
    m = _ONESHOT.search(msg)
    if not m:
        return None
    for g in m.groups():
        if g is not None:
            return g.lower()
    return None


def _handle_confirm(msg: str) -> RoutingAction | None:
    """Parse a reply to a pending proposal. Returns None if not a confirm phrase."""
    s = msg.strip()
    if _CONFIRM_ABORT.match(s):
        return RoutingAction(kind=ActionKind.INFORMATIONAL, reason="user aborted proposal")
    # Edit + fire together ("แก้ X แล้วลุยเลย")
    if _EDIT_SIGNAL.search(s) and _FIRE_SIGNAL.search(s):
        return RoutingAction(kind=ActionKind.FIRE_ASSIGN, reason="edit+fire shorthand")
    # Clean fire confirm
    if _CONFIRM_FIRE.match(s):
        return RoutingAction(kind=ActionKind.FIRE_ASSIGN, reason="user confirmed proposal")
    # Ambiguous partial confirm
    if _AMBIGUOUS_CONFIRM.search(s):
        return RoutingAction(
            kind=ActionKind.ASK_CLARIFY, reason="ambiguous — clarify before firing"
        )
    # Edit-only (re-propose needed)
    if _EDIT_SIGNAL.search(s):
        return RoutingAction(kind=ActionKind.ASK_CLARIFY, reason="edit requested — re-propose")
    return None


# ─────────────────────────────────────────────────────────────────────
# Tier 2c — dependency sequencing + verify-failure classification
# ─────────────────────────────────────────────────────────────────────

# Signals that the frontend half of a UI+API task CONSUMES the backend half's
# output (schema/contract/response) — parallel dispatch would build the form
# against a guessed contract and fail integration. Ordered dispatch instead.
_FRONTEND_NEEDS_BACKEND = re.compile(
    r"(ตาม\s*(schema|contract|spec|response)|"
    r"ใช้\s*(ข้อมูล|response|ผลลัพธ์|result)\s*จาก|"
    r"จาก\s*endpoint|ที่\s*api\s*(ส่ง|ให้|คืน)|"
    r"รอ\s*backend|หลัง(จาก)?\s*backend\s*(เสร็จ|done)|"
    r"depends?\s+on\s+the\s+(api|backend|schema|contract)|"
    r"based\s+on\s+the\s+(api|schema|contract|response)|"
    r"(after|once)\s+the\s+backend)",
    re.IGNORECASE,
)

# Verify-failure signatures → the role a fix loop should route back to.
# Ordered by root-cause priority: infra failures masquerade as API errors and
# API errors masquerade as UI errors, so devops > backend > frontend > qa.
_FAILURE_RULES: list[tuple[re.Pattern, str, str]] = [
    (
        re.compile(
            r"(docker|compose|container|econnrefused|connection\s+refused|"
            r"service\s+(down|unavailable)|healthcheck|stack\s*ไม่ขึ้น|"
            r"port\s+(ชน|conflict|in\s+use)|ยังไม่ได้\s*(รัน|start))",
            re.IGNORECASE,
        ),
        "devops",
        "infra/stack signature (container/port/healthcheck)",
    ),
    # #879: a 4xx VALIDATION rejection ("property numFmt should not exist",
    # forbidNonWhitelisted, "must be a string") is the API doing its job on a
    # payload the CALLER built — the fix lives where the request is made
    # (frontend), not in the server. Must sit ABOVE the server rule: that
    # one's "endpoint ... fail"/"api error" wording matches these notes too
    # and used to route a frontend payload bug back to backend (unirecon,
    # 2026-10-15). Infra stays above both — a 400 from a half-up stack is
    # still the stack's fault.
    (
        re.compile(
            r"(\b400\b|\b422\b|bad\s*request|unprocessable|validation\s*(error|fail(ed|ure)?)|"
            r"should\s+not\s+exist|must\s+be\s+(a|an|one|of|shorter|longer|valid)\b|"
            r"is\s+not\s+allowed|whitelist|forbidnonwhitelisted|class-validator|"
            r"invalid\s+(payload|body|request|field))",
            re.IGNORECASE,
        ),
        "frontend",
        "client payload validation (400/422 — API rejected the request shape, fix the caller)",
    ),
    (
        re.compile(
            r"(\b50[0-4]\b|\b40[13]\b|api\s*(error|fail)|exception|traceback|"
            r"stack\s*trace|database|migration|\bsql\b|endpoint.{0,20}(fail|error|พัง)|"
            r"unauthorized|jwt|token\s+(invalid|expired))",
            re.IGNORECASE,
        ),
        "backend",
        "server/API signature (5xx/auth/db/exception)",
    ),
    (
        re.compile(
            r"(selector|hydration|\bcss\b|layout|render|component|"
            r"undefined\s+is\s+not|console\s+error|หน้า(เพี้ยน|พัง|ขาว)|"
            r"ปุ่ม.{0,15}(หาย|กดไม่ได้)|ui\s+(broken|ผิด))",
            re.IGNORECASE,
        ),
        "frontend",
        "UI signature (render/selector/console)",
    ),
    (
        re.compile(
            r"(flaky|intermittent|เทสไม่เสถียร|timeout\s*รอ|"
            r"wait(ed)?\s+for\s+(element|selector)|retry\s+passed)",
            re.IGNORECASE,
        ),
        "qa",
        "test-side flakiness (fix the test, not the app)",
    ),
]


# #296: BLOCKED is not FAILED. A pane that could not run because something
# OUTSIDE the codebase is missing (a credential, a test account, a permission,
# data, an external service the team doesn't own) has found no bug — there is
# no role to route the work back to, only a human who can supply the missing
# thing.
#
# The discriminator is "สิ่งที่ขาด, ไม่ใช่สิ่งที่พัง": every pattern below needs
# an ABSENCE cue (missing / ไม่มี / ขาด / ต้องขอ / รอ) next to the thing, so a
# genuine `401 unauthorized` bug report still routes to backend while
# "สร้าง tenant ไม่ได้เพราะไม่มีรหัสผ่าน super admin" does not. Without that
# pairing the old signature matcher read `password`/`auth` as a backend fault
# and proposed sending backend to "fix" a working auth system — the field case
# that produced this rule (2026-08-18, two qa panes, identical text).
#
# #1078: Thai has no word spaces, so a bare `รอ` / `ขอ` cue also matched inside
# other words — `ตัวกรอง … สิทธิ์` ("filter … roles") turned a normal FAIL
# report into "missing credential". The cue must be the word itself: not the
# tail of a consonant cluster (กรอง ครอบ ตรอก), not the head of รอง/รอย/รอบ/รอด
# or ของ/ขอบ (รอบัญชี / รอดู / ขอบัญชี stay cues).
_TH_WAIT = r"(?<![กขคจตทปผพส])รอ(?!ง|ย|บ(?!ั)|ด(?![ูำ]))"
_TH_ASK = r"ขอ(?!ง|บ(?!ั))"
# A report that carries a test verdict of 2/5 or better DID run the flow —
# whatever it found is a finding, never "could not run" (#1078).
_RAN_VERDICT_RE = re.compile(r"verdict\s*[:=]?\s*[2-5]\s*/\s*5", re.IGNORECASE)

_BLOCKED_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            rf"(ไม่มี|ขาด|ยังไม่ได้รับ|ต้องขอ|{_TH_ASK}(รับ)?|{_TH_WAIT})\s*"
            r"[^\n]{0,20}"
            r"(รหัสผ่าน|พาสเวิร์ด|บัญชี|สิทธิ|สิทธิ์|credential|password|api\s*key|"
            r"token|account|login|access|permission|licen[cs]e|โควต้า|quota)",
            re.IGNORECASE,
        ),
        "ขาด credential/สิทธิ์เข้าระบบ",
    ),
    (
        re.compile(
            r"(missing|no|without|need(s|ed)?|require[sd]?|waiting\s+for|blocked\s+(on|by))\s+"
            r"[^\n]{0,20}"
            r"(credential|password|api\s*key|secret|token|account|login|access|permission|"
            r"licen[cs]e|quota|approval)",
            re.IGNORECASE,
        ),
        "missing credential/access",
    ),
    (
        re.compile(
            rf"(ไม่มี|ขาด|ยังไม่มี|ต้องใช้|{_TH_WAIT})\s*[^\n]{{0,20}}"
            r"(ข้อมูลทดสอบ|test\s+data|seed\s+data|sandbox|environment|ตัวอย่างข้อมูล)",
            re.IGNORECASE,
        ),
        "ขาดข้อมูล/สภาพแวดล้อมสำหรับทดสอบ",
    ),
    (
        re.compile(
            r"(ต้องให้|ต้องรอ)\s*[^\n]{0,20}(เจ้าของ|มนุษย์|คน|admin|ผู้ดูแล|user)|"
            r"(human|owner|manual)\s+(action|step|intervention)\s+required",
            re.IGNORECASE,
        ),
        "ต้องให้มนุษย์ทำเอง",
    ),
]


def classify_blocked(note: str) -> tuple[bool, str]:
    """True when *note* describes work that could not RUN, not work that broke.

    Returns ``(is_blocked, what_is_missing)``. See ``_BLOCKED_RULES`` for why
    the absence cue is required rather than the noun alone (#296).
    """
    s = (note or "").strip()
    if not s or _RAN_VERDICT_RE.search(s):
        return False, ""
    for pattern, what in _BLOCKED_RULES:
        if pattern.search(s):
            return True, what
    return False, ""


# #495 sub-item: a BLOCKED report classified too broadly. Field case — a qa
# pane couldn't find a member because it looked in the wrong tenant, reported
# it as BLOCKED, and the generic #296 template rendered "ขาด credential รอ
# เจ้าของ ห้าม role อื่นแก้" even though nothing was actually missing: the task
# SPEC itself pointed at the wrong target. That is fixable by the Lead
# correcting the spec and re-assigning the SAME role — a completely different
# next action from "wait for a human to hand over a secret". Every caller
# that needs the distinction must check this BEFORE `classify_blocked` so a
# mismatch report never falls into the generic blocked bucket.
_PRECONDITION_MISMATCH_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"(tenant|environment|env|project|org(anization)?|branch|target|"
            r"endpoint|url|path|store|database|db|instance|account)"
            r"(?:\s*ที่\s*(ระบุ|ให้)(มา)?)?\s*ผิด|"
            r"ผิด\s*(tenant|environment|env|project|org(anization)?|branch|"
            r"target|endpoint|url|path|store|database|db|instance|account)",
            re.IGNORECASE,
        ),
        "task spec ระบุ tenant/environment/target ผิด",
    ),
    (
        re.compile(r"(ชี้เป้า|ระบุเป้าหมาย|task\s*spec|spec)\s*[^\n]{0,15}ผิด", re.IGNORECASE),
        "task spec ชี้เป้าหมายผิด",
    ),
    (
        re.compile(
            r"wrong\s+(tenant|environment|env|project|org(anization)?|branch|"
            r"target|endpoint|url|path|store|database|instance|account)",
            re.IGNORECASE,
        ),
        "task spec pointed at the wrong target",
    ),
    (
        re.compile(
            r"(spec|task)\s+(points?|pointed|targets?|targeted)\s+(to\s+)?the\s+wrong",
            re.IGNORECASE,
        ),
        "task spec pointed at the wrong target",
    ),
]


def classify_precondition_mismatch(note: str) -> tuple[bool, str]:
    """True when *note* is a BLOCKED-shaped report whose real cause is the
    task SPEC pointing at the wrong target (tenant/environment/branch/...),
    not anything actually missing from the world.

    Returns ``(is_mismatch, what_was_wrong)``. See the module comment above
    ``_PRECONDITION_MISMATCH_RULES`` for the field case that produced this —
    callers must check this before `classify_blocked` (#495)."""
    s = (note or "").strip()
    if not s:
        return False, ""
    for pattern, what in _PRECONDITION_MISMATCH_RULES:
        if pattern.search(s):
            return True, what
    return False, ""


# #538: a BLOCKED/PARTIAL-shaped report whose body names a concrete file or
# function as the cause is a code bug, not something missing from outside the
# codebase. Field case: qa reported a parser bug ("extractLauncherTargetUrl
# ถอด URL ไม่ได้") that also happened to phrase the symptom near an
# absence-cue word, so `classify_blocked` fired and the cockpit rendered
# "ไม่มี role ไหนแก้ได้" over a report that named the exact function to fix.
# Callers must check this BEFORE `classify_blocked` — and honor it even when
# a pane explicitly reported `--blocked` — so a named code root cause never
# gets buried under "wait for a human to hand over a secret".
_CODE_REF_RE = re.compile(
    r"\b[\w./-]+\.(?:ts|tsx|js|jsx|mjs|cjs|py|go|rb|java|kt|cs|cpp|cc|h|hpp|"
    r"php|swift|rs|vue)\b"
    r"|\b[a-zA-Z_][a-zA-Z0-9_]*\(\)"
    r"|\b[a-z][a-zA-Z0-9]*[A-Z][a-zA-Z0-9]*\b"
    r"|\b[A-Z][a-z0-9]+[A-Z][a-zA-Z0-9]*\b"
)


def classify_code_root_cause(note: str) -> tuple[bool, str]:
    """True when *note* names a concrete file or function as the cause.

    Returns ``(is_code_bug, what_it_named)`` — the first matched token, e.g.
    ``"extractLauncherTargetUrl"`` or ``"parser.ts"``. See the module comment
    above ``_CODE_REF_RE`` for the field case (#538); callers must check this
    before treating a BLOCKED-shaped note as a missing-credential report."""
    s = (note or "").strip()
    if not s:
        return False, ""
    match = _CODE_REF_RE.search(s)
    if match:
        return True, match.group(0)
    return False, ""


def classify_failure(note: str, source_role: str = "") -> tuple[str | None, str]:
    """Map a verify-fail note to the role a fix loop should target (Tier 2c).

    Returns ``(role, reason)`` from the first matching signature, or
    ``(None, "")`` when nothing matches — the Lead diagnoses manually then.
    Rule order encodes root-cause priority (infra > server > UI > test);
    this is a SUGGESTION for the fix-loop proposal, never an auto-route.

    A note that reads as BLOCKED (#296) never yields a role: routing it would
    send a teammate to fix something that isn't broken, and in the reported
    case risked backend "fixing" a live auth system so QA could get in.
    """
    s = (note or "").strip()
    if not s:
        return None, ""
    if classify_blocked(s)[0]:
        return None, ""
    # File ownership is stronger evidence than words such as 'renderer' in
    # a backend test name. Leave mixed ownership to the root-cause rules.
    owners = set()
    for pattern, owner in (
        (r"(?:backend|api|server)[/\\][\w./\\-]+\.(?:[cm]?[jt]sx?|py)\b", "backend"),
        (r"(?:frontend|web|client)[/\\][\w./\\-]+\.(?:[cm]?[jt]sx?)\b", "frontend"),
    ):
        if re.search(pattern, s, re.I):
            owners.add(owner)
    if len(owners) == 1:
        return owners.pop(), "failure file ownership"
    if source_role.split("#", 1)[0] in ("backend", "frontend", "mobile", "devops"):
        return source_role.split("#", 1)[0], "failing task role"
    for pattern, role, reason in _FAILURE_RULES:
        if pattern.search(s):
            return role, reason
    return None, ""


def _derive_primary_role(msg: str) -> str:
    """Guess the primary role from content when the routing rule has role=None."""
    if _HAS_UI.search(msg):
        return "frontend"
    if _HAS_API.search(msg):
        return "backend"
    return "backend"  # safest default for ambiguous actionable tasks


#: #1058: intents a provider slot is legitimately sent (second opinion /
#: analysis) that the route table has no row for.
_CROSS_CHECK_INTENT = re.compile(
    r"cross.?check|second.opinion|analy[sz]|วิเคราะห์|ตรวจ|ความเห็น|เทียบ|ทวน"
    r"|รีวิว|review|verify|double.?check|look over|investigate|root cause"
    r"|report only|ไม่ต้องแก้|อย่าแก้|don'?t (?:change|edit)|design doc",
    re.IGNORECASE,
)
_OWNER_ROLES = frozenset({"frontend", "backend", "devops", "mobile"})


def substitute_slot_owner(slot_role: str, task: str) -> str | None:
    """#1058: the owner role whose implementation work *task* is, when it was
    sent to provider slot *slot_role* — or None when the task is the slot's
    intended use (route table names the slot as primary/cross-check, a
    reviewer mode, review/analysis intent, or nothing actionable)."""
    msg = task or ""
    if _CROSS_CHECK_INTENT.search(msg) or not _is_actionable(msg):
        return None
    routing = _route(msg)
    if routing.get("mode") or slot_role in (routing.get("cross_check") or []):
        return None
    roles = routing.get("roles") or [routing.get("role")]
    if slot_role in roles:
        return None
    return next((r for r in roles if r in _OWNER_ROLES), None)


def _sub_note(role: str) -> str:
    """Reason fragment when a disabled codex/gemini role is routed anyway.

    The spawn layer (provider_config.effective_provider_for) backs an
    unavailable codex/gemini role with claude, so we never refuse — we just
    flag the substitution so Lead can pre-warn the user.
    """
    return f"{role} disabled → claude substitutes (same slot)"


# #510: a role turned OFF in Settings → Providers & Roles (`disabled_roles`
# context, from `pipeline_config.rolesEnabled`) is a DIFFERENT thing from a
# disabled PROVIDER (`disabled_providers` above, handled by `_sub_note`) — a
# disabled provider still gets a claude-backed pane in the same slot, but a
# disabled ROLE has no slot at all. `orchestrator.assign` rejects it outright,
# so the routing table must never propose it in the first place.
def _role_disabled_note(role: str) -> str:
    return f"role '{role}' ถูกปิดใน Settings ของโปรเจคนี้ — เปิดที่ Providers & Roles หรือใช้ role อื่น"


_NO_ROLE_AVAILABLE = "ไม่มี role ที่เปิดรับงานนี้ (role ที่ควรใช้ถูกปิดอยู่ทั้งหมด)"


def _filter_disabled_roles(routing: dict, disabled_roles: set[str]) -> dict:
    """Strip any role in *disabled_roles* out of a `_route()` result.

    Cross-check roles are just dropped (the primary work still fires; losing
    an extra cross-check pane is a soft degrade). A disabled PRIMARY role, or
    every role in a multi-role ``roles`` split, collapses to no proposal at
    all rather than silently substituting or firing a disabled role.
    """
    if not disabled_roles:
        return routing
    routing = dict(routing)

    if "roles" in routing:  # multi-role (UI + API) split
        kept = [r for r in routing["roles"] if r not in disabled_roles]
        dropped = [r for r in routing["roles"] if r in disabled_roles]
        if not dropped:
            return routing
        if not kept:
            return {"role": None, "reason": _NO_ROLE_AVAILABLE}
        if routing.get("sequence"):
            routing["sequence"] = [r for r in routing["sequence"] if r not in disabled_roles]
            if len(routing["sequence"]) < 2:
                routing["sequence"] = None
        if len(kept) == 1:
            return {
                "role": kept[0],
                "reason": routing.get("reason", "") + f"; ตัด {', '.join(dropped)} (ปิดอยู่)",
            }
        routing["roles"] = kept
        routing["reason"] = routing.get("reason", "") + f"; ตัด {', '.join(dropped)} (ปิดอยู่)"
        return routing

    primary = routing.get("role")
    cross_check = routing.get("cross_check") or []
    kept_cc = [r for r in cross_check if r not in disabled_roles]
    if primary in disabled_roles:
        return {"role": None, "reason": _role_disabled_note(primary)}
    # #513: `primary` is "reviewer" for all three merged modes now — a
    # Settings toggle that disabled the OLD role name ("qa"/"critic") must
    # still block that mode, since those role slots (and their disabled_roles
    # entries) were never renamed. `reviewer` itself disabled is caught above.
    legacy_alias = _MODE_TO_LEGACY_ROLE.get(routing.get("mode") or "")
    if primary == "reviewer" and legacy_alias and legacy_alias in disabled_roles:
        return {"role": None, "reason": _role_disabled_note(legacy_alias)}
    if kept_cc != cross_check:
        routing["cross_check"] = kept_cc or None
    return routing


def _route(msg: str) -> dict:
    """Apply routing decision table. Returns dict with role/roles/cross_check/reason."""
    # Multi-role: UI + API implementation together → parallel frontend + backend.
    # Non-implementation intents (review/test/refactor/design) must reach the
    # ordered route table so reviewer/qa/critic/codex cross-check rules win.
    has_impl_intent = bool(_IMPLEMENTATION_EN.search(msg) or _IMPLEMENTATION_TH.search(msg))
    if has_impl_intent and _HAS_UI.search(msg) and _HAS_API.search(msg):
        # Tier 2c: a data dependency between the halves forbids parallel
        # dispatch — the frontend would code against a guessed contract.
        if _FRONTEND_NEEDS_BACKEND.search(msg):
            return {
                "roles": ["frontend", "backend"],
                "sequence": ["backend", "frontend"],
                "reason": (
                    "UI + API with data dependency (frontend consumes backend "
                    "schema/response) — SEQUENCE backend→frontend, ห้าม parallel"
                ),
            }
        return {
            "roles": ["frontend", "backend"],
            "reason": "UI + API keywords detected — parallel roles",
        }
    for pattern, role, cross_check, mode in _ROUTE_TABLE:
        if pattern.search(msg):
            resolved_role = role if role is not None else _derive_primary_role(msg)
            reason = f"matched: {pattern.pattern[:50]}"
            if mode:
                reason += f" → reviewer --mode {mode}"
            return {
                "role": resolved_role,
                "cross_check": cross_check,
                "reason": reason,
                "mode": mode,
            }
    # No specific match — default to backend
    return {"role": "backend", "reason": "no domain keyword — defaulting to backend"}


# ─────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────


_SUBAGENT_SHAPE = re.compile(
    r"(?:\b(scan|audit|triage|inventory|locate|search|find|inspect|check|first[ -]pass|fan[ -]out)\b|"
    r"ตรวจ(?:สอบ|หา)?|เช็ค|ค้นหา|ไล่หา|หาของ|(?<!ปัญ)หา(?=\s|ไฟล์|จุด|ของ|ว่า|ที่)|"
    r"ทั้ง\s*(?:repo|codebase|โปรเจกต์|โปรเจ็ค))",
    re.IGNORECASE,
)
_PANE_ONLY_SHAPE = re.compile(
    r"(?:\b(implement|fix|build|create|refactor|migrate|deploy|write|edit|change|remove|"
    r"cross[ -]check|second opinion)\b|สร้าง|แก้|เพิ่ม|ลบ|ปรับ|เขียน|deploy|codex|gemini)",
    re.IGNORECASE,
)


def suggest_assign_mode(user_message: str) -> tuple[str, str]:
    """Suggest execution shape without taking the dispatch decision from Lead."""
    msg = (user_message or "").strip()
    if _PANE_ONLY_SHAPE.search(msg):
        return (
            "pane",
            "implementation/intervention or cross-model work benefits from a visible pane",
        )
    if _SUBAGENT_SHAPE.search(msg):
        return (
            "subagent",
            "scan/audit/search/triage/fan-out shape fits a same-provider native child",
        )
    return "pane", "default preserves the existing visible-pane workflow"


def _classify_core(user_message: str, context: dict | None = None) -> RoutingAction:
    """Classify a user message and return the routing action Lead should take.

    Args:
        user_message: Raw message from the user.
        context: Optional state dict. Keys:
            ``pending_proposal`` (bool) — True when Lead has shown a plan
            table and is waiting for the user to confirm/abort/edit it.
            ``disabled_providers`` (set[str]) — provider names the user has
            disabled via Settings → Providers & Roles. These are NO LONGER
            refused: routing proceeds normally and the spawn layer backs the
            unavailable role with the next enabled provider on
            ``provider_config.PROVIDER_RING``. The only effect here is a
            substitution note in ``reason`` and a disabled FIRE_ONESHOT
            degrading to FIRE_ASSIGN (a substitute-backed pane — one-shot has
            no substitute path).
            ``disabled_roles`` (set[str]) — role names OFF via
            ``pipeline_config.rolesEnabled`` (#510) for the current project.
            Unlike ``disabled_providers`` these have NO substitute — the role
            has no pane slot at all, so it is never proposed/fired here
            (matching ``orchestrator.assign``'s outright reject).

    Returns:
        RoutingAction with kind, role(s), cross_check, reason, mixed.
    """
    msg = user_message.strip()
    disabled: set[str] = set((context or {}).get("disabled_providers") or set())
    disabled_roles: set[str] = set((context or {}).get("disabled_roles") or set())

    # 1. Codex diff comparison ("ให้ codex เทียบ diff") → FIRE_ASSIGN reviewer/code on codex (#561)
    if _CODEX_DIFF.search(msg):
        if "reviewer" in disabled_roles:
            return RoutingAction(
                kind=ActionKind.INFORMATIONAL,
                task_hint=msg,
                reason=f"diff comparison requested; {_role_disabled_note('reviewer')}",
            )
        reason = "diff comparison routed to reviewer on codex (#561)"
        if "codex" in disabled:
            reason = f"{reason}; {_sub_note('codex')}"
        return RoutingAction(
            kind=ActionKind.FIRE_ASSIGN,
            role="reviewer",
            mode="code",
            provider="codex",
            task_hint=msg,
            reason=reason,
        )

    # 2. Explicit role ("ให้ backend ทำ X") → FIRE_ASSIGN immediately
    explicit = _detect_explicit_role(msg)
    if explicit:
        if explicit in disabled_roles:
            return RoutingAction(
                kind=ActionKind.INFORMATIONAL,
                task_hint=msg,
                reason=f"explicit role requested; {_role_disabled_note(explicit)}",
            )
        # #513: an explicit "qa"/"critic"/"reviewer" mention resolves through
        # the alias to (reviewer, mode) — the role FILE stays fully usable
        # (checked against disabled_roles above using the name the user
        # actually typed, same as any other role), this only changes what
        # `.role`/`.mode` report so callers dispatch the merged role.
        resolved_role, resolved_mode = resolve_role_alias(explicit)
        # A disabled codex/gemini explicit role is fired anyway — the spawn
        # layer backs it with claude. Just note the substitution.
        reason = "explicit role specified by user"
        if explicit in disabled:
            reason = f"explicit role; {_sub_note(explicit)}"
        if resolved_mode and explicit in REVIEWER_MODE_ALIASES:
            reason = f"{reason}; {_deprecation_note(explicit, resolved_mode)}"
        return RoutingAction(
            kind=ActionKind.FIRE_ASSIGN,
            role=resolved_role,
            mode=resolved_mode,
            task_hint=msg,
            reason=reason,
        )

    # 3. One-shot codex/gemini → FIRE_ONESHOT (no pane spawn)
    oneshot = _detect_oneshot(msg)
    if oneshot:
        if oneshot in disabled_roles:
            return RoutingAction(
                kind=ActionKind.INFORMATIONAL,
                task_hint=msg,
                reason=f"one-shot target requested; {_role_disabled_note(oneshot)}",
            )
        if oneshot in disabled:
            # No CLI to one-shot against — substitute a claude-backed pane in
            # that role's slot instead (also matches "Lead never one-shots,
            # always uses a pane").
            return RoutingAction(
                kind=ActionKind.FIRE_ASSIGN,
                role=oneshot,
                task_hint=msg,
                reason=f"one-shot target disabled → {_sub_note(oneshot)} via pane",
            )
        return RoutingAction(
            kind=ActionKind.FIRE_ONESHOT,
            role=oneshot,
            task_hint=msg,
            reason="one-shot query to AI peer (no pane)",
        )

    # 3. Pending proposal → handle confirm/abort/edit phrases
    if context and context.get("pending_proposal"):
        result = _handle_confirm(msg.lower())
        if result:
            result.task_hint = msg
            return result

    # 4. User-facing guide / setup / how-to / checklist → produce md source + HTML.
    # Checked before EXPLAIN_SYSTEM so "write a guide on how the system works"
    # (guide intent more specific) and before the informational short-circuit so
    # "วิธีใช้ X" / "วิธีตั้งค่า X" don't degrade to a plain chat answer.
    # No role to assign — Lead writes the .md then runs design_review_html.
    if _GENERATE_GUIDE.search(msg):
        return RoutingAction(
            kind=ActionKind.GENERATE_GUIDE_HTML,
            task_hint=msg,
            reason=(
                "user-facing guide/setup/checklist request → produce md source"
                " + run design_review_html converter to emit .html"
            ),
        )

    # 5. "Explain / review the system" → produce an HTML system explainer.
    # Checked before the informational short-circuit (so "ระบบทำงานยังไง"
    # doesn't degrade to a chat answer) and before the route table (so
    # "รีวิวระบบ" doesn't land on reviewer/critic). Pure-understanding intent
    # — no role to assign; Lead writes a system-overview .md then runs
    # design_review_html to emit the .html.
    if _EXPLAIN_SYSTEM.search(msg):
        return RoutingAction(
            kind=ActionKind.EXPLAIN_SYSTEM,
            task_hint=msg,
            reason="explain/review-the-system request → produce HTML explainer (md source + converter)",
        )

    # 7. Classify intent
    is_act = _is_actionable(msg)
    is_info = _is_informational(msg)
    is_mixed = is_act and is_info

    if is_info and not is_act:
        return RoutingAction(kind=ActionKind.INFORMATIONAL, reason="informational query")

    if not is_act:
        return RoutingAction(kind=ActionKind.INFORMATIONAL, reason="no actionable verb detected")

    # 8. Route actionable message to role(s)
    routing = _filter_disabled_roles(_route(msg), disabled_roles)
    primary = routing.get("role")
    cross_check = routing.get("cross_check")
    reason = routing.get("reason", "")

    # A disabled ROLE (#510) collapsed the routing table result to no
    # proposal at all (see `_filter_disabled_roles`) — surface that as
    # INFORMATIONAL rather than PROPOSE-ing a role that assign() would reject.
    if primary is None and not routing.get("roles"):
        return RoutingAction(kind=ActionKind.INFORMATIONAL, task_hint=msg, reason=reason)

    # A disabled codex/gemini — whether it's the primary (e.g. rollout→gemini
    # when gemini is off) or a cross-check (refactor→codex) — is no longer
    # refused or stripped. Routing proceeds identically; the spawn layer backs
    # the unavailable role with claude. We only annotate the reason so Lead can
    # tell the user a claude substitute is coming.
    subs = [r for r in ([primary] + (cross_check or [])) if r in disabled]
    if subs:
        reason = f"{reason}; " + ", ".join(_sub_note(r) for r in subs)

    return RoutingAction(
        kind=ActionKind.PROPOSE,
        role=primary,
        roles=routing.get("roles"),
        task_hint=msg,
        cross_check=cross_check,
        reason=reason,
        mixed=is_mixed,
        sequence=routing.get("sequence"),
        mode=routing.get("mode"),
    )


def classify(user_message: str, context: dict | None = None) -> RoutingAction:
    """Classify routing and attach an advisory pane/subagent mode suggestion and scope budget (#585)."""
    action = _classify_core(user_message, context)
    action.suggested_mode, action.mode_reason = suggest_assign_mode(user_message)
    try:
        from . import decide

        # `decide.scope` == `task_scope.classify` with the engine off (default),
        # and never blocks the Qt main thread when it is on — see decide.py.
        scope_dec = decide.scope(user_message)
        action.scope = scope_dec.scope
        action.scope_reason = scope_dec.reason
    except Exception:
        pass
    return action


# ─────────────────────────────────────────────────────────────────────
# #512 "auto" team-preset advisory. Deliberately reuses classify()'s
# EXISTING role-count/kind signal rather than building a smarter scope
# classifier (out of scope for #512 — see its issue body) — just enough for
# the Lead to print one line before starting, per the acceptance examples:
# a bare typo/question fix -> ทำเอง (Lead alone); an N-role feature -> เต็ม.
# ─────────────────────────────────────────────────────────────────────


def suggest_team_size(user_message: str, context: dict | None = None) -> tuple[str, str]:
    """Advisory team-preset suggestion for preset == "auto" (#512 item 5).

    Returns ``(preset_id, reason)`` — ``preset_id`` is one of "solo-lead" /
    "pair" / "full" (never "custom"/"auto"). Purely advisory: the Lead prints
    the one-liner and proceeds: nothing here enforces anything (only a fixed
    project preset does, via `team_preset.can_spawn`).
    """
    action = classify(user_message, context)
    if action.kind in (
        ActionKind.INFORMATIONAL,
        ActionKind.EXPLAIN_SYSTEM,
        ActionKind.GENERATE_GUIDE_HTML,
        ActionKind.ASK_CLARIFY,
    ):
        return "solo-lead", "ไม่ใช่งาน dev handoff (คำถาม/อธิบาย/เอกสาร) — ทำเองพอ"
    if action.kind == ActionKind.FIRE_ONESHOT:
        return "solo-lead", "งาน one-shot (codex/gemini ไม่ spawn pane) — ไม่ต้องเปิดทีม"
    if action.roles and len(action.roles) >= 2:
        return "full", f"หลาย role ทำงานพร้อมกัน ({', '.join(action.roles)}) — ต้องทีมเต็ม"
    if action.sequence and len(action.sequence) >= 2:
        return "full", f"หลาย role ต่อกันตามลำดับ ({', '.join(action.sequence)}) — ต้องทีมเต็ม"
    if action.mixed:
        return "full", "มีทั้งคำถามและงานจริงปนกัน — เปิดทีมเผื่อ scope ขยาย"
    if action.role:
        return "solo-lead", f"งานเดี่ยว scope ชัด ({action.role}) — ทำเองได้ ไม่ต้อง spawn"
    return "full", "จำแนก scope ไม่ได้ชัดเจน — เปิดทีมไว้ก่อนเพื่อความปลอดภัย"


# ── Fix loop ceiling re-exports (#585 round 3) ───────────────────────────────


# #585: the fix-loop ceiling lives in `task_scope` (stdlib-only leaf) and is
# re-exported here because Lead-side routing already imports this module — the
# SAME objects, not copies (tests/test_fix_loop_ceiling.py pins that).
from .task_scope import MAX_FIX_LOOP_ATTEMPTS as MAX_FIX_LOOP_ATTEMPTS  # noqa: E402
from .task_scope import FixLoopDecision as FixLoopDecision  # noqa: E402
from .task_scope import FixLoopTracker as FixLoopTracker  # noqa: E402
from .task_scope import check_fix_loop_ceiling as check_fix_loop_ceiling  # noqa: E402
