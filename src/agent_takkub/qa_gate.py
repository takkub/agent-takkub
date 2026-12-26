"""Canonical QA gate (#325) — the ONE entrypoint for pytest + ruff +
import-linter, run identically from a qa pane, CI, and a user's terminal.

Fixes the two footguns that used to bite ad-hoc invocations:
  * system python + PYTHONPATH=src ("fake packaging bug") — every step here
    resolves and invokes the shared `.venv`'s own pytest/ruff/lint-imports
    binaries directly whenever that venv exists, so it never matters which
    interpreter launched `takkub`. `venv-check` refuses outright if the venv
    exists but is missing a tool (broken install) rather than silently
    falling back to a bare command name that might resolve to something else
    on PATH.
  * exit code swallowed by a shell pipe — every step runs via
    `subprocess.run()` with no `shell=True`/pipe; `.returncode` is read back
    directly, never inferred from piped output.

No local `.venv` (CI, or a fresh machine before the shared venv exists) is a
supported, not a refused, state — the running interpreter (`sys.executable`)
is trusted then, exactly as CI's own `pip install -e .[dev]` step already
made it the correct one.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ._win_console import gate_popen_kwargs

# Mirrors core/*/flag.py's os.environ.get(...) == "1" contract exactly —
# #309 Phase 9's 5 named flags (context has no module yet, see
# core_v2_settings.py's own comment, but the env var is still forced for the
# day it exists).
V2_FLAG_ENV_VARS: tuple[str, ...] = (
    "TAKKUB_V2_ROUTER",
    "TAKKUB_V2_CONVERSATION",
    "TAKKUB_V2_CONTEXT",
    "TAKKUB_V2_BRAIN",
    "TAKKUB_V2_SCHEDULER",
)

_WIN = os.name == "nt"

# #349: full pytest died silently (exit 127, ~1 in 3-4 full runs) with no
# traceback, no pytest summary, and no evidence of *why* — the leading
# suspect (OOM) was unprovable because nothing sampled memory while it ran.
# Sampling every 30s is effectively free next to a 600s+ full run and turns
# "no evidence" into "here's what memory looked like right before it died".
_MEMORY_SAMPLE_INTERVAL_S = 30.0

# pytest's own documented exit codes (https://docs.pytest.org/en/stable/
# reference/exit-codes.html) — anything outside this set (127, a negative
# signal-kill code, a Windows fault code like 3221225477) is the #349
# signature: the process died a way pytest itself never defined, which is
# exactly when a normal "N passed/failed" summary line goes missing too.
_PYTEST_DEFINED_EXIT_CODES = frozenset({0, 1, 2, 3, 4, 5})
_PYTEST_SUMMARY_RE = re.compile(
    r"=+\s+.*\b(?:passed|failed|error|no tests ran|deselected)\b.*\s+=+"
)

# #401: distinct from pytest's own 0-5 range and from a passthrough tool
# returncode — a caller (CI, cmd_qa_gate) needs to tell "this venv is
# genuinely missing a dev tool" apart from "a real test/lint failed" without
# scraping stdout. 78 is sysexits.h's EX_CONFIG ("something was found in an
# unconfigured or misconfigured state") — not load-bearing, just a
# self-documenting, unlikely-to-collide choice.
ENV_GAP_EXIT_CODE = 78

# Install hint shown on an ENV_GAP step — the pip package name, which is not
# always the same as the console-script name (`lint-imports` ships in the
# `import-linter` package).
_PIP_INSTALL_HINT = {
    "pytest": "pip install pytest",
    "ruff": "pip install ruff",
    "lint-imports": "pip install import-linter",
}


def _sample_memory_line() -> str:
    """One diagnostic line: wall-clock, system available memory, and the
    RSS of every child process this gate has spawned so far (pytest/ruff/
    lint-imports run as a direct child, so this is that child's own memory
    footprint at the moment of the sample).

    psutil is already a hard dependency of this project (resource_governor.py,
    performance_settings.py) and abstracts the Windows/macOS difference
    itself — `virtual_memory()` and `Process.children()`/`memory_info()` are
    the same call on both, so no `sys.platform` branch is needed here; that
    parity is exactly why the rest of the codebase already relies on psutil
    the same way cross-platform.

    Must never raise into the sampler thread — a resource-exhaustion moment
    is exactly when psutil itself is more likely to fail too (permission
    denied, process already gone).
    """
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        import psutil

        vm = psutil.virtual_memory()
        rss_bytes = 0
        child_count = 0
        for child in psutil.Process(os.getpid()).children(recursive=True):
            try:
                rss_bytes += child.memory_info().rss
                child_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return (
            f"{ts}  system_available={vm.available / 1024 / 1024:.0f}MB"
            f"  system_total={vm.total / 1024 / 1024:.0f}MB"
            f"  subprocess_rss={rss_bytes / 1024 / 1024:.0f}MB"
            f"  ({child_count} child process{'es' if child_count != 1 else ''})"
        )
    except Exception as e:
        return f"{ts}  memory sample failed: {type(e).__name__}: {e}"


def _is_silent_pytest_abort(name: str, returncode: int, output: str) -> bool:
    """True for pytest's #349 signature: an exit code pytest itself never
    documents, with no terminal summary line printed — proof the process
    died before reaching its own reporting, not a normal test failure."""
    if name != "pytest" or returncode in _PYTEST_DEFINED_EXIT_CODES:
        return False
    return not _PYTEST_SUMMARY_RE.search(output)


@dataclass
class StepResult:
    name: str
    ok: bool
    skipped: bool
    seconds: float
    detail: str
    returncode: int | None = None
    log_path: Path | None = None
    memory_log_path: Path | None = None
    # #401: this tool is legitimately absent from the project's environment
    # (e.g. a unittest-only project designed to run its tests inside Docker)
    # rather than a genuine code/test failure or a broken venv. `ok` stays
    # True (an env gap must not fail the gate the same way a red test does)
    # — `env_gap` is what a caller checks to still surface it distinctly.
    env_gap: bool = False
    # #477: a step that found something worth a human's attention but that
    # must not fail the gate on its own (tidy — misplaced test/scratch files)
    # — `ok` stays True so it never trips `GateReport.ok`; `warn` is what a
    # renderer checks to still show it as WARN rather than a bare PASS.
    warn: bool = False
    failed_suites: list[str] = field(default_factory=list)
    bail_off: bool = False  # #1093: project turns pnpm bail off


@dataclass
class GateReport:
    steps: list[StepResult] = field(default_factory=list)
    v2_flags: bool = False
    targeted: list[str] | None = None
    report_path: Path | None = None
    # #501: set when the worktree root at report-write time no longer matches
    # the one resolved when the gate started (the checkout was removed/moved
    # mid-run — e.g. a concurrent `worktree remove`/merge cleanup) — a HEAD
    # stamped from a `wroot` that has since drifted is exactly how a report
    # can cite a commit that turns out unreachable by the time Lead reads it.
    worktree_drift_note: str = ""
    # #1094 `--only`: (steps run, steps available). A partial run must never
    # read as the full gate having passed.
    partial: tuple[int, int] | None = None
    # #1094: why this run is narrower than the full gate (targeted paths, an
    # auto tier, the verify ladder lowering it). Empty = full gate.
    reduced: str = ""

    @property
    def not_full(self) -> str:
        """The `PARTIAL…` / `REDUCED…` label every exit of a narrower run
        carries; empty for a full gate."""
        if self.partial:
            ran, total = self.partial
            return f"PARTIAL: ran {ran} of {total} steps (not a full gate)"
        return f"REDUCED: {self.reduced} (not a full gate)" if self.reduced else ""

    @property
    def ok(self) -> bool:
        return all(s.ok for s in self.steps if not s.skipped)

    @property
    def env_gap(self) -> bool:
        return any(s.env_gap for s in self.steps)

    @property
    def exit_code(self) -> int:
        for s in self.steps:
            if not s.skipped and not s.ok:
                return s.returncode if s.returncode else 1
        if self.env_gap:
            return ENV_GAP_EXIT_CODE
        return 0


def worktree_root(cwd: Path | None = None) -> Path:
    """This checkout's own root (git-dir, not git-common-dir) — a linked
    worktree has its own root even though it shares one `.venv` with the main
    tree. Same split the import-linter pre-commit hook already relies on."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            cwd=cwd,
            **gate_popen_kwargs(),
        )
        return Path(out.stdout.strip())
    except Exception:
        return (cwd or Path.cwd()).resolve()


