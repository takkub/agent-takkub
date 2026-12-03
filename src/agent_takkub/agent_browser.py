"""agent-browser: a second click-testing tool next to the Playwright MCP.

`agent-browser` (vercel-labs, Apache-2.0) is a native CLI that drives Chrome
over CDP through a per-session daemon. Measured against the pinned Playwright
MCP on one fixture flow (2026-12-02, Windows, headless): the same 19 steps ran
in ~4 s instead of ~11 s and returned about half the text, with identical
click results. It is a CLI, so every provider that has a shell can use it —
no per-provider MCP wiring.

What the cockpit owns:

* **Install** — one pinned version under ``RUNTIME_DIR/agent-browser/<v>``
  (`npm install --prefix`), done on a daemon thread at boot. Panes never
  install it themselves.
* **Pane env** — browser roles and the Lead get the bin dir on ``PATH``, an
  isolated session per pane/shard, a namespace per cockpit instance (dev and
  prod never share a daemon), the system Chrome as the browser, and
  ``TAKKUB_AGENT_BROWSER=1`` as the "it is ready" signal the role prose keys on.
* **Cleanup** — every session the pane opened (its own and any `--session
  <name>` it added) is closed when its task is reported: each pane has its own
  namespace, so `close --all` there reaches exactly that pane's browsers
  (#1079). A 5 min idle timeout per session is the backstop (the daemon is
  detached, so the process-tree sweep in
  `browser_chrome.close_browser_descendants` misses it).

Nothing here raises: when npm, Chrome or the install is missing the variable
stays unset and panes keep using the Playwright MCP exactly as before.

Off switch: start the cockpit with ``TAKKUB_AGENT_BROWSER=0``.
"""

from __future__ import annotations

import hashlib
import logging
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading

from . import config
from ._win_console import SUBPROCESS_NO_WINDOW
from .pane_guard import BROWSER_ROLES

_log = logging.getLogger(__name__)

# Bump recipe: `npm view agent-browser version`, wait until the release is at
# least a week old, change this string, re-run the bench in
# docs/lead/browser-tools.md. A new version installs into its own directory.
AGENT_BROWSER_VERSION = "0.45.0"

READY_ENV = "TAKKUB_AGENT_BROWSER"
_INSTALL_TIMEOUT_S = 300
_CLOSE_TIMEOUT_S = 20
_CLOSE_ALL_TIMEOUT_S = 90
_IDLE_TIMEOUT_MS = "300000"
_MARKER = ".takkub-installed"

# Roles handed the tool. The Lead is included because the solo/pair team
# presets make the Lead its own tester; `pane_guard` already leaves it
# unguarded. Every other role is denied `agent-browser` by the guard.
_ENV_ROLES: frozenset[str] = BROWSER_ROLES | {"lead"}

# Prose pinned verbatim into the browser role files and the non-claude
# AGENTS.md (tests/test_agent_browser.py) — the only place a pane learns which
# of the two tools to reach for.
RULE_TEXT = (
    "**Click-testing tool choice:** when `$TAKKUB_AGENT_BROWSER` is `1`, drive pages with the "
    "`agent-browser` CLI the cockpit installed for this pane (its own headless browser per "
    "pane/shard, so shards may use it): `agent-browser open <url>` → `snapshot -i` (add "
    '`-s "<css>"` on big pages) → `click @e3` / `fill @e4 "text"` / `wait --text "..."` → '
    "`screenshot <path>`. **Close what you finished (#1079):** run `agent-browser close` as "
    "soon as a flow is done, not at the end of the task; keep one session per flow and open "
    "the next page in it; add `--session <name>` only when two accounts must be signed in at "
    "the same time, and close each when that flow ends. With the Playwright MCP stay in the "
    "one tab, open no extra window or context from `browser_run_code` unless the flow needs "
    "two users, and call `browser_close` when the flow ends. "
    "Use the Playwright MCP instead when: (1) the "
    "variable is unset or `agent-browser` fails twice — never install either tool yourself; "
    "(2) one call must run a multi-step Playwright script or two browser contexts "
    "(`browser_run_code`); (3) a login must persist in the cockpit-managed browser profile; "
    "(4) Firefox/WebKit is required; (5) an `agent-browser` action reported success but the "
    "page did not change — repeat that step with the Playwright MCP and say so in the note. "
    "Never drive one flow with both tools (separate browsers, no shared state). Full manual "
    "only if stuck: `agent-browser skills get core`."
)

