"""Pure module-level helpers extracted from orchestrator.py (refactor round 2, step A).

All functions here are stateless (no ``self``, no Qt, no AgentPane refs) — they
depend only on stdlib, config leaf modules, and each other.  The original
``orchestrator.py`` re-exports everything via a ``from .orchestrator_text import
*``-style block so existing callers (tests, main_window, app) see no change.

**Import constraint:** this module MUST NOT import ``orchestrator``,
``main_window``, ``app``, or ``cli`` — it is a pure engine-layer leaf.
"""

from __future__ import annotations

import atexit
import json
import os
import pathlib
import queue
import re
import subprocess
import sys as _sys
import threading
import time
from collections.abc import Collection
from datetime import datetime

from ._win_console import SUBPROCESS_NO_WINDOW
from .config import EVENTS_LOG, RUNTIME_DIR, ensure_runtime
from .lead_context import _allowed_project_roots
from .provider_spec import PROVIDER_REGISTRY
from .roles import LEAD
from .token_meter import encode_path_for_claude


def done_note_preview(body: str, *, transcript_path=None, max_lines: int = 5) -> str:
    """Read the durable report for a closed session, avoiding lossy PTY redraws."""
    if transcript_path:
        # Reports store an absolute or repo-relative transcript reference.
        # Match its filename across OS path separators; never use a report
        # from an older session just because the role name is the same.
        transcript_name = str(transcript_path).replace("\\", "/").rsplit("/", 1)[-1]
        reference = re.search(r"Raw byte stream \(with ANSI\): `([^`]+)`", body)
        if (
            not reference
            or reference.group(1).replace("\\", "/").rsplit("/", 1)[-1] != transcript_name
        ):
            return ""
    match = re.search(r"^## Note\s*\n(.*?)(?=^## Transcript\s*$|\Z)", body, re.M | re.S)
    if not match:
        return ""
    lines = [
        _clean_progress_line(line).strip() for line in match.group(1).splitlines() if line.strip()
    ]
    return "\n".join(lines[:max_lines])


_SECTION_LABEL_SYNONYMS: dict[str, tuple[str, ...]] = {
    "CHANGED": (
        "CHANGED",
        "CHANGES",
        "CHANGE",
        "FIXES",
        "FIX",
        "MODIFIED",
        "MODIFICATIONS",
        "การแก้ไข",
        "แก้ไข",
        "การเปลี่ยนแปลง",
        "SUMMARY",
        "OVERVIEW",
    ),
    "EVIDENCE": (
        "EVIDENCE",
        "TESTS",
        "TEST",
        "TESTING",
        "TEST RESULTS",
        "TEST RESULT",
        "VERIFICATION",
        "PROOF",
        "RESULTS",
        "RESULT",
        "หลักฐาน",
        "ผลการทดสอบ",
        "ผลการตรวจ",
        "ผลทดสอบ",
    ),
    "REMOVED": (
        "REMOVED",
        "REMOVE",
        "DELETED",
        "DELETE",
        "CLEANUP",
        "CLEANED",
        "ลบ",
        "การลบ",
        "ไฟล์ที่ลบ",
    ),
}


def _has_section_content(
    note: str, label: str, all_labels: tuple[str, ...] = ("CHANGED", "EVIDENCE", "REMOVED")
) -> bool:
    if not note:
        return False
    synonyms = _SECTION_LABEL_SYNONYMS.get(label.upper(), (label,))
    other_synonyms: list[str] = []
    for other in all_labels:
        if other != label:
            other_synonyms.extend(_SECTION_LABEL_SYNONYMS.get(other.upper(), (other,)))
    other_pat = "|".join(re.escape(s) for s in other_synonyms)

    for syn in synonyms:
        # #814/#828: one-paragraph note or markdown section with flexible headers
        is_ascii = syn.isascii()
        b_pre = r"\b" if is_ascii else r"(?:(?<![a-zA-Z0-9])|^)"
        b_post = r"\b" if is_ascii else r"(?![a-zA-Z0-9])"
        head_pattern = (
            rf"(?:(?:^|[\r\n;])\s*(?:#+\s*|[-*]\s*)?{b_pre}{re.escape(syn)}{b_post}(?:\s*\([^)]*\))?\s*(?::|\s*-|\n|$)"
            rf"|{b_pre}{re.escape(syn)}{b_post}(?:\s*\([^)]*\))?\s*:"
            # #1078: one-line notes join sections with "·" and often drop the
            # colon ("· EVIDENCE report <path>") — that is still a section head.
            rf"|[·•|]\s*{b_pre}{re.escape(syn)}{b_post})"
        )
        match = re.search(head_pattern, note, re.I)
        if not match:
            continue
        rest = note[match.end() :]
        next_head_pattern = (
            rf"(?:(?:^|[\r\n;])\s*(?:#+\s*|[-*]\s*)?(?:{other_pat})(?:\b|(?![a-zA-Z0-9]))"
            rf"|(?:\b|(?<![a-zA-Z0-9]))(?:{other_pat})(?:\s*\([^)]*\))?\s*:)"
        )
        next_match = re.search(next_head_pattern, rest, re.I)
        body = rest[: next_match.start()] if next_match else rest
        if body.strip():
            return True
    return False


def done_report_warnings(note: str, report_path: str | pathlib.Path | None = None) -> list[str]:
    """Provider-independent quality flags; never turn an incomplete note into PASS evidence."""
    # #828: check attached report file if provided or cited in note
    full_content = note or ""
    if not report_path and note:
        m = re.search(r"(?:^|\s)report:\s*([^\s\r\n]+\.md)\b", note, re.I)
        if m:
            report_path = m.group(1).strip()
    has_report = False
    if report_path:
        try:
            rp = pathlib.Path(report_path)
            if rp.is_file():
                report_text = rp.read_text(encoding="utf-8", errors="replace")
                if report_text.strip():
                    full_content = f"{full_content}\n\n{report_text}"
                    has_report = True
        except OSError:
            pass

    warnings = []
    has_changed = _has_section_content(full_content, "CHANGED")
    has_evidence = _has_section_content(full_content, "EVIDENCE")
    required_labels: list[str] = ["CHANGED", "EVIDENCE"]
    if not has_report and not (has_changed and has_evidence):
        required_labels.append("REMOVED")

    missing = [label for label in required_labels if not _has_section_content(full_content, label)]
    if missing:
        warnings.append("note incomplete: missing " + ", ".join(missing))
    if re.search(
        r"(?:skip\w*|ไม่ได้รัน|ไม่ยืนยัน|ยกเว้น)[^\n]{0,60}(?:tsc|typecheck)|"
        r"(?:tsc|typecheck)[^\n]{0,60}(?:skip\w*|ไม่ได้รัน|ไม่ยืนยัน)",
        full_content,
        re.I,
    ):
        warnings.append("typecheck unverified")
    return warnings


def _orch_attr(name: str, default):
    """Read a module-level attribute through the orchestrator façade at call time.

    Tests that patch ``agent_takkub.orchestrator.<name>`` (the re-export façade)
    would otherwise miss functions defined here that read from their own module
    namespace.  Delegating through ``sys.modules`` lets the patch propagate
    without creating a circular import.  Falls back to *default* when the
    orchestrator module is not yet loaded (e.g. in standalone unit tests that
    import orchestrator_text directly).
    """
    m = _sys.modules.get("agent_takkub.orchestrator")
    return getattr(m, name, default) if m is not None else default


# ── log rotation cap ──────────────────────────────────────────────────────────
# Cap events.log so it can never grow unbounded. The LogsPanel dock and any
# tail reader pay per-byte; a multi-MB log on the Qt main thread wedged the
# cockpit (see logs_panel._TAIL_BYTES). When the file crosses the cap we
# rotate it to events.log.old (single generation) and start fresh.
_EVENTS_LOG_MAX_BYTES = 2 * 1024 * 1024

# ── transcript retention ──────────────────────────────────────────────────────
_TRANSCRIPT_RETENTION_DAYS = 7

# ── artifact scan exclusions ──────────────────────────────────────────────────
# Artifact dirs excluded from harvest scans.
_HARVEST_EXCLUDE_DIRS = frozenset(
    {
        "__pycache__",
        ".git",
        "node_modules",
        ".venv",
        ".next",
        "dist",
        "build",
    }
)

# ── per-role model tier table ─────────────────────────────────────────────────
# Per-role model tier: (model, effort, fallback-model). Picked per role
# rather than one flat tier for all teammates because the cockpit owner runs
# on Claude Max (per-token cost irrelevant), so the only real tradeoff is
# latency. That lets us spend quality where a miss is expensive and stay snappy
# where it isn't:
#
#   • Gate roles (reviewer, critic) — the last line before something ships.
#     A missed bug / UX flaw leaks to production, and these run infrequently
#     at verify/pre-ship hops where the user is already waiting, so latency
#     barely matters. → Opus, high effort. Fallback Sonnet (not Haiku) so a
#     degraded gate is still strong.
#   • Correctness-sensitive impl (backend, devops) — API contracts, schema,
#     migrations, and irreversible deploy/infra. High frequency, so stay on
#     Sonnet for turn speed but raise effort to cut subtle-bug rework cycles.
#   • Everything else (frontend, mobile, qa, designer) — execution-heavy,
#     high frequency, low blast radius → Sonnet medium (the default tier) for
#     snappy turns.
#
# The global TAKKUB_TEAMMATE_MODEL / _EFFORT / _FALLBACK env vars still win
# when explicitly set — they override every role's per-role default at once.
#
# Model-id hygiene: this table hardcodes concrete Claude model ids as the
# *default* tier per role — separate from settings_window.py's
# _MODELS_BY_PROVIDER (a dropdown PRESET list that intentionally keeps older
# ids selectable) and plan_tier.py (usage-credit gating, keyed by whatever
# model a pane actually ends up running). When Anthropic ships a new
# generation, update the id HERE (the actual default everyone spawns with);
# _MODELS_BY_PROVIDER only needs the new id added as one more offered preset,
# it doesn't need the old ones removed. The two lists drifted once already
# (this table kept pointing at claude-opus-4-8 after claude-opus-5 shipped
# and became current) — check both when bumping.
_DEFAULT_TEAMMATE_TIER: tuple[str, str, str] = (
    "claude-sonnet-5-5",
    "medium",
    "claude-haiku-5-5",
)
_ROLE_MODEL_TIERS: dict[str, tuple[str, str, str]] = {
    "reviewer": ("claude-opus-5-5", "high", "claude-sonnet-5-5"),
    "critic": ("claude-opus-5-5", "high", "claude-sonnet-5-5"),
    # maintainer: full-system review + subtle-bug hunting on agent-takkub
    # itself — a gate-style workload, not high-frequency impl — so it sits
    # in the reviewer/critic tier rather than the backend/devops tier.
    "maintainer": ("claude-opus-5-5", "high", "claude-sonnet-5-5"),
    "backend": ("claude-sonnet-5-5", "high", "claude-haiku-5-5"),
    "devops": ("claude-sonnet-5-5", "high", "claude-haiku-5-5"),
    # codex/gemini substitutes: when the real binary is unavailable, Claude
    # backs the role — use Opus/high so the cross-check has the same quality
    # as reviewer/critic rather than falling to the default Sonnet tier.
    "codex": ("claude-opus-5-5", "high", "claude-sonnet-5-5"),
    "gemini": ("claude-opus-5-5", "high", "claude-sonnet-5-5"),
}