def shared_venv_bin(cwd: Path | None = None) -> Path | None:
    """The shared `.venv`'s Scripts/(bin) dir, resolved from git-common-dir
    so every linked worktree (#81) finds the ONE venv all panes share —
    never a per-worktree `.venv` that doesn't exist. `None` when no shared
    venv exists at all (CI, fresh machine)."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            cwd=cwd,
            **gate_popen_kwargs(),
        )
        root = Path(out.stdout.strip()).parent
    except Exception:
        return None
    for sub in ("Scripts", "bin"):
        candidate = root / ".venv" / sub
        if candidate.is_dir():
            return candidate
    return None


# ── #471: a linked worktree's .env is gitignored, so it never checks out —
# a spec that needs a real DATABASE_URL fails there every time even when the
# diff never touched apps/api. `git worktree list` always lists the main
# working tree first (git's own documented ordering), so that's the one
# reliable way to find "the checkout that actually has the gitignored env
# files" without hardcoding a path.
_ENV_FILE_NAMES = (".env", ".env.local")
# Skip directories that could contain a stray/irrelevant .env two levels
# down (vendored deps, build output) — matched against any path segment
# between the main checkout root and the file itself.
_ENV_SCAN_SKIP_DIRS = frozenset(
    {
        "node_modules",
        ".git",
        "dist",
        "build",
        ".next",
        ".venv",
        "venv",
        "__pycache__",
        ".turbo",
        "coverage",
        ".cache",
        "out",
    }
)


def _find_main_checkout(cwd: Path) -> Path | None:
    """The repo's main (non-linked) working tree, or `None` when `git
    worktree list` fails (not a worktree setup, git missing, etc.)."""
    try:
        out = subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            cwd=cwd,
            **gate_popen_kwargs(),
        )
    except Exception:
        return None
    for line in out.stdout.splitlines():
        if line.startswith("worktree "):
            return Path(line[len("worktree ") :].strip())
    return None


def _find_env_files(root: Path) -> list[Path]:
    """`.env`/`.env.local` at *root* plus up to two levels down (workspace
    packages: `apps/api/.env`, `packages/x/.env`) — never deeper, and never
    inside a vendored/build directory (`_ENV_SCAN_SKIP_DIRS`)."""
    found: list[Path] = []
    for name in _ENV_FILE_NAMES:
        p = root / name
        if p.is_file():
            found.append(p)
    for depth in (1, 2):
        glob_prefix = "/".join(["*"] * depth)
        for name in _ENV_FILE_NAMES:
            for p in root.glob(f"{glob_prefix}/{name}"):
                parts = p.relative_to(root).parts[:-1]
                if any(part in _ENV_SCAN_SKIP_DIRS for part in parts):
                    continue
                found.append(p)
    return found


def _parse_dotenv(path: Path) -> dict[str, str]:
    """Minimal `KEY=value` parser — no interpolation, no multiline values;
    enough for the plain `.env` files this project and typical Node
    monorepos actually write. Never raises: a malformed line is skipped, not
    a reason to fail the whole gate."""
    result: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return result
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :]
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            result[key] = value
    return result


def _inject_worktree_env(wroot: Path, env: dict) -> StepResult | None:
    """#471: when *wroot* is a linked worktree (not the main checkout),
    load `.env`/`.env.local` from the main checkout into *env* in place —
    never overriding a key *env* already has (an explicit override, or
    something the worktree's own gitignore-exempt env already set, always
    wins). Returns `None` when this isn't a worktree at all (nothing to do,
    stay silent) — otherwise a `StepResult` reporting how many keys were
    injected, or that the env gap couldn't be closed (so a FAIL downstream
    reads as "not your diff" instead of a silent mystery). Never logs a
    value, only counts and file names.
    """
    main_root = _find_main_checkout(wroot)
    if main_root is None:
        return None
    try:
        same = main_root.resolve() == wroot.resolve()
    except OSError:
        same = str(main_root) == str(wroot)
    if same:
        return None
    env_files = _find_env_files(main_root)
    if not env_files:
        return StepResult(
            "env-inject",
            True,
            False,
            0.0,
            f"no .env/.env.local found in main checkout ({main_root}) to inject into this "
            "worktree — an env-dependent FAIL below is likely a worktree env gap (#471), not "
            f"this diff. Verify separately from the main checkout: cd {main_root} && "
            "<your normal test command>",
        )
    injected = 0
    for f in env_files:
        for key, value in _parse_dotenv(f).items():
            if key in env:
                continue
            env[key] = value
            injected += 1
    return StepResult(
        "env-inject",
        True,
        False,
        0.0,
        f"injected {injected} env key(s) from main checkout {main_root} "
        f"({len(env_files)} file(s)) — #471",
    )


def _resolve_tool(bin_dir: Path | None, name: str) -> str | None:
    if bin_dir is None:
        return None
    exts = (".exe",) if _WIN else ("",)
    for ext in exts:
        candidate = bin_dir / f"{name}{ext}"
        if candidate.exists():
            return str(candidate)
    return None


def _venv_check(bin_dir: Path | None) -> StepResult:
    """Only refuses when the venv can't run ANYTHING at all (no `python`
    itself) — that's a broken/incomplete install, still a hard FAIL. A venv
    that has `python` but is missing `pytest`/`ruff`/`lint-imports` is not
    broken — plenty of real projects (e.g. unittest-only, tests run inside
    Docker) never install some or all of these on purpose (#401). `run_gate`
    checks per-tool availability itself and reports each gap as ENV_GAP
    rather than failing the whole gate on a venv-check refusal.
    """
    t0 = time.monotonic()
    if bin_dir is None:
        return StepResult(
            "venv-check",
            True,
            False,
            time.monotonic() - t0,
            "no shared .venv found — trusting the running interpreter (CI/fresh install)",
        )
    if _resolve_tool(bin_dir, "python") is None:
        return StepResult(
            "venv-check",
            False,
            False,
            time.monotonic() - t0,
            f"refuse: {bin_dir} missing python — broken/incomplete venv. "
            "Do NOT fall back to system python + PYTHONPATH=src (known footgun, #202).",
        )
    missing = [n for n in ("pytest", "ruff", "lint-imports") if _resolve_tool(bin_dir, n) is None]
    detail = f"using {bin_dir}"
    if missing:
        detail += (
            f" — env gap: {', '.join(missing)} not installed in this venv (#401, not a "
            "broken install; each missing tool is reported as ENV_GAP below, not FAIL)"
        )
    return StepResult("venv-check", True, False, time.monotonic() - t0, detail)


def _env_gap_step(tool: str, *, extra: str = "") -> StepResult:
    """#401: a project's venv legitimately lacking this tool is a different
    situation from a broken venv or a red test/lint run — surface it as
    ENV_GAP (ok=True so it doesn't fail the gate the way a real failure
    would, env_gap=True so a caller can still tell the difference from a
    clean pass) with the install command that closes the gap."""
    hint = _PIP_INSTALL_HINT.get(tool, f"pip install {tool}")
    return StepResult(
        tool,
        True,
        False,
        0.0,
        f"ENV_GAP: {tool} not found in this project's environment ({hint}){extra} "
        "— not a code/test failure, see #401",
        env_gap=True,
    )


def _unittest_discover_cmd(py: str, wroot: Path) -> list[str] | None:
    """`python -m unittest discover` fallback for a venv with no pytest
    (#401). Only offered when there's something under `tests/` to discover —
    otherwise the caller reports ENV_GAP instead of a misleading "0 tests
    ran" pass. Always discovers the whole `tests/` tree, even in targeted
    mode: unittest's own discovery has no path-list narrowing to map targeted
    paths onto (same reason the Node gate's `--targeted` note exists — the
    caller adds that note to the step detail when `targeted` was requested)."""
    tests_dir = wroot / "tests"
    if not tests_dir.is_dir() or not any(tests_dir.rglob("test_*.py")):
        return None
    return [py, "-m", "unittest", "discover", "-s", str(tests_dir), "-p", "test_*.py"]


def _xdist_worker_count() -> str:
    """Worker count for the full tier's `-n` flag — a number, never `auto`.

    #349 risk: `-n auto` on this 16-core dev box spins one worker per core;
    a serial full-suite pytest process alone measures ~2.9GB RSS, and
    committed memory is what actually faults a process on Windows when it
    runs out (not physical RAM — see #349's docstring above), not something
    16 idle-looking cores would tell you about. `8` workers was the original
    pick from that commit-charge headroom math alone, without accounting for
    everything else sharing the same machine (the cockpit itself, other
    panes) — #487: a user report of the whole machine pegged to 100%
    CPU/RAM while a full gate ran dropped this to `4`, paired with running
    every gate child at reduced OS priority (see `gate_popen_kwargs`) rather
    than raw worker count alone; still not a benchmarked number. `TAKKUB_QA_XDIST_N`
    overrides this for boxes with different core/RAM ratios (CI runners,
    other dev machines) without editing this file.
    """
    try:
        n = int(os.environ.get("TAKKUB_QA_XDIST_N", "4"))
        if n < 1:
            raise ValueError
    except (TypeError, ValueError):
        n = 4
    return str(n)


def _pytest_cmd(
    bin_dir: Path | None,
    py: str,
    targeted: list[str] | None,
    exec_prefix: list[str] | None = None,
) -> list[str]:
    """The full tier (`targeted` is None) runs under pytest-xdist — 16 idle
    cores running 8564 tests serially at ~646s was pure waste. A fixed
    worker count (see `_xdist_worker_count`) picks fewer workers than cores
    on purpose — memory scales with workers, not with idle cores.

    `--dist loadscope` (NOT `loadgroup` — that only groups items an explicit
    `@pytest.mark.xdist_group` names, everything else is freely distributed
    with no grouping at all): loadscope groups every test by its module (bare
    functions) or class (methods) and always runs one group inside a single
    worker, in original collection order. This suite was never audited for
    cross-worker safety before this change, so the safer default that needs
    no per-file opt-in wins — confirmed necessary, not just theoretical: a
    bare `patch(...).start()` leak in test_spawn_gate.py (fixed alongside
    this) used to survive for the rest of *whichever* process happened to run
    it, silently relied on by a later test class expecting the same leaked
    state — invisible in serial (fixed collection order always ran them in
    the same process in the right sequence) and even under plain `load`/
    un-grouped `loadgroup` (that class could land on a different worker
    process entirely, which never sees the leak). `loadscope` keeps each
    class in one worker the way serial always implicitly did; it would NOT
    have caught this bug on its own before the source leak was fixed, since
    even one worker still hits the real problem if two *different* scopes
    (classes) depend on each other's leaked state — audit any future
    xdist failure the same way: reproduce with `-n 1` (passes) vs a plain
    single-test run in isolation (fails) to tell "genuine parallel hazard"
    apart from "was already a hidden test-order dependency parallelism
    merely exposed".

    The targeted tier stays serial on purpose: it runs a handful of paths
    mid-flight (team policy — full suite once at the batch gate, see this
    module's docstring), where spinning up N worker processes costs more
    than the run itself saves.

    `--timeout=300` (pytest-timeout) dumps stack traces from all threads when a
    test hangs for >5 minutes (targeted runs). `--timeout=600` for full suite
    allows slower tests to complete while catching ubuntu CI hangs. Both were
    300s/120s before this was widened — the real full-suite worst case (8
    workers + CPU contention from a concurrently-running cockpit) pushed the
    single slowest test past 300s on a run with no actual hang, killing its
    xdist worker (`node down: Not properly terminated`) and failing the gate
    on nothing but a too-tight budget. 600s still catches a genuine hang fast
    next to CI's own `timeout-minutes: 20` per job (.github/workflows/ci.yml)
    — a real full-suite run recently took ~934s (~15.6min) total, so a single
    test eating up to 600s before this fires would already be starving that
    budget on its own, hang or not.

    `--timeout-method=thread` is already this platform's default (no
    SIGALRM on Windows), made explicit here because it matters on the
    signal-default platforms too: pytest-xdist workers talk to the
    controller only over an execnet channel built from `Popen(stdout=PIPE)`
    — stderr is left inherited, not piped, so anything written straight to
    the real stderr fd survives a worker that dies mid-test, while anything
    that goes through pytest's own TerminalWriter (i.e. stdout) does not.
    `--timeout-method=thread`'s handler calls `os._exit()` right after
    writing its dump — that write races the process exit and is lost before
    it can be forwarded, which is exactly why a timed-out worker crash in
    this gate showed only "node down: Not properly terminated" with no
    stack dump at all. `faulthandler_timeout` in pyproject.toml's pytest
    config (fires a bit before `--timeout` does) is the actual fix for that:
    it writes straight to a dup'd stderr fd via the stdlib `faulthandler`
    module, bypassing pytest's TerminalWriter and therefore surviving both
    the os._exit() race and xdist's stdout-only channel.

    `--max-worker-restart=0` prevents xdist from silently restarting a dead
    worker — a worker crash should fail immediately (no hidden stderr) rather
    than restart invisibly and potentially corrupt state or mask a bug.

    ``exec_prefix`` (#401): when set, every local venv resolution is skipped
    — the command runs as ``[*exec_prefix, "pytest", ...]`` (e.g.
    ``["docker", "compose", "exec", "-T", "gateway"]``), trusting that target
    to own its own pytest on its own PATH.
    """
    if exec_prefix is not None:
        base = [*exec_prefix, "pytest"]
    else:
        exe = _resolve_tool(bin_dir, "pytest")
        base = [exe] if exe else [py, "-m", "pytest"]
    if targeted:
        return [
            *base,
            "--timeout=300",
            "--timeout-method=thread",
            "--max-worker-restart=0",
            *targeted,
        ]
    return [
        *base,
        "-n",
        _xdist_worker_count(),
        "--dist",
        "loadscope",
        "--timeout=600",
        "--timeout-method=thread",
        "--max-worker-restart=0",
    ]


def _ruff_cmd(bin_dir: Path | None, py: str, exec_prefix: list[str] | None = None) -> list[str]:
    if exec_prefix is not None:
        base = [*exec_prefix, "ruff", "check"]
    else:
        exe = _resolve_tool(bin_dir, "ruff")
        base = [exe, "check"] if exe else [py, "-m", "ruff", "check"]
    return [*base, "src/", "tests/"]


def _lint_imports_cmd(bin_dir: Path | None, exec_prefix: list[str] | None = None) -> list[str]:
    if exec_prefix is not None:
        return [*exec_prefix, "lint-imports"]
    exe = _resolve_tool(bin_dir, "lint-imports")
    return [exe] if exe else ["lint-imports"]


def _log_stem(step_name: str) -> str:
    """Step name → safe log-file stem (#378).

    Node monorepo steps are named after their workspace (`typecheck:apps/admin`)
    and were used verbatim as the log filename: `:` is illegal on NTFS (drive
    letter / ADS separator → `[Errno 22] Invalid argument`, killing the gate
    before any step ran) and `/` became an unintended sub-directory. Every
    character outside `[A-Za-z0-9._-]` collapses to `-` on all platforms so
    the exports layout is identical on Windows and macOS.
    """
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", step_name).strip("-.")
    return stem or "step"


# ── #472: machine-level lock/queue for the full tier ────────────────────────
#
# Four panes running the full gate at once starved the CPU hard enough that a
# genuinely-passing test (a 5s timeout in client-boundary.test.ts) failed on
# nothing but contention — and each pane's own retry made the pile-up worse.
# The full tier now takes a machine-wide lock (default 1 slot — override with
# `TAKKUB_QA_GATE_SLOTS`) so only N full gates ever run at once on this box;
# everyone else queues with a periodic status line instead of free-for-all.
# The targeted tier stays parallel by design (team policy: it's meant to run
# mid-flight, often from several panes at once) but still gets a
# contention-aware retry (see `_run_step_contended`) for the specific failure
# mode this issue names: a real full gate running elsewhere caused a bogus
# timeout in a *targeted* run.
#
# No `fcntl` on Windows, so the primitive is `Path.mkdir()` — atomic on both
# platforms (raises `FileExistsError` if another process already created it,
# never a torn/partial state) — rather than a third-party lock package this
# project doesn't already depend on.

_LOCK_HEARTBEAT_INTERVAL_S = 30.0
# 3x the heartbeat cadence: long enough that a live, merely-slow gate never
# gets reclaimed out from under itself, short enough that a genuinely dead
# process's lock doesn't sit stale for the rest of the day.
_LOCK_STALE_AFTER_S = _LOCK_HEARTBEAT_INTERVAL_S * 3
_QUEUE_ANNOUNCE_INTERVAL_S = 30.0
_TIMEOUT_HINT_RE = re.compile(r"\btimeout\b|\btimed out\b|\btime[- ]?out\b", re.IGNORECASE)


def _qa_gate_lock_dir() -> Path:
    """`DATA_HOME/runtime/locks/qa-gate-full` — runtime state, never inside
    a repo (this lock is machine-wide, not per-project: two different
    projects' full gates still contend for the same CPU)."""
    return _runtime_dir() / "locks" / "qa-gate-full"


def _full_gate_slots() -> int:
    try:
        n = int(os.environ.get("TAKKUB_QA_GATE_SLOTS", "1"))
        if n < 1:
            raise ValueError
    except (TypeError, ValueError):
        n = 1
    return n


def _pid_alive(pid: int) -> bool:
    try:
        import psutil

        return psutil.pid_exists(pid)
    except Exception:
        # Can't tell — assume alive so a healthy lock is never reclaimed on
        # a psutil hiccup; staleness still falls back to heartbeat age below.
        return True


def _lock_slot_is_stale(slot_dir: Path) -> bool:
    """A slot is stale (safe to reclaim) when its holder process is
    confirmed dead, OR its heartbeat has gone silent for
    `_LOCK_STALE_AFTER_S` (a hung/killed-without-cleanup process)."""
    try:
        pid = int((slot_dir / "pid").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pid = None
    if pid is not None and not _pid_alive(pid):
        return True
    try:
        heartbeat = float((slot_dir / "heartbeat").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        try:
            heartbeat = slot_dir.stat().st_mtime
        except OSError:
            return True
    return (time.time() - heartbeat) > _LOCK_STALE_AFTER_S


@dataclass
class _LockHandle:
    path: Path
    slot: int
    waited_s: float = 0.0
    _stop: threading.Event = field(default_factory=threading.Event, repr=False, compare=False)
    _thread: threading.Thread | None = field(default=None, repr=False, compare=False)

    def _write_heartbeat(self) -> None:
        try:
            (self.path / "heartbeat").write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass

    def start_heartbeat(self) -> None:
        def loop() -> None:
            while not self._stop.wait(_LOCK_HEARTBEAT_INTERVAL_S):
                self._write_heartbeat()

        self._thread = threading.Thread(target=loop, name="qa-gate-lock-heartbeat", daemon=True)
        self._thread.start()

    def release(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        # Windows: a waiter reading `pid`/`heartbeat` in _lock_slot_is_stale
        # holds the file open, so a single rmtree half-fails and — with
        # ignore_errors — left a live-looking slot dir behind; the waiter then
        # sat out the full stale window (CI windows 2026-10-07, 5/300 locally).
        for _ in range(40):
            try:
                shutil.rmtree(self.path)
                return
            except FileNotFoundError:
                return
            except OSError:
                time.sleep(0.05)
        shutil.rmtree(self.path, ignore_errors=True)


def _try_acquire_slot(base: Path, slot: int) -> _LockHandle | None:
    slot_dir = base / f"slot-{slot}"
    try:
        slot_dir.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        if not _lock_slot_is_stale(slot_dir):
            return None
        # Reclaim: the holder is confirmed dead or silent past the stale
        # window. Remove and retry once — if another process wins the race
        # to recreate it first, this attempt simply loses the slot this
        # round (caller's polling loop tries again).
        shutil.rmtree(slot_dir, ignore_errors=True)
        try:
            slot_dir.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            return None
    (slot_dir / "pid").write_text(str(os.getpid()), encoding="utf-8")
    handle = _LockHandle(slot_dir, slot)
    handle._write_heartbeat()
    handle.start_heartbeat()
    return handle


def _active_full_gate_count(base: Path, exclude: _LockHandle | None = None) -> int:
    """How many full-gate slots are currently held by a live process, not
    counting *exclude* (this process's own slot, if it holds one) — the
    signal a targeted run checks to explain a timeout as contention."""
    count = 0
    for slot in range(_full_gate_slots()):
        slot_dir = base / f"slot-{slot}"
        if exclude is not None and slot_dir == exclude.path:
            continue
        if slot_dir.is_dir() and not _lock_slot_is_stale(slot_dir):
            count += 1
    return count


def _register_waiter(base: Path) -> Path:
    waiters_dir = base / "waiters"
    waiters_dir.mkdir(parents=True, exist_ok=True)
    ticket = waiters_dir / f"{time.time_ns()}-{os.getpid()}"
    ticket.write_text(str(os.getpid()), encoding="utf-8")
    return ticket


def _queue_position(base: Path, ticket: Path) -> int:
    """1-based position of *ticket* among still-live waiters, oldest first —
    dead waiters (pid gone, e.g. a Ctrl-C'd pane) are pruned as they're seen
    rather than counted forever."""
    waiters_dir = base / "waiters"
    try:
        entries = sorted(waiters_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return 1
    live: list[Path] = []
    for entry in entries:
        try:
            pid = int(entry.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        if not _pid_alive(pid):
            entry.unlink(missing_ok=True)
            continue
        live.append(entry)
    try:
        return live.index(ticket) + 1
    except ValueError:
        return 1


def acquire_full_gate_lock(
    base: Path,
    *,
    label: str = "",
    poll_interval: float = 2.0,
    print_fn=print,
) -> _LockHandle:
    """Block until a full-gate slot is free, printing queue status roughly
    every `_QUEUE_ANNOUNCE_INTERVAL_S` while waiting. Never times out — a
    caller that wants a bound should wrap this in its own watchdog; queuing
    forever is the correct behavior for "run the full gate exactly once,
    whenever the machine has room" (#472)."""
    base.mkdir(parents=True, exist_ok=True)
    slots = _full_gate_slots()

    def _try_any() -> _LockHandle | None:
        for slot in range(slots):
            handle = _try_acquire_slot(base, slot)
            if handle is not None:
                return handle
        return None

    start = time.monotonic()
    handle = _try_any()
    if handle is not None:
        return handle

    ticket = _register_waiter(base)
    try:
        last_announce = 0.0
        while handle is None:
            time.sleep(poll_interval)
            handle = _try_any()
            elapsed = time.monotonic() - start
            if handle is None and elapsed - last_announce >= _QUEUE_ANNOUNCE_INTERVAL_S:
                position = _queue_position(base, ticket)
                who = f" of {label}" if label else ""
                print_fn(
                    f"qa-gate: waiting for the full gate{who} to get a free slot "
                    f"(queue position {position}, {int(elapsed)}s so far) — #472"
                )
                last_announce = elapsed
    finally:
        ticket.unlink(missing_ok=True)
    handle.waited_s = time.monotonic() - start
    return handle


def _lock_step(handle: _LockHandle) -> StepResult:
    detail = f"acquired full-gate slot {handle.slot}"
    if handle.waited_s > 1:
        detail += f" after waiting {handle.waited_s:.0f}s in queue (#472)"
    return StepResult("full-gate-lock", True, False, handle.waited_s, detail)


def _wait_for_full_gate_clear(
    base: Path, exclude: _LockHandle | None = None, *, timeout: float = 180.0, poll: float = 3.0
) -> None:
    start = time.monotonic()
    while _active_full_gate_count(base, exclude=exclude) > 0:
        if time.monotonic() - start > timeout:
            return
        time.sleep(poll)


def _looks_like_timeout_failure(detail: str) -> bool:
    return bool(_TIMEOUT_HINT_RE.search(detail))


# ── #607: vitest/jest worker-pool timeout on Windows — false-negative FAIL ──
#
# A `turbo run test`/bare vitest running every workspace in parallel died on
# Windows with `[vitest-pool] Timeout waiting for worker to respond` (or
# jest's `Exceeded timeout of Nms waiting`) while the same 7,386 tests all
# passed cleanly one workspace at a time — a worker's heartbeat starving
# under CPU contention, not a real assertion failure. The signature that
# tells the two apart: the timeout error AND a genuine "N passed" summary
# both present in the same output (a real regression never prints a full
# passed-tests summary alongside its own failure).

_WORKER_TIMEOUT_RE = re.compile(
    r"\[vitest-pool\]|timeout waiting for worker to respond|exceeded timeout of \d+\s*ms waiting",
    re.IGNORECASE,
)
_TEST_SUMMARY_RE = re.compile(
    r"tests?\s*:?\s*\d+\s+passed|test suites?:.*passed|\b\d+\s+passed\b", re.IGNORECASE
)
# H3 (2026-09-15 review, #607): a multi-workspace run can print a genuine
# passed-tests summary for ONE package alongside a real assertion failure in
# ANOTHER — the worker-timeout+passed-summary signature above alone can't
# tell that apart from pure machine-load flake. Any of these means a real
# test actually failed, so the run must stay FAIL and skip the retry
# entirely, no matter what else is in the log.
_FAILED_COUNT_RE = re.compile(r"\b(\d+)\s+failed\b", re.IGNORECASE)
_ASSERTION_SIGNAL_RE = re.compile(
    r"^\s*FAIL[ \t]|✗|×|AssertionError|expect\(", re.IGNORECASE | re.MULTILINE
)


def _has_real_test_failure(text: str) -> bool:
    """True when *text* carries a genuine failure signal — a nonzero "N
    failed" count, a `FAIL ` file line, a vitest/jest failure glyph, or an
    assertion error/`expect(...)` — as opposed to only the worker-timeout +
    passed-summary signature #607 was written for."""
    if any(m.group(1) != "0" for m in _FAILED_COUNT_RE.finditer(text)):
        return True
    return bool(_ASSERTION_SIGNAL_RE.search(text))


def _node_worker_timeout_flake(step: StepResult) -> bool:
    """True for the #607 signature. Reads the full log when the gate wrote
    one (every full-tier run does); a targeted/auto-tier run with no log
    file falls back to the step's own tail — a false negative there just
    means the gate reports a plain FAIL instead of a masked retry, never a
    masked FAIL turning into a false PASS.

    H3: a real assertion failure mixed into the same output (a different
    workspace's genuine red test alongside an unrelated worker timeout)
    must never be classified infra-only — that would retry serial, the
    retry's own (unrelated) package would pass, and the original failure's
    evidence gets discarded. Any real-failure signal anywhere in the text
    disqualifies the flake classification outright."""
    text = step.detail
    if step.log_path is not None:
        try:
            text = step.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    if not (_WORKER_TIMEOUT_RE.search(text) and _TEST_SUMMARY_RE.search(text)):
        return False
    return not _has_real_test_failure(text)


def _serial_retry_cmd(cmd: list[str], runner: str | None, cwd: Path, pkg: dict) -> list[str] | None:
    """The narrowest safe serial re-run of *cmd* for the #607 retry — `None`
    when this command can't be told apart from an unrecognized custom
    runner (caller then skips the retry rather than guessing a flag).

    `runner` comes from `_detect_node_test_runner` (jest/vitest/None) — NOT
    sniffed from *cmd* itself: a real command is `npm run test ...`, which
    never contains the literal word "vitest"/"jest" even though the
    package.json script it runs does (caught by the #607 manual real-repo
    verification: the old text-sniffed version silently never retried
    anything real, only its own mocked-cmd unit tests).

    H4: Vitest 4 dropped `--poolOptions.forks.maxForks` — CLI parsing itself
    rejects it (`CACError: Unknown option --poolOptions`) before a single
    test runs. Version-gate the same way verify._direct_runner_concurrency_args
    does; version unknown → no retry (`None`) rather than a guessed flag that
    can turn a real worker-timeout flake into a hard CLI-parse failure."""
    if "--continue" in cmd:
        return [*cmd, "--concurrency=1"]
    if runner == "vitest":
        from .verify import vitest_major_version

        major = vitest_major_version(cwd, pkg)
        if major is None:
            return None
        extra = (
            ["--maxWorkers=1"] if major >= 4 else ["--pool=forks", "--poolOptions.forks.maxForks=1"]
        )
    elif runner == "jest":
        extra = ["--runInBand"]
    else:
        return None
    from .verify import with_script_args

    return with_script_args(cmd, extra)


# ── #608: stale test DB from a killed node test run ─────────────────────────
#
# `--continue` (verify._turbo_force_args) already stops turbo's own
# fail-fast from killing a sibling workspace's integration test mid-`finally
# { cleanup }` — this is the defensive layer for the other way a test run
# can get cut short: the whole `takkub qa-gate` process itself dies (Ctrl-C,
# a killed pane, an OOM) before the node test-like step finishes. A marker
# written right before that step starts and removed right after it
# completes (pass or fail — either way the process reached its own cleanup)
# is still present at the START of the next run only when the process
# itself never got that far last time.

