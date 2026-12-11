"""Task scope budget & tier classifier (#585).

Classifies a task into one of three budget tiers:
- "deep": high risk or broad blast radius (schema, migration, auth, security,
  tokens, crypto, payments, dependencies, lockfiles, infra, CI/CD, cross-module
  refactor, project-wide rename). Wins over all other signals.
- "tiny": small, low-risk changes ("แค่", "นิดเดียว", "1 บรรทัด", "5 บรรทัด",
  one-line, typo, tweak, wording, label, copy, color, padding, margin,
  spacing, single config value, change text) or targeting a single pinpointed
  file/location without deep signals.
- "normal": default tier for everything else.

Pure stdlib-only leaf module (no PyQt, no config, no orchestrator imports)
to satisfy architectural contracts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SCOPE_TIERS: tuple[str, ...] = ("tiny", "normal", "deep")
TIER_ORDER: dict[str, int] = {"tiny": 0, "normal": 1, "deep": 2}


@dataclass(frozen=True)
class ScopeDecision:
    """Outcome of task scope classification."""

    scope: str  # "tiny" | "normal" | "deep"
    reason: str


# ── Deep patterns (win over every other signal) ──────────────────────────────
# Note: Thai keywords do not use \b because Python regex treats adjacent Thai
# characters as \w (no word boundary between Thai words).
_DEEP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("schema", re.compile(r"\b(?:schemas?|prisma)\b|สคีมา", re.I)),
    (
        "migration",
        re.compile(
            r"\b(?:migrations?|migrate|migrating)\b|ไมเกรต|ไมเกรชัน",
            re.I,
        ),
    ),
    (
        "auth",
        re.compile(
            r"\b(?:auth|authentication|authorization|oauth|jwt|login|logout|signin|signup"
            r"|passwords?|permission|privilege|otp|2fa|mfa|rate[\s_-]?limit)\b"
            r"|(?:bypass|skip|disable|remove)\s*(?:verif|valid|signature|sanitiz|auth|check)"
            r"|(?:verif|valid|signature|sanitiz|auth|check).*(?:bypass|skip|disable|remove)"
            r"|(?:admin|role|session)[\s\-_]*(?:permission|access|based|privilege|panel|timeout|expiry|cookie|hijack|fixation)"
            r"|(?:permission|access|based|privilege|panel|timeout|expiry|cookie|hijack|fixation)[\s\-_]*(?:admin|role|session)"
            r"|สิทธิ์|ล็อกอิน|ยืนยันตัวตน|ระบบสมาชิก|รหัสผ่าน",
            re.I,
        ),
    ),
    (
        "security",
        re.compile(
            r"\b(?:security|vulnerabilit(?:y|ies)|cve|xss|csrf|sanitize|sanitization|exploit)\b"
            r"|ความปลอดภัย|ช่องโหว่",
            re.I,
        ),
    ),
    (
        "token",
        re.compile(
            r"\b(?:api[_-]?keys?|secret[_-]?keys?|bearer)\b"
            r"|(?:หมุน|rotate)\s*(?:token|secret|key|api|คีย์)"
            r"|(?:api|auth|access|refresh|secret)[_-]?tokens?"
            r"|หมุน.*(?:token|secret)",
            re.I,
        ),
    ),
    (
        "crypto",
        re.compile(
            r"\b(?:crypto|cryptography|encryption|decryption|encrypt|decrypt|cipher|bcrypt|argon2)\b"
            r"|เข้ารหัส|ถอดรหัส",
            re.I,
        ),
    ),
    (
        "payment",
        re.compile(
            r"\b(?:payments?|stripe|paypal|billing|invoices?|checkout[_-]?sessions?)\b"
            r"|จ่ายเงิน|ชำระเงิน",
            re.I,
        ),
    ),
    # #1094: money moving, stored tables and data removal. A bare "wallet" or
    # UI "ตาราง" is not enough; the wording has to say what happens to it.
    (
        "money",
        re.compile(
            r"(?:ตัด|หัก|เติม|โอน|คืน|ถอน|ยอด)เงิน|ค่าธรรมเนียม"
            r"|\b(?:refunds?|debit|withdraw(?:al)?|top[\s-]?up|payouts?)\b"
            r"|\bwallet\s+(?:balance|transactions?)\b|\bcharge\s+(?:the\s+)?(?:card|customer)",
            re.I,
        ),
    ),
    (
        "db-table",
        re.compile(
            r"โครงสร้าง(?:ของ)?ตาราง|คอลัมน์(?:ใน|ของ)?\s*ตาราง|ฐานข้อมูล"
            r"|\b(?:add|drop|alter|rename)\s+(?:a\s+|the\s+)?columns?\b"
            r"|\b(?:alter|drop|truncate)\s+table\b|\b(?:database|db)\s+tables?\b",
            re.I,
        ),
    ),
    (
        "data-delete",
        re.compile(
            r"ลบ(?:ทิ้ง)?\s*(?:ข้อมูล|บัญชี|ประวัติ|เรคคอร์ด)|ล้างข้อมูล"
            r"|\b(?:delete|purge|wipe|erase)\s+(?:\w+\s+){0,3}?"
            r"(?:data(?!\s*-?\s*attr)|records?|rows?|users?|customers?|accounts?|database)\b",
            re.I,
        ),
    ),
    (
        "dependency",
        re.compile(
            r"\b(?:dependenc(?:y|ies)|package\.json|requirements\.txt|pyproject\.toml|go\.mod|cargo\.toml|podfile|gemfile)\b"
            r"|(?:npm|pnpm|yarn|bun)\s+(?:install|add|i)\b|pip3?\s+install\b|(?:อัป|อัปเดต|อัปเกรด)\s*(?:dep|dependenc(?:y|ies))",
            re.I,
        ),
    ),
    (
        "lockfile",
        re.compile(
            r"\b(?:lockfiles?|package-lock\.json|pnpm-lock\.yaml|yarn\.lock|uv\.lock|poetry\.lock|bun\.lock)\b",
            re.I,
        ),
    ),
    (
        "infra",
        re.compile(
            r"\b(?:infra|infrastructure|terraform|k8s|kubernetes|cluster)\b|อินฟรา",
            re.I,
        ),
    ),
    (
        "deploy",
        re.compile(
            r"\b(?:deploy|deployment|deploying|เดพลอย)\b.*(?:prod|production|staging|ขึ้น)"
            r"|(?:deploy|เดพลอย)\s+ขึ้น\s*(?:prod|production|staging)"
            r"|(?:deploy\s+to|ขึ้น)\s*(?:prod|production|staging)",
            re.I,
        ),
    ),
    (
        "ci",
        re.compile(
            r"\.github/(?:workflows|actions)|\b(?:gitlab[_-]?ci)\b"
            r"|(?:แก้|setup|config|สร้าง).*(?:ci|cd|github[_-]?actions|workflows?|pipelines?)",
            re.I,
        ),
    ),
    (
        "refactor_cross_module",
        re.compile(
            r"(?:refactor.*(?:ข้าม|across|both|all)|ข้าม\s*โมดูล|cross[_-]?module)",
            re.I,
        ),
    ),
    (
        "rename_project_wide",
        re.compile(
            r"(?:rename.*(?:ทั้ง|all|whole|across)|(?:เปลี่ยนชื่อ|แก้ชื่อ).*(?:ทั้งโปรเจค|ทั้งระบบ))",
            re.I,
        ),
    ),
    (
        "rewrite_major",
        re.compile(
            r"(?:rewrite|เขียนใหม่|รื้อ).*(?:ทั้งไฟล์|ทั้งระบบ|ทั้งโปรเจค|ใหม่ทั้งไฟล์)"
            r"|(?:ทั้งไฟล์|ทั้งระบบ|ทั้งโปรเจค).*(?:rewrite|เขียนใหม่|รื้อ)"
            r"|(?:rewrite|เขียนใหม่|รื้อ)\s+[\w./\\-]+\s*(?:ใหม่|ทั้ง)",
            re.I,
        ),
    ),
)

# Verbs / scopes that strictly forbid tiny tier (#585 round 2)
_FORBIDDEN_TINY_RE = re.compile(
    r"\b(?:rewrite|refactor|redesign)\b"
    r"|เขียนใหม่|ทำใหม่|ย้าย|แยก|รวม|ออกแบบใหม่|ทั้งไฟล์|ทั้งระบบ|ทั้งโปรเจค",
    re.I,
)

# ── Tiny patterns (checked when no deep signals match) ───────────────────────
_TINY_KEYWORD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "explicit_small",
        # (#681) `แค่` inside a negation/comparison is the OPPOSITE claim —
        # "ทดสอบเฉพาะ... ไม่ใช่แค่..." classified a backup-restore drill as
        # tiny on prod. Thai has no word boundaries, so each preceding-word
        # exclusion is its own fixed-width lookbehind: ไม่ใช่แค่ / ไม่ได้แค่ /
        # ไม่แค่ / มากกว่าแค่ ("more than just") / ห้ามแค่ ("must not only").
        # (#685) `แค่` in Thai more often means "only/just <this thing>"
        # ("เอาแค่ตัวกงล้อมาใช้" = take only the wheel part) than "the work is
        # small" — a 400-line new component was sized tiny off that word. It
        # now counts only when tied to the WORK: directly before a small-edit
        # verb (แค่เปลี่ยน/แค่แก้…) or directly after one (แก้แค่/ปรับแค่…),
        # or as an explicit "งานเล็ก" claim.
        re.compile(
            r"(?<!ไม่ใช่)(?<!ไม่ได้)(?<!ไม่)(?<!กว่า)(?<!ห้าม)"
            r"แค่(?=(?:จะ)?(?:แก้|เปลี่ยน|ปรับ|เพิ่ม|ลบ|อัป|ใส่|เติม|ซ่อน|สลับ))"
            r"|(?:แก้|เปลี่ยน|ปรับ|เพิ่ม|ลบ|อัปเดต)\s*แค่"
            r"|งานเล็ก|นิดเดียว|เล็กน้อย|นิดๆ\s*หน่อยๆ",
            re.I,
        ),
    ),
    (
        "line_budget",
        # (#685) a bare number+บรรทัด is often DATA description, not a work
        # budget — "ระวังเคส 2 บรรทัด (wedgeLines คืน 2 ค่า)" sized a task
        # tiny. Only budget-shaped phrasings count now: bounded (ไม่เกิน/แค่/
        # at most), verb-attached (แก้ 2 บรรทัด), or suffixed (2 บรรทัดก็พอ).
        re.compile(
            r"(?:ไม่เกิน|ไม่ให้เกิน|เพียง|แค่|ประมาณ|no more than|at most|under|within|<=?|≤)\s*[1-5]\s*(?:บรรทัด|lines?\b)"
            r"|(?:แก้|เปลี่ยน|ปรับ|เพิ่ม|ลบ|เติม)\s*[1-5]\s*บรรทัด"
            r"|[1-5]\s*บรรทัด(?:ก็พอ|พอ|จบ|เท่านั้น)"
            r"|\b[1-5][\s_-]*lines?\s+(?:change|fix|edit|diff)"
            r"|\bone[_-]?line\b|\bsingle[_-]?line\b",
            re.I,
        ),
    ),
    (
        "typo_wording",
        re.compile(
            r"\b(?:typos?|labels?)\b"
            r"|(?:แก้|เปลี่ยน|fix|change|update)\s*(?:the\s+)?(?:copy|wordings?|ข้อความ)"
            r"|แก้คำผิด|คำผิด|เปลี่ยนข้อความ|แก้ข้อความ",
            re.I,
        ),
    ),
    (
        "styling_tweak",
        re.compile(
            r"\b(?:tweaks?|colors?|colours?|paddings?|margins?|spacings?)\b|แก้สี|สี\s+|เป็นสี|padding|margin|spacing",
            re.I,
        ),
    ),
    (
        "single_config",
        re.compile(
            r"ค่า\s*config\s*ตัวเดียว|\bsingle\s*config\b|\bone\s*config\b",
            re.I,
        ),
    ),
    (
        "pinpoint_spot",
        re.compile(
            r"[1-3]\s*จุด|จุดเดียว|\bsingle\s*spot\b",
            re.I,
        ),
    ),
)


# ── Budget block prose ───────────────────────────────────────────────────────
BUDGET_BLOCKS: dict[str, str] = {
    "tiny": (
        "งานขนาดเล็ก — ห้ามเขียนไฟล์เทสใหม่ · ห้ามรัน test suite หรือ takkub qa-gate · "
        "ห้าม refactor/จัดระเบียบนอกโจทย์ · ทดสอบแค่ว่าสิ่งที่แก้ทำงานจริง 1 อย่าง · เสร็จแล้ว takkub done ทันที "
        "· ถ้าลงมือแล้วพบว่างานใหญ่กว่าที่ประเมิน ให้ takkub progress บอก Lead ก่อน อย่าขยายเอง"
    ),
    "normal": (
        "ทดสอบของจริงว่าสิ่งที่แก้ทำงานถูก (รันจริง/เปิดดูจริง/เรียกฟังก์ชันจริง) — "
        "**ไม่ต้องเขียนไฟล์เทสใหม่** · ถ้าไฟล์ที่แตะมีเทสอยู่แล้ว ให้รัน targeted เฉพาะไฟล์นั้น"
    ),
    "deep": (
        "ทดสอบของจริง + เขียนเทสกันถอยเฉพาะ logic ที่เสี่ยงจริง "
        "(schema/auth/trust boundary/สิ่งที่พลาดแล้วแพง) ไม่ใช่ทุกบรรทัดที่แตะ"
    ),
}


def budget_block(scope: str) -> str:
    """Return the Thai prose budget block for *scope*."""
    norm = (scope or "normal").strip().lower()
    return BUDGET_BLOCKS.get(norm, BUDGET_BLOCKS["normal"])


# #739: label of the budget section, which now TRAILS the task body. The block
# used to be the task's first line — every normal-scope task then opened with
# the same "test for real, no new test files" sentence, and a resumed pane read
# a new implementation task as a rerun of the test-only task it had just done.
BUDGET_TRAILER_HEADER = "------ ขอบเขตการทดสอบ (scope) ------"


def strip_budget(task_text: str) -> str:
    """Return *task_text* without its system-injected budget block (#585).

    The budget block is scaffolding the orchestrator adds, not task content,
    so any length/threshold decision about the task itself must measure the body
    (see `orchestrator_text._task_handoff_pointer`: a ~300-char budget block used
    to push every short task over TASK_HANDOFF_THRESHOLD, turning a direct paste
    into a read-this-file pointer — an extra hop and extra tokens per assign).

    #739: the labelled trailer `inject_budget` now writes is removed wherever it
    sits (delivery hints are appended after it); a leading block — task text
    persisted before the move — is still stripped too.
    """
    text = task_text or ""
    for block in BUDGET_BLOCKS.values():
        if text.startswith(block):
            return text[len(block) :].lstrip(chr(13) + chr(10))
        trailer = f"\n\n{BUDGET_TRAILER_HEADER}\n{block}"
        if trailer in text:
            head, _, tail = text.partition(trailer)
            return head + tail
    return text


def inject_budget(task_text: str, scope: str) -> str:
    """Append budget_block(scope) after task_text's body if not already present.

    #739: after, not before — Lead's own task must be the first thing a pane
    reads; the budget is a trailing scope note under `BUDGET_TRAILER_HEADER`."""
    block = budget_block(scope)
    text = task_text or ""
    # Check if this exact block or any scope budget marker is already present
    if (
        block in text
        or "ห้ามเขียนไฟล์เทสใหม่" in text
        or "**ไม่ต้องเขียนไฟล์เทสใหม่**" in text
        or "เขียนเทสกันถอยเฉพาะ logic ที่เสี่ยงจริง" in text
    ):
        return text
    if not text.strip():
        return block
    return f"{text}\n\n{BUDGET_TRAILER_HEADER}\n{block}"


# ── Section-aware signal region (#602) ───────────────────────────────────────
# A classifier that keyword-matches the *whole* task text treats words that are
# merely mentioned (context/facts headings, variable & file names in backticks,
# text after a prohibition like "ห้าม") as if the task will touch them. That
# over-classifies plain UI/report/e2e/nginx fixes into "deep". Signals are
# therefore read from the region describing what the task will DO, not from
# everything the text happens to mention.
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
_CONTEXT_HEADING_WORDS: frozenset[str] = frozenset(
    {
        "ข้อเท็จจริง",
        "หลักฐาน",
        "อาการ",
        "บริบท",
        "สาเหตุ",
        "สถานะปัจจุบัน",
        "ข้อมูลเดิม",
        "context",
        "contexts",
        "background",
        "backgrounds",
        "fact",
        "facts",
        "evidence",
        "symptom",
        "symptoms",
        "repro",
        "reproduction",
        "cause",
        "current",
    }
)
# Thai words must not use \b (Python regex treats adjacent Thai chars as \w,
# so there is no boundary between Thai words — same note as _DEEP_PATTERNS).
_FORBIDDEN_TAIL_RE = re.compile(r"ห้าม|ไม่ต้อง|อย่า|\b(?:never|don['’]t)\b", re.I)
_FENCED_RE = re.compile(r"```.*?```", re.DOTALL)
_BACKTICK_RE = re.compile(r"`[^`]*`")


def _heading_is_context(line: str) -> bool:
    """True if *line* is a markdown heading whose first word is a context/facts label."""
    m = _HEADING_RE.match(line)
    if not m:
        return False
    head = line[m.end() :].lstrip(chr(35)).strip().split(None, 1)[0]
    return head.rstrip(":：").lower() in _CONTEXT_HEADING_WORDS


def _action_region(task_text: str) -> str:
    """Return the part of *task_text* describing what the task will do.

    Body lines under a known context/facts heading (ข้อเท็จจริง, หลักฐาน, อาการ,
    บริบท, ...) are a mention, not an action — a deep keyword there does not
    count (#602). Everything else (ทำ/TODO/checklist/prose) is the action region.
    """
    out: list[str] = []
    in_context = False
    for line in (task_text or "").split("\n"):
        # Only headings leave/enter a context block; bare lines inside one stay put.
        if _HEADING_RE.match(line):
            in_context = _heading_is_context(line)
        if in_context:
            continue
        out.append(line)
    return "\n".join(out)


#: #650: tokens that name a thing rather than describe an action — a path or
#: slug ("pricing/toggle-billing", "blocks/auth"), an attribute pair
#: ("role=menu", 'rel="preconnect"'), or a dotted/snake identifier
#: ("entry.dependencies", "toggle_billing"). Scope signals inside these are
#: the name of the code being touched, never a statement that the task
#: touches auth or payments.
_IDENTIFIER_RE = re.compile(
    # an attribute pair: role=menu, rel="preconnect"
    r"""[A-Za-z0-9_-]+\s*=\s*(?:"[^"]*"|'[^']*'|[A-Za-z0-9_.:-]+)"""
    # a slug path with NO dot in it: pricing/toggle-billing, blocks/auth.
    # Anything carrying an extension (pnpm-lock.yaml, .github/workflows/ci.yml)
    # is deliberately left alone — there the FILE is the deep signal.
    r"""|(?<![.\w-])[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)+(?![\w-]*\.)"""
    # a schema field shown with its literal value: dependencies: []
    r"""|[A-Za-z0-9_-]+\s*:\s*(?:\[[^\]\n]{0,60}\]|\{[^}\n]{0,60}\})"""
)


def _clean_analysis(text: str) -> str:
    """Strip references/prohibitions so deep keywords don't count by mention.

    - drop fenced code and inline backtick contents (variable/file names in
      backticks are references, not actions),
    - drop identifier-shaped tokens: slash paths, attribute pairs, dotted and
      snake/kebab names (#650 — a component library with no auth or payments
      anywhere kept being sized `deep` off the NAMES of its blocks:
      "pricing/toggle-billing" read as payment, the block category "auth" as
      auth, the ARIA attribute `role=menu` as "panel role", and the
      `dependencies` field of a registry schema as a dependency change),
    - cut the tail of each line from the first "ห้าม/ไม่ต้อง/อย่า/never/don't"
      (a prohibition is a boundary, not an action).
    """
    text = _FENCED_RE.sub(" ", text or "")
    text = _BACKTICK_RE.sub(" ", text)
    text = _IDENTIFIER_RE.sub(" ", text)
    lines: list[str] = []
    for line in text.split("\n"):
        m = _FORBIDDEN_TAIL_RE.search(line)
        if m:
            line = line[: m.start()]
        lines.append(line)
    return "\n".join(lines)


# ── Read-only / investigate-only intent (#670) ───────────────────────────────
# An explicit "this task writes nothing" declaration — "read-only",
# "ห้ามแก้โค้ด", "อ่านอย่างเดียว", ... Searched on the RAW text (before
# `_clean_analysis` cuts prohibition tails), because the declaration usually
# IS a prohibition. Deliberately narrow:
# - a commit-only ban ("ห้าม commit") does NOT count — worktree tasks say
#   "ห้าม commit เอง รอ Lead" while still editing code;
# - file-scoped bans ("ห้ามแก้ไฟล์ config", "ห้ามแก้ไฟล์อื่น") do NOT count —
#   only the blanket code ban (ห้าม/ไม่/ไม่ต้อง + แก้โค้ด) qualifies, since a
#   code ban is blanket by nature while a file ban is usually a boundary
#   inside a task that DOES write.
_READ_ONLY_INTENT_RE = re.compile(
    r"read[\s_-]?only|investigate[\s_-]?only"
    r"|\bno\s+code\s+changes?\b"
    r"|(?:ห้าม|ไม่|ไม่ต้อง)แก้(?:โค้ด|code)"
    r"|อ่านอย่างเดียว|ดูอย่างเดียว|ตรวจ(?:สอบ)?อย่างเดียว",
    re.I,
)

# #670 item 2: verbs that mark a deep keyword as something the task will READ
# (query the schema, ดู schema) versus MODIFY (แก้ schema, migrate). A deep
# keyword only loses its unconditional escalation when its own line reads as a
# read action — a read verb appears before it on the line and no write verb
# appears anywhere on that line.
_READ_VERB_RE = re.compile(
    r"\b(?:query|select|list|view|show|inspect|read|check|compare|audit)\b"
    r"|ดู|อ่าน|เช็ค|ตรวจ|เทียบ|แสดง",
    re.I,
)
_WRITE_VERB_RE = re.compile(
    r"\b(?:migrate|alter|drop|update|insert|delete|create|add|modify|change|write|fix)\b"
    r"|แก้|เพิ่ม|ลบ|สร้าง|เปลี่ยน|ปรับ|ย้าย|เขียน|รื้อ|อัปเดต",
    re.I,
)


# (#685 case 3) A deep keyword inside an ACCESS instruction — a sentence
# telling the reader how to reach/view the thing ("หน้ากงล้ออยู่ในหน้า
# โปรโมชั่น ต้องล็อกอินสมาชิกก่อน") — describes navigation, not work on the
# auth system. Two shapes count, and only on lines with no write verb:
#   - precondition: ต้อง/ให้ … ก่อน spanning the keyword
#   - navigation verb on the same line (เข้าไปดู/เปิดหน้า/ไปที่หน้า/to view)
_ACCESS_PRECOND_RE = re.compile(r"(?:ต้อง|ให้)[^\n]{0,50}?ก่อน", re.I)
_ACCESS_VERB_RE = re.compile(
    r"เข้า(?:ไป)?(?:ดู|ทดสอบ|เช็ค|หน้า)|เปิดหน้า|ไปที่หน้า|กดเข้า|วิธีเข้า"
    r"|to\s+(?:view|see|reach|access)\b|open\s+the\s+page",
    re.I,
)


def _deep_matches_all_access_context(analyzed: str) -> bool:
    """True when EVERY deep-pattern match in *analyzed* sits in an access
    instruction: its line has no write verb, and either a ต้อง…ก่อน
    precondition covers the match or a navigation verb shares the line. One
    work-context occurrence keeps deep authority."""
    saw_any = False
    for line in analyzed.split("\n"):
        for _name, pattern in _DEEP_PATTERNS:
            for m in pattern.finditer(line):
                saw_any = True
                if _WRITE_VERB_RE.search(line):
                    return False
                covered = any(
                    pm.start() <= m.start() and m.end() <= pm.end() + 10
                    for pm in _ACCESS_PRECOND_RE.finditer(line)
                )
                if not covered and not _ACCESS_VERB_RE.search(line):
                    return False
    return saw_any


def _deep_matches_all_read_context(analyzed: str) -> bool:
    """True when EVERY deep-pattern match in *analyzed* sits in a read
    context: its line has a read verb before the match and no write verb at
    all. One write-context (or verb-less) occurrence keeps deep authority —
    conservative on purpose: "ดู schema แล้วแก้ mapping" still sizes deep."""
    saw_any = False
    for line in analyzed.split("\n"):
        for _name, pattern in _DEEP_PATTERNS:
            for m in pattern.finditer(line):
                saw_any = True
                if _WRITE_VERB_RE.search(line):
                    return False
                if not _READ_VERB_RE.search(line[: m.start()]):
                    return False
    return saw_any


# ── Explicit scope marker (#620) ──────────────────────────────────────────────
# A task's first line sometimes already states its own tier ("scope=deep",
# "scope: tiny", or a bare "(deep)"/"(scope normal)" aside in a heading) —
# that is Lead's own explicit call, made with full knowledge of the work,
# and must win over every keyword-derived signal below it, deep-category
# detection included. Restricted to the first line only so a later mention
# of the word "scope" in prose (e.g. "scope of this change") never matches.
_SCOPE_MARKER_RE = re.compile(
    r"\bscope\s*[:=]\s*(tiny|normal|deep)\b"
    r"|\(\s*(?:scope\s+)?(tiny|normal|deep)\s*\)",
    re.I,
)


def _explicit_scope_marker(text: str) -> str | None:
    """Return the tier named by an explicit scope marker on *text*'s first
    line, or None if there isn't one."""
    first_line = (text or "").split("\n", 1)[0]
    m = _SCOPE_MARKER_RE.search(first_line)
    if not m:
        # #1094: Lead writing "tiny" in the headline is the same call, unless
        # the task names a real risk category.
        if _BARE_TINY_RE.search(first_line) and not has_risk_evidence(text):
            return "tiny"
        return None
    tier = (m.group(1) or m.group(2) or "").lower()
    return tier if tier in SCOPE_TIERS else None


# A label at the start (after ids/tags) or end of the headline, never a word
# inside a sentence ("this is not a tiny change").
_BARE_TINY_RE = re.compile(
    r"^\W*(?:\[[^\]]*\]\s*|[A-Z]{0,3}#?\d+\s+)*[\[(]?tiny(?![\w-])"
    r"|(?:[\[(:：—–|-]\s*)tiny\s*[\])]?\s*$",
    re.I,
)
# Moving or losing stored data, worded in ways the category table misses.
_DATA_RISK_RE = re.compile(
    r"ข้อมูล(?:ต้อง)?(?:ไม่)?หาย|data\s*loss|ย้าย\s*(?:ข้อมูล|storage|database|ฐานข้อมูล|db\b)",
    re.I,
)


def has_risk_evidence(text: str) -> bool:
    """True when the task text names a deep category it would act on (not one
    only quoted, referenced or forbidden) — the proof `deep` needs (#1094)."""
    cleaned = _clean_analysis(text or "")
    return bool(_deep_categories(cleaned)[0]) or bool(_DATA_RISK_RE.search(text or ""))


def _near(text: str, m: re.Match[str], radius: int = 22) -> str:
    """~1 phrase of context around match *m* in *text*, for reason lines —
    (#685 item 4) the ack must show WHERE a trigger fired so a wrong guess is
    checkable at a glance."""
    lo, hi = max(0, m.start() - radius), min(len(text), m.end() + radius)
    snippet = " ".join(text[lo:hi].split())
    prefix = "…" if lo > 0 else ""
    suffix = "…" if hi < len(text) else ""
    return f"{prefix}{snippet}{suffix}"


# #1094: money WORDS that are the thing a screen shows ("ปรับสียอดเงิน",
# "label on the refund button") are not money logic. A UI word elsewhere in the
# task proves nothing: "เติมเงินแล้วยอดไม่ขึ้น แก้ข้อความ error" is a money bug.
_SHOWN_BEFORE_RE = re.compile(
    r"(?:สี|ขนาด(?:ตัวอักษร)?|จัดวาง|จัดตำแหน่ง|ฟอนต์|ไอคอน|ข้อความ|ป้าย|คำผิด"
    r"|\b(?:css|colou?rs?|icons?|labels?|wordings?|fonts?|align(?:ment)?|paddings?|margins?|spacings?))"
    r"(?:\s|ของ|ตัวเลข|ปุ่ม|ป้าย|หัวข้อ|ช่อง|บน|ใน|\b(?:of|on|in|for|the|an?)\b)*$",
    re.I,
)
_SHOWN_AFTER_RE = re.compile(
    r"(?:\s*(?:button|screen))?\s*(?:labels?|icons?|text|colou?rs?|fonts?|titles?|wordings?)\b"
    r"|\s*(?:ให้)?\s*(?:ชิดขวา|ชิดซ้าย|อยู่กึ่งกลาง|กึ่งกลาง|เป็นสี)",
    re.I,
)
# Any of these in the same task and the risky side wins, whatever the UI words say.
_MONEY_LOGIC_RE = re.compile(
    r"คำนวณ|สูตร|ยอดรวม|ปัดเศษ|ส่วนลด|ภาษี|ตาราง|ฐานข้อมูล|บันทึก|ลบ|ธุรกรรม|ยอดคงเหลือ"
    r"|(?<!คำ)ผิด|ไม่ตรง|ซ้ำ|บั๊ก|ระบบ|ฟีเจอร์"
    r"|\b(?:logic|calculat\w*|formulas?|totals?|round(?:ing)?|discounts?|tax(?:es)?|vat|tables?"
    r"|quer(?:y|ies)|api|endpoints?|sav(?:e|es|ed|ing)|records?|delet\w*|remov\w*|bug|server"
    r"|backend|database|db|schema|webhook|gateway|stripe|paypal|transactions?|balance|handler"
    r"|validat\w*|implement|feature)\b",
    re.I,
)
_MONEY_CATEGORIES = frozenset({"money", "payment"})


def _money_only_shown(text: str) -> bool:
    """True when there is no logic signal and every money word is a displayed object."""
    if _MONEY_LOGIC_RE.search(text):
        return False
    return all(
        _SHOWN_BEFORE_RE.search(text[: m.start()]) or _SHOWN_AFTER_RE.match(text, m.end())
        for name, pattern in _DEEP_PATTERNS
        if name in _MONEY_CATEGORIES
        for m in pattern.finditer(text)
    )


def _deep_categories(text: str) -> tuple[set[str], tuple[str, str] | None]:
    """Return `(set of matched deep category names, first (name, sample))`."""
    shown_only = _money_only_shown(text)
    names: set[str] = set()
    first: tuple[str, str] | None = None
    for signal_name, pattern in _DEEP_PATTERNS:
        if shown_only and signal_name in _MONEY_CATEGORIES:
            continue
        m = pattern.search(text)
        if m:
            names.add(signal_name)
            if first is None:
                # #650: a pattern with a `.*` arm can span a whole sentence,
                # and the reason line then quoted ~100 chars of prose with no
                # way to tell WHICH word matched. Keep the evidence short.
                sample = " ".join(m.group(0).split())
                if len(sample) > 60:
                    sample = sample[:57] + "…"
                first = (signal_name, sample)
    return names, first


def classify(task_text: str) -> ScopeDecision:
    """Classify *task_text* into a ScopeDecision ("tiny" | "normal" | "deep").

    Precedence (#602, weighted per #670):
      1. deep signal inside the *action region* (what the task says it will
         do/fix, excluding context/facts headings, backtick references, and
         text after "ห้าม/ไม่ต้อง/อย่า/never/don't") -> deep, UNLESS (#670)
         the task declares itself read-only (a keyword can't make a task
         that writes nothing "deep"), or an explicit small-size signal
         competes AND every deep keyword sits in a read context (query/ดู,
         not แก้/migrate). If only >= 2 *distinct* deep categories exist
         anywhere in the cleaned text, that is also deep (multi-risk task
         even if phrased in passing) — same read-only exemption.
      2. tiny signals match explicit user size limits (unless forbidden
         verbs match); a read-only task never sizes tiny off a bare "แค่"
         (#670's reverse miss — a 12-minute prod audit sized tiny) — it
         stays normal.
      3. normal is the fallback for everything else
    Every decision that had competing signals names them in the reason
    instead of only the winner (#670 item 4).
    """
    text = strip_budget((task_text or "").strip())
    if not text:
        return ScopeDecision("normal", "ข้อความเปล่า (default tier)")

    marker = _explicit_scope_marker(text)
    if marker:
        return ScopeDecision(marker, f"ตาม scope={marker} ในข้อความ")

    analyzed = _clean_analysis(_action_region(text))
    full_analyzed = _clean_analysis(text)

    # #670: opposing size/intent signals, collected up front so every branch
    # below can weigh (and name) them.
    read_only = _READ_ONLY_INTENT_RE.search(text)
    small_match = None
    small_name = ""
    if not _FORBIDDEN_TINY_RE.search(analyzed):
        for signal_name, pattern in _TINY_KEYWORD_PATTERNS:
            m = pattern.search(analyzed)
            if m:
                small_match, small_name = m, signal_name
                break

    def _competing() -> str:
        parts = []
        if read_only:
            parts.append(f"read-only intent ('{read_only.group(0).strip()}')")
        if small_match:
            parts.append(f"ขนาดเล็ก '{small_match.group(0).strip()}' ({small_name})")
        return " + ".join(parts)

    # 1. Deep check — action-region signals win; >= 2 distinct categories anywhere also count.
    action_cats, action_first = _deep_categories(analyzed)
    if action_cats:
        name, sample = action_first or ("deep", "")
        if read_only:
            return ScopeDecision(
                "normal",
                f"signal deep '{sample}' ({name}) แพ้ {_competing()} — "
                "งานประกาศห้ามเขียน/read-only: keyword deep เป็นสิ่งที่จะไปอ่าน ไม่ escalate",
            )
        if _deep_matches_all_access_context(analyzed):
            reason = (
                f"งานทั่วไป — signal deep '{sample}' ({name}) อยู่ในประโยคบอกวิธีเข้าถึง/"
                "เงื่อนไขการเข้าดู (ต้อง…ก่อน / เข้าไปดู) ไม่ใช่สิ่งที่สั่งทำ — ไม่ escalate"
            )
            if small_match:
                reason += f" · signal ที่แข่ง: {_competing()}"
            return ScopeDecision("normal", reason)
        if small_match and _deep_matches_all_read_context(analyzed):
            return ScopeDecision(
                "normal",
                f"signal deep '{sample}' ({name}) อยู่ในบริบทอ่าน (query/ดู ไม่ใช่แก้) "
                f"และแข่งกับ {_competing()} — จัด normal",
            )
        reason = f"ตรวจพบ signal deep: '{sample}' ({name}) ในส่วนที่ต้องทำ"
        reason += f" — ชนะ signal ที่แข่ง: {_competing()}" if small_match else " — ชนะทุก signal"
        return ScopeDecision("deep", reason)

    full_cats, full_first = _deep_categories(full_analyzed)
    if len(full_cats) >= 2:
        names = ", ".join(sorted(full_cats))
        if read_only:
            return ScopeDecision(
                "normal",
                f"พบ {len(full_cats)} signal deep ต่างหมวด ({names}) แต่แพ้ {_competing()} — "
                "งานประกาศห้ามเขียน/read-only ไม่ escalate จาก keyword",
            )
        if _deep_matches_all_access_context(full_analyzed):
            return ScopeDecision(
                "normal",
                f"พบ signal deep ({names}) แต่ทั้งหมดอยู่ในประโยคบอกวิธีเข้าถึง/เงื่อนไขการเข้าดู — ไม่ escalate",
            )
        return ScopeDecision(
            "deep",
            f"พบ {len(full_cats)} signal deep ต่างหมวด ({names}) — ถือเป็นงานระดับ deep",
        )
    if full_cats:
        name, sample = full_first or ("deep", "")
        return ScopeDecision(
            "normal",
            f"งานทั่วไป — signal '{sample}' ({name}) อยู่ในส่วนบริบท/อ้างอิง/หลังข้อห้าม ไม่ถือเป็น deep",
        )

    # 2. Tiny check (forbidden verbs already filtered when small_match was collected).
    if small_match:
        if read_only:
            return ScopeDecision(
                "normal",
                f"งานตรวจสอบ read-only ('{read_only.group(0).strip()}') — "
                f"คำ '{small_match.group(0).strip()}' ({small_name}) ไม่พอจัด tiny "
                "เพราะขนาดงานตรวจไม่ได้วัดจากจำนวนบรรทัดที่แก้",
            )
        return ScopeDecision(
            "tiny",
            f"ตรวจพบคำระบุขนาดงานเล็ก: '{small_match.group(0).strip()}' ({small_name}) "
            f'— พบที่: "{_near(analyzed, small_match)}"',
        )

    # 3. Default
    if read_only:
        return ScopeDecision(
            "normal",
            f"งานทั่วไป — งานประกาศ read-only ('{read_only.group(0).strip()}')",
        )
    return ScopeDecision("normal", "งานทั่วไป (default tier)")


# ── Fix loop ceiling (#585 round 3) ──────────────────────────────────────────
MAX_FIX_LOOP_ATTEMPTS: int = 2


@dataclass(frozen=True)
class FixLoopDecision:
    """Decision on whether a fix loop can proceed automatically or must stop."""

    allowed: bool
    attempt: int
    max_attempts: int
    action: str  # "auto_retry" | "ask_user" | "propose"
    reason: str
    user_question: str | None = None


def check_fix_loop_ceiling(
    scope: str,
    attempt: int,
    failure_signature: str = "",
) -> FixLoopDecision:
    """Check if a fix loop for the same issue/failure can auto-retry or must stop.

    Rules (#585 round 3):
    - scope="tiny" or "normal":
      - attempt <= MAX_FIX_LOOP_ATTEMPTS (rounds 1 & 2): auto-chain/auto-retry allowed.
      - attempt > MAX_FIX_LOOP_ATTEMPTS (round 3+): ceiling reached, stop immediately
        and ask user 1 short question.
    - scope="deep":
      - requires user proposal/confirmation before fix loop.
    """
    norm_scope = (scope or "normal").strip().lower()
    if norm_scope not in SCOPE_TIERS:
        norm_scope = "normal"

    if norm_scope == "deep":
        return FixLoopDecision(
            allowed=False,
            attempt=attempt,
            max_attempts=MAX_FIX_LOOP_ATTEMPTS,
            action="propose",
            reason="งานระดับ deep ต้อง propose/ขอ confirm จาก user ก่อน fix loop เสมอ",
            user_question="งานระดับ deep ล้มเหลว — ต้องการให้แก้ต่อหรือไม่?",
        )

    if attempt <= MAX_FIX_LOOP_ATTEMPTS:
        return FixLoopDecision(
            allowed=True,
            attempt=attempt,
            max_attempts=MAX_FIX_LOOP_ATTEMPTS,
            action="auto_retry",
            reason=(
                f"fix loop อัตโนมัติรอบที่ {attempt}/{MAX_FIX_LOOP_ATTEMPTS} "
                f"สำหรับ {norm_scope} — ยิงกลับ role เดิมได้ทันที"
            ),
            user_question=None,
        )

    # Ceiling reached (attempt > MAX_FIX_LOOP_ATTEMPTS)
    sig_info = f" '{failure_signature}'" if failure_signature else ""
    return FixLoopDecision(
        allowed=False,
        attempt=attempt,
        max_attempts=MAX_FIX_LOOP_ATTEMPTS,
        action="ask_user",
        reason=(
            f"ถึงเพดาน fix loop ({MAX_FIX_LOOP_ATTEMPTS} รอบ) สำหรับเรื่องเดียวกัน{sig_info} "
            "— หยุดวนลูปและถาม user"
        ),
        user_question=f"แก้เรื่องนี้ล้มเหลวครบ {MAX_FIX_LOOP_ATTEMPTS} รอบแล้ว — ต้องการให้แก้ต่อด้วยแนวทางไหน หรือข้ามไปก่อน?",
    )


class FixLoopTracker:
    """Tracks repeated failures on the same issue/signature to enforce fix loop ceiling (#585)."""

    def __init__(self, max_attempts: int = MAX_FIX_LOOP_ATTEMPTS) -> None:
        self.max_attempts = max_attempts
        self._attempts: dict[str, int] = {}

    def record_failure(self, signature: str = "", scope: str = "normal") -> FixLoopDecision:
        """Record a failure for *signature* and return the fix loop decision."""
        sig = (signature or "default").strip()
        self._attempts[sig] = self._attempts.get(sig, 0) + 1
        attempt = self._attempts[sig]
        return check_fix_loop_ceiling(scope, attempt, failure_signature=sig)

    def get_attempts(self, signature: str = "") -> int:
        """Return number of recorded failures for *signature*."""
        return self._attempts.get((signature or "default").strip(), 0)

    def can_auto_retry(self, signature: str = "", scope: str = "normal") -> bool:
        """Check if next attempt can be auto-retried."""
        sig = (signature or "default").strip()
        current = self._attempts.get(sig, 0)
        return check_fix_loop_ceiling(scope, current + 1, failure_signature=sig).allowed

    def reset(self, signature: str | None = None) -> None:
        """Reset attempt count for a signature, or all signatures if None."""
        if signature is None:
            self._attempts.clear()
        else:
            self._attempts.pop((signature or "default").strip(), None)