# ── #433 UI evidence gate for `takkub done` ──────────────────────────────────
# A frontend/mobile pane reporting done on a UI-shaped task must carry real
# screenshot evidence (user directive 2026-08-29: "ทำไมไม่ดูด้วยตาจริงตอนเก็บภาพเลย
# แล้วจะมา QA ทำไมสองรอบ"). Pure text/filesystem helper — no orchestrator state.
_UI_TASK_HINT_RE = re.compile(
    r"\b(ui|ux|css|layout|responsive|page|screen|component|modal|dialog|form|button|"
    r"navbar|sidebar|header|footer|carousel|banner|theme|dark mode|mobile|tailwind|"
    r"storybook|widget|render|redesign|design|style|animation|font|icon|dashboard)\b"
    r"|หน้า|จอ|ปุ่ม|ฟอร์ม|เมนู|สไตล์|ดีไซน์|เลย์เอาต์|คอมโพเนนต์",
    re.IGNORECASE,
)
_UI_NOT_VERIFIED_RE = re.compile(
    r"ยังไม่ได้เปิด|ไม่ได้เปิด\s*browser|route\s*ไป\s*qa|ส่งต่อ\s*qa|ให้\s*qa\s*(เช็ค|ตรวจ|ดู)|"
    r"not (?:visually )?verified|hand(?:ed)? (?:off )?to qa|for qa to (?:check|verify)",
    re.IGNORECASE,
)
_SCREENSHOT_PATH_RE = re.compile(r"[^\s\"'`<>()\[\]]+\.(?:png|jpe?g|webp)\b", re.IGNORECASE)
UI_NO_UI_MARKER = "[no-ui]"


def screenshot_paths_in_note(note: str) -> list[str]:
    return [m.group(0).strip("\"'`.,;:") for m in _SCREENSHOT_PATH_RE.finditer(note or "")]


_BROWSER_TASK_RE = re.compile(
    r"\b(?:browser|playwright|puppeteer|cypress|selenium|e2e|smoke\s*test|ui\s*(?:check|test)|web\s*test)\b",
    re.IGNORECASE,
)


def is_browser_task(task: str, role: str = "") -> bool:
    """True if task requires browser automation or end-to-end UI testing (#792)."""
    if not task:
        return False
    return bool(_BROWSER_TASK_RE.search(task))


_STYLE_OR_TEXT_EXTENSIONS = (
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".styl",
    ".style",
    ".svg",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".avif",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".md",
    ".mdx",
    ".txt",
    ".rst",
    ".json",
    ".yaml",
    ".yml",
    ".po",
    ".pot",
    ".mo",
    ".properties",
    ".strings",
    ".csv",
    ".tsv",
    ".xml",
)

_STYLE_OR_TEXT_DIR_HINTS = (
    "/locales/",
    "/i18n/",
    "/messages/",
    "/lang/",
    "/translations/",
    "/public/",
    "/assets/",
    "/static/",
    "/docs/",
    "locales/",
    "i18n/",
    "messages/",
    "lang/",
    "translations/",
    "public/",
    "assets/",
    "static/",
    "docs/",
)


def _is_style_or_text_file(path: str) -> bool:
    norm = path.replace("\\", "/").lower().strip()
    if any(norm.endswith(ext) for ext in _STYLE_OR_TEXT_EXTENSIONS):
        return True
    if any(hint in norm for hint in _STYLE_OR_TEXT_DIR_HINTS):
        return True
    return False


def _get_git_diff_numstat(cwd: str | None) -> list[tuple[int, int, str]] | None:
    if not cwd or not os.path.isdir(cwd):
        return None
    try:
        res = subprocess.run(
            ["git", "diff", "--numstat", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=SUBPROCESS_NO_WINDOW,
            timeout=5,
        )
        if res.returncode != 0:
            res = subprocess.run(
                ["git", "diff", "--numstat"],
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=SUBPROCESS_NO_WINDOW,
                timeout=5,
            )
        if res.returncode != 0:
            return None
        out = res.stdout.strip()
        lines: list[tuple[int, int, str]] = []
        if not out:
            return lines
        for line in out.splitlines():
            parts = line.split(maxsplit=2)
            if len(parts) == 3:
                added = int(parts[0]) if parts[0].isdigit() else 0
                deleted = int(parts[1]) if parts[1].isdigit() else 0
                lines.append((added, deleted, parts[2]))
        untracked = _untracked_numstat(cwd)
        if untracked is None:
            return None
        return lines + untracked
    except Exception:
        return None


_UNTRACKED_READ_CAP = 1_000_000


def _untracked_numstat(cwd: str) -> list[tuple[int, int, str]] | None:
    """`git diff HEAD` never lists untracked files, so a brand-new file
    counted as 0 lines and slipped through the tiny-diff exemption (2026-10-24
    review B16). Report each one as all-added lines; None = could not tell."""
    res = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z"],
        cwd=cwd,
        capture_output=True,
        creationflags=SUBPROCESS_NO_WINDOW,
        timeout=5,
    )
    if res.returncode != 0:
        return None
    rows: list[tuple[int, int, str]] = []
    for raw in res.stdout.split(b"\0"):
        if not raw:
            continue
        rel = raw.decode("utf-8", errors="replace")
        try:
            with open(os.path.join(cwd, rel), "rb") as fh:
                data = fh.read(_UNTRACKED_READ_CAP + 1)
        except OSError:
            return None
        if len(data) > _UNTRACKED_READ_CAP:
            count = _UNTRACKED_READ_CAP  # far past any tiny threshold
        else:
            count = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
        rows.append((count, 0, rel))
    return rows


def is_tiny_style_or_text_diff(
    cwd: str | None,
    git_numstat_fn=None,
    *,
    touched_files: Collection[str] | None = None,
    is_worktree: bool = False,
) -> bool:
    """Return True if the pane's diff has <= 20 lines total and touches only style/text files (#585).

    In a shared tree, multiple panes modify the same workspace. If touched_files
    is provided (from assign-time dirty snapshot comparison), only those paths
    are inspected. If touched_files cannot be isolated in a shared tree (None),
    we fail closed (return False) rather than reading the whole repo's diff.
    In an isolated worktree (is_worktree=True), all diffs in cwd belong to this pane.
    """
    if not is_worktree and touched_files is None:
        return False

    if touched_files is not None:
        if not touched_files:
            return False
        # Every touched file must be a style or text file
        if not all(_is_style_or_text_file(f) for f in touched_files):
            return False

    numstat = git_numstat_fn(cwd) if git_numstat_fn is not None else _get_git_diff_numstat(cwd)
    if numstat is None:
        return False

    if touched_files is not None:
        norm_touched = {f.replace("\\", "/").strip("/").lower() for f in touched_files}
        filtered_numstat = [
            (added, deleted, path)
            for added, deleted, path in numstat
            if path.replace("\\", "/").strip("/").lower() in norm_touched
        ]
        total_lines = sum(added + deleted for added, deleted, _ in filtered_numstat)
    else:
        total_lines = sum(added + deleted for added, deleted, _ in numstat)
        if not all(_is_style_or_text_file(filepath) for _, _, filepath in numstat):
            return False

    return total_lines <= 20


def ui_evidence_gate(
    role: str,
    note: str,
    task_text: str | None,
    cwd: str | None = None,
    *,
    exists=None,
    scope: str | None = None,
    git_numstat_fn=None,
    touched_files: Collection[str] | None = None,
    is_worktree: bool = False,
) -> str | None:
    """Return a rejection message when *role*'s done note lacks screenshot
    evidence for a UI-shaped task, else None.

    #585 scope budget:
    - If scope == "tiny":
      - When diff is style/text-only and <= 20 lines (via git diff --numstat),
        no screenshot is required (returns None).
      - Otherwise, only 1 screenshot is required (not both 390px and 1440px).
    - normal/deep: unchanged (requires screenshot evidence).

    Gated only when the assigned task text reads as UI work (or the note
    itself admits the work was never opened in a browser) — a frontend pane
    finishing a pure-logic task with no visual impact is not asked for
    screenshots, and `[no-ui]` in the note opts out explicitly. `exists` is
    injectable for tests; defaults to `os.path.exists` against absolute
    paths or paths joined onto *cwd*.
    """
    from .pane_guard import UI_SELF_VERIFY_ROLES, normalise_role

    if normalise_role(role) not in UI_SELF_VERIFY_ROLES:
        return None
    text = note or ""
    if UI_NO_UI_MARKER in text.lower():
        return None
    admits_unverified = bool(_UI_NOT_VERIFIED_RE.search(text))
    ui_task = bool(task_text) and bool(_UI_TASK_HINT_RE.search(task_text or ""))
    if not ui_task and not admits_unverified:
        return None

    norm_scope = (scope or "normal").strip().lower()
    if norm_scope == "tiny":
        try:
            is_tiny = is_tiny_style_or_text_diff(
                cwd,
                git_numstat_fn=git_numstat_fn,
                touched_files=touched_files,
                is_worktree=is_worktree,
            )
        except TypeError:
            is_tiny = is_tiny_style_or_text_diff(cwd, git_numstat_fn=git_numstat_fn)
        if is_tiny:
            return None

    if admits_unverified:
        if norm_scope == "tiny":
            return (
                f"done ถูกปฏิเสธ (#433/#585): note บอกว่ายังไม่ได้เปิดดูจริง/จะให้ qa ดู — งาน UI ต้อง "
                f"self-verify เอง: รัน app จับ screenshot อย่างน้อย 1 ภาพของหน้าที่แตะ "
                f"บันทึกลง $TAKKUB_ARTIFACTS_DIR/screenshots/ ดูด้วยตาเทียบโจทย์ แล้วใส่ path ภาพใน note "
                f"(บรรทัดละไฟล์) ค่อย done ใหม่ · งานที่ไม่มีผลต่อหน้าจอ ใส่ {UI_NO_UI_MARKER} · "
                f"เสร็จจริงแต่ระบบบันทึกผิด → `takkub done --force`"
            )
        return (
            f"done ถูกปฏิเสธ (#433): note บอกว่ายังไม่ได้เปิดดูจริง/จะให้ qa ดู — งาน UI ต้อง "
            f"self-verify เอง: รัน app จับ screenshot (mobile 390px + desktop 1440px) ของทุกหน้าที่แตะ "
            f"บันทึกลง $TAKKUB_ARTIFACTS_DIR/screenshots/ ดูด้วยตาเทียบโจทย์ แล้วใส่ path ภาพใน note "
            f"(บรรทัดละไฟล์) ค่อย done ใหม่ · งานที่ไม่มีผลต่อหน้าจอ ใส่ {UI_NO_UI_MARKER} · "
            f"เสร็จจริงแต่ระบบบันทึกผิด → `takkub done --force`"
        )
    paths = screenshot_paths_in_note(text)
    if not paths:
        if norm_scope == "tiny":
            return (
                f"done ถูกปฏิเสธ (#433/#585): งาน UI ของ {role} ต้องแนบ path screenshot จริงใน note "
                f"(อย่างน้อย 1 screenshot ของหน้าที่แตะ บันทึกลง $TAKKUB_ARTIFACTS_DIR/screenshots/ "
                f"แล้วใส่ path บรรทัดละไฟล์ — ไม่ต้อง embed รูป) · "
                f"ไม่มีผลต่อหน้าจอ → ใส่ {UI_NO_UI_MARKER} ใน note · `--force` ถ้าระบบบันทึกผิด"
            )
        return (
            f"done ถูกปฏิเสธ (#433): งาน UI ของ {role} ต้องแนบ path screenshot จริงใน note "
            f"(mobile 390px + desktop 1440px ของทุกหน้า/คอมโพเนนต์ที่แตะ บันทึกลง "
            f"$TAKKUB_ARTIFACTS_DIR/screenshots/ แล้วใส่ path บรรทัดละไฟล์ — ไม่ต้อง embed รูป) · "
            f"ไม่มีผลต่อหน้าจอ → ใส่ {UI_NO_UI_MARKER} ใน note · `--force` ถ้าระบบบันทึกผิด"
        )
    if exists is None:

        def exists(p: str) -> bool:
            candidate = p if os.path.isabs(p) or not cwd else os.path.join(cwd, p)
            return os.path.isfile(candidate)

    missing = [p for p in paths if not exists(p)]
    if len(missing) == len(paths):
        return (
            f"done ถูกปฏิเสธ (#433): ไม่พบไฟล์ screenshot ตาม path ใน note ({missing[0]}) — "
            f"ต้องเป็นไฟล์จริงที่จับจาก app ที่รันอยู่ ไม่ใช่แค่ข้อความอ้างว่าเปิดดูแล้ว"
        )
    return None