_DB_RESET_SCRIPT_NAMES: tuple[str, ...] = ("db:test:reset", "test:db:reset", "test:db")
_COMPOSE_DB_SERVICE_RE = re.compile(
    r"(?im)^\s{2,4}[\w.-]*(db|database|postgres|mysql|mongo)[\w.-]*:\s*$"
)


def _node_test_marker_path(root: Path) -> Path:
    safe = _log_stem(str(root.resolve()))
    return _runtime_dir() / "qa-reports" / "node-test-markers" / f"{safe}.marker"


def _has_test_db_signal(root: Path, scripts: dict) -> bool:
    """Opt-in by project shape only (mirrors db_preflight.py's own rule):
    a reset-ish script, or a docker-compose file with what looks like a
    db/postgres/mysql/mongo service — never trip this for a project with no
    test DB at all."""
    if any(s in scripts for s in _DB_RESET_SCRIPT_NAMES):
        return True
    for pattern in ("docker-compose*.yml", "docker-compose*.yaml"):
        for compose_path in root.glob(pattern):
            try:
                text = compose_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if _COMPOSE_DB_SERVICE_RE.search(text):
                return True
    return False


def _maybe_warn_or_reset_stale_test_db(
    root: Path, scripts: dict, pm: str, env: dict, report: GateReport
) -> None:
    marker = _node_test_marker_path(root)
    if not marker.exists() or not _has_test_db_signal(root, scripts):
        return
    reset_script = next((s for s in _DB_RESET_SCRIPT_NAMES if s in scripts), None)
    if reset_script is None:
        report.steps.append(
            StepResult(
                "test-db-reset",
                True,
                True,
                0.0,
                "warn: the previous node test run looks like it was cut short (#608) — "
                "the test DB may have stale rows from an interrupted integration test, and "
                f"this project has no {'/'.join(_DB_RESET_SCRIPT_NAMES)} script to auto-fix "
                "it. Reset it by hand before trusting this run's results.",
                warn=True,
            )
        )
        return
    from .verify import pm_run

    step = _run_step("test-db-reset", pm_run(pm, reset_script), env, root, None)
    step.detail = (
        f"[#608: previous node test run was cut short — reset stale test DB via "
        f"`{reset_script}`] {step.detail}"
    )
    report.steps.append(step)


