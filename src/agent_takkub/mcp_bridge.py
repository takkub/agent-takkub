"""Per-provider MCP injection adapter (issue #100).

Single source of truth for translating the cockpit's role-based MCP
policy (`pane_tools_policy.py` + `shared_dev_tools.py`'s
`runtime/shared-mcp.json`) into each provider's own wire format.
`spawn_engine.py` calls `mcp_argv_for_provider()` once per provider
branch instead of hand-rolling the claude-only logic that used to live
there — dispatch is driven by `ProviderSpec.mcp_adapter_variant`
(`provider_spec.py`), matching what phase 0 documented but never wired.

Every variant resolves the SAME role→server set as claude's
`--mcp-config` branch already did (`shared_dev_tools.
browser_profile_mcp_config_path` — role allowlist + per-pane browser
profile isolation for playwright/chrome-devtools), then translates it
to that provider's own injection surface:

  - ``"strict"`` (claude): unchanged — `--mcp-config <path>
    --strict-mcp-config`. Byte-identical to the pre-#100 inline code.
  - ``"session_override"`` (codex): codex has native per-session `-c
    mcp_servers.<name>.<key>=<toml-value>` dotted overrides (confirmed
    against the real `codex-cli 0.144.1` binary 2026-07-11 — see
    docs/reviews/2026-07-11-100-mcp-bridge.md). Never touches
    `~/.codex/config.toml` (verified: `-c` overrides are request-scoped,
    not persisted). Every role with an explicit cockpit MCP policy — empty
    *or* non-empty (e.g. a graft-only allowlist) — is deny-by-default: the
    bridge always emits `_CODEX_DISABLE_ALL_MCP_ARGV` (`-c mcp_servers={}
    -c features.plugins=false`) first. Re-verified 2026-08-05 against real
    codex-cli binaries at 0.144.1, 0.145.0, AND 0.146.0 (Windows): a bare
    `-c mcp_servers.<name>.*` PARTIAL override with no `mcp_servers={}`
    prefix merges with codex's own inherited config (`~/.codex/config.toml`,
    project config) rather than replacing it — the original #121 finding —
    but `-c mcp_servers={}` itself fully clears the whole table on all
    three versions, and it STAYS cleared through any partial overrides
    layered on after it (only the explicitly-named servers show up; the
    inherited ones do not come back). That makes the disable-all prefix a
    complete deny-by-default on its own, on every version tested — not
    something that depends on also resolving and disabling each inherited
    name one by one. Because untested older/newer codex builds could
    still behave like the original #121 finding — confirmed 2026-08-22 for
    codex-cli 0.149.0, see #352 — `_codex_mcp_argv` keeps that per-name
    resolve-and-disable as defense-in-depth gated by
    `_CODEX_RESOLVE_SAFE_MIN_VERSION`/`_CODEX_RESOLVE_SAFE_MAX_VERSION`:
    codex-cli strictly WITHIN that closed, empirically-verified window
    skips the resolve subprocess entirely (and can never hard-abort a spawn
    over it); anything older, newer, or whose version can't be parsed,
    keeps the original conservative behaviour (resolve codex's live MCP
    name list via `mcp list --json`, hard-abort the spawn if that fails —
    see `McpResolutionError`). A role with NO cockpit MCP policy at all
    (`role_mcp_allowlist` returns `None`) stays untouched passthrough, same
    as always.
  - ``"plugin_import"`` (gemini/agy): no argv. Since #978 the role's
    allowed USER MCPs are merged into agy's machine-wide
    ``~/.gemini/config/mcp_config.json`` at spawn (`agy_mcp_sync.py` —
    ownership-tracked; cockpit-managed MCPs are never pushed). History of
    why nothing is session-scoped: `agy` genuinely
    CAN bridge MCP servers from a Claude-style plugin's `.mcp.json` via
    `agy plugin import <path>` (proven empirically against the real
    `agy 1.1.1` binary), but the staged result lands in
    `~/.gemini/config/plugins/<name>/` — a GLOBAL, machine-wide
    registry with no per-session/per-cwd scoping. Auto-driving that at
    every spawn would (a) leak cockpit-controlled MCP servers into the
    user's own non-cockpit `agy` sessions, and (b) have two different
    roles mapped to agy in the same project clobber each other's
    imported set (worse than the already-documented one-AGENTS.md-per-
    cwd race, since this isn't even per-cwd). Left as a graceful no-op
    until `agy` grows a session-scoped MCP mechanism.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import pathlib
import re
import shutil
import subprocess
import threading
import tomllib
from pathlib import Path

from ._win_console import SUBPROCESS_NO_WINDOW

_log = logging.getLogger(__name__)

# codex's `mcp_servers.<name>.*` schema (per `codex mcp add --help` /
# `codex mcp list --json` transport shape): only these keys are
# meaningful for a stdio server. Our shared JSON config's `"type"` key
# (used to disambiguate stdio vs http for OUR own tooling) has no codex
# equivalent — stdio is implied by `command` being present — so it's
# dropped rather than forwarded as an override codex doesn't recognize.
#
# `startup_timeout_sec`/`tool_timeout_sec` (#351): every server the cockpit
# injects lands here from `runtime/shared-mcp.json`, which never sets these
# — so before this fix codex fell through to its own short built-in default
# for EVERY cockpit-injected server, regardless of how slow that server's
# cold start actually is (measured: a cold `npx` MCP server can take
# 30-300s+ to answer `initialize`, see `_codex_resolved_mcp_names`'s
# docstring and issue #351's `delivery_boot_timeout_failed` evidence).
# `tool_timeout_sec` is forwarded when the server config sets it explicitly
# but gets no synthesized default — unlike startup, there is no measured
# case of codex's own tool-call default being too short, so inventing one
# would just risk masking a genuinely hung tool call.
_CODEX_SERVER_KEYS = ("command", "args", "env", "startup_timeout_sec", "tool_timeout_sec")

# #897: remote servers in the shared config use Claude's `{"type": "http",
# "url", "headers"}` shape. codex's streamable-HTTP equivalent is `url` +
# `http_headers` (verified on codex-cli 0.163.0 via `mcp list --json`).
# Emitting only the synthesized `startup_timeout_sec` for such a server left
# codex with an entry that has neither `command` nor `url` → "invalid
# transport" and exit 1 at boot, crash-looping the pane.
_CODEX_HTTP_SERVER_KEYS = (
    ("url", "url"),
    ("headers", "http_headers"),
    ("startup_timeout_sec", "startup_timeout_sec"),
    ("tool_timeout_sec", "tool_timeout_sec"),
)

# Applied only when a cockpit-injected server config omits
# `startup_timeout_sec` entirely (see `_CODEX_SERVER_KEYS` comment above).
# 120s matches the value the #351 workaround verified against the real
# 0.149.0 binary (base `CODEX_HOME/config.toml` value, confirmed surviving
# alongside a session-scoped `command`/`args` override).
_CODEX_DEFAULT_STARTUP_TIMEOUT_SEC = 120
_TOML_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_CODEX_DISABLE_ALL_MCP_ARGV = [
    "-c",
    "mcp_servers={}",
    "-c",
    "features.plugins=false",
]

# Oldest/newest codex-cli build empirically confirmed (2026-08-05, real
# binaries, not guessed) to fully clear `mcp_servers` from
# `-c mcp_servers={}` alone — see the module docstring's session_override
# bullet. codex-cli WITHIN this closed window skips `_codex_resolved_mcp_names`
# entirely: the disable-all prefix is already sufficient, so there is
# nothing left to resolve and nothing that can hard-abort the spawn.
# Anything older, newer, or a version string we can't parse, falls back to
# the pre-existing resolve-and-hard-abort path — we have not tested every
# codex build that has ever shipped, only these three (0.144.1, 0.145.0,
# 0.146.0), so this stays a conservative closed range rather than an
# open-ended "0.144.1 and up is safe forever" assumption.
#
# #352: that open-ended floor was exactly the bug — codex-cli 0.149.0
# (untested, above the 0.146.0 ceiling) silently kept skipping the resolve
# step, and on that real binary the disable-all prefix does NOT fully deny
# inherited servers: confirmed 2026-08-22 not just via `mcp list --json`
# (which reporter #352 already flagged as merely diagnostic) but via a live
# `codex exec` session's own `codex.conversation_starts` OpenTelemetry event
# — `mcp_servers="codex_apps, graft, graft2"` / `mcp_server_count=3` for a
# session whose ONLY override was a graft-only allowlist on top of
# `-c mcp_servers={}`. An inherited `graft2` (standing in for an
# out-of-allowlist server) genuinely loaded into the live MCP manager, not
# just into the `mcp list` diagnostic. A max ceiling stops a future unknown
# version from getting the same silent pass.
_CODEX_RESOLVE_SAFE_MIN_VERSION = (0, 144, 1)
_CODEX_RESOLVE_SAFE_MAX_VERSION = (0, 146, 0)
_CODEX_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


class McpResolutionError(RuntimeError):
    """Raised when the "session_override" (codex) adapter can't safely
    resolve which MCP servers to deny.

    Only reachable for a codex-cli outside the closed
    `_CODEX_RESOLVE_SAFE_MIN_VERSION`..`_CODEX_RESOLVE_SAFE_MAX_VERSION`
    window (or one whose version we couldn't parse): the disable-all prefix
    already covers every verified codex build on its own (module docstring),
    so `_codex_mcp_argv` skips this resolve step — and this error — entirely
    for those. For the older/newer/unverified path, deny-by-default falls
    back to depending on the full inherited name list being known — an
    incomplete or failed resolution there would silently under-deny, handing
    the pane whatever MCPs happen to be in `~/.codex/config.toml`. So this is
    not a degrade-and-continue error: callers (`spawn_engine.py`) must treat
    it as fatal to the spawn attempt, not log-and-proceed like the
    surrounding context-rendering `except Exception` blocks do.
    """


_codex_mcp_names_cache: dict[tuple, list[str]] = {}

# Single-flight for the `mcp list` / `--version` subprocesses: a spawn that
# lands while `prewarm_codex_mcp_resolution`'s background thread is already
# resolving the same key waits for that result instead of paying a second
# subprocess on the Qt main thread (#732).
_codex_resolve_lock = threading.Lock()

# Top-level config.toml tables codex itself rewrites during normal use —
# `[projects.'<dir>'] trust_level` every time a pane opens a new worktree,
# `[tui]`/`[notice]` NUX counters on every launch — and that have no say in
# which MCP servers `mcp list` reports. #732: keying the names cache on the
# file's raw mtime meant every one of those rewrites invalidated it, so the
# (1-6s) `codex mcp list` subprocess re-ran on the Qt main thread for nearly
# every codex spawn. `projects` only matters when a project-local
# `.codex/config.toml` exists (trust gates whether codex loads it), which
# `_codex_config_fingerprint` handles by keying on the whole file then.
_CODEX_MCP_IRRELEVANT_TOP_KEYS = frozenset({"projects", "tui", "notice"})

# (path, mtime_ns, size) -> digest, so an unchanged file is only stat'd, not
# re-read and re-parsed, on every spawn.
_codex_file_digest_cache: dict[tuple[str, int, int, bool], str | None] = {}


def invalidate_codex_mcp_names_cache() -> None:
    """Clear cached codex resolved MCP server names."""
    _codex_mcp_names_cache.clear()
    _codex_file_digest_cache.clear()


def _codex_file_digest(path: Path, *, mcp_only: bool) -> str | None:
    """Digest of the parts of a codex config.toml that can change `mcp list`.

    *mcp_only* drops `_CODEX_MCP_IRRELEVANT_TOP_KEYS` before hashing; an
    unparseable file falls back to hashing its raw bytes (conservative: any
    edit invalidates). `None` when the file doesn't exist/can't be read.
    """
    try:
        st = path.stat()
    except OSError:
        return None
    memo_key = (str(path), st.st_mtime_ns, st.st_size, mcp_only)
    if memo_key in _codex_file_digest_cache:
        return _codex_file_digest_cache[memo_key]
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    payload = raw
    if mcp_only:
        try:
            data = tomllib.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError):
            data = None
        if isinstance(data, dict):
            relevant = {k: v for k, v in data.items() if k not in _CODEX_MCP_IRRELEVANT_TOP_KEYS}
            payload = json.dumps(relevant, sort_keys=True, default=str).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    _codex_file_digest_cache[memo_key] = digest
    return digest


def _codex_config_fingerprint(env: dict[str, str], cwd: str) -> tuple:
    """Cache-key component for everything config-side that feeds `mcp list`.

    Global config (`$CODEX_HOME/config.toml`, else `~/.codex/config.toml`)
    contributes only its MCP-relevant content. Project-local
    `.codex/config.toml` files from *cwd* up to the filesystem root
    contribute their full content — and, when any exist, the global file is
    keyed in full too, since its `[projects]` trust entries decide whether
    codex loads them. Deliberately NOT keyed on *cwd* itself: two worktrees
    with no local codex config resolve identically, so a fan-out of codex
    panes across worktrees shares one resolve (#732).
    """
    home = env.get("CODEX_HOME")
    g_path = (Path(home) if home else Path.home() / ".codex") / "config.toml"
    locals_: list[tuple[str, str]] = []
    try:
        start = Path(cwd).resolve()
    except OSError:
        start = Path(cwd)
    # Codex looks for project `.codex/config.toml` layers from cwd up to the
    # project root (first ancestor with `.git`); outside a repo, cwd only.
    # Walking past the root would pick up e.g. `~/.codex/config.toml` for any
    # cwd under $HOME when CODEX_HOME is isolated elsewhere, and re-key on
    # every unrelated write to it.
    chain: list[Path] = [start]
    for d in (start, *start.parents):
        if d != start:
            chain.append(d)
        if (d / ".git").exists():
            break
    else:
        chain = [start]
    for d in chain:
        l_path = d / ".codex" / "config.toml"
        if l_path == g_path:
            continue
        digest = _codex_file_digest(l_path, mcp_only=False)
        if digest is not None:
            locals_.append((str(l_path), digest))
    global_digest = _codex_file_digest(g_path, mcp_only=not locals_)
    return (str(g_path), global_digest, tuple(locals_))


def _codex_bin_key(provider_bin: str) -> tuple[str, float | None]:
    resolved = shutil.which(provider_bin) or provider_bin
    try:
        return (provider_bin, os.stat(resolved).st_mtime)
    except OSError:
        return (provider_bin, None)


def _codex_resolved_mcp_names(provider_bin: str, cwd: str, env: dict[str, str]) -> list[str]:
    """Ask Codex for config-defined MCP names without loading plugin MCPs.

    Cached per binary (path + mtime) and MCP-relevant config content — see
    `_codex_config_fingerprint` — so repeated spawns do not run
    subprocess.run on the Qt main thread (#732).
    """
    cache_key = (*_codex_bin_key(provider_bin), _codex_config_fingerprint(env, cwd))
    if cache_key in _codex_mcp_names_cache:
        return list(_codex_mcp_names_cache[cache_key])

    with _codex_resolve_lock:
        if cache_key in _codex_mcp_names_cache:
            return list(_codex_mcp_names_cache[cache_key])
        # #1116: one 5 s try failed six times in two minutes on a loaded Mac
        # and the Lead never opened. A slow `codex` gets one longer second
        # try; the error names the kind of failure (never config content).
        servers = None
        why = "codex printed no server list"
        cause: Exception | None = None
        for timeout_s in (5, 12):
            try:
                result = subprocess.run(
                    [provider_bin, "-c", "features.plugins=false", "mcp", "list", "--json"],
                    cwd=cwd,
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_s,
                    check=True,
                    creationflags=SUBPROCESS_NO_WINDOW,
                )
                servers = json.loads(result.stdout)
                break
            except subprocess.TimeoutExpired as exc:
                why, cause = f"timed out after {timeout_s}s", exc
            except subprocess.CalledProcessError as exc:
                why, cause = f"codex exited {exc.returncode}", exc
                break
            except (OSError, subprocess.SubprocessError) as exc:
                why, cause = f"could not run codex ({type(exc).__name__})", exc
                break
            except json.JSONDecodeError as exc:
                why, cause = "codex printed non-JSON output", exc
                break
        if servers is None:
            raise McpResolutionError(
                f"could not resolve inherited Codex MCP servers: {why}"
            ) from cause
        if not isinstance(servers, list):
            raise McpResolutionError("Codex MCP list returned a non-list payload")
        names = [server.get("name") for server in servers if isinstance(server, dict)]
        if not all(isinstance(name, str) and _TOML_BARE_KEY_RE.fullmatch(name) for name in names):
            raise McpResolutionError("Codex MCP list contained an unsupported server name")
        _codex_mcp_names_cache[cache_key] = list(names)
        return names


def _codex_cli_version(
    provider_bin: str, cwd: str, env: dict[str, str]
) -> tuple[int, int, int] | None:
    """Best-effort `codex --version` parse, e.g. ``(0, 146, 0)``.

    `None` on any failure (binary missing, timeout, unparseable output) —
    unlike `_codex_resolved_mcp_names`, this never raises: a failed/unknown
    version must fall back to the conservative resolve-and-disable path in
    `_codex_mcp_argv`, not abort the spawn. Only used to decide whether that
    path is even needed (see `_CODEX_RESOLVE_SAFE_MIN_VERSION`).

    Uncached on purpose — `_codex_cli_version_cached` (below) is the real
    entry point every caller should use; this stays the raw, always-shells-
    out primitive so tests can exercise it without the cache getting in the
    way.
    """
    try:
        result = subprocess.run(
            [provider_bin, "--version"],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=True,
            creationflags=SUBPROCESS_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = _CODEX_VERSION_RE.search(result.stdout)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


# Every codex-family pane spawn calls `_codex_cli_version` once — measured
# ~363ms on this machine, effectively all of it process-launch overhead for
# a binary that never changes version mid-session. A fan-out of N codex
# panes (parallel/shard spawn) used to pay that cost N times over. Keyed by
# `(provider_bin, mtime-of-resolved-binary)`, NOT just `provider_bin`, so a
# codex-cli upgrade in place at the SAME path (e.g. `npm update -g` between
# cockpit restarts, or an unusually long-lived cockpit session) still gets
# re-probed instead of serving a stale version forever — the mtime changes
# the moment the installer replaces the file, which is far cheaper to check
# (one `os.stat`) than re-running `--version` on every spawn regardless.
# When the binary can't be resolved/stat'd (bare name not on PATH from this
# cwd, or some other OSError), the key's mtime component is just `None` and
# caching still holds for the remainder of THIS process's life — the
# `_codex_cli_version` fallback path (missing binary) is unaffected either
# way, since a `None` in means `None` out, cached or not.
_version_cache: dict[tuple[str, float | None], tuple[int, int, int] | None] = {}


def _codex_cli_version_cached(
    provider_bin: str, cwd: str, env: dict[str, str]
) -> tuple[int, int, int] | None:
    """Cached wrapper around `_codex_cli_version` — see `_version_cache`'s
    comment for the invalidation strategy. This is what `_codex_mcp_argv`
    actually calls."""
    key = _codex_bin_key(provider_bin)
    if key not in _version_cache:
        with _codex_resolve_lock:
            if key not in _version_cache:
                _version_cache[key] = _codex_cli_version(provider_bin, cwd, env)
    return _version_cache[key]


def _codex_needs_name_resolve(version: tuple[int, int, int] | None) -> bool:
    return (
        version is None
        or version < _CODEX_RESOLVE_SAFE_MIN_VERSION
        or version > _CODEX_RESOLVE_SAFE_MAX_VERSION
    )


def prewarm_codex_mcp_resolution(
    provider_bin: str, cwd: str, env: dict[str, str]
) -> threading.Thread | None:
    """Fill the version + MCP-name caches on a daemon thread (#732).

    Both probes are subprocesses (`codex --version`, `codex mcp list`) that
    `_codex_mcp_argv` otherwise runs synchronously inside a spawn on the Qt
    main thread — measured 1-6s each on codex-cli 0.157.1. Warming them at
    cockpit boot means the first codex spawn is a cache hit. Best-effort:
    any failure is swallowed (the spawn path re-runs the probe and keeps its
    fail-closed `McpResolutionError` contract). Honors the same
    `TAKKUB_SKIP_MCP_WARM` switch as the other MCP warmers so the test suite
    never launches a real codex.
    """
    if os.environ.get("TAKKUB_SKIP_MCP_WARM", "").strip() not in ("", "0"):
        return None

    def _run() -> None:
        try:
            version = _codex_cli_version_cached(provider_bin, cwd, env)
            if _codex_needs_name_resolve(version):
                _codex_resolved_mcp_names(provider_bin, cwd, env)
        except Exception as exc:  # warm-up is best-effort
            _log.debug("prewarm_codex_mcp_resolution failed: %r", exc)

    t = threading.Thread(target=_run, name="warm-codex-mcp", daemon=True)
    t.start()
    return t


def prewarm_codex_mcp_resolution_for_boot() -> threading.Thread | None:
    """Cockpit-boot entry point for `prewarm_codex_mcp_resolution`.

    Resolves the codex binary, the active project's cwd and the pane's
    `CODEX_HOME` the same way a spawn does (`spec.custom_discovery_fn`,
    `pane_env.inject_provider_home_env`) — but all inside the daemon thread,
    since binary discovery itself can shell out. A codex that isn't
    installed is a silent no-op.
    """
    if os.environ.get("TAKKUB_SKIP_MCP_WARM", "").strip() not in ("", "0"):
        return None

    def _run() -> None:
        try:
            from .config import active_project, default_cwd_for_role
            from .pane_env import inject_provider_home_env
            from .provider_spec import PROVIDER_REGISTRY

            spec = PROVIDER_REGISTRY.get("codex")
            provider_bin = spec.custom_discovery_fn() if spec and spec.custom_discovery_fn else None
            if not provider_bin:
                return
            project, _ = active_project()
            cwd = default_cwd_for_role("codex", project=project) or os.getcwd()
            env = dict(os.environ)
            inject_provider_home_env(env, "codex", project or "")
            worker = prewarm_codex_mcp_resolution(provider_bin, cwd, env)
            if worker is not None:
                worker.join()
        except Exception as exc:  # warm-up is best-effort
            _log.debug("prewarm_codex_mcp_resolution_for_boot failed: %r", exc)

    t = threading.Thread(target=_run, name="warm-codex-mcp-boot", daemon=True)
    t.start()
    return t


def _toml_literal(value: object) -> str:
    """Render *value* as a TOML value literal for a `-c key=value` override.

    Handles exactly the shapes our MCP server configs use: strings,
    lists (of strings), and string->string dicts (inline tables). codex
    parses the value portion of `-c key=value` as TOML, falling back to
    a raw string only when TOML parsing fails — so the literal must be
    valid TOML, not just a shell-safe string.
    """
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ",".join(_toml_literal(v) for v in value) + "]"
    if isinstance(value, dict):
        if not all(isinstance(k, str) and _TOML_BARE_KEY_RE.fullmatch(k) for k in value):
            raise TypeError("mcp_bridge: invalid TOML inline-table key")
        return "{" + ",".join(f"{k}={_toml_literal(v)}" for k, v in value.items()) + "}"
    raise TypeError(f"mcp_bridge: unsupported TOML literal type {type(value)!r}")


def _role_mcp_servers(
    base_role: str, shard_idx: int | None, project_ns: str, cwd: str | None = None
) -> dict[str, dict]:
    """Resolve the role's effective MCP server set as a plain dict.

    Delegates entirely to `shared_dev_tools.browser_profile_mcp_config_path`
    — the same role-allowlist + browser-profile-isolation + per-pane graft
    `--dir` resolution claude's injection already used — so every provider
    agrees on "what MCPs does this role get" from one place. *cwd* (the
    pane's own working directory) is what lets graft's `--dir` point at the
    right externalized graph store (#146 follow-up); omitting it just means
    graft's args stay untemplated. Returns `{}` on no policy, no master
    config yet, or any read error (never raises — MCP injection is a
    nice-to-have, not a spawn-blocking dependency).
    """
    try:
        from .shared_dev_tools import browser_profile_mcp_config_path

        cfg_path = browser_profile_mcp_config_path(base_role, shard_idx, project_ns, cwd)
    except Exception:
        return {}
    if not cfg_path:
        return {}
    try:
        data = json.loads(pathlib.Path(cfg_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    servers = data.get("mcpServers")
    return servers if isinstance(servers, dict) else {}


def _claude_mcp_argv(
    base_role: str, shard_idx: int | None, project_ns: str, cwd: str | None = None
) -> list[str]:
    """`--mcp-config <path> --strict-mcp-config`, or `[]` if the role has
    no MCPs — byte-identical to the pre-#100 inline spawn_engine.py code
    (aside from now threading *cwd* through for graft's per-pane `--dir`)."""
    try:
        from .shared_dev_tools import browser_profile_mcp_config_path

        cfg_path = browser_profile_mcp_config_path(base_role, shard_idx, project_ns, cwd)
    except Exception:
        cfg_path = None
    if not cfg_path:
        return []
    return ["--mcp-config", cfg_path, "--strict-mcp-config"]


def _codex_mcp_argv(
    base_role: str,
    shard_idx: int | None,
    project_ns: str,
    *,
    provider_bin: str | None,
    cwd: str | None,
    env: dict[str, str] | None,
) -> list[str]:
    """`-c mcp_servers.<name>.<key>=<toml>` per server, per allowed key.

    Session-scoped: these argv tokens only affect the one codex process
    they're passed to. Never reads or writes `~/.codex/config.toml`.
    """
    from .shared_dev_tools import role_mcp_allowlist

    servers = _role_mcp_servers(base_role, shard_idx, project_ns, cwd)
    argv: list[str] = []

    # `role_mcp_allowlist` returning None means "no cockpit MCP policy for
    # this role at all" — legacy passthrough, additive-only, never touch
    # what codex already has configured. Any other result (including an
    # EXPLICIT empty frozenset) means the cockpit has an opinion about this
    # role's MCPs, so it must be deny-by-default: a non-empty role allowlist
    # (e.g. graft-only) is just as much a leak risk as an empty one if we
    # only inject the role's own servers — a bare partial `-c
    # mcp_servers.<name>.*` override merges with codex's lower-precedence
    # user/project config rather than replacing it, so anything already in
    # `~/.codex/config.toml` would otherwise still be reachable. The
    # disable-all prefix below closes that on its own (module docstring)
    # — resolving the live inherited name list and disabling each one is
    # extra defense-in-depth for codex builds we haven't verified, so it
    # only runs there (see `_CODEX_RESOLVE_SAFE_MIN_VERSION`).
    if role_mcp_allowlist(base_role) is not None:
        argv.extend(_CODEX_DISABLE_ALL_MCP_ARGV)
        _bin = provider_bin or "codex"
        _cwd = cwd or os.getcwd()
        _env = env or os.environ.copy()
        version = _codex_cli_version_cached(_bin, _cwd, _env)
        if _codex_needs_name_resolve(version):
            names = _codex_resolved_mcp_names(_bin, _cwd, _env)
            for name in names:
                if name not in servers:
                    argv.extend(["-c", f"mcp_servers.{name}.enabled=false"])

    from .pane_tools_policy import _validate_name

    for name, cfg in servers.items():
        if not isinstance(name, str) or not _validate_name(name):
            _log.warning("mcp_bridge: skipping invalid MCP name for codex: %r", name)
            continue
        if not isinstance(cfg, dict):
            continue
        if "command" in cfg:
            pairs = [(k, k) for k in _CODEX_SERVER_KEYS]
        elif cfg.get("type", "http") == "http" and "url" in cfg:
            pairs = _CODEX_HTTP_SERVER_KEYS
        else:
            # SSE / unknown transport: codex has no equivalent, and a bare
            # entry aborts the whole codex boot (#897) — leave it out.
            _log.warning("mcp_bridge: skipping MCP %r for codex (unsupported transport)", name)
            continue
        for src_key, key in pairs:
            if src_key in cfg:
                value = cfg[src_key]
            elif key == "startup_timeout_sec":
                value = _CODEX_DEFAULT_STARTUP_TIMEOUT_SEC
            else:
                continue
            try:
                literal = _toml_literal(value)
            except TypeError:
                _log.warning("mcp_bridge: skipping unencodable %s.%s for codex", name, key)
                continue
            argv.extend(["-c", f"mcp_servers.{name}.{key}={literal}"])
    return argv


def mcp_argv_for_provider(
    provider_name: str,
    base_role: str,
    shard_idx: int | None,
    project_ns: str,
    *,
    provider_bin: str | None = None,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
) -> list[str]:
    """Extra argv tokens to append for *provider_name*'s MCP injection.

    Dispatches on `PROVIDER_REGISTRY[provider_name].mcp_adapter_variant`
    so the decision of which bridge a provider gets is driven by its
    `ProviderSpec`, not a hardcoded if/else per provider. Returns `[]`
    for any variant with no session-scoped bridge (`"plugin_import"`,
    `"none"`, unknown) — a safe no-op, never raises for those.

    The `"strict"` (claude) and `"session_override"` (codex) variants are
    NOT no-ops: `"session_override"` shells out to the codex binary to
    resolve its deny-by-default list and raises `McpResolutionError` if
    that resolution fails (subprocess error, timeout, malformed output)
    — see `McpResolutionError`'s docstring for why this must be fatal
    rather than degrade-and-continue. Callers spawning a codex-family
    pane must let that propagate to a spawn-abort, not swallow it.
    """
    from .provider_spec import PROVIDER_REGISTRY

    spec = PROVIDER_REGISTRY.get(provider_name)
    if spec is None:
        return []
    variant = spec.mcp_adapter_variant
    if variant == "strict":
        return _claude_mcp_argv(base_role, shard_idx, project_ns, cwd)
    if variant == "session_override":
        return _codex_mcp_argv(
            base_role,
            shard_idx,
            project_ns,
            provider_bin=provider_bin,
            cwd=cwd,
            env=env,
        )
    if variant == "plugin_import":
        # #978: agy has no session-scoped MCP flag, so the role's allowed
        # user MCPs are merged into agy's machine-wide mcp_config.json
        # (ownership-tracked, never touching the user's own entries).
        from .agy_mcp_sync import sync_role_to_agy

        summary = sync_role_to_agy(base_role)
        if any(summary.get(k) for k in ("added", "updated", "removed")):
            _log.info("agy mcp sync for %s: %s", base_role, summary)
        for key in ("skipped_user", "unconvertible"):
            if summary.get(key):
                _log.warning("agy mcp sync for %s: %s %s", base_role, key, summary[key])
        if summary.get("error"):
            _log.warning("agy mcp sync for %s: %s", base_role, summary["error"])
        return []
    # "none" (opencode/cursor) — documented no-op, see module docstring.
    return []


def describe_mcp_handshake(provider_name: str, mcp_argv: list[str]) -> dict:
    """Summarize *mcp_argv* for the `mcp_handshake_argv` spawn-time log event
    (#304 point 2): whether an MCP config actually made it into this pane's
    argv, the config path (claude), and the server names it grants — read
    straight back off the argv/config file the pane is ABOUT to be launched
    with, not a live connection probe (the cockpit has no visibility into
    whether the provider binary actually connects — see docs/audit/2026-08-
    04-issue-146-playwright-shards.md). Never raises: a malformed/missing
    config degrades to an empty/False summary rather than failing the spawn
    the caller is mid-way through.

    ``"strict"`` (claude) argv is ``["--mcp-config", <path>,
    "--strict-mcp-config"]`` — the path is right there. ``"session_override"``
    (codex) has no on-disk config to point at; server names are recovered
    from the ``-c mcp_servers.<name>.*`` tokens themselves.
    """
    if provider_name == "claude":
        if "--mcp-config" not in mcp_argv:
            return {"has_mcp_config": False, "mcp_config_path": None, "server_names": []}
        cfg_path = mcp_argv[mcp_argv.index("--mcp-config") + 1]
        server_names: list[str] = []
        try:
            # #665: stat-validated cache — this runs on the Qt main thread at
            # every spawn and the raw read_text was captured blocking 891 ms
            # on a wedged disk.
            from .cached_read import read_cached

            data = read_cached(pathlib.Path(cfg_path), json.loads, missing=None)
            servers = data.get("mcpServers") if isinstance(data, dict) else None
            if isinstance(servers, dict):
                server_names = sorted(servers)
        except (OSError, json.JSONDecodeError, IndexError):
            pass
        return {
            "has_mcp_config": True,
            "mcp_config_path": cfg_path,
            "server_names": server_names,
        }
    if provider_name == "codex":
        names: set[str] = set()
        for tok in mcp_argv:
            match = re.match(r"mcp_servers\.([A-Za-z0-9_-]+)\.", tok)
            if match:
                names.add(match.group(1))
        return {
            "has_mcp_config": bool(names),
            "mcp_config_path": None,
            "server_names": sorted(names),
        }
    return {"has_mcp_config": bool(mcp_argv), "mcp_config_path": None, "server_names": []}