# ── bracketed-paste framing ───────────────────────────────────────────────────
# Bracketed-paste threshold for messages injected into a pane via the
# orchestrator (assign / send / slash-command). Below this length we
# write raw text — claude code's interactive input handles short typing
# fine. At or above, we wrap with `ESC [200~ ... ESC [201~` so claude
# treats the whole block as a single atomic paste instead of typing
# char-by-char. Without this, long task specs occasionally lose the
# head of the message when the pane is mid-render at write time (the
# bug behind teammates complaining about "ข้อความถูกตัดส่วนต้น").
BRACKETED_PASTE_THRESHOLD = 200
_PASTE_START = "\x1b[200~"
_PASTE_END = "\x1b[201~"

# C0 controls (incl. bare ESC 0x1b and CR 0x0d) plus DEL (0x7f) and the 8-bit
# C1 range (0x80-0x9f). C1 codepoints like U+009B (CSI), U+009D (OSC) and
# U+0090 (DCS) are single-byte escape introducers that some terminals honour,
# so a pane message containing them could start an escape sequence even after
# ESC is stripped. TAB (0x09) and LF (0x0a) are deliberately excluded — both
# are legitimate in multi-line task bodies.
_CONTROL_STRIP = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

# ── codex task preamble ───────────────────────────────────────────────────────
# Sourced from PROVIDER_REGISTRY["codex"].task_notice_preamble (issue #103
# Phase 0) instead of owning the text here — provider_spec.py is now the
# single source of truth; this name stays for every existing call site
# (orchestrator.py re-export, _rewrite_task_for_codex, tests) to keep working
# unchanged.
_CODEX_TASK_NOTICE = PROVIDER_REGISTRY["codex"].task_notice_preamble

# ── paste enter-delay constants ───────────────────────────────────────────────
# Delay between writing the payload and writing the submitting `\r`.
# Claude Code v2.1.x collapses a bracketed-paste block into a
# `[Pasted text #N +M lines]` placeholder before it accepts Enter as a
# submit. Rendering that placeholder takes noticeably longer than the
# 200 ms used for short typing-style writes; an Enter that lands
# mid-render is consumed as a soft newline inside the paste and the
# task never actually submits (the bug surfaced when a teammate pane
# sat at `[Pasted text #1 +15 lines]` forever instead of running the
# spec). Pick the longer delay only when the payload actually came
# back from `_paste_payload` wrapped, so slash-command and short
# message latency stay snappy.
_PASTE_ENTER_DELAY_MS = 800
_TYPING_ENTER_DELAY_MS = 200
# Extra delay per KB of bracketed-paste payload. A very large paste renders
# its `[Pasted text]` placeholder slower than the fixed 800 ms window, so the
# submit \r can land mid-render and be swallowed as a soft newline (issue #22).
# Scale the wait with payload size, capped so a huge spec can't stall input.
_PASTE_PER_KB_DELAY_MS = 150
_PASTE_MAX_ENTER_DELAY_MS = 3000

# ── hot.md cadence ────────────────────────────────────────────────────────────
# How often the orchestrator rewrites `<vault>/hot.md`. The hot file is
# a low-stakes status snapshot — open Obsidian, see what cockpit is
# doing right now — so the cadence trades freshness for write churn.
# A minute is plenty: the panes themselves render to xterm in real time.
_HOT_MD_INTERVAL_MS = 60_000


# ── functions ─────────────────────────────────────────────────────────────────


_ANSI_STRIP_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"  # CSI sequences
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC sequences
    r"|\x1b[@-Z\\-_]"  # 2-character escape sequences (e.g. ESC M)
)


def _resolve_cr(text: str) -> str:
    """Resolve in-place carriage-return (\\r) overwrites within a line (#542).

    Simulates terminal cursor-return to column 0 on bare \\r, so animation
    frames that overwrite the same row on screen collapse to the final
    rendered content instead of piling up.
    """
    if "\r" not in text:
        return text
    buf: list[str] = []
    pos = 0
    for ch in text:
        if ch == "\r":
            pos = 0
        else:
            if pos < len(buf):
                buf[pos] = ch
            else:
                buf.append(ch)
            pos += 1
    return "".join(buf)


def _dedupe_spinner_tokens(text: str) -> str:
    """Strip spinner animation frames, progressive typing fragments, and
    repeated tokens from a single status/progress line (#542).

    E.g. transforms:
      'W  Wo •Wor  •Work  •Worki  Workin •Working  •Working 7 •Working  •Working orking •'
    into:
      '•Working 7'
    """
    tokens = text.split()
    if not tokens:
        return text

    # Check if there are repeated/spinner tokens in the line
    # (e.g. bullets '•', braille, or words repeated multiple times)
    clean_words = [re.sub(r"^\W+|\W+$", "", t).lower() for t in tokens]
    clean_words = [w for w in clean_words if w]

    from collections import Counter

    counts = Counter(clean_words)
    has_repetition = any(c > 1 for w, c in counts.items() if len(w) >= 3)
    has_spinner_char = bool(re.search(r"[•*⠀-⣿●○◐◑◒◓]", text))

    if not (has_repetition or has_spinner_char):
        # Plain text with no spinner symbols and no repeated words: return as-is
        return text

    # Phase 1: collapse progressive animation frames where token i is a
    # prefix or suffix shimmer of token i+1.
    result: list[str] = []
    for t in tokens:
        if not result:
            result.append(t)
            continue
        prev = result[-1]
        p_norm = re.sub(r"^\W+|\W+$", "", prev).lower()
        t_norm = re.sub(r"^\W+|\W+$", "", t).lower()

        # If prev is an incomplete prefix of current (growing by 1-3 chars and sharing prefix)
        # e.g. w -> wo -> wor -> work -> worki -> workin -> working
        if p_norm and t_norm and t_norm.startswith(p_norm) and len(t_norm) > len(p_norm):
            if any(w.startswith(p_norm) for w, c in counts.items() if c > 1 or len(w) >= 4):
                result[-1] = t
                continue

        # If current is suffix fragment of prev (e.g. working -> orking -> rking)
        if (
            p_norm
            and t_norm
            and p_norm.endswith(t_norm)
            and len(t_norm) >= 2
            and len(p_norm) > len(t_norm)
        ):
            if any(w.endswith(t_norm) for w, c in counts.items() if c > 1 or len(w) >= 4):
                continue

        # If identical token
        if prev == t:
            continue

        result.append(t)

    # Phase 2: dedupe remaining repeated non-trivial tokens
    final_tokens: list[str] = []
    seen: set[str] = set()
    for t in result:
        norm = re.sub(r"^\W+|\W+$", "", t).lower()
        if norm and len(norm) >= 4:
            if norm in seen:
                continue
            seen.add(norm)
        final_tokens.append(t)

    cleaned = " ".join(final_tokens)
    cleaned = re.sub(r"[\s•*]+$", "", cleaned).strip()
    return cleaned


def _clean_progress_line(line: str) -> str:
    """Clean a single transcript/progress line: resolves CR overwrite,
    strips ANSI escapes, and dedupes spinner animation frames (#542)."""
    line = _resolve_cr(line)
    line = _ANSI_STRIP_RE.sub("", line)
    line = _dedupe_spinner_tokens(line)
    return line.strip()


_SPINNER_GLYPH_RE = re.compile(r"[⠀-⣿•●○◐◑◒◓]")


def content_liveness_text(
    lines: list[str],
    *,
    spinner_phrases: tuple[str, ...] = (),
    volatile_re: re.Pattern | None = None,
) -> str:
    """Reduce a pane's visible screen to the text a stuck/liveness detector
    should hash (#570).

    `display_lines()` is already terminal-emulated (pyte) — one rendered row
    per line, not a raw byte stream with CR-overwrite animation frames
    concatenated together — so unlike `_clean_progress_line` above there is
    no ANSI/CR resolution to do here. What's still missing from the plain
    phrase/volatile-counter line filtering `_check_stuck_panes` already did:
    a rotating spinner GLYPH (braille frame / bullet dot) embedded inline in
    an otherwise-static status line changes that line's raw text every tick
    even though nothing real is happening — it's a single differing
    character, not a repeated/progressive token `_dedupe_spinner_tokens`
    (#541/#542) would collapse on its own (that pass is built for a
    CR-collapsed multi-frame transcript BYTE line, not one already-rendered
    screen row with exactly one glyph in it). So the glyph itself is
    stripped first; the dedupe pass then still runs for whatever
    repeated-token/progressive-typing noise a source line may carry.

    Deliberately does NOT attempt to reduce a genuinely rotating STATUS
    WORD (a CLI cycling through "Pondering…"/"Marinating…"/"Gallivanting…"
    while idle-labeling the same wait) — those are real distinct words, not
    spinner noise, and no text-normalization heuristic can tell that case
    apart from genuine progress. That's what the independent
    `_compute_last_progress_ts`-based no-progress watchdog in
    `_check_stuck_panes` (IDLE_NO_PROGRESS_MIN/ESCALATE_S) exists to catch.
    """
    kept = []
    for ln in lines:
        low = ln.lower()
        if any(p in low for p in spinner_phrases):
            continue
        if volatile_re is not None and volatile_re.search(ln):
            continue
        stripped = _SPINNER_GLYPH_RE.sub("", ln)
        stripped = re.sub(r"[ \t]+", " ", stripped).strip()
        cleaned = _dedupe_spinner_tokens(stripped).strip()
        if cleaned:
            kept.append(cleaned)
    return "\n".join(kept)


def _extract_transcript_lines(raw: bytes, max_lines: int = 5) -> list[str]:
    """Extract clean trailing lines from raw PTY transcript bytes (#541, #542).

    Splits on real newlines (\\n), resolves carriage returns (\\r) on each line,
    strips ANSI escapes, and dedupes spinner animation frames.
    """
    decoded = raw.decode("utf-8", errors="replace")
    raw_lines = decoded.split("\n")
    clean_lines = [_clean_progress_line(ln) for ln in raw_lines]
    clean_lines = [ln for ln in clean_lines if ln]
    return clean_lines[-max_lines:] if max_lines > 0 else clean_lines


_MARK_SCREEN_CLS = None


def _mark_keeping_screen_cls():
    """`pyte.HistoryScreen` whose `draw` keeps zero-width marks (#804).

    Stock `Screen.draw` only attaches a zero-width char when
    `unicodedata.combining()` is non-zero, and on any other zero-width char
    it `break`s — dropping the REST of the chunk. Thai above-vowels/tone
    marks (ั ิ ี ึ ื ์ …) have combining class 0, so `ไฟล์ settings ที่ map`
    rendered as `ไฟล` and everything after it vanished. Here a mark (Unicode
    category M*) joins the previous cell; other zero-width/unprintable chars
    (ZWSP, ZWJ, variation selectors) are skipped without losing the rest."""
    global _MARK_SCREEN_CLS
    if _MARK_SCREEN_CLS is not None:
        return _MARK_SCREEN_CLS
    import unicodedata

    import pyte
    from wcwidth import wcwidth

    class _MarkKeepingScreen(pyte.HistoryScreen):
        def _attach_mark(self, mark: str) -> None:
            if self.cursor.x:
                line, x = self.buffer[self.cursor.y], self.cursor.x - 1
            elif self.cursor.y:
                line, x = self.buffer[self.cursor.y - 1], self.columns - 1
            else:
                return
            last = line[x]
            line[x] = last._replace(data=unicodedata.normalize("NFC", last.data + mark))

        def draw(self, data: str) -> None:
            start = 0
            for i, ch in enumerate(data):
                if wcwidth(ch) > 0:
                    continue
                if start < i:
                    super().draw(data[start:i])
                if unicodedata.category(ch).startswith("M"):
                    self._attach_mark(ch)
                start = i + 1
            if start < len(data):
                super().draw(data[start:])

    _MARK_SCREEN_CLS = _MarkKeepingScreen
    return _MARK_SCREEN_CLS


