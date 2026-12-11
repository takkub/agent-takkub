"""Verify ladder (#1094): after a batch has passed its gate, how much checking
does the NEXT change deserve, and refuse a second full round that the diff does
not justify. No dialog, no waiting for the user — a refusal names the short
command to run instead.

Callers run in the `takkub` CLI process (git subprocesses never touch the
cockpit's Qt thread); the orchestrator only reads the small JSON written here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

LEVELS = ("visual", "targeted", "full")
MIN_REASON_CHARS = 12

# Round kinds. A kind is refused once it passed in this batch; a passed e2e
# round closes the batch's gate, so it blocks the others too. First runs of the
# normal sequence (gate -> e2e) are never refused.
GATE, E2E = "gate", "e2e"
# The tree the images were built from, read by `smoke_gate._built_ref` for both
# `compose-changed` and the devops limits. Nothing records it yet (telling a
# build apart from other devops work would mean reading the task's wording), so
# today neither one narrows the service list without a record or --since.
BUILD = "build"
CHECKER_ROLES = frozenset({"qa", "critic", "reviewer", "tester", "designer"})
_E2E_ROLES = frozenset({"qa", "critic", "tester"})

# devops is never refused and its task text is never read: after a PASS, a diff
# below full gets these limits written into the sheet the pane receives.
CONSTRAINT_MARKER = "## ข้อบังคับ verify ladder (#1094)"
# Only bridges the CLI request and the cockpit's first `assign()` for it; from
# there the block travels inside the task text.
_CONSTRAINT_TTL_S = 300

# Anything that changes what gets installed, built, shipped or configured.
_MANIFEST_RE = re.compile(
    r"(?:^|/)(?:package(?:-lock)?\.json|pnpm-(?:lock|workspace)\.yaml|[\w.-]+\.lock|bun\.lockb"
    r"|cargo\.toml|go\.(?:mod|sum)|gemfile|podfile|pubspec\.yaml|requirements[\w.-]*\.txt"
    r"|constraints[\w.-]*\.txt|cmakelists\.txt|pyproject\.toml|pipfile|composer\.json|pom\.xml"
    r"|(?:build|settings)\.gradle(?:\.kts)?|[\w.-]+\.(?:csproj|sln)|packages\.config"
    r"|\.(?:npmrc|yarnrc(?:\.yml)?)|dockerfile[\w.-]*|[\w.-]+\.dockerfile|containerfile|caddyfile"
    r"|(?:docker-)?compose[\w.-]*\.ya?ml|jenkinsfile|makefile|procfile|(?:fly|netlify|wrangler)\.toml"
    r"|vercel\.json|(?:azure|bitbucket)-pipelines\.yml|\.gitlab-ci\.yml|\.env[\w.-]*|[\w.-]+\.env"
    r"|[\w.-]+\.(?:sh|ps1|bat|cmd)|[\w.-]*nginx[\w.-]*\.conf)$"
    r"|(?:^|/)(?:\.github|\.circleci|requirements|terraform|k8s|helm|nginx|infra)/"
)
# Visual is an allowlist: only a file that cannot carry behaviour.
_VISUAL_RE = re.compile(
    r"\.(?:css|scss|sass|less|styl|png|jpe?g|gif|webp|avif|svg|ico|woff2?|ttf|otf|md|mdx|po)$"
    r"|(?:^|/)(?:i18n|locales?|messages|lang|translations)/[^ ]*\.(?:json|ya?ml)$"
)
_RISK_WORD_RE = re.compile(
    r"(?:^|[/_.\-])(?:auth|authn|authz|authentication|authorization|authenticate|authorize|oauth"
    r"|jwt|login|passwords?|permissions?|sessions?|tokens?|secrets?|security|crypto|encrypt(?:ion)?"
    r"|decrypt|payments?|billing|checkout|wallet|migrations?|schemas?|prisma|models?|middleware"
    r"|guards?|rbac|acl|polic(?:y|ies)|strategy|cors|csrf|webhooks?)(?:$|[/_.\-])"
    r"|\.(?:sql|prisma|tf)$"
)
_PRE_DEPLOY_RE = re.compile(
    r"ก่อน\s*(?:deploy|เดพลอย|ปล่อย|release|ขึ้น\s*prod)|pre-?deploy|before\s+(?:deploy|release)",
    re.I,
)


def classify_file(path: str) -> str:
    # camelCase is a word boundary: authService.ts / JWTStrategy.ts.
    plain = path.replace("\\", "/")
    split = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "-", plain).lower()
    plain = plain.lower()
    if _MANIFEST_RE.search(plain):
        return "full"
    if _VISUAL_RE.search(plain):
        return "visual"
    if _RISK_WORD_RE.search(split):
        return "full"
    return "targeted"


def classify_changes(files: list[str] | None, task: str = "") -> tuple[str, str]:
    """`(level, one-line reason)`. Anything that cannot be placed is targeted;
    one full-tier file makes the whole change full."""
    if _PRE_DEPLOY_RE.search(task or ""):
        return "full", "ใบระบุว่าเป็นรอบก่อน deploy"
    if files is None:
        return "targeted", "อ่านรายชื่อไฟล์ที่เปลี่ยนไม่ได้"
    if not files:
        return "visual", "ไม่มีไฟล์เปลี่ยนตั้งแต่รอบที่ผ่าน"
    levels = {f: classify_file(f) for f in files}
    for level, label in (
        ("full", "แตะ schema/auth/lockfile/infra"),
        ("targeted", "โค้ดแอป"),
    ):
        hit = [f for f, lv in levels.items() if lv == level]
        if hit:
            more = " …" if len(hit) > 3 else ""
            return level, f"{len(files)} ไฟล์, {label}: {' '.join(hit[:3])}{more}"
    return "visual", f"{len(files)} ไฟล์ เป็นการแสดงผล/ข้อความ/รูปล้วน"


# ── checker report: MUST-FIX vs BACKLOG ──────────────────────────────────────

_SECTION_RE = re.compile(
    r"^[\s#>*]*(?:\d+[.)]\s*)?(MUST[\s-]?FIX|BACKLOG)\b\**(?:\s*\([^)]*\))?\**"
    r"\s*(?:[:：\-—–]\s*)?\**\s*(.*)$",
    re.I,
)
# The report contract's own fields; any other heading is not understood.
_FIELD_RE = re.compile(
    r"^[\s#>*]*(STATUS|CHANGED|EVIDENCE|REMOVED|REMAINING)\b\**\s*[:：]\**\s*(.*)$", re.I
)
_OTHER_HEADING_RE = re.compile(r"^\s*(?:#{1,6}\s|\*\*[^*]+\*\*\s*:?\s*$|[^\s:：]+\s*[:：])")
_TAGS_RE = re.compile(r"^(?:\s*\[[^\]]*\])+")
# "nothing found", optionally decorated ("ไม่มี ✅", "ไม่พบ (ตรวจครบ 5 หน้า)").
# The whole item must be that: "ไม่พบปุ่มบันทึก" is a finding.
_EMPTY_ITEM_RE = re.compile(
    r"^[^\w(\-]*(?:(?:ไม่มี|ไม่พบ)(?:ข้อบกพร่อง|ข้อผิดพลาด|ปัญหา|ข้อที่พบ)?|none|n/?a|-|0(?:\s*ข้อ)?)"
    r"(?:\s*\((?![^)]*(?:แต่|ยกเว้น|\bbut\b|\bexcept\b))[^)]*\))?[^\w(]*$",
    re.I,
)
# "MUST-FIX: ไม่มี · BACKLOG: typo" is two sections on one line.
_INLINE_BACKLOG_RE = re.compile(r"\s*[·|;,/]\s*(?=\**BACKLOG\b\**\s*[:：])", re.I)
_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


REPORT_MARKER = "## รูปแบบรายงานผลตรวจ (#1094)"
_REPORT_BLOCK = f"""{REPORT_MARKER}
ใน done note แยกข้อที่พบเป็นสองหัวข้อ (เขียน "ไม่มี" ถ้าว่าง):
MUST-FIX (medium+):
- ...
BACKLOG (low/observation):
- ...
MUST-FIX ว่าง = PASS (รายงานด้วย `takkub done` ธรรมดา แม้มีข้อ BACKLOG) · ใช้ --fail เฉพาะเมื่อมี MUST-FIX"""


def add_report_format(task: str, role: str) -> str:
    """Every provider's checker gets the format in its task sheet."""
    if role.split("#", 1)[0] not in CHECKER_ROLES or REPORT_MARKER in task:
        return task
    return f"{task}\n\n{_REPORT_BLOCK}"