def _run_step_contended(
    name: str,
    cmd: list[str],
    env: dict,
    cwd: Path,
    log_dir: Path | None,
    *,
    lock_base: Path,
    exclude: _LockHandle | None = None,
    print_fn=print,
) -> StepResult:
    """Like `_run_step`, but a FAIL that looks like a bare timeout while
    another full gate is genuinely running elsewhere on this machine is
    retried once, after waiting for that gate to clear (#472) — the targeted
    tier stays parallel by design, so this is its safety net against the
    exact flake the issue reports (a real 5s-timeout test failing only under
    contention, never alone)."""
    step = _run_step(name, cmd, env, cwd, log_dir)
    if step.ok or step.skipped:
        return step
    active = _active_full_gate_count(lock_base, exclude=exclude)
    if active <= 0 or not _looks_like_timeout_failure(step.detail):
        return step
    print_fn(
        f"qa-gate: {name} failed on what looks like a timeout while {active} other full "
        "gate(s) were running on this machine — likely CPU contention (#472), not a real "
        f"regression. Waiting for the queue to clear, then retrying {name} once."
    )
    _wait_for_full_gate_clear(lock_base, exclude=exclude)
    retry = _run_step(name, cmd, env, cwd, log_dir)
    retry.detail = f"[retry after contention, #472] {retry.detail}"
    return retry


def _run_step(name: str, cmd: list[str], env: dict, cwd: Path, log_dir: Path | None) -> StepResult:
    t0 = time.monotonic()
    # #349: sample memory in the background for the whole life of this step
    # (30s cadence — cheap next to a 600s+ full pytest run) instead of only
    # ever finding out after the fact that nothing was recorded. The sampler
    # reads THIS process's child tree (see _sample_memory_line), so it needs
    # no reference to the subprocess object below — works the same whether
    # this step ends up completing normally, refusing, or dying silently.
    memory_samples: list[str] = [_sample_memory_line()]
    stop_sampling = threading.Event()

    def _sample_loop() -> None:
        while not stop_sampling.wait(_MEMORY_SAMPLE_INTERVAL_S):
            memory_samples.append(_sample_memory_line())

    sampler = threading.Thread(target=_sample_loop, name=f"qa-gate-mem-{name}", daemon=True)
    sampler.start()
    from .verify import strict_exit

    cmd, env = strict_exit(cmd, env)  # #1093: pnpm bail=false exits 0 on failure
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            cwd=cwd,
            **gate_popen_kwargs(),
        )
    except OSError as e:
        # e.g. FileNotFoundError from a resolved-but-deleted-mid-run exe —
        # never let this masquerade as a generic Python traceback.
        stop_sampling.set()
        sampler.join(timeout=2)
        return StepResult(
            name, False, False, time.monotonic() - t0, f"refuse: {type(e).__name__}: {e}"
        )
    stop_sampling.set()
    sampler.join(timeout=2)
    memory_samples.append(_sample_memory_line())
    elapsed = time.monotonic() - t0
    output = (proc.stdout or "") + (proc.stderr or "")
    log_path = None
    memory_log_path = None
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        safe = _log_stem(name)
        log_path = log_dir / f"{safe}.log"
        log_path.write_text(output, encoding="utf-8")
        memory_log_path = log_dir / f"{safe}-memory.log"
        memory_log_path.write_text("\n".join(memory_samples) + "\n", encoding="utf-8")
    tail_lines = [ln for ln in output.strip().splitlines() if ln.strip()][-6:]
    detail = " / ".join(tail_lines) if tail_lines else "(no output)"
    plain_output = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
    failed_suites = list(
        dict.fromkeys(
            match.group(1).strip()
            for match in re.finditer(
                r"^\s*(?:FAIL|❯)\s+(.+?\.(?:[cm]?[jt]sx?))(?:\s|$)", plain_output, re.M
            )
        )
    )
    # #349: an exit code pytest never documents, with no summary line, is an
    # abort — not a test failure. Say so plainly instead of leaving the
    # reader to guess from a bare non-zero returncode.
    native_abort = _is_silent_pytest_abort(name, proc.returncode, output)
    if native_abort:
        detail = (
            f"NATIVE ABORT, not a test failure — see #349 (exit {proc.returncode}, "
            f"pytest never printed its own summary line): {detail}"
        )
    from .verify import bail_disabled, failure_signature

    bail_off = bail_disabled(Path(cwd))
    signature = failure_signature(output) if bail_off and proc.returncode == 0 else None
    if signature:
        detail = f"FAIL despite exit 0 (bail:false): {signature} / {detail}"
    if proc.returncode != 0 or signature:
        # A failed step must be diagnosable from THIS process's stdout alone —
        # on CI the on-runner log file is unreachable after the job dies
        # (proven on run 32335988102: three OSes said only "FAILED tests/..."
        # with the traceback stranded in the runner's runtime/exports/). Print
        # the pytest FAILURES section when present (assertions live there),
        # else the last chunk of output, capped so a pathological log can't
        # flood the console.
        lines = output.splitlines()
        start = next((i for i, ln in enumerate(lines) if "= FAILURES =" in ln), None)
        excerpt = lines[start:] if start is not None else lines
        header = f"\n----- {name} failure output (excerpt) -----"
        if native_abort:
            header += (
                "\n*** NATIVE ABORT — no pytest summary printed, see #349."
                " This is not a code/test regression to chase. ***"
            )
        print(header)
        for ln in excerpt[-200:]:
            print(ln)
        print(f"----- end {name} failure output -----\n")
    # proc.returncode is read straight off the completed subprocess — never
    # inferred from a shell pipe's own $? (the #234-adjacent footgun this
    # gate exists to structurally rule out).
    return StepResult(
        name,
        proc.returncode == 0 and not signature,
        False,
        elapsed,
        detail,
        proc.returncode,
        log_path,
        memory_log_path,
        failed_suites=failed_suites,
        bail_off=bail_off,
    )


def _skip(name: str, reason: str) -> StepResult:
    return StepResult(name, True, True, 0.0, f"skipped ({reason})")


def _head_sha(cwd: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
            cwd=cwd,
            **gate_popen_kwargs(),
        )
        return out.stdout.strip()
    except Exception:
        return "unknown"


# Markers that decide which gate a tree can actually run (#329). Python wins
# when both are present: a Python project that also carries a package.json for
# tooling is still a Python project, while a Node repo with a stray
# pyproject.toml is far rarer.
_PYTHON_MARKERS = ("pyproject.toml", "setup.py", "setup.cfg", "pytest.ini", "tox.ini")
_NODE_MARKERS = ("package.json", "pnpm-workspace.yaml")


def detect_project_kind(root: Path) -> str:
    """``"python"`` | ``"node"`` | ``"unknown"`` for the tree at *root*.

    A bare `tests/` directory counts as Python too: the marker list exists to
    avoid misrouting a real Python project, and refusing one that merely
    packages itself unusually would be a worse failure than the one this
    replaces.
    """
    if any((root / m).exists() for m in _PYTHON_MARKERS):
        return "python"
    # #1119: a Node repo that keeps its tests in `tests/` was taken for
    # Python by the bare-directory rule and the gate died on "No module
    # named pytest". The directory only decides when nothing else does.
    if any((root / m).exists() for m in _NODE_MARKERS):
        return "node"
    if (root / "tests").is_dir():
        return "python"
    return "unknown"


# ── #436: pick the gate tier from what actually changed ─────────────────────
#
# "gate before `done`" used to mean the whole suite for every diff — a
# 2-line CSS change paid for install + prisma + tsc + 1165 vitest + eslint,
# three rounds in a row. The tier is now read off `git diff --name-only`
# and printed with its reason, so a specialist (any provider) runs
# `takkub qa-gate --auto` and gets exactly the amount of gate the diff earns.
_STYLE_ONLY_SUFFIXES = (
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".styl",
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
)
# i18n dictionaries / locale JSON are wording, not logic.
_STYLE_ONLY_DIR_HINTS = (
    "/locales/",
    "/i18n/",
    "/messages/",
    "/lang/",
    "/translations/",
    "/public/",
    "/assets/",
    "/static/",
    "/docs/",
)
# Anything here and the whole project has to be re-proven (schema, auth,
# shared code, tooling, the lockfile) — a narrow run can't see the blast radius.
_FULL_TIER_HINTS = (
    "/api/",
    "/auth",
    "/schema",
    "/prisma/",
    "/migrations/",
    "/migration/",
    "/packages/",
    "/shared/",
    "/lib/",
    "/server/",
    "/db/",
    "/middleware",
    "package.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "package-lock.json",
    "bun.lock",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements",
    "uv.lock",
    "poetry.lock",
    "tsconfig",
    ".github/",
    "docker",
    ".env",
    "next.config",
    "vite.config",
    "vitest.config",
    "jest.config",
    "eslint",
    "tailwind.config",
    "postcss.config",
    "conftest.py",
)
_TEST_FILE_RE = re.compile(
    r"(^|/)(tests?/|__tests__/)|\.(test|spec)\.[cm]?[jt]sx?$|(^|/)test_[^/]*\.py$"
)


@dataclass
class DiffTier:
    tier: str  # "none" | "style" | "targeted" | "full"
    files: list[str]
    reason: str
    targeted: list[str] = field(default_factory=list)  # Python test paths for "targeted"