def _render_pty_tail(raw: bytes, max_lines: int = 20, cols: int = 160) -> list[str]:
    """Render raw PTY transcript bytes through a scrollback-keeping terminal
    emulator and return the last *max_lines* non-blank rows (#708).

    `_extract_transcript_lines` splits the byte stream on "\\n" and resolves
    "\\r" per line — fine for a plain log, but a TUI (claude/codex/gemini)
    repaints with cursor-jump sequences, so one "line" of bytes holds
    fragments from several screen rows and several moments in time. Real
    output for `takkub tail --role backend#2` (2026-09-22): Korean and Thai
    from unrelated rows glued together with no spaces, plus raw escape
    frames — unusable for diagnosing a stuck pane. Feeding the bytes to
    pyte the way the live pane does yields the rows a human would see.

    A tail slice may start mid-escape-sequence; pyte just drops the partial
    sequence. Never raises — a pyte failure falls back to the legacy split.
    """
    try:
        import pyte

        rows = max(24, min(200, max_lines * 4))
        screen = _mark_keeping_screen_cls()(cols, rows, history=max(200, max_lines * 20))
        # LNM: a bare "\n" (plain-text transcripts, provider stderr) also
        # returns the carriage, as a terminal in newline mode would —
        # otherwise each line renders staggered by the previous line's width.
        screen.set_mode(pyte.modes.LNM)
        stream = pyte.ByteStream(screen)
        stream.feed(raw)
        history_rows: list[str] = []
        for line in screen.history.top:
            history_rows.append("".join(ch.data for ch in (line[i] for i in range(cols))))
        rendered = [*history_rows, *screen.display]
    except Exception:
        return _extract_transcript_lines(raw, max_lines=max_lines)
    clean = [re.sub(r"[ \t]+$", "", ln) for ln in rendered]
    clean = [ln for ln in clean if ln.strip()]
    return clean[-max_lines:] if max_lines > 0 else clean


def _all_quota_markers() -> tuple[str, ...]:
    """Every provider's quota/usage-limit REACHED phrase plus the generic
    baseline, deduped (#704) — the phrases `pty_session` scans for."""
    from .provider_spec import GENERIC_QUOTA_MARKERS, quota_markers_for

    seen: dict[str, None] = dict.fromkeys(GENERIC_QUOTA_MARKERS)
    for name in PROVIDER_REGISTRY:
        for m in quota_markers_for(name):
            seen.setdefault(m, None)
    return tuple(seen)


_QUOTA_DEFANG_TEXT = "[usage-limit banner]"


def defang_quota_markers(text: str) -> str:
    """Rewrite any quota banner phrase in cockpit-authored text so it can no
    longer trip the quota detector when it lands on another pane (#704).

    Every piece of text the cockpit writes into the Lead pane is later
    scanned by that pane's own `rate_limit_reset_at()`; `_notify_quota_hit`
    used to quote the matched phrase verbatim and the takeover brief /
    give-up dump echo the quota-hit pane's screen — three ways the cockpit
    poisoned its own detector. A visible paraphrase (not a zero-width trick)
    is used on purpose: the Lead is an LLM and will re-type whatever it was
    shown, so the shown text itself must be harmless."""
    if not text:
        return text
    out = text
    low = out.lower()
    for marker in sorted(_all_quota_markers(), key=len, reverse=True):
        start = 0
        while True:
            idx = low.find(marker, start)
            if idx < 0:
                break
            out = out[:idx] + _QUOTA_DEFANG_TEXT + out[idx + len(marker) :]
            low = out.lower()
            start = idx + len(_QUOTA_DEFANG_TEXT)
    return out


def _read_tail_bytes(path: pathlib.Path, max_bytes: int) -> bytes:
    """Return at most the last ``max_bytes`` bytes of ``path`` without reading
    the whole file into memory. Pure (no Qt) so it can be unit-tested. Raises
    OSError on read failure (caller handles)."""
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - max_bytes))
        return fh.read()


def _truncate_at_word_boundary(text: str, max_chars: int) -> str:
    """Truncate *text* to at most *max_chars*, backing up to the nearest
    preceding space so the cut never lands mid-word (#241 — a Lead-facing
    headline cut with a hard char slice could sever a word, or worse a
    number/identifier, in a way a reader can't reconstruct). Falls back to
    the hard cut only when no space exists in range (single long token)."""
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    space = cut.rfind(" ")
    # Only back up to a space if doing so doesn't throw away most of the
    # budget (a space very early in a long line means no real word boundary
    # exists nearby — keep the hard cut rather than truncating too eagerly).
    if space > max_chars * 0.6:
        cut = cut[:space]
    return cut.rstrip() + "…"