def _parse_report(note: str) -> tuple[list[str], list[str], bool, bool]:
    """`(must_fix, backlog, has_must_heading, clean)`. Default-deny: everything
    under MUST-FIX counts, whatever its shape, and `clean` is False as soon as
    one line is not part of the report format."""
    out: dict[str, list[str]] = {"must": [], "back": []}
    current = ""
    seen_must, clean = False, True
    for line in _INLINE_BACKLOG_RE.sub("\n", note or "").splitlines():
        line = _TAGS_RE.sub("", line)
        if not line.strip():
            continue
        section, field = _SECTION_RE.match(line), _FIELD_RE.match(line)
        if section:
            current = "must" if section.group(1).upper().startswith("MUST") else "back"
            seen_must = seen_must or current == "must"
            line = section.group(2)
        elif field:
            current = "field"
            name, value = field.group(1).upper(), field.group(2).strip(" .*")
            if name == "STATUS" and len(value.split()) > 1:
                clean = False
            if name == "REMAINING" and value and not _EMPTY_ITEM_RE.match(value):
                clean = False
            continue
        else:
            continuation = bool(_BULLET_RE.match(line)) or line[:1].isspace()
            if current == "back" and not continuation and _OTHER_HEADING_RE.match(line):
                current = ""
            if current == "" or (current != "must" and not continuation):
                clean = False
        item = _BULLET_RE.sub("", line).strip(" *")
        if current in out and item and not _EMPTY_ITEM_RE.match(item):
            out[current].append(item)
    return out["must"], out["back"], seen_must, clean


