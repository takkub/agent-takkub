"""Structured impact plan and completion evidence for cross-flow changes (#833)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from ._win_console import SUBPROCESS_NO_WINDOW

FLOWS = (
    "ui",
    "api",
    "state",
    "worker",
    "qa",
    "export",
    "resume",
    "retry",
    "regenerate",
    "continuation",
    "cost",
    "cache",
    "other_modes",
)
_RISK = re.compile(
    r"audio_mode|seedance_only|shared[ -]state|identity|account[ -]switch|"
    r"switch[ -]account|change[ -]mode|mode[ -]change|"
    r"สลับบัญชี|เปลี่ยนบัญชี|เปลี่ยนโหมด|สลับโหมด|โหมดเสียง|ภาพตัวละคร",
    re.I,
)


_CHANGE_VERB = re.compile(
    r"\b(?:change|switch|update|modify|set|enable|disable|replace|migrate|swap|fix)\b|"
    r"เปลี่ยน|สลับ|แก้|ตั้งค่า|ปรับ|ย้าย",
    re.I,
)
# #869: Lead's explicit opt-out — `[no-impact: <one-line reason>]`. The reason
# is required (a bare marker would just become muscle memory) and it stays in
# the task text, so the ledger detail file records why no plan was attached.
_NO_IMPACT = re.compile(r"\[no-impact\s*:\s*([^\]\n]{12,})\]", re.I)


def needs_plan(task: str, scope: str = "normal") -> bool:
    """Flag cross-flow tasks; a caller can also opt in with a plan block."""
    return risk_trigger(task, scope) is not None


def risk_trigger(task: str, scope: str = "normal") -> str | None:
    """The clause that makes *task* need an impact plan, or None (#869).

    Returned so the refusal can name the exact sentence and Lead can fix the
    brief in one turn instead of guessing which word tripped the check.
    """
    text = task or ""
    if "[impact-required]" in text.lower():
        return "[impact-required]"
    if _NO_IMPACT.search(text):
        return None
    # Classify instructions rather than quoted diagnostics/historical evidence.
    text = re.sub(r"```[^\n]*\n.*?```", "", text, flags=re.S)
    # #869: an inline-code literal (`audio_mode:'hybrid'` in a request body) is
    # data to send, and a parenthetical is context about other work ("(backend
    # wave 18 swapped the identity ref …)") — neither is this task's
    # instruction. A bare identifier in backticks (`set `audio_mode` to …`) is
    # kept: there the backticks only name what the instruction changes.
    text = re.sub(r"`[^`\n]*[:=/{}'\"][^`\n]*`", "", text)
    text = re.sub(r"\([^()\n]*\)|（[^（）\n]*）", "", text)
    for clause in re.split(
        r"[\n.;]|\bthen\b|\band (?=(?:change|switch|update|modify)\b)", text, flags=re.I
    ):
        if clause.lstrip().startswith(">"):
            continue
        match = _RISK.search(clause)
        if match is None:
            continue
        prefix = clause[: match.start()]
        if re.search(
            r"\b(?:do not|don't|must not|never|no)\b|ห้าม|ไม่(?:ต้อง|ให้|เปลี่ยน|สลับ)", prefix, re.I
        ):
            continue
        if re.search(
            r"\b(?:already|previously|historical|completed)\b|ก่อนหน้า|เสร็จแล้ว", prefix, re.I
        ):
            continue
        # #869: a risk word alone ("audio_mode native in use", "verify the
        # identity ref") describes state; only a clause that also asks for a
        # change is a cross-flow instruction.
        if not _CHANGE_VERB.search(clause):
            continue
        return clause.strip()[:160]
    return None


def _block(text: str, kind: str) -> tuple[dict | None, str]:
    matches = re.findall(rf"```takkub-{kind}\s*\n(.*?)\n```", text or "", re.I | re.S)
    if not matches:
        return None, ""
    if len(matches) != 1:
        return None, f"expected one takkub-{kind} block"
    try:
        value = json.loads(matches[0])
    except ValueError as exc:
        return None, f"invalid takkub-{kind} JSON: {exc}"
    if not isinstance(value, dict):
        return None, f"takkub-{kind} must be a JSON object"
    return value, ""


def append_block(text: str, kind: str, value: dict) -> str:
    return f"{text.rstrip()}\n\n```takkub-{kind}\n{json.dumps(value, ensure_ascii=False)}\n```"


def plan_from_task(task: str, scope: str = "normal") -> tuple[dict | None, str]:
    plan, error = _block(task, "impact-plan")
    if error:
        return None, error
    if plan is None:
        trigger = risk_trigger(task, scope)
        if trigger is not None:
            return (
                None,
                "impact plan required: pass --impact-plan-file with trigger, before/after, source_of_truth, upstream/downstream and checks for every flow"
                f" · triggered by: {trigger!r} · not a mode/identity/shared-state change?"
                " reword it, or add [no-impact: <reason>] to the brief",
            )
        return None, ""
    for key in ("trigger", "before", "after", "source_of_truth"):
        if not isinstance(plan.get(key), str) or not plan[key].strip():
            return None, f"impact plan missing {key}"
    for key in ("upstream", "downstream"):
        values = plan.get(key)
        if (
            not isinstance(values, list)
            or not values
            or not all(isinstance(item, str) and item.strip() for item in values)
        ):
            return None, f"impact plan {key} must list affected inputs/consumers"
    checks = plan.get("checks")
    excluded = plan.get("not_applicable", {})
    if not isinstance(checks, list) or not checks or not isinstance(excluded, dict):
        return None, "impact plan needs checks and not_applicable"
    covered: set[str] = set()
    ids: set[str] = set()
    for check in checks:
        if not isinstance(check, dict):
            return None, "each impact check must be an object"
        for key in ("id", "flow", "expected", "method", "owner"):
            if not isinstance(check.get(key), str) or not check[key].strip():
                return None, f"impact check missing {key}"
        if check["flow"] not in FLOWS or check["id"] in ids:
            return None, f"invalid or duplicate impact check {check['id']}"
        if check.get("required", True) not in (True, False):
            return None, f"impact check {check['id']} requires boolean required"
        ids.add(check["id"])
        covered.add(check["flow"])
    for flow in FLOWS:
        if flow in covered:
            continue
        reason = excluded.get(flow)
        if not isinstance(reason, str) or len(reason.strip()) < 12:
            return None, f"impact flow {flow} needs a check or a specific not_applicable reason"
    if set(excluded) - set(FLOWS):
        return None, "impact plan has unknown not_applicable flows"
    if covered & set(excluded):
        return None, "impact flow cannot be checked and not_applicable"
    return plan, ""


def plan_digest(plan: dict) -> str:
    raw = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def evidence_from_note(note: str) -> tuple[dict | None, str]:
    return _block(note, "impact-evidence")


_CHECKER_ROLES = frozenset({"qa", "critic", "reviewer", "tester"})


def _owner_key(name: object) -> str:
    """`backend#2` → `backend`; qa/critic/tester/reviewer are one position (#513)."""
    key = str(name or "").strip().lower().partition("#")[0]
    return "reviewer" if key in _CHECKER_ROLES else key


def checks_owned_by(plan: dict, role: str | None) -> set[str] | None:
    """IDs of the plan's checks that *role* answers for, or None when the
    gate cannot scope by owner (no role given, or the plan names no owner
    that is this role — then the whole plan is this pane's, as before)."""
    if not role:
        return None
    mine = {c["id"] for c in plan["checks"] if _owner_key(c.get("owner")) == _owner_key(role)}
    return mine or None


def outstanding_checks(plan: dict, evidence: dict | None) -> list[str]:
    """`id (owner)` for every required check this evidence did not pass —
    what is still owed on the plan after a pane closed its own part."""
    passed = {
        r.get("id")
        for r in (evidence or {}).get("checks", [])
        if isinstance(r, dict) and r.get("status") == "pass"
    }
    return [
        f"{c['id']} ({c['owner']})"
        for c in plan["checks"]
        if c.get("required", True) and c["id"] not in passed
    ]


def validate_evidence(
    plan: dict,
    evidence: dict | None,
    *,
    task_id: str,
    revision: str | None,
    role: str | None = None,
    sibling_passed: frozenset[str] | set[str] = frozenset(),
) -> str:
    """Empty string when *evidence* closes this pane's part of *plan*.

    *role* (#1047) scopes the gate to the checks whose ``owner`` is that
    role: a backend pane handed a 13-check plan owned by backend/frontend/qa
    could only leave through ``done --blocked``, which wrote FAILED for work
    that was finished. Another owner's check may be left out or reported
    ``pending``; it stays owed on the plan (`outstanding_checks`). A shard
    (``backend#2``) shares its role's checks with its siblings, so its own
    may be ``pending`` with a ``limitation`` saying who covers them.
    *sibling_passed* (#1082): the same holds for a base pane (``backend``)
    for checks a sibling pane already passed on this plan.
    """
    if evidence is None:
        return "impact evidence missing; pass --impact-evidence-file"
    # #845: name both sides — a re-assign mid-task rotates the active task,
    # and "different task" alone cost the pane a round to work out which.
    refresh = "; run `takkub task impact` for the current ids and rewrite the evidence"
    if evidence.get("task_id") not in (None, "", task_id):
        return (
            f"impact evidence belongs to a different task "
            f"(evidence {str(evidence.get('task_id'))[:8]}, active {task_id[:8]}){refresh}"
        )
    # #912: an absent field is "missing", not "a different task/revision" —
    # and every one is named at once, instead of one per rejected round.
    no_git = revision == NO_GIT_REVISION
    if no_git and evidence.get("revision") in (None, ""):
        evidence = {**evidence, "revision": NO_GIT_REVISION}  # #1001: nothing to pin
    missing = [
        name
        for name in ("task_id", "plan_digest", "revision", "checks")
        if evidence.get(name) in (None, "")
    ]
    if missing:
        return (
            f"impact evidence is missing: {', '.join(missing)} "
            f"(active task_id {task_id}, plan_digest {plan_digest(plan)}"
            + (
                f", revision {revision}"
                if revision
                else ", revision unreadable — see revision_note"
            )
            + "); see `takkub task impact` for the full schema"
        )
    if evidence.get("plan_digest") != plan_digest(plan):
        return (
            f"impact evidence belongs to a different plan revision "
            f"(evidence {evidence.get('plan_digest')}, active {plan_digest(plan)}){refresh}"
        )
    if not revision:  # #1071: not the pane's evidence — the tree itself was unreadable
        return (
            "the current working-tree revision could not be read; "
            "`takkub task impact` shows why in revision_note"
        )
    if evidence.get("revision") != revision:
        return "impact evidence revision differs from the current working tree" + (
            f" (current revision {revision}: {NO_GIT_HINT})" if no_git else ""
        )
    results = evidence.get("checks")
    if not isinstance(results, list):
        return "impact evidence needs checks"
    by_id = {}
    for result in results:
        if not isinstance(result, dict) or not isinstance(result.get("id"), str):
            return "invalid impact evidence check"
        if result["id"] in by_id:
            return f"duplicate impact evidence for {result['id']}"
        by_id[result["id"]] = result
    expected_ids = {check["id"] for check in plan["checks"]}
    owned = checks_owned_by(plan, role)
    is_shard = "#" in str(role or "")
    if owned is None:
        owned = expected_ids
        is_shard = False
    unknown = set(by_id) - expected_ids
    missing_ids = owned - set(by_id)
    if unknown or missing_ids:
        return (
            "impact evidence check IDs do not match the plan"
            + (f" · not in the plan: {', '.join(sorted(unknown))}" if unknown else "")
            + (
                f" · missing for {role or 'this task'}: {', '.join(sorted(missing_ids))}"
                if missing_ids
                else ""
            )
        )
    for check in plan["checks"]:
        result = by_id.get(check["id"])
        if result is None:
            continue  # another owner's check, still owed on the plan
        status = result.get("status")
        if status != "pass":
            deferrable = check["id"] not in owned or is_shard or check["id"] in sibling_passed
            if check.get("required", True) and not deferrable:
                return f"required impact check {check['id']} is not passed"
            if status != "pending" or not str(result.get("limitation", "")).strip():
                if deferrable and check.get("required", True):
                    return (
                        f"impact check {check['id']} (owner {check['owner']}) needs pass, or "
                        "pending with a limitation naming who covers it"
                    )
                return f"optional impact check {check['id']} needs pass or pending with limitation"
        if status == "pass" and (
            not str(result.get("evidence", "")).strip()
            or result.get("kind") not in ("fake", "mock", "manual", "live")
        ):
            return f"impact check {check['id']} needs evidence and kind"
    return ""


# #1001: the task cwd is not inside any git work tree (a multi-repo parent
# folder). There is no tree to pin, so the revision is this explicit marker —
# never a faked hash — and evidence for it may carry it or null.
NO_GIT_REVISION = "no-git"


def _outside_any_git_tree(cwd: str | Path) -> bool:
    """An existing dir with no ``.git`` entry on it or any ancestor — checked
    on disk, not by git's (localized) error text."""
    try:
        here = Path(cwd).resolve()
    except OSError:
        return False
    if not here.is_dir():
        return False
    return not any((d / ".git").exists() for d in (here, *here.parents))


# #1070: a multi-repo parent folder (cwd outside any git tree) pins the git
# repos under it instead. Bounded: projects.json `paths` under the cwd first;
# otherwise a scan of at most _SUBREPO_DEPTH levels / _SUBREPO_MAX_DIRS dirs,
# skipping hidden dirs, symlinks and the heavy trees below. Callers run this off
# the GUI thread (CLI process / cli_server done worker, #1061).
_SUBREPO_DEPTH = 3
_SUBREPO_MAX_DIRS = 2000
_SUBREPO_SKIP = frozenset(
    {"node_modules", "worktrees", "venv", "env", "__pycache__", "dist", "build", "target", "vendor"}
)
NO_GIT_HINT = (
    f"no git repo at the task cwd, its parent folders, its projects.json paths, "
    f"or its sub-folders up to depth {_SUBREPO_DEPTH} "
    f"(hidden dirs, symlinks and {', '.join(sorted(_SUBREPO_SKIP))} skipped)"
)


def _git(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], capture_output=True, timeout=5, creationflags=SUBPROCESS_NO_WINDOW
    )


def _registered_repos(base: Path, project: str | None) -> list[Path]:
    """Git roots of the project's projects.json ``paths`` that sit under *base*."""
    if not project:
        return []
    try:
        from . import config

        paths = (config.load_projects().get("projects", {}).get(project) or {}).get("paths") or {}
    except Exception:
        return []
    roots: set[Path] = set()
    for raw in paths.values() if isinstance(paths, dict) else ():
        if not isinstance(raw, str) or not raw:
            continue
        try:
            path = Path(raw).expanduser().resolve()
        except OSError:
            continue
        if path == base or not path.is_relative_to(base) or not path.is_dir():
            continue
        top = _git(["-C", str(path), "rev-parse", "--show-toplevel"])
        if top.returncode != 0:
            continue
        root = Path(top.stdout.decode("utf-8", errors="replace").strip()).resolve()
        if root != base and root.is_relative_to(base):
            roots.add(root)
    return sorted(roots)


def _scan_repos(base: Path) -> list[Path]:
    """Dirs with a ``.git`` entry under *base* (not descending into a repo)."""
    found: list[Path] = []
    level = [base]
    visited = 0
    for _depth in range(_SUBREPO_DEPTH):
        nxt: list[Path] = []
        for here in level:
            try:
                entries = sorted(os.scandir(here), key=lambda e: e.name)
            except OSError:
                continue
            for entry in entries:
                name = entry.name
                if name.startswith(".") or name.lower() in _SUBREPO_SKIP:
                    continue
                try:
                    if entry.is_symlink() or not entry.is_dir():
                        continue
                except OSError:
                    continue
                visited += 1
                if visited > _SUBREPO_MAX_DIRS:
                    return found
                path = Path(entry.path)
                if (path / ".git").exists():
                    found.append(path)
                else:
                    nxt.append(path)
        level = nxt
    return found


def git_revision(cwd: str | Path | None, project: str | None = None) -> str | None:
    """Hash HEAD plus the content of changed and untracked files, including deletions.

    Inside a git tree: ``git:<hash>`` of that tree. Outside any (#1070): the
    git repos under *cwd* (*project*'s registered paths first, else a bounded
    scan) combined as ``repos:<hash>`` over ``<posix rel path> + git:<hash>``
    sorted by path — any sub-repo change moves it. ``NO_GIT_REVISION`` when no
    repo is found (see ``NO_GIT_HINT``); ``None`` when a revision could not be
    read (git missing, timeout, bad cwd) — that stays a hard reject.
    The single function `task impact` and the done/subagent-done gate share."""
    return git_revision_detail(cwd, project)[0]


def _unreadable(where: object, exc: BaseException) -> str:
    """#1071: one line saying why git could not give a revision for *where*."""
    if shutil.which("git") is None:
        return "git was not found on PATH"
    if isinstance(exc, subprocess.TimeoutExpired):
        return f"git timed out after {exc.timeout:g}s in {where}"
    if isinstance(exc, subprocess.CalledProcessError):
        err = (exc.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()
        step = " ".join(str(a) for a in exc.cmd[3:])
        return f"`git {step}` failed in {where}: {(err[0] if err else 'no output')[:200]}"
    return f"could not read {where}: {type(exc).__name__}: {exc}"


def git_revision_detail(
    cwd: str | Path | None, project: str | None = None
) -> tuple[str | None, str]:
    """`git_revision` plus, when the revision is ``None``, why (#1071) — the
    repo and the git step that failed. Same values, same reject."""
    if not cwd:
        return None, "the task has no cwd"
    try:
        top = _git(["-C", str(cwd), "rev-parse", "--show-toplevel"])
        if top.returncode == 0:
            return _repo_revision(top.stdout.decode("utf-8", errors="replace").strip())
        if not _outside_any_git_tree(cwd):
            if not Path(cwd).is_dir():
                return None, f"the task cwd is not an existing folder: {cwd}"
            err = top.stderr.decode("utf-8", errors="replace").strip().splitlines()
            return None, f"git could not read the work tree at {cwd}: " + (
                err[0][:200] if err else "no output"
            )
        base = Path(cwd).resolve()
        repos = _registered_repos(base, project) or _scan_repos(base)
        if not repos:
            return NO_GIT_REVISION, ""
        digest = hashlib.sha256(b"repos\0")
        for rel, root in sorted((r.relative_to(base).as_posix(), r) for r in repos):
            rev, why = _repo_revision(str(root))
            if rev is None:
                return None, why
            digest.update(rel.encode("utf-8", errors="surrogateescape") + b"\0")
            digest.update(rev.encode("ascii") + b"\0")
        return "repos:" + digest.hexdigest()[:20], ""
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError) as exc:
        return None, _unreadable(cwd, exc)


# #1124: the revision used to read every changed and untracked file in full.
# In a work tree holding generated media or reports `takkub task impact` and
# `takkub done` sat for over 30 s. Small files are still hashed by content;
# a large file, or anything past the total, is fingerprinted by size + mtime.
_REV_CONTENT_MAX_FILE = 1024 * 1024
_REV_CONTENT_BUDGET = 32 * 1024 * 1024


def _repo_revision(root: str) -> tuple[str | None, str]:
    """``git:<hash>`` of one work tree (#833 format, unchanged by #1070), or
    ``None`` and why it could not be read (#1071)."""
    try:
        # #1087: a repo with no commit yet (fresh `git init`) has no HEAD to
        # diff against. It is still a readable tree: hash its staged and
        # untracked files instead of failing the whole revision.
        unborn = _git(["-C", root, "rev-parse", "--verify", "-q", "HEAD"]).returncode != 0 and (
            _git(["-C", root, "symbolic-ref", "-q", "HEAD"]).returncode == 0
        )
        head = (
            b"<no-commit>"
            if unborn
            else subprocess.run(
                ["git", "-C", root, "rev-parse", "HEAD"],
                capture_output=True,
                check=True,
                timeout=5,
                creationflags=SUBPROCESS_NO_WINDOW,
            ).stdout.strip()
        )
        changed = subprocess.run(
            ["git", "-C", root, "ls-files", "-z"]
            if unborn
            else ["git", "-C", root, "diff", "--name-only", "-z", "HEAD"],
            capture_output=True,
            check=True,
            timeout=5,
            creationflags=SUBPROCESS_NO_WINDOW,
        ).stdout
        untracked = subprocess.run(
            ["git", "-C", root, "ls-files", "--others", "--exclude-standard", "-z"],
            capture_output=True,
            check=True,
            timeout=5,
            creationflags=SUBPROCESS_NO_WINDOW,
        ).stdout
        digest = hashlib.sha256(head)
        budget = _REV_CONTENT_BUDGET
        for raw in sorted(set((changed + untracked).split(b"\0")) - {b""}):
            rel = raw.decode("utf-8", errors="surrogateescape")
            path = Path(root) / rel
            digest.update(raw + b"\0")
            try:
                info = path.stat() if path.is_file() else None
            except OSError:
                info = None
            if info is None:
                digest.update(b"<deleted>")
            elif info.st_size > _REV_CONTENT_MAX_FILE or info.st_size > budget:
                # #1124: size + mtime stand in for content past the budget.
                digest.update(b"<stat>%d:%d" % (info.st_size, info.st_mtime_ns))
            else:
                budget -= info.st_size
                digest.update(path.read_bytes())
        return "git:" + digest.hexdigest()[:20], ""
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        return None, _unreadable(root, exc)