def _human_duration(total_seconds: float) -> str:
    """Coarse "in Xh Ym" / "in Xm" / "in Xs" phrasing for a Lead-facing
    notice (#301) — matches _RATE_LIMIT_FALLBACK-scale windows (minutes to
    hours), so seconds only show up for a duration under a minute."""
    secs = max(0, int(total_seconds))
    hours, rem = divmod(secs, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours}h{minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return f"{seconds}s"


def _notice_fingerprint(body: str) -> str:
    """Stable short hash of a Lead-facing notice body (#241).

    Used to recognise "Lead already pulled this exact report via `takkub
    inbox`/`takkub wait`" so a later Lead Inbox Digest flush can collapse it
    to a one-line "(already read)" reference instead of re-pasting the full
    content Lead has already seen. Hashes the stripped body so leading/
    trailing whitespace differences between queue tiers don't miss a match."""
    import hashlib

    return hashlib.sha1(body.strip().encode("utf-8", errors="replace")).hexdigest()[:16]


def _looks_like_source_reference(line: str) -> bool:
    """True when *line* (already known to contain the #104 Windows Open-With
    dialog marker text) reads like source code/diff/log context rather than
    a live OS dialog surfacing through a pane's terminal (issue #199).

    The false positive that motivated this: the cockpit's OWN notify
    message (in `Orchestrator._check_shell_open_dialog`) quotes the marker
    text inside an f-string, so a pane editing or `Read`-ing that exact
    source line sees the marker echoed right back at it in its own
    transcript — the tripwire matching itself. Real dialog text never
    carries a Read-tool line-number prefix, a diff marker, or surrounding
    quote characters, so any of those is treated as source-code context and
    skipped. Pure string check — cheap enough to run per matching line on
    the scanning thread, no transcript file needed to unit-test it."""
    stripped = line.strip()
    if not stripped:
        return False
    if re.match(r"^\d+[:\t]", stripped):
        return True  # Read tool / `cat -n` line-number prefix
    if stripped[0] in "+-@":
        return True  # diff hunk line or `@@` header
    if "'" in line or '"' in line:
        return True  # quoted literal / f-string
    if "_SHELL_OPEN_DIALOG_MARKER" in line:
        return True  # the constant's own name
    return False


def _log_event(event: str, **details) -> None:
    """Append a JSONL event line to runtime/events.log. Best-effort; never
    raises so an audit-log failure can't take down the orchestrator.

    #640: called hundreds of times a minute, mostly from the Qt main thread,
    and every call used to mkdir + stat + open-append-close events.log right
    there — the watchdog caught one of those opens holding the UI for 1.7s
    (disk contention during a spawn). The line is now built HERE (timestamp
    and ordering unchanged) and handed to a single background writer that
    appends in batches; `flush_events_log()` drains it (registered with
    atexit). `TAKKUB_EVENTS_LOG_SYNC=1` keeps the old inline write — the test
    suite sets it, since so many tests read events.log straight after."""
    try:
        # Read via proxy so tests that patch orchestrator.EVENTS_LOG /
        # orchestrator._EVENTS_LOG_MAX_BYTES see their patches here.
        events_log = _orch_attr("EVENTS_LOG", EVENTS_LOG)
        max_bytes = _orch_attr("_EVENTS_LOG_MAX_BYTES", _EVENTS_LOG_MAX_BYTES)
        line = json.dumps(
            {"ts": datetime.now().isoformat(timespec="seconds"), "event": event, **details},
            ensure_ascii=False,
        )
        if os.environ.get("TAKKUB_EVENTS_LOG_SYNC", "").strip() == "1":
            _append_event_lines(events_log, max_bytes, [line])
            return
        global _EVENT_PENDING
        with _EVENT_LOCK:
            _EVENT_PENDING += 1
        _EVENT_QUEUE.put((events_log, max_bytes, line))
        _ensure_event_writer()
    except Exception:
        pass


def _append_event_lines(events_log, max_bytes: int, lines: list[str]) -> None:
    try:
        ensure_runtime()
        try:
            if events_log.exists() and events_log.stat().st_size > max_bytes:
                os.replace(events_log, events_log.parent / (events_log.name + ".old"))
        except OSError:
            pass
        with open(events_log, "a", encoding="utf-8") as f:
            f.write("".join(line + "\n" for line in lines))
    except Exception:
        pass


_EVENT_QUEUE: queue.SimpleQueue = queue.SimpleQueue()
_EVENT_LOCK = threading.Lock()
_EVENT_WRITER: threading.Thread | None = None
#: Lines handed to the writer and not yet on disk. Counted under the lock at
#: enqueue and decremented after the write, so `flush_events_log` can never
#: see "empty queue" while a batch is still being written.
_EVENT_PENDING = 0


def _ensure_event_writer() -> None:
    global _EVENT_WRITER
    if _EVENT_WRITER is not None and _EVENT_WRITER.is_alive():
        return
    with _EVENT_LOCK:
        if _EVENT_WRITER is not None and _EVENT_WRITER.is_alive():
            return
        _EVENT_WRITER = threading.Thread(
            target=_event_writer_loop, daemon=True, name="events-log-writer"
        )
        _EVENT_WRITER.start()


def _event_writer_loop() -> None:
    global _EVENT_PENDING
    while True:
        batch = [_EVENT_QUEUE.get()]
        while True:
            try:
                batch.append(_EVENT_QUEUE.get_nowait())
            except queue.Empty:
                break
        # Group consecutive lines by target file (tests may repoint it);
        # order within the batch is preserved.
        start = 0
        for i in range(1, len(batch) + 1):
            if i == len(batch) or batch[i][0] != batch[start][0]:
                path, max_bytes, _ = batch[start]
                _append_event_lines(path, max_bytes, [item[2] for item in batch[start:i]])
                start = i
        with _EVENT_LOCK:
            _EVENT_PENDING -= len(batch)


def flush_events_log(timeout: float = 2.0) -> bool:
    """Block until every queued event line has been written (or *timeout*).
    Safe to call from any thread; True when nothing is left pending."""
    deadline = time.monotonic() + timeout
    while True:
        with _EVENT_LOCK:
            if _EVENT_PENDING <= 0:
                return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


atexit.register(flush_events_log)


#: #640: monotonic origin for `boot_phase` events — set once by
#: `mark_boot_start()` at the top of `app.main`. None = not a cockpit boot
#: (tests, CLI), in which case `boot_phase` stays silent.
_BOOT_T0: float | None = None


def mark_boot_start() -> None:
    """Record the process-level origin every `boot_phase` is measured from."""
    global _BOOT_T0
    import time as _time

    _BOOT_T0 = _time.monotonic()


def boot_phase(phase: str, **details) -> None:
    """#640: one `boot_phase` event per boot milestone, stamped with the
    milliseconds since `mark_boot_start()`.

    Why: a prod boot after an update took ~50 s and the owner, seeing nothing,
    relaunched it — killing a boot that was about a second from ready. The
    only milestones on record were `instance_boot`, `browser_mcp_init`,
    `transcript_prune` and `boot_lead_spawn_ready`, which left a 30 s hole
    nobody could attribute, and the stall watchdog only starts AFTER the main
    window is built, so it was blind to that hole too. These events close it:
    every boot now says where its time went. No-op outside a real boot."""
    if _BOOT_T0 is None:
        return
    import time as _time

    _log_event(
        "boot_phase",
        phase=phase,
        t_ms=int((_time.monotonic() - _BOOT_T0) * 1000),
        **details,
    )


def prune_old_transcripts(max_age_days: int = _TRANSCRIPT_RETENTION_DAYS) -> int:
    """Delete `*.transcript.log` files under runtime/sessions older than
    *max_age_days* (by mtime). Keeps `.md` session notes. Best-effort: never
    raises, returns the number of files removed."""
    import time as _time

    sessions = RUNTIME_DIR / "sessions"
    if not sessions.is_dir():
        return 0
    cutoff = _time.time() - max_age_days * 86_400
    removed = 0
    bytes_freed = 0
    try:
        for p in sessions.rglob("*.transcript.log"):
            try:
                st = p.stat()
                if st.st_mtime < cutoff:
                    bytes_freed += st.st_size
                    p.unlink()
                    removed += 1
            except OSError:
                continue
    except OSError:
        pass
    if removed:
        _log_event(
            "transcript_prune",
            removed=removed,
            mb_freed=round(bytes_freed / 1_048_576, 1),
            max_age_days=max_age_days,
        )
    return removed


def scan_artifacts(
    project_paths: list[pathlib.Path],
    since_ts: float,
    *,
    limit: int = 100,
) -> list[dict]:
    """Scan project paths for files modified at or after `since_ts`.

    Returns list[{path, mtime_ts, mtime_rel}] sorted by mtime descending,
    capped at `limit`. Skips symlinks, directories, and any path whose parts
    contain a name from _HARVEST_EXCLUDE_DIRS. Non-existent or unreadable
    paths are silently skipped.
    """
    found: list[tuple[float, pathlib.Path]] = []
    seen: set[pathlib.Path] = set()
    now = time.time()

    for base in project_paths:
        if not base.exists():
            continue
        try:
            for root, dirnames, filenames in os.walk(base, followlinks=False):
                dirnames[:] = [d for d in dirnames if d not in _HARVEST_EXCLUDE_DIRS]
                for fname in filenames:
                    p = pathlib.Path(root) / fname
                    if p.is_symlink():
                        continue
                    if p in seen:
                        continue
                    seen.add(p)
                    if any(part in _HARVEST_EXCLUDE_DIRS for part in p.parts):
                        continue
                    try:
                        mtime = p.stat().st_mtime
                    except OSError:
                        continue
                    if mtime >= since_ts:
                        found.append((mtime, p))
        except OSError:
            continue

    found.sort(key=lambda t: t[0], reverse=True)
    del found[limit:]

    result: list[dict] = []
    for mtime, p in found:
        age = now - mtime
        if age < 60:
            rel = f"{int(age)}s ago"
        elif age < 3600:
            rel = f"{int(age // 60)}m ago"
        else:
            rel = f"{int(age // 3600)}h ago"
        result.append({"path": str(p), "mtime_ts": mtime, "mtime_rel": rel})
    return result


def _teammate_tier(role_name: str) -> tuple[str, str, str]:
    """Return the configured ``(model, effort, fallback)`` role tier.

    The model and fallback IDs are Claude-specific. The low/medium/high effort
    value is also consumed by non-Claude providers whose ProviderSpec declares
    a supported session-scoped effort argument.
    """
    return _ROLE_MODEL_TIERS.get(role_name, _DEFAULT_TEAMMATE_TIER)


def _lead_model_override() -> str | None:
    """Explicit `--model` for the Lead pane, or None to inherit the user default.

    The Lead normally spawns with no `--model` flag and rides the owner's
    default model. On a Max account that default is often the `[1m]`
    1M-context variant — fine on Max, but a hard error on Pro ("Usage credits
    required for 1M context"). When the owner has marked the install as Pro
    (see plan_tier), pin the Lead to a standard-context model so it doesn't
    inherit a 1M default and fail. Max → None (unchanged: inherit user default).

    Env override TAKKUB_PRO_LEAD_MODEL swaps the pinned model per-install; set
    it to empty to disable the pin even under Pro (inherit user default again).
    """
    from . import plan_tier

    if not plan_tier.is_pro():
        return None
    return os.environ.get("TAKKUB_PRO_LEAD_MODEL", plan_tier.PRO_LEAD_MODEL).strip() or None


def _sanitize_pane_text(text: str) -> str:
    """Strip control sequences that could break out of bracketed-paste mode.

    A message body containing ``\\x1b[201~`` closes the bracketed-paste bracket
    early, letting the rest of the content execute as raw terminal input in any
    pane running with ``--dangerously-skip-permissions``. Strip both the opening
    and closing bracket sequences plus every C0/C1 control byte (incl. bare ESC,
    CR, and 8-bit CSI/OSC/DCS introducers) so every write path (send,
    _notify_lead, task inject) is safe regardless of input length.

    TAB and LF are preserved — both are intentional in multi-line task bodies and
    neither submits the input in bracketed-paste mode.
    """
    # Remove bracketed-paste control sequences first so their printable tail
    # ("[200~") goes together with its ESC before the blanket control strip.
    text = text.replace(_PASTE_END, "").replace(_PASTE_START, "")
    # Strip C0 control bytes (incl. ESC + CR), DEL, and 8-bit C1 controls.
    text = _CONTROL_STRIP.sub("", text)
    return text


def _paste_payload(text: str) -> str:
    """Return `text` wrapped in bracketed-paste escapes when long enough.

    Used by every cockpit-driven write into a pane's PTY (Lead's task
    specs, peer-to-peer takkub send, slash-command injection). Short
    inputs are returned unchanged so single-character prompts still
    feel like typing rather than a paste burst.
    """
    # M6#28: strip any embedded bracketed-paste markers from the content first.
    # An attacker-influenced task/message carrying an ESC[201~ end-marker would
    # otherwise terminate paste mode early, and the bytes after it (including a
    # \r) would be interpreted as LIVE keystrokes — auto-submitting an injected
    # command into the pane's TUI. The markers are never legitimate content, so
    # removing them is always safe (do it regardless of length, since the short
    # path writes the text straight through too).
    if _PASTE_START in text or _PASTE_END in text:
        text = text.replace(_PASTE_START, "").replace(_PASTE_END, "")
    # Multiline always takes the bracketed path regardless of length (PR #149,
    # @than-aa): a raw LF written to the PTY *is* Enter at the TUI layer (see
    # `lead_draft_state._ENTER_BYTES`, which counts 0x0A as submit), and
    # `_sanitize_pane_text` deliberately preserves \n in multi-line bodies. So a
    # short multi-line payload — a merged done-notice digest, a `takkub send`
    # message — used to submit at its first newline and arrive chopped across
    # turns. Bracketing it keeps the whole block atomic.
    if "\n" not in text and len(text) < BRACKETED_PASTE_THRESHOLD:
        return text
    return _PASTE_START + text + _PASTE_END


def _rewrite_task_for_codex(task: str) -> str:
    """Prepend an unambiguous override notice when sending a task to a codex pane.

    Codex tends to over-interpret Lead's standard
    `[ROLE: ... ห้าม spawn subagent เอง เว้นแต่ ... --mode subagent]` prefix as forbidding any external
    orchestration — including the mandatory `takkub done` shell command.
    The planted AGENTS.md tries to prevent this but loses to the more-
    proximal inline ROLE prefix. We inject a same-proximity clarification
    before the task so the override cannot be ranked below the constraint.
    Idempotent: if the notice marker is already present we return unchanged
    (e.g. orchestrator replays the stored task after auto-respawn).
    #585: When a budget block is present on line 1, ensure the budget block
    remains line 1 with _CODEX_TASK_NOTICE placed directly below it.
    """
    if _CODEX_TASK_NOTICE in task:
        return task
    from . import task_scope

    for block in task_scope.BUDGET_BLOCKS.values():
        if task.startswith(block):
            rest = task[len(block) :].lstrip("\r\n")
            return f"{block}\n\n{_CODEX_TASK_NOTICE}{rest}"
    return _CODEX_TASK_NOTICE + task


# Verify/gate roles whose FAILING result should route back into a fix loop via
# `takkub done --fail`. critic is excluded on purpose: design critique always
# proposes improvements (it never "passes/fails"), so a --fail hint would make it
# always report failure.
_VERIFY_ROLES: frozenset[str] = frozenset({"qa", "reviewer"})

_VERIFY_FAIL_APPENDIX = (
    "\n\n------ verify reporting ------\n"
    "ถ้า verify/test **ไม่ผ่าน** (fail / regression / blocking issue): รายงานด้วย\n"
    '      takkub done --fail "<สรุป fail + root cause ถ้ารู้>"\n'
    "แทน `takkub done` ปกติ → Lead จะเสนอ fix loop ให้อัตโนมัติ "
    "(ผ่านหมด = `takkub done` ปกติ)"
)


_REPORT_RULES_MARKER = "------ กติกา report ------"
_REPORT_RULES_APPENDIX = (
    f"\n\n{_REPORT_RULES_MARKER}\n"
    "งานนี้พูดถึง `takkub report` — อ่านก่อนเริ่ม จะได้ไม่ต้องรื้อตอนจบ:\n"
    "1. **`takkub report publish|build` เป็นคำสั่งของ Lead เท่านั้น** — pane รันไม่ได้ "
    "(ติด role gate) · คุณทำไฟล์ให้เสร็จแล้วบอก path กลับมาใน `takkub done` "
    "แล้ว Lead จะ publish ให้เอง\n"
    "2. **ไฟล์รายงานต้อง standalone** — ห้ามมี `<script src>` / `<link href>` / `<img src>` "
    "ที่ชี้ออกนอกไฟล์ (รวมเว็บฟอนต์ Google Fonts และ CDN ทุกชนิด) ห้ามมี `@import` หรือ "
    "`url()` ที่ชี้ออกนอก · ใส่ CSS/JS ทุกอย่าง inline และใช้ font stack ของระบบ "
    "ไม่งั้น publish จะถูกปฏิเสธทั้งไฟล์"
)


def _append_report_rules_hint(task: str) -> str:
    """#653: a report task used to learn the two rules that shape it only
    AFTER the report was written — the pane discovered `takkub report` is
    Lead-only when it tried to publish, and Lead then discovered the
    standalone rule when the finished file was rejected over three lines of
    Google Fonts. Both are stated up front now.

    Only fires for a task that actually mentions the command. Idempotent
    (marker-guarded) so an auto-respawn replay doesn't stack copies.
    """
    if "takkub report" not in (task or ""):
        return task
    if _REPORT_RULES_MARKER in task:
        return task
    return task + _REPORT_RULES_APPENDIX


def _append_verify_fail_hint(task: str, base_role: str) -> str:
    """For verify roles (qa/reviewer), append the `takkub done --fail` reporting
    instruction so a failed check routes back into a Lead-proposed fix loop.

    No-op for non-verify roles. Idempotent (marker-guarded) so the orchestrator
    replaying a stored task on auto-respawn doesn't stack duplicate copies.
    """
    if base_role not in _VERIFY_ROLES:
        return task
    if "verify reporting" in task:
        return task
    return task + _VERIFY_FAIL_APPENDIX


# Composed payloads shorter than this paste directly, same as before the
# file-based handoff existed — short tasks never hit paste-swallow issues
# and a pointer would just add a hop for no reason. Measured on the fully
# composed payload (goal block + role decl + verify hint), matching the
# final-review note (issue #1).
TASK_HANDOFF_THRESHOLD = 400


def _task_handoff_dir(project_ns: str) -> pathlib.Path:
    """Return today's task-handoff directory for *project_ns*, creating it.

    Mirrors ``_build_transcript_path``'s ``runtime/sessions/<date>/<project>/``
    convention. No ``<session>`` path segment: at assign time there is no
    live ``PaneState.session_uuid`` yet (the pane hasn't spawned/attached a
    claude session), so the file is addressed by timestamp+role only — good
    enough to be unique per assign (issue #1 final-review note).
    """
    day = RUNTIME_DIR / "tasks" / project_ns / datetime.now().strftime("%Y-%m-%d")
    try:
        day.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return day


def _task_handoff_pointer(
    task: str,
    project_ns: str,
    role_name: str,
    *,
    supports_file_read: bool = True,
    scope: str | None = None,
    force: bool = False,
) -> tuple[str, str | None]:
    """Persist a task and return ``(short_pointer, file_path)``.

    ``force=True`` persists short assignments too. Without it, a short
    body passes through. ``supports_file_read=False`` is retained for
    adapters with no filesystem access; production providers can use a
    structured reader or a quoted shell read command.

    Keep the original task in PaneState for recovery. On a write failure,
    return ``(task, None)`` so callers can reject delivery; production must
    never use that fallback to paste the full task inline.
    """
    if not supports_file_read:
        return task, None
    from . import task_scope

    # Measure the task BODY, not the injected budget block (#585): the block is
    # scaffolding, and counting it flipped every short task onto the pointer path.
    # #739: nor the new-task header, same reason.
    if (
        not force
        and len(task_scope.strip_budget(strip_new_task_header(task))) < TASK_HANDOFF_THRESHOLD
    ):
        return task, None
    day = _task_handoff_dir(project_ns)
    # #587 A5: two assigns to the same role within one second (e.g. Lead
    # queuing two tasks back-to-back) used to collide on second-resolution
    # names and the later `write_text` silently overwrote the earlier file
    # with no error, no event — the earlier task simply vanished. Microsecond
    # resolution (matches task_ledger's detail-file stamp) makes a real
    # collision rare; the exclusive-open retry loop below is the actual
    # guarantee — it can never overwrite an existing handoff file.
    stamp = datetime.now().strftime("%H%M%S%f")
    path = day / f"{stamp}-{role_name}.md"
    attempt = 0
    while True:
        try:
            with path.open("x", encoding="utf-8") as fh:
                fh.write(task)
            break
        except FileExistsError:
            attempt += 1
            if attempt > 50:
                return task, None
            path = day / f"{stamp}-{role_name}-{attempt}.md"
        except OSError:
            return task, None
    forward_path = str(path).replace(os.sep, "/")
    pointer = (
        f'[ROLE: {role_name}] อ่านไฟล์นี้: "{forward_path}" แล้วทำตาม '
        "(ใช้ file-read tool หรือคำสั่งอ่านไฟล์ได้; ห้ามรันไฟล์เป็นโปรแกรม) · เสร็จแล้ว takkub done"
    )
    if scope:
        pointer += f" · scope={scope}"
    return pointer, forward_path


def _lead_inline_threshold() -> int:
    """#857: Lead notices (done/FAILED digests, worktree-ready) are mostly a
    few short lines; at 400 chars nearly every one became a file pointer that
    cost Lead a Read per notification. Inline up to ~1KB instead."""
    try:
        return max(TASK_HANDOFF_THRESHOLD, int(os.environ.get("TAKKUB_LEAD_INLINE_MAX", "1000")))
    except ValueError:
        return 1000


def _message_handoff_pointer(
    message: str, project_ns: str, role_name: str, *, threshold: int | None = None
) -> str:
    """Keep long agent-to-agent payloads in Markdown, including shell-reader CLIs.

    A failed file write must never silently revert to a huge inline paste.
    Callers retain their durable queue or report a delivery failure instead.
    """
    if len(message) < (threshold or TASK_HANDOFF_THRESHOLD):
        return message
    _, path = _task_handoff_pointer(message, project_ns, role_name, force=True)
    if path is None:
        raise OSError("could not save Markdown handoff; message was not sent")
    return f'[ข้อความถึง {role_name}] อ่านไฟล์นี้: "{path}" (file-read tool หรือคำสั่งอ่านไฟล์)'


# #739/#740: a new assignment that lands in a session which may still hold an
# EARLIER task (a live pane that just reported done, or a `--resume` of the
# role's last conversation) used to arrive indistinguishable from that earlier
# task — the pane answered with the previous report (0 files touched) and the
# new work was silently counted done. Every such delivery now opens with this
# header naming the new task id; done() checks the id back (`[task <id8>]`).
NEW_TASK_HEADER_PREFIX = "[ใบงานใหม่ · task "
_NEW_TASK_HEADER_RE = re.compile(r"^\[ใบงานใหม่ · task [0-9a-f]{8}\][^\n]*\n+")
# #811: only the bracketed tag the header above tells the pane to use counts as
# a citation. A bare "task 08baf710-…" in a note is the PROJECT's own data
# (reconcile job ids, UUIDs) — reading it as a cockpit task id dropped real
# dones as "task เก่า" and left the pane busy with new work queued (#812).
TASK_ID_TAG_RE = re.compile(
    r"\[(?:ใบงานใหม่\s*·\s*)?task\s+([0-9a-f]{8,32})\]",
    re.IGNORECASE,
)


def extract_cited_task_ids(text: str) -> set[str]:
    """Extract cited 8-hex task ids from text — only the bracketed forms
    `[task <id>]` / `[ใบงานใหม่ · task <id>]` (#811)."""
    if not text:
        return set()
    found = set()
    for m in TASK_ID_TAG_RE.finditer(text):
        cand = m.group(1)[:8].lower()
        if re.fullmatch(r"[0-9a-f]{8}", cand):
            found.add(cand)
    return found


def new_task_header(task_id: str, prev_task_id: str | None = None) -> str:
    """One-line header for a task delivered into a session that may carry an
    earlier one (see `NEW_TASK_HEADER_PREFIX`)."""
    tid = (task_id or "")[:8]
    prev = f" (ใบก่อน task {prev_task_id[:8]} ปิดไปแล้ว)" if prev_task_id else ""
    return (
        f"{NEW_TASK_HEADER_PREFIX}{tid}] นี่คือใบงานใหม่ แยกจากงานที่ทำ/รายงานไปแล้วใน "
        f"session นี้{prev} — ห้ามตอบด้วยผลของงานเดิม อ่านเนื้องานข้างล่างทั้งหมดแล้วลงมือทำจริง "
        f"· ตอน takkub done ให้ขึ้นต้นโน้ตด้วย [task {tid}]\n\n"
    )


# #739/#740: an implementation task reported done this soon after assign with
# nothing changed is almost certainly the previous task's report replayed —
# both prod incidents closed in 21-27 s.
STALE_DONE_WINDOW_S = max(0.0, float(os.environ.get("TAKKUB_STALE_DONE_WINDOW_S", "120")))
# Wording a pane uses when it re-serves an earlier report instead of doing the
# new work ("รายงานรอบก่อนยังใช้ได้", "same as the previous report").
_STALE_REPORT_RE = re.compile(
    r"รอบก่อน|ใบก่อน|ใบเก่า|งานเดิม|เช็คซ้ำ|ตรวจซ้ำ|รายงานเดิม|ยังใช้ได้"
    r"|previous (?:task|report|round|run)|already (?:done|reported|completed)|same as before",
    re.IGNORECASE,
)


def stale_done_reasons(
    note: str,
    *,
    task_id: str | None,
    files_touched: int | None,
    elapsed_s: float | None,
    implementation: bool,
) -> list[str]:
    """Why a `done` looks like it belongs to an EARLIER task than *task_id*
    (empty list = nothing suspicious). Advisory only — done() still records
    the report, it just stops it from closing the task silently."""
    reasons: list[str] = []
    tid = (task_id or "")[:8].lower()
    cited = extract_cited_task_ids(note or "")
    if re.fullmatch(r"[0-9a-f]{8}", tid) and cited and tid not in cited:
        reasons.append(f"โน้ตอ้าง task {', '.join(sorted(cited))} ไม่ใช่ {tid}")
    if implementation and files_touched == 0:
        if elapsed_s is not None and elapsed_s < STALE_DONE_WINDOW_S:
            reasons.append(f"done ภายใน {int(elapsed_s)} วิหลังรับใบ implement แต่แตะ 0 ไฟล์")
        elif _STALE_REPORT_RE.search(note or ""):
            reasons.append("แตะ 0 ไฟล์และโน้ตอ้างผล/งานรอบก่อน")
    return reasons


def strip_new_task_header(text: str) -> str:
    """*text* without a leading `new_task_header` line (task-intent checks
    must read Lead's task, not the delivery header)."""
    return _NEW_TASK_HEADER_RE.sub("", text or "", count=1)


# #273: how long after assign a `done --fail` may still plausibly be about
# the pointer delivery itself, not the actual work. Real work — success or
# genuine failure — essentially never completes this fast; a report inside
# this window plus the wording check below is what distinguishes "couldn't
# open the handoff file" from an unusually-quick real task failure.
DELIVERY_POINTER_FAILURE_WINDOW_SEC = 120.0

# Matches the EXACT wording `_task_handoff_pointer` put in the pointer text
# above ("เครื่องมืออ่านไฟล์ของคุณ (file-read tool)"), plus its natural English
# echo — a pane reporting it can't act on that instruction quotes it back
# rather than inventing new phrasing. Provider-agnostic on purpose: this
# matches what COCKPIT ITSELF said, not any one CLI's own error text, so it
# keeps working regardless of which provider hits the gap.
_DELIVERY_POINTER_FAILURE_RE = re.compile(
    r"(file-?read\s*tool|เครื่องมืออ่านไฟล์)",
    re.IGNORECASE,
)


def is_delivery_pointer_failure(note: str, task_file: str | None, elapsed_sec: float) -> bool:
    """True when a `done --fail` report is really a TASK-DELIVERY failure
    (issue #273) — the pane couldn't open the file-pointer handoff
    `_task_handoff_pointer` wrote, so the assigned work never started —
    rather than a genuine failure of that work.

    Requires BOTH signals so a real (if unusually fast) task failure is
    never misclassified:
      - structural: this assign actually used the pointer mechanism
        (``task_file`` is not None) AND the report landed within
        ``DELIVERY_POINTER_FAILURE_WINDOW_SEC`` of the assign;
      - textual: the note echoes the pointer's own "file-read tool" wording.

    Production pointers explicitly allow structured readers and shell read
    commands. This check still distinguishes an unreadable handoff from
    failure of the assigned work, so Lead can diagnose delivery first.
    """
    if not task_file:
        return False
    if elapsed_sec > DELIVERY_POINTER_FAILURE_WINDOW_SEC:
        return False
    return bool(_DELIVERY_POINTER_FAILURE_RE.search(note or ""))


def _append_worktree_hint(
    task: str, branch: str, post_create: tuple[str, ...] = (), port: int = 0
) -> str:
    """For a `--isolation worktree` pane, append the commit-on-your-branch
    instruction (issue #81), plus the project's postCreate setup commands.

    Teammate role policy says "อย่า commit เอง รอ Lead" — correct for the SHARED
    tree, but on an isolated worktree the pane MUST commit its own branch or the
    done() finalize finds 0 commits + a dirty tree and can only keep-and-warn
    instead of sending the Lead a merge proposal (found live in the first e2e:
    backend staged the file then refused to commit, citing that policy). This
    hint scopes the override to the isolated branch only.

    postCreate commands (P2.2) run in the PANE's own shell rather than on the
    orchestrator's Qt thread: `pnpm install` can take minutes, the pane makes
    the output visible to the user, and a hang stalls one agent instead of the
    cockpit. Idempotent (marker-guarded) so auto-respawn replay doesn't stack.
    """
    if "workspace isolation" in task:
        return task
    setup = ""
    if post_create:
        cmds = "\n".join(f"  {c}" for c in post_create)
        setup = (
            "\n**ก่อนเริ่มงาน** รัน setup ของ worktree นี้ให้จบก่อน (ตามลำดับ · "
            "ถ้าตัวไหน fail ให้รายงาน Lead ผ่าน takkub send แล้วทำงานต่อเท่าที่ทำได้):\n"
            f"{cmds}\n"
        )
    if port:
        setup += (
            f"\n**dev server ของ worktree นี้ = port {port} เท่านั้น** "
            f"(`export PORT={port}` หรือ flag ของ framework) — ห้ามใช้ port default "
            "ของโปรเจค เพราะ pane อื่นใช้อยู่ · long-running ต้อง background เสมอ "
            f"(`nohup ... > /tmp/dev-{port}.log 2>&1 &`)\n"
        )
    return task + (
        "\n\n------ workspace isolation ------\n"
        f"คุณทำงานบน **git worktree + branch แยกของคุณเอง** (`{branch}`) — "
        "เมื่องานเสร็จ **ต้อง `git add` + `git commit` บน branch นี้ด้วยตัวเอง** "
        "(นโยบาย 'รอ Lead commit' ใช้กับ shared tree เท่านั้น — branch นี้ override) "
        "ถ้าต้องการงานล่าสุดจาก base ให้ `git merge <base-branch>` เข้า branch นี้เองได้ "
        "(#385 — worktree ของคุณเท่านั้น) · push ได้เฉพาะ branch นี้แบบระบุชื่อ "
        f"(`git push -u origin {branch}` — ห้าม force, #438) เมื่อ task ต้องให้ CI ตรวจก่อน done · "
        "ห้าม switch branch/rebase · "
        "ห้ามสร้าง symlink หรือ NTFS junction เองเด็ดขาด (#796) — หากต้องการ dependency ให้แจ้ง Lead หรือรัน setup · "
        "Lead จะ review + merge กลับ base "
        "หลังคุณ `takkub done`" + setup
    )


def _enter_delay_ms(payload: str) -> int:
    """Pick the post-write delay before sending Enter to submit input.

    Short/typed payloads use the snappy typing delay. Bracketed pastes use a
    base delay that grows with payload size — large pastes take longer to
    render their placeholder, and an Enter sent before the render completes is
    consumed inside the paste buffer instead of submitting (issue #22)."""
    if not payload.startswith(_PASTE_START):
        return _TYPING_ENTER_DELAY_MS
    kb = len(payload.encode("utf-8")) // 1024
    return min(_PASTE_ENTER_DELAY_MS + kb * _PASTE_PER_KB_DELAY_MS, _PASTE_MAX_ENTER_DELAY_MS)


def _render_daily_digest(
    project: str,
    when: datetime,
    sessions: list[tuple[str, str, str]],
    decisions: list[dict] | None = None,
    overdue_reviews: list[dict] | None = None,
) -> str:
    """Render one Finish-Job digest section for a project.

    `sessions` is a list of (HHMMSS, role, note_first_line) tuples
    drawn from `runtime/sessions/<date>/<project>/*.md`. Most recent
    first so the user scanning the daily note sees the latest work
    at the top.

    `decisions` (optional) is a list of {timestamp, heading, ...}
    dicts from `chatlog_scanner.extract_decisions` — assistant
    messages with H2 headings that look like recap / structured
    output. Surfaces under a "Decisions today" sub-bullet so the
    user can scan what was decided without opening any pane.

    Output is a single H2 section so multiple Finish Job invocations
    on the same day (different projects, different times) can append
    without clobbering each other.
    """
    lines: list[str] = []
    lines.append(f"## `{project}` · wrapped at {when.strftime('%H:%M:%S')}")
    lines.append("")
    if not sessions:
        lines.append("_No `takkub done` events recorded today for this project._")
        lines.append("")
    else:
        lines.append(f"**Sessions completed today: {len(sessions)}**")
        lines.append("")
        for stamp, role, note in sessions:
            # First line of the note is the human summary; collapse multi-line
            # notes to one line so the daily file stays scannable.
            first = (note or "").strip().splitlines()[0] if (note or "").strip() else ""
            if first:
                lines.append(f"- `{stamp}` **{role}** — {first}")
            else:
                lines.append(f"- `{stamp}` **{role}**")
        lines.append("")
    if decisions:
        lines.append(f"**Decisions today: {len(decisions)}**")
        lines.append("")
        for d in decisions:
            ts = d.get("timestamp") or ""
            ts_short = ts.replace("T", " ")[:16] if ts else ""
            heading = (d.get("heading") or "").strip()
            if heading:
                lines.append(f"- `{ts_short}` {heading}")
        lines.append("")
    if overdue_reviews:
        lines.append(f"**Backlog awaiting review (over 24h): {len(overdue_reviews)}**")
        lines.append("")
        for item in overdue_reviews:
            item_id = item.get("id", "?")
            lines.append(f"- [{item_id}] {item.get('title', '')} — `takkub backlog done {item_id}`")
        lines.append("")
    return "\n".join(lines)


def _render_hot_md(
    panes_by_project: dict[str, dict[str, str]],
    active_project_name: str | None,
    recent_sessions: list[tuple[str, str, str]],
    now: datetime,
    hook_counts: dict[str, int] | None = None,
    friction: dict[str, int] | None = None,
) -> str:
    """Compose the body of `<vault>/hot.md` — the "what's happening
    right now in cockpit" snapshot the user opens to orient themselves.

    Inputs are plain values (no Pane / PtySession refs) so this can be
    unit-tested without spinning up Qt. `panes_by_project` is
    `{project: {role: state}}`. `recent_sessions` is a list of
    `(project, role, filename)` tuples — most recent first.
    `hook_counts` is `{hook_bucket: count}` from
    `chatlog_scanner.count_hook_fires` — surfaces noisy hooks
    (GateGuard, cost-critical, loop-warning, etc.) so the user can
    spot which hook is more annoying than useful and decide whether
    to mute it via ECC_DISABLED_HOOKS.
    """
    lines: list[str] = []
    lines.append("# Hot — cockpit live state")
    lines.append("")
    lines.append(f"_Last updated: {now.isoformat(timespec='seconds')}_")
    lines.append("")

    if active_project_name:
        lines.append(f"**Active project:** `{active_project_name}`")
    else:
        lines.append("**Active project:** _(none — projects.json `active` unset)_")
    lines.append("")

    if not panes_by_project:
        lines.append("## Panes")
        lines.append("")
        lines.append("_No projects open in cockpit._")
        lines.append("")
    else:
        lines.append("## Panes")
        lines.append("")
        for project in sorted(panes_by_project):
            lines.append(f"### `{project}`")
            roles = panes_by_project[project]
            if not roles:
                lines.append("- _(no panes)_")
            else:
                for role in sorted(roles):
                    lines.append(f"- **{role}** — {roles[role]}")
            lines.append("")

    lines.append("## Recent `takkub done` (last 10)")
    lines.append("")
    if not recent_sessions:
        lines.append("_(no done events this session)_")
    else:
        for project, role, fname in recent_sessions[:10]:
            lines.append(f"- `{project}` · **{role}** · {fname}")
    lines.append("")

    # Hook noise meter — only render the section when there's
    # something to report so a quiet day doesn't get a wall of zeros.
    if hook_counts:
        lines.append("## Hook noise today")
        lines.append("")
        # Loudest hook first so the eye lands on the worst offender.
        for hook, count in sorted(hook_counts.items(), key=lambda kv: kv[1], reverse=True):
            lines.append(f"- **{hook}** — {count}")
        lines.append("")

    # Friction heatmap — surface "user corrected claude" and
    # "claude retried the same tool 3+ times" so the user sees
    # where workflow was rough. Same omit-when-empty rule.
    if friction and any(friction.values()):
        lines.append("## Friction today")
        lines.append("")
        c = int(friction.get("corrections", 0))
        r = int(friction.get("tool_retries", 0))
        if c:
            lines.append(f"- **user corrections** — {c}")
        if r:
            lines.append(f"- **tool retry storms** — {r}")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(
        "_Auto-written by agent-takkub orchestrator every "
        f"{_HOT_MD_INTERVAL_MS // 1000}s. Edit-safe target is the project "
        "page; this file is overwritten on each tick._"
    )
    lines.append("")
    return "\n".join(lines)


def _project_root_dir(project: str) -> pathlib.Path | None:
    """The project's own root — the common parent directory of every path
    configured for `project` (mirrors the "common parent" step of
    `config.lead_cwd()`, but is not role-restricted).

    A monorepo-style project configures per-role paths (`web`, `api`, …)
    that all live under one shared root; a cwd landing exactly on that root
    is already implied to be legitimate (it's the parent of everything the
    project *does* allow), so any role — not just Lead — may use it.
    Returns None when the project has no configured paths, or when their
    common parent doesn't exist on disk.
    """
    roots = _allowed_project_roots(project)
    if not roots:
        return None
    try:
        common = pathlib.Path(os.path.commonpath([str(p) for p in roots]))
    except ValueError:
        return None
    if common.is_dir() and common.parent != common:
        return common
    return None


def _cwd_within_project(cwd: str, project: str, role_name: str) -> bool:
    """True when `cwd` resolves under one of `project`'s configured roots
    (or the project's own root — see `_project_root_dir`).

    The cockpit repo-root bypass is intentionally restricted to Lead: teammates
    of unrelated projects must not inherit Lead's self-edit privileges.
    """
    # Read REPO_ROOT from the config module at call time so tests that
    # monkeypatch config.REPO_ROOT (or orch.REPO_ROOT) are honoured.
    from .config import REPO_ROOT as _repo_root

    target = pathlib.Path(cwd).resolve()
    if role_name == LEAD.name and (
        target == _repo_root.resolve() or _repo_root.resolve() in target.parents
    ):
        return True
    # Per-pane git worktrees (issue #81) live under the cockpit-managed root
    # (<DATA_HOME>/worktrees/<project>), NOT under a configured project path, so
    # they'd fail the check below. They are a controlled location the
    # orchestrator itself creates for THIS project, so allow a cwd resolving
    # under this project's managed worktree root.
    try:
        from .worktree_manager import worktree_root

        wt_root = worktree_root(project)
        if target == wt_root or wt_root in target.parents:
            return True
    except Exception:
        pass
    if any(target == root or root in target.parents for root in _allowed_project_roots(project)):
        return True
    # #419: the cockpit-level skills store is a legal target for every role
    # of every project, so Lead can delegate "write a global skill" via
    # `takkub assign --cwd <GLOBAL_SKILLS_HOME>` instead of authoring it by
    # hand (which the Lead rules forbid). Read from config at call time so a
    # monkeypatched home is honoured.
    try:
        from .config import global_skills_dir

        g = global_skills_dir()
        if target == g or g in target.parents:
            return True
    except Exception:
        pass
    project_root = _project_root_dir(project)
    return project_root is not None and (target == project_root or project_root in target.parents)


def _decision_note_project_label(project: str, cwd: str | None, role_name: str) -> str:
    """#546: the project label used for `_save_decision_note`'s on-disk
    session file, vault mirror, and knowledge-base distillation — NOT the
    pane's own runtime `project_ns` (pane registry / resource governor /
    wait / digest all keep using that unchanged; this only affects where
    the DONE report gets filed for later discovery).

    A role assigned with an explicit ``--cwd`` that resolves OUTSIDE every
    root `project` has registered (a genuine cross-repo ad-hoc task, e.g.
    `assign --cwd <unrelated-repo> ...` with no matching `--project`) used
    to file its session note under `project` anyway — searching later by
    the repo actually touched found nothing (real incident: a backend/
    devops task done against `weid_gateway_api` filed under the Lead's
    then-active project `customer_centric_web`). Falls back to `project`
    unchanged whenever `cwd` is missing/unresolvable or already inside one
    of `project`'s configured paths — the common, correctly-attributed
    case — so this only ever diverges for the genuinely cross-repo case.
    """
    if not cwd:
        return project
    try:
        if _cwd_within_project(cwd, project, role_name):
            return project
    except Exception:
        return project
    try:
        from .config import slugify_project_name

        label = slugify_project_name(pathlib.Path(cwd).resolve().name)
    except Exception:
        return project
    return label or project


def _resolve_pane_pretrust_root(cwd: str, project: str) -> pathlib.Path | None:
    """The narrowest project-registered root that *cwd* resolves under, for
    pre-trusting a claude-backed pane's spawn cwd (#476 — the generalization
    of #444 to plain ``assign --cwd``, not just ``--isolation worktree``).

    Only ever returns a root `_cwd_within_project` would already have
    accepted for *some* role of *project* — one of `_allowed_project_roots`
    or their common `_project_root_dir` — never the raw *cwd* itself, so a
    caller writing this into Claude Code's ``.claude.json`` (see
    `worktree_manager.pre_trust_pane_cwd`) never trusts a path just because a
    role happened to be pointed at it. Returns None when *cwd* is not under
    anything registered, or when it falls under this project's managed
    worktree root — that case is already covered by the wider shared
    `worktree_manager.pre_trust_worktrees_root`, and an extra narrower write
    here would only be redundant.

    "Narrowest" (not automatically the widest `_project_root_dir`) matters
    for a monorepo-style project with several disjoint registered paths —
    trusting the specific one *cwd* actually falls under is the smaller,
    more defensible scope."""
    try:
        target = pathlib.Path(cwd).resolve()
    except OSError:
        return None
    try:
        from .worktree_manager import worktree_root

        wt_root = worktree_root(project)
        if target == wt_root or wt_root in target.parents:
            return None
    except Exception:
        pass

    candidates = list(_allowed_project_roots(project))
    proot = _project_root_dir(project)
    if proot is not None:
        candidates.append(proot)

    best: pathlib.Path | None = None
    for root in candidates:
        try:
            root_r = root.resolve()
        except OSError:
            continue
        if target == root_r or root_r in target.parents:
            if best is None or len(str(root_r)) > len(str(best)):
                best = root_r
    return best


def _describe_valid_project_cwds(project: str) -> str:
    """Human-readable list of cwds that are legal for `project` — its
    per-role configured paths plus its own root, if one resolves (see
    `_project_root_dir`). Used to make "cwd rejected" errors actionable
    instead of just naming the bad path.

    A single-path project's root *is* that one configured path (the common
    parent of one path is itself), so appending it as a separate "(project
    root)" entry would just print the same path twice (#150). Only append
    when the root doesn't already match one of the configured paths; when it
    does, label that existing entry instead of duplicating it.
    """
    roots = _allowed_project_roots(project)
    project_root = _project_root_dir(project)
    valid_paths = [
        f"{p} (project root)" if project_root is not None and p == project_root else str(p)
        for p in roots
    ]
    if project_root is not None and project_root not in roots:
        valid_paths.append(f"{project_root} (project root)")
    try:
        from .config import global_skills_dir

        valid_paths.append(f"{global_skills_dir()} (global skills, #419)")
    except Exception:
        pass
    return ", ".join(valid_paths) if valid_paths else "(no paths configured for this project)"


def cwd_validation_error(cwd: str, project: str, role_name: str) -> str | None:
    """None when `cwd` is a legal spawn/assign target for `role_name` in
    `project`; otherwise a human-readable error naming the valid paths.

    Single source of truth for the "cwd escapes project" rejection —
    called from both the synchronous CLI-facing check (`cli_server.py`,
    before the request is acknowledged) and the async spawn-time safety net
    (`spawn_engine.py`, for callers that reach `assign()`/`spawn()` directly
    without going through the socket, e.g. worktree/auto-respawn paths).
    """
    if _cwd_within_project(cwd, project, role_name):
        return None
    return (
        f"cwd '{cwd}' is outside project '{project}' paths. "
        f"valid paths: {_describe_valid_project_cwds(project)}"
    )


# #422 item 1 — closed vocabulary for WHY a watchdog recovery fired. Every
# `*_pane_recover` event carries exactly one of these in `reason` so
# `takkub ma` / auto-issue can bucket recoveries without re-deriving the
# cause from surrounding events by hand (what closing #418 took).
RECOVERY_REASONS: tuple[str, ...] = (
    "content_static",  # screen (spinner-filtered) unchanged >= STUCK_THRESHOLD_S
    "idle_no_response",  # sat at its prompt through >=1 idle reminder, then went static
    "child_alive_grace_expired",  # a real child process was alive, grace ran out
    "no_first_content",  # never printed anything after spawn (NO_CONTENT_WATCHDOG_SEC)
    "no_first_content_retry_failed",  # same, on the retry → degrade to claude
    "auth_failed",  # provider printed an auth-failure marker
    "account_pending",  # provider stuck on account-verification gate (#346)
    # #570: content kept changing (marquee/spinner text the hash detector
    # above didn't stabilize) but no tool call / file change / `takkub
    # progress` landed for >= 2x IDLE_NO_PROGRESS_MIN — the safety net for
    # whatever marquee shape `content_liveness_text` doesn't yet normalize.
    "idle_no_progress",
)


def classify_stuck_reason(
    *,
    idle_rounds: int,
    live_child_defer_since: float,
    idle_no_progress: bool = False,
) -> str:
    """Pick the `reason` for a `stuck_pane_recover` from the signals the
    watchdog already tracks (see `RECOVERY_REASONS`). Idle reminders win over
    a live-child grace expiry: a pane that was nudged and never answered is a
    stopped agent regardless of what its shell left running. `idle_no_progress`
    (#570) only applies when neither of those fired AND the recovery was
    triggered by the broader no-real-progress signal rather than the screen
    genuinely going static — see `_check_stuck_panes`'s caller."""
    if idle_rounds > 0:
        return "idle_no_response"
    if live_child_defer_since > 0:
        return "child_alive_grace_expired"
    if idle_no_progress:
        return "idle_no_progress"
    return "content_static"


def recovery_snapshot(
    session,
    *,
    now: float,
    last_output_ts: float | None,
    last_content_ts: float | None,
    assign_ts: float | None,
    children: list[str] | None = None,
    spinner_phrases: tuple[str, ...] = (),
    tail_lines: int = 5,
) -> dict:
    """Bounded diagnostic snapshot attached to every `*_pane_recover` event
    (#422): the last non-blank screen lines (spinner lines dropped, each
    clipped to 120 chars), the seconds since last PTY byte / last content
    change / last assign, and any live non-scaffolding children. Never
    raises — a dead session just yields an empty tail."""
    tail: list[str] = []
    try:
        lines = list(session.display_lines()) if session is not None else []
    except Exception:
        lines = []
    phrases = tuple(spinner_phrases)
    for ln in reversed(lines):
        stripped = ln.strip()
        if not stripped or any(p in stripped.lower() for p in phrases):
            continue
        tail.append(stripped[:120])
        if len(tail) >= tail_lines:
            break
    tail.reverse()

    def _since(ts: float | None) -> int | None:
        if not isinstance(ts, (int, float)) or ts <= 0:
            return None
        return int(now - ts)

    snap: dict = {
        "tail": tail,
        "since_last_byte_s": _since(last_output_ts),
        "since_content_change_s": _since(last_content_ts),
        "since_assign_s": _since(assign_ts),
    }
    if children:
        snap["children"] = list(children)[:10]
    return snap


def _exit_key(project: str, role: str) -> str:
    """Composite key for `_recent_exits` so the same role in different
    project tabs never shares a resume record."""
    return f"{project}::{role}"


# #599: directories a file-activity scan should never descend into — either
# generated/vendored (a fresh `npm install` or build touches thousands of
# mtimes with zero human-relevant signal) or version-control internals.
_FILE_ACTIVITY_SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "dist",
        "build",
        ".next",
        "__pycache__",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        "coverage",
        ".turbo",
    }
)