def split_findings(note: str) -> tuple[list[str], list[str], bool]:
    """`(must_fix, backlog, has_sections)` from a checker's report."""
    must, back, seen_must, _clean = _parse_report(note)
    return must, back, seen_must or bool(back)


def backlog_only(note: str) -> bool:
    """The one shape in which a checker's `--fail` reads as a PASS: a MUST-FIX
    heading that says none, BACKLOG items, and nothing unrecognised."""
    must, back, seen_must, clean = _parse_report(note)
    return clean and seen_must and bool(back) and not must


# ── ledger ───────────────────────────────────────────────────────────────────


def _store(project: str) -> Path:
    from . import config

    safe = re.sub(r"[^\w.-]", "_", project) or "default"
    return Path(config.RUNTIME_DIR) / "verify_ladder" / f"{safe}.json"


def batch_key(project: str) -> str:
    """The ledger's newest (date, goal) group — what `batch_max_scope` calls
    the batch."""
    from . import task_ledger

    groups = task_ledger.load_state(project).get("groups") or []
    if not groups:
        return ""
    return f"{groups[0].get('date', '')}|{groups[0].get('goal', '')}"


def load(project: str) -> dict:
    try:
        state = json.loads(_store(project).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    key = batch_key(project)
    if not isinstance(state, dict) or state.get("batch") != key:
        state = {"batch": key}
    for name in ("passes", "pending", "notices", "constraints"):
        state.setdefault(name, {})
    state.setdefault("log", [])
    return state


def save(project: str, state: dict) -> None:
    path = _store(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def _audit(project: str, state: dict, action: str, **details) -> None:
    row = {"ts": time.time(), "action": action, **details}
    state["log"].append(row)
    path = _store(project).with_suffix(".audit.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"batch": state["batch"], **row}, ensure_ascii=False) + "\n")


# ── git ──────────────────────────────────────────────────────────────────────


def _git(root: str, *args: str) -> str | None:
    from ._win_console import gate_popen_kwargs

    try:
        proc = subprocess.run(
            ["git", "-c", "core.quotepath=false", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            **gate_popen_kwargs(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _holds_unread(base: Path, repos: list[Path]) -> bool:
    """Whether the non-git folder *base* has anything its *repos* do not cover."""
    from . import impact_contract

    try:
        for entry in base.iterdir():
            name = entry.name
            if name.startswith(".") or name.lower() in impact_contract._SUBREPO_SKIP:
                continue
            if entry in repos or (entry.is_file() and entry.suffix.lower() == ".md"):
                continue
            if entry.is_dir() and any(r.is_relative_to(entry) for r in repos):
                if _holds_unread(entry, repos):
                    return True
                continue
            return True
    except OSError:
        return True
    return False


def _roots_at(path: Path) -> set[str] | None:
    """The repos that cover *path*; None when part of it is in no repo."""
    from . import impact_contract

    top = (_git(str(path), "rev-parse", "--show-toplevel") or "").strip()
    if top:
        return {str(Path(top).resolve())}
    base = path.resolve()
    repos = impact_contract._scan_repos(base)
    if not repos or _holds_unread(base, repos):
        return None
    return {str(p) for p in repos}


def repo_roots(cwd: str, project: str = "") -> list[str] | None:
    """Every repo a task at *cwd* can touch: the one holding it (or the ones
    under a multi-repo folder, as `impact_contract.git_revision` finds them,
    #1070) plus each of *project*'s registered paths. None when one of those
    folders is not (wholly) under git: its changes cannot be seen."""
    from . import config

    places = [Path(cwd)]
    if project:
        paths = (config.load_projects().get("projects", {}).get(project) or {}).get("paths") or {}
        for raw in paths.values() if isinstance(paths, dict) else ():
            if isinstance(raw, str) and raw:
                places.append(Path(raw).expanduser())
    roots: set[str] = set()
    for place in places:
        if not place.is_dir():
            continue
        found = _roots_at(place)
        if found is None:
            return None
        roots |= found
    return sorted(roots)


def _common_dir(root: str) -> str:
    """Shared by a repo and all of its worktrees."""
    out = (_git(root, "rev-parse", "--git-common-dir") or "").strip()
    return str((Path(root) / out).resolve()) if out else root


def _digest(root: str, name: str) -> str:
    try:
        return hashlib.sha1((Path(root) / name).read_bytes()).hexdigest()
    except OSError:
        return "gone"


def _changed_names(root: str, base: str) -> set[str] | None:
    tracked = _git(root, "diff", "--name-only", base)
    untracked = _git(root, "ls-files", "--others", "--exclude-standard")
    if tracked is None or untracked is None:
        return None
    return {ln.strip() for ln in (tracked + "\n" + untracked).splitlines() if ln.strip()}


def snapshot(cwd: str, project: str = "") -> dict:
    """`{root: {head, dirty: {path: sha1}}}` — the tree a round checks. `{}`
    when any repo cannot be read: a partial picture would hide changes."""
    out: dict = {}
    for root in repo_roots(cwd, project) or []:
        head = (_git(root, "rev-parse", "HEAD") or "").strip()
        names = _changed_names(root, head) if head else None
        if names is None:
            return {}
        out[root] = {"head": head, "dirty": {n: _digest(root, n) for n in names}}
    return out


def _changes_since(snap: dict, cwd: str, project: str) -> list[tuple[str, str, list[str]]] | None:
    """`(snapshot root, tree to read, changed names)` per repo."""
    if not snap:
        return None
    targets = {root: (root, rec) for root, rec in snap.items()}
    here = repo_roots(cwd, project) if cwd else []
    if here is None:
        return None
    for root in here:
        if root in snap:
            continue
        common = _common_dir(root)
        origin = next((known for known in snap if _common_dir(known) == common), None)
        if origin is None:
            return None
        targets[origin] = (root, {"head": snap[origin]["head"], "dirty": {}})
    out: list[tuple[str, str, list[str]]] = []
    for origin, (root, rec) in targets.items():
        names = _changed_names(root, rec["head"])
        if names is None:
            return None
        changed = [
            name
            for name in sorted(names | set(rec["dirty"]))
            if not (name in rec["dirty"] and _digest(root, name) == rec["dirty"][name])
        ]
        out.append((origin, root, changed))
    return out


def _flat_names(changes: list[tuple[str, str, list[str]]]) -> list[str]:
    return [
        (Path(origin).name + "/" if len(changes) > 1 else "") + name
        for origin, _root, names in changes
        for name in names
    ]


def changed_since(snap: dict, cwd: str = "", project: str = "") -> list[str] | None:
    """Files that differ from the passed tree. A pane in a worktree passes its
    own *cwd*. None when it cannot be told, including a repo the passed round
    never saw."""
    changes = _changes_since(snap, cwd, project)
    return None if changes is None else _flat_names(changes)


# ── rounds ───────────────────────────────────────────────────────────────────


def round_kind(role: str) -> str | None:
    """The full round an assignment to *role* would start, or None. devops is
    never classified: see `constrain_devops`."""
    base = (role or "").split("#", 1)[0].strip().lower()
    return E2E if base in _E2E_ROLES else None


def _pass_key(kind: str, role: str = "") -> str:
    """A round repeats only its own earlier PASS: each checker role verifies
    something else, and a gate and a check do not stand in for each other."""
    if kind == E2E:
        return f"{E2E}:{role.split('#', 1)[0].strip().lower()}"
    return kind


def drop_pass(project: str, kind: str) -> None:
    """A full round that failed takes back the earlier PASS of its kind."""
    state = load(project)
    if state["passes"].pop(_pass_key(kind), None) is not None:
        save(project, state)


def record_pass(
    project: str,
    kind: str,
    cwd: str,
    *,
    role: str = "",
    started: float = 0.0,
    snap: dict | None = None,
) -> None:
    """*snap* is the tree as the round STARTED to check it; edits made while it
    ran were not verified. Without one the round does not count."""
    state = load(project)
    key = _pass_key(kind, role)
    if snap is None:
        snap = snapshot(cwd, project)
    if not snap:
        state["passes"].pop(key, None)
        save(project, state)
        return
    now = time.time()
    duration = int(now - started) if started else None
    # Tokens per round are not measured by any provider's telemetry yet.
    state["passes"][key] = {
        "ts": now,
        "snapshot": snap,
        "role": role,
        "duration_s": duration,
        "tokens": "unsupported",
    }
    _audit(project, state, "pass", kind=kind, role=role, duration_s=duration)
    save(project, state)


def start_round(project: str, role: str, kind: str, cwd: str, *, plan: bool = False) -> None:
    snap = snapshot(cwd, project)
    state = load(project)
    base = role.split("#", 1)[0].strip().lower()
    state["pending"][base] = {
        "kind": kind,
        "cwd": cwd,
        "ts": time.time(),
        "plan": plan,
        "snapshot": snap,
        "prior": state["passes"].get(_pass_key(kind, base)),
        "failed": False,
    }
    save(project, state)


def finish_round(project: str, role: str, ok: bool) -> None:
    """A pane reported. How many shards will report is not knowable (subagent
    fan-out = one, `--plan` = up to N), so a clean report records the pass and
    any failing one of the same round takes it back."""
    state = load(project)
    base, sharded, _ = (role or "").strip().lower().partition("#")
    pending = state["pending"].get(base)
    if not pending:
        return
    kind = pending["kind"]
    key = _pass_key(kind, base)
    # One pane, one report: a later task of this role is not this round.
    last = not sharded and not pending["plan"]
    if last:
        del state["pending"][base]
    if not ok:
        pending["failed"] = True
        if pending["prior"]:
            state["passes"][key] = pending["prior"]
        else:
            state["passes"].pop(key, None)
        save(project, state)
        return
    if last:
        save(project, state)
    if pending["failed"] or (pending["plan"] and not sharded):  # the planner
        return
    record_pass(
        project,
        kind,
        pending["cwd"],
        role=base,
        started=pending["ts"],
        snap=pending.get("snapshot") or {},
    )


def _newest_pass(state: dict) -> dict | None:
    return max(state["passes"].values(), key=lambda p: p["ts"], default=None)


def short_route(level: str, files: list[str] | None) -> str:
    if level == "visual":
        return (
            "ไม่ต้อง gate/build/QA — ให้ pane ที่แก้ self-verify ด้วยภาพ (screenshot) "
            "+ targeted test ของไฟล์ที่แตะ แล้วจบ"
        )
    sample = " ".join((files or [])[:5])
    return (
        f"รันเฉพาะ spec ของไฟล์ที่แตะ ({sample}) — `takkub qa-gate --targeted <spec>` · build เฉพาะ service "
        "ที่เปลี่ยน (สั่ง devops ได้ตามปกติ ระบบฝังข้อบังคับให้เอง) · ไม่เรียก QA เต็ม"
    )


@dataclass(frozen=True)
class Decision:
    allowed: bool
    level: str = ""
    message: str = ""
    files: tuple[str, ...] = ()


def check_repeat(
    project: str,
    kind: str,
    *,
    role: str = "",
    task: str = "",
    full_reason: str = "",
    cwd: str = "",
) -> Decision:
    """Whether a full round of *kind* may start. Never blocks when this round
    has no earlier PASS in this batch or the diff cannot be read."""
    state = load(project)
    key = _pass_key(kind, role)
    previous = state["passes"].get(key)
    if previous is None:
        return Decision(True)
    files = changed_since(previous["snapshot"], cwd, project)
    if files is None:
        return Decision(True)
    level, why = classify_changes(files, task)
    if level == "full":
        return Decision(True, level, f"verify level: {level} — {why}")
    reason = (full_reason or "").strip()
    if len(reason) >= MIN_REASON_CHARS:
        _audit(project, state, "override", kind=kind, level=level, reason=reason)
        save(project, state)
        return Decision(True, level, f"รันรอบเต็มซ้ำตามเหตุผล: {reason} (บันทึกแล้ว)")
    saved = previous.get("duration_s")
    _audit(project, state, "denied", kind=kind, level=level, reason=why, saved_s=saved)
    save(project, state)
    return Decision(
        False,
        level,
        f"รอบเต็ม ({kind}) ไม่รัน: batch นี้ผ่านแล้ว และ diff ตั้งแต่นั้นได้ระดับ {level} — {why}\n"
        f"ใช้แทนได้เลย: {short_route(level, files)}\n"
        f'ถ้ามีเหตุให้ต้องรันเต็มจริง: ใส่ --full-reason "<เหตุผล ≥{MIN_REASON_CHARS} ตัวอักษร>"',
        tuple(files),
    )


def related_tests(files: tuple[str, ...], root: str) -> list[str]:
    """pytest paths for the changed Python files: the test files themselves and
    `tests/test_<module>.py`. Empty = nothing a targeted gate can run."""
    found: list[str] = []
    for name in files:
        path = Path(name)
        if classify_file(name) == "visual":
            continue  # nothing to test in a stylesheet or wording file
        if path.suffix != ".py":
            return []
        test = name if path.name.startswith("test_") else f"tests/test_{path.stem}.py"
        if (Path(root) / test).is_file() and test not in found:
            found.append(test)
    return found


# ── devops limits ────────────────────────────────────────────────────────────


def _buildable(project: str, changes: list[tuple[str, str, list[str]]]) -> str | None:
    """Services the files changed since the last passed BUILD can rebuild, by
    the same rules as `compose-changed`. A gate or QA PASS says nothing about
    what the images hold. None = cannot be told, so no names are limited."""
    from . import smoke_gate

    build: list[str] = []
    try:
        for _origin, root, _names in changes:
            path = Path(root).resolve()
            compose_file = smoke_gate._find_compose_file(path)
            if compose_file is None:
                continue
            *_, found, _recreate, reasons, _source = smoke_gate.affected_services(
                path, compose_file, project=project
            )
            if reasons:
                return None
            build += found
    except Exception:
        return None
    return " ".join(dict.fromkeys(build)) or None


def devops_limits(project: str, cwd: str) -> tuple[str, str, str] | None:
    """`(level, reason, block)` for a devops task, None when no limit applies:
    no PASS yet, an unreadable diff, or a full-tier one."""
    newest = _newest_pass(load(project))
    if newest is None:
        return None
    changes = _changes_since(newest["snapshot"], cwd, project)
    if changes is None:
        return None
    level, why = classify_changes(_flat_names(changes))
    if level == "full":
        return None
    services = _buildable(project, changes)
    if services is None:
        limits = [
            "- ห้ามรันเทสทั้งชุดในใบนี้",
            "- service ที่ build: ไม่จำกัดรายชื่อ (ไม่มีบันทึกรอบ build ที่ผ่านให้เทียบ หรือ compose บอกไม่ได้)"
            " — รัน `takkub compose-changed` แล้ว build ให้ครบทุกตัวที่เกี่ยว",
        ]
    else:
        limits = [
            "- ห้าม build/recreate ทุก service และห้ามรันเทสทั้งชุดในใบนี้",
            f"- service ที่ build ได้: {services} เท่านั้น",
            "- ถ้าจำเป็นต้อง build เกินนี้จริง: อย่า build เอง รายงานเหตุผลกลับ Lead ให้ assign ใหม่"
            f' พร้อม --full-reason "<เหตุผล ≥{MIN_REASON_CHARS} ตัวอักษร>"',
        ]
    block = "\n".join(
        [
            f"{CONSTRAINT_MARKER} — ใช้ทับข้อความในใบงานที่ขัดกัน",
            f"ระดับ verify ตั้งแต่รอบที่ผ่านล่าสุด: {level} — {why}",
            *limits,
            "- งานอื่นในใบ (สลับ stack ด้วย image ที่มีอยู่, อ่าน log, ตรวจสถานะ) ทำได้ตามปกติ",
        ]
    )
    return level, why, block


def constrain_devops(
    project: str, role: str, cwd: str, *, task: str = "", full_reason: str = ""
) -> str:
    """Set (or clear) the limits the cockpit appends to this devops assignment.
    Returns the one-line note for the Lead, empty when nothing was limited."""
    base = (role or "").split("#", 1)[0].strip().lower()
    found = devops_limits(project, cwd)
    state = load(project)
    had = state["constraints"].pop(base, None)
    note = ""
    reason = (full_reason or "").strip()
    if found and len(reason) >= MIN_REASON_CHARS:
        _audit(project, state, "override", kind=base, level=found[0], reason=reason)
        note = f"ไม่ฝังข้อบังคับ devops ตามเหตุผล: {reason} (บันทึกแล้ว)"
    elif found:
        level, why, block = found
        state["constraints"][base] = {"ts": time.time(), "text": block}
        headline = (task or "").strip().split("\n", 1)[0][:120]
        _audit(project, state, "constrained", kind=base, level=level, reason=why, task=headline)
        note = f"verify level: {level} — {why} · ฝังข้อบังคับใน task ของ {role} แล้ว"
    if note or had:
        save(project, state)
    return note


def clear_constraint(project: str, role: str) -> None:
    state = load(project)
    if state["constraints"].pop((role or "").split("#", 1)[0], None) is not None:
        save(project, state)


def add_constraint(task: str, project: str, role: str) -> str:
    """Cockpit side: reads only the small JSON the CLI wrote (no git)."""
    base = (role or "").split("#", 1)[0].strip().lower()
    if base != "devops" or CONSTRAINT_MARKER in task:
        return task
    entry = load(project)["constraints"].get(base)
    if not entry or time.time() - entry["ts"] > _CONSTRAINT_TTL_S:
        return task
    return f"{task}\n\n{entry['text']}"


def current_level(project: str, cwd: str = "") -> tuple[str, str, list[str] | None] | None:
    """`(level, reason, files)` against the newest PASS, None before any."""
    newest = _newest_pass(load(project))
    if newest is None:
        return None
    files = changed_since(newest["snapshot"], cwd, project)
    level, why = classify_changes(files)
    return level, why, files


def stash_notice(project: str, role: str, cwd: str) -> None:
    """Computed by the pane's own CLI; the cockpit appends it to the done notice."""
    found = current_level(project, cwd)
    if found is None:
        return
    level, why, files = found
    state = load(project)
    route = "รอบเต็มตามปกติ" if level == "full" else short_route(level, files)
    state["notices"][role] = f"🪜 verify: {level} — {why} → {route}"
    save(project, state)


def pop_notice(project: str, role: str) -> str:
    state = load(project)
    line = state["notices"].pop(role, "")
    if line:
        save(project, state)
    return str(line)


def summary(project: str) -> str:
    """One end-of-batch summary: rounds passed, refused or forced."""
    state = load(project)
    lines = [f"verify ladder · batch {state['batch'] or '-'}"]
    for kind, rec in state["passes"].items():
        took = f"{rec['duration_s']}s" if rec.get("duration_s") is not None else "ไม่ได้จับเวลา"
        lines.append(f"  ผ่าน {kind}: {took} · tokens {rec.get('tokens', 'unsupported')}")
    saved = 0
    for row in state["log"]:
        if row["action"] == "constrained":
            lines.append(f"  ฝังข้อบังคับ devops ({row['level']}): {row['task']}")
        elif row["action"] in ("denied", "override"):
            lines.append(f"  {row['action']} {row['kind']} ({row['level']}): {row['reason']}")
            saved += row.get("saved_s") or 0
    if len(lines) == 1:
        lines.append("  ยังไม่มีรอบที่บันทึก")
    elif saved:
        lines.append(f"  เวลาที่ประหยัดโดยประมาณ (จากรอบก่อน): {saved}s")
    return "\n".join(lines)