_ready_cache: bool = False


def enabled(environ: dict[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return env.get(READY_ENV, "").strip().lower() not in ("0", "false", "off", "no")


def install_dir() -> pathlib.Path:
    return config.RUNTIME_DIR / "agent-browser" / AGENT_BROWSER_VERSION


def bin_dir() -> pathlib.Path:
    return install_dir() / "node_modules" / ".bin"


def binary_path(platform: str | None = None) -> pathlib.Path:
    name = "agent-browser.cmd" if (platform or sys.platform) == "win32" else "agent-browser"
    return bin_dir() / name


def is_ready() -> bool:
    """Installed and verified. Two stats until it turns true, then cached."""
    global _ready_cache
    if _ready_cache:
        return True
    if (install_dir() / _MARKER).is_file() and binary_path().exists():
        _ready_cache = True
    return _ready_cache


def _reset_ready_cache() -> None:
    global _ready_cache
    _ready_cache = False


def _run(argv: list[str], *, timeout: float, env: dict[str, str] | None = None) -> tuple[int, str]:
    proc = subprocess.run(
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout,
        check=False,
        env=env,
        creationflags=SUBPROCESS_NO_WINDOW,
    )
    return proc.returncode, (proc.stdout or b"").decode("utf-8", "replace")


def ensure_installed() -> tuple[bool, str]:
    """Install the pinned version if it is not there. Blocking — call off the
    Qt thread. Returns (ready, message) and never raises."""
    if not enabled():
        return False, f"disabled ({READY_ENV}=0)"
    if is_ready():
        return True, "already installed"
    npm = shutil.which("npm")
    if npm is None:
        return False, "npm not found on PATH"
    target = install_dir()
    try:
        target.mkdir(parents=True, exist_ok=True)
        code, out = _run(
            [
                npm,
                "install",
                "--prefix",
                str(target),
                "--save-exact",
                "--no-audit",
                "--no-fund",
                f"agent-browser@{AGENT_BROWSER_VERSION}",
            ],
            timeout=_INSTALL_TIMEOUT_S,
        )
        if code != 0:
            return False, f"npm install exited {code}: {out.strip()[-300:]}"
        binary = binary_path()
        if not binary.exists():
            return False, f"npm install left no launcher at {binary}"
        # Also the step that links the native binary when npm skipped the
        # package's install script.
        code, out = _run([str(binary), "--version"], timeout=60)
        if code != 0 or AGENT_BROWSER_VERSION not in out:
            return False, f"version check failed (exit {code}): {out.strip()[-200:]}"
        (target / _MARKER).write_text(AGENT_BROWSER_VERSION + "\n", encoding="utf-8")
    except subprocess.TimeoutExpired:
        return False, "install timed out"
    except Exception as exc:
        return False, f"install failed: {exc!r}"
    return is_ready(), "installed"


def warm_agent_browser(on_done=None) -> None:
    """Kick `ensure_installed` on a daemon thread at cockpit boot.

    Same TAKKUB_SKIP_MCP_WARM guard as `shared_dev_tools.warm_browser_mcps`:
    every Orchestrator() construction reaches this, and a test run must never
    start a real npm install."""
    if os.environ.get("TAKKUB_SKIP_MCP_WARM", "").strip() not in ("", "0"):
        return

    def _work() -> None:
        ok, msg = ensure_installed()
        if ok:
            _log.debug("agent-browser: %s", msg)
        else:
            _log.warning("agent-browser not available (%s) — panes use the Playwright MCP", msg)
        if on_done is not None:
            try:
                on_done(ok, msg)
            except Exception:
                pass

    threading.Thread(target=_work, name="warm-agent-browser", daemon=True).start()


def session_name(project_ns: str | None, role_name: str) -> str:
    """One session per pane: `qa#2` in project `shop` → `shop-qa-2`.
    agent-browser accepts letters, digits, hyphens and underscores only."""
    raw = f"{project_ns or 'default'}-{role_name}"
    return re.sub(r"[^\w-]+", "-", raw).strip("-") or "default"


def namespace() -> str:
    """Per cockpit instance, so a dev and a prod cockpit on one machine never
    reach each other's daemons."""
    digest = hashlib.sha1(str(config.DATA_HOME).encode("utf-8")).hexdigest()[:8]
    return f"takkub-{digest}"


def pane_namespace(project_ns: str | None, role_name: str) -> str:
    """One namespace per pane (#1079). A pane may add `--session <name>` for a
    second signed-in user; with a namespace shared by the whole cockpit those
    extra sessions could not be told apart from another pane's, so they were
    never closed at task end and two panes using the same name shared a
    browser. Hashed, so the daemon's socket path stays short on macOS."""
    raw = f"{config.DATA_HOME}|{session_name(project_ns, role_name)}"
    return "takkub-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def apply_env(env: dict[str, str], base_role: str, role_name: str, project_ns: str | None) -> None:
    """Hand a browser-role pane (or the Lead) the installed tool. No-op for
    every other role and whenever the tool is not ready — an unset
    TAKKUB_AGENT_BROWSER is what tells the pane to stay on the Playwright MCP."""
    env.pop(READY_ENV, None)
    if base_role not in _ENV_ROLES or not enabled() or not is_ready():
        return
    from .browser_chrome import find_chrome_executable

    chrome = find_chrome_executable(env=env) or find_chrome_executable()
    if not chrome:
        # No Chrome on this machine: agent-browser would need its own 205 MB
        # download. Leave the pane on the Playwright MCP.
        return
    env["PATH"] = str(bin_dir()) + os.pathsep + env.get("PATH", "")
    env["AGENT_BROWSER_EXECUTABLE_PATH"] = chrome
    env["AGENT_BROWSER_SESSION"] = session_name(project_ns, role_name)
    env["AGENT_BROWSER_NAMESPACE"] = pane_namespace(project_ns, role_name)
    env["AGENT_BROWSER_IDLE_TIMEOUT_MS"] = _IDLE_TIMEOUT_MS
    artifacts = env.get("TAKKUB_ARTIFACTS_DIR", "").strip()
    if artifacts:
        env["AGENT_BROWSER_SCREENSHOT_DIR"] = str(pathlib.Path(artifacts) / "screenshots")
    env[READY_ENV] = "1"


def close_session(project_ns: str | None, role_name: str) -> bool:
    """Close every agent-browser session this pane has open — its own and any
    `--session <name>` it added (#1079). Blocking (short subprocesses) — call
    off the Qt thread. Never raises."""
    if not enabled() or not is_ready():
        return False
    env = dict(os.environ)
    env["AGENT_BROWSER_SESSION"] = session_name(project_ns, role_name)
    env["AGENT_BROWSER_NAMESPACE"] = pane_namespace(project_ns, role_name)
    try:
        # `session list` first: `close` with nothing open would start a
        # daemon just to stop it.
        code, out = _run([str(binary_path()), "session", "list"], timeout=_CLOSE_TIMEOUT_S, env=env)
        if code != 0 or "Active sessions" not in out:
            return False
        code, _ = _run(
            [str(binary_path()), "close", "--all"], timeout=_CLOSE_ALL_TIMEOUT_S, env=env
        )
        return code == 0
    except Exception:
        return False
