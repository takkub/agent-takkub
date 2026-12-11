"""Smoke test against a running stack for the Node qa-gate (#475).

Follow-up to #469's proposal 3: typecheck/test/prisma-drift are all static —
none of them ever talks to a running app, so #469's case 3 (a column renamed
in code but never migrated on a real DB — sync jobs silently no-op because
the unit test mocked the DB) had nothing in qa-gate to catch it. This runs
the project's own smoke script against a stack the caller (devops/qa)
already brought up — it never starts or stops one itself ("ห้ามเทสเปลือง";
booting a stack on every full gate would be far too slow to pay on every
`done`), so no docker-compose file / no running service is a visible skip,
never a FAIL. Opt-in by project shape (a `smoke`/`e2e:smoke`/`test:smoke`
script must exist) and can be turned off entirely with `TAKKUB_QA_SMOKE=0`.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ._win_console import gate_popen_kwargs
from .verify import (
    bail_disabled,
    failure_signature,
    load_package_json,
    pm_run,
    strict_exit,
    workspace_dirs,
)

_SMOKE_SCRIPT_NAMES: tuple[str, ...] = ("smoke", "e2e:smoke", "test:smoke")
_COMPOSE_FILENAMES: tuple[str, ...] = (
    "docker-compose.yml",
    "docker-compose.yaml",
    "compose.yml",
    "compose.yaml",
)
_DOCKER_TIMEOUT_S = 15
_DEFAULT_SMOKE_TIMEOUT_S = 300.0


@dataclass
class SmokeFinding:
    ok: bool
    skipped: bool
    detail: str
    bail_off: bool = False


def _tail(text: str, lines: int = 15) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def find_smoke_script(root: Path, pkg: dict) -> tuple[Path, str] | None:
    """The first (dir, script name) pair carrying a smoke script — root's own
    `package.json` first, then each workspace package, `_SMOKE_SCRIPT_NAMES`
    order within each."""
    scripts = pkg.get("scripts")
    if isinstance(scripts, dict):
        for name in _SMOKE_SCRIPT_NAMES:
            if name in scripts:
                return root, name
    for rel in workspace_dirs(root, pkg):
        wdir = root / rel
        wscripts = load_package_json(wdir).get("scripts")
        if isinstance(wscripts, dict):
            for name in _SMOKE_SCRIPT_NAMES:
                if name in wscripts:
                    return wdir, name
    return None


def _find_compose_file(root: Path) -> Path | None:
    for name in _COMPOSE_FILENAMES:
        candidate = root / name
        if candidate.exists():
            return candidate
    return None


def _stack_is_running(compose_file: Path, env: dict) -> bool:
    """At least one service reported running by `docker compose ps` — never
    raises: no docker daemon, no `docker` binary, and a timeout all just mean
    "not running" here, same as an absent compose file."""
    try:
        proc = subprocess.run(
            [
                "docker",
                "compose",
                "-f",
                compose_file.name,
                "ps",
                "--services",
                "--filter",
                "status=running",
            ],
            cwd=str(compose_file.parent),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=_DOCKER_TIMEOUT_S,
            **gate_popen_kwargs(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0:
        return False
    return any(line.strip() for line in proc.stdout.splitlines())


def run_smoke_check(root: Path, pkg: dict, pm: str, env: dict) -> SmokeFinding | None:
    """`None` = nothing to report at all — no smoke script found (the common
    case) or `TAKKUB_QA_SMOKE=0`. Otherwise a running-stack check gates
    whether the script actually runs; a FAIL here is a real gate FAIL (#469
    case 3's whole point — a mocked unit test can't catch this)."""
    if env.get("TAKKUB_QA_SMOKE") == "0":
        return None
    found = find_smoke_script(root, pkg)
    if found is None:
        return None
    script_dir, script_name = found

    compose_file = _find_compose_file(root)
    if compose_file is None or not _stack_is_running(compose_file, env):
        return SmokeFinding(
            True,
            True,
            f"{script_name}: stack ไม่ได้รัน — devops ยก stack ก่อนถ้าต้องการ smoke",
        )

    try:
        timeout_s = float(env.get("TAKKUB_QA_SMOKE_TIMEOUT_S", _DEFAULT_SMOKE_TIMEOUT_S))
    except ValueError:
        timeout_s = _DEFAULT_SMOKE_TIMEOUT_S

    try:
        cmd, env = strict_exit(pm_run(pm, script_name), env)
        proc = subprocess.run(
            cmd,
            cwd=str(script_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout_s,
            **gate_popen_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return SmokeFinding(False, False, f"{script_name} timed out after {timeout_s:.0f}s")
    except OSError as e:
        return SmokeFinding(False, False, f"{script_name} refuse: {type(e).__name__}: {e}")

    output = (proc.stdout or "") + (proc.stderr or "")
    bail_off = bail_disabled(script_dir)
    signature = failure_signature(output) if bail_off else None
    if proc.returncode == 0 and not signature:
        return SmokeFinding(True, False, f"{script_name} passed: {_tail(output)}", bail_off)
    why = f"exit {proc.returncode}" + (f", {signature}" if signature else "")
    return SmokeFinding(False, False, f"{script_name} FAILED ({why}): {_tail(output)}", bail_off)


# ── #1094: which compose services does a set of changed files rebuild? ──────

_COMPOSE_VAR_RE = re.compile(r"\$\{(\w+)(?::?-([^}]*))?\}")


def _local_path(base: Path, value: str) -> Path | None:
    """*value* from a compose file as an absolute path; None for a remote
    context or a `${VAR}` nothing here can resolve."""
    value = _COMPOSE_VAR_RE.sub(lambda m: os.environ.get(m[1]) or m[2] or m[0], value)
    if "://" in value or value.startswith("git@") or "$" in value:
        return None
    return Path(os.path.abspath(base / value))


def compose_changed_services(
    compose: dict, compose_dir: Path, changed: list[Path]
) -> tuple[list[str], list[str]]:
    """``(to_build, to_recreate)`` for the *changed* files (absolute paths).

    A service rebuilds when a file sits inside its build context (or an
    additional context) or is its Dockerfile. A changed Dockerfile counts only
    for the services built from it, even under a context shared by several.
    A context that cannot be resolved rebuilds on any change: over-building
    beats shipping a stale image. `to_recreate` adds services that reuse a
    rebuilt service's `image` without building it.

    ponytail: one compose file, no `extends`/`include`/override merging and no
    `.dockerignore` (ignoring it can only cause an extra rebuild)."""
    services = compose.get("services") or {}
    contexts: dict[str, list[Path | None]] = {}
    dockerfiles: dict[str, Path] = {}
    for name, svc in services.items():
        build = (svc or {}).get("build")
        if build is None:
            continue
        if isinstance(build, str):
            build = {"context": build}
        context = _local_path(compose_dir, str(build.get("context") or "."))
        extra = build.get("additional_contexts") or {}
        if isinstance(extra, list):
            extra = dict(item.split("=", 1) for item in extra if "=" in item)
        contexts[name] = [context] + [
            _local_path(compose_dir, str(v))
            for v in extra.values()
            # image / service references are not directories on this machine
            if "://" not in str(v) and not str(v).startswith("service:")
        ]
        if context is not None and "dockerfile_inline" not in build:
            dockerfile = _local_path(context, str(build.get("dockerfile") or "Dockerfile"))
            if dockerfile is not None:
                dockerfiles[name] = dockerfile

    hit: set[str] = set()
    for raw in changed:
        path = Path(os.path.abspath(raw))
        owners = {n for n, d in dockerfiles.items() if d == path}
        hit |= owners or {
            n
            for n, dirs in contexts.items()
            if any(d is None or path.is_relative_to(d) for d in dirs)
        }
    build_list = [n for n in services if n in hit]
    images = {services[n].get("image") for n in build_list} - {None}
    recreate = [n for n in services if n in hit or (services[n] or {}).get("image") in images]
    return build_list, recreate


def _git_names(root: Path, *args: str) -> list[str]:
    """NUL-separated path list from git (so non-ASCII names stay intact)."""
    proc = subprocess.run(
        ["git", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=_DOCKER_TIMEOUT_S,
        **gate_popen_kwargs(),
    )
    if proc.returncode != 0:
        raise ValueError(f"git {args[0]} failed: {proc.stderr.strip()}")
    return [n for n in proc.stdout.split("\0") if n]


_OVERRIDE_NAMES = tuple(
    f"{stem}.override.{ext}" for stem in ("compose", "docker-compose") for ext in ("yml", "yaml")
)
_LOCKFILE_RE = re.compile(
    r"^(?:package(?:-lock)?\.json|pnpm-(?:lock|workspace)\.yaml|yarn\.lock|bun\.lockb?|uv\.lock"
    r"|poetry\.lock|pipfile(?:\.lock)?|pyproject\.toml|requirements[\w.-]*\.txt"
    r"|cargo\.(?:toml|lock)|go\.(?:mod|sum)|gemfile(?:\.lock)?|composer\.(?:json|lock))$",
    re.I,
)
_DOC_RE = re.compile(r"\.md$|^license(?:\.txt)?$", re.I)


def _git_top(path: Path) -> Path | None:
    while not path.is_dir() and path != path.parent:
        path = path.parent
    try:
        return Path(_git_names(path, "rev-parse", "--show-toplevel")[0].strip()).resolve()
    except (ValueError, IndexError, OSError):
        return None


def _built_ref(root: Path, project: str = "") -> tuple[str, list[str]] | None:
    """``(head, files then uncommitted)`` of the last build round this batch
    that passed on *root*. A pushed commit is not a built one, so the upstream
    is no reference."""
    from . import verify_ladder

    project = project or os.environ.get("TAKKUB_PROJECT") or ""
    record = verify_ladder.load(project)["passes"].get(verify_ladder.BUILD) or {}
    for known, rec in (record.get("snapshot") or {}).items():
        if Path(known).resolve() == root:
            return rec["head"], list(rec["dirty"])
    return None


def _local_changes(root: Path, since: str | None, project: str = "") -> tuple[list[str], str, str]:
    """``(names, source, doubt)``: uncommitted + untracked + committed since
    *since* (default: the last passed build). *doubt* is why the list may be
    short."""
    if _git_top(root) is None:
        return [], "no git", f"{root} is not a git repository — changed files are unknown"
    untracked = _git_names(root, "ls-files", "--others", "--exclude-standard", "-z")
    diff = ("diff", "--name-only", "--no-renames", "-z")
    if since:
        names = _git_names(root, *diff, "--end-of-options", since, "--")
        return names + untracked, f"since {since}", ""
    built = _built_ref(root, project)
    if built:
        head, dirty = built
        try:
            names = _git_names(root, *diff, "--end-of-options", head, "--")
        except ValueError:
            pass
        else:
            # What was uncommitted at that build may have been reverted since.
            return names + untracked + dirty, f"since last passed build {head[:8]}", ""
    return (
        untracked,
        "no reference",
        "no passed build is recorded here, so it is unknown which commits the running "
        "images lack (pass --since <built ref>)",
    )


def _doubts(
    compose: dict, compose_file: Path, root: Path, changed: list[Path], overrides: list[Path]
) -> list[str]:
    """Reasons the per-service answer cannot be trusted."""
    found = [f"override file {o.name} is not merged here" for o in overrides]
    if os.environ.get("COMPOSE_FILE"):
        found.append("COMPOSE_FILE is set — docker may read other compose files")
    if "include" in compose:
        found.append("compose uses `include`, which is not followed")
    for name, svc in (compose.get("services") or {}).items():
        if "extends" in (svc or {}):
            found.append(f"service {name} uses `extends`, which is not followed")
        build = (svc or {}).get("build")
        if build is None:
            continue
        if "$" in str(build):
            found.append(f"service {name}: build uses ${{VAR}} (.env is not read)")
        context = build if isinstance(build, str) else str(build.get("context") or ".")
        directory = _local_path(compose_file.parent, context)
        if directory is None:
            found.append(f"service {name}: context {context} is not a local directory")
        elif _git_top(directory) != root:
            found.append(f"service {name}: context {context} is outside this git repository")
    for path in changed:
        if path == compose_file:
            found.append(f"{path.name} (the compose file) changed")
        elif compose_changed_services(compose, compose_file.parent, [path])[0]:
            continue
        elif _LOCKFILE_RE.match(path.name):
            found.append(f"lockfile/manifest {path.name} changed outside every build context")
        elif path.parent in (root, compose_file.parent) and not _DOC_RE.search(path.name):
            found.append(f"shared root file {path.name} changed outside every build context")
    return list(dict.fromkeys(found))


def affected_services(root: Path, compose_file: Path, since: str | None = None, project: str = ""):
    """``(compose, overrides, changed, build, recreate, reasons, source)`` — the
    one answer to "what must rebuild", for `compose-changed` and the devops
    limits alike. Any entry in *reasons* means the lists cannot be trusted."""
    import yaml

    names, source, doubt = _local_changes(root, since, project)
    try:
        compose = yaml.safe_load(compose_file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"cannot read {compose_file}: {e}") from e
    changed = [root / n for n in sorted(set(names))]
    build, recreate = compose_changed_services(compose, compose_file.parent, changed)
    overrides = [
        o for n in _OVERRIDE_NAMES if (o := compose_file.parent / n).is_file() and o != compose_file
    ]
    reasons = [doubt] if doubt else []
    reasons += _doubts(compose, compose_file, root, changed, overrides)
    if not recreate and not since:
        reasons.append(
            "nothing local touches a service, but without --since it is unknown what the "
            "running images were built from"
        )
    return compose, overrides, changed, build, recreate, reasons, source


def compose_changed_report(cwd: Path, since: str | None = None, file: str | None = None) -> str:
    """Text for `takkub compose-changed`: the affected services and the docker
    commands to run. Read-only — never calls docker.

    Default-deny: whenever "this service need not rebuild" cannot be shown, the
    answer is to build everything, with the reasons.

    ponytail: git-ignored files inside a context are never seen as changed, and
    `.dockerignore` is not read (that only ever adds a rebuild)."""
    from .qa_gate import worktree_root

    cwd = cwd.resolve()
    root = worktree_root(cwd).resolve()
    if file:
        compose_file: Path | None = (cwd / file).resolve()
    else:
        compose_file = _find_compose_file(cwd) or _find_compose_file(root)
    if compose_file is None or not compose_file.is_file():
        raise ValueError(f"no compose file found ({file or root}) — pass --file <path>")
    compose, overrides, changed, build, recreate, reasons, source = affected_services(
        root, compose_file, since
    )
    head = f"{len(changed)} changed file(s) [{source}] · {compose_file}"
    # Outside the default location docker would not find the file by itself.
    prefix = "docker compose"
    if file or compose_file.parent != cwd:
        # -f turns off docker's automatic override loading, so name those too.
        prefix += "".join(f' -f "{f}"' for f in (compose_file, *overrides))
    if reasons:
        return "\n".join(
            [
                head,
                "UNSURE which services are affected — build ALL of them:",
                *(f"  - {r}" for r in reasons),
                f"services: {' '.join(compose.get('services') or {}) or '(all)'}",
                f"{prefix} build",
                f"{prefix} up -d",
            ]
        )
    if not recreate:
        return f"{head}\nno service to rebuild (compared {source})"
    lines = [
        head,
        f"services: {' '.join(recreate)}",
        f"{prefix} build {' '.join(build)}",
        f"{prefix} up -d --no-deps {' '.join(recreate)}",
    ]
    if not since:
        lines.append(f"note: compared {source} only — for a deploy pass --since <built ref>")
    return "\n".join(lines)