_recent_activity_cache: dict[tuple[str, int], tuple[bool, float]] = {}


def invalidate_cwd_file_activity_cache() -> None:
    """Clear cached cwd recent file activity results."""
    _recent_activity_cache.clear()


def _cwd_has_recent_file_activity(
    cwd: str,
    since_ts: float,
    *,
    max_entries: int = 2000,
    time_budget_s: float = 0.05,
) -> bool:
    """Best-effort, bounded check: has any file under *cwd* been modified
    since *since_ts* (#599)?

    Signal (a) for the idle-no-progress watchdog: a pane can be genuinely
    writing/editing files with no PTY tool-call marker sighted that
    particular tick (`_real_progress_ts` deliberately excludes the raw
    content-hash clock, see its own docstring), so the notice fires even
    while real work is landing on disk.

    Deliberately bounded — this can run on the Qt main thread, and a full
    walk of a JS monorepo's `node_modules` would freeze the UI. Vendored/
    generated directories are skipped outright and the walk bails the
    moment either the entry-count or wall-clock budget (default 50ms) is exhausted,
    same "inconclusive, not false" contract as every other best-effort probe in
    this module: a budget exhausted mid-walk returns False (caller treats
    that as "no evidence found", not "proven idle" — callers must already
    be prepared for that per the watchdog's own idiom elsewhere)."""
    cache_key = (cwd, int(since_ts))
    now_mono = time.monotonic()
    if cache_key in _recent_activity_cache:
        hit, ts = _recent_activity_cache[cache_key]
        if now_mono - ts < 3.0:
            return hit

    root = pathlib.Path(cwd)
    if not root.is_dir():
        return False
    start = time.monotonic()
    visited = 0
    stack = [root]
    while stack:
        if visited >= max_entries or (time.monotonic() - start) >= time_budget_s:
            _recent_activity_cache[cache_key] = (False, now_mono)
            return False
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    visited += 1
                    if visited >= max_entries or (time.monotonic() - start) >= time_budget_s:
                        return False
                    if entry.name in _FILE_ACTIVITY_SKIP_DIRS:
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(pathlib.Path(entry.path))
                            continue
                        if entry.stat(follow_symlinks=False).st_mtime >= since_ts:
                            return True
                    except OSError:
                        continue
        except OSError:
            continue
    return False


