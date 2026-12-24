"""Issue tracker for agent-takkub cockpit — GitHub Issues backend.

All operations delegate to the `gh` CLI.

**Routing default = agent-takkub.** The cockpit's issue tracker is for
cockpit/orchestrator/CLI/UI bugs, so `new_issue` defaults `cockpit_bug=True`:
issues land on the **agent-takkub install repo** regardless of which project's
pane filed them. An agent forgetting a flag can no longer leak a cockpit bug
onto, say, the app-api repo. To deliberately file against the *active project's*
repo (cwd-detected), pass `cockpit_bug=False` (CLI: `--no-cockpit-bug`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from ._win_console import SUBPROCESS_NO_WINDOW
from .config import DATA_HOME, REPO_ROOT, load_projects

_SEVERITY_VALUES = ("low", "med", "high")

# Label colour map used when auto-creating missing labels.
_LABEL_COLORS: dict[str, str] = {
    "severity:high": "#d73a4a",
    "severity:med": "#fbca04",
    "severity:low": "#fef2c0",
}
_ROLE_LABEL_COLOR = "#c5def5"
_ROLES = (
    "frontend",
    "backend",
    "mobile",
    "devops",
    "qa",
    "reviewer",
    "critic",
    "codex",
    "gemini",
)


# ── gh helpers ────────────────────────────────────────────────────────────────


# gh subcommands that CHANGE something on GitHub. Read-only calls (view/list)
# stay allowed in tests — they can't pollute a tracker.
_MUTATING_GH = {("issue", "create"), ("issue", "close"), ("issue", "reopen"), ("label", "create")}


def _is_mutating_gh(args: tuple[str, ...]) -> bool:
    return tuple(args[:2]) in _MUTATING_GH


def _gh(
    *args: str,
    cwd: str | Path | None = None,
    input_text: str | None = None,
    timeout: int = 30,
) -> str:
    """Run gh CLI, return stdout. Raises RuntimeError on non-zero exit.

    A stalled auth/network/credential-helper call would otherwise block the
    caller (and the Qt main thread) indefinitely, so every gh invocation is
    bounded by `timeout` seconds — read/view default to 30s, mutating ops
    (create/close) pass a longer value (issue #12).
    """
    _require_gh()
    if _is_mutating_gh(args) and in_test_or_ci_process():
        raise RuntimeError(
            f"refusing to run mutating `gh {' '.join(args[:2])}` from a test/CI "
            "process (see issues.in_test_or_ci_process). Patch `issues._gh` in "
            "the test, or set TAKKUB_ALLOW_REAL_ISSUE_WRITE=1 for a deliberate "
            "manual smoke test."
        )
    cmd = ["gh", *args]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(cwd) if cwd else None,
            input=input_text,
            timeout=timeout,
            creationflags=SUBPROCESS_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"gh {' '.join(args[:2])} timed out after {timeout}s (network/auth stalled?)"
        ) from exc
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"gh exited {result.returncode}")
    return result.stdout.strip()


def _warn_local_fallback(op: str, reason: str = "") -> None:
    """Emit a visible stderr warning when an issue op silently falls back to
    the local .takkub_issues.json store because gh was unavailable. Without
    this, a local backlog stays invisible once gh recovers (issue #12)."""
    tail = f" ({reason})" if reason else ""
    print(
        f"⚠ takkub issue: gh unavailable — {op} used the local "
        f".takkub_issues.json store instead of GitHub{tail}. "
        "These items are NOT on GitHub; reconcile once gh works again.",
        file=sys.stderr,
    )


def _require_gh() -> None:
    import shutil

    if not shutil.which("gh"):
        raise RuntimeError(
            "gh CLI not found — install from https://cli.github.com/ and authenticate with 'gh auth login'"
        )


def in_test_or_ci_process() -> bool:
    """True when this process must never create a REAL GitHub issue.

    `auto_issue_capture` has had this guard since #188, but only for its own
    crash path — the `gh` layer itself was never gated, because before #297 a
    test could not reach a live mutating call anyway: with no resolvable
    checkout every cockpit-bug op fell into the local store. Making the repo a
    constant removed that accidental safety net and the very first suite run
    filed three junk issues against the public tracker.

    Enforced in `_gh` rather than in `new_issue`, for two reasons: it is the
    single place a real subprocess is spawned, and a test that patches `_gh`
    (most of them) is by definition not touching the network, so it stays
    unaffected instead of having its assertions rerouted.
    """
    if os.environ.get("TAKKUB_ALLOW_REAL_ISSUE_WRITE") == "1":
        return False  # deliberate escape hatch for a real manual smoke test
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    if os.environ.get("CI"):
        return True
    return "pytest" in sys.modules


def _looks_like_label_error(exc: Exception) -> bool:
    """True when a `gh issue create` failure is about labels, not the issue.

    Kept narrow on purpose: retrying an auth/network/rate-limit failure
    without labels would just fail again and hide the real reason.
    """
    msg = str(exc).lower()
    return "label" in msg


def _detect_repo(cwd: str | Path | None = None) -> str:
    """Return 'owner/repo' for the git remote in cwd. Raises RuntimeError if not GitHub."""
    try:
        repo = _gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner", cwd=cwd)
    except RuntimeError as exc:
        msg = str(exc)
        if (
            "not a git repository" in msg.lower()
            or "no git remote" in msg.lower()
            or "Could not resolve" in msg.lower()
        ):
            raise RuntimeError(
                f"no GitHub remote found in {cwd or '.'}. "
                "Create a repo with 'gh repo create' or set a remote with 'git remote add origin <url>'"
            ) from exc
        raise RuntimeError(f"cannot detect GitHub repo: {msg}") from exc
    if not repo:
        raise RuntimeError(f"directory {cwd or '.'} has no GitHub remote")
    return repo


def _ensure_label(label: str, color: str, repo: str, cwd: str | Path | None = None) -> None:
    """Create label if it doesn't exist; ignore 'already exists' error."""
    try:
        _gh("label", "create", label, "--color", color.lstrip("#"), "--repo", repo, cwd=cwd)
    except RuntimeError as exc:
        if "already exists" in str(exc).lower():
            return
        raise


def _ensure_labels(labels: list[str], repo: str, cwd: str | Path | None = None) -> None:
    """Ensure all needed labels exist in the repo."""
    for label in labels:
        if label in _LABEL_COLORS:
            color = _LABEL_COLORS[label]
        elif label.startswith("role:"):
            color = _ROLE_LABEL_COLOR
        elif label.startswith("noticed-in:"):
            color = "#e4e669"
        else:
            color = "#ededed"
        _ensure_label(label, color, repo, cwd=cwd)


# ── public API ────────────────────────────────────────────────────────────────


def _local_store_cwd(cwd: str | Path | None, *, cockpit_bug: bool) -> str | Path | None:
    """Where the LOCAL fallback ``.takkub_issues.json`` actually lives.

    Cockpit-bug ops always target ``DATA_HOME`` regardless of what repo path
    ``_cockpit_repo_cwd()`` resolved to (the ``REPO_ROOT`` venv ancestor on an
    installed build, a ``projects.json``-derived checkout, or an env
    override) — mutable local state must never vanish inside a read-only/
    ephemeral install dir (docs/audit/2026-07-05-installed-build-audit-gemini.md,
    finding 3) or leak an untracked JSON file into the user's own
    agent-takkub git checkout (issue #237). A no-op in a dev checkout, where
    ``DATA_HOME == REPO_ROOT`` already. Project ops (``cockpit_bug=False``)
    keep using the caller's cwd unchanged.
    """
    if cockpit_bug:
        return DATA_HOME
    return cwd


def _cockpit_repo_cwd() -> Path | None:
    """Best-effort path to the actual agent-takkub **git checkout**, for
    cockpit-bug issue routing (``cockpit_bug=True``).

    ``REPO_ROOT`` (``Path(__file__).resolve().parents[2]``) only IS that
    checkout in a dev checkout, where ``DATA_HOME == REPO_ROOT``. On an
    installed build it resolves into the venv install dir instead — no
    ``.git`` there at all — which made every cockpit-bug issue silently fall
    back to the local store, 100% of the time (issue #237).

    Resolution order:
      1. dev checkout → ``REPO_ROOT`` unchanged (existing behaviour).
      2. ``AGENT_TAKKUB_COCKPIT_REPO`` env var — explicit override for
         installs that want to point the tracker at a real checkout.
      3. the user's own ``projects.json`` ``"agent-takkub"`` project entry
         (``paths.main``), if it exists on disk and has a ``.git`` — the
         common case: a dev who also opened their own clone as a cockpit
         project. Confirmed present and correct on the install that filed
         issue #237.

    Returns ``None`` when nothing resolves — the caller must warn loudly and
    must NOT silently reuse the ``REPO_ROOT`` venv path (that was the bug).
    """
    if DATA_HOME == REPO_ROOT:
        return REPO_ROOT

    env = os.environ.get("AGENT_TAKKUB_COCKPIT_REPO")
    if env:
        candidate = Path(env).expanduser()
        if (candidate / ".git").exists():
            return candidate

    try:
        proj = load_projects().get("projects", {}).get("agent-takkub", {})
        main = (proj.get("paths") or {}).get("main")
    except Exception:
        main = None
    if main:
        candidate = Path(main).expanduser()
        if (candidate / ".git").exists():
            return candidate

    return None


# The cockpit's own issue tracker. A constant, not something to derive: every
# install files cockpit bugs here regardless of what (if anything) is checked
# out locally. Overridable so a fork can retarget its own tracker.
_DEFAULT_COCKPIT_REPO_SLUG = "takkub/agent-takkub"


def cockpit_repo_slug() -> str:
    """`owner/repo` of the cockpit's issue tracker (env-overridable)."""
    return (
        os.environ.get("AGENT_TAKKUB_COCKPIT_REPO_SLUG", "").strip() or _DEFAULT_COCKPIT_REPO_SLUG
    )


def _resolve_repo_for_op(
    cwd: str | Path | None, cockpit_bug: bool, op: str
) -> tuple[str | Path | None, str | None, bool]:
    """Resolve ``(detect_cwd, repo, use_local)`` for a cockpit-bug or
    project-scoped issue op.

    ``cockpit_bug=True`` routes through ``_cockpit_repo_cwd()`` and warns
    loudly (never silently) whenever that can't land on a real GitHub repo —
    either because no checkout could be located at all, or because
    ``_detect_repo`` itself failed against a checkout that WAS found (e.g. no
    remote configured on it). ``cockpit_bug=False`` (project-scoped) keeps
    the original quiet fallback: a bare no-remote project is a legit
    local-only mode there.
    """
    if not cockpit_bug:
        detect_cwd = cwd
        try:
            return detect_cwd, _detect_repo(detect_cwd), False
        except RuntimeError:
            return detect_cwd, None, True

    # A local checkout still wins when there is one: a contributor working on
    # a fork should file against the remote they actually work with, not the
    # upstream tracker.
    repo_cwd = _cockpit_repo_cwd()
    if repo_cwd is not None:
        detect_cwd = str(repo_cwd)
        try:
            return detect_cwd, _detect_repo(detect_cwd), False
        except RuntimeError:
            pass  # checkout found but no usable remote — fall through to upstream

    # #297: no checkout, or one without a usable remote. The cockpit's tracker
    # is a FIXED repo, so deriving it from a git checkout was never necessary —
    # and requiring one meant every plain `npm i -g` install (where DATA_HOME
    # != REPO_ROOT, no env override, no agent-takkub project registered) filed
    # cockpit bugs into a local JSON file nobody outside that machine ever saw.
    # Every dev box IS a checkout, which is exactly why this went unnoticed.
    return None, cockpit_repo_slug(), False


def _get_local_issues_path(cwd: str | Path | None) -> Path:
    return Path(cwd or ".").resolve() / ".takkub_issues.json"


def _actual_local_issues_path(cwd: str | Path | None) -> Path:
    """Return the store users can inspect, including the V2 cockpit store."""
    path = _get_local_issues_path(cwd)
    return _cockpit_bug_v2_target() if _is_cockpit_bug_path(path) else path


def _cockpit_bug_v2_target() -> Path:
    """`v2/state/issues/local.json` — the ONLY local-issues path with a V2
    target (ladder step 5's ``local-issues`` mapping is always
    ``DATA_HOME/.takkub_issues.json``, the cockpit-bug instance). A
    per-*project* ``.takkub_issues.json`` (any other ``cwd``) has no V2
    mapping and stays V1-only, same as before #504.

    Resolved against this module's own ``DATA_HOME`` binding (not a fresh
    ``effective_data_home()`` lookup) so it always agrees with
    :func:`_is_cockpit_bug_path`, which compares against that same name —
    including when a test monkeypatches ``agent_takkub.issues.DATA_HOME``
    directly."""
    from .core.storage.layout import storage_layout_v2

    return storage_layout_v2(DATA_HOME).state_issues / "local.json"


def _is_cockpit_bug_path(path: Path) -> bool:
    try:
        return path.resolve() == (DATA_HOME / ".takkub_issues.json").resolve()
    except OSError:
        return False


def _load_local_issues(cwd: str | Path | None) -> list[dict[str, Any]]:
    path = _get_local_issues_path(cwd)

    if _is_cockpit_bug_path(path):
        from .core.storage.v2_target import read_data

        # `fresh=True` (2026-09-23 review): `new_issue` is a read-modify-write
        # over this list — it picks the next number from `max(existing)` and
        # appends. The `takkub issue` CLI runs in its own process, so a row
        # written there seconds ago is invisible to this process's 3 s stat-free
        # cache: the number gets reused and one of the two issues is dropped by
        # the next save.
        data = read_data(_cockpit_bug_v2_target(), fresh=True)
        return data if isinstance(data, list) else []

    if not path.exists():
        return []
    try:
        with open(path, encoding="utf-8") as f:
            issues = json.load(f)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"could not read local issue store {path}: {exc}") from exc
    if not isinstance(issues, list):
        raise RuntimeError(f"local issue store {path} must contain a JSON list")
    return issues


def _filter_local_issues(
    issues: list[dict[str, Any]],
    *,
    filter_open: bool = False,
    filter_closed: bool = False,
    severity: str | None = None,
    role: str | None = None,
    noticed_in: str | None = None,
) -> list[dict[str, Any]]:
    results = []
    for iss in issues:
        if iss.get("migrated_to"):
            continue
        status = iss.get("status", "open").lower()
        if filter_open and not filter_closed and status != "open":
            continue
        if filter_closed and not filter_open and status != "closed":
            continue
        if severity and iss.get("severity") != severity:
            continue
        if role and iss.get("role") != role:
            continue
        if noticed_in and iss.get("noticed_in") != noticed_in:
            continue
        results.append(iss)
    return results


def _save_local_issues(issues: list[dict[str, Any]], cwd: str | Path | None) -> None:
    path = _get_local_issues_path(cwd)

    if _is_cockpit_bug_path(path):
        from .core.storage.v2_target import write_data

        try:
            write_data(_cockpit_bug_v2_target(), issues)
        except OSError as exc:
            raise RuntimeError(f"could not save local issue store {path}: {exc}") from exc
        return

    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(issues, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(f"could not save local issue store {path}: {exc}") from exc


def new_issue(
    title: str,
    body: str,
    *,
    severity: str = "med",
    noticed_in: str | None = None,
    role: str | None = None,
    tags: list[str] | None = None,
    cwd: str | Path | None = None,
    cockpit_bug: bool = True,
) -> tuple[int, str]:
    """Create an issue. Returns (number, url). Falls back to local store if GitHub is unavailable.

    `cockpit_bug` (default **True**) files the issue against the agent-takkub
    install repo (`_cockpit_repo_cwd()`'s git remote) regardless of cwd — the
    cockpit's tracker is for cockpit/orchestrator/CLI/UI bugs, so this is the safe
    default that stops a bug noticed inside e.g. an app-api pane from leaking
    onto the app-api repo. `noticed_in` still records where the bug surfaced
    (useful context, independent of the routing target).

    Pass `cockpit_bug=False` to deliberately route to the *active project's*
    repo via cwd-based `gh repo view` detection (CLI: `--no-cockpit-bug`).
    """
    if not title.strip():
        raise ValueError("title must not be empty")
    if severity not in _SEVERITY_VALUES:
        raise ValueError(f"severity must be one of {_SEVERITY_VALUES}, got {severity!r}")

    if cockpit_bug:
        # The cockpit tracker is public: no project name, no path, and no
        # `noticed-in:<project>` label ever leaves the machine.
        from .issue_scrub import scrub_public

        title, body, noticed_in = scrub_public(title), scrub_public(body), None

    detect_cwd, repo, use_local = _resolve_repo_for_op(
        cwd, cockpit_bug, f"new issue '{title[:40]}'"
    )

    labels: list[str] = [f"severity:{severity}"]
    if role:
        labels.append(f"role:{role}")
    if noticed_in:
        labels.append(f"noticed-in:{noticed_in}")
    if tags:
        labels.extend(tags)

    if not use_local:
        try:
            _ensure_labels(labels, repo, cwd=detect_cwd)
        except RuntimeError as exc:
            print(
                f"warn: could not ensure GitHub issue labels ({exc}); attempting issue create",
                file=sys.stderr,
            )

        try:
            base_args = ["issue", "create", "--repo", repo, "--title", title, "--body", body or ""]
            gh_args = list(base_args)
            for lbl in labels:
                gh_args += ["--label", lbl]

            try:
                out = _gh(*gh_args, cwd=detect_cwd, timeout=60)
            except RuntimeError as label_exc:
                # #297: filing into the shared cockpit tracker from a machine
                # that only has read access means `_ensure_labels` above could
                # not create anything, and `gh issue create --label <missing>`
                # is a hard error — so an install with no write access would
                # lose the whole report over a label. The report matters, the
                # labels do not: retry once without them.
                if not labels or not _looks_like_label_error(label_exc):
                    raise
                print(
                    f"warn: issue labels rejected by {repo} ({label_exc}); filing without labels",
                    file=sys.stderr,
                )
                out = _gh(*base_args, cwd=detect_cwd, timeout=60)
            url = out.splitlines()[-1] if out else ""
            number = 0
            if url:
                try:
                    number = int(url.rstrip("/").rsplit("/", 1)[-1])
                except (ValueError, IndexError):
                    pass
            return number, url
        except RuntimeError as exc:
            # Repo was detected but the create failed (network/auth/rate
            # limit) — this is the dangerous silent-divergence case worth a
            # visible warning. A bare no-remote project (outer except) is a
            # legit local-only mode and stays quiet.
            _warn_local_fallback(f"new issue '{title[:40]}'", reason=str(exc)[:60])
            use_local = True

    # Local fallback — when cockpit_bug=True, write to DATA_HOME's
    # .takkub_issues.json so a flaky `gh` doesn't scatter cockpit-bug
    # JSON files across every project the user touches.
    local_cwd = _local_store_cwd(detect_cwd, cockpit_bug=cockpit_bug)
    issues = _load_local_issues(local_cwd)
    number = max([iss.get("number", 0) for iss in issues] or [0]) + 1
    import datetime

    now_iso = datetime.datetime.now().isoformat() + "Z"
    new_iss = {
        "number": number,
        "title": title,
        "body": body or "",
        "status": "open",
        "severity": severity,
        "role": role or "",
        "noticed_in": noticed_in or "",
        "tags": tags or [],
        "url": f"local://issue/{number}",
        "created_at": now_iso,
        "closed_at": "",
    }
    issues.append(new_iss)
    _save_local_issues(issues, local_cwd)
    return number, new_iss["url"]


def list_issues(
    *,
    filter_open: bool = False,
    filter_closed: bool = False,
    noticed_in: str | None = None,
    role: str | None = None,
    severity: str | None = None,
    cwd: str | Path | None = None,
    cockpit_bug: bool = True,
) -> list[dict[str, Any]]:
    """Return list of issue dicts matching filters. Falls back to local store if GitHub is unavailable.

    `cockpit_bug` (default **True**) reads from the same place `new_issue`
    defaults to writing to — the agent-takkub install repo
    (`_cockpit_repo_cwd()`'s git remote), or its local-fallback store,
    regardless of `cwd`. Without this,
    `list_issues(cwd=<pane's actual dir>)` would query a completely different
    repo/store than the cockpit-bug issue `new_issue` just filed, and come
    back looking empty even though the data exists (issue #142). Pass
    `cockpit_bug=False` to read the *active project's* repo instead
    (cwd-based `gh repo view` detection, CLI: `--no-cockpit-bug`) — matching
    `new_issue`'s routing rule exactly.
    """
    detect_cwd, repo, use_local = _resolve_repo_for_op(cwd, cockpit_bug, "list issues")

    if not use_local:
        try:
            if filter_open and not filter_closed:
                state = "open"
            elif filter_closed and not filter_open:
                state = "closed"
            else:
                state = "all"

            gh_args = [
                "issue",
                "list",
                "--repo",
                repo,
                "--state",
                state,
                "--json",
                "number,title,state,labels,url,createdAt,closedAt",
                "--limit",
                "200",
            ]

            if severity:
                gh_args += ["--label", f"severity:{severity}"]
            if role:
                gh_args += ["--label", f"role:{role}"]
            if noticed_in:
                gh_args += ["--label", f"noticed-in:{noticed_in}"]

            out = _gh(*gh_args, cwd=detect_cwd)
            raw = json.loads(out) if out else []
            results = []
            for item in raw:
                label_names = [lb["name"] for lb in item.get("labels", [])]
                sev = next(
                    (lb.split(":")[-1] for lb in label_names if lb.startswith("severity:")), ""
                )
                r = next((lb.split(":")[-1] for lb in label_names if lb.startswith("role:")), "")
                ni = next(
                    (
                        lb.split("noticed-in:", 1)[-1]
                        for lb in label_names
                        if lb.startswith("noticed-in:")
                    ),
                    "",
                )
                extra_tags = [
                    lb
                    for lb in label_names
                    if not lb.startswith("severity:")
                    and not lb.startswith("role:")
                    and not lb.startswith("noticed-in:")
                ]
                results.append(
                    {
                        "number": item["number"],
                        "title": item["title"],
                        "status": item["state"].lower(),
                        "severity": sev,
                        "role": r,
                        "noticed_in": ni,
                        "tags": extra_tags,
                        "url": item["url"],
                        "created_at": item.get("createdAt", ""),
                        "closed_at": item.get("closedAt") or "",
                    }
                )

            # A prior gh outage/auth gap can leave issues stranded in the
            # local-fallback store (new_issue wrote there while gh was down).
            # Once gh recovers, this branch alone would silently stop showing
            # them forever — reproduces as "(no issues)" while
            # .takkub_issues.json still holds open records (issue #174).
            # Merge any matching backlog in instead of dropping it.
            local_cwd = _local_store_cwd(detect_cwd, cockpit_bug=cockpit_bug)
            try:
                all_local = _load_local_issues(local_cwd)
                pending_local = [i for i in all_local if not i.get("migrated_to")]
                if pending_local:
                    # A --open query will not contain a matching closed issue.
                    # Reconcile unique title matches across both states.
                    try:
                        gh_all = json.loads(
                            _gh(
                                "issue",
                                "list",
                                "--repo",
                                repo,
                                "--state",
                                "all",
                                "--json",
                                "number,title,state,url",
                                "--limit",
                                "1000",
                                cwd=detect_cwd,
                            )
                        )
                    except (RuntimeError, ValueError, json.JSONDecodeError):
                        gh_all = []
                    by_title: dict[str, list[dict]] = {}
                    for item in gh_all:
                        title_key = " ".join(item.get("title", "").casefold().split())
                        if title_key:
                            by_title.setdefault(title_key, []).append(item)
                    changed = False
                    for item in pending_local:
                        matches = by_title.get(
                            " ".join(item.get("title", "").casefold().split()), []
                        )
                        if len(matches) == 1:
                            item["migrated_to"] = matches[0]["url"]
                            item["status"] = "closed"
                            changed = True
                    if changed:
                        _save_local_issues(all_local, local_cwd)
                local_backlog = _filter_local_issues(
                    all_local,
                    filter_open=filter_open,
                    filter_closed=filter_closed,
                    severity=severity,
                    role=role,
                    noticed_in=noticed_in,
                )
            except RuntimeError:
                local_backlog = []
            # #1054: a local record the user already closed is settled — it
            # needs no GitHub twin, so it is still listed but never warned
            # about (the warning told people to run the close they had just
            # run, forever).
            still_open = [
                i for i in local_backlog if str(i.get("status", "open")).lower() == "open"
            ]
            if still_open:
                local_path = _actual_local_issues_path(local_cwd)
                print(
                    f"⚠ takkub issue: {len(still_open)} open local issue(s) in "
                    f"{local_path} never reached GitHub — included below. Re-file each "
                    "with 'takkub issue new' (same title = linked automatically on the "
                    "next list), or drop it with 'takkub issue close --local N'.",
                    file=sys.stderr,
                )
            results.extend(local_backlog)
            return results
        except RuntimeError:
            use_local = True

    # Local fallback
    return _filter_local_issues(
        _load_local_issues(_local_store_cwd(detect_cwd, cockpit_bug=cockpit_bug)),
        filter_open=filter_open,
        filter_closed=filter_closed,
        severity=severity,
        role=role,
        noticed_in=noticed_in,
    )


def close_issue(
    issue_id: str,
    *,
    note: str = "",
    cwd: str | Path | None = None,
    cockpit_bug: bool = True,
    local: bool = False,
) -> str:
    """Close an issue by number. Returns the issue URL. Falls back to local store if GitHub is unavailable.

    `cockpit_bug` (default **True**) targets the same repo/store `new_issue`
    files against by default — see `list_issues`'s docstring (issue #142).
    Pass `cockpit_bug=False` to close against the *active project's* repo
    instead (CLI: `--no-cockpit-bug`).
    """
    number = _parse_issue_number(issue_id)
    if cockpit_bug and note:
        from .issue_scrub import scrub_public

        note = scrub_public(note)
    if local:
        detect_cwd, repo, use_local = cwd, "", True
    else:
        detect_cwd, repo, use_local = _resolve_repo_for_op(cwd, cockpit_bug, f"close #{number}")

    if not use_local:
        try:
            gh_args = ["issue", "close", str(number), "--repo", repo]
            if note:
                gh_args += ["--comment", note]

            _gh(*gh_args, cwd=detect_cwd, timeout=60)
            return f"https://github.com/{repo}/issues/{number}"
        except RuntimeError as exc:
            _warn_local_fallback(f"close #{number}", reason=str(exc)[:60])
            use_local = True

    # Local fallback
    local_cwd = _local_store_cwd(detect_cwd, cockpit_bug=cockpit_bug)
    issues = _load_local_issues(local_cwd)
    found = False
    import datetime

    now_iso = datetime.datetime.now().isoformat() + "Z"
    for iss in issues:
        if iss.get("number") == number:
            iss["status"] = "closed"
            iss["closed_at"] = now_iso
            if note:
                if "comments" not in iss:
                    iss["comments"] = []
                iss["comments"].append({"body": note, "created_at": now_iso})
            found = True
            break
    if not found:
        raise RuntimeError(f"local issue #{number} not found")
    _save_local_issues(issues, local_cwd)
    return f"local://issue/{number}"


def show_issue(issue_id: str, *, cwd: str | Path | None = None, cockpit_bug: bool = True) -> str:
    """Return rendered issue text. Falls back to local store if GitHub is unavailable.

    `cockpit_bug` (default **True**) targets the same repo/store `new_issue`
    files against by default — see `list_issues`'s docstring (issue #142).
    Pass `cockpit_bug=False` to read the *active project's* repo instead
    (CLI: `--no-cockpit-bug`).
    """
    number = _parse_issue_number(issue_id)
    detect_cwd, repo, use_local = _resolve_repo_for_op(cwd, cockpit_bug, f"show #{number}")

    if not use_local:
        try:
            return _gh("issue", "view", str(number), "--repo", repo, cwd=detect_cwd)
        except RuntimeError:
            use_local = True

    # Local fallback
    issues = _load_local_issues(_local_store_cwd(detect_cwd, cockpit_bug=cockpit_bug))
    iss = next((i for i in issues if i.get("number") == number), None)
    if not iss:
        raise RuntimeError(f"local issue #{number} not found")

    lines = [
        f"title:\t{iss.get('title')}",
        f"state:\t{iss.get('status', 'open').upper()}",
        "author:\tlocal",
        f"created:\t{iss.get('created_at')}",
        f"severity:\t{iss.get('severity')}",
        f"role:\t{iss.get('role')}",
        f"noticed_in:\t{iss.get('noticed_in')}",
        f"tags:\t{', '.join(iss.get('tags', []))}",
        "",
        iss.get("body", ""),
    ]
    comments = iss.get("comments", [])
    if comments:
        lines.append("\n-- comments --")
        for comment in comments:
            lines.append(f"\ncomment:\t{comment.get('created_at')}")
            lines.append(comment.get("body", ""))
    return "\n".join(lines)


# ── ID parsing ────────────────────────────────────────────────────────────────


def _parse_issue_number(issue_id: str) -> int:
    """Accept '123', '#123', 'owner/repo#123' — return int. Raises ValueError."""
    s = str(issue_id).strip()
    if "#" in s:
        s = s.rsplit("#", 1)[-1]
    s = s.lstrip("#")
    try:
        n = int(s)
        if n <= 0:
            raise ValueError
        return n
    except ValueError:
        raise ValueError(
            f"invalid issue ID {issue_id!r} — expected GitHub issue number (e.g. 123, #123)"
        ) from None


# ── CLI helpers ────────────────────────────────────────────────────────────────


def _safe_print(text: str, **kwargs) -> None:
    try:
        print(text, **kwargs)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        print(text.encode(enc, errors="replace").decode(enc), **kwargs)


def _safe_col(val: str, width: int) -> str:
    return val.replace("\n", " ").replace("\r", "")[:width]


def _scope_desc(cwd: str | Path | None, cockpit_bug: bool) -> str:
    """One-line description of which repo/store a query targets, plus the
    active filters — so an empty '(no issues)' result reads as "this store
    genuinely has nothing" rather than "did my data disappear?" (issue #142:
    `list` used to silently query a different store than `new` wrote to).

    Shows the actually-resolved checkout path (`_cockpit_repo_cwd()`), not
    `REPO_ROOT` — on an installed build those differ, and printing REPO_ROOT
    here would repeat the exact wrong-path confusion from issue #237."""
    if cockpit_bug:
        repo_cwd = _cockpit_repo_cwd()
        if repo_cwd is None:
            return f"scope: cockpit (agent-takkub repo — UNRESOLVED, REPO_ROOT={REPO_ROOT} is not a checkout)"
        return f"scope: cockpit (agent-takkub repo, {repo_cwd})"
    return f"scope: active project (cwd={cwd or '.'})"


# ── CLI entry points (called from cli.py) ─────────────────────────────────────


_HEADER_OR_OPENER_RE = re.compile(
    r"^(?:#{1,6}(\s+.*)?|(?:อาการ|สาเหตุ|ที่ต้องแก้|ขั้นตอน|steps?(\s+to\s+reproduce)?|reproduction|description|symptoms?|expected|actual|summary|details?|notes?)\s*[:：—\-]?)$",
    re.IGNORECASE,
)


def _looks_truncated_body(body: str) -> str | None:
    """Return a descriptive reason if body appears to be cut off by shell/cmd.exe,
    or None if body looks complete (#741).
    """
    stripped = (body or "").strip()
    if not stripped:
        return None
    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if not lines:
        return None

    # Case 1: All non-empty lines are markdown headers or section openers (no content underneath)
    if all(_HEADER_OR_OPENER_RE.match(line) for line in lines):
        return f"body contains only header(s) with no description ({lines[0]!r})"

    # Case 2: Only 1 line received, and it looks like a header or ends with dangling colon
    if len(lines) == 1:
        line = lines[0]
        if _HEADER_OR_OPENER_RE.match(line):
            return f"body contains only a header line ({line!r}) with no description"
        if line.endswith(":") or line.endswith("："):
            return f"body ends with a dangling colon ({line!r}) with no description"

    return None


def cockpit_version_line() -> str:
    """`cockpit version: 2.2.35 · windows` — the footer every cockpit issue
    carries so a bug can be tied to the build (and OS) that hit it."""
    from . import __version__

    os_name = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
    return f"cockpit version: {__version__} · {os_name}"


def cmd_issue_new(args: Any) -> dict:
    """Handler for `takkub issue new`."""
    title: str = args.title
    body: str = args.body or ""

    # (#679) --body-file <path> or "-" (stdin): the file/stdin route bypasses
    # shell interpolation entirely, so a body full of backticks/$() survives
    # byte-for-byte — same contract as `assign --task-file` (#491). Resolved
    # BEFORE the editor fallback: an explicit file that yields "" is a
    # deliberate empty body, never a reason to open $EDITOR.
    body_file = getattr(args, "body_file", None)
    if body_file is not None:
        if args.body is not None:
            return {
                "ok": False,
                "msg": "--body and --body-file are mutually exclusive — pass one or the other",
            }
        if body_file == "-":
            body = sys.stdin.read()
        else:
            try:
                body = Path(body_file).read_text(encoding="utf-8")
            except OSError as exc:
                return {"ok": False, "msg": f"could not read --body-file {body_file}: {exc}"}

    if not body and body_file is None:
        # #643: a cockpit pane IS a tty (ConPTY), so the isatty() check alone
        # let `takkub issue new` with no --body launch notepad inside a pane
        # with no human at it — the command sat silent past 120s. Any pane
        # (TAKKUB_ROLE set) is non-interactive by definition.
        import os as _os

        in_pane = bool((_os.environ.get("TAKKUB_ROLE") or "").strip())
        if in_pane or not sys.stdin.isatty():
            why = "running inside a cockpit pane" if in_pane else "no TTY"
            return {
                "ok": False,
                "msg": (
                    f'no --body provided and {why} — pass --body "<text>" explicitly, '
                    '--body-file <path> (or "-" for stdin; survives backticks, #679), '
                    'or --body "" for an empty body'
                ),
            }
        import os
        import shlex
        import subprocess
        import tempfile

        editor = os.environ.get("EDITOR", os.environ.get("VISUAL", "notepad"))
        with tempfile.NamedTemporaryFile(
            suffix=".md", delete=False, mode="w", encoding="utf-8"
        ) as f:
            tmppath = f.name
        try:
            if sys.platform == "win32" and os.path.exists(editor):
                editor_args = [editor]
            else:
                editor_args = shlex.split(editor, posix=sys.platform != "win32")
                if sys.platform == "win32":
                    editor_args = [arg.strip('"') for arg in editor_args]
            try:
                # subprocess-console-ok: interactive editor needs the real console
                ret = subprocess.call([*editor_args, tmppath])
            except (FileNotFoundError, OSError) as exc:
                return {"ok": False, "msg": f"could not launch editor {editor!r}: {exc}"}
            if ret != 0:
                return {"ok": False, "msg": f"editor exited with code {ret}"}
            body = Path(tmppath).read_text(encoding="utf-8")
        finally:
            try:
                os.unlink(tmppath)
            except OSError:
                pass

    trunc_reason = _looks_truncated_body(body)
    if trunc_reason and not getattr(args, "force", False):
        win_hint = (
            " On Windows (PowerShell/cmd.exe), multiline arguments passed via --body "
            "are truncated at the first newline by cmd.exe (takkub.cmd shim, #741). "
            'Pass multiline text using --body-file <path> (or "-" for stdin, e.g. '
            "`$body | takkub issue new ... --body-file -`)."
            if body_file is None
            else ""
        )
        return {
            "ok": False,
            "msg": (
                f"issue body appears truncated ({trunc_reason}).{win_hint} "
                "Pass --force to file this issue anyway."
            ),
        }

    # #939: stamp the cockpit version unless the reporter already gave one.
    # Only an explicit "cockpit version:" line counts — a body that merely
    # mentions some other "version" (node, codex…) used to skip the stamp.
    if "cockpit version:" not in body.lower():
        body = f"{body.rstrip()}\n\n---\n{cockpit_version_line()}".lstrip()

    if getattr(args, "issues_dir", None):
        print(
            "warn: --issues-dir is deprecated and ignored (issues now stored in GitHub)",
            file=sys.stderr,
        )

    tags = [t.strip() for t in args.tag.split(",")] if getattr(args, "tag", None) else None
    cwd = getattr(args, "cwd", None)

    try:
        number, url = new_issue(
            title,
            body,
            severity=getattr(args, "severity", "med") or "med",
            noticed_in=getattr(args, "noticed_in", None),
            role=getattr(args, "role", None),
            tags=tags or None,
            cwd=cwd,
            cockpit_bug=getattr(args, "cockpit_bug", True),
        )
    except (ValueError, RuntimeError) as exc:
        return {"ok": False, "msg": str(exc)}

    print(f"#{number}  {url}")
    # Issue #237: "ok: created #N" alone was indistinguishable from a real
    # GitHub issue — the whole point of this message is what tripped the
    # bug (a wrong-but-quiet local fallback looked identical to success).
    local_tag = (
        " (LOCAL ONLY — did not reach GitHub, see warning above)"
        if url.startswith("local://")
        else ""
    )
    return {"ok": True, "msg": f"created #{number}{local_tag}"}


def cmd_issue_list(args: Any) -> dict:
    """Handler for `takkub issue list`."""
    if getattr(args, "issues_dir", None):
        print("warn: --issues-dir is deprecated and ignored", file=sys.stderr)

    cwd = getattr(args, "cwd", None)
    cockpit_bug = getattr(args, "cockpit_bug", True)
    try:
        items = list_issues(
            filter_open=getattr(args, "open", False),
            filter_closed=getattr(args, "closed", False),
            noticed_in=getattr(args, "noticed_in", None),
            role=getattr(args, "role", None),
            severity=getattr(args, "severity", None),
            cwd=cwd,
            cockpit_bug=cockpit_bug,
        )
    except (ValueError, RuntimeError) as exc:
        return {"ok": False, "msg": str(exc)}

    _safe_print(_scope_desc(cwd, cockpit_bug))
    if not items:
        _safe_print("(no issues)")
        return {"ok": True, "msg": "0 issue(s)"}

    _safe_print(f"{'#':<6} {'SEV':<5} {'STATUS':<8} {'ROLE':<12} {'NOTICED_IN':<14} TITLE")
    _safe_print("-" * 80)
    for item in items:
        _safe_print(
            f"{('L' if str(item.get('url', '')).startswith('local://') else '#') + str(item['number']):<6} "
            f"{item.get('severity', ''):<5} "
            f"{item.get('status', ''):<8} "
            f"{item.get('role', ''):<12} "
            f"{item.get('noticed_in', ''):<14} "
            f"{_safe_col(item.get('title', ''), 50)}"
        )
    return {"ok": True, "msg": f"{len(items)} issue(s)"}


def cmd_issue_close(args: Any) -> dict:
    """Handler for `takkub issue close`."""
    if getattr(args, "issues_dir", None):
        print("warn: --issues-dir is deprecated and ignored", file=sys.stderr)

    cwd = getattr(args, "cwd", None)
    try:
        url = close_issue(
            args.id,
            note=getattr(args, "note", "") or "",
            cwd=cwd,
            cockpit_bug=getattr(args, "cockpit_bug", True),
            local=getattr(args, "local", False),
        )
    except (ValueError, RuntimeError) as exc:
        return {"ok": False, "msg": str(exc)}

    print(f"closed: {url}")
    local_tag = " (LOCAL ONLY — did not reach GitHub)" if url.startswith("local://") else ""
    return {"ok": True, "msg": f"closed #{args.id}{local_tag}"}


def cmd_issue_show(args: Any) -> dict:
    """Handler for `takkub issue show`."""
    if getattr(args, "issues_dir", None):
        print("warn: --issues-dir is deprecated and ignored", file=sys.stderr)

    cwd = getattr(args, "cwd", None)
    try:
        content = show_issue(args.id, cwd=cwd, cockpit_bug=getattr(args, "cockpit_bug", True))
    except (ValueError, RuntimeError) as exc:
        return {"ok": False, "msg": str(exc)}

    _safe_print(content, end="")
    # #341 write-confirmation check (cli.py) treats an empty `msg` on a
    # write-bucketed command as an unconfirmed silent success — "issue" is in
    # that bucket for `issue new`/`issue close`, and "show" shares the bucket
    # since the check keys on the top-level command name. `quiet` tells it the
    # confirmation is genuinely elsewhere: the content just printed above.
    return {"ok": True, "msg": "", "quiet": True}