def _default_branch_ref(root: Path) -> str | None:
    """Best-effort `origin/<default-branch>` ref, or None with no remote /
    nothing resolvable — callers must tolerate that and fall back."""

    def git(*args: str) -> subprocess.CompletedProcess | None:
        try:
            return subprocess.run(
                ["git", *args],
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                **gate_popen_kwargs(),
            )
        except (OSError, subprocess.TimeoutExpired):
            return None

    proc = git("symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    if proc is not None and proc.returncode == 0 and proc.stdout.strip():
        return "origin/" + proc.stdout.strip().rsplit("/", 1)[-1]
    for branch in ("main", "master"):
        proc = git("rev-parse", "--verify", "-q", f"origin/{branch}")
        if proc is not None and proc.returncode == 0:
            return f"origin/{branch}"
    return None


def _changed_files(root: Path) -> tuple[list[str], str]:
    """Working-tree + index + untracked, paired with a label for the source
    used — `classify_diff` needs it to tell "genuinely nothing changed" apart
    from "a real diff, just not in the working tree" (#482).

    When the working tree is fully clean, widens the lookup instead of
    assuming there's nothing to gate:
      1. `origin/<default-branch>..HEAD` — every commit not yet pushed, the
         right window once a specialist has committed (or several branches
         merged in for a batch gate) — a single `HEAD~1..HEAD` would miss all
         but the last of those.
      2. `HEAD~1..HEAD` — no remote/default branch resolvable (e.g. a
         local-only repo); the last commit is still better than nothing.
      3. neither found anything — genuinely nothing to gate.
    """

    def git(*args: str) -> list[str]:
        try:
            proc = subprocess.run(
                ["git", *args],
                cwd=str(root),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                **gate_popen_kwargs(),
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        if proc.returncode != 0:
            return []
        return [ln.strip().replace("\\", "/") for ln in proc.stdout.splitlines() if ln.strip()]

    files = set(git("diff", "--name-only", "HEAD"))
    files.update(git("diff", "--name-only", "--cached"))
    files.update(git("ls-files", "--others", "--exclude-standard"))
    if files:
        return sorted(files), "working tree"

    default_ref = _default_branch_ref(root)
    if default_ref:
        unpushed = git("diff", "--name-only", f"{default_ref}..HEAD")
        if unpushed:
            return sorted(set(unpushed)), f"{default_ref}..HEAD (unpushed commits)"

    last_commit = git("diff", "--name-only", "HEAD~1", "HEAD")
    if last_commit:
        no_ref = f" (no {default_ref or 'origin/<default-branch>'} to diff against)"
        return sorted(set(last_commit)), f"HEAD~1..HEAD (last commit){no_ref}"

    return [], (
        "nothing in the working tree, "
        f"{default_ref + '..HEAD' if default_ref else 'origin/<default-branch>..HEAD (no remote/default branch resolvable)'}"
        ", or HEAD~1..HEAD"
    )


def _is_style_only(path: str) -> bool:
    low = "/" + path.lower()
    if low.endswith(_STYLE_ONLY_SUFFIXES):
        return True
    return low.endswith(".json") and any(h in low for h in _STYLE_ONLY_DIR_HINTS)


def _hits_full_tier(path: str) -> bool:
    low = "/" + path.lower()
    return any(h in low for h in _FULL_TIER_HINTS)


# #482: a Node "targeted" tier used to mean "typecheck + the whole test
# suite" — no narrower than full, just mislabeled and (worse) exempt from the
# full-gate lock, so several panes' "targeted" auto-tier runs still hammered
# CPU concurrently. Narrow the `test` check itself via jest/vitest's own
# related-files mode when one of them is actually in use; when neither is
# detectable, `classify_diff` widens the tier to "full" instead of quietly
# running everything under a "targeted" label.
_JEST_CONFIG_NAMES = (
    "jest.config.js",
    "jest.config.cjs",
    "jest.config.mjs",
    "jest.config.ts",
    "jest.config.json",
)
_VITEST_CONFIG_NAMES = (
    "vitest.config.js",
    "vitest.config.cjs",
    "vitest.config.mjs",
    "vitest.config.ts",
)


def _detect_node_test_runner(root: Path, pkg: dict) -> str | None:
    """``"jest"`` | ``"vitest"`` | None — None means either nothing to narrow
    with, or a `verify` script combines everything into one command a related-
    files flag can't be injected into."""
    scripts = pkg.get("scripts")
    scripts = scripts if isinstance(scripts, dict) else {}
    if "verify" in scripts:
        return None
    deps: dict = {}
    for key in ("dependencies", "devDependencies"):
        d = pkg.get(key)
        if isinstance(d, dict):
            deps.update(d)
    test_script = str(scripts.get("test", ""))
    if (
        "jest" in deps
        or "jest" in test_script
        or any((root / n).exists() for n in _JEST_CONFIG_NAMES)
    ):
        return "jest"
    if (
        "vitest" in deps
        or "vitest" in test_script
        or any((root / n).exists() for n in _VITEST_CONFIG_NAMES)
    ):
        return "vitest"
    return None


def _node_related_test_cmd(pm: str, runner: str, files: list[str]) -> list[str]:
    from .verify import pm_exec

    if runner == "jest":
        return pm_exec(pm, "jest", "--ci", "--passWithNoTests", "--findRelatedTests", *files)
    # vitest defaults passWithNoTests=false: a changed file no spec imports
    # makes `related` exit 1 ("No test files found") and fail a healthy diff.
    return pm_exec(pm, "vitest", "related", "--run", "--passWithNoTests", *files)


def _map_python_tests(root: Path, files: list[str]) -> list[str] | None:
    """`src/pkg/foo.py` → `tests/test_foo*.py`; a changed test file maps to
    itself. None when any source file has no test to point at — then a
    narrow run would prove nothing and the tier must widen to full."""
    out: list[str] = []
    for f in files:
        if not f.endswith(".py"):
            continue
        if _TEST_FILE_RE.search(f):
            out.append(f)
            continue
        stem = Path(f).stem
        matches = sorted(
            str(m.relative_to(root)).replace("\\", "/")
            for m in (root / "tests").glob(f"test_{stem}*.py")
        )
        if not matches:
            return None
        out.extend(matches)
    return sorted(set(out))


def classify_diff(root: Path, kind: str) -> DiffTier:
    files, source = _changed_files(root)
    if not files:
        return DiffTier(
            "none",
            [],
            f"nothing to gate — {source}. If you intended to gate something, run "
            "`takkub qa-gate` (full) directly instead of --auto (#482).",
        )
    if all(_is_style_only(f) for f in files):
        return DiffTier(
            "style", files, f"{len(files)} file(s), all style/asset/wording — no logic changed"
        )
    hot = [f for f in files if _hits_full_tier(f)]
    if hot:
        return DiffTier(
            "full",
            files,
            f"{len(files)} file(s); {len(hot)} touch api/auth/schema/shared/tooling: "
            + " ".join(hot[:4]),
        )
    if kind == "python":
        logic = [f for f in files if not _is_style_only(f)]
        mapped = _map_python_tests(root, logic)
        if not mapped:
            # None = a source file with no test; [] = nothing Python at all
            # changed but something non-style did (a binary, a script) —
            # either way an empty `--targeted` would silently become a full
            # pytest run, so name the widening instead.
            return DiffTier(
                "full",
                files,
                f"{len(files)} file(s); a changed source file has no tests/test_<name>*.py "
                "to narrow to",
            )
        return DiffTier(
            "targeted",
            files,
            f"{len(files)} file(s), module logic → pytest on {len(mapped)} mapped test file(s)",
            mapped,
        )
    if kind == "node":
        from .verify import load_package_json

        logic = [f for f in files if not _is_style_only(f)]
        pkg = load_package_json(root)
        runner = _detect_node_test_runner(root, pkg)
        if runner is None:
            scripts = pkg.get("scripts")
            scripts = scripts if isinstance(scripts, dict) else {}
            why = (
                "`verify` script combines checks, can't isolate a narrowed test run"
                if "verify" in scripts
                else "no jest/vitest detected (dependency, config file, or `test` script)"
            )
            return DiffTier(
                "full",
                files,
                f"{len(files)} file(s), component logic — {why}, widening to full "
                "instead of silently running everything under a targeted label (#482)",
            )
        return DiffTier(
            "targeted",
            files,
            f"{len(files)} file(s), component logic → {runner} --findRelatedTests on "
            f"{len(logic)} file(s) (typecheck still runs whole-project, #368)",
            logic,
        )
    return DiffTier(
        "targeted",
        files,
        f"{len(files)} file(s), component logic — typecheck + test "
        "(unknown project kind, can't narrow)",
    )


def _tier_step(tier: DiffTier) -> StepResult:
    sample = " ".join(tier.files[:5]) + (" …" if len(tier.files) > 5 else "")
    detail = f"{tier.tier}: {tier.reason}" + (f" [{sample}]" if sample else "")
    return StepResult("auto-tier", True, False, 0.0, detail)


def _project_for_gate() -> str | None:
    """Best-effort project namespace for the calling pane (#587 B3).

    `qa-gate` is deliberately "pure-local" (works with the cockpit closed,
    no orchestrator socket) so it has no project concept of its own to read
    `task_ledger` with. `TAKKUB_PROJECT` is the same env var the orchestrator
    already stamps on every spawned pane's shell for this exact purpose (see
    `cli._from_project`); `config.active_project()` covers a human running
    `qa-gate` from a raw terminal in the single-project-open common case.
    None (no project resolves) means "no batch info" to callers, not an
    error.
    """
    env_project = os.environ.get("TAKKUB_PROJECT")
    if env_project:
        return env_project
    try:
        from . import config

        name, _ = config.active_project()
        return name
    except Exception:
        return None


def _batch_scope_step() -> StepResult | None:
    """(#587 B3) Print WHY this batch does or doesn't earn a full gate.

    Team policy has always been prose (`docs/qa-gate-policy.md`: "tiny/normal
    batch → skip qa-gate entirely; batch has a deep task → run full once at
    the end") with nothing in the tool saying which side of that line the
    CURRENT batch falls on. Returns None (adds no row) when no project
    resolves — an unregistered checkout has no ledger to read.
    """
    project = _project_for_gate()
    if not project:
        return None
    from .task_ledger import batch_max_scope

    try:
        scope = batch_max_scope(project)
    except Exception:
        return None
    if scope == "deep":
        detail = f"batch scope: deep (project '{project}') → รัน full gate ครั้งนี้ถูกต้องแล้ว"
    else:
        detail = (
            f"batch scope: {scope} (project '{project}') → ปกติควรข้าม qa-gate ทั้ง batch "
            "(นโยบาย docs/qa-gate-policy.md) — เห็น step นี้เพราะถูกเรียกตรงๆ"
        )
    return StepResult("batch-scope", True, False, 0.0, detail)


def _tidy_step(root: Path, env: dict | None = None) -> StepResult:
    """#477: repo-tidiness WARN — misplaced test files / scratch files that
    leaked into the diff. Every tier that has a real git diff to look at gets
    this (`--auto`'s style/targeted/full sub-tiers, and an explicit full
    gate) except an explicit `--targeted <paths>` call, which the caller
    never routes here (see `run_gate`'s `explicit_targeted` gate)."""
    from .tidy_gate import check_tidy

    finding = check_tidy(root, env)
    return StepResult("tidy", finding.ok, finding.skipped, 0.0, finding.detail, warn=finding.warn)


def _non_python_gate(
    kind: str,
    root: Path,
    targeted: list[str] | None,
    report: GateReport,
    env: dict,
    log_dir: Path | None,
    only_names: set[str] | None = None,
    node_targeted: list[str] | None = None,
    lock_base: Path | None = None,
    lock_exclude: _LockHandle | None = None,
    tier: DiffTier | None = None,
    selected: list | None = None,
) -> GateReport:
    """Gate a tree that has no Python in it (#329).

    The team rule is "`takkub qa-gate` is the ONE entrypoint, never run pytest/
    ruff/lint-imports by hand" — but the gate only knew how to run those three,
    so calling it inside a Node repo died on `No module named pytest` and left
    the specialist to run the project's real commands by hand, with nothing in
    their report to prove they had. Either the rule or the tool had to give;
    the tool gives. `verify.detect_stack` already knows how to read a Node
    project's own scripts, so this delegates there rather than inventing a
    second detector that would drift from it.

    Node tier order: typecheck (always) -> test -> prisma-drift/migration-
    integrity (#469, schema/migration checks a running DB) -> smoke (#475,
    the only step that touches an actual running stack — full tier only,
    opt-in per project, see `smoke_gate.run_smoke_check`).
    """
    if kind != "node":
        report.steps.append(
            StepResult(
                "detect",
                False,
                False,
                0.0,
                f"refuse: no Python ({'/'.join(_PYTHON_MARKERS)}) and no Node "
                f"({'/'.join(_NODE_MARKERS)}) markers in {root} — qa-gate has no gate "
                "to run for this project. Run this project's own test command.",
            )
        )
        return report

    from .verify import detect_stack

    # #607: cap turbo/vitest/jest parallelism when the machine is under
    # pressure — always true on Windows (where the worker-pool timeout was
    # observed: `[vitest-pool] Timeout waiting for worker to respond` under
    # turbo's default per-workspace concurrency, 7,386 tests passing cleanly
    # run one workspace at a time), or on any OS when another full qa-gate is
    # already running here (same signal `_run_step_contended` already uses
    # for #472's CPU-contention retry — reused rather than invented twice).
    limit_concurrency = _WIN or (
        lock_base is not None and _active_full_gate_count(lock_base, exclude=lock_exclude) > 0
    )
    checks = (
        list(selected)
        if selected is not None
        else detect_stack(root, limit_concurrency=limit_concurrency)
    )
    if only_names is not None:
        # #436 style tier: typecheck is the only Node check a CSS/asset diff
        # can break; skipping test/lint here is the whole point.
        kept = [c for c in checks if c.name in only_names]
        for c in checks:
            if c not in kept:
                report.steps.append(_skip(c.name, "auto-tier: style-only diff — not needed"))
        checks = kept
        if not checks:
            report.steps.append(
                StepResult(
                    "detect",
                    True,
                    False,
                    0.0,
                    "style-only diff and no typecheck to run — nothing to gate",
                )
            )
            return report
    if not checks:
        report.steps.append(
            StepResult(
                "detect",
                False,
                False,
                0.0,
                f"refuse: Node project at {root} but nothing to run — no `verify`/"
                "`typecheck`/`test` script, no tsconfig.json (root or workspace), no "
                "eslint config. Add one, or run the project's own command directly.",
            )
        )
        return report

    # #482: auto's Node "targeted" tier — narrow the `test` check to
    # jest/vitest's own related-files mode instead of running the whole
    # suite. `classify_diff` already confirmed a runner is detectable before
    # setting `node_targeted`, so this only re-derives the command, not the
    # decision to narrow at all.
    if node_targeted is not None:
        idx = next((i for i, c in enumerate(checks) if c.name == "test"), None)
        if idx is not None:
            from .verify import Check, detect_package_manager, load_package_json

            pkg = load_package_json(root)
            pm = detect_package_manager(root, pkg)
            runner = _detect_node_test_runner(root, pkg)
            if runner is not None:
                narrowed = checks[idx]
                checks[idx] = Check(
                    name=f"test:{runner}-related",
                    cmd=_node_related_test_cmd(pm, runner, node_targeted),
                    stack=narrowed.stack,
                    cwd=narrowed.cwd,
                )
                report.steps.append(
                    StepResult(
                        "targeted",
                        True,
                        True,
                        0.0,
                        f"auto-tier: narrowed `test` to {runner} --findRelatedTests on "
                        f"{len(node_targeted)} file(s) (#482) — typecheck still runs "
                        "whole-project (#368)",
                    )
                )

    report.steps.append(
        StepResult(
            "detect",
            True,
            False,
            0.0,
            f"node project — delegating to: {', '.join(c.name for c in checks)}",
        )
    )

    # #469: schema/migration drift is invisible to typecheck+test — the tier
    # that skips them (style-only diff, `only_names` set) is also the tier
    # that by construction never touched schema.prisma/prisma/migrations
    # (both are `_FULL_TIER_HINTS`), so there is nothing for these to catch
    # there and running them would just be noise. #475 tracks the still-open
    # "prove it against a running stack" half of #469 as a follow-up.
    if only_names is None and selected is None:
        from .prisma_gate import (
            check_migration_integrity,
            check_schema_drift,
            find_prisma_roots,
        )
        from .verify import detect_package_manager, load_package_json

        pkg = load_package_json(root)
        pm = detect_package_manager(root, pkg)
        prisma_roots = find_prisma_roots(root, pkg)
        if prisma_roots:
            for proot in prisma_roots:
                label = proot.relative_to(root).as_posix() if proot != root else ""
                suffix = f":{label}" if label else ""
                drift = check_schema_drift(proot, pm, env)
                report.steps.append(
                    StepResult(f"prisma-drift{suffix}", drift.ok, drift.skipped, 0.0, drift.detail)
                )
                integrity = check_migration_integrity(proot)
                report.steps.append(
                    StepResult(
                        f"prisma-migration-integrity{suffix}",
                        integrity.ok,
                        integrity.skipped,
                        0.0,
                        integrity.detail,
                    )
                )

    if targeted:
        # Never silently swallow them: a Node gate has no generic way to map
        # source paths onto a test selection, and pretending otherwise is how
        # a "targeted" run quietly became a full one with no one told. The
        # typecheck in particular always runs whole-project (#368) — tsc
        # can't be narrowed to a path list without losing the cross-file
        # signature drift it exists to catch.
        report.steps.append(
            StepResult(
                "targeted",
                True,
                True,
                0.0,
                "--targeted is Python-only — these paths did NOT narrow anything "
                "(typecheck + test run whole-project): " + " ".join(targeted),
            )
        )

    for index, check in enumerate(checks):
        # #529/#607/#608: a check that actually runs the test suite ("test",
        # a narrowed "test:<runner>-related", or "verify" which combines
        # everything and can't be split out).
        is_test_like = (
            check.name == "verify" or check.name == "test" or check.name.startswith("test:")
        )
        if is_test_like:
            from .db_preflight import check_test_db_reachable
            from .verify import detect_package_manager, load_package_json

            # #529: preflight right before THIS check runs (not the whole
            # tier) so typecheck/lint above it are unaffected by a missing
            # test DB container.
            db_finding = check_test_db_reachable(env)
            if db_finding is not None:
                report.steps.append(
                    StepResult(
                        "test-db-preflight",
                        db_finding.ok,
                        db_finding.skipped,
                        0.0,
                        db_finding.detail,
                    )
                )
                if not db_finding.ok:
                    for rest in checks[index:]:
                        report.steps.append(
                            _skip(rest.name, "test-db-preflight failed — fail-fast (#529)")
                        )
                    break

            # #608: the test DB may carry stale rows from a previous run's
            # process getting killed mid-test (see `_node_test_marker_path`).
            db_pkg = load_package_json(root)
            db_scripts = db_pkg.get("scripts")
            db_scripts = db_scripts if isinstance(db_scripts, dict) else {}
            _maybe_warn_or_reset_stale_test_db(
                root, db_scripts, detect_package_manager(root, db_pkg), env, report
            )

        marker = _node_test_marker_path(root) if is_test_like else None
        if marker is not None:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(str(os.getpid()), encoding="utf-8")

        if lock_base is not None:
            step = _run_step_contended(
                check.name,
                check.cmd,
                {**env, **(check.env or {})},
                check.cwd or root,
                log_dir,
                lock_base=lock_base,
                exclude=lock_exclude,
            )
        else:
            step = _run_step(
                check.name, check.cmd, {**env, **(check.env or {})}, check.cwd or root, log_dir
            )

        # #607: a worker-pool timeout signature alongside a real passed-tests
        # summary is machine load, not a regression — retry serial once.
        if is_test_like and not step.ok and _node_worker_timeout_flake(step):
            runner = _detect_node_test_runner(root, db_pkg)
            retry_cmd = _serial_retry_cmd(check.cmd, runner, check.cwd or root, db_pkg)
            if retry_cmd is not None:
                attempt1 = step
                # H3: attempt 1's log would otherwise be overwritten in place
                # by the retry (`_run_step` writes to the same `{name}.log`
                # path) — copy it aside first so the worker-timeout evidence
                # survives even after the retry completes.
                attempt1_log_name = None
                if attempt1.log_path is not None and attempt1.log_path.exists():
                    attempt1_log_path = attempt1.log_path.with_name(
                        f"{attempt1.log_path.stem}.attempt1{attempt1.log_path.suffix}"
                    )
                    try:
                        shutil.copy2(attempt1.log_path, attempt1_log_path)
                        attempt1_log_name = attempt1_log_path.name
                    except OSError:
                        pass
                print(
                    f"qa-gate: {check.name} failed on a vitest/jest worker-pool timeout "
                    "signature (#607) while its own output still shows a real passed-tests "
                    f"summary — retrying {check.name} serial once (machine-load signal, "
                    "not a real regression)."
                )
                retry_step = _run_step(
                    check.name,
                    retry_cmd,
                    {**env, **(check.env or {})},
                    check.cwd or root,
                    log_dir,
                )
                # Report both rounds regardless of outcome (#607 H3: never
                # discard the original failure's evidence) — the retry's own
                # ok/returncode still decides pass/fail, so a retry that
                # itself fails (a different reason than the timeout) stays
                # FAIL, not silently swallowed.
                attempt1_note = f" [log: {attempt1_log_name}]" if attempt1_log_name else ""
                retry_step.detail = (
                    f"round 1 (worker timeout){attempt1_note}: {attempt1.detail} | "
                    f"round 2 (retry serial): {retry_step.detail}"
                )
                step = retry_step

        if marker is not None:
            marker.unlink(missing_ok=True)

        report.steps.append(step)
        lint_may_hide = selected is None and check.name == "verify" and not step.ok
        if lint_may_hide and "lint" in str(db_scripts.get("verify", "")):
            # A project's combined `verify` may stop at lint before reaching
            # its typecheck/test. Run the available independent checks too.
            from .verify import node_checks

            existing_names = {c.name for c in checks}
            checks.extend(
                c
                for c in node_checks(
                    check.cwd or root, limit_concurrency=limit_concurrency, prefer_verify=False
                )
                if c.name != "lint"
                and c.name not in existing_names
                and (only_names is None or c.name in only_names)
            )
        # Independent Node checks still provide useful evidence after lint,
        # typecheck or tests fail. The aggregate remains a failure.

    # #475: last step, and only on a genuine full-tier run — `only_names`
    # rules out the style/none tier (a plain typecheck), `targeted` rules out
    # an explicit `--targeted` call, and `tier.tier == "full"` rules out
    # auto's node "targeted" classification (which, unlike Python, never sets
    # `targeted`/`only_names` either — #368, Node can't narrow by path). Skip
    # entirely — never even shell out to `docker compose ps` — once something
    # earlier already failed: a real stack hit is expensive, and the gate is
    # already going to report FAIL either way.
    if (
        selected is None
        and only_names is None
        and targeted is None
        and (tier is None or tier.tier == "full")
        and report.ok
    ):
        from .smoke_gate import run_smoke_check

        smoke = run_smoke_check(root, pkg, pm, env)
        if smoke is not None:
            report.steps.append(
                StepResult(
                    "smoke", smoke.ok, smoke.skipped, 0.0, smoke.detail, bail_off=smoke.bail_off
                )
            )
    return report


_PYTHON_STEPS = ("pytest", "ruff", "lint-imports")


@dataclass
class StepSpec:
    """One step `--only` can pick. `check` is the verify.Check to run for a
    Node test/typecheck/lint step; None for the steps run by name."""

    name: str
    check: object = None
    workspace: str = ""  # "apps/web" — lets `--only web` pick its steps


def available_steps(root: Path, *, limit_concurrency: bool = False) -> list[StepSpec]:
    """Every step `qa-gate --only` accepts for the project at *root* (#1094).

    Node projects also get their own `test:*`/`typecheck:*` scripts and one
    `test:<workspace>` per package, so one runner or app can be re-run
    without the whole suite."""
    kind = detect_project_kind(root)
    if kind == "python":
        return [StepSpec(n) for n in _PYTHON_STEPS]
    if kind != "node":
        return []

    from .prisma_gate import find_prisma_roots
    from .smoke_gate import _SMOKE_SCRIPT_NAMES, find_smoke_script
    from .verify import (
        Check,
        _node_script_command,
        detect_package_manager,
        load_package_json,
        node_checks,
        workspace_dirs,
    )

    specs: dict[str, StepSpec] = {}

    def add(name: str, check: object = None, workspace: str = "") -> None:
        specs.setdefault(name, StepSpec(name, check, workspace))

    # With a `verify` script the default tier hides `test`/`typecheck`.
    for prefer_verify in (True, False):
        for c in node_checks(
            root, limit_concurrency=limit_concurrency, prefer_verify=prefer_verify
        ):
            add(c.name, c, c.cwd.relative_to(root).as_posix() if c.cwd else "")

    pkg = load_package_json(root)
    pm = detect_package_manager(root, pkg)
    packages = [("", pkg)] + [
        (rel.as_posix(), load_package_json(root / rel)) for rel in workspace_dirs(root, pkg)
    ]
    for rel, package in packages:
        scripts = package.get("scripts")
        if not isinstance(scripts, dict):
            continue
        cwd = root / rel if rel else root
        for script, value in scripts.items():
            if rel:
                if script not in ("test", "typecheck") and not script.startswith("test:"):
                    continue
            elif not script.startswith(("test:", "typecheck:")):
                continue
            # Never offer a script that waits forever or resets a database.
            if "watch" in script or script in (*_SMOKE_SCRIPT_NAMES, *_DB_RESET_SCRIPT_NAMES):
                continue
            name = f"{script}:{rel}" if rel else script
            cmd, cmd_env = _node_script_command(
                cwd, package, pm, script, str(value), limit_concurrency=limit_concurrency
            )
            add(name, Check(name=name, cmd=cmd, stack="node", cwd=cwd, env=cmd_env), rel)

    for proot in find_prisma_roots(root, pkg):
        rel = proot.relative_to(root).as_posix() if proot != root else ""
        suffix = f":{rel}" if rel else ""
        add(f"prisma-drift{suffix}", workspace=rel)
        add(f"prisma-migration-integrity{suffix}", workspace=rel)
    if find_smoke_script(root, pkg) is not None:
        add("smoke")
    return list(specs.values())


def select_steps(specs: list[StepSpec], only: list[str]) -> list[StepSpec]:
    """Resolve `--only` names: an exact step name, or a workspace (`web` /
    `apps/web`) for all of its steps. Raises ValueError on an unknown name."""
    picked: dict[str, StepSpec] = {}
    unknown: list[str] = []
    for want in only:
        found = [s for s in specs if s.name == want] or [
            s
            for s in specs
            if s.workspace and want in (s.workspace, s.workspace.rsplit("/", 1)[-1])
        ]
        if not found:
            unknown.append(want)
        for s in found:
            picked[s.name] = s
    if unknown or not picked:
        names = ", ".join(s.name for s in specs) or "(none — no Python or Node project here)"
        raise ValueError(f"unknown step(s): {', '.join(unknown) or '(empty)'} — available: {names}")
    return list(picked.values())


def _run_only(
    root: Path,
    only: list[str],
    *,
    v2_flags: bool,
    exec_prefix: list[str] | None,
    cwd: Path,
) -> GateReport:
    """`--only` (#1094): run just the named steps, no fail-fast between them,
    no report file."""
    lock_base = _qa_gate_lock_dir()
    limit = _WIN or _active_full_gate_count(lock_base) > 0
    specs = available_steps(root, limit_concurrency=limit)
    picked = select_steps(specs, only)
    env = dict(os.environ)
    env.setdefault("PYTHONFAULTHANDLER", "1")
    if v2_flags:
        for name in V2_FLAG_ENV_VARS:
            env[name] = "1"
    report = GateReport(v2_flags=v2_flags, partial=(len(picked), len(specs)))
    env_step = _inject_worktree_env(root, env)
    if env_step is not None:
        report.steps.append(env_step)

    # A whole suite still takes the machine-wide slot (#472).
    heavy = any(s.name.split(":")[0] in ("pytest", "verify", "test") for s in picked)
    lock = acquire_full_gate_lock(lock_base, label=root.name) if heavy else None
    try:
        if detect_project_kind(root) == "python":
            _run_only_python(root, picked, report, env, exec_prefix, cwd, lock_base, lock)
        else:
            _run_only_node(root, picked, report, env, lock_base, lock)
    finally:
        if lock is not None:
            lock.release()
    return report


def _run_only_python(
    root: Path,
    picked: list[StepSpec],
    report: GateReport,
    env: dict,
    exec_prefix: list[str] | None,
    cwd: Path,
    lock_base: Path,
    lock: _LockHandle | None,
) -> None:
    bin_dir = shared_venv_bin(cwd)
    if exec_prefix is None:
        vc = _venv_check(bin_dir)
        report.steps.append(vc)
        if not vc.ok:
            return
    py = _resolve_tool(bin_dir, "python") or sys.executable
    for spec in picked:
        name = spec.name
        local = exec_prefix is None and bin_dir is not None
        if local and _resolve_tool(bin_dir, name) is None:
            report.steps.append(_env_gap_step(name))
        elif name == "pytest":
            from .db_preflight import check_test_db_reachable

            db = check_test_db_reachable(env)
            if db is not None:
                report.steps.append(
                    StepResult("test-db-preflight", db.ok, db.skipped, 0.0, db.detail)
                )
                if not db.ok:
                    report.steps.append(_skip("pytest", "test-db-preflight failed (#529)"))
                    continue
            report.steps.append(
                _run_step_contended(
                    "pytest",
                    _pytest_cmd(bin_dir, py, None, exec_prefix),
                    env,
                    root,
                    None,
                    lock_base=lock_base,
                    exclude=lock,
                )
            )
        else:
            cmd = (
                _ruff_cmd(bin_dir, py, exec_prefix)
                if name == "ruff"
                else _lint_imports_cmd(bin_dir, exec_prefix)
            )
            report.steps.append(_run_step(name, cmd, env, root, None))


def _run_only_node(
    root: Path,
    picked: list[StepSpec],
    report: GateReport,
    env: dict,
    lock_base: Path,
    lock: _LockHandle | None,
) -> None:
    from .prisma_gate import check_migration_integrity, check_schema_drift
    from .verify import detect_package_manager, load_package_json

    checks = [s.check for s in picked if s.check is not None]
    if checks:
        _non_python_gate(
            "node",
            root,
            None,
            report,
            env,
            None,
            lock_base=lock_base,
            lock_exclude=lock,
            selected=checks,
        )
    pkg = load_package_json(root)
    pm = detect_package_manager(root, pkg)
    for spec in picked:
        if spec.check is not None:
            continue
        if spec.name == "smoke":
            from .smoke_gate import run_smoke_check

            smoke = run_smoke_check(root, pkg, pm, env)
            if smoke is None:
                report.steps.append(_skip("smoke", "TAKKUB_QA_SMOKE=0"))
            else:
                report.steps.append(StepResult("smoke", smoke.ok, smoke.skipped, 0.0, smoke.detail))
            continue
        proot = root / spec.workspace if spec.workspace else root
        found = (
            check_schema_drift(proot, pm, env)
            if spec.name.startswith("prisma-drift")
            else check_migration_integrity(proot)
        )
        report.steps.append(StepResult(spec.name, found.ok, found.skipped, 0.0, found.detail))


def run_gate(
    *,
    targeted: list[str] | None = None,
    v2_flags: bool = False,
    write_report: bool | None = None,
    cwd: Path | None = None,
    exec_prefix: list[str] | None = None,
    auto: bool = False,
    only: list[str] | None = None,
) -> GateReport:
    """Run the gate once. Default (no `targeted`) is the full-suite tier —
    venv-check -> pytest -> ruff check -> lint-imports, fail-fast, report
    written to `<DATA_HOME>/runtime/qa-reports/` (never into the repo — a
    per-run log is runtime state, not a document). `targeted` is the mid-flight tier (pytest only on
    the given paths, no report file) — team policy: targeted tests mid-flight,
    full suite once at the batch gate.

    `auto` (#436): read the tier off `git diff` — style-only diff runs no
    test suite at all (Node: typecheck only), module logic runs the mapped
    targeted tests, anything touching api/auth/schema/shared/tooling runs
    the full gate. The chosen tier and its reason are the first row of the
    table so nobody has to trust the choice blindly.

    Every tier with a real git diff to look at (every `auto` sub-tier, and
    an explicit full gate) also runs a `tidy` step (#477): a WARN-only check
    for a test file that landed somewhere the project's OWN existing tests
    don't, or a scratch/debug file that leaked into the diff. Only an
    explicit `--targeted <paths>` call skips it. `TAKKUB_QA_TIDY=strict`
    turns its WARN into a real gate FAIL; `TAKKUB_QA_TIDY=0` disables the
    step outright. See `tidy_gate.py`.

    `exec_prefix` (#401): e.g. ``["docker", "compose", "exec", "-T",
    "gateway"]`` — delegates every tool invocation to that prefix instead of
    resolving a local `.venv`, for a project whose tests are designed to run
    inside a container rather than the host's own Python. Local venv-check
    and per-tool ENV_GAP detection are both skipped entirely in this mode:
    the exec target is trusted to own its own toolchain, so a missing tool
    there surfaces as a normal step FAIL (real subprocess output), not
    ENV_GAP.

    A Node project's full-tier gate runs, in order: typecheck -> test ->
    prisma-drift/migration-integrity (#469) -> smoke (#475). Smoke only fires
    on a genuine full-tier run (not `--targeted`, not auto's style/targeted
    tiers) and only when the project opts in with a `smoke`/`e2e:smoke`/
    `test:smoke` package.json script; it then runs that script only if a
    docker-compose stack is already up (never starts one itself), so a FAIL
    there is a real gate FAIL while "no script"/"stack not running" are both
    silent no-ops or visible skips, never a FAIL. `TAKKUB_QA_SMOKE=0` turns
    it off entirely; `TAKKUB_QA_SMOKE_TIMEOUT_S` overrides its 300s timeout.
    """
    cwd = cwd or Path.cwd()
    wroot = worktree_root(cwd)
    if only is not None:
        if auto or targeted is not None:
            raise ValueError("--only cannot be combined with --auto or --targeted")
        return _run_only(wroot, only, v2_flags=v2_flags, exec_prefix=exec_prefix, cwd=cwd)
    bin_dir = shared_venv_bin(cwd)
    kind = detect_project_kind(wroot)

    # #477: an explicit `--targeted <paths>` call is the one tier the tidy
    # check skips (team policy — mid-flight tier stays cheap); captured
    # BEFORE auto's own targeted-tier classification reassigns `targeted`
    # below, so that sub-tier still gets the check like every other auto
    # sub-tier does.
    explicit_targeted = targeted is not None

    tier: DiffTier | None = None
    node_only: set[str] | None = None
    node_targeted: list[str] | None = None
    if auto and targeted is None:
        tier = classify_diff(wroot, kind)
        if tier.tier in ("none", "style"):
            # #482: "none" (nothing changed anywhere the widened lookup could
            # see) is not the same claim as "style" (a real diff, just none of
            # it is logic) — say so instead of reusing the style wording for
            # both.
            skip_reason = (
                "auto-tier: nothing to gate — see the auto-tier row above; run "
                "`takkub qa-gate` (full) directly if unsure"
                if tier.tier == "none"
                else "auto-tier: no logic changed"
            )
            if kind == "python":
                report = GateReport(
                    v2_flags=v2_flags, targeted=[], reduced=f"auto-tier {tier.tier}, no tests run"
                )
                report.steps.append(_tier_step(tier))
                batch_step = _batch_scope_step()
                if batch_step is not None:
                    report.steps.append(batch_step)
                report.steps.append(_tidy_step(wroot))
                report.steps.append(_skip("pytest", skip_reason))
                report.steps.append(_skip("ruff", skip_reason))
                report.steps.append(_skip("lint-imports", skip_reason))
                return report
            node_only = {"typecheck", "verify"}
        elif tier.tier == "targeted" and kind == "python":
            targeted = tier.targeted
        elif tier.tier == "targeted" and kind == "node":
            node_targeted = tier.targeted or None
    if write_report is None:
        write_report = targeted is None

    env = dict(os.environ)
    # #349: zero-cost, and the exact difference between "died silently, no
    # clue why" and "a C-level traceback pointing at a line" next time a
    # native abort happens. setdefault so an explicit caller override wins.
    env.setdefault("PYTHONFAULTHANDLER", "1")
    if v2_flags:
        for name in V2_FLAG_ENV_VARS:
            env[name] = "1"

    report = GateReport(v2_flags=v2_flags, targeted=list(targeted) if targeted else None)
    if explicit_targeted:
        report.reduced = "--targeted paths only"
    elif targeted is not None or node_targeted is not None or node_only is not None:
        report.reduced = f"auto-tier {tier.tier}"
    if tier is not None:
        report.steps.append(_tier_step(tier))
        batch_step = _batch_scope_step()
        if batch_step is not None:
            report.steps.append(batch_step)

    # #477: every remaining tier has a real git diff to look at (auto's
    # style/targeted/full sub-tiers, and an explicit full gate) — only an
    # explicit `--targeted <paths>` call skips this.
    if not explicit_targeted:
        report.steps.append(_tidy_step(wroot, env))

    # #471: worktree checkouts don't carry gitignored .env files — close that
    # gap (or say plainly that it's open) before anything that might need
    # them runs.
    env_step = _inject_worktree_env(wroot, env)
    if env_step is not None:
        report.steps.append(env_step)

    def finish() -> GateReport:
        if write_report:
            report.report_path = _maybe_write_report(wroot, report, cwd=cwd)
        return report

    log_dir = None
    if write_report:
        log_dir = _runtime_dir() / "exports" / f"qa-gate-{time.strftime('%Y%m%d-%H%M%S')}"

    # #472/#482: only a full run contends for CPU hard enough to need the
    # machine-wide lock — `--targeted`/auto-targeted stays parallel by
    # design, and so does a style-only Node diff (`node_only` — a plain
    # typecheck, not the test suite) and a narrowed Node module-logic diff
    # (`node_targeted` — jest/vitest --findRelatedTests, not the full suite).
    # All three still get `lock_base` passed through so a bogus timeout can be
    # told apart from a real one (see `_run_step_contended`).
    lock_base = _qa_gate_lock_dir()
    lock_handle: _LockHandle | None = None
    if targeted is None and node_only is None and node_targeted is None:
        lock_handle = acquire_full_gate_lock(lock_base, label=str(wroot.name))
        if lock_handle.waited_s > 1:
            # Only surface a row when there was actually something to queue
            # behind — an instant, uncontended acquire (the common case)
            # would just be noise in a table meant to explain what happened.
            report.steps.append(_lock_step(lock_handle))
    try:
        if kind != "python":
            _non_python_gate(
                kind,
                wroot,
                targeted,
                report,
                env,
                log_dir,
                only_names=node_only,
                node_targeted=node_targeted,
                lock_base=lock_base,
                lock_exclude=lock_handle,
                tier=tier,
            )
            return finish()

        if exec_prefix is not None:
            vc = StepResult(
                "venv-check",
                True,
                False,
                0.0,
                f"--exec {' '.join(exec_prefix)!r} — local venv resolution and ENV_GAP "
                "detection both skipped (#401); the exec target owns its own toolchain",
            )
        else:
            vc = _venv_check(bin_dir)
        report.steps.append(vc)
        if not vc.ok:
            report.steps.append(_skip("pytest", "venv-check failed"))
            report.steps.append(_skip("ruff", "venv-check failed"))
            report.steps.append(_skip("lint-imports", "venv-check failed"))
            return finish()

        py = _resolve_tool(bin_dir, "python") or sys.executable

        # #529: preflight the test DB (if this project's env even names one)
        # right before pytest runs — a missing/not-started container
        # otherwise fails every DB-touching test with connection-refused,
        # looking exactly like a code regression instead of infra.
        from .db_preflight import check_test_db_reachable

        db_finding = check_test_db_reachable(env)
        if db_finding is not None:
            report.steps.append(
                StepResult(
                    "test-db-preflight", db_finding.ok, db_finding.skipped, 0.0, db_finding.detail
                )
            )
            if not db_finding.ok:
                report.steps.append(_skip("pytest", "test-db-preflight failed — fail-fast (#529)"))
                report.steps.append(_skip("ruff", "test-db-preflight failed — fail-fast (#529)"))
                report.steps.append(
                    _skip("lint-imports", "test-db-preflight failed — fail-fast (#529)")
                )
                return finish()

        # #401: only the LOCAL venv path ever produces an ENV_GAP — --exec
        # trusts its target to have everything it needs (a missing tool
        # there is a real subprocess failure, surfaced normally).
        pytest_missing = (
            exec_prefix is None and bin_dir is not None and _resolve_tool(bin_dir, "pytest") is None
        )
        if pytest_missing:
            fallback_cmd = _unittest_discover_cmd(py, wroot)
            if fallback_cmd is None:
                pytest_step = _env_gap_step(
                    "pytest",
                    extra=" (no tests/test_*.py found for a `python -m unittest discover` fallback either)",
                )
            else:
                pytest_step = _run_step_contended(
                    "pytest",
                    fallback_cmd,
                    env,
                    wroot,
                    log_dir,
                    lock_base=lock_base,
                    exclude=lock_handle,
                )
                note = "[unittest discover fallback — pytest not installed, #401]"
                if targeted:
                    note += " (unnarrowed — ran the whole tests/ tree, not just --targeted paths)"
                pytest_step.detail = f"{note} {pytest_step.detail}"
        else:
            pytest_step = _run_step_contended(
                "pytest",
                _pytest_cmd(bin_dir, py, targeted, exec_prefix),
                env,
                wroot,
                log_dir,
                lock_base=lock_base,
                exclude=lock_handle,
            )
        report.steps.append(pytest_step)
        if not pytest_step.ok:
            report.steps.append(_skip("ruff", "pytest failed — fail-fast"))
            report.steps.append(_skip("lint-imports", "pytest failed — fail-fast"))
            return finish()

        if targeted:
            # Mid-flight tier stops here by design — ruff/lint-imports are a
            # full-gate concern (once per wave), not a per-subtask one.
            return finish()

        ruff_missing = (
            exec_prefix is None and bin_dir is not None and _resolve_tool(bin_dir, "ruff") is None
        )
        if ruff_missing:
            ruff_step = _env_gap_step("ruff")
        else:
            ruff_step = _run_step("ruff", _ruff_cmd(bin_dir, py, exec_prefix), env, wroot, log_dir)
        report.steps.append(ruff_step)
        if not ruff_step.ok:
            report.steps.append(_skip("lint-imports", "ruff failed — fail-fast"))
            return finish()

        li_missing = (
            exec_prefix is None
            and bin_dir is not None
            and _resolve_tool(bin_dir, "lint-imports") is None
        )
        if li_missing:
            li_step = _env_gap_step("lint-imports")
        else:
            li_step = _run_step(
                "lint-imports", _lint_imports_cmd(bin_dir, exec_prefix), env, wroot, log_dir
            )
        report.steps.append(li_step)

        return finish()
    finally:
        if lock_handle is not None:
            lock_handle.release()


def _step_result_label(s: StepResult) -> str:
    if s.skipped:
        return "skip"
    if s.env_gap:  # #401 — distinct from PASS: nothing actually ran
        return "GAP"
    if not s.ok:
        return "FAIL"
    return "WARN" if s.warn else "PASS"  # #477 — tidy findings, never fail the gate alone


def render_table(report: GateReport) -> str:
    lines = ["step         result  time     detail", "-" * 72]
    if report.not_full:
        lines.insert(0, report.not_full)
    for s in report.steps:
        result = _step_result_label(s)
        lines.append(f"{s.name:<12} {result:<7} {s.seconds:>6.1f}s  {s.detail[:100]}")
        for suite in s.failed_suites:
            lines.append(f"             FAIL {suite}")
        if s.log_path:
            lines.append(f"             log: {s.log_path}")
        if s.memory_log_path:
            lines.append(f"             memory log: {s.memory_log_path}")
    lines.append("-" * 72)
    gate_line = "GATE: " + ("PASS" if report.ok else "FAIL")
    if report.not_full:
        verdict = "passed" if report.ok else "FAILED"
        gate_line = f"GATE: {report.not_full} — the steps that ran {verdict}"
    if report.env_gap:
        gate_line += "  (env gap present — see #401, not a code/test failure)"
    if any(s.bail_off for s in report.steps):
        from .verify import BAIL_WARNING

        gate_line += f"  ({BAIL_WARNING})"
    lines.append(gate_line)
    if report.report_path:
        lines.append(f"report: {report.report_path}")
    return "\n".join(lines)


def render_report_md(report: GateReport, head: str) -> str:
    lines = [f"# QA gate — {time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    tag = f"**HEAD:** `{head}`"
    if report.v2_flags:
        tag += "  ·  **V2 flags ON:** " + ", ".join(V2_FLAG_ENV_VARS)
    lines.append(tag)
    if report.worktree_drift_note:
        # #501: audit trail for a HEAD that can no longer be trusted at face
        # value — the checkout the gate ran against moved/vanished between
        # start and finish, so this commit may not be reachable by the time
        # anyone reads this report.
        lines.append(f"⚠️ **worktree drift:** {report.worktree_drift_note}")
    lines.append("")
    result_heading = "PASS" if report.ok else "FAIL"
    if report.not_full:
        verdict = "passed" if report.ok else "FAILED"
        result_heading = f"{report.not_full} — the steps that ran {verdict}"
    if report.env_gap:
        result_heading += " (env gap present — see #401, not a code/test failure)"
    if any(s.bail_off for s in report.steps):
        from .verify import BAIL_WARNING

        result_heading += f" ({BAIL_WARNING})"
    lines.append(f"## Result: {result_heading}")
    lines.append("")
    lines.append("| step | result | time | detail |")
    lines.append("|---|---|---|---|")
    for s in report.steps:
        result = _step_result_label(s)
        detail = s.detail.replace("|", "\\|").replace("\n", " ")[:200]
        lines.append(f"| {s.name} | {result} | {s.seconds:.1f}s | {detail} |")
        for suite in s.failed_suites:
            safe_suite = suite.replace("|", "\\|")
            lines.append(f"| {s.name} | FAIL | | {safe_suite} |")
        if s.log_path:
            lines.append(f"| | | | log: `{s.log_path}` |")
        if s.memory_log_path:
            lines.append(f"| | | | memory log: `{s.memory_log_path}` |")
    return "\n".join(lines) + "\n"


def _runtime_dir() -> Path:
    """DATA_HOME/runtime — the cockpit's own state dir, the same place
    events.log and qa-plans live. Lazy so this module stays importable in a
    bare CI checkout before config has resolved anything."""
    from .config import RUNTIME_DIR

    return RUNTIME_DIR


def _maybe_write_report(wroot: Path, report: GateReport, *, cwd: Path | None = None) -> Path | None:
    """Full-gate report → `<DATA_HOME>/runtime/qa-reports/`, NOT `docs/qa/`.

    It used to land in the repo, so every full gate left a 1KB
    `<timestamp>-qa-gate.md` behind that got committed with whatever came
    next — ~60 of them in two weeks, none ever read back. A per-run result is
    runtime state like events.log; `docs/qa/` is for reports a person wrote.

    #501: `wroot` was resolved once when the gate *started* — a long full
    run (pytest + ruff + lint-imports) leaves a window where the checkout it
    ran against can be removed or replaced (a concurrent worktree
    merge/cleanup) before the report is written. Re-resolving
    `worktree_root(cwd)` here stamps HEAD from the checkout as it stands
    *now* (report-write time, i.e. "done", not spawn) rather than trusting
    the start-of-run value blindly, and flags the report when the two
    disagree so a reader knows the cited commit may already be unreachable.
    """
    if report.targeted:
        return None
    current_wroot = wroot
    if cwd is not None:
        try:
            current_wroot = worktree_root(cwd)
        except Exception:
            current_wroot = wroot
        if current_wroot != wroot:
            report.worktree_drift_note = (
                f"gate started in `{wroot}`, checkout now resolves to `{current_wroot}` — "
                "HEAD below reflects the latter; treat the run's results with that in mind"
            )
    docs_dir = _runtime_dir() / "qa-reports"
    docs_dir.mkdir(parents=True, exist_ok=True)
    suffix = "-v2flags" if report.v2_flags else ""
    path = docs_dir / f"{time.strftime('%Y-%m-%d-%H%M%S')}-qa-gate{suffix}.md"
    path.write_text(render_report_md(report, _head_sha(current_wroot)), encoding="utf-8")
    return path