def _resolve_project_memory(cwd: str | None, project_ns: str | None = None) -> pathlib.Path | None:
    """Return the Lead's MEMORY.md path for the project, or None.

    (#687) The authoritative home is the provider-neutral central store
    (``RUNTIME_DIR/memory/<project>/MEMORY.md``) — synced from/to claude's
    native ``<CLAUDE_CONFIG_DIR>/projects/<dir>/memory/`` on every resolve,
    so the pointer handed to a pane is valid no matter which provider the
    Lead runs as. The first sync migrates legacy native-only files.

    Legacy fallback (encoded-cwd under ``~/.claude/projects/``) is kept for
    callers that pass only a cwd.
    """
    if project_ns:
        try:
            from .project_memory import central_memory_md, sync

            sync(project_ns, cwd=cwd)
            mem = central_memory_md(project_ns)
            if mem.exists():
                return mem
        except Exception:
            import logging

            logging.getLogger(__name__).exception(
                "central project-memory resolve failed for %s", project_ns
            )
    if not cwd:
        return None
    encoded = encode_path_for_claude(cwd)
    mem = pathlib.Path.home() / ".claude" / "projects" / encoded / "memory" / "MEMORY.md"
    return mem if mem.exists() else None


def _build_transcript_path(project_ns: str, role_name: str) -> str | None:
    """Return an absolute path for the PTY byte-stream transcript file, or
    None to disable capture for this pane.

    The path mirrors the decision-log layout so the two artefacts live
    side-by-side under runtime/sessions/<date>/<project>/:
        <role>-<HHMMSS>.transcript.log   ← raw bytes (this function)
        <role>-<HHMMSS>.md               ← markdown summary (done())

    Setting TAKKUB_DISABLE_TRANSCRIPTS=1 returns None so no raw PTY bytes are
    persisted — an opt-out for sensitive projects whose panes may print
    tokens/.env/OAuth URLs that would otherwise land in a durable file and be
    re-injected into other agents via status/brief tails (issue #15). Every
    transcript reader already guards on a falsy path, so None is safe.
    """
    if os.environ.get("TAKKUB_DISABLE_TRANSCRIPTS", "").strip().lower() in ("1", "true", "yes"):
        return None
    now = datetime.now()
    day = RUNTIME_DIR / "sessions" / now.strftime("%Y-%m-%d") / project_ns
    try:
        day.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return str(day / f"{role_name}-{now.strftime('%H%M%S')}.transcript.log")
