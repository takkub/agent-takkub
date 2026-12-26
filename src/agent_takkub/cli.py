"""`takkub` CLI — agent-side client that talks to the orchestrator over TCP.

Usage from inside an agent pane (Claude running with TAKKUB_ROLE env set):

  takkub assign --role backend --cwd C:/x/api "task..."
  takkub send --to backend "msg"
  takkub spawn --role frontend
  takkub close --role frontend
  takkub list
  takkub done [note]
  takkub subagent-done --role reviewer [note]

Output is human readable on stdout. Exit 0 on success, 1 on error.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import re
import socket
import sys
import time
from pathlib import Path

from . import config
from .config import read_port
from .orchestrator_text import _clean_progress_line, _human_duration

# Commands that orchestrate the cockpit (spawn/route/close panes). Only the
# Lead pane is allowed to invoke these; teammates must work on their assigned
# task and coordinate via `send` / `done`. The gate is enforced in `main()`
# based on the TAKKUB_ROLE env var that the orchestrator injects per pane.
LEAD_ONLY_COMMANDS = frozenset(
    {
        "spawn",
        "assign",
        "e2e",
        "subagent-done",
        "close",
        "close-all",
        "kill",  # #430: kill processes under ANOTHER pane — Lead's call, audited
        "submit",  # #819: press Enter on another pane's stuck composer draft
        "service-stop",  # #429: stopping a detached service is Lead's call too
        "end-session",
        "harvest",
        "release",
        "pipeline",
        "provision",
        "migrate-skills",
        "goal",
        "worktree",
        "prune",
        "secrets",
        "restart",
        "inbox",  # reads other panes' report bodies — see cli_server._LEAD_ONLY_CMDS (#231)
        "wait",  # blocks on other panes' delivery pipeline — same rationale as inbox (#242)
        # machine-level npm installs — a teammate pane must never mutate the
        # host toolchain mid-task; Lead/terminal decides when to add a CLI.
        "provider",
        # #367 Remote Reports: publishing/revoking a share link is Lead's
        # call (same reasoning as harvest/goal above) — enforced here, not
        # server-side, since `cmd_report` never talks to cli_server (see its
        # docstring).
        "report",
        "tail",  # reads recent transcript output of other panes — #541
        "lead-edits",  # inspect / reset lead direct-edit counters — #585 round 4
        "backlog",  # #684: project backlog is Lead/owner's planning surface
        "eval",  # runs stored commands — Lead/terminal decides when
    }
)

# #242: `takkub wait` always carries a bounded timeout — never an unbounded
# block. No explicit --timeout uses the default; either way the value is
# clamped into this range before being sent to the server.
#
# #253 lowered the ceiling from 7200s (2h) to 1800s (30 min). The original
# incident (`wait --role qa --timeout 3000` sitting blind for 9 minutes while
# devops's done report queued behind it) is now mostly closed by
# `poll_wait`'s "interrupt" wake — a FAILED/blocking report from a role
# OUTSIDE the watched set ends the wait immediately instead of waiting out
# the timeout. But a 2h ceiling was still a foot-gun on top of that fix: a
# PLAIN done notice from an unwatched role deliberately does NOT interrupt
# (routine parallel-fan-out noise, see `_pending_notice_outside`), so a Lead
# that watches a slow role while several fast ones report clean could still
# go silent for up to the full ceiling with nothing forcing it to look
# around. 30 min matches the pre-existing default (a `wait` that would have
# run longer than that already needed to be re-issued under the old rules
# too) and forces Lead back into the loop periodically on a genuinely long
# task instead of treating `wait` as a multi-hour park.
_WAIT_DEFAULT_TIMEOUT_S = 1800.0  # 30 min
_WAIT_MIN_TIMEOUT_S = 5.0
_WAIT_MAX_TIMEOUT_S = 1800.0  # 30 min hard ceiling (#253 — was 7200s/2h)
_WAIT_POLL_INTERVAL_S = 4.0
# #431: a `takkub wait` that ends on an orchestrator-side error (timeout /
# lost registration) exits 2, distinct from 1 = "roles still pending", so a
# Lead running it in the background can tell "pane not done" from "wait
# itself broke" without parsing the text.
_WAIT_EXIT_ERROR = 2
# #431: the cockpit's main thread stalls for >15s during `git worktree`
# merges/cleans on a big repo (`main_thread_stall duration_ms=16625` seen
# live) — one bridge timeout mid-wait is transient, not a dead cockpit, so
# the wait retries a few times before giving up.
_WAIT_BRIDGE_RETRIES = 3
_WAIT_BRIDGE_RETRY_SLEEP_S = 3.0
# Mirrors `lead_wait._GONE_NEVER_SPAWNED` (pinned by tests/test_lead_wait.py)
# — cli.py must stay free of the orchestrator import.
_WAIT_GONE_NEVER_SPAWNED = "ไม่เคยถูก spawn"


def _split_role_args(raw: list[str] | None) -> list[str]:
    """`--role a --role b` and `--role a,b,c` both mean three roles (#428
    bug 2: the comma form used to be one literal role name that resolved
    "gone" and reported success)."""
    out: list[str] = []
    for item in raw or []:
        for part in str(item).split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


def _severity_alias(raw: str) -> str:
    """#643: accept the spellings people actually type for `--severity`.
    `medium` (and `m`) mean `med`; everything else is passed through for
    argparse's own `choices` error, which is already clear."""
    value = (raw or "").strip().lower()
    return {"medium": "med", "m": "med", "l": "low", "h": "high"}.get(value, value)


def _warn_deprecated_role(raw: str | list[str] | None) -> None:
    """Compatibility hook: QA and Critic are supported independent roles."""


def _request_with_retry(payload: dict) -> dict:
    """`_request` that rides out a transient orchestrator bridge timeout
    (#431). Only the timeout shape is retried — a real error answer from
    the server comes back on the first try like before."""
    resp = _request(dict(payload))
    tries = 0
    while (
        not resp.get("ok")
        and "timed out waiting for orchestrator response" in str(resp.get("msg") or "")
        and tries < _WAIT_BRIDGE_RETRIES
    ):
        tries += 1
        print(
            f"[wait] orchestrator ไม่ตอบใน {_RESPONSE_TIMEOUT_S:.0f}s (main thread ติด I/O ชั่วคราว?) "
            f"— retry {tries}/{_WAIT_BRIDGE_RETRIES}"
        )
        time.sleep(_WAIT_BRIDGE_RETRY_SLEEP_S)
        resp = _request(dict(payload))
    return resp


_WAIT_POLL_MAX_INTERVAL_S = 15.0
# #249 item 4: print a heartbeat line at least this often while roles are
# still pending, so an external observer (or the Lead session that spawned
# `takkub wait` as a background shell) can tell "still waiting" apart from
# "hung" without needing to cross-reference `takkub list`. A role resolving
# also prints immediately, independent of this interval.
_WAIT_HEARTBEAT_INTERVAL_S = 30.0

# Commands intended only for teammate panes. Lead summarises inline and never
# needs to call done on itself — blocking this prevents Lead from accidentally
# scheduling its own close via the done→QTimer→close chain.
TEAMMATE_ONLY_COMMANDS = frozenset({"done", "progress"})

# #341: write-path commands whose whole point is a side effect elsewhere
# (deliver a message, record a report, log an issue). An `ok: True` response
# with no confirmation message from these is indistinguishable, to whoever
# reads the CLI output, from "nothing happened" — the caller sees exit 0 and
# assumes success while the daemon never actually confirmed anything. Kept
# separate from LEAD_ONLY/TEAMMATE_ONLY (an authorization concern) — this is
# purely about never letting a write path read as a silent success.
_WRITE_COMMANDS_REQUIRE_CONFIRMATION = frozenset(
    {
        "send",
        "done",
        "progress",
        "issue",
        "assign",
        "e2e",
        "goal",
        "close",
        "close-all",
        "restart",
        "subagent-done",
        "harvest",
        "end-session",
        "preview",
        "design",
        "report",
    }
)


def _connect() -> socket.socket:
    port = read_port()
    if port is None:
        raise RuntimeError(
            "agent-takkub cockpit is not running (no port file). Launch the app first."
        )
    # 15 s: long enough that codex/gemini pane spawns (which wait on
    # workspace-write sandbox + AGENTS.md/GEMINI.md plant + ready-
    # prompt detection, ~7-10 s) don't return "timed out" while the
    # orchestrator is still doing the right thing in the background.
    s = socket.create_connection(("127.0.0.1", port), timeout=15)
    return s


# #464 follow-up: keying the marker on os.getppid() (below) was meant to be
# "stable across every `takkub <cmd>` subprocess spawned from the same pane
# for its whole lifetime, unlike our own PID which is fresh every
# invocation" — but on Windows (confirmed live: two back-to-back `takkub
# status` calls from the SAME pane produced TWO marker files,
# other-instance-14156-54147 and other-instance-2232-54147) a Claude pane
# spawns a brand-new child shell per command, so the *parent* PID changes
# just as often as ours does. macOS panes were reported to do the same.
# Result: the ppid-keyed marker never actually deduped anything — the
# banner this whole mechanism exists to silence kept reprinting on every
# single command, the exact noise #464 was filed to remove.
#
# TAKKUB_ROLE / TAKKUB_PROJECT / the pane's own auth token, by contrast, are
# stamped into the pane's env once at spawn time and never change for that
# pane's entire lifetime regardless of how many child shells it spawns —
# see _from_role/_from_project and _request's token comment. Hash those
# together instead when a pane env is present. The token is included (not
# just role+project) so two concurrent same-role panes in the same project
# (sharded specialists) still get independent markers rather than silently
# sharing one. Only a bare user shell with no TAKKUB_ROLE at all (manual
# `takkub` use outside any cockpit pane) has no such env to key off — that
# case falls back to the parent PID, the best signal available there, same
# as before.
def _pane_identity_key() -> str:
    role = os.environ.get("TAKKUB_ROLE")
    if not role:
        return f"ppid-{os.getppid()}"
    project = os.environ.get("TAKKUB_PROJECT") or ""
    token = os.environ.get("TAKKUB_LEAD_TOKEN") or os.environ.get("TAKKUB_PANE_TOKEN") or ""
    digest = hashlib.sha256(f"{role}\x00{project}\x00{token}".encode()).hexdigest()[:12]
    return f"pane-{digest}"


def _other_instance_warned_marker(other_port: int) -> Path:
    return config.RUNTIME_DIR / "cli-warned" / f"other-instance-{_pane_identity_key()}-{other_port}"


def _already_warned_other_instance(other_port: int) -> bool:
    try:
        return _other_instance_warned_marker(other_port).exists()
    except Exception:
        return False


def _mark_warned_other_instance(other_port: int) -> None:
    try:
        marker = _other_instance_warned_marker(other_port)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        # Best-effort prune of stale markers (dead shells never clean up
        # after themselves) so this directory doesn't grow forever.
        cutoff = time.time() - 86400
        for f in marker.parent.iterdir():
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass
    except Exception:
        pass


def _resolve_other_instance_label(probe: object, other_data_home: Path, is_dev: bool) -> str:
    """#564: Probe the other running cockpit instance for its real reported
    version/identity rather than assuming the calling CLI's own version.

    1. Tries to query `instance-identity` or `version` over the active socket connection.
    2. Falls back to reading version.json / venv dist-info / pyproject.toml in the other DATA_HOME.
    3. Falls back to '(version unknown)' for an installed prod instance where version cannot be proven.
    """
    other_version: str | None = None
    other_label: str | None = None
    try:
        sendall = getattr(probe, "sendall", None)
        recv = getattr(probe, "recv", None)
        if callable(sendall) and callable(recv):
            settimeout = getattr(probe, "settimeout", None)
            if callable(settimeout):
                settimeout(0.3)
            sendall(b'{"cmd": "instance-identity"}\n')
            buf = b""
            while b"\n" not in buf and len(buf) < 4096:
                chunk = recv(1024)
                if not chunk:
                    break
                buf += chunk
            if buf:
                line = buf.split(b"\n", 1)[0]
                data = json.loads(line.decode("utf-8"))
                if isinstance(data, dict):
                    v = data.get("version")
                    if isinstance(v, str) and v.strip() and v != "?":
                        other_version = v.strip()
                    lbl = data.get("label")
                    if isinstance(lbl, str) and lbl.strip():
                        other_label = lbl.strip()
                    dh = data.get("data_home")
                    if dh and isinstance(dh, str):
                        other_data_home = Path(dh)
    except Exception:
        pass

    if not other_version and other_data_home:
        # Check system/version.json or v2/system/version.json or runtime/core/version.json
        for cand in (
            other_data_home / "v2" / "system" / "version.json",
            other_data_home / "system" / "version.json",
            other_data_home / "runtime" / "core" / "version.json",
        ):
            if cand.is_file():
                try:
                    doc = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(doc, dict):
                        v = doc.get("app_version")
                        if isinstance(v, str) and v.strip():
                            other_version = v.strip()
                            break
                except Exception:
                    pass
        # Check venv dist-info
        if not other_version:
            for venv_dir in (other_data_home / "venv", other_data_home / ".venv"):
                if venv_dir.is_dir():
                    try:
                        for dist in venv_dir.glob("**/agent_takkub-*.dist-info"):
                            metadata = dist / "METADATA"
                            if metadata.is_file():
                                try:
                                    for mline in metadata.read_text(encoding="utf-8").splitlines():
                                        if mline.startswith("Version: "):
                                            other_version = mline.split(":", 1)[1].strip()
                                            break
                                except Exception:
                                    pass
                            if other_version:
                                break
                    except Exception:
                        pass
                if other_version:
                    break
        # Check pyproject.toml (e.g. dev)
        if not other_version and (other_data_home / "pyproject.toml").is_file():
            try:
                text = (other_data_home / "pyproject.toml").read_text(encoding="utf-8")
                m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
                if m:
                    other_version = m.group(1)
            except Exception:
                pass

    if is_dev:
        if other_version:
            return f"v{other_version}"
        return "(version unknown)"

    if other_label:
        return other_label
    if other_version:
        return f"dev · v{other_version}"
    return f"dev · {Path(config.REPO_ROOT).name}"


def _instance_banner() -> str:
    """Return a best-effort identity banner for the active cockpit instance."""
    try:
        label = config.instance_identity_label()
        port = config.read_port()
        port_file = Path(config._get_port_file())
        lines = [f"▸ {label}   (port {port} · {port_file.parent})"]
    except Exception:
        return ""

    try:
        is_dev = config.DATA_HOME == config.REPO_ROOT
        if is_dev:
            other_port_file = Path.home() / ".agent-takkub" / "runtime" / "port"
            other_data_home = Path.home() / ".agent-takkub"
        else:
            other_port_file = Path(config.REPO_ROOT) / "runtime" / "port"
            other_data_home = Path(config.REPO_ROOT)

        # A port-file override can point at the conventional path for the
        # other instance. Do not probe (or warn about) ourselves in that case.
        if other_port_file == port_file:
            return "\n".join(lines)

        other_port = int(other_port_file.read_text(encoding="utf-8").strip())
        if _already_warned_other_instance(other_port):
            return "\n".join(lines)

        probe = socket.create_connection(("127.0.0.1", other_port), timeout=0.3)
        try:
            other_label = _resolve_other_instance_label(probe, other_data_home, is_dev=is_dev)
        finally:
            close = getattr(probe, "close", None)
            if callable(close):
                close()

        lines.append(f"  ⚠ {other_label} ก็รันอยู่ด้วย (port {other_port}) — คำสั่งนี้คุม {label} เท่านั้น")
        _mark_warned_other_instance(other_port)
    except Exception:
        pass

    return "\n".join(lines)


# #233: `socket.settimeout()` bounds each individual blocking call, not the
# total time spent in the recv loop below — a server that keeps dribbling
# non-empty, non-newline-terminated chunks (or anything else that resets the
# per-call clock before it expires) can hold this loop open indefinitely even
# though every single recv() "succeeded" within its timeout. _RESPONSE_TIMEOUT_S
# is enforced as a true wall-clock deadline covering the whole read, so
# `takkub assign`/every other command always returns within a fixed ceiling
# instead of hanging silently.
_RESPONSE_TIMEOUT_S = 15.0
# A command whose server side is known to run longer (`done`, #997) raises
# the ceiling for its one request without changing `_request`'s call shape.
_response_timeout_override: float | None = None


def _timeout_response(total_timeout: float) -> dict:
    return {
        "ok": False,
        "msg": (
            f"timed out waiting for orchestrator response after {total_timeout:.0f}s "
            "(cockpit may be restarting or wedged) — check `takkub doctor` / `takkub list`"
        ),
    }


def _request(payload: dict, *, response_timeout: float | None = None) -> dict:
    # Stamp the capability token so the server can verify the caller's identity.
    # Lead panes carry TAKKUB_LEAD_TOKEN (authorises Lead-only commands).
    # Teammate panes carry TAKKUB_PANE_TOKEN (authorises send/done).
    # Whichever is present in the env is stamped; if both are set (shouldn't
    # happen in normal operation) the Lead token takes precedence.
    token = os.environ.get("TAKKUB_LEAD_TOKEN") or os.environ.get("TAKKUB_PANE_TOKEN")
    if token:
        payload["auth"] = token
    if response_timeout is None:
        response_timeout = _response_timeout_override or _RESPONSE_TIMEOUT_S
    s = _connect()
    deadline = time.monotonic() + response_timeout
    try:
        s.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return _timeout_response(response_timeout)
            s.settimeout(remaining)
            try:
                chunk = s.recv(4096)
            except TimeoutError:
                return _timeout_response(response_timeout)
            if not chunk:
                break
            buf += chunk
        if not buf:
            return {"ok": False, "msg": "no response from orchestrator"}
        line = buf.split(b"\n", 1)[0]
        try:
            return json.loads(line.decode("utf-8"))
        except json.JSONDecodeError as e:
            # A malformed frame (never valid JSON from cli_server._reply, which
            # always writes `json.dumps(...) + "\n"`) means something other
            # than the orchestrator's own reply landed in this response —
            # surface it as a clear diagnostic instead of letting a bare
            # traceback or, worse, another silent hang stand in for it.
            return {
                "ok": False,
                "msg": (
                    f"malformed response from orchestrator ({e}); got {len(line)} byte(s) "
                    f"starting {line[:80]!r} — check `takkub doctor`"
                ),
            }
    finally:
        s.close()


def _from_role() -> str | None:
    """The role that's invoking the CLI. Set by orchestrator at spawn time."""
    return os.environ.get("TAKKUB_ROLE")


def _from_project() -> str | None:
    """The project namespace that owns the calling pane. Set by the
    orchestrator at spawn time so the cli_server can scope routing
    (a Lead in project-a never reaches into project-b's pane registry)."""
    return os.environ.get("TAKKUB_PROJECT")


def _enforce_role_gate(command: str) -> str | None:
    """Return an error message if the caller's role can't run `command`.

    Defense against teammate panes drifting into Lead behavior (e.g. devops
    near the context limit calling `takkub assign --role devops ...`). The
    `--append-system-prompt` specialist override is text-only and can be
    diluted by compaction or high-context degradation — this CLI-level gate
    blocks the action regardless of how confused the agent is.

    Rules:
      - If TAKKUB_ROLE is unset (user typing manually from a terminal),
        allow everything. This is the debugging path.
      - If TAKKUB_ROLE == "lead", block TEAMMATE_ONLY_COMMANDS (done).
      - Otherwise, block LEAD_ONLY_COMMANDS with a hint pointing at the
        commands teammates *are* allowed to use.
    """
    # defense at CLI layer; orchestrator has matching guard for direct TCP attackers
    role = _from_role()
    if role is None:
        return None
    role_lower = role.lower()
    if command in LEAD_ONLY_COMMANDS:
        if role_lower == "lead":
            return None
        return (
            f"only lead can run 'takkub {command}'. you are '{role}'.\n"
            f"       do your task directly with Read/Write/Edit/Bash.\n"
            f"       use 'takkub send --to <role>' for peer coordination, "
            f"'takkub done' to report back."
        )
    if command in TEAMMATE_ONLY_COMMANDS and role_lower == "lead":
        return (
            f"lead cannot run 'takkub {command}'. "
            f"summarise your work inline — teammates use done to report back to you."
        )
    return None


def _with_project(payload: dict) -> dict:
    """Stamp every outbound request with `from_project` so the server can
    scope routing. Cockpit-launched panes always have TAKKUB_PROJECT set;
    when the CLI is invoked manually from a terminal the field is None and
    the server falls back to the active project from projects.json."""
    payload["from_project"] = _from_project()
    return payload


def cmd_spawn(args: argparse.Namespace) -> dict:
    # #641 round 2: `spawn --role frontend#2` is the same sibling-pane the
    # assign gate refuses — close it here too, or the gate is one `spawn`
    # away from being bypassed.
    from .shard_fanout import direct_instance_assign_error

    instance_err = direct_instance_assign_error(args.role, project=_from_project())
    if instance_err:
        return {"ok": False, "msg": instance_err}
    return _request(
        _with_project({"cmd": "spawn", "role": args.role, "cwd": args.cwd, "from": _from_role()})
    )


def _browser_shard_warning(role: str, shards: int, mode: str | None = None) -> str:
    """#304 point 5: tell Lead up front, in the `assign` response itself,
    that a browser-role shard fan-out may not be able to open a browser at
    all — Playwright MCP has been observed failing to connect under
    concurrent shard spawn (#146/#304, root cause not yet proven) and the
    `mb` fallback is blocked for shards by design (#92 — no per-shard CDP
    port). Surfacing this at assign time, not after minutes of a stuck pane,
    is the point of #304's item 5."""
    if shards <= 1:
        return ""
    from . import pane_guard
    from .routing_planner import _MODE_TO_LEGACY_ROLE

    target_role = _MODE_TO_LEGACY_ROLE.get(mode or "", role)
    if not pane_guard.is_browser_role(target_role):
        return ""
    return (
        "\n⚠️ shard เปิดเบราว์เซอร์อาจไม่ได้: Playwright MCP บาง shard เคย connect ไม่ติดภายใต้ "
        "concurrent spawn (#146/#304, สาเหตุยังไม่พิสูจน์) แล้ว mb ก็โดน guard บล็อคสำหรับ shard เสมอ "
        "(#92 — ไม่มี per-shard CDP port) — ถ้า shard ไหนพัง ให้มันลอง `takkub mcp-fallback request` "
        "ก่อนรายงาน FAILED, หรือใช้ `takkub doctor --pane <role>` วินิจฉัย"
    )


# #399: a task that tells the pane to commit its own work only actually works
# under `--isolation worktree` — `pane_guard`'s git_lead_only rule hard-blocks
# `git commit` on the shared tree for every teammate role (#314), no
# exceptions. Root incident: a task said "commit the result" on a shared-tree
# assign; the pane's commit was denied, and Lead ended up committing by hand
# instead — which is Lead's actual job (see docs/lead/role-and-workflow.md),
# but the task text had promised the pane would do it, so the mismatch looked
# like a bug. Catching it here, at assign time, beats the pane discovering it
# mid-task after burning a turn on a denied command.
_SELF_COMMIT_TASK_RE = re.compile(
    r"commit\s*(?:the\s+result|it|this)?\s*(?:เอง|ด้วยตัวเอง|yourself)|self[- ]commit"
    # #858: a plain imperative step ("แก้แล้ว commit", "run tests, commit when
    # green", "- commit the change") is the same instruction without "เอง".
    r"|(?:^|[\n,;:(]|แล้ว|จากนั้น|\bthen|\band|\d\.|-)\s*commit\b"
    r"(?!\s*(?:message|msg|hash|sha|ahead|ล่าสุด|id\b))",
    re.I | re.M,
)

# (#682) The standard teammate-policy boilerplate is the PROHIBITION —
# "ห้าม commit เอง", "อย่า commit เอง", "ไม่ต้อง commit เอง", "Lead commit เอง"
# (Lead is the subject, not the pane) — and it appears in virtually every
# task spec, so a bare substring match fired the warning on 100% of assigns
# (a warning that always fires is one nobody reads). A match is real only
# when none of these negation/subject tokens sit right before it.
_SELF_COMMIT_NEGATION_RE = re.compile(
    r"(?:ห้าม|หาม|อย่า|ไม่ต้อง|ไม่ให้|ไม่|no |not |don'?t |never |lead\s*(?:จะ|เป็นคน)?\s*)"
    r"\s*(?:git\s+)?$",  # (#707) "ห้าม git commit เอง" — the verb may sit between
    re.I,
)


def _negated_at(task: str, start: int) -> bool:
    """#682: a negation / "Lead does it" subject right before *start* on the
    same line makes the match policy boilerplate, not an instruction."""
    prefix = task[max(0, start - 24) : start]
    prefix = prefix.rsplit("\n", 1)[-1]
    return bool(_SELF_COMMIT_NEGATION_RE.search(prefix))


# (#707) Explicit `git <sub>` instructions a shared-tree pane can never carry
# out — `pane_guard` denies them (`git_lead_only:*` for commit/push/merge/
# stash/rebase/config, `git_shared_default_deny:*` for checkout/restore/
# switch/reset/worktree/branch-mutation). Real incidents, one afternoon:
# "commit ใน web repo (ห้าม push)" → frontend hit `git_lead_only:commit` at
# the very end of its work; `git checkout -- package-lock.json` to undo an
# `npm ci` side effect → denied, Lead had to revert by hand; devops wanted
# `git worktree add --detach <scratch> HEAD` for a clean docker build →
# `git_shared_default_deny:worktree`. Each cost a full turn plus a message
# round-trip. Catching the instruction at assign time is cheaper than the
# pane discovering the wall after the work is done.
_GIT_LEAD_ONLY_TASK_RE = re.compile(
    r"\bgit\s+(?P<sub>commit|push|merge|rebase|stash|checkout|switch|restore|reset|"
    r"cherry-pick|worktree|tag|branch\s+-[dDmM]|clean\s+-[a-z]*f)\b",
    re.I,
)
_GIT_SUB_BLOCKED_ON_SHARED = {
    "commit": "Lead commit ให้หลัง done (หรือ assign ใหม่ด้วย `--isolation worktree`)",
    "push": "Lead push ให้ (pane push ได้เฉพาะ branch wt/<role>-* ใน worktree ของตัวเอง)",
    "merge": "Lead merge ให้",
    "rebase": "Lead rebase ให้",
    "stash": "ห้ามใช้ stash บน shared tree (stack แชร์กันทุก worktree)",
    "checkout": "ห้าม checkout/revert ไฟล์บน shared tree — ถ้า lockfile เปลี่ยนจาก npm ci ให้รายงาน Lead revert ให้",
    "switch": "ห้ามสลับ branch บน shared tree",
    "restore": "ห้าม restore ไฟล์บน shared tree — รายงาน Lead",
    "reset": "ห้าม reset บน shared tree — รายงาน Lead",
    "cherry-pick": "Lead ทำให้",
    "worktree": "ทำได้เฉพาะ `git worktree add --detach <path ใต้ TEMP> [commit]` (#707) — รูปแบบอื่น Lead ทำให้",
    "tag": "Lead tag ให้",
}


def _git_lead_only_task_warning(task: str, isolation: str) -> str:
    """#707: name every git instruction in *task* the pane will be denied
    on a shared tree, before the pane spends a turn finding out."""
    if isolation == "worktree":
        return ""
    found: dict[str, str] = {}
    for m in _GIT_LEAD_ONLY_TASK_RE.finditer(task or ""):
        if _negated_at(task, m.start()):
            continue
        prefix = task[task.rfind("\n", 0, m.start()) + 1 : m.start()]
        if re.search(
            r"(?:ถูก|เคย|เพราะ|was|were|had been|previously)\s*(?:`|\"|'|เป็น\s*)?$", prefix, re.I
        ):
            continue
        sub = m.group("sub").lower().split()[0]
        note = _GIT_SUB_BLOCKED_ON_SHARED.get(sub)
        if note is None:
            note = "Lead ทำให้"
        found.setdefault(sub, note)
    if not found:
        return ""
    bullets = "".join(f"\n   · git {sub}: {note}" for sub, note in found.items())
    return (
        "\n⚠️ task นี้สั่งให้ pane ใช้คำสั่ง git ที่ pane_guard บล็อกบน shared tree (#707) — "
        "pane จะชน guard ตอนท้ายงานแล้วเสียรอบ แก้ข้อความ task หรือบอกไว้ว่า Lead จะทำส่วนนี้ให้:"
        + bullets
        + "\nหมายเหตุ: warning นี้ไม่บล็อก assign — สถานะการส่งงานอยู่ในผลลัพธ์ข้างบน"
    )


def _self_commit_isolation_warning(task: str, isolation: str) -> str:
    """Empty string when nothing to warn about — see module comment above.
    (#707) Also appends `_git_lead_only_task_warning` for every other git
    verb the shared-tree guard would deny."""
    if isolation == "worktree":
        return ""
    task = task or ""
    real_match = False
    for m in _SELF_COMMIT_TASK_RE.finditer(task):
        # Look back a short window on the same line for a negation / a
        # "Lead does it" subject; either one makes this occurrence policy
        # boilerplate, not an instruction to the pane.
        if _negated_at(task, m.start()):
            continue
        real_match = True
        break
    git_note = _git_lead_only_task_warning(task, isolation)
    if not real_match:
        return git_note
    return (
        "\n⚠️ task นี้ดูเหมือนสั่งให้ pane commit เอง แต่ isolation เป็น shared — "
        "`git commit` จะถูก pane_guard บล็อกเสมอสำหรับ claude pane (#314/#399), "
        "และ role อื่น (provider ที่ไม่มี hook) ก็ถูกห้ามด้วย prose เดียวกัน "
        "ถ้าต้องการให้ pane commit เองจริงๆ ให้สั่งใหม่ด้วย `--isolation worktree` แทน — "
        "ไม่งั้น pane จะจบงานด้วย `takkub done` รอ Lead review + commit ตามปกติ "
        "(นั่นคือหน้าที่ Lead โดยตรง ไม่ใช่ Lead 'ทำงานเอง')"
    ) + git_note


def _resolve_text_or_file(
    positional: str | None,
    file_path: str | None,
    *,
    positional_name: str,
    file_flag: str,
    required: bool,
) -> tuple[str | None, str | None]:
    """Resolve a CLI text argument that can arrive as a positional string, a
    `file_flag <path>` (read as utf-8), or stdin (positional "-" or
    `file_flag -`) — the file/stdin routes bypass shell interpolation
    entirely, so content with backticks/`$()`/parens survives byte-for-byte
    (#491: the shell on the SENDING side, not the receiving pane, was eating
    those characters before `takkub` ever saw them).

    Returns `(text, error)` — exactly one is `None`.
    """
    has_positional = bool(positional)
    if has_positional and file_path is not None:
        return (
            None,
            f"{positional_name} and {file_flag} are mutually exclusive — pass one or the other",
        )
    if file_path is not None:
        if file_path == "-":
            return sys.stdin.read(), None
        try:
            return Path(file_path).read_text(encoding="utf-8"), None
        except OSError as e:
            return None, f"could not read {file_flag} {file_path}: {e}"
    if has_positional:
        return (sys.stdin.read() if positional == "-" else positional), None
    if required:
        return None, (
            f"{positional_name} is required — pass it directly, via {file_flag} <path>, "
            f'or "-" (or {file_flag} -) to read from stdin'
        )
    return "", None


def cmd_e2e(args: argparse.Namespace) -> dict:
    """`takkub e2e "<what to test>"` — a real-user test of a screen or flow.

    Builds the test task (target, personas, the real-user-ux-qa rule) and hands
    it to `cmd_assign`, so every assign rule — team preset, backlog card,
    scope, budget, provider — applies unchanged."""
    what, err = _resolve_text_or_file(
        getattr(args, "task", None),
        getattr(args, "task_file", None),
        positional_name="what to test",
        file_flag="--task-file",
        required=True,
    )
    if err:
        return {"ok": False, "msg": err}
    from .real_user_test import e2e_task

    args.task = e2e_task(
        what, url=getattr(args, "url", None), personas=getattr(args, "persona", None)
    )
    args.task_file = None
    if (getattr(args, "role", "") or "").split("#", 1)[0].strip().lower() == "reviewer":
        if getattr(args, "mode", None) in (None, "pane"):
            args.mode = "e2e"
    resp = cmd_assign(args)
    if not resp.get("ok") and "team preset" in str(resp.get("msg", "")):
        # Solo/pair presets have no tester pane: the Lead is the tester.
        resp = {
            **resp,
            "msg": f"{resp.get('msg')}\n"
            "→ preset นี้ไม่มี pane เทส: Lead เทสเองได้เลย — เปิด skill `real-user-ux-qa` "
            f"แล้วทำตามใบงานนี้:\n{args.task}",
        }
    return resp


def _verify_project() -> str:
    return _from_project() or config.active_project()[0] or "default"


def cmd_assign(args: argparse.Namespace) -> dict:
    """`takkub assign`, behind the verify ladder."""
    role = (getattr(args, "role", "") or "").strip().lower()
    if role.split("#", 1)[0] == "reviewer":
        role = {"e2e": "qa", "ui": "critic"}.get(getattr(args, "mode", None) or "", role)

    # #1120: stdin can be read once. Read it here so the ladder checks the
    # real task text instead of trying to open a file named "-".
    if getattr(args, "task_file", None) == "-" and not getattr(args, "task", None):
        args.task, args.task_file = sys.stdin.read(), None
    elif getattr(args, "task", None) == "-" and getattr(args, "task_file", None) is None:
        args.task = sys.stdin.read()

    def read_task() -> str:
        task_file = getattr(args, "task_file", None)
        if task_file:
            return Path(task_file).read_text(encoding="utf-8")
        return getattr(args, "task", "") or ""

    return _behind_ladder(args, role, read_task, lambda: _cmd_assign(args))


def _behind_ladder(args: argparse.Namespace, role: str, read_task, send) -> dict:
    """Run *send* behind the verify ladder (#1094): a full round the batch
    already passed is refused unless the diff is full-tier or a reason is given.
    devops is never refused: its task is only given limits (`constrain_devops`).
    The ladder only ever refuses on evidence — its own failure lets it through."""
    from . import verify_ladder

    kind = project = note = None
    devops = role.split("#", 1)[0] == "devops"
    cwd = getattr(args, "cwd", None) or os.getcwd()
    try:
        task = read_task()
        kind = verify_ladder.round_kind(role)
        full_reason = getattr(args, "full_reason", None) or ""
        if devops:
            project = _verify_project()
            note = verify_ladder.constrain_devops(
                project, role, cwd, task=task, full_reason=full_reason
            )
        if kind:
            project = _verify_project()
            decision = verify_ladder.check_repeat(
                project,
                kind,
                role=role,
                task=task,
                full_reason=full_reason,
                cwd=cwd,
            )
            if not decision.allowed:
                return {"ok": False, "msg": decision.message, "exit_code": 4}
            note = decision.message
    except Exception as exc:
        print(f"warn: verify ladder skipped: {exc}", file=sys.stderr)
    resp = send()
    if devops and note:
        if resp.get("ok"):
            resp = {**resp, "msg": f"{resp.get('msg', '')}\n[{note}]"}
        else:
            try:
                verify_ladder.clear_constraint(project, role)
            except Exception as exc:
                print(f"warn: verify ladder not cleared: {exc}", file=sys.stderr)
    if kind and project and resp.get("ok"):
        try:
            verify_ladder.start_round(
                project, role, kind, cwd, plan=bool(getattr(args, "plan", False))
            )
        except Exception as exc:
            print(f"warn: verify ladder not recorded: {exc}", file=sys.stderr)
        if note:
            resp = {**resp, "msg": f"{resp.get('msg', '')}\n[{note}]"}
    return resp


def _cmd_assign(args: argparse.Namespace) -> dict:
    task_text, task_err = _resolve_text_or_file(
        getattr(args, "task", None),
        getattr(args, "task_file", None),
        positional_name="task",
        file_flag="--task-file",
        required=True,
    )
    if task_err:
        return {"ok": False, "msg": task_err}
    impact_file = getattr(args, "impact_plan_file", None)
    if impact_file:
        try:
            from .impact_contract import append_block

            plan = json.loads(Path(impact_file).read_text(encoding="utf-8"))
            if not isinstance(plan, dict):
                raise ValueError("plan must be a JSON object")
            task_text = append_block(task_text, "impact-plan", plan)
        except (OSError, ValueError) as exc:
            return {"ok": False, "msg": f"could not read --impact-plan-file: {exc}"}
    args.task = task_text
    base_role = (getattr(args, "role", "") or "").split("#", 1)[0].strip().lower()

    from .removed_providers import is_removed_provider, removed_provider_message

    if is_removed_provider(base_role):  # #725
        return {"ok": False, "msg": removed_provider_message(base_role)}

    from . import decide

    requested_scope = (getattr(args, "scope", "auto") or "auto").strip().lower()
    # `decide.scope` is `task_scope.classify` unless the operator turned the
    # decision engine on (default off) — see decide.py. This is the one caller
    # that may block on it: `assign` runs in its own short-lived CLI process.
    auto_decision = decide.scope(task_text)
    if requested_scope == "auto":
        scope = auto_decision.scope
        scope_reason = auto_decision.reason
    else:
        # #602: an explicit --scope from Lead wins silently — no warning, the
        # auto estimate is only recorded for the ack line.
        scope = requested_scope
        scope_reason = f"ระบุเอง (auto ประเมินเป็น {auto_decision.scope}: {auto_decision.reason})"

    # assign ต้องพิมพ์ scope + เหตุผล 1 บรรทัดกลับมาเสมอ (ทั้งตอน auto และตอน Lead ระบุเอง)
    print(f"scope: {scope} ({scope_reason})")

    mode_requested = getattr(args, "mode", None)
    if base_role == "reviewer":
        if mode_requested is None:
            mode_requested = "code"
        elif mode_requested not in {"code", "e2e", "ui", "pane", "subagent"}:
            return {
                "ok": False,
                "msg": f"--mode for reviewer must be code, e2e, or ui (got {mode_requested!r})",
            }
    else:
        from .routing_planner import REVIEWER_MODE_ALIASES

        if base_role in REVIEWER_MODE_ALIASES:
            # Accept direct QA/Critic commands and compatible reviewer modes.
            # Matching modes are a no-op; conflicting modes fail.
            alias_mode = REVIEWER_MODE_ALIASES[base_role]
            if mode_requested is None:
                mode_requested = alias_mode
            elif mode_requested == alias_mode:
                pass
            elif mode_requested in {"code", "e2e", "ui"}:
                return {
                    "ok": False,
                    "msg": (
                        f"--role {base_role} ผูกกับ --mode {alias_mode} อยู่แล้ว (#513) — "
                        f"ใช้ --role reviewer --mode {mode_requested} แทนถ้าต้องการโหมดนั้น"
                    ),
                }
            elif mode_requested not in {"pane", "subagent"}:
                return {
                    "ok": False,
                    "msg": "--mode must be pane or subagent",
                }
        else:
            if mode_requested in {"code", "e2e", "ui"}:
                return {
                    "ok": False,
                    "msg": f"--mode {mode_requested} is only valid for --role reviewer",
                }
            if mode_requested is not None and mode_requested not in {"pane", "subagent"}:
                return {
                    "ok": False,
                    "msg": "--mode must be pane or subagent",
                }

    # #1: validate --shards BEFORE the `or 1` fallback so explicit 0 / negative /
    # >8 values are rejected with a clear message rather than silently clamped.
    # #364 lever 2: `args.mode` is None when the caller left --mode unset —
    # `mode_requested` (possibly None) travels to the server as-is so
    # `resolve_auto_assign_mode` can auto-pick pane vs. subagent for a
    # short, no-frills task; `mode` (never None) is only for THIS
    # function's own local validation/display below, which must stay
    # conservative (pane's stricter rules) since a None request might still
    # resolve to either mode server-side.
    mode = mode_requested or "pane"
    # #641: `--fanout` — how `--shards N` runs (auto | pane | subagent).
    fanout = (getattr(args, "fanout", None) or "auto").strip().lower()
    from .shard_fanout import FANOUT_MODES

    if fanout not in FANOUT_MODES:
        return {"ok": False, "msg": f"--fanout must be one of {', '.join(FANOUT_MODES)}"}
    # Lead-side subagents and an in-pane subagent fan-out both stay inside ONE
    # process, so they may go wider than the 8-pane machine ceiling.
    _SHARDS_MAX = 20 if (mode == "subagent" or fanout == "subagent") else 8
    _raw_shards = getattr(args, "shards", 1)
    if _raw_shards is not None:
        _shards_int = int(_raw_shards)
        if not (1 <= _shards_int <= _SHARDS_MAX):
            return {
                "ok": False,
                "msg": (
                    f"--shards must be between 1 and {_SHARDS_MAX} (got {_shards_int}); "
                    "use a smaller fan-out to avoid overwhelming the system"
                ),
            }
    shards = int(_raw_shards or 1)
    model = (getattr(args, "model", None) or "").strip() or None
    provider = (getattr(args, "provider", None) or "").strip().lower() or None
    effort = (getattr(args, "effort", None) or "").strip().lower() or None
    distinct_from = (getattr(args, "distinct_from", None) or "").strip().lower() or None
    team = (getattr(args, "team", None) or "").strip().lower() or None
    if team and args.role != "lead":
        return {
            "ok": False,
            "msg": "--team override ใช้ได้เฉพาะ --role lead (#512) — set project preset จาก Settings แทนสำหรับ role อื่น",
        }
    # #510/#512 M3: Lead calling `assign --role lead --team ...` on ITSELF
    # would lift its own Edit/Write caps (pane_guard.evaluate_lead_direct_edit
    # reads team_preset.lead_may_implement, #587 A3) with no user in the
    # loop — `assign` is already lead-only (only a Lead pane, or
    # a bare terminal with TAKKUB_ROLE unset, can reach this far), so this
    # is the one caller identity `--team` must never be accepted from.
    # cli_server enforces this too (defense against a direct-socket caller
    # spoofing `from`), matching the two-layer pattern already used for
    # done/progress and the lead-spoof guard.
    if team and (_from_role() or "").strip().lower() == "lead":
        return {
            "ok": False,
            "msg": (
                "lead cannot set --team on itself — this would let Lead lift its own "
                "edit-permission guard unsupervised. Use Settings or `takkub team set` "
                "from a non-pane terminal instead."
            ),
        }
    if team:
        from .team_preset import PRESET_IDS

        if team not in PRESET_IDS or team == "custom":
            return {
                "ok": False,
                "msg": f"--team must be one of {', '.join(p for p in PRESET_IDS if p != 'custom')}",
            }
    if mode == "subagent" and model:
        return {
            "ok": False,
            "msg": "--model cannot be used with --mode subagent: native subagents always use the parent provider/model context",
        }
    if mode == "subagent" and provider:
        return {
            "ok": False,
            "msg": "--provider cannot be used with --mode subagent: native subagents always use the parent provider/model context",
        }
    if mode == "subagent" and effort:
        return {
            "ok": False,
            "msg": "--effort cannot be used with --mode subagent: native subagents always use the parent provider/model context",
        }
    if mode == "subagent" and getattr(args, "plan", False):
        return {
            "ok": False,
            "msg": "--plan cannot be used with --mode subagent; fan out native subagents directly with --shards",
        }
    if mode == "subagent" and distinct_from:
        return {
            "ok": False,
            "msg": "--distinct-from cannot be used with --mode subagent: native subagents always use the parent provider/model context, so there is no provider to reroute onto",
        }
    if distinct_from == args.role.strip().lower():
        return {
            "ok": False,
            "msg": "--distinct-from cannot name the same role being assigned",
        }
    if provider:
        from .provider_config import (
            assign_provider_override_error,
            assign_provider_override_warning,
        )

        provider_error = assign_provider_override_error(provider)
        if provider_error:
            return {"ok": False, "msg": provider_error}
        provider_warning = assign_provider_override_warning(provider)
        if provider_warning:
            print(f"warn: {provider_warning}", file=sys.stderr)
    if model:
        from .provider_config import assign_model_override_error, assign_model_override_warning

        model_error = assign_model_override_error(
            args.role, model, _from_project(), provider_override=provider
        )
        if model_error:
            return {"ok": False, "msg": model_error}
        model_warning = assign_model_override_warning(
            args.role, model, _from_project(), provider_override=provider
        )
        if model_warning:
            print(f"warn: {model_warning}", file=sys.stderr)
    if effort:
        from .provider_config import assign_effort_override_error

        effort_error = assign_effort_override_error(
            args.role, effort, _from_project(), provider_override=provider
        )
        if effort_error:
            return {"ok": False, "msg": effort_error}
    # (#641) the `--shards` + `--auto-chain` conflict is checked inside the
    # shards branch below — it only applies to a PANE fan-out (consolidated
    # handoff); a subagent fan-out is one pane with one done, so auto-chain
    # is fine there.
    isolation = getattr(args, "isolation", "shared") or "shared"
    base_ref = (getattr(args, "base", None) or "").strip() or None
    if base_ref and isolation != "worktree":
        return {
            "ok": False,
            "msg": "--base ใช้ได้เฉพาะกับ --isolation worktree (#544)",
        }
    wt_branch = (getattr(args, "wt_branch", None) or "").strip() or None
    if wt_branch and isolation != "worktree":
        return {"ok": False, "msg": "--branch ใช้ได้เฉพาะกับ --isolation worktree (#813)"}
    if wt_branch and shards > 1:
        return {
            "ok": False,
            "msg": "--branch ใช้กับ --shards ไม่ได้ (branch เดียวกัน checkout ซ้ำหลาย worktree ไม่ได้)",
        }
    plan = bool(getattr(args, "plan", False))
    # #641 round 2: a hand-typed `--role frontend#2` is the exact pattern the
    # subagent fan-out replaces — refuse it here, in the Lead's own shell, so
    # the correct command is the next thing it reads. `--shards`-driven pane
    # fan-out sets shard_total below and never reaches this check.
    if shards <= 1 and not plan:
        from .shard_fanout import direct_instance_assign_error

        instance_err = direct_instance_assign_error(
            args.role,
            shard_total=0,
            mode=mode_requested,
            isolation=isolation,
            provider=provider,
            project=_from_project(),
        )
        if instance_err:
            return {"ok": False, "msg": instance_err}
    if isolation == "worktree" and plan:
        return {
            "ok": False,
            "msg": (
                "--isolation worktree cannot be combined with --plan: the planner "
                "pane only analyses the app and writes a bucket plan (no code "
                "changes to isolate). Use --isolation worktree on the impl assign."
            ),
        }
    if plan and fanout == "subagent":
        return {
            "ok": False,
            "msg": (
                "--plan ใช้กับ --fanout subagent ไม่ได้: --plan คือ planner pane + orchestrator "
                "fan-out เป็น pane ต่อ bucket (browser QA) — ตัด --plan ออก หรือใช้ --fanout pane"
            ),
        }
    if plan:
        # Plan-then-fan-out: one PLANNER pane analyses the app, writes a
        # bucket plan, and on done the orchestrator auto-fans-out N shards
        # (each carrying its bucket). A single request — the orchestrator
        # drives the two-phase flow; the CLI never spawns shards directly.
        if shards < 2:
            return {
                "ok": False,
                "msg": (
                    "--plan requires --shards >= 2: the planner splits work "
                    "across N parallel QA shards, so N must be at least 2 "
                    "(use a plain assign for a single tester)"
                ),
            }
        resp = _request(
            _with_project(
                {
                    "cmd": "assign",
                    "role": args.role,
                    "cwd": args.cwd,
                    "task": args.task,
                    "from": _from_role(),
                    "plan": True,
                    "shard_total": shards,
                    "model": model,
                    "provider": provider,
                    "effort": effort,
                    "feature": getattr(args, "feature", "") or "",
                    "mode": mode_requested,
                    "team": team,
                    "distinct_from": distinct_from,
                    "backlog_id": (getattr(args, "backlog", None) or "").strip(),
                    "ack_ceiling": (getattr(args, "ack_ceiling", None) or "").strip(),
                    "fresh_worktree": bool(getattr(args, "fresh_worktree", False)),
                    "scope": scope,
                    "spec_confirmation": getattr(args, "spec_confirmation", None),
                    "budget_confirmation": getattr(args, "budget_confirmation", None),
                }
            )
        )
        if resp.get("ok"):
            resp["msg"] = (
                str(resp.get("msg", ""))
                + _browser_shard_warning(args.role, shards, mode=mode_requested)
                + _self_commit_isolation_warning(args.task, "shared")
            )
        return resp
    if shards > 1:
        # #641: decide ONE pane + N native subagents vs. the legacy N panes.
        from .shard_fanout import resolve_shard_fanout

        fanout_kind, fanout_note = resolve_shard_fanout(
            args.role,
            shards,
            fanout=fanout,
            mode=mode_requested,
            plan=False,
            provider=provider,
            project=_from_project(),
            task=args.task or "",
        )
        if fanout_kind == "error":
            return {"ok": False, "msg": fanout_note or "--fanout subagent ใช้กับงานนี้ไม่ได้"}
        if fanout_kind == "subagent":
            resp = _request(
                _with_project(
                    {
                        "cmd": "assign",
                        "role": args.role,
                        "cwd": args.cwd,
                        "task": args.task,
                        "from": _from_role(),
                        "requires_commit": bool(getattr(args, "requires_commit", False)),
                        "auto_chain": bool(getattr(args, "auto_chain", False)),
                        "shard_total": 0,
                        "subagent_fanout": shards,
                        "isolation": isolation,
                        "base_ref": base_ref,
                        "wt_branch": wt_branch,
                        "model": model,
                        "provider": provider,
                        "effort": effort,
                        "feature": getattr(args, "feature", "") or "",
                        "mode": mode_requested,
                        "team": team,
                        "distinct_from": distinct_from,
                        "backlog_id": (getattr(args, "backlog", None) or "").strip(),
                        "ack_ceiling": (getattr(args, "ack_ceiling", None) or "").strip(),
                        "fresh_worktree": bool(getattr(args, "fresh_worktree", False)),
                        "scope": scope,
                        "spec_confirmation": getattr(args, "spec_confirmation", None),
                        "budget_confirmation": getattr(args, "budget_confirmation", None),
                    }
                )
            )
            if resp.get("ok"):
                resp["msg"] = (
                    f"{resp.get('msg', '')}\n[fan-out #641: {fanout_note}]".rstrip()
                    + _self_commit_isolation_warning(args.task, isolation)
                )
            return resp
        if fanout_note:
            # Automatic fallback to N panes — say why, once, on stderr.
            print(f"note: {fanout_note}", file=sys.stderr)
        if getattr(args, "auto_chain", False):
            return {
                "ok": False,
                "msg": (
                    "--shards (pane fan-out) and --auto-chain cannot be used together: "
                    "shard fan-out already uses a consolidated handoff; "
                    "--auto-chain would double-fire a verify hop."
                ),
            }
        # Fan-out: spawn <role>#1 … <role>#N in parallel; each carries shard_total.
        results = []
        for n in range(1, shards + 1):
            shard_key = f"{args.role}#{n}"
            resp = _request(
                _with_project(
                    {
                        "cmd": "assign",
                        "role": shard_key,
                        "cwd": args.cwd,
                        "task": args.task,
                        "from": _from_role(),
                        "requires_commit": bool(getattr(args, "requires_commit", False)),
                        "auto_chain": bool(getattr(args, "auto_chain", False)),
                        "shard_total": shards,
                        "isolation": isolation,
                        "base_ref": base_ref,
                        "wt_branch": wt_branch,
                        "model": model,
                        "provider": provider,
                        "effort": effort,
                        "feature": getattr(args, "feature", "") or "",
                        "mode": mode_requested,
                        "team": team,
                        "distinct_from": distinct_from,
                        "backlog_id": (getattr(args, "backlog", None) or "").strip(),
                        "ack_ceiling": (getattr(args, "ack_ceiling", None) or "").strip(),
                        "fresh_worktree": bool(getattr(args, "fresh_worktree", False)),
                        "scope": scope,
                        "spec_confirmation": getattr(args, "spec_confirmation", None),
                        "budget_confirmation": getattr(args, "budget_confirmation", None),
                    }
                )
            )
            results.append(resp)
        ok_count = sum(1 for r in results if r.get("ok"))
        warn = _browser_shard_warning(
            args.role, shards, mode=mode_requested
        ) + _self_commit_isolation_warning(args.task, isolation)
        if mode == "subagent":
            details = "\n".join(str(r.get("msg", "")) for r in results if r.get("msg"))
            return {
                "ok": ok_count == shards,
                "msg": f"registered {ok_count}/{shards} subagents\n{details}".rstrip() + warn,
            }
        # (#412) A shard can come back `ok=True` yet only PARKED behind a
        # resource-governor limit (heavy_project_limit, machine overload, the
        # pane-count cap, ...) rather than actually spawned — the bare
        # "queued N/N shards" count below used to swallow that distinction
        # completely, since a routine successful shard ALSO says "task
        # queued for ... (sending when ready)". The two are told apart by
        # wording: `_describe_resource_wait`/`_enqueue_assign`'s messages are
        # the only ones shaped "<role> queued — ..." or "queued (machine at
        # capacity ...)" — anything else is the ordinary delivery-queue note.
        resource_blocked = [
            str(r["msg"])
            for r in results
            if r.get("ok")
            and (
                "queued —" in str(r.get("msg", ""))
                or "queued (machine at capacity" in str(r.get("msg", ""))
            )
        ]
        detail = ("\n" + "\n".join(resource_blocked)) if resource_blocked else ""
        # #1017: "queued 0/2 shards" alone left Lead guessing why — say what
        # each refused shard was told (one line when they all share a reason).
        reasons = {
            n: str(r.get("msg") or r.get("error") or "ไม่ทราบสาเหตุ")
            for n, r in enumerate(results, 1)
            if not r.get("ok")
        }
        if reasons and len(reasons) > 1 and len(set(reasons.values())) == 1:
            fail_detail = f"\nทุก shard ที่ไม่ผ่าน: {next(iter(reasons.values()))}"
        else:
            fail_detail = "".join(f"\n{args.role}#{n}: {why}" for n, why in reasons.items())
        return {
            "ok": ok_count == shards,
            "msg": f"queued {ok_count}/{shards} shards{warn}{detail}{fail_detail}",
        }
    resp = _request(
        _with_project(
            {
                "cmd": "assign",
                "role": args.role,
                "cwd": args.cwd,
                "task": args.task,
                "from": _from_role(),
                "requires_commit": bool(getattr(args, "requires_commit", False)),
                "auto_chain": bool(getattr(args, "auto_chain", False)),
                "isolation": isolation,
                "base_ref": base_ref,
                "wt_branch": wt_branch,
                "model": model,
                "provider": provider,
                "effort": effort,
                "feature": getattr(args, "feature", "") or "",
                "mode": mode,
                "team": team,
                "distinct_from": distinct_from,
                "backlog_id": (getattr(args, "backlog", None) or "").strip(),
                "ack_ceiling": (getattr(args, "ack_ceiling", None) or "").strip(),
                "fresh_worktree": bool(getattr(args, "fresh_worktree", False)),
                "scope": scope,
                "spec_confirmation": getattr(args, "spec_confirmation", None),
                "budget_confirmation": getattr(args, "budget_confirmation", None),
            }
        )
    )
    if resp.get("ok"):
        resp["msg"] = str(resp.get("msg", "")) + _self_commit_isolation_warning(
            args.task, isolation
        )
    return resp


def _note_with_impact_evidence(args: argparse.Namespace) -> tuple[str, str]:
    note = args.note or ""
    path = getattr(args, "impact_evidence_file", None)
    if not path:
        return note, ""
    try:
        from .impact_contract import append_block

        evidence = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(evidence, dict):
            raise ValueError("evidence must be a JSON object")
        return append_block(note, "impact-evidence", evidence), ""
    except (OSError, ValueError) as exc:
        return "", f"could not read --impact-evidence-file: {exc}"


def cmd_subagent_done(args: argparse.Namespace) -> dict:
    conflict = _outcome_flag_conflict(args)
    if conflict:
        return {"ok": False, "msg": conflict}
    note, error = _note_with_impact_evidence(args)
    if error:
        return {"ok": False, "msg": error}
    return _request(
        _with_project(
            {
                "cmd": "subagent-done",
                "from": _from_role(),
                "role": args.role,
                "note": note,
                "failed": bool(getattr(args, "fail", False)),
                "cancelled": bool(getattr(args, "cancelled", False)),
            }
        )
    )


def _live_worktree_paths_best_effort() -> set[str]:
    """Live-pane worktree paths from the running orchestrator, if reachable.

    `clean` is the only `worktree` subcommand that needs this (#187
    live-pane guard). Best-effort by design, mirroring `cmd_worktree`'s
    crash-recovery rationale: with the cockpit not running there is no live
    pane that could hold a worktree open, so any connect failure (no port
    file, refused, timeout, malformed reply) is treated as "nothing to
    protect" rather than an error — `clean` must keep working with the
    cockpit closed.
    """
    try:
        resp = _request(_with_project({"cmd": "worktree-live-paths"}))
    except (RuntimeError, OSError, ValueError):
        return set()
    if not isinstance(resp, dict) or not resp.get("ok"):
        return set()
    paths = resp.get("paths")
    return set(paths) if isinstance(paths, list) else set()


def cmd_worktree(args: argparse.Namespace) -> dict:
    """`takkub worktree list|merge|clean` — Lead merge assist for #81 worktrees.

    Pure-local git operations (no orchestrator socket): the git state is the
    source of truth, so this works after a cockpit crash or with the cockpit
    closed — exactly when cleanup is most needed. Mutations are lead-gated at
    the CLI layer like assign/close. `merge` and `clean` both make a
    best-effort socket call for the live-pane guard (#187, #227) — see
    `_live_worktree_paths_best_effort`.

    `clean` additionally reports (and, with `--orphans`/
    `--orphans-node-modules-only`, deletes) on-disk checkout dirs git has
    completely forgotten — see `WorktreeManager.list_orphans` (#355).
    """
    from .worktree_manager import WorktreeManager, remove_worktree_tree

    cwd = getattr(args, "cwd", None) or os.getcwd()
    mgr = WorktreeManager()
    root = mgr.git_root(cwd)
    if root is None:
        return {"ok": False, "msg": f"'{cwd}' ไม่อยู่ใน git repo (ใช้ --cwd ชี้โปรเจค)"}

    sub = args.wt_cmd
    if sub == "list":
        rows = mgr.list_isolated(root)
        if not rows:
            print("(no isolated wt/* worktrees)")
            return {"ok": True, "msg": "0 worktrees"}
        for r in rows:
            flags = []
            if r["ahead"]:
                flags.append(f"{r['ahead']} commit ahead")
            if r["dirty"]:
                flags.append("dirty")
            _utf8_print(
                f"  {r['branch']:<32} {(' · '.join(flags) or 'clean/empty'):<28} {r['path']}"
            )
        return {"ok": True, "msg": f"{len(rows)} worktree(s)"}

    if sub == "merge":
        branch = args.branch
        if not branch and not args.role:
            return {"ok": False, "msg": "ระบุ --role <r> (branch ล่าสุดของ role) หรือ --branch wt/..."}
        multi_note = ""
        if not branch:
            # resolve the newest wt/<role>-<ts> branch for --role, matched
            # EXACTLY (not by prefix — #403: a bare `startswith` prefix let
            # role "backend" swallow role "backend#3"'s branch too, since
            # sanitize_ref_component("backend#3") -> "backend-3" and
            # "wt/backend-3-<ts>".startswith("wt/backend-") is true).
            from .worktree_manager import sanitize_ref_component

            slug = sanitize_ref_component(args.role or "")
            branch_re = re.compile(rf"^wt/{re.escape(slug)}-(\d+)$")
            cands: list[tuple[int, str]] = []
            for r in mgr.list_isolated(root):
                m = branch_re.match(r["branch"])
                if m:
                    cands.append((int(m.group(1)), r["branch"]))
            if not cands:
                return {"ok": False, "msg": f"ไม่พบ worktree branch ของ role '{args.role}'"}
            cands.sort()
            if len(cands) > 1 and not getattr(args, "latest", False):
                # #439: "newest" is a guess, and the newest one is usually
                # the pane still working — refuse and make the caller name
                # the branch instead of merging the wrong worktree (or
                # failing on its dirty tree with no way to pick the other).
                by_branch = {r["branch"]: r for r in mgr.list_isolated(root)}
                rows = []
                for _ts, b in cands:
                    r = by_branch.get(b, {})
                    flag = "dirty" if r.get("dirty") else f"{r.get('ahead', 0)} commit ahead"
                    rows.append(f"  --branch {b}    ({flag})")
                listing = "\n".join(rows)
                return {
                    "ok": False,
                    "msg": (
                        f"role '{args.role}' มี {len(cands)} worktree — ระบุ branch ที่จะ merge:\n"
                        f"{listing}\n(หรือ --latest เพื่อเอาตัวใหม่สุดจริงๆ)"
                    ),
                }
            branch = cands[-1][1]  # highest ts = newest
            if len(cands) > 1:
                multi_note = (
                    f" (พบ {len(cands)} worktree ของ role '{args.role}' — --latest เลือก {branch})"
                )
        live_paths = _live_worktree_paths_best_effort()
        ok, msg = mgr.merge_isolated(
            root,
            branch,
            keep=bool(args.keep),
            live_paths=live_paths,
            check_only=bool(getattr(args, "check", False)),
        )
        return {"ok": ok, "msg": f"{msg}{multi_note}"}

    if sub == "clean":
        do_orphans = bool(getattr(args, "orphans", False))
        do_nm_only = bool(getattr(args, "orphans_node_modules_only", False))
        if do_orphans and do_nm_only:
            return {"ok": False, "msg": "ใช้ --orphans หรือ --orphans-node-modules-only อย่างเดียว"}

        live_paths = _live_worktree_paths_best_effort()
        clean_kwargs: dict = {}
        if getattr(args, "path", None):
            clean_kwargs["path"] = args.path  # #976
        _branches = getattr(args, "branch", None) or None
        if isinstance(_branches, list | tuple):
            _branches = [b for b in _branches if b] or None
            if _branches and len(_branches) == 1:
                _branches = _branches[0]

        # #1027: every line is printed (and flushed) the moment it is known.
        # 19 worktrees ran silent past two 120 s tool timeouts — nothing told
        # a working sweep from a hung one.
        _shown: list[str] = []

        def _show(line: str) -> None:
            _shown.append(line)
            _utf8_print(f"  {line}")
            sys.stdout.flush()

        print("  กำลังตรวจ worktree …", flush=True)
        lines = mgr.clean_isolated(
            root,
            force=bool(args.force),
            live_paths=live_paths,
            branch=_branches,
            discard=bool(getattr(args, "discard", False)),
            on_line=_show,
            **clean_kwargs,
        )
        for line in lines:
            if line not in _shown:  # a result the sweep did not stream
                _show(line)
        # #411 — `.trash-*` staging dirs `remove_worktree_tree` leaves behind
        # after a partial/failed delete are our own already-vetted trash
        # (never a real checkout with work of unknown value), so they're
        # swept every `clean` call, unlike the gated `--orphans` report
        # below — no separate manual run needed to finish the job.
        late_lines = mgr.sweep_trash(root, live_paths=live_paths)
        # #961: wt/* branches whose checkout is already gone are a trace of the
        # cockpit left in the user's repo — sweep them with the worktrees.
        if not _branches and not getattr(args, "path", None):
            late_lines = late_lines + mgr.clean_dangling_branches(root, force=bool(args.force))
        for line in late_lines:
            _show(line)
        lines = lines + late_lines
        if not lines:
            print("(nothing to clean)")
        failed = sum(1 for line in lines if line.startswith("FAILED"))

        # #355 — dirs git has completely forgotten (registration already
        # pruned) that the git-driven sweep above can never see, because it
        # only ever iterates `git worktree list`. Always reported; only
        # deleted when the caller opts in via a flag (may hold uncommitted
        # work git no longer has any record of).
        orphans = mgr.list_orphans(root, live_paths=live_paths)
        orphan_note = ""
        if orphans:
            total_bytes = sum(o["size_bytes"] for o in orphans)
            _utf8_print(f"\norphans (git ไม่รู้จักแล้ว): {len(orphans)} dir, {_fmt_bytes(total_bytes)}")
            for o in orphans:
                tag = " [node_modules]" if o["has_node_modules"] else ""
                _utf8_print(f"  ORPHAN  {_fmt_bytes(o['size_bytes']):>9}  {o['path']}{tag}")
                if do_orphans:
                    removed, msg, _leftover = remove_worktree_tree(Path(o["path"]))
                    if removed and not msg:
                        _utf8_print("          REMOVED")
                    else:
                        _utf8_print(f"          FAILED: {msg or 'ลบไม่ครบ'}")
                        failed += 1
                elif do_nm_only:
                    from .disk_usage import find_node_modules

                    nm_dirs = find_node_modules(Path(o["path"]))
                    nm_failed = []
                    for nm in nm_dirs:
                        removed, msg, _leftover = remove_worktree_tree(nm)
                        if not (removed and not msg):
                            nm_failed.append(msg or str(nm))
                    if nm_failed:
                        _utf8_print(f"          node_modules ลบไม่ครบ: {'; '.join(nm_failed)}")
                        failed += 1
                    else:
                        _utf8_print(f"          node_modules ลบแล้ว ({len(nm_dirs)} dir)")
            if do_orphans:
                # #411 — verify the round actually finished: re-check each
                # orphan's path directly on disk (not `list_orphans` again —
                # a fresh registry-vs-disk diff would cost another `git
                # worktree list`, and would look identical to the first pass
                # for anything OTHER than what this loop just touched) and
                # retry any that are still there (e.g. an empty dir whose
                # first delete lost a transient Windows file-lock race)
                # instead of leaving it for a human to notice and re-run.
                stuck = [o for o in orphans if Path(o["path"]).exists()]
                if stuck:
                    # each of these was already counted FAILED in the loop
                    # above (its path is still there only because that first
                    # `remove_worktree_tree` call reported failure) — a fix
                    # here undoes that count instead of adding a duplicate.
                    _utf8_print(f"\nverify: {len(stuck)} orphan dir ยังไม่หายหลัง remove — retry")
                    for o in stuck:
                        removed, msg, _leftover = remove_worktree_tree(Path(o["path"]))
                        if removed and not msg:
                            _utf8_print(f"  RETRY   REMOVED {o['path']}")
                            failed -= 1
                        else:
                            _utf8_print(f"  RETRY   FAILED: {o['path']} — {msg or 'ลบไม่ครบ'}")
                orphan_note = f"; ลบ orphan {len(orphans)} dir ({_fmt_bytes(total_bytes)})"
            elif do_nm_only:
                orphan_note = f"; ลบ node_modules ใน orphan {len(orphans)} dir"
            else:
                orphan_note = (
                    f"; พบ orphan {len(orphans)} dir ({_fmt_bytes(total_bytes)}) — ยังไม่ลบ "
                    "(ใส่ --orphans หรือ --orphans-node-modules-only)"
                )

        if not lines and not orphans:
            return {"ok": True, "msg": "0 cleaned"}
        return {"ok": failed == 0, "msg": f"{len(lines)} processed, {failed} failed{orphan_note}"}

    return {"ok": False, "msg": f"unknown worktree subcommand: {sub}"}


def _fmt_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f}{unit}" if unit != "B" else f"{int(size)}{unit}"
        size /= 1024
    return f"{size:.1f}TB"


def cmd_disk(args: argparse.Namespace) -> dict:
    """`takkub disk` — categorized DATA_HOME usage report (safe/review/never).

    Pure-local (no orchestrator socket, same rationale as `worktree`): reads
    straight off disk + git state so it works even with the cockpit closed.
    Available to every pane (read-only) — mutation lives in `prune`.
    """
    from .disk_usage import disk_report

    report = disk_report()
    if getattr(args, "json", False):
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return {"ok": True, "msg": f"{_fmt_bytes(report['total_bytes'])} total"}

    _utf8_print(f"DATA_HOME: {report['data_home']}")
    _utf8_print(f"total: {_fmt_bytes(report['total_bytes'])}\n")
    for c in sorted(report["categories"], key=lambda c: -c["size_bytes"]):
        tag = {"safe": "safe  ", "review": "review", "never": "never "}[c["level"]]
        _utf8_print(
            f"  [{tag}] {_fmt_bytes(c['size_bytes']):>9}  {c['file_count']:>7} files  "
            f"{c['key']:<20} {c['label']}"
        )
        if c.get("detail"):
            _utf8_print(f"           {c['detail']}")
    wt = report["worktrees"]
    if wt["orphan"] or wt["registered"]:
        _utf8_print("\nworktrees:")
        for r in wt["orphan"]:
            if r.get("prune_bucket") == "review":
                _utf8_print(
                    f"  ORPHAN? {_fmt_bytes(r['size_bytes']):>8}  {r['path']}"
                    "  (มีไฟล์ source/uncommitted/commit ค้าง — ต้อง review ก่อนลบ)"
                )
            else:
                _utf8_print(f"  ORPHAN  {_fmt_bytes(r['size_bytes']):>8}  {r['path']}")
        for r in wt["registered"]:
            flags = []
            if r.get("dirty"):
                flags.append("dirty")
            if r.get("ahead"):
                flags.append(f"{r['ahead']} ahead")
            if r.get("pane_active"):
                flags.append("pane-active?")
            _utf8_print(
                f"  LIVE   {_fmt_bytes(r['size_bytes']):>9}  {r.get('branch', ''):<28} "
                f"{(' · '.join(flags) or 'clean'):<24} {r['path']}"
            )
    return {"ok": True, "msg": f"{_fmt_bytes(report['total_bytes'])} total"}


def cmd_prune(args: argparse.Namespace) -> dict:
    """`takkub prune` — delete reclaimable DATA_HOME categories (lead only).

    Dry-run by default; requires --yes to actually delete. Never touches a
    `never`-level category regardless of --category. Pure-local, same as
    `disk`/`worktree` — no orchestrator socket involved.
    """
    from .disk_usage import VALID_CATEGORIES, prune

    categories = None
    if args.category:
        categories = [c.strip() for c in args.category.split(",") if c.strip()]
        unknown = [c for c in categories if c not in VALID_CATEGORIES]
        if unknown:
            return {
                "ok": False,
                "msg": f"unknown --category {unknown}; valid: {', '.join(VALID_CATEGORIES)}",
            }

    result = prune(
        categories=categories,
        level=args.level,
        older_than_days=args.older_than,
        dry_run=not args.yes,
        include_live=bool(args.include_live),
    )

    for cat in result["categories"]:
        verb = "would remove" if cat["dry_run"] else "removed"
        bytes_field = cat["would_free_bytes"] if cat["dry_run"] else cat["freed_bytes"]
        _utf8_print(
            f"  [{cat['level']}] {cat['category']:<18} {verb} {cat['target_count']} "
            f"({_fmt_bytes(bytes_field)})"
        )
        if cat["category"] == "orphan-worktrees-review":
            # #132: this bucket can hold real source/uncommitted/unmerged
            # content — always show exactly what would disappear, dry-run or
            # not, so --yes is never fired blind.
            for t in cat.get("targets", []):
                _utf8_print(f"           - {t}")
        for s in cat["skipped"]:
            _utf8_print(f"           skip: {s}")
        for e in cat["errors"]:
            _utf8_print(f"           error: {e}")
    for r in result["refusals"]:
        _utf8_print(f"  REFUSED: {r}")

    total_field = (
        result["total_would_free_bytes"] if result["dry_run"] else result["total_freed_bytes"]
    )
    verb = "would free" if result["dry_run"] else "freed"
    msg = f"{verb} {_fmt_bytes(total_field)}"
    if result["dry_run"] and total_field:
        msg += " (dry-run — pass --yes to actually delete)"
    return {"ok": result["ok"], "msg": msg}


def cmd_send(args: argparse.Namespace) -> dict:
    """`takkub send --to <role> <msg>` — the normal pane-to-pane messaging
    IPC. `--to user --file <path>` (#390) is CLI-level sugar, not a real
    pane: there is no "user" role for `orchestrator.send()` to route to, so
    this branch never touches that IPC at all — it republishes `--file`
    through `takkub report publish --send` (`cmd_report`) instead, with
    `msg` (if given) reused as the report's `--label`. Kept as a thin
    redirect rather than teaching `orchestrator.send()`/`Orchestrator.send`'s
    pane-liveness/delivery-manager logic about a pseudo-role that was never
    part of that model."""
    msg_text, msg_err = _resolve_text_or_file(
        getattr(args, "msg", None),
        getattr(args, "from_file", None),
        positional_name="msg",
        file_flag="--from-file",
        required=False,
    )
    if msg_err:
        return {"ok": False, "msg": msg_err}
    args.msg = msg_text
    file_path = getattr(args, "file", None)
    if (args.to or "").strip().lower() == "user":
        if not file_path:
            return {
                "ok": False,
                "msg": "send --to user requires --file <path> (#390) — there is no 'user' "
                "pane to message with plain text; this delivers a file to the mobile PWA. "
                "Use `takkub report publish --send` directly for --expires/--name/etc.",
            }
        # `--to user --file` is sugar for `takkub report publish --send`, so
        # it must be gated exactly like `report` itself — `main()`'s outer
        # `_enforce_role_gate(args.command)` only ever sees "send" (not
        # "report") for this subcommand and would otherwise let any
        # teammate pane publish arbitrary local files to the reports store,
        # something `takkub report publish` directly could never do.
        gate_err = _enforce_role_gate("report")
        if gate_err:
            return {"ok": False, "msg": gate_err}
        report_args = argparse.Namespace(
            report_action="publish",
            file=file_path,
            name=None,
            project=getattr(args, "project", None),
            expires=None,
            label=args.msg or "",
            attachment=bool(getattr(args, "attachment", False)),
            send=True,
        )
        return cmd_report(report_args)
    if not (args.msg or "").strip():
        return {"ok": False, "msg": "send requires a message (or --to user --file <path>)"}
    _warn_deprecated_role(getattr(args, "to", None))
    kind = getattr(args, "kind", "instruction") or "instruction"
    resp = _request(
        _with_project(
            {
                "cmd": "send",
                "to": args.to,
                "msg": args.msg,
                "from": _from_role(),
                "kind": kind,
            }
        )
    )
    wait_s = float(getattr(args, "wait", _SEND_RECEIPT_WAIT_S) or 0.0)
    if getattr(args, "no_wait", False):
        wait_s = 0.0
    return _await_send_receipt(resp, args.to, wait_s)


# #1007: how long `takkub send` waits for the pane to show it took the
# message before answering. The submit-verify chain normally settles in 1-3 s;
# long enough to cover it, short enough not to stall a Lead turn.
_SEND_RECEIPT_WAIT_S = 8.0
_SEND_ID_RE = re.compile(r"\(id ([0-9a-f]{12})\)")


def _await_send_receipt(resp: dict, to_role: str, wait_s: float) -> dict:
    """Turn `send`'s "written, receipt pending" into an answer the caller can
    act on (#1007): wait up to *wait_s* for the message's own record to say
    the pane took it, and report what was actually observed — confirmed,
    failed (with the reason), or still unconfirmed after the wait. Reads the
    message log on disk; the cockpit is not asked again."""
    if not resp.get("ok") or wait_s <= 0:
        return resp
    m = _SEND_ID_RE.search(str(resp.get("msg", "")))
    if not m:
        return resp  # no pane open yet (stored for its spawn), or a shell pane
    msg_id = m.group(1)
    # Anything the cockpit added on its own lines (a "secret was stripped"
    # warning) must survive the rewording below.
    _head, _sep, extra = str(resp.get("msg", "")).partition("\n")
    extra = f"\n{extra}" if extra else ""
    from . import role_messages
    from .config import RUNTIME_DIR

    started = time.monotonic()
    rec: dict | None = None
    while True:
        rec = role_messages.find_record(RUNTIME_DIR, msg_id)
        state = str((rec or {}).get("state", ""))
        if state in ("delivered", "abandoned"):
            break
        if time.monotonic() - started >= wait_s:
            break
        time.sleep(0.4)
    elapsed = time.monotonic() - started
    state = str((rec or {}).get("state", ""))
    if state == "delivered":
        return {
            **resp,
            "msg": f"delivered to {to_role} (id {msg_id}) — pane รับข้อความแล้ว "
            f"(ยืนยันใน {elapsed:.1f}s){extra}",
        }
    if state == "abandoned":
        reason = str((rec or {}).get("abandoned_reason", "") or "ไม่ทราบสาเหตุ")
        return {
            "ok": False,
            "msg": f"ส่งไม่ถึง {to_role} (id {msg_id}): {reason} — "
            f"ดู `takkub messages --role {to_role}`",
            "exit_code": 1,
        }
    return {
        **resp,
        "msg": f"sent to {to_role} (id {msg_id}) — เขียนเข้า session แล้ว แต่ pane ยังไม่ยืนยัน"
        f"รับใน {elapsed:.0f}s (อาจกำลังรัน tool ยาว) · ยังไม่ถือว่าถึง — ตรวจด้วย "
        f"`takkub messages --role {to_role}`{extra}",
    }


def _resolve_role_arg(args: argparse.Namespace) -> tuple[str | None, str | None]:
    role = getattr(args, "role", None)
    pos = getattr(args, "role_pos", None)
    if role and pos and role != pos:
        return None, f"err: conflicting roles specified: {pos!r} vs --role {role!r}"
    resolved = role or pos
    if not resolved:
        return None, "err: role is required (specify role positionally or via --role)"
    return resolved, None


def cmd_close(args: argparse.Namespace) -> dict:
    role, err = _resolve_role_arg(args)
    if err:
        return {"ok": False, "msg": err}
    _warn_deprecated_role(role)
    req = {"cmd": "close", "role": role, "from": _from_role()}
    if getattr(args, "cancel", False):
        # #1068: close AND record the task as cancelled (not FAILED).
        req.update(cancel=True, reason=getattr(args, "reason", "") or "")
    return _request(_with_project(req))


def cmd_close_all(_: argparse.Namespace) -> dict:
    return _request(_with_project({"cmd": "close-all", "from": _from_role()}))


def cmd_restart(_: argparse.Namespace) -> dict:
    """Full cockpit restart from the terminal — no button needed. State/tabs/
    session snapshot persist first, then the app relaunches and panes respawn."""
    return _request(_with_project({"cmd": "restart", "from": _from_role()}))


def _done_note_from_args(args: argparse.Namespace) -> tuple[str, str]:
    """#911: `--note-file` (resend a saved note) and `--screenshot PATH`
    (the flag agents keep reaching for) fold into the note text, so neither
    shape makes argparse drop the whole report."""
    note = args.note or ""
    note_file = getattr(args, "note_file", None)
    if note_file:
        try:
            note = Path(note_file).read_text(encoding="utf-8")
        except OSError as exc:
            return "", f"could not read --note-file: {exc}"
    shots = [str(Path(p).expanduser().resolve()) for p in getattr(args, "screenshot", None) or []]
    if shots:
        note = "\n".join([note.rstrip(), *(f"screenshot: {p}" for p in shots)]).strip()
    return note, ""


def _save_done_outbox(note: str) -> Path | None:
    """Keep a done note the orchestrator did not confirm, so a timeout never
    loses the report (#911). One file per attempt; never overwritten."""
    from datetime import datetime

    from .config import RUNTIME_DIR

    outbox = RUNTIME_DIR / "done-outbox"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = outbox / f"{_from_role() or 'pane'}-{stamp}.md"
    try:
        outbox.mkdir(parents=True, exist_ok=True)
        path.write_text(note, encoding="utf-8")
    except OSError:
        return None
    return path


# #997/#1000: before it answers, the cockpit computes the done digest's git
# facts and — for an impact-gated task — hashes every changed/untracked file
# for the revision check. On a big repo that passed the generic 15 s ceiling:
# the pane was told "timed out", retried, and the duplicate landed on a retired
# session (done-auth-rejected) while the FIRST done had already reached Lead.
_DONE_RESPONSE_TIMEOUT_S = 90.0


def _send_done(note: str, args: argparse.Namespace) -> dict:
    return _request(
        _with_project(
            {
                "cmd": "done",
                "from": _from_role(),
                "note": note,
                # #296: --blocked implies a non-success outcome (the task did
                # NOT get done) but carries the reason that it could not RUN,
                # which routes to a human instead of back to a role.
                "failed": bool(getattr(args, "fail", False))
                or bool(getattr(args, "blocked", False)),
                "blocked": bool(getattr(args, "blocked", False)),
                # #1068: stopped on purpose — neither done nor FAILED.
                "cancelled": bool(getattr(args, "cancelled", False)),
                "force": bool(getattr(args, "force", False)),
            }
        ),
    )


def _outcome_flag_conflict(args: argparse.Namespace) -> str:
    if getattr(args, "cancelled", False) and (
        getattr(args, "fail", False) or getattr(args, "blocked", False)
    ):
        return "--cancelled cannot be combined with --fail/--blocked (pick one outcome)"
    return ""


def _probe_keep_reason(usage) -> str:
    """Why a provider probe did NOT clear a quota-hit (#986), one clause."""
    from . import auto_resume
    from .provider_usage import STATUS_ACTIVE

    if usage is None or getattr(usage, "status", None) != STATUS_ACTIVE:
        return f"probe status={getattr(usage, 'status', None)} — ไม่ยืนยันว่าใช้ได้"
    threshold = auto_resume.QUOTA_REPROBE_EXHAUSTED_PERCENT
    parts: list[str] = []
    for w in getattr(usage, "windows", None) or ():
        if not isinstance(w, dict):
            continue
        util = w.get("utilization")
        label = str(w.get("name") or "?")
        if not isinstance(util, (int, float)):
            parts.append(f"window {label} ไม่มีตัวเลข")
        elif util >= threshold:
            parts.append(f"window {label} ใช้ไป {util:.0f}%")
    return " · ".join(parts)


def cmd_done(args: argparse.Namespace) -> dict:
    conflict = _outcome_flag_conflict(args)
    if conflict:
        return {"ok": False, "msg": conflict}
    base_note, error = _done_note_from_args(args)
    if error:
        return {"ok": False, "msg": error}
    args.note = base_note
    note, error = _note_with_impact_evidence(args)
    if error:
        return {"ok": False, "msg": error}
    _verify_before_done(note, args)
    global _response_timeout_override
    _response_timeout_override = _DONE_RESPONSE_TIMEOUT_S
    try:
        resp = _send_done(note, args)
    finally:
        _response_timeout_override = None
    # #1122: a connection that ends with no reply is the same unknown as a
    # timeout — the done may already be recorded.
    if not resp.get("ok") and any(
        marker in str(resp.get("msg") or "")
        for marker in (
            "timed out waiting for orchestrator response",
            "no response from orchestrator",
        )
    ):
        # Not retried here: a timed-out request may still be processed once
        # the cockpit's main thread frees up, and a blind resend would report
        # the same task twice.
        saved = _save_done_outbox(note)
        if saved is not None:
            flags = " --fail" if getattr(args, "fail", False) else ""
            flags += " --blocked" if getattr(args, "blocked", False) else ""
            flags += " --cancelled" if getattr(args, "cancelled", False) else ""
            resp = {
                **resp,
                "msg": f"{resp.get('msg')} — the note is saved at {saved}. Check "
                "`takkub list` in a minute (the report may still arrive); if your task "
                f'is still working, resend: takkub done --note-file "{saved}"{flags}',
            }
    if resp.get("ok") and _from_role():
        try:
            from . import verify_ladder

            ok = not any(getattr(args, f, False) for f in ("fail", "blocked", "cancelled"))
            ok = ok and not verify_ladder.split_findings(note)[0]
            verify_ladder.finish_round(_verify_project(), _from_role(), ok)
        except Exception as exc:
            print(f"warn: verify ladder not recorded: {exc}", file=sys.stderr)
    return resp


def _verify_before_done(note: str, args: argparse.Namespace) -> None:
    """#1094, never blocks a report: a checker's `--fail` whose only findings
    are BACKLOG ones is a PASS; a fixer's report carries the verify level of
    what it changed to the Lead's done notice."""
    role = (_from_role() or "").split("#", 1)[0]
    if not role:
        return
    try:
        from . import verify_ladder

        if role not in verify_ladder.CHECKER_ROLES:
            verify_ladder.stash_notice(_verify_project(), _from_role(), os.getcwd())
            return
        if getattr(args, "fail", False) and verify_ladder.backlog_only(note):
            args.fail = False
            print("note: MUST-FIX ว่าง เหลือแต่ข้อ BACKLOG — รายงานนี้นับเป็น PASS", file=sys.stderr)
    except Exception as exc:
        print(f"warn: verify ladder skipped: {exc}", file=sys.stderr)


def cmd_verify_level(args: argparse.Namespace) -> dict:
    """`takkub verify-level` (#1094) — read-only: how much checking the changes
    since the batch's last PASS deserve; `--summary` for the end of a batch."""
    from . import verify_ladder

    project = _verify_project()
    if getattr(args, "summary", False):
        _utf8_print(verify_ladder.summary(project))
        return {"ok": True, "msg": "", "quiet": True}
    cwd = getattr(args, "cwd", None) or os.getcwd()
    found = verify_ladder.current_level(project, cwd)
    if found is None:
        return {"ok": True, "msg": "ยังไม่มีรอบที่ผ่านใน batch นี้ — รอบแรกรันตามปกติ"}
    level, why, files = found
    route = "รอบเต็มได้" if level == "full" else verify_ladder.short_route(level, files)
    return {"ok": True, "msg": f"verify level: {level} — {why}\n{route}"}


def cmd_ma(args: argparse.Namespace) -> dict:
    """(operator) run the standing maintenance checklist over this cockpit.

    Read-only by design — it reports what the checks found and the ordered plan
    that follows from them; deciding which findings to act on is Lead's call,
    not a script's. See `maintenance.py`.
    """
    from pathlib import Path

    from .maintenance import render_report, run_maintenance

    noise_threshold = getattr(args, "noise_threshold", None)
    report = run_maintenance(
        Path.cwd(),
        since_hours=float(getattr(args, "since_hours", 24.0)),
        include_network=not bool(getattr(args, "no_net", False)),
        noise_threshold_per_hour=(float(noise_threshold) if noise_threshold is not None else None),
    )
    if getattr(args, "json", False):
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(render_report(report))
    attention = len(report.needs_attention)
    return {
        "ok": True,
        "msg": ("ไม่มีอะไรต้องทำ" if not attention else f"{attention} หัวข้อต้องดูต่อ"),
        "quiet": True,
    }


def cmd_pm(args: argparse.Namespace) -> dict:
    """(PM pane / anyone) cross-project read-only report — see `pm_report`.
    Pure file reads: works whether or not a cockpit is running."""
    from . import backlog, pm_report

    action = getattr(args, "pm_action", "summary")
    if action == "send":
        # The only PM action that writes: it lands in another project's Lead
        # pane, so the cockpit checks the Lead token and the PM project.
        text, err = _resolve_text_or_file(
            getattr(args, "msg", None),
            getattr(args, "from_file", None),
            positional_name="msg",
            file_flag="--from-file",
            required=True,
        )
        if err:
            return {"ok": False, "msg": err}
        return _request(
            _with_project(
                {"cmd": "pm-send", "project": args.project, "msg": text, "from": _from_role()}
            )
        )
    if action == "projects":
        _utf8_print(pm_report.projects_table())
    elif action == "backlog":
        items = backlog.list_items(args.project)
        _utf8_print(
            "\n".join(backlog.render_line(it) for it in items) or f"{args.project}: ไม่มี backlog"
        )
    else:
        days = max(1, int(getattr(args, "days", 2) or 2))
        reports = pm_report.build(days, project=getattr(args, "project", None))
        _utf8_print(
            pm_report.render(reports, days, pending_only=bool(getattr(args, "pending", False)))
        )
    return {"ok": True, "msg": "", "quiet": True}


def cmd_lock(args: argparse.Namespace) -> dict:
    """(any pane) `takkub lock <name>` — advisory per-project lock around a
    shared resource (#430: two panes building into the same `web/.next`
    starved each other for 20+ min). Pure-local file lock under
    RUNTIME_DIR/locks/<project>/ — works even while the cockpit is wedged."""
    from . import resource_lock

    project = _from_project() or "default"
    holder = _from_role() or "terminal"
    if getattr(args, "list", False) or not getattr(args, "name", None):
        locks = resource_lock.list_locks(config.RUNTIME_DIR, project)
        if not locks:
            return {"ok": True, "msg": f"no locks held in project '{project}'"}
        lines = [resource_lock.format_lock_line(info) for info in locks]
        print("\n".join(lines))
        return {"ok": True, "msg": f"{len(locks)} lock(s) in project '{project}'"}
    try:
        ok, info, waited = resource_lock.acquire(
            config.RUNTIME_DIR,
            project,
            args.name,
            holder,
            ttl_s=float(getattr(args, "ttl", None) or resource_lock.DEFAULT_TTL_S),
            wait_s=float(getattr(args, "wait", None) or 0.0),
            note=getattr(args, "note", None) or "",
        )
    except resource_lock.LockError as exc:
        return {"ok": False, "msg": str(exc)}
    if ok:
        suffix = f" (waited {int(waited)}s)" if waited >= 1 else ""
        return {"ok": True, "msg": f"lock '{info.name}' acquired by {holder}{suffix}"}
    return {
        "ok": False,
        "exit_code": 3,
        "msg": (
            f"lock '{info.name}' is held by {info.holder} (pid {info.pid}, "
            f"{int(info.age_s())}s ago"
            + (f": {info.note}" if info.note else "")
            + ") — รอด้วย `--wait <sec>` หรือแจ้ง Lead ว่าชนกับ role นั้น "
            "(`takkub send --to lead ...`) แทนที่จะแย่ง resource เดียวกัน"
        ),
    }


def cmd_unlock(args: argparse.Namespace) -> dict:
    from . import resource_lock

    project = _from_project() or "default"
    holder = _from_role() or "terminal"
    force = bool(getattr(args, "force", False)) and holder in ("lead", "terminal")
    try:
        ok, msg = resource_lock.release(config.RUNTIME_DIR, project, args.name, holder, force=force)
    except resource_lock.LockError as exc:
        return {"ok": False, "msg": str(exc)}
    return {"ok": ok, "msg": msg}


def cmd_kill(args: argparse.Namespace) -> dict:
    """(lead) kill the processes running under another pane (#430) without
    hunting the PID chain by hand. `--pid` narrows to one process that must
    belong to that pane's tree; omitted = every live child of the pane."""
    role, err = _resolve_role_arg(args)
    if err:
        return {"ok": False, "msg": err}
    return _request(
        _with_project(
            {
                "cmd": "kill",
                "role": role,
                "pid": getattr(args, "pid", None),
                "from": _from_role(),
            }
        )
    )


def cmd_submit(args: argparse.Namespace) -> dict:
    """(lead) submit a draft stuck unsent in a pane's composer (#819) —
    Enter only, never a repaste; refused when the composer reads empty."""
    role, err = _resolve_role_arg(args)
    if err:
        return {"ok": False, "msg": err}
    return _request(_with_project({"cmd": "submit", "role": role, "from": _from_role()}))


def cmd_spawn_service(args: argparse.Namespace) -> dict:
    """(any pane) start a service that must OUTLIVE this pane (#429) — the
    cockpit spawns it outside every pane's job/process tree, so `takkub
    done`/`close` never take it down. `--list` shows this project's live
    services; stopping one is `takkub service-stop --name X` (Lead)."""
    if getattr(args, "list", False):
        return _request(_with_project({"cmd": "service-list", "from": _from_role()}))
    cmd_file = (getattr(args, "cmd_file", None) or "").strip()
    if cmd_file:
        # #645: git-bash/MSYS rewrites any argument that starts with "/" into
        # a Windows path before Python ever sees it ("/c" became
        # "C:/Program Files/Git/c"), so `-- cmd /c ...` reached the service
        # with mangled args and the process exited immediately. Reading the
        # argv from a file bypasses the shell entirely — one argument per
        # line, no quoting rules to get wrong.
        try:
            cmd = [
                line.strip()
                for line in Path(cmd_file).read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        except OSError as exc:
            return {"ok": False, "msg": f"--cmd-file read failed: {exc}"}
    else:
        cmd = list(getattr(args, "service_argv", None) or [])
        if cmd and cmd[0] == "--":
            cmd = cmd[1:]
    if not cmd:
        return {
            "ok": False,
            "msg": (
                "usage: takkub spawn-service --name <name> -- <cmd> [args...]\n"
                "       takkub spawn-service --name <name> --cmd-file <file>  "
                "(one argv element per line — use this from git-bash/WSL, where "
                "MSYS rewrites /flags into Windows paths; MSYS_NO_PATHCONV=1 works too)"
            ),
        }
    if os.environ.get("MSYSTEM") and not cmd_file:
        print(
            "note: git-bash/MSYS detected — arguments starting with '/' get rewritten into "
            "Windows paths before takkub sees them (#645). If the service misbehaves, rerun "
            "with MSYS_NO_PATHCONV=1 or pass --cmd-file.",
            file=sys.stderr,
        )
    name = getattr(args, "name", None) or Path(cmd[0]).stem
    return _request(
        _with_project(
            {
                "cmd": "spawn-service",
                "name": name,
                "argv": cmd,
                "cwd": getattr(args, "cwd", None) or os.getcwd(),
                "from": _from_role(),
            }
        )
    )


def cmd_service_stop(args: argparse.Namespace) -> dict:
    return _request(_with_project({"cmd": "service-stop", "name": args.name, "from": _from_role()}))


def cmd_progress(args: argparse.Namespace) -> dict:
    """(agent) report a status update to Lead WITHOUT ending the task.

    Unlike `done`, this never schedules the pane's teardown — use it for a
    long-running task (docker build, migration, e2e suite) that isn't
    finished yet but has something worth telling Lead. Calling `done` mid-
    task kills whatever subprocess is still running underneath the pane
    (#234) — `done` means the task is over, full stop."""
    return _request(
        _with_project({"cmd": "progress", "from": _from_role(), "note": args.note or ""})
    )


def cmd_end_session(args: argparse.Namespace) -> dict:
    return _request(
        _with_project({"cmd": "end-session", "from": _from_role(), "note": args.note or ""})
    )


def cmd_compose_keep(args: argparse.Namespace) -> dict:
    """#984: the user tells Lead to keep a project's stack up; Lead runs this."""
    return _request(
        _with_project(
            {"cmd": "compose-keep", "from": _from_role(), "off": bool(getattr(args, "off", False))}
        )
    )


def cmd_goal(args: argparse.Namespace) -> dict:
    """Set / show / clear the session objective (issue #50).

    `takkub goal "<objective>"` sets it; `takkub goal` (no arg) shows the
    current one; `takkub goal --clear` unsets it. The objective is prepended
    to every subsequent `takkub assign` task so parallel teammates share the
    same big picture and don't drift on scope."""
    return _request(
        _with_project(
            {
                "cmd": "goal",
                "from": _from_role(),
                "text": getattr(args, "text", None) or "",
                "clear": bool(getattr(args, "clear", False)),
            }
        )
    )


def cmd_preview(args: argparse.Namespace) -> dict:
    """`takkub preview open-url|open-file|close|status` (#365 phase 5) — IPC
    to the running cockpit's per-project Live Preview state, never a second
    UI process (`examples/PROPOSED_CLI.md`). Not lead-only — see
    `Orchestrator.preview_command`'s docstring for the trust-model reasoning."""
    action = args.preview_action
    resp = _request(
        _with_project(
            {
                "cmd": "preview",
                "action": action,
                "from": _from_role(),
                "url": getattr(args, "url", None),
                "path": getattr(args, "path", None),
                "device": getattr(args, "device", None),
            }
        )
    )
    if resp.get("ok") and action == "status":
        if resp.get("open"):
            print(
                f"  mode={resp.get('mode')} target={resp.get('target')} "
                f"device={resp.get('device')} approved={resp.get('approved')}"
            )
        else:
            print("  (no open preview)")
    return resp


def cmd_team(args: argparse.Namespace) -> dict:
    """`takkub team status|set|clear-override` (#512) — project team preset.

    `status` reads `team_preset.json` directly (no cockpit/IPC needed — same
    "works even without a live cockpit" shape as `doctor`), so it's usable in
    scripts/CI without a running pane. #735: it also folds the per-project
    Settings toggles in, so the roles it lists as assignable are the roles
    `takkub assign` will actually accept. `set`/`clear-override` change the
    LIVE orchestrator's state (so a running Lead pane gets the `[system]`
    broadcast) and therefore round-trip through the socket like `assign`.
    """
    from . import team_preset
    from .pipeline_config import disabled_roles as _disabled_roles_fn

    action = args.team_action
    project = _from_project()
    if action == "status":
        cfg = team_preset.current(project)
        standing = team_preset.current_preset_id(project)
        override = team_preset.active_override(project)
        print(f"  project={project or '(default)'}")
        print(f"  standing preset: {team_preset.label(standing)} ({standing})")
        if override:
            print(f"  active override (this task): {team_preset.label(override)} ({override})")
        print(f"  effective: {team_preset.label(cfg['preset'])} ({cfg['preset']})")
        print(f"  roles: {cfg['roles']}")
        print(f"  checker: {cfg['checker'] or '(none — self-verify)'}")
        print(f"  lead_may_implement: {cfg['lead_may_implement']}")
        print(f"  template: {cfg['template']}  exec_mode: {cfg['exec_mode']}")
        # #735: the preset roster above says nothing about the per-project
        # Settings toggles, so on a project with roles switched off it read as
        # "these roles are available" while `assign` rejected every one of them
        # (#735 shipped exactly that contradiction and Lead picked a role off
        # it). Report what assign would actually accept, using the same two
        # enforcement choke points assign itself uses.
        view = team_preset.status_roles(project, cfg)
        assignable = sorted(r for r, v in view.items() if v["assignable"])
        blocked = sorted(r for r, v in view.items() if not v["assignable"])
        print(f"  assignable now: {', '.join(assignable) or '(none)'}")
        if blocked:
            print(f"  blocked (assign ไม่ได้): {', '.join(blocked)}")
            for reason in sorted({view[r]["reason"] for r in blocked if view[r]["reason"]}):
                print(f"    · {reason}")
        _off = _disabled_roles_fn(project)
        if _off:
            print(f"  (disabled in Settings: {', '.join(_off)})")
        return {
            "ok": True,
            "msg": "ok",
            **cfg,
            "standing": standing,
            "override": override,
            "assignable_roles": assignable,
            "settings_disabled_roles": _off,
            "role_status": view,
        }
    if action == "suggest":
        # #510/#512 M2 (review 2026-09-07): routing_planner.suggest_team_size
        # had no way for Lead (a CLI-driving pane, not a Python caller) to
        # reach it — role-and-workflow.md told Lead to use it, but nothing
        # exposed it. Pure/local: no cockpit round-trip, advisory only.
        from . import routing_planner

        preset, reason = routing_planner.suggest_team_size(args.task)
        print(f"  suggest: {team_preset.label(preset)} ({preset})")
        print(f"  reason: {reason}")
        return {"ok": True, "msg": "ok", "preset": preset, "reason": reason}
    if action == "set":
        preset = str(args.preset).strip().lower()
        if preset == "custom":
            return {
                "ok": False,
                "msg": "custom preset needs a roles/checker payload — use Settings, not this CLI",
            }
        if preset not in team_preset.PRESET_IDS:
            return {
                "ok": False,
                "msg": f"--preset must be one of {', '.join(team_preset.PRESET_IDS)}",
            }
        return _request(
            _with_project({"cmd": "team", "action": "set", "preset": preset, "from": _from_role()})
        )
    # clear-override
    return _request(
        _with_project({"cmd": "team", "action": "clear-override", "from": _from_role()})
    )


def cmd_design_integrations(args: argparse.Namespace) -> dict:
    """`takkub design integrations status|enable|disable|doctor` (#373,
    GAP-014/015/016) — local command, no orchestrator IPC round-trip, same
    shape as `cmd_mcp`: `status` is read-only for everyone, `enable`/
    `disable` require Lead (same `_require_lead_for_pane_tools` gate `mcp
    allow`/`deny` already use — a design integration grant is a
    `pane_tools_policy` MCP-allowlist entry underneath, so it gets the same
    policy-change gate). A credential is stored via `SecretManager`
    (`core.secrets.manager`), never written to `projects.json` or any
    other project file."""
    from . import pane_tools_policy as ptp
    from .core.capabilities.design_integrations import (
        OPTIONAL_DESIGN_MCPS,
        integration_config_status,
        optional_design_mcp_status,
    )

    sub = args.integrations_action
    ids = {m.id for m in OPTIONAL_DESIGN_MCPS}

    if sub in ("enable", "disable"):
        gate_err = _require_lead_for_pane_tools(f"design integrations {sub}")
        if gate_err:
            return {"ok": False, "msg": gate_err}
        if args.role not in ptp.known_roles():
            return {"ok": False, "msg": f"unknown role {args.role!r}"}
        if args.integration_id not in ids:
            return {
                "ok": False,
                "msg": f"unknown integration {args.integration_id!r}. known: {', '.join(sorted(ids))}",
            }
        if sub == "enable" and args.integration_id == "penpot" and args.token and not args.base_url:
            # Validated BEFORE the policy mutation below — a rejected `enable`
            # must never leave the role granted with no way to build a client.
            return {"ok": False, "msg": "penpot requires --base-url together with --token"}

        fn = ptp.allow_item if sub == "enable" else ptp.deny_item
        if not fn(args.role, "mcps", args.integration_id):
            return {"ok": False, "msg": f"could not {sub} {args.integration_id!r} for {args.role}"}

        extra_msg = ""
        if sub == "enable" and args.token:
            from .core.secrets.manager import SecretManager

            if args.integration_id == "penpot":
                secret_value = json.dumps({"token": args.token, "base_url": args.base_url})
            else:  # reference-21st
                secret_value = json.dumps({"api_key": args.token, "base_url": args.base_url})
            SecretManager().set_secret(f"secret://{args.integration_id}/default", secret_value)

        if sub == "enable" and args.integration_id == "reference-21st":
            from .core.capabilities.design_integrations import register_twentyfirst_mcp

            if register_twentyfirst_mcp():
                extra_msg = " (registered @21st-dev/magic MCP server)"

        from . import shared_dev_tools as sdt

        sdt.regen_role_variants()
        return {"ok": True, "msg": f"{sub}d {args.integration_id!r} for {args.role}{extra_msg}"}

    if sub == "status":
        if args.integration_id is not None and args.integration_id not in ids:
            return {
                "ok": False,
                "msg": f"unknown integration {args.integration_id!r}. known: {', '.join(sorted(ids))}",
            }
        rows = optional_design_mcp_status(args.role) if args.role else OPTIONAL_DESIGN_MCPS
        for mcp in rows:
            if args.integration_id and mcp.id != args.integration_id:
                continue
            configured, detail = integration_config_status(mcp.id)
            enabled_str = (
                str(mcp.enabled_for_role) if args.role is not None else "n/a (pass --role)"
            )
            _utf8_print(
                f"{mcp.id:<16} enabled={enabled_str:<20} configured={configured!s:<6} {detail}"
            )
        # "design" is in _WRITE_COMMANDS_REQUIRE_CONFIRMATION (publish/approve/
        # revise need a real confirmation msg from the orchestrator) — this
        # subaction is a local read with nothing to confirm, so opt out via
        # quiet rather than fabricate a msg string nothing needs.
        return {"ok": True, "msg": "", "quiet": True}

    if sub == "doctor":
        from .doctor import check_design_integrations, format_report

        _utf8_print(format_report(check_design_integrations()))
        return {"ok": True, "msg": "", "quiet": True}

    return {"ok": False, "msg": f"unknown design integrations subcommand: {sub}"}


def cmd_design(args: argparse.Namespace) -> dict:
    """`takkub design publish|approve|revise` (#365 phase 5) — minimal
    artifact registry; publish also ensures the project's Preview shows it.
    `takkub design integrations ...` (#373) is a separate, local (non-IPC)
    action handled by `cmd_design_integrations`."""
    action = args.design_action
    if action == "integrations":
        return cmd_design_integrations(args)
    payload = _with_project({"cmd": "design", "action": action, "from": _from_role()})
    if action == "publish":
        payload["path"] = args.path
        payload["title"] = args.title
        payload["mode"] = args.mode
    else:
        payload["artifact_id"] = args.artifact_id
        if action == "revise":
            payload["feedback"] = args.feedback
    resp = _request(payload)
    artifact = resp.get("artifact") or {}
    if resp.get("ok") and artifact:
        print(f"  artifact_id={artifact.get('artifact_id')} status={artifact.get('status')}")
    return resp


def _load_remote_reports():
    """Dynamic import — same reason/pattern as `main_window.py::_boot`'s
    `importlib.import_module("agent_takkub.remote")`: the `remote-bolt-on-
    isolation` import-linter contract forbids `cli.py` from statically
    importing anything under `agent_takkub.remote` (a plain `from .remote
    import reports` here would be a contract violation), and this way
    `rm -rf remote/` degrades `takkub report` to a plain `ModuleNotFoundError`
    the caller turns into a clean "not installed" result instead of a
    traceback."""
    import importlib

    return importlib.import_module("agent_takkub.remote.reports")


def _push_report_to_mobile(
    *,
    name: str,
    url: str,
    label: str,
    size_bytes: int,
    attachment: bool,
    project: str | None,
) -> tuple[bool, str]:
    """#390: best-effort IPC round-trip to the running cockpit asking it to
    push `name` into the connected mobile PWA's live feed as a native
    attachment (`Orchestrator.push_report` -> `reportShared` signal ->
    `remote.notify.LeadNotifier` -> SSE `report` event), instead of the
    recipient having to tap an external link in an in-app browser that may
    not load it (#390's original complaint).

    Never raises — the caller (`cmd_report`) always still has the plain
    link to fall back to, so a cockpit that isn't running, isn't reachable,
    or rejects the request degrades to "here's why", not a crash."""
    payload = _with_project(
        {
            "cmd": "report-send",
            "name": name,
            "url": url,
            "label": label,
            "size_bytes": int(size_bytes),
            "attachment": bool(attachment),
            "from": _from_role(),
        }
    )
    if project:
        payload["project"] = project
    try:
        resp = _request(payload, response_timeout=5.0)
    except (RuntimeError, OSError) as exc:
        return False, f"cockpit ไม่ได้รันอยู่ตอนนี้ ({exc})"
    if not resp.get("ok"):
        return False, resp.get("msg") or "push failed"
    return True, resp.get("msg") or "pushed"


def cmd_report(args: argparse.Namespace) -> dict:
    """`takkub report publish|list|revoke|rotate|relink|build` (#367 Remote Reports + #626 report builder) —
    direct filesystem I/O against `remote/reports.py`'s store, no IPC to the
    running cockpit: the store lives under `RUNTIME_DIR/exports/<ns>/
    reports/`, and `remote/http_server.py`'s `/r/` route re-reads
    `_shares.json` on every request — nothing here needs the cockpit
    process to be running, so `publish`/`list`/`revoke`/`rotate` all still
    work with the cockpit closed (the printed remote-status line says
    whether the URL is actually reachable *right now*). Lead-only is
    enforced purely by the CLI role gate (`LEAD_ONLY_COMMANDS`, checked in
    `main()` before this ever runs) — there's no server in this path to add
    a second gate to.

    The one exception is `publish --send` (#390): pushing the report as a
    native attachment into the connected mobile PWA does need the live
    cockpit process (only it holds the SSE broadcaster), so that one branch
    makes a `report-send` IPC round-trip via `_push_report_to_mobile` —
    best-effort, and every failure (cockpit not running, remote off, IPC
    error) degrades to printing the plain link with a stated reason rather
    than failing the whole publish."""
    action = args.report_action

    # Handle build action (doesn't need remote reports)
    if action == "build":
        from agent_takkub.report_builder import (
            LINT_TEXT_ONLY_DISCLAIMER,
            ReportBuilder,
            size_warning,
        )

        try:
            builder = ReportBuilder(
                args.type, args.content, max_width=int(getattr(args, "max_width", 1440) or 1440)
            )

            # Lint if requested — blockers abort; warnings print and continue;
            # every lint run states the text-only limitation (#676).
            lint_warn_lines: list[str] = []
            if args.lint:
                blockers, warnings = builder.lint_customer_full()
                if blockers:
                    lines = ["Linting issues found:"]
                    for issue in blockers:
                        lines.append(f"  - {issue}")
                    for issue in warnings:
                        lines.append(f"  - (warn) {issue}")
                    lines.append(LINT_TEXT_ONLY_DISCLAIMER)
                    return {"ok": False, "msg": "\n".join(lines)}
                if warnings:
                    lint_warn_lines = [f"lint warn: {issue}" for issue in warnings]
                lint_warn_lines.append(LINT_TEXT_ONLY_DISCLAIMER)

            # Build report
            html = builder.build(
                title=args.title,
                subtitle=getattr(args, "subtitle", None),
                accent=getattr(args, "accent", None),
            )

            size_note = size_warning(html, int(getattr(args, "max_bytes", 0) or 4 * 1024 * 1024))

            # Output
            if args.out:
                Path(args.out).write_text(html, encoding="utf-8")
                size_kb = round(len(html.encode("utf-8")) / 1024)
                msg_lines = [f"Built {args.type} report", f"Wrote {args.out} ({size_kb} KB)"]
                msg_lines.extend(lint_warn_lines)
                if size_note:
                    msg_lines.append(size_note)
                return {"ok": True, "msg": "\n".join(msg_lines)}
            else:
                for _ln in (*lint_warn_lines, size_note):
                    if _ln:
                        print(_ln, file=sys.stderr)
                return {"ok": True, "msg": html}
        except Exception as e:
            return {"ok": False, "msg": f"build failed: {e}"}

    if action == "check":
        import tempfile

        from agent_takkub.report_builder import check_report_file

        out_dir = args.out or str(
            Path(os.environ.get("TAKKUB_ARTIFACTS_DIR") or tempfile.gettempdir()) / "report-check"
        )
        try:
            ok, lines = check_report_file(
                args.file, out_dir, playwright=getattr(args, "playwright", None)
            )
        except Exception as e:
            return {"ok": False, "msg": f"check failed: {e}"}
        return {"ok": ok, "msg": "\n".join(lines)}

    try:
        reports_mod = _load_remote_reports()
    except ModuleNotFoundError:
        return {
            "ok": False,
            "msg": "remote/ is not installed in this build — Remote Reports unavailable",
        }

    project = getattr(args, "project", None) or _from_project()
    if not project:
        try:
            project, _ = config.active_project()
        except Exception:
            project = None

    def _url(name: str, token: str) -> str:
        try:
            project_ns = config.validate_name(project or "default", "project")
        except ValueError:
            return ""
        return reports_mod.build_url(project_ns, name, token)

    status_line = reports_mod.remote_status_text()
    try:
        if action == "publish":
            name = args.name or Path(args.file).name
            if args.name and not Path(args.name).suffix:
                # #425: `--name report-2026-08-28` used to die with
                # "unsupported extension ''" — the caller almost always means
                # "this name, same type as the source file".
                name = args.name + Path(args.file).suffix.lower()
            record, warnings = reports_mod.publish(
                args.file,
                name,
                project,
                expires=args.expires,
                label=args.label,
                attachment=bool(getattr(args, "attachment", False)),
            )
            url = _url(record.name, record.token)
            lines = [status_line]
            lines.append(
                f"URL: {url}"
                if url
                else "(local file only — remote public_url/secret_path not set up yet)"
            )
            lines.extend(f"warning: {w}" for w in warnings)
            if getattr(args, "send", False):
                if not url:
                    lines.append("push: ข้าม — ยังไม่มี public URL ให้ส่ง (ตั้งค่า remote ก่อน)")
                elif "เปิดอยู่" not in status_line:
                    lines.append(f"push: ข้าม — {status_line}")
                else:
                    try:
                        size_bytes = Path(args.file).stat().st_size
                    except OSError:
                        size_bytes = 0
                    pushed, push_msg = _push_report_to_mobile(
                        name=record.name,
                        url=url,
                        label=record.label,
                        size_bytes=size_bytes,
                        attachment=record.attachment,
                        project=project,
                    )
                    status = "ส่งเข้ามือถือแล้ว" if pushed else "fallback (ใช้ลิงก์แทน)"
                    lines.append(f"push: {status} — {push_msg}")
            return {"ok": True, "msg": "\n".join(lines), "name": record.name, "url": url}
        if action == "list":
            from datetime import datetime

            records = reports_mod.list_shares(project)
            lines = [status_line]
            if not records:
                lines.append("(no published reports)")
            cfg_mtime = reports_mod.remote_config_mtime()
            for r in records:
                lines.append(
                    f"  {r.name}  label={r.label or '-'}  created={r.created}  "
                    f"expires={r.expires or 'never'}"
                )
                url = _url(r.name, r.token)
                if url:
                    lines.append(f"    {url}")
                # #451: a link minted before remote.json's last edit may have
                # been rotated out from under it (secret_path change, re-pair).
                # `remote_config_mtime` only ever exposes a timestamp — never
                # secret_path itself.
                try:
                    created_ts = datetime.fromisoformat(r.created).timestamp()
                except (ValueError, TypeError):
                    created_ts = None
                if cfg_mtime is not None and created_ts is not None and created_ts < cfg_mtime:
                    lines.append(
                        "    ⚠ publish ก่อนการตั้งค่า remote แก้ล่าสุด — ลิงก์นี้อาจตายแล้ว "
                        "ลอง `takkub report relink`"
                    )
            return {"ok": True, "msg": "\n".join(lines)}
        if action == "index":
            import webbrowser
            from datetime import datetime

            from agent_takkub.report_builder import build_reports_index

            def _local(iso: str | None, empty: str) -> str:
                if not iso:
                    return empty
                try:
                    return datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
                except (ValueError, TypeError):
                    return str(iso)

            cfg_mtime = reports_mod.remote_config_mtime()
            rows = []
            for ns, r in reports_mod.list_all_shares():
                try:
                    created_ts = datetime.fromisoformat(r.created).timestamp()
                except (ValueError, TypeError):
                    created_ts = None
                rows.append(
                    {
                        "project": ns,
                        "name": r.name,
                        "label": r.label,
                        "created": _local(r.created, "-"),
                        "expires": _local(r.expires, "ไม่หมดอายุ"),
                        "url": reports_mod.build_url(ns, r.name, r.token),
                        "expired": not reports_mod.is_active(r),
                        "stale": cfg_mtime is not None
                        and created_ts is not None
                        and created_ts < cfg_mtime,
                    }
                )
            remote_up = reports_mod.remote_is_up()
            page = build_reports_index(
                rows, remote_up=remote_up, generated=datetime.now().strftime("%Y-%m-%d %H:%M")
            )
            out = Path(args.out or config.RUNTIME_DIR / "exports" / "_report-index" / "index.html")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(page, encoding="utf-8")
            active = [r for r in rows if not r["expired"]]
            lines = [
                status_line,
                f"รายงานที่เผยแพร่ {len(rows)} ใบ ใน {len({r['project'] for r in rows})} โปรเจค "
                f"(ยังไม่หมดอายุ {len(active)} ใบ)",
                f"หน้าสรุป: {out}",
            ]
            if getattr(args, "open", False):
                webbrowser.open(out.resolve().as_uri())
                lines.append("เปิดในเบราว์เซอร์แล้ว")
            return {"ok": True, "msg": "\n".join(lines)}
        if action == "relink":
            records = [r for r in reports_mod.list_shares(project) if reports_mod.is_active(r)]
            lines = [status_line]
            if not records:
                lines.append("(no active published reports)")
            relinked = 0
            for r in records:
                url = _url(r.name, r.token)
                if not url:
                    continue
                relinked += 1
                lines.append(f"  {r.name}  label={r.label or '-'}")
                lines.append(f"    {url}")
            # (#674) Remote off / secret reset → build_url returns "" for every
            # record and the loop above emits nothing — reporting ok:True there
            # said "success" for a command that did no work at all (and the
            # notice that suggests relink fires exactly when Remote just went
            # off). Fail loudly and say what to do instead.
            if records and relinked == 0:
                lines.append(
                    f"ออกลิงก์ใหม่ไม่ได้เลย (report รออยู่ {len(records)} ฉบับ) — "
                    "Remote ปิดอยู่/secret ยังไม่ถูกออกใหม่ ให้เปิด Remote ก่อน "
                    "(เปิดคอกพิต → Settings → Remote) แล้วค่อยรัน `takkub report relink` ซ้ำ"
                )
                return {"ok": False, "msg": "\n".join(lines)}
            return {"ok": True, "msg": "\n".join(lines)}
        if action == "revoke":
            existed = reports_mod.revoke(args.name, project, delete=bool(args.delete))
            if not existed:
                return {"ok": False, "msg": f"no such report: {args.name}"}
            suffix = " (file deleted)" if args.delete else " (file kept)"
            return {"ok": True, "msg": f"revoked {args.name}{suffix}"}
        if action == "rotate":
            record = reports_mod.rotate(args.name, project)
            url = _url(record.name, record.token)
            lines = [status_line, f"rotated token for {record.name}"]
            if url:
                lines.append(f"URL: {url}")
            return {"ok": True, "msg": "\n".join(lines), "url": url}
        return {"ok": False, "msg": f"unknown report action: {action!r}"}
    except reports_mod.ReportError as exc:
        return {"ok": False, "msg": str(exc)}


def cmd_secrets_scrub(args: argparse.Namespace) -> dict:
    from .secret_redact import scrub_session_transcripts

    lock = None
    try:
        if args.apply:
            import tempfile

            from PyQt6.QtCore import QLockFile

            from .pane_guard import _instance_lock_key

            key = _instance_lock_key(config.DATA_HOME)
            lock_path = Path(tempfile.gettempdir()) / f"agent-takkub-cockpit-{key}.lock"
            lock = QLockFile(str(lock_path))
            if not lock.tryLock():
                return {
                    "ok": False,
                    "msg": "Stop this cockpit before applying transcript redaction.",
                }
        checked, changed = scrub_session_transcripts(
            config.RUNTIME_DIR / "sessions", args.date, apply=args.apply
        )
    except (OSError, ValueError) as exc:
        return {"ok": False, "msg": str(exc)}
    finally:
        if lock is not None and lock.isLocked():
            lock.unlock()
    return {
        "ok": True,
        "msg": f"scanned {checked}; {'redacted' if args.apply else 'would redact'} {changed}",
    }


def cmd_cleanup(args: argparse.Namespace) -> dict:
    """`takkub cleanup <target>` — explicit, opt-in removal of a leftover
    resource an older Takkub version installed. Only `openviking` exists
    today (docs/plans/remove-openviking-2026-08-24/07_RUNTIME_DATA_
    MIGRATION.md): the managed-local runtime a v1.5.0 install may have left
    under `~/.agent-takkub/services/openviking/`. Never silently deletes
    user data, never touches a process this cockpit didn't itself spawn —
    see `openviking_cleanup.py`'s module docstring."""
    if args.cleanup_target == "agents-md":
        return _cmd_cleanup_agents_md(args)
    if args.cleanup_target != "openviking":
        return {"ok": False, "msg": f"unknown cleanup target: {args.cleanup_target!r}"}

    from . import openviking_cleanup

    info = openviking_cleanup.report()
    if not info.exists:
        return {"ok": False, "msg": "no OpenViking managed runtime found — nothing to clean up"}

    purge = bool(getattr(args, "purge_data", False))
    if not getattr(args, "yes", False):
        lines = [
            f"OpenViking managed runtime found at {info.path} ({_fmt_bytes(info.size_bytes)})",
        ]
        if info.owned_pid is not None:
            lines.append(f"a Takkub-owned process is running (pid={info.owned_pid}) — will stop it")
        prompt = "remove the managed OpenViking runtime"
        prompt += " AND all indexed data/config" if purge else " (config/data are kept)"
        print("\n".join(lines))
        try:
            answer = input(f"{prompt}? [y/N] ").strip().lower()
        except EOFError:
            answer = "n"
        if answer not in ("y", "yes"):
            return {"ok": False, "msg": "cancelled"}

    openviking_cleanup.stop_owned_process()
    openviking_cleanup.remove(purge_data=purge)
    return {"ok": True, "msg": "removed" + (" (data purged)" if purge else " (config/data kept)")}


def _cmd_cleanup_agents_md(args: argparse.Namespace) -> dict:
    """`takkub cleanup agents-md` — sweep the takkub-managed AGENTS.md /
    GEMINI.md that spawns planted into every registered project path (and
    older versions never removed), so a CLI opened from an IDE in those
    projects stops reading itself as a cockpit pane. Only files whose first
    line carries the takkub-managed marker are ever deleted; a user-owned
    AGENTS.md is skipped. Live panes re-plant their own on the next spawn."""
    from .codex_agents_md import find_managed_context_files, remove_managed_context_files
    from .config import load_projects

    paths: list[str] = []
    try:
        for proj in (load_projects().get("projects") or {}).values():
            for path in (proj.get("paths") or {}).values():
                if isinstance(path, str) and path and path not in paths:
                    paths.append(path)
    except Exception as exc:
        return {"ok": False, "msg": f"could not read projects registry: {exc}"}
    for extra in getattr(args, "path", None) or []:
        if extra not in paths:
            paths.append(extra)

    found = find_managed_context_files(paths)
    if not found:
        return {
            "ok": True,
            "msg": "no takkub-managed AGENTS.md/GEMINI.md found — nothing to clean up",
        }

    lines = [f"{cwd}: {', '.join(names)}" for cwd, names in found.items()]
    if getattr(args, "dry_run", False):
        return {"ok": True, "msg": "would remove:\n" + "\n".join(lines)}
    if not getattr(args, "yes", False):
        print("takkub-managed context files found:\n" + "\n".join(lines))
        try:
            answer = input("remove them? (a running pane re-plants its own on next spawn) [y/N] ")
        except EOFError:
            answer = "n"
        if answer.strip().lower() not in ("y", "yes"):
            return {"ok": False, "msg": "cancelled"}

    removed_total = 0
    for cwd in found:
        removed_total += len(remove_managed_context_files(cwd))
    return {"ok": True, "msg": f"removed {removed_total} file(s) from {len(found)} path(s)"}


_HARVEST_NOTE_MAX_PATHS = 40


def _compose_harvest_note(
    role: str,
    artifacts: list[dict],
    since_str: str,
    extra_note: str,
    other_active: list[str],
) -> str:
    """The done note a harvest synthesizes (#697): the artifact paths
    themselves (so the #433 screenshot gate sees real files instead of a
    bare count), the caller's evidence when given, and an explicit
    unattributed marker when other roles were active on the same root."""
    lines = [f"harvest: {len(artifacts)} artifact(s) modified since {since_str}"]
    if other_active:
        lines.append(f"unattributed: {', '.join(other_active)} also active on this project root")
    if extra_note:
        lines.extend(["", extra_note, ""])
    lines.append("artifacts:")
    for a in artifacts[:_HARVEST_NOTE_MAX_PATHS]:
        lines.append(f"- {a.get('path', '?')}")
    if len(artifacts) > _HARVEST_NOTE_MAX_PATHS:
        lines.append(f"- … {len(artifacts) - _HARVEST_NOTE_MAX_PATHS} more")
    return "\n".join(lines)


def cmd_harvest(args: argparse.Namespace) -> dict:
    """Scan artifact paths for a role that forgot `takkub done`, then optionally
    synthesize a done event via harvest-done IPC.

    Exit codes (returned in the dict as 'exit_code'):
      0 = done event synthesized
      1 = user declined or server error
      2 = role not running
      3 = no artifacts found
      4 = unattributed (another role active on the same root) and
          --auto-confirm without --note (#697)
    """
    from datetime import datetime

    payload: dict = _with_project({"cmd": "harvest", "role": args.role, "from": _from_role()})
    if getattr(args, "since", None):
        payload["since"] = args.since
    payload["limit"] = getattr(args, "limit", None) or 100

    resp = _request(payload)
    if not resp.get("ok"):
        msg = resp.get("msg", "harvest query failed")
        if "not running" in msg:
            return {"ok": False, "msg": msg, "exit_code": 2}
        return {"ok": False, "msg": msg, "exit_code": 1}

    artifacts = resp.get("artifacts") or []
    state = resp.get("state", "?")
    since_ts = resp.get("since_ts") or 0

    since_str = datetime.fromtimestamp(since_ts).strftime("%H:%M:%S") if since_ts else "?"

    if not artifacts:
        print(f"no artifacts found for '{args.role}' (state: {state}) since {since_str}")
        return {"ok": False, "msg": "no artifacts found", "exit_code": 3}

    print(f"\n[harvest] role: {args.role}  state: {state}  since: {since_str}")
    print(f"  {len(artifacts)} artifact(s) found:")
    for a in artifacts:
        rel = a.get("mtime_rel", "?")
        path = a.get("path", "?")
        print(f"  {rel:>10}  {path}")
    print()

    # #697: with another role active on the same project root the scan is
    # not evidence of THIS role's work — never auto-confirm on it.
    extra_note = (getattr(args, "note", None) or "").strip()
    other_active = resp.get("other_active") or []
    unattributed = resp.get("attribution") == "unattributed"
    if unattributed:
        print(
            f"⚠ unattributed: {', '.join(other_active)} also active on this project root — "
            "an mtime scan cannot tell whose files these are"
        )
    if unattributed and getattr(args, "auto_confirm", False) and not extra_note:
        return {
            "ok": False,
            "msg": (
                f"refusing --auto-confirm: artifacts are unattributed ({', '.join(other_active)} "
                f"also active on this root). Confirm interactively, or pass --note with "
                f"'{args.role}'s own evidence (files/screenshots it produced)"
            ),
            "exit_code": 4,
        }

    if getattr(args, "auto_confirm", False):
        answer = "y"
    else:
        try:
            answer = input(f"mark '{args.role}' as done? [Y/n] ").strip().lower() or "y"
        except EOFError:
            answer = "n"

    if answer not in ("y", "yes"):
        print("harvest cancelled")
        return {"ok": False, "msg": "user declined", "exit_code": 1}

    note = _compose_harvest_note(args.role, artifacts, since_str, extra_note, other_active)
    done_resp = _request(
        _with_project(
            {"cmd": "harvest-done", "role": args.role, "note": note, "from": _from_role()}
        )
    )
    if done_resp.get("ok"):
        print(f"ok: '{args.role}' marked as done ({len(artifacts)} artifact(s))")
        return {"ok": True, "msg": f"harvested {len(artifacts)} artifact(s)"}
    return {"ok": False, "msg": done_resp.get("msg", "harvest-done failed"), "exit_code": 1}


def _require_lead_for_task_admin(action: str) -> str | None:
    """Same rationale/shape as `_require_lead_for_pane_tools`: `task
    reconcile`/`task close` mutate the shared ledger for *any* role, so only
    Lead runs them — `task show` (read-only, self-scoped) stays open."""
    role = _from_role()
    if role is None:
        return None
    if role.lower() != "lead":
        return (
            f"only lead can run 'takkub {action}'. you are '{role}'.\n"
            f"       'takkub task show' stays open for everyone; ask lead to clean up the ledger."
        )
    return None


def cmd_messages(args: argparse.Namespace) -> dict:
    """`takkub messages --role <r>` — read back what `takkub send` actually
    did (issue #277).

    `send` reports that it queued a message, not that anyone read it, and a
    pane respawn can swallow one whole. This is the lookup that makes that
    checkable instead of a matter of trust: every message, its delivery state
    (queued / confirmed received / abandoned), and whether the cockpit had to
    re-send it after a respawn.
    """
    _warn_deprecated_role(getattr(args, "role", None))
    payload = {
        "cmd": "messages",
        "role": args.role,
        "limit": int(getattr(args, "limit", 20) or 20),
        "from": _from_role(),
    }
    if getattr(args, "drop", False):
        payload["drop"] = True
    resp = _request(_with_project(payload))
    if not resp.get("ok"):
        return {"ok": False, "msg": resp.get("msg", "messages failed"), "exit_code": 1}
    if getattr(args, "drop", False):
        return {"ok": True, "msg": resp.get("msg", "dropped")}
    lines = resp.get("lines") or []
    if not lines:
        print(f"[messages] ยังไม่มีข้อความที่ส่งถึง {args.role} ในโปรเจกต์นี้")
        return {"ok": True, "msg": "no messages"}
    for line in lines:
        _utf8_print(line)
    return {"ok": True, "msg": resp.get("msg", "messages")}


def cmd_task(args: argparse.Namespace) -> dict:
    """`takkub task show --role <r>` — print the full text of the last task
    assigned to `role` (issue #1 file-based task handoff).

    Works whether the assign pasted the task inline (short task, no handoff
    file) or a pointer (long task, read back from the on-disk handoff file)
    — the CLI always resolves to the full text either way.

    `takkub task reconcile [--dry-run]` / `takkub task close --role <r>
    [--force] [--dry-run]` are the issue #166 ledger-cleanup commands — a
    row can stick at "working" forever once the cockpit process that owned
    it exits, since only a live pane's done/close handler ever flips it.
    """
    _warn_deprecated_role(getattr(args, "role", None))
    if args.t_cmd == "impact":
        from .impact_contract import NO_GIT_HINT, NO_GIT_REVISION, git_revision_detail
        from .task_ledger import open_impact

        project = getattr(args, "project", None) or _from_project() or "default"
        active = open_impact(project, args.role)
        if active is None:
            return {
                "ok": False,
                "msg": f"no active task for {args.role} in {project}",
                "structured_output": True,
            }
        active["revision"], _why = git_revision_detail(active["cwd"], project)
        if active["revision"] == NO_GIT_REVISION:
            active["revision_note"] = NO_GIT_HINT  # #1070: say where it looked
        elif active["revision"] is None:  # #1071: never a bare null
            active["revision_note"] = (
                f"revision could not be read — {_why}; `done` rejects until it can"
            )
        # #1047: `done` only requires the checks this role owns; the rest stay
        # owed on the plan (leave them out, or report them `pending`).
        _plan = (active.get("impact") or {}).get("plan")
        if isinstance(_plan, dict):
            from .impact_contract import checks_owned_by

            _mine = checks_owned_by(_plan, args.role)
            active["your_checks"] = sorted(
                _mine if _mine is not None else {c["id"] for c in _plan["checks"]}
            )
        _utf8_print(json.dumps(active, ensure_ascii=False, indent=2))
        return {"ok": True, "msg": "", "quiet": True}
    if args.t_cmd == "show":
        resp = _request(
            _with_project({"cmd": "task-show", "role": args.role, "from": _from_role()})
        )
        if not resp.get("ok"):
            return {"ok": False, "msg": resp.get("msg", "task-show failed"), "exit_code": 1}
        task_file = resp.get("task_file")
        if task_file:
            print(f"[task file] {task_file}\n")
        _utf8_print(resp.get("task", ""))
        return {"ok": True, "msg": "task"}
    if args.t_cmd == "reconcile":
        gate_err = _require_lead_for_task_admin("task reconcile")
        if gate_err:
            return {"ok": False, "msg": gate_err}
        return _request(
            _with_project(
                {"cmd": "task-reconcile", "dry_run": bool(args.dry_run), "from": _from_role()}
            )
        )
    if args.t_cmd == "close":
        gate_err = _require_lead_for_task_admin("task close")
        if gate_err:
            return {"ok": False, "msg": gate_err}
        return _request(
            _with_project(
                {
                    "cmd": "task-close",
                    "role": args.role,
                    "force": bool(args.force),
                    "dry_run": bool(args.dry_run),
                    "from": _from_role(),
                }
            )
        )
    if args.t_cmd == "cancel":
        gate_err = _require_lead_for_task_admin("task cancel")
        if gate_err:
            return {"ok": False, "msg": gate_err}
        return _request(
            _with_project({"cmd": "task-cancel", "role": args.role, "from": _from_role()})
        )
    return {"ok": False, "msg": f"unknown task subcommand: {args.t_cmd}"}


def backlog_statuses() -> tuple[str, ...]:
    from . import backlog

    return backlog.STATUSES


def backlog_impacts() -> tuple[str, ...]:
    from . import backlog

    return backlog.IMPACTS


def backlog_severities() -> tuple[str, ...]:
    from . import backlog

    return backlog.SEVERITIES


def cmd_backlog(args: argparse.Namespace) -> dict:
    """`takkub backlog <add|list|show|done|block|defer|status|assign|start|pending|import>`
    — the project backlog (#684): work noticed but not yet done, kept across
    sessions so nothing gets dropped when the Lead session ends."""
    # #860: a bare `takkub backlog` lists instead of an argparse error.
    sub = args.b_cmd or "list"
    if sub == "add":
        payload = {
            "cmd": "backlog-add",
            "title": args.title,
            "detail": args.detail or "",
            "source": args.source or "",
            "files": args.file or [],
            "impact": args.impact,
            "severity": args.severity,
            "from": _from_role(),
        }
        return _request(_with_project(payload))
    if sub == "list":
        resp = _request(
            _with_project(
                {
                    "cmd": "backlog-list",
                    "status": getattr(args, "status", "") or "",
                    "from": _from_role(),
                }
            )
        )
        if resp.get("ok"):
            lines = resp.get("lines") or []
            done, total = resp.get("done", 0), resp.get("total", 0)
            print(f"backlog: {done}/{total} เสร็จ · {len(lines)} รายการที่แสดง")
            for ln in lines:
                print(f"  {ln}")
        return resp
    if sub == "show":
        resp = _request(_with_project({"cmd": "backlog-show", "id": args.id, "from": _from_role()}))
        if resp.get("ok"):
            _utf8_print(resp.get("detail", ""))
        return resp
    if sub == "defer" and getattr(args, "reason", ""):
        # #844: the reason is kept on the card and shown in `backlog pending`.
        return _request(
            _with_project(
                {
                    "cmd": "backlog-status",
                    "id": args.id,
                    "status": "deferred",
                    "reason": args.reason,
                    "from": _from_role(),
                }
            )
        )
    if sub in ("done", "defer"):
        return _request(
            _with_project({"cmd": f"backlog-{sub}", "id": args.id, "from": _from_role()})
        )
    if sub == "block":
        return _request(
            _with_project(
                {"cmd": "backlog-block", "id": args.id, "reason": args.reason, "from": _from_role()}
            )
        )
    if sub == "status":
        return _request(
            _with_project(
                {
                    "cmd": "backlog-status",
                    "id": args.id,
                    "status": args.status,
                    "reason": getattr(args, "reason", "") or "",
                    "from": _from_role(),
                }
            )
        )
    if sub == "assign":

        def read_card() -> str:
            from . import backlog

            card = backlog.get_item(_verify_project(), args.id) or {}
            return f"{card.get('title', '')}\n{card.get('detail', '')}"

        payload = {
            "cmd": "backlog-assign",
            "id": args.id,
            "role": args.role,
            "from": _from_role(),
        }
        return _behind_ladder(
            args,
            (args.role or "").strip().lower(),
            read_card,
            lambda: _request(_with_project(payload)),
        )
    if sub == "start":
        return _request(
            _with_project(
                {
                    "cmd": "backlog-start",
                    "id": args.id or "",
                    "title": args.title or "",
                    "from": _from_role(),
                }
            )
        )
    if sub == "pending":
        return _request(_with_project({"cmd": "backlog-pending", "from": _from_role()}))
    if sub == "import":
        import pathlib

        try:
            text = pathlib.Path(args.file).read_text(encoding="utf-8")
        except OSError as e:
            return {"ok": False, "msg": f"อ่านไฟล์ไม่ได้: {e}", "exit_code": 1}
        resp = _request(
            _with_project(
                {
                    "cmd": "backlog-import",
                    "text": text,
                    "source": args.source or args.file,
                    "from": _from_role(),
                }
            )
        )
        if resp.get("ok"):
            print(f"นำเข้า {resp.get('count', 0)} รายการจาก {args.file}")
        return resp
    return {"ok": False, "msg": f"unknown backlog subcommand: {sub}"}


def cmd_eval(args: argparse.Namespace) -> dict:
    """`takkub eval add|list|show|set|run|retire` — eval cases (docs/architecture/
    eval-loop.md). Direct file I/O + checks run in THIS process (no IPC, never
    the GUI thread); checks run only when someone types `eval run`."""
    from . import eval_cases as ev

    project = _from_project()
    if not project:
        try:
            project, _ = config.active_project()
        except Exception:
            project = None
    project = project or "default"
    sub = args.ev_cmd or "list"
    try:
        if sub == "add":
            source = {"backlog": args.backlog, "issue": args.issue, "fix_loop": args.fix_loop}
            case = ev.add_case(
                project,
                title=args.title,
                expected=args.expected,
                check=args.check,
                cwd=args.cwd or os.getcwd(),
                source=source,
                timeout_s=args.timeout,
            )
            return {"ok": True, "msg": f"{case['id']} added ({project})"}
        if sub == "list":
            cases = ev.list_cases(project, include_retired=getattr(args, "all", False))
            for c in cases:
                last = c.get("last_result")
                res = "-" if not last else ("pass" if last["passed"] else "FAIL")
                _utf8_print(f"  {c['id']}  {c['status']:<7} {res:<4}  {c['title']}")
            return {"ok": True, "msg": f"{len(cases)} case(s) in {project}"}
        if sub == "show":
            case = ev.get_case(project, args.id)
            if case is None:
                return {"ok": False, "msg": f"no case {args.id} in {project}"}
            _utf8_print(json.dumps(case, ensure_ascii=False, indent=1))
            return {"ok": True, "msg": args.id}
        if sub == "set":
            case = ev.update_case(
                project,
                args.id,
                title=args.title,
                expected=args.expected,
                check=args.check,
                cwd=args.cwd,
                timeout_s=args.timeout,
            )
            msg = f"{case['id']} updated (status {case['status']})"
            if case["status"] == "draft":
                lacking = [k for k in ("check", "cwd") if not case.get(k)]
                msg += f" — still a draft: missing {' and '.join(lacking)}"
            return {"ok": True, "msg": msg}
        if sub == "retire":
            ev.retire_case(project, args.id)
            return {"ok": True, "msg": f"{args.id} retired (kept)"}
        if sub == "run":

            def _announce(targets: list[dict], refused: list[dict]) -> None:
                # S4: cases.json is a plain file — show exactly what is about
                # to execute (and where) before anything runs.
                for c in targets:
                    _utf8_print(f"  run {c['id']}  cwd={c['cwd']}\n      $ {c['check']}")
                for r in refused:
                    _utf8_print(f"  REFUSED {r['id']}: {r['reason']}")
                sys.stdout.flush()

            ids = args.id or None
            confirm = getattr(args, "confirm", None)
            if not confirm:
                # S-1: step 1 never runs anything — a Bash-tool caller only
                # sees output after the command ends, so the plan IS the gate.
                targets, refused = ev.plan_run(project, ids)
                _announce(targets, refused)
                if not targets:
                    return {"ok": not refused, "msg": f"nothing to run ({project})"}
                token = ev.plan_token(project, targets)
                id_args = "".join(f" --id {i}" for i in (args.id or []))
                return {
                    "ok": True,
                    "msg": "plan only — nothing ran. Read every check above, then: "
                    f"takkub eval run{id_args} --confirm {token}",
                }
            out = ev.run_cases(project, ids, announce=_announce, confirm=confirm)
            rows = out["results"]
            for r in rows:
                state = "pass" if r["passed"] else ("TIMEOUT" if r["timed_out"] else "FAIL")
                mark = "  <<< ผ่าน→ไม่ผ่าน" if r["change"] == "REGRESSED" else ""
                _utf8_print(
                    f"  {r['id']}  {state:<7} {r['change']:<9} {r['rev'] or '-':<16} "
                    f"{r['duration_s']:>7}s  {out['titles'].get(r['id'], '')}{mark}"
                )
            failed = [r["id"] for r in rows if not r["passed"]]
            regressed = [r["id"] for r in rows if r["change"] == "REGRESSED"]
            msg = f"{len(rows) - len(failed)}/{len(rows)} passed ({project}, {out['at']})"
            if regressed:
                msg += f" — REGRESSED: {', '.join(regressed)}"
            refused = [r["id"] for r in out["refused"]]
            if refused:
                msg += f" — refused: {', '.join(refused)}"
            return {"ok": not failed and not refused, "msg": msg}
    except KeyError as e:
        return {"ok": False, "msg": f"no such case: {e.args[0]}"}
    except (ValueError, OSError) as e:
        return {"ok": False, "msg": str(e)}
    return {"ok": False, "msg": f"unknown eval subcommand: {sub}"}


def cmd_list(_: argparse.Namespace) -> dict:
    return _request(_with_project({"cmd": "list"}))


def _print_status_report(report: object) -> None:
    """Pretty-print the per-pane report returned by `takkub status`."""
    if not isinstance(report, dict):
        print("  project: ?")
        return
    project = report.get("project") or "?"
    panes = report.get("panes") or {}
    if not isinstance(panes, dict):
        panes = {}
    print(f"  project: {project}")
    for role, info in panes.items():
        if not isinstance(info, dict):
            info = {}
        # #263: display_state is the unified login-required/booting/
        # waiting-delivery/busy/unknown verdict — falls back to the raw
        # state for a report predating this key.
        state = info.get("display_state", info.get("state", "?"))
        # #680: a done report still queued toward Lead reads "done (unread)"
        # so Lead can tell a fresh unread report from an already-read done.
        if info.get("done_unread") and "done" in str(state):
            state = f"{state} (unread — รายงานยังไม่ถึง Lead pane)"
        stall = info.get("stall_minutes")
        human_ts = info.get("last_progress_human", "?")
        abs_ts = info.get("last_progress_abs", "?")
        stall_str = f" ⚠ stalled {stall}m" if stall is not None else ""
        blocked = info.get("blocked_reason")
        blocked_str = f" ⛔ blocked:{blocked}-prompt" if blocked else ""
        unconfirmed_str = " ❓ delivery unconfirmed" if info.get("delivery_unconfirmed") else ""
        print(f"\n  [{role}] {state}{stall_str}{blocked_str}{unconfirmed_str}")
        print(f"    last progress: {human_ts} ({abs_ts})")
        # #301: quota-stalled panes carry their own reset-window/marker
        # instead of a bare "working" — surface both so Lead doesn't have to
        # go read the pane itself to know why it's frozen.
        if state == "stalled:quota":
            quota_marker = info.get("quota_marker") or ""
            quota_human = info.get("quota_resets_human") or "?"
            marker_str = f' — "{quota_marker}"' if quota_marker else ""
            print(f"    ⏳ quota resets in {quota_human}{marker_str}")
        # (#412) A "queued:<reason>" display_state means a NEW task for this
        # role is sitting in the resource-governor's queue (e.g. it hit
        # heavy_project_limit) — name the reason and the blocking pane(s)
        # instead of leaving Lead to guess from the bare tag on the line above.
        if state.startswith("queued:"):
            wait_msg = info.get("resource_wait_message") or ""
            if wait_msg:
                print(f"    ⏳ {wait_msg}")
        # (#661) declared working but parked at an empty ready prompt for
        # minutes: it died mid-turn (API error) or finished without `done`.
        # Say so — "last progress: 3s ago" above is the footer repaint, not work.
        if state == "idle-at-prompt":
            print(
                "    ⚠ pane นั่งที่ prompt ว่างต่อเนื่องทั้งที่ยังนับว่า working —"
                " น่าจะตายกลางงาน (API error) หรือลืม `takkub done` · ดูจอแล้วสั่งต่อ"
            )
        model = info.get("model")
        if model:
            print(f"    model: {model}")
        is_exited = state == "exited" or info.get("state") == "exited"
        t_path = info.get("transcript_path")
        if t_path and is_exited:
            print(f"    transcript: {t_path}")
        hint = (info.get("exit_hint") or "").strip()
        if hint and is_exited:
            print("    exit hint:")
            for line in hint.splitlines()[-3:]:
                print(f"    │ {_clean_progress_line(line)[:120]}")
        else:
            tail = (info.get("transcript_tail") or "").strip()
            if tail:
                for line in tail.splitlines()[-3:]:
                    print(f"    │ {_clean_progress_line(line)[:120]}")
        shot = info.get("last_screenshot") or ""
        if shot:
            print(f"    screenshot: {shot}")
        done_evts = info.get("done_events") or []
        if done_evts:
            print(f"    done events: {', '.join(done_evts)}")


_INBOX_QUEUE_LABEL = {
    "digest": "digest (debounce window, ~60s)",
    "live": "live (ready-prompt delivery queue)",
    "durable": "durable (survives a restart)",
    "cancelled": "cancelled (delivery ถูกยกเลิก)",
    "missing": "missing (รายงานเขียนแล้วแต่หลุดจากคิวส่ง — #678)",
}


def _print_inbox_items(items: object) -> None:
    """Pretty-print the pending-report list returned by `takkub inbox`."""
    if not isinstance(items, list) or not items:
        print("  (nothing pending — every report has been delivered)")
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        role = item.get("role", "?")
        queue = _INBOX_QUEUE_LABEL.get(item.get("queue", ""), item.get("queue", "?"))
        confirmed = item.get("origin_confirmed")
        flag = " ⚠ unconfirmed origin — role respawned since queued" if confirmed is False else ""
        age = ""
        queued_ts = item.get("queued_ts")
        if isinstance(queued_ts, (int, float)):
            age_sec = max(0.0, time.time() - queued_ts)
            if age_sec < 60:
                age = f" · queued {int(age_sec)}s ago"
            elif age_sec < 3600:
                age = f" · queued {int(age_sec // 60)}m ago"
            else:
                age = f" · queued {int(age_sec // 3600)}h ago"
        print(f"\n  [{role}] · {queue}{age}{flag}")
        body = str(item.get("body", "")).strip()
        for line in body.splitlines():
            print(f"    │ {line}")


def cmd_status(args: argparse.Namespace) -> dict:
    _warn_deprecated_role(getattr(args, "role", None))
    payload = _with_project({"cmd": "status"})
    if getattr(args, "since", None):
        payload["since"] = args.since
    if getattr(args, "role", None):
        payload["role"] = args.role
    line = machine_load_line()
    if line:
        _utf8_print(line)
    return _request(payload)


def machine_load_line(state_path=None, *, now: float | None = None) -> str:
    """One line on the whole machine for `takkub status` (#1064): load, every
    working pane of EVERY project, and this machine's per-pane worker budget.
    A Lead sees only its own project's panes otherwise, and three projects
    each starting "one" heavy job is how the machine filled up. Empty when
    the cockpit has not written a fresh state file."""
    import json as _json
    import time as _time

    try:
        from .config import RUNTIME_DIR
        from .machine_load import worker_budget

        path = state_path or (RUNTIME_DIR / "machine-state.json")
        data = _json.loads(path.read_text(encoding="utf-8"))
        age = (now if now is not None else _time.time()) - float(data.get("ts") or 0)
        if not isinstance(data, dict) or age > 120:
            return ""
        ram, cpu = data.get("ram_percent"), data.get("cpu_percent")
        panes = [str(p) for p in (data.get("working_panes") or [])]
        parts = [
            f"RAM {ram:.0f}%" if isinstance(ram, (int, float)) else "RAM ?",
            f"CPU {cpu:.0f}%" if isinstance(cpu, (int, float)) else "CPU ?",
        ]
        if data.get("overloaded"):
            parts.append("OVERLOADED — งานหนักใหม่จะถูกพักคิว")
        parts.append(
            f"pane ที่ทำงานอยู่ทั้งเครื่อง {len(panes)}"
            + (f" ({', '.join(panes[:8])}{'…' if len(panes) > 8 else ''})" if panes else "")
        )
        parts.append(f"งบ worker ต่อ pane {worker_budget()}")
        return "[machine] " + " · ".join(parts)
    except Exception:
        return ""


def cmd_tail(args: argparse.Namespace) -> dict:
    """`takkub tail --role <r> [--lines N]` — read recent PTY output/transcript
    of a role, including exited panes (#541)."""
    role, err = _resolve_role_arg(args)
    if err:
        return {"ok": False, "msg": err, "exit_code": 1}
    _warn_deprecated_role(role)
    lines_n = getattr(args, "lines", 20) or 20
    resp = _request(
        _with_project(
            {
                "cmd": "tail",
                "role": role,
                "lines": int(lines_n),
                "from": _from_role(),
            }
        )
    )
    if not resp.get("ok"):
        return {"ok": False, "msg": resp.get("msg", "tail failed"), "exit_code": 1}
    path = resp.get("path")
    lines = resp.get("lines") or []
    if path:
        print(f"[{role}] {path}")
    if not lines:
        print(f"[{role}] (transcript is empty)")
    else:
        for line in lines:
            _utf8_print(line)
    return {"ok": True, "msg": resp.get("msg", "ok")}


def cmd_inbox(args: argparse.Namespace) -> dict:
    """(Lead) read the actual content of every done/FAILED report still
    sitting in the outbound-to-Lead pipeline instead of already written into
    Lead's pane — `takkub status` could only ever say "queued", not show
    what's in the queue (#231)."""
    payload = _with_project({"cmd": "inbox", "from": _from_role()})
    if getattr(args, "role", None):
        payload["role"] = args.role
    return _request(payload)


def cmd_wait(args: argparse.Namespace) -> dict:
    """(lead) block until every requested role's done/FAILED report has
    actually reached the Lead pane, --timeout elapses, or a blocking report
    from a role OUTSIDE --role interrupts the wait (#242, #253).

    This function IS the canned polling loop — see `lead_wait.py`'s module
    docstring for the rationale. It replaces the hand-rolled `takkub status`
    loops every Lead pane used to write for itself; it isn't one more
    example of writing one. No --role at all defaults to every role
    currently tracked by this project (same set `takkub list` shows, minus
    Lead itself).

    #253: a `wait --role X` used to be deaf for the entire --timeout to a
    FAILED/spawn-failed/etc. report from role Y it wasn't watching — the
    report reached Lead's pane eventually (nothing was lost, see
    lead_inbox.py), but only after this call finally returned, up to 30
    minutes late. `poll_wait`'s "interrupt" field ends this call the moment
    that happens; roles still in --role stay genuinely pending in their own
    panes, so re-run `takkub wait` (same or no --role) to resume watching
    them once the interrupting report has been dealt with.

    #265: the same interrupt field also fires — with `reason: "user_input"`
    — the moment the pane's OWNER types anything into it (submitted or
    still drafting) after this call started watching. Without this, owner
    keystrokes typed while `wait` is blocking just sit as queued CLI input,
    unprocessed until `wait` returns, up to the full --timeout — the owner
    outranks every teammate role and must never be the one left waiting.

    --cancel (#249 item 5) skips begin/poll entirely and just releases
    whatever wait registration is active for this project — the cleanup
    path for a wait that's stuck watching a role that will never resolve
    (or one the caller simply no longer wants to keep blocking on).

    #357: a `reason: "user_input"` interrupt cannot always be trusted as
    "the owner actually typed something" — the same `_on_pane_input` choke
    point that stamps `_lead_last_user_input_ts` also carries terminal
    auto-replies (e.g. a cursor-position/device-attributes response the
    embedded xterm.js emits through its one public `onData` event when the
    Lead pane's own TUI redraws after a cockpit-injected digest/banner/
    notice — that echo is indistinguishable from a real keystroke at the
    widget layer, which has no API to tag it otherwise). `--no-interrupt`
    is the escape hatch: instead of stopping on that specific reason, this
    loop quietly re-attaches to whatever roles are still pending and keeps
    polling — a genuine blocking report from an outside role (plain
    `interrupt`, no `reason`) still stops the wait immediately, unaffected.

    #410: a `wait-poll` that comes back "no longer active" most commonly
    means the cockpit process itself restarted while this call was blocked
    (`_active_waits` is in-memory only — the successor process has no record
    of *wait_id*), but is server-side indistinguishable from an explicit
    `takkub wait --cancel` run elsewhere (see `poll_wait`'s docstring) — so
    this loop never auto-resumes on it, only enriches the error with the
    exact command to resume watching whatever roles were still pending.
    """
    if getattr(args, "cancel", False):
        result = _request(_with_project({"cmd": "wait-cancel", "from": _from_role()}))
        print(f"[wait] {result.get('msg', 'cancel requested')}")
        return result

    raw_timeout = getattr(args, "timeout", None)
    timeout = raw_timeout or _WAIT_DEFAULT_TIMEOUT_S
    timeout = max(_WAIT_MIN_TIMEOUT_S, min(float(timeout), _WAIT_MAX_TIMEOUT_S))
    # #612: a caller-requested --timeout above the hard ceiling used to be
    # clamped silently — Lead would compute against the value it asked for
    # (e.g. "should be done well before 3000s") and get surprised by a
    # return at 1800s instead. Warn once, up front, with the exact clamped
    # value and how to keep waiting past it.
    if raw_timeout is not None and float(raw_timeout) > _WAIT_MAX_TIMEOUT_S:
        print(
            f"warn: --timeout {int(float(raw_timeout))} เกินเพดาน {int(_WAIT_MAX_TIMEOUT_S)}s "
            f"— ใช้ {int(_WAIT_MAX_TIMEOUT_S)}s (ตั้ง wait ใหม่ต่อได้เมื่อหมด)"
        )
    no_interrupt = getattr(args, "no_interrupt", False)
    wait_all = getattr(args, "wait_all", False)
    requested_roles = _split_role_args(getattr(args, "role", None))
    _warn_deprecated_role(requested_roles)

    begin = _request_with_retry(
        _with_project(
            {
                "cmd": "wait-begin",
                "roles": requested_roles,
                "timeout": timeout,
                "from": _from_role(),
            }
        )
    )
    if not begin.get("ok"):
        return {**begin, "exit_code": _WAIT_EXIT_ERROR}

    wait_id = begin.get("wait_id")
    roles = begin.get("roles") or []
    if begin.get("attached"):
        print(f"[wait] attached to an existing wait already covering: {', '.join(roles)}")
    else:
        print(f"[wait] watching: {', '.join(roles)} (timeout {int(timeout)}s)")

    start = time.time()
    interval = _WAIT_POLL_INTERVAL_S
    last: dict = {}
    last_pending_keys: set[str] = set(roles)
    last_heartbeat = start
    interrupted_by: dict | None = None
    seen_interrupts: set[tuple] = set()
    try:
        while True:
            poll = _request_with_retry(
                _with_project({"cmd": "wait-poll", "wait_id": wait_id, "from": _from_role()})
            )
            if not poll.get("ok"):
                # #410: the most common real-world cause of "no longer
                # active" is the cockpit process itself restarting while
                # this `takkub wait` was blocked — `_active_waits` lives in
                # orchestrator memory only, so the successor process comes
                # up with no record of *wait_id* at all, indistinguishable
                # (by design — see `poll_wait`'s docstring) from an explicit
                # `takkub wait --cancel` run elsewhere. Auto-resuming would
                # silently defeat that cancel, so instead hand back the exact
                # command to resume watching whatever was still pending —
                # never left as a bare, actionable-less error.
                if "no longer active" in (poll.get("msg") or ""):
                    resume_roles = sorted(last_pending_keys) or roles
                    role_flags = " ".join(f"--role {r}" for r in resume_roles)
                    poll = {
                        **poll,
                        "msg": (
                            f"{poll.get('msg')} — most likely the cockpit restarted while "
                            "this wait was blocked (could also be an explicit "
                            "`takkub wait --cancel` from another pane). resume watching "
                            f"with: takkub wait {role_flags}".rstrip()
                        ),
                    }
                return {**poll, "exit_code": _WAIT_EXIT_ERROR}
            last = poll
            pending = poll.get("pending") or {}
            pending_keys = set(pending)
            now_t = time.time()
            # #249 item 4: prove "still waiting" vs "hung" from the outside
            # — print the instant a role resolves, otherwise no more often
            # than the heartbeat interval while roles remain pending.
            resolved_now = last_pending_keys - pending_keys
            if resolved_now:
                print(
                    f"[wait] resolved: {', '.join(sorted(resolved_now))} "
                    f"— {len(pending_keys)} still pending ({int(now_t - start)}s elapsed)"
                )
                last_heartbeat = now_t
            elif pending and now_t - last_heartbeat >= _WAIT_HEARTBEAT_INTERVAL_S:
                print(
                    f"[wait] still waiting on {len(pending_keys)}: "
                    f"{', '.join(sorted(pending_keys))} ({int(now_t - start)}s elapsed)"
                )
                last_heartbeat = now_t
            last_pending_keys = pending_keys
            interrupt = poll.get("interrupt")
            # #449: a "user_input" interrupt whose stamped chunk had no
            # content left after stripping recognizable escape sequences
            # (`printable is False` — see `_pending_user_input_interrupt`)
            # is exactly the digest/terminal-echo false-positive this issue
            # is about, NOT confirmed typing — ride it out unconditionally,
            # same as the explicit `--no-interrupt` opt-in below, instead of
            # ending a multi-role wait (and reading as an error) over a role
            # that already resolved cleanly one poll tick earlier.
            ambiguous_echo = (
                interrupt is not None
                and interrupt.get("reason") == "user_input"
                and interrupt.get("printable") is False
            )
            # #856: --all rides out every interrupt except real owner typing.
            ride_out_for_all = (
                wait_all and interrupt is not None and interrupt.get("reason") != "user_input"
            )
            if ride_out_for_all:
                # The notice stays queued while Lead is blocked here, so the
                # server re-raises it every poll: report it once.
                seen_key = (interrupt.get("role"), interrupt.get("detail"))
                if seen_key not in seen_interrupts:
                    seen_interrupts.add(seen_key)
                    print(
                        f"[wait] [{interrupt.get('role')}] needs attention: "
                        f"{interrupt.get('detail')} — --all: still waiting on "
                        f"{', '.join(sorted(pending_keys))}"
                    )
            if ride_out_for_all or (
                interrupt
                and interrupt.get("reason") == "user_input"
                and (no_interrupt or ambiguous_echo)
            ):
                if ambiguous_echo and not no_interrupt:
                    print(
                        "[wait] เห็น byte แปลกๆ ที่ไม่ใช่ข้อความที่คุณพิมพ์ (โครงสร้างเหมือน "
                        "terminal echo/digest artifact ที่ยังกรองไม่หมด) — ไม่นับเป็น interrupt, "
                        f"resume watching {len(pending_keys)} role(s) ที่เหลือต่อ"
                    )
                # #357: caller asked to ride out this specific interrupt
                # reason — the server already tore down the registration
                # (poll_wait ends it on ANY interrupt), so transparently
                # re-attach to whatever roles are still pending instead of
                # surfacing it as a stop. Outer `start`/`timeout` bookkeeping
                # is unaffected — only this sub-registration is new.
                remaining = timeout - (time.time() - start)
                if remaining <= 0:
                    break
                rebegin = _request(
                    _with_project(
                        {
                            "cmd": "wait-begin",
                            "roles": sorted(pending_keys),
                            "timeout": remaining,
                            "from": _from_role(),
                        }
                    )
                )
                if not rebegin.get("ok"):
                    return {**rebegin, "exit_code": _WAIT_EXIT_ERROR}
                wait_id = rebegin.get("wait_id")
                if ride_out_for_all:
                    time.sleep(min(interval, max(remaining, 0.0)))
                    interval = min(interval * 1.3, _WAIT_POLL_MAX_INTERVAL_S)
                continue
            if interrupt:
                interrupted_by = interrupt
                if interrupt.get("reason") == "user_input":
                    # #265: the owner typed something while this wait was
                    # blocking — they outrank every role. Stop immediately
                    # so Lead reads it now instead of leaving it queued as
                    # unprocessed CLI input for up to the full --timeout.
                    print(
                        "[wait] interrupted — คุณพิมพ์ข้อความใหม่เข้ามาระหว่างรอ: "
                        f"{interrupt.get('detail')} "
                        f"({len(pending_keys)} watched role(s) still pending: "
                        f"{', '.join(sorted(pending_keys))}) "
                        "— อ่าน/จัดการข้อความใหม่ก่อน แล้วค่อย `takkub wait` อีกครั้งเพื่อ resume watching"
                    )
                else:
                    # #253: a blocking report (FAILED/spawn-failed/etc.) from a
                    # role outside --role landed while we were still watching —
                    # stop blocking now instead of riding out the full timeout
                    # deaf to it. The watched roles above are still genuinely
                    # pending in their own panes; only this wait ends.
                    print(
                        f"[wait] interrupted — [{interrupt.get('role')}] needs attention: "
                        f"{interrupt.get('detail')} "
                        f"({len(pending_keys)} watched role(s) still pending: "
                        f"{', '.join(sorted(pending_keys))}) "
                        "— see `takkub inbox`, then `takkub wait` again to resume watching"
                    )
                break
            if not pending or poll.get("expired"):
                break
            remaining = timeout - (time.time() - start)
            if remaining <= 0:
                break
            time.sleep(min(interval, remaining))
            interval = min(interval * 1.3, _WAIT_POLL_MAX_INTERVAL_S)
    finally:
        # Server auto-releases the registration once every role resolves or
        # its own timeout fires — only clean up here on an early client-side
        # exit (Ctrl-C, exception) that left it dangling.
        if last.get("pending"):
            _request(_with_project({"cmd": "wait-end", "wait_id": wait_id, "from": _from_role()}))

    done = last.get("done") or {}
    failed = last.get("failed") or {}
    cancelled = last.get("cancelled") or {}
    gone = last.get("gone") or {}
    pending = last.get("pending") or {}
    elapsed = int(last.get("elapsed") or (time.time() - start))

    print(f"\n[wait] resolved after {elapsed}s")
    if done:
        print(f"  done: {', '.join(sorted(done))}")
    if failed:
        print(f"  FAILED: {', '.join(sorted(failed))}")
    if cancelled:
        print(f"  cancelled (not done — read its CANCELLED report): {', '.join(sorted(cancelled))}")
    if gone:
        print("  gone (will never report — never spawned or pane already closed):")
        for role, reason in sorted(gone.items()):
            print(f"    - {role}: {reason}")
    if pending:
        if interrupted_by:
            reason_label = "wait interrupted, see above"
        elif raw_timeout is not None and float(raw_timeout) > _WAIT_MAX_TIMEOUT_S:
            reason_label = (
                f"timeout reached — was clamped to {int(_WAIT_MAX_TIMEOUT_S)}s, see warn above"
            )
        else:
            reason_label = "timeout reached"
        print(f"  still pending ({reason_label}):")
        for role, reason in sorted(pending.items()):
            print(f"    - {role}: {reason}")

    # #428 bug 2: a role that was never spawned (typo, or `--role a,b,c`
    # before comma-splitting existed) resolves as "gone" — that must never
    # read as success to a Lead watching exit codes.
    never_spawned = sorted(r for r, why in gone.items() if _WAIT_GONE_NEVER_SPAWNED in why)
    ok = not pending and not never_spawned
    if never_spawned:
        msg = (
            f"role ไม่พบในโปรเจคนี้: {', '.join(never_spawned)} — เช็คชื่อ role "
            "(หลาย role ใช้ `--role a --role b` หรือ `--role a,b`)"
        )
    elif ok:
        msg = "all roles resolved"
    elif interrupted_by:
        if interrupted_by.get("reason") == "user_input":
            msg = f"interrupted by user input; {len(pending)} role(s) still pending"
        else:
            msg = (
                f"interrupted by [{interrupted_by.get('role')}]; "
                f"{len(pending)} role(s) still pending"
            )
    else:
        msg = f"timeout with {len(pending)} role(s) still pending"
    return {
        "ok": ok,
        "msg": msg,
        "exit_code": 0 if ok else (_WAIT_EXIT_ERROR if never_spawned else 1),
        "done": done,
        "failed": failed,
        "cancelled": cancelled,
        "gone": gone,
        "pending": pending,
        "interrupt": interrupted_by,
    }


def cmd_verify(args: argparse.Namespace) -> dict:
    """Auto-detect stack and run lint/test gate in cwd."""
    import json as _json
    from pathlib import Path

    from .verify import detect_stack, format_summary, run_checks

    cwd = Path(args.cwd) if args.cwd else Path(".")
    checks = detect_stack(cwd)

    skip = set(getattr(args, "skip", None) or [])
    checks = [c for c in checks if c.name not in skip]

    result = run_checks(checks, cwd=cwd)
    summary = format_summary(result)
    print(summary, file=sys.stderr if args.json else sys.stdout)

    if args.json:
        data = {
            "all_passed": result.all_passed,
            "checks": [
                {
                    "name": cr.check.name,
                    "exit_code": cr.exit_code,
                    "duration_ms": round(cr.duration_ms, 1),
                    "stdout_tail": cr.stdout_tail,
                    "stderr_tail": cr.stderr_tail,
                }
                for cr in result.checks
            ],
        }
        print(_json.dumps(data, indent=2))

    ok = result.all_passed
    return {"ok": ok, "msg": "all checks passed" if ok else "some checks failed"}


def cmd_docs_verify(args: argparse.Namespace) -> dict:
    """Verify markdown references in docs/ and key root files."""
    from pathlib import Path

    from .docs_verify import format_drift_report, verify_docs

    exclude_globs: tuple[str, ...] = tuple(args.exclude) if args.exclude else ()
    results = verify_docs(
        docs_dirs=(Path("docs"),),
        extras=(Path("CLAUDE.md"), Path("README.md")),
        repo_root=Path("."),
        exclude_globs=exclude_globs,
        use_default_excludes=not args.no_default_excludes,
    )
    broken = [r for r in results if r.status != "ok"]
    report = format_drift_report(results)

    output_path = Path(args.report)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"\nReport written to {output_path}")
    print(f"{len(broken)} broken ref(s) found")

    if args.exit_on_broken and broken:
        return {"ok": False, "msg": f"{len(broken)} broken ref(s)"}
    return {"ok": True, "msg": f"{len(broken)} broken ref(s)"}


def cmd_webscan(args: argparse.Namespace) -> dict:
    """`takkub webscan <url>... [--source DIR]`: scan systems we own with every
    engine (Nikto, Nuclei, testssl.sh, OWASP ZAP; Semgrep, OSV-Scanner and
    Gitleaks for a source tree), all from pinned Docker images."""
    import os

    from . import webscan

    engines = [e for e in (args.engines or "").split(",") if e.strip()] or None
    res = webscan.run_deep(
        list(args.urls),
        profile=args.profile,
        engines=engines,
        source=args.source,
        auth_header=args.auth_header or "",
        # never a flag: a secret on the command line stays in shell history
        auth_value=os.environ.get("TAKKUB_WEBSCAN_AUTH", "") if args.auth_header else "",
        login_url=args.login_url or "",
        allow_remote_full=args.allow_remote_full,
        maxtime_s=args.maxtime,
        pause_s=args.pause,
        on_line=lambda line: print(line, flush=True) if line.startswith("== ") else None,
    )
    print()
    print(webscan.format_summary(res["findings"]))
    print("\nเครื่องมือที่รัน:")
    for c in res["coverage"]:
        note = f" — {c['note']}" if c["note"] else ""
        print(f"  [{c['status']}] {c['label']} → {c['target']}: {c['count']} รายการ{note}")
    print(f"\nรายงาน HTML (เปิดในเบราว์เซอร์): {res['report_html']}")
    print(f"สิ่งที่ต้องแก้ (คัดลอกไปสั่งงานได้): {res['fix_path']}")
    print(f"ข้อมูลดิบ (JSON): {res['report']}")
    print(webscan.DEEP_NOT_COVERED)
    return {"ok": res["ok"], "msg": res["msg"]}


def cmd_usage(args: argparse.Namespace) -> dict:
    """`takkub usage [--days N | --month YYYY-MM] [--provider p]` (#507).

    Runs a cheap incremental import first (unchanged source files are
    skipped via their on-disk cursor, so this never re-scans everything)
    so the report is never stale just because nobody ran `usage import`
    explicitly, then prints the aggregated table.
    """
    from . import usage_ledger

    usage_ledger.import_all()
    result = usage_ledger.query_usage(days=args.days, month=args.month, provider=args.provider)
    # rtk_gain moved out of query_usage itself (H2/H3, 2026-09-07) — a real
    # ~0.5s subprocess call has no business running on every caller
    # (remote poll, every Settings range switch); only this CLI print
    # needs it.
    result["rtk_gain"] = usage_ledger.rtk_gain_summary()
    print(usage_ledger.format_usage_table(result))
    return {"ok": True, "msg": "usage report printed"}


def cmd_usage_import(args: argparse.Namespace) -> dict:
    """`takkub usage import [--provider p] [--source DIR]` — idempotent
    historical backfill. `--source` (requires `--provider`) reads
    transcripts from that directory instead of the normal profile
    registry — read-only, never writes there — for a cross-machine
    cross-check (combine with env `TAKKUB_USAGE_LEDGER_DIR` to also keep
    the ledger itself out of this process's own DATA_HOME)."""
    from . import usage_ledger

    source = getattr(args, "source", None)
    provider = getattr(args, "provider", None)
    if source and not provider:
        print("error: --source requires --provider", file=sys.stderr)
        return {"ok": False, "msg": "--source requires --provider"}
    stats = usage_ledger.import_all(provider=provider, source=source)
    for provider, s in stats.items():
        if "error" in s:
            print(f"{provider}: นับไม่ได้ ({s['error']})")
            continue
        print(
            f"{provider}: scanned={s.get('scanned_files', 0)} "
            f"skipped={s.get('skipped_files', 0)} new_turns={s.get('new_turns', 0)}"
        )
    return {"ok": True, "msg": "usage import complete"}


def cmd_audit_skills(args: argparse.Namespace) -> dict:
    """Compute TF-IDF cosine similarity across role docs, produce a boundary report."""
    from pathlib import Path

    from .skill_audit import audit_skills, format_report

    skills_dir = Path(".claude/agents")
    pairs = audit_skills(skills_dir, threshold=args.threshold)
    report = format_report(pairs, threshold=args.threshold)

    if args.json:
        import json

        data = [{"role_a": a, "role_b": b, "similarity": s} for a, b, s in pairs]
        print(json.dumps(data, indent=2))
        print(f"\n{len(pairs)} pair(s) above threshold {args.threshold}", file=sys.stderr)
    else:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(report, encoding="utf-8")
        print(report)
        print(f"\nReport written to {output_path}")

    return {"ok": True, "msg": f"{len(pairs)} overlap pair(s) found"}


def _skill_scope(path, *, global_dir, project_central, repo_root) -> str:
    """Where a scanned skill REALLY lives (junctions resolved): global /
    project (central store) / built-in (cockpit checkout) / repo (a real dir
    committed inside the user's project)."""
    from pathlib import Path

    try:
        real = Path(path).resolve()
    except OSError:
        return "?"
    for label, base in (
        ("global", global_dir),
        ("project", project_central),
        ("built-in", repo_root),
    ):
        if base is None:
            continue
        try:
            if real.is_relative_to(Path(base).resolve()):
                return label
        except (OSError, ValueError):
            continue
    return "repo"


def _skills_exclude_cmd(args: argparse.Namespace, project: str | None) -> dict:
    """`takkub skills exclude|include NAME…` — edit the project's
    `skills_exclude` list, then re-run the link repair so the change reaches
    `.claude/skills/` (every provider's view) right away."""
    from . import config, skill_scan
    from .lead_context import _allowed_project_roots

    if not project:
        return {"ok": False, "error": "no project (pass --project)"}
    data = config.load_projects()
    proj = data.get("projects", {}).get(project)
    if proj is None:
        return {"ok": False, "error": f"unknown project: {project}"}
    names = [n.strip().lower() for n in args.names if n.strip()]
    current = [str(x).strip().lower() for x in proj.get("skills_exclude") or []]
    if args.skills_cmd == "exclude":
        current += [n for n in names if n not in current]
    else:
        current = [n for n in current if n not in names]
    if current:
        proj["skills_exclude"] = current
    else:
        proj.pop("skills_exclude", None)
    if not config.save_projects_json(data):
        return {"ok": False, "error": "could not save the project store"}
    errors: list[str] = []
    for root in _allowed_project_roots(project):
        errors += skill_scan.ensure_project_skill_links(root, project)
    print(f"  {project} skills_exclude = {current or '[]'}")
    for e in errors:
        print(f"  ⚠ {e}")
    return {"ok": not errors, "project": project, "skills_exclude": current}


def cmd_backups(args: argparse.Namespace) -> dict:
    """`takkub backups list|prune [--yes]` — see `backup_prune`."""
    from . import backup_prune

    return backup_prune.run_cli(args.backups_cmd, yes=bool(getattr(args, "yes", False)))


def cmd_skills(args: argparse.Namespace) -> dict:
    """`takkub skills list|effective` (#422 item 4) — what skills exist and
    which ones a role actually receives, from the CLI instead of Settings.

    Pure local (no orchestrator IPC): scans the same roots the spawn path
    scans (`spawn_engine._skill_roots_for_project` order: project paths first,
    cockpit checkout last), resolves junctions to label each skill's real
    home (global #419 / project / built-in / repo), and for `effective`
    crosses the Skill Matrix assignment with the provider's bridge state
    (`provider_spec.capability_matrix` — native Skill tool vs instruction
    appendix) so a role on codex/gemini is never assumed to get what a claude
    role gets."""

    if args.skills_cmd == "learned":
        from .skill_learning.cli_commands import run as _learned_run

        return _learned_run(
            args, lambda req: _request(_with_project({**req, "from": _from_role()}))
        )

    from . import config, skill_policy, skill_scan
    from .lead_context import _allowed_project_roots

    project = args.project or config.active_project()[0]
    if args.skills_cmd in ("exclude", "include"):
        return _skills_exclude_cmd(args, project)
    roots = list(_allowed_project_roots(project)) if project else []
    roots.append(config.REPO_ROOT)
    global_dir = config.global_skills_dir()
    try:
        project_central = config.project_skills_dir(project) if project else None
    except ValueError:
        project_central = None
    skills = skill_scan.scan_skills(roots)
    scoped = {
        s.name: (
            s,
            _skill_scope(
                s.path,
                global_dir=global_dir,
                project_central=project_central,
                repo_root=config.REPO_ROOT,
            ),
        )
        for s in skills
    }
    # A global skill that no project has linked yet is still a real skill —
    # list it from the store directly so `list --global` is complete.
    if global_dir.is_dir():
        for d in sorted(global_dir.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file() and d.name not in scoped:
                try:
                    fm, _ = skill_scan.read_skill(d / "SKILL.md")
                    desc = str(fm.get("description") or "")
                except Exception:
                    desc = ""
                scoped[d.name] = (
                    skill_scan.SkillInfo(name=d.name, description=desc, path=d / "SKILL.md"),
                    "global",
                )

    if args.skills_cmd == "list":
        want = "global" if args.only_global else None
        rows = [
            (name, scope, info)
            for name, (info, scope) in sorted(scoped.items())
            if want is None or scope == want
        ]
        if not rows:
            return {"ok": True, "msg": "no skills found" + (" (global)" if want else "")}
        width = max(len(n) for n, _, _ in rows)
        for name, scope, info in rows:
            desc = (info.description or "")[:60]
            print(f"  {name:<{width}}  {scope:<8}  {desc}")
            print(f"  {'':<{width}}  {'':<8}  {info.path}")
        return {
            "ok": True,
            "msg": f"{len(rows)} skill(s) · project={project or '-'} · global store={global_dir}",
        }

    # effective
    role = args.role
    provider = args.provider
    if not provider:
        try:
            from .provider_config import effective_provider_for

            provider = effective_provider_for(role, project)
        except Exception:
            provider = "claude"
    from .provider_spec import PROVIDER_REGISTRY, capability_state

    spec = PROVIDER_REGISTRY.get(provider)
    skills_state = capability_state(provider, "skills")
    bridge = {
        "supported": "native Skill tool (auto-trigger จาก description)",
        "partial": "instruction-only — appendix ใน AGENTS.md ให้เปิดไฟล์อ่านเอง ไม่มี auto-trigger",
        "unsupported": "ไม่มีทางส่ง skill ให้ provider นี้",
        "experimental": "experimental",
    }[skills_state]
    assigned = skill_policy.effective_skills(role)
    print(f"  role={role}  provider={provider}  skills={skills_state}  → {bridge}")
    if not assigned:
        print("  (Skill Matrix ไม่ได้ assign skill ให้ role นี้ — pane จะเห็นแค่ที่ discover เองจาก cwd)")
    missing: list[str] = []
    for name in assigned:
        entry = scoped.get(name)
        if entry is None:
            missing.append(name)
            print(f"  ✗ {name}  (assigned แต่หาไฟล์ไม่เจอใน roots — ถูก drop เงียบตอน spawn)")
            continue
        info, scope = entry
        print(f"  ✓ {name}  [{scope}]  {info.path}")
    if spec is not None:
        from .native_skills import native_skill_gap

        _gap = native_skill_gap(spec)
        if _gap:
            print(f"  ⚠ GAP: {_gap}")
    if spec is not None and skills_state != "supported" and assigned:
        print(
            "  ⚠ provider นี้ได้ skill แบบ instruction-only — "
            "engine log `provider_capability_fallback` ทุก spawn (#422)"
        )
    return {
        "ok": not missing,
        "msg": (
            f"{len(assigned) - len(missing)}/{len(assigned)} assigned skill(s) resolve for "
            f"{role} on {provider}" + (f" · missing: {', '.join(missing)}" if missing else "")
        ),
    }


def cmd_migrate_skills(args: argparse.Namespace) -> dict:
    """Migrate legacy cockpit-created skills out of a project's repo into the
    central store (junction/symlink left behind). Pure local — no orchestrator
    IPC. Defaults to the active project; `--project NAME` targets another. Only
    git-untracked real skill dirs move (see `skill_scan` docstring) — a
    git-tracked (user-committed) skill is never touched. `--dry-run` reports the
    plan without changing anything."""
    from pathlib import Path

    from . import skill_scan
    from .config import active_project, lead_cwd
    from .lead_context import _allowed_project_roots

    project = args.project or active_project()[0]
    if not project:
        return {"ok": False, "msg": "no active project — pass --project NAME"}
    roots = _allowed_project_roots(project)
    if not roots:
        root = lead_cwd(project)
        roots = [Path(root)] if root else []
    if not roots:
        return {"ok": False, "msg": f"could not resolve a folder for project {project!r}"}

    to_global = getattr(args, "to_global", None)
    if to_global:
        # #419: promote ONE central project skill to the cockpit-level store.
        if args.dry_run:
            from .config import global_skills_dir

            return {
                "ok": True,
                "msg": f"would promote '{to_global}' → {global_skills_dir() / to_global}",
            }
        ok, msg = skill_scan.migrate_skill_to_global(roots[0], project, to_global)
        return {"ok": ok, "msg": (f"promoted '{to_global}' → {msg}" if ok else msg)}

    records = skill_scan.migrate_legacy_project_skills(roots[0], project, dry_run=args.dry_run)
    if not records:
        return {"ok": True, "msg": f"no skills under {roots[0]}/.claude/skills (nothing to do)"}

    verb = "would migrate" if args.dry_run else "migrated"
    for r in records:
        print(f"  {r.action:18s} {r.name}" + (f"  — {r.detail}" if r.detail else ""))
    moved = [r for r in records if r.action in ("migrated", "would-migrate")]
    errored = [r for r in records if r.action == "error"]
    ok = not errored
    return {
        "ok": ok,
        "msg": f"{len(moved)} skill(s) {verb}, {len(errored)} error(s) (inspected {len(records)})",
    }


def cmd_codex(args: argparse.Namespace) -> dict:
    """Fire OpenAI Codex CLI non-interactively and print the result.

    Pure local invocation — no orchestrator IPC. Codex uses its own
    auth (ChatGPT login or `OPENAI_API_KEY`); cockpit doesn't touch
    those credentials. Works whether or not the cockpit is running.

    `cwd` defaults to the calling pane's working directory so a
    `takkub codex "review this"` inside a project pane naturally
    runs Codex against that project's files.
    """
    from .codex_helper import codex_exec

    ok, output = codex_exec(
        args.prompt,
        cwd=args.cwd,
        timeout=args.timeout,
        model=args.model,
    )
    if output:
        print(output)
    return {
        "ok": ok,
        "msg": "codex done" if ok else "codex failed",
    }


def _ensure_utf8_stdio() -> None:
    """Reconfigure stdout/stderr to UTF-8 so Thai (and other non-ASCII) text
    prints correctly on Windows consoles instead of showing ???? (mojibake).
    Safe to call unconditionally — silently skips on streams that don't support
    reconfigure (e.g. already-closed or binary-mode streams)."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except Exception:
                pass


def _utf8_print(text: str) -> None:
    """Print *text* to stdout, forcing UTF-8 on Windows to avoid charmap errors."""
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write((text + "\n").encode("utf-8"))
        sys.stdout.buffer.flush()
    else:
        print(text)


def cmd_doctor(args: argparse.Namespace) -> dict:
    from .doctor import Status, format_report, run_all_checks, run_auto_fixes

    findings = run_all_checks()

    if args.fix:
        run_auto_fixes(findings, install_providers=args.install_providers)
        findings = run_all_checks()

    if getattr(args, "live", False):
        from .doctor import (
            check_performance_live,
            check_port_identity_live,
            check_remote_mirror_live,
            check_spawn_queue_live,
        )

        live_resp: dict | None = None
        mirror_resp: dict | None = None
        performance_resp: dict | None = None
        identity_resp: dict | None = None
        if read_port() is not None:
            try:
                live_resp = _request({"cmd": "spawn-queue-status"})
            except Exception as e:
                live_resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
            try:
                mirror_resp = _request({"cmd": "remote-mirror-status"})
            except Exception as e:
                mirror_resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
            try:
                performance_resp = _request({"cmd": "performance-status"})
            except Exception as e:
                performance_resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
            try:
                identity_resp = _request({"cmd": "instance-identity"})
            except Exception as e:
                identity_resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
        findings += check_spawn_queue_live(live_resp)
        findings += check_remote_mirror_live(mirror_resp)
        findings += check_performance_live(performance_resp)
        findings += check_port_identity_live(identity_resp)

    ram_resp: dict | None = None
    if getattr(args, "ram", False):
        if read_port() is not None:
            try:
                ram_resp = _request({"cmd": "ram-status"})
            except Exception as e:
                ram_resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
        from .doctor import check_ram_node_children

        findings += check_ram_node_children(ram_resp)

        if getattr(args, "ram_profile", False) and read_port() is not None:
            # #364 lever 5: only fetched when both --ram and --ram-profile
            # are passed (no effect on plain --ram) — see cli_server's
            # ram-profile handler for why this briefly enables tracemalloc.
            try:
                profile_resp = _request({"cmd": "ram-profile"})
            except Exception as e:
                profile_resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}
            if ram_resp is not None and ram_resp.get("ok"):
                ram_resp["main_process_profile"] = profile_resp

    workspace_resp: dict | None = None
    if getattr(args, "workspace", False):
        from .doctor import check_workspace_monaco_bundle

        findings += check_workspace_monaco_bundle()
        if read_port() is not None:
            try:
                workspace_resp = _request({"cmd": "workspace-status"})
            except Exception as e:
                workspace_resp = {"ok": False, "msg": f"{type(e).__name__}: {e}"}

    if getattr(args, "core_version", False):
        from .doctor import check_core_version_compat

        findings += check_core_version_compat()

    if getattr(args, "storage_layout", False):
        from .doctor import check_storage_layout_state

        findings += check_storage_layout_state()

    pane_role = getattr(args, "pane", None)
    if pane_role:
        from .config import active_project
        from .doctor import check_pane_mcp_handshake

        pane_project = getattr(args, "project", None) or _from_project() or active_project()[0]
        findings += check_pane_mcp_handshake(pane_role, pane_project)

    boot_context_report: str | None = None
    if getattr(args, "boot_context", False):
        from .config import active_project
        from .doctor import check_boot_context

        bc_project = getattr(args, "project", None) or _from_project() or active_project()[0]
        try:
            from .user_profile import ensure_curated_claude_config_dir

            ensure_curated_claude_config_dir(bc_project)
        except Exception:
            pass
        bc_findings, boot_context_report = check_boot_context(
            role=getattr(args, "role", None), project=bc_project
        )
        findings += bc_findings

    if args.json:
        import json as _json

        findings_payload = [
            {
                "category": f.category,
                "name": f.name,
                "status": f.status.value,
                "detail": f.detail,
                "fix_hint": f.fix_hint,
            }
            for f in findings
        ]
        # #364 lever 6 / #365 phase 10: `--ram`/`--workspace` are each meant
        # as a before/after baseline, so they keep their raw dict (not
        # flattened into Finding text) — the one case where `doctor --json`'s
        # shape grows from a bare list to {findings, ...}; plain `--json`
        # (neither flag) stays unchanged. Additive so `--ram --workspace
        # --json` carries both.
        extra_payload: dict = {}
        if getattr(args, "ram", False):
            extra_payload["ram"] = ram_resp
        if getattr(args, "workspace", False):
            extra_payload["workspace"] = workspace_resp
        if boot_context_report is not None:
            extra_payload["boot_context_report"] = boot_context_report
        if extra_payload:
            _utf8_print(_json.dumps({"findings": findings_payload, **extra_payload}, indent=2))
        else:
            _utf8_print(_json.dumps(findings_payload, indent=2))
    else:
        _utf8_print(format_report(findings))
        if getattr(args, "ram", False):
            from .doctor import format_ram_report

            _utf8_print("")
            _utf8_print(format_ram_report(ram_resp))
        if getattr(args, "workspace", False):
            from .doctor import format_workspace_report

            _utf8_print("")
            _utf8_print(format_workspace_report(workspace_resp))
        if boot_context_report is not None:
            _utf8_print("")
            _utf8_print(boot_context_report)

    n_fail = sum(1 for f in findings if f.status == Status.FAIL)
    ok = n_fail == 0
    return {"ok": ok, "msg": f"{n_fail} fail(s)" if not ok else "all checks passed"}


def cmd_qa_gate(args: argparse.Namespace) -> dict:
    """`takkub qa-gate` (#325) — pure-local like `doctor`/`migrate`: no
    orchestrator socket needed, works with the cockpit closed. Heavy lifting
    lives in `.qa_gate` so it stays testable without going through argparse."""
    import shlex

    from .qa_gate import available_steps, render_table, run_gate, worktree_root

    if getattr(args, "list_steps", False):
        names = [s.name for s in available_steps(worktree_root())]
        _utf8_print("\n".join(names))
        return {"ok": bool(names), "msg": f"{len(names)} step(s)", "exit_code": int(not names)}
    only = getattr(args, "only", None)
    if only is not None:
        only = [n.strip() for item in only for n in item.split(",") if n.strip()]
    exec_prefix = shlex.split(args.exec_cmd) if getattr(args, "exec_cmd", None) else None
    auto = bool(getattr(args, "auto", False))
    targeted = args.targeted
    # `--auto` is the batch gate too (it reads the cumulative diff, so after a
    # pass it would pick the same tier again).
    full_round = not (targeted or only is not None)
    lowered = None
    started = time.time()
    checked: dict = {}  # the tree as this gate starts: later edits are unverified
    if full_round:
        try:
            from . import verify_ladder

            checked = verify_ladder.snapshot(os.getcwd(), _verify_project())
        except Exception as exc:
            print(f"warn: verify ladder snapshot failed: {exc}", file=sys.stderr)
    if full_round:
        # #1094: a gate the batch already passed is lowered, not asked about.
        try:
            from . import verify_ladder

            decision = verify_ladder.check_repeat(
                _verify_project(),
                verify_ladder.GATE,
                full_reason=getattr(args, "full_reason", None) or "",
                cwd=os.getcwd(),
            )
        except Exception as exc:
            print(f"warn: verify ladder skipped: {exc}", file=sys.stderr)
        else:
            if not decision.allowed and decision.level == "visual":
                return {
                    # non-zero: `qa-gate && deploy` must not read a skip as a pass
                    "ok": False,
                    "msg": f"qa-gate: SKIPPED (ไม่ได้รัน ไม่ใช่ผลผ่าน)\n{decision.message}",
                    "exit_code": 4,
                }
            if not decision.allowed:
                tests = verify_ladder.related_tests(decision.files, os.getcwd())
                if not tests:
                    return {"ok": False, "msg": decision.message, "exit_code": 4}
                uncovered = [
                    f
                    for f in decision.files
                    if verify_ladder.classify_file(f) != "visual"
                    and not verify_ladder.related_tests((f,), os.getcwd())
                ]
                if uncovered:
                    # lowering would leave these untested: run the full gate
                    print(
                        f"qa-gate: ไม่ลดระดับ — ไม่มีไฟล์เทสตรงชื่อของ {' '.join(uncovered[:5])}",
                        file=sys.stderr,
                    )
                else:
                    targeted, auto, lowered = tests, False, decision
                    print(
                        f"qa-gate: REDUCED (not a full gate) ลดเหลือ --targeted {' '.join(tests)}\n"
                        f"{decision.message}",
                        file=sys.stderr,
                    )
    try:
        report = run_gate(
            targeted=targeted,
            v2_flags=args.v2_flags,
            exec_prefix=exec_prefix,
            auto=auto,
            only=only,
        )
    except ValueError as e:
        return {"ok": False, "msg": f"qa-gate: {e}", "exit_code": 2}
    if lowered is not None:
        report.reduced = f"verify ladder lowered the gate to --targeted {' '.join(targeted)}"
    _utf8_print(render_table(report))
    label = getattr(report, "not_full", "")
    if lowered is None and full_round and not report.ok:
        try:
            from . import verify_ladder

            verify_ladder.drop_pass(_verify_project(), verify_ladder.GATE)
        except Exception as exc:
            print(f"warn: verify ladder not recorded: {exc}", file=sys.stderr)
    if lowered is None and full_round and report.ok and not report.env_gap and not report.partial:
        try:
            from . import verify_ladder

            verify_ladder.record_pass(
                _verify_project(),
                verify_ladder.GATE,
                os.getcwd(),
                role=_from_role() or "",
                started=started,
                snap=checked,
            )
        except Exception as exc:
            print(f"warn: verify ladder not recorded: {exc}", file=sys.stderr)
    if report.ok and report.env_gap:
        # #401: nothing is actually broken, but the run didn't fully cover
        # the project (a tool is missing from its environment) — a distinct
        # exit code so a caller can tell this apart from both a clean pass
        # and a real failure without scraping stdout.
        gap = "qa-gate: environment gap — see table above (not a code/test failure, #401)"
        return {
            "ok": False,
            "msg": f"qa-gate: {label}\n{gap}" if label else gap,
            "exit_code": report.exit_code,
        }
    if report.ok:
        msg = f"qa-gate: {label} — the steps that ran passed" if label else ""
        return {"ok": True, "msg": msg or "qa-gate: all steps passed", "exit_code": 0}
    failed = f"qa-gate: {label} — failed" if label else "qa-gate: failed"
    return {"ok": False, "msg": f"{failed} — see table above", "exit_code": report.exit_code}


def cmd_compose_changed(args: argparse.Namespace) -> dict:
    """`takkub compose-changed` (#1094) — pure-local, never runs docker."""
    from .smoke_gate import compose_changed_report

    try:
        _utf8_print(compose_changed_report(Path.cwd(), since=args.since, file=args.file))
    except (ValueError, OSError) as e:
        return {"ok": False, "msg": f"compose-changed: {e}", "exit_code": 2}
    return {"ok": True, "msg": "compose-changed: nothing was run", "exit_code": 0}


def _cmd_migrate_restore_v1(engine, args: argparse.Namespace) -> list:
    """`takkub migrate restore-v1` (#504 item 2): undo the boot-time "finish
    the move" pair (archive-v1-legacy, then promote-v2-root) from the
    archives they themselves wrote, never deleted. A dedicated verb rather
    than overloading `rollback` (which reverses the WHOLE ladder, including
    every V1->V2 domain step) since a user reaching for "put V1 back" almost
    never also wants those undone.

    #504 H1 (acceptance review): `--archive <ts>` restores one specific
    ``v1-archive-<ts>`` generation instead of only ever being able to reach
    the latest one; with no `--archive`, every generation is restored
    oldest-first (a later boot only ever archives NEW top-level names a
    previous archive didn't already own, so generations don't overlap in
    practice — walking them oldest-first still lets a genuinely repeated
    name land as its newest recorded copy).

    #504 H3: `promote-v2-root`'s rollback used to run even when
    `archive-v1-legacy`'s just failed — reconstructing only HALF of the
    pre-2.1.0 shape while reporting the overall command as having tried
    both. Stop here instead."""
    from .core.migration.promote_v1 import (
        CommandSnapshotError,
        _begin_command_snapshot,
        _find_manifest_by_ts,
        _revert_to_command_snapshot,
        list_v1_archives,
    )
    from .core.migration.report import StepReport

    archive_step = engine.get_step("archive-v1-legacy")
    promote_step = engine.get_step("promote-v2-root")

    # #574 round8 R8-P1: restore-v1 gets the same per-entry ProgressEvent-
    # shaped feedback `migrate run`'s forward apply already has — a
    # multi-thousand-file restore used to run silent for the better part of
    # an hour with nothing on screen. `--json`'s stdout contract for every
    # `migrate` subcommand is already "the whole output is one JSON array
    # of reports" (existing tests parse it that way) — progress lines go to
    # STDERR instead, one JSON object per line, so charting per-phase
    # timing (`--json 2>timing.jsonl`) never has to compete with that.
    json_mode = bool(getattr(args, "json", False))
    _restore_started = time.monotonic()
    _restore_done = 0

    def _stderr_json(payload: dict) -> None:
        print(json.dumps(payload), file=sys.stderr, flush=True)

    def _on_restore_entry(name: str) -> None:
        nonlocal _restore_done
        _restore_done += 1
        elapsed = time.monotonic() - _restore_started
        if json_mode:
            _stderr_json(
                {"type": "restore_entry", "name": name, "done": _restore_done, "elapsed_s": elapsed}
            )
        else:
            print(f"\rrestore-v1: {_restore_done} รายการ · {elapsed:.0f}s", end="", flush=True)

    def _emit_restore_phase(phase: str, **extra: object) -> None:
        if json_mode:
            _stderr_json(
                {
                    "type": "restore_phase",
                    "phase": phase,
                    "elapsed_s": time.monotonic() - _restore_started,
                    **extra,
                }
            )

    archive_step.on_entry = _on_restore_entry
    promote_step.on_entry = _on_restore_entry

    archive_ts = getattr(args, "archive_ts", None)
    if archive_ts is not None:
        generations = [archive_ts]
    else:
        generations = [a["ts"] for a in reversed(list_v1_archives(config.DATA_HOME))]

    # #504/#574 R8-B1 BLOCKER: no `v1-archive-<ts>` generation existing must
    # NEVER mean "nothing to restore" outright — a store can be promoted
    # (top-level merged) with nothing ever archived (the ladder stopped
    # between the two steps, or there was genuinely no V1 leftover to
    # archive at all) and still need `promote-v2-root`'s own rollback to put
    # it back. This used to `return` right here, skipping straight past
    # every line below — including the `promote-v2-root` rollback the rest
    # of this function already does unconditionally once the (now
    # no-op-for-an-empty-`generations`) archive loop finishes. Whether
    # `promote-v2-root` genuinely has nothing to undo either is checked
    # AFTER its own rollback runs (below): its own `rollback()` already
    # reports a truthful "nothing to undo" in that case — never a bare
    # `return` before it even got the chance to try.
    promote_had_something = (
        promote_step._manifest_path().is_file() or promote_step._legacy_root().is_dir()
    )
    reports: list = [archive_step.rollback()] if not generations else []

    # #504 R3-B3: snapshot every name ANY selected generation could touch
    # ONCE, before the walk starts — never a per-generation "latest backup
    # wins" model, which let a LATER generation's own restore shadow an
    # earlier one's backup for the same name (so undo after a later
    # failure put back that later generation's OWN overwrite, not the
    # state this whole command actually started from).
    all_names: list[str] = []
    for ts in generations:
        mpath = _find_manifest_by_ts(config.DATA_HOME, ts)
        if mpath is None:
            continue
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in manifest.get("archived", []):
            name = entry.get("name")
            if name and name not in all_names:
                all_names.append(name)

    # #504 round4 R4-B1 BLOCKER: `_begin_command_snapshot` fails CLOSED —
    # if it can't snapshot every name's preimage (ENOSPC, ...), abort the
    # WHOLE command before any generation's rollback ever runs. There is
    # no preimage to safely fall back to otherwise.
    try:
        snapshot = _begin_command_snapshot(config.DATA_HOME, all_names)
    except CommandSnapshotError as e:
        return [StepReport("archive-v1-legacy", "rollback", False, str(e))]

    def _revert(reports: list) -> list:
        errors = _revert_to_command_snapshot(
            config.DATA_HOME,
            snapshot,
            backups=archive_step.backups,
            backup_step_id=archive_step.step_id,
        )
        if errors:
            reports.append(
                StepReport(
                    "restore-v1",
                    "rollback",
                    False,
                    "revert to pre-command state was INCOMPLETE: " + "; ".join(errors),
                )
            )
        return reports

    # No generations to walk (the loop below is then a no-op) — the single
    # no-arg `archive_step.rollback()` already collected into `reports`
    # above still needs the SAME stop-the-line the loop gives every OTHER
    # archive rollback call: a failure there must never let promote-v2-
    # root's own rollback run next.
    if not generations and reports and not reports[0].ok:
        if not json_mode:
            print()  # move past the \r progress line
        return _revert(reports)

    # #504 R2-H1: a multi-generation restore-v1 (no --archive: walk every
    # generation oldest-first) is all-or-nothing — if a LATER generation's
    # restore fails, revert every name this whole command could have
    # touched back to the snapshot above, rather than leaving DATA_HOME
    # with only some of the requested generations applied.
    for ts in generations:
        _emit_restore_phase("archive-v1-legacy", archive_ts=ts)
        r = archive_step.rollback(archive_ts=ts)
        reports.append(r)
        if not r.ok:
            if not json_mode:
                print()  # move past the \r progress line
            return _revert(reports)

    # #574 round14 R9-H1's own restore (below) can bring back backed-up
    # items even when NEITHER archive nor promote had anything — read the
    # marker/manifest here (once; reused by that call too) so the R8-B1
    # "nothing to restore" check just below can tell the two cases apart,
    # never reporting failure while genuinely restoring something.
    from .core.migration.pre_migrate_backup import _marker_path, restore_backed_up_items

    # Read the marker directly rather than `resolve_backup_dir()` — that
    # helper CREATES a fresh marker (and a not-yet-existing backup dir
    # name) when none is on record yet, which is right for a real backup
    # pass about to run but wrong here: a machine that never took a
    # pre-migrate backup must not have restore-v1 leave a stray marker
    # behind pointing at a directory nothing ever wrote.
    try:
        _marker_name = _marker_path().read_text(encoding="utf-8").strip()
    except OSError:
        _marker_name = ""
    backup_had_something = False
    if _marker_name:
        try:
            _manifest = json.loads(
                (config.DATA_HOME / "backups" / _marker_name / "manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            backup_had_something = bool(_manifest.get("items"))
        except (OSError, ValueError):
            backup_had_something = False

    # #504/#574 R8-B1, moved earlier round14 (R9-L1): when NEITHER an
    # archive generation existed NOR promote-v2-root ever promoted
    # anything NOR the pre-migrate backup has anything to bring back, the
    # command must say so plainly and fail — checked HERE, right before
    # `promote-v2-root`'s own rollback (which is what used to fail with
    # an internal-sounding "promote manifest ... not found" in exactly
    # this case), not after it like this check used to sit, at the very
    # end of the function, past that `return`. Archive's own rollback
    # above still always runs first regardless (a real archive-generation
    # failure there must keep stopping the line exactly as before — this
    # check is not that one).
    if not generations and not promote_had_something and not backup_had_something:
        msg = (
            "nothing to restore — no v1-archive-<ts> generation exists and "
            "promote-v2-root never promoted anything on this data_home"
        )
        if not json_mode and _restore_done:
            print()  # move past the \r progress line
        _emit_restore_phase("done", ok=False, reason="nothing_to_restore")
        reports.append(StepReport("restore-v1", "rollback", False, msg))
        return reports

    # #504 round4 R4-H7: `promote-v2-root`'s own rollback is part of the
    # SAME all-or-nothing command — a failure here must also revert every
    # archive generation this call just restored, not just its own half.
    _emit_restore_phase("promote-v2-root")
    promote_report = engine.rollback_step("promote-v2-root")
    reports.append(promote_report)
    if not json_mode and _restore_done:
        print()  # move past the \r progress line
    if not promote_report.ok:
        _emit_restore_phase("done", ok=False)
        return _revert(reports)

    # #574 round11 item 5: `promote-v2-root`'s own rollback above can
    # un-flip `core.storage.paths.core_home()` back to its pre-#504
    # fallback (`RUNTIME_DIR/core`) whenever the generation being restored
    # had promoted `system/` up from a legacy nested `v2/system/` — a real
    # prod "resume restore" rehearsal hit exactly this and then failed
    # `takkub migrate validate` with "app component missing/mismatched"
    # for `version-marker`, because wherever `version_doc_path()` resolves
    # to post-restore was never re-stamped with the CURRENTLY running
    # build's version. Deliberately NOT a byte-for-byte revert to whatever
    # `version.json` held before this whole ladder's original apply (that
    # value only ever meant "V1, running an older/different build" — a
    # value restore-v1 has no business resurrecting on a machine that is,
    # right now, still running the CURRENT build): re-apply `version-
    # marker` instead, mirroring `MigrationEngine.apply_pending()`'s own
    # H6 fix for the identical post-flip re-stamp problem on the forward
    # path. A failure here is reported like any other step but never
    # cascades into reverting the archive/promote restore this command
    # just finished — a stale marker is a much smaller problem than
    # undoing a otherwise-successful restore over it.
    _emit_restore_phase("version-marker")
    version_marker_ran = False
    try:
        version_marker_step = engine.get_step("version-marker")
    except KeyError:
        # A ladder built without a `version-marker` step (e.g. tests/
        # harnesses constructing `MigrationEngine([archive, promote], ...)`
        # directly) has nothing to re-apply here — restore-v1 must not
        # raise for that, per the note above: a stale marker is a smaller
        # problem than surfacing a crash after archive/promote restore
        # already succeeded.
        version_marker_report = StepReport(
            "version-marker",
            "restore",
            True,
            "skipped: engine has no version-marker step",
        )
    else:
        version_marker_report = version_marker_step.apply()
        version_marker_ran = True
    reports.append(version_marker_report)

    # #504/#574 item 14, corrected round14b (Lead item 7a): `version_marker
    # _step.apply()` above writes wherever `core.versioning.store
    # .version_doc_path()` CURRENTLY resolves — `core_home()`, which flips
    # to the top-level `system/` `core-internal-store` created the moment
    # that directory exists, restore-v1 or not. Restore-v1 has no rollback
    # for domain steps (core-internal-store included), so that directory
    # is never removed here and `core_home()` keeps resolving to it — the
    # step's own write lands there, NOT at `RUNTIME_DIR/core/version.json`,
    # the fixed pre-#504 location a downgraded (pre-#504) build's own
    # `core-internal-store` actually reads and compares against
    # `v2/system/version.json`. Copy the EXACT bytes `version_doc_path()`
    # just got from `version_marker_step.apply()` into both fixed
    # locations — round14's own fix called `record_component()` a SECOND
    # time instead, which stamps its own fresh `released_at`/`updated_at`
    # (`time.time()` called again) and so never actually produced the
    # "identical fact" its comment claimed: the legacy mirror it wrote
    # byte-for-byte disagreed with `version_doc_path()`'s own file on every
    # restore-v1 (item 14 R9 regression). A straight byte copy of the ONE
    # real write can never drift. Best-effort, never escalated over a
    # restore that otherwise succeeded. Only when a real version-marker
    # step actually ran (never the "skipped: no such step" harness path
    # above) — a reduced-engine test fixture with no version-marker step
    # has nothing to re-stamp.
    if version_marker_ran and version_marker_report.ok:
        try:
            from .core.storage.paths import migration_home
            from .core.versioning.store import version_doc_path

            current_marker_path = version_doc_path()
            if current_marker_path.is_file():
                marker_bytes = current_marker_path.read_bytes()
                legacy_marker_path = migration_home() / "version.json"
                if legacy_marker_path != current_marker_path:
                    legacy_marker_path.parent.mkdir(parents=True, exist_ok=True)
                    legacy_marker_path.write_bytes(marker_bytes)
                legacy_mirror = config.DATA_HOME / "v2" / "system" / "version.json"
                if legacy_mirror.parent.is_dir():
                    legacy_mirror.write_bytes(marker_bytes)
        except OSError as e:
            if not json_mode:
                _utf8_print(f"  (warn) could not mirror version-marker to legacy v2/system/: {e}")

    # #574 round14b (downgrade_2_0_8_validate, R9-H1 follow-up): EVERY
    # domain step (readonly-registries, role-agent, capability, project,
    # state, credential-reference — `runtime-triage`/`core-internal-store`
    # excluded, they live under `RUNTIME_DIR`/`system/`, already covered
    # by the version-marker mirror above and the documented `system/`
    # limitation) writes its own V2 target at data_home's TOP LEVEL
    # (#504's flip). Restore-v1 has no rollback for domain steps
    # (documented limitation, migration guide's "system/ directory left
    # behind" section) so that content is exactly right and meant to
    # stay, but a downgraded pre-#504 build's OWN identical step
    # `validate()` looks for it under the legacy NESTED
    # `v2/<same-relative-path>` instead (`storage_layout_v2()`'s own
    # pre-#504 shape) and finds nothing there at all. Mirror each
    # directory's current top-level content into that nested spot too —
    # same pattern as the version-marker mirror just above, but per
    # top-level directory (never per-mapping/per-accessor: `project`'s own
    # per-project `project.json` files and `credential-reference`'s own
    # per-provider records are keyed dynamically, not through a fixed
    # accessor list, so naming every one of them here would only drift
    # out of sync the next time a domain step's own shape changes) — a
    # whole-directory copy naturally covers every file any of them wrote,
    # present or future. Read BEFORE `restore_backed_up_items()` below,
    # which overwrites a pre-existing target (`models/registry.json`)
    # back to its raw V1 shape — this mirror needs the WRAPPED V2
    # envelope these steps actually wrote, not what a later step in this
    # same command is about to restore over it. Best-effort, never
    # escalated over a restore that otherwise succeeded.
    import shutil as _shutil

    for _dirname in (
        "models",
        "providers",
        "accounts",
        "capabilities",
        "agents",
        "config",
        "state",
        "projects",
    ):
        _top = config.DATA_HOME / _dirname
        if not _top.is_dir():
            continue
        try:
            _shutil.copytree(_top, config.DATA_HOME / "v2" / _dirname, dirs_exist_ok=True)
        except OSError as e:
            if not json_mode:
                _utf8_print(f"  (warn) could not mirror {_dirname}/ to legacy v2/: {e}")

    # #504/#574 item 13, generalized round14 (R9-H1): the normal archive/
    # promote rollback above only reverses what THOSE two steps themselves
    # wrote — it has no way to bring back #504 item 5's outright-deleted
    # junk (never archived at all), NOR a domain step's own V2-target
    # overwrite of a pre-existing V1 file (`readonly-registries` writing
    # its own envelope over an existing `models/registry.json`, say — a
    # real apply-then-restore round trip left that file holding V2
    # content, and the very next `migrate validate` on the OLD build it
    # was restored for went red over it). Restore the WHOLE pre-migrate
    # manifest, alongside, never blocking on it (a missing/older
    # pre-migrate backup just means these specific few files stay absent,
    # same as restore-v1 always could do nothing about them before).
    # `_marker_name` was already read above, for the "nothing to restore"
    # check — nothing between there and here writes to the marker.
    if _marker_name:
        backed_up_report = restore_backed_up_items(
            config.DATA_HOME / "backups" / _marker_name, config.DATA_HOME
        )
        reports.append(backed_up_report)

    _emit_restore_phase("done", ok=version_marker_report.ok)
    return reports


def cmd_migrate_run(args: argparse.Namespace) -> dict:
    """`takkub migrate run` (#574) — the interactive boot flow (provider
    updates + migrate, with progress) outside the Qt cockpit. Thin
    argv-forwarding shim: `boot_flow_terminal.run_cli` owns the real
    argparse/rendering so it stays independently runnable and testable."""
    from . import boot_flow_terminal

    argv = ["--providers", args.providers]
    if args.remember:
        argv.append("--remember")
    if args.yes:
        argv.append("--yes")
    if args.json:
        argv.append("--json")
    code = boot_flow_terminal.run_cli(argv)
    ok = code == 0
    if args.json:
        # #574 round12 item 1: `main()` below unconditionally prints
        # `("ok: " if ok else "err: ") + msg` for any non-empty `msg` — a
        # bare, non-JSON line that used to land as the LAST line of
        # `--json`'s own stdout stream, breaking any consumer parsing every
        # line as JSON (`json.loads` on `"ok: migrate run finished"`
        # raises). `boot_flow_terminal.run_cli` already prints its own
        # `{"type": "outcome", ...}` JSON line; `quiet=True` here opts out
        # of a second, non-JSON summary line on top of it.
        return {"ok": ok, "msg": "", "quiet": True}
    return {"ok": ok, "msg": "migrate run finished" if ok else "migrate run failed"}


def cmd_migrate(args: argparse.Namespace) -> dict:
    """`takkub migrate {inspect,plan,dry-run,apply,validate,rollback,
    restore-v1}` — Core V2 storage migration (#309 Phase 4,
    docs/v2/V2_IMPLEMENTATION_PLAN.md §5). Pure-local, same rationale as
    `takkub worktree`/`takkub doctor`: no orchestrator socket needed, works
    with the cockpit closed."""
    from .core.migration.engine import MigrationEngine
    from .core.migration.promote_v1 import list_v1_archives

    engine = MigrationEngine()

    if args.migrate_cmd == "restore-v1" and getattr(args, "from_backup", None):
        from .core.migration.pre_migrate_backup import restore_from_backup_dir

        report = restore_from_backup_dir(Path(args.from_backup), config.DATA_HOME)
        _utf8_print(("✓ " if report.ok else "✗ ") + report.summary)
        return {"ok": report.ok, "msg": report.summary}

    if args.migrate_cmd == "restore-v1" and getattr(args, "list_archives", False):
        archives = list_v1_archives(config.DATA_HOME)
        if args.json:
            import json as _json

            _utf8_print(_json.dumps(archives, indent=2))
        else:
            if not archives:
                _utf8_print("  (no v1-archive-<ts> generations found)")
            for a in archives:
                if a.get("unreadable"):
                    _utf8_print(f"  {a['ts']}  UNREADABLE — {a.get('error', '?')}")
                else:
                    _utf8_print(f"  {a['ts']}  archived={a['archived']}  deleted={a['deleted']}")
        return {"ok": True, "msg": f"{len(archives)} archive generation(s)"}

    # #504 R3 `disk_cli_apply`/`disk_cli_restore-v1`: `run_boot_stage()` has
    # its own disk-space preflight, but these two CLI entry points call the
    # engine directly and used to skip it entirely — a manual `takkub
    # migrate apply`/`restore-v1` on a genuinely full disk mutated storage
    # with zero free-space checks.
    if args.migrate_cmd in ("apply", "restore-v1"):
        from . import auto_migrate_boot as _boot

        estimate = (
            _boot._estimate_restore_bytes(config.DATA_HOME)
            if args.migrate_cmd == "restore-v1"
            else None
        )
        if not _boot._disk_has_room(config.DATA_HOME, estimate=estimate):
            msg = f"insufficient free disk space for migrate {args.migrate_cmd} — aborting"
            _utf8_print(f"✗ {msg}")
            return {"ok": False, "msg": msg}

    dispatch = {
        "inspect": engine.inspect,
        "plan": engine.plan,
        "dry-run": engine.dry_run,
        "apply": engine.apply,
        "validate": engine.validate,
        "rollback": engine.rollback,
        "restore-v1": lambda: _cmd_migrate_restore_v1(engine, args),
    }
    reports = dispatch[args.migrate_cmd]()

    if args.json:
        import json as _json

        _utf8_print(
            _json.dumps(
                [
                    {
                        "step_id": r.step_id,
                        "stage": r.stage,
                        "ok": r.ok,
                        "summary": r.summary,
                        "detail": r.detail,
                    }
                    for r in reports
                ],
                indent=2,
            )
        )
    else:
        for r in reports:
            icon = "✓" if r.ok else "✗"
            _utf8_print(f"  {icon} [{r.step_id}] {r.summary}")

    ok = all(r.ok for r in reports)
    return {"ok": ok, "msg": "ok" if ok else "one or more steps failed"}


def cmd_provider(args: argparse.Namespace) -> dict:
    """`takkub provider list|install|model` — provider management surface.

    Pure-local (no orchestrator socket): discovery, config, and installs run
    straight from this process, so it works with the cockpit closed — same
    rationale as `takkub worktree`. The cockpit picks changes up on the next
    spawn/chip refresh without a restart.
    """
    from .provider_install import _discover, install_provider, installable_providers
    from .provider_models import clear_model, model_for, set_model
    from .provider_spec import PROVIDER_REGISTRY

    if args.provider_cmd == "list":
        from . import provider_state

        lines = []
        # #955: claude is listed too — it can be toggled off and hit quota like
        # any other provider, and the Lead had no CLI way to check it.
        for name, spec in PROVIDER_REGISTRY.items():
            try:
                path = _discover(spec)
            except Exception:
                path = None
            if path:
                state = f"installed  {path}"
            elif spec.install_command:
                state = f"not installed  (takkub provider install {name})"
            else:
                state = "not installed  (manual — see takkub doctor)"
            if provider_state.is_disabled(name):
                state += " · ปิดอยู่ (toggle)"
            reset_at = provider_state.quota_reset_at(name)
            if reset_at and reset_at > time.time():
                state += f" · ติดโควตา (reset อีก ~{_human_duration(reset_at - time.time())})"
            configured_model = model_for(name)
            if configured_model:
                state += f" · model: {configured_model}"
            lines.append(f"  {name:<10} {state}")
        _utf8_print("\n".join(lines) or "  (no providers registered)")
        return {"ok": True, "msg": f"{len(lines)} provider(s)"}

    if args.provider_cmd == "probe":
        # #663: ask the provider itself whether its quota is usable NOW and
        # drop the recorded quota-hit if so — the cockpit's routing reads
        # provider-quota.json on every decision, so no restart is needed.
        from . import provider_state
        from .limit_autoresume import quota_reprobe_verdict
        from .provider_usage import fetch_provider_usage

        name = args.name
        if name not in PROVIDER_REGISTRY:
            msg = f"unknown provider: {name!r}"
            _utf8_print(f"✗ {msg}")
            return {"ok": False, "msg": msg}
        recorded = provider_state.quota_reset_at(name)
        usage = fetch_provider_usage(name)
        util = usage.utilization
        util_str = f"{util:.0f}%" if isinstance(util, (int, float)) else "?"
        resets = usage.resets_at.isoformat(timespec="minutes") if usage.resets_at else "?"
        _utf8_print(f"  {name}: status={usage.status} used={util_str} resets_at={resets}")
        if usage.error:
            _utf8_print(f"  {usage.error}")
        if not recorded:
            msg = f"{name} ไม่ได้ถูกบันทึกว่าติดโควตา"
            _utf8_print(f"✓ {msg}")
            return {"ok": True, "msg": msg}
        verdict, new_reset_at = quota_reprobe_verdict(usage, recorded, time.time())
        if verdict == "clear":
            provider_state.clear_quota_reset(name)
            msg = f"{name} ใช้ได้แล้ว — ปลดสถานะติดโควตา (งานใหม่ route กลับได้ทันที)"
            _utf8_print(f"✓ {msg}")
            return {"ok": True, "msg": msg}
        if verdict == "extend":
            provider_state.set_quota_reset_at(name, new_reset_at)
        left = _human_duration(max(0.0, provider_state.quota_reset_at(name) - time.time()))
        # #986: "used=0%" is the headline (codex: 5h primary) window only — a
        # weekly window still full, or one listed with no figure, keeps the
        # hit. Name the window that kept it instead of a bare "still limited".
        why = _probe_keep_reason(usage)
        msg = f"{name} ยังติดโควตา — reset อีก ~{left}" + (f" ({why})" if why else "")
        _utf8_print(f"⏳ {msg}")
        return {"ok": True, "msg": msg}

    if args.provider_cmd == "model":
        name = args.name
        if name not in PROVIDER_REGISTRY:
            msg = f"unknown provider: {name!r}"
            _utf8_print(f"✗ {msg}")
            return {"ok": False, "msg": msg}
        # #1031: the model the CLI drops to when its own is overloaded.
        fallback_arg = getattr(args, "fallback", None)
        if fallback_arg is not None:
            from .provider_models import fallback_for, set_fallback

            if not PROVIDER_REGISTRY[name].fallback_model_flag:
                msg = (
                    f"{name}: CLI นี้ไม่มี flag กำหนด fallback model ที่ cockpit รู้จัก "
                    "(ตั้งได้เฉพาะ claude — provider อื่นยังเป็น gap)"
                )
                _utf8_print(f"✗ {msg}")
                return {"ok": False, "msg": msg}
            set_fallback(name, fallback_arg)
            msg = f"{name} fallback model: {fallback_for(name) or '(cockpit default — รุ่นล่าสุดของ tier ถัดลงไป)'}"
            _utf8_print(f"✓ {msg} · มีผลกับ pane ที่เปิดใหม่")
            return {"ok": True, "msg": msg}
        if args.clear:
            clear_model(name)
            msg = f"{name} model cleared (provider default)"
            _utf8_print(f"✓ {msg}")
            return {"ok": True, "msg": msg}
        if args.model is not None:
            set_model(name, args.model)
            configured_model = model_for(name)
            if configured_model:
                msg = f"{name} model: {configured_model}"
            else:
                msg = f"{name} model cleared (provider default)"
            _utf8_print(f"✓ {msg}")
            return {"ok": True, "msg": msg}
        configured_model = model_for(name)
        msg = f"{name} model: {configured_model or '(provider default)'}"
        if PROVIDER_REGISTRY[name].fallback_model_flag:
            from .provider_models import fallback_for

            msg += f"\n{name} fallback model: {fallback_for(name) or '(cockpit default)'}"
        _utf8_print(msg)
        return {"ok": True, "msg": msg}

    # install
    name = args.name
    ok, msg = install_provider(name)
    _utf8_print(("✓ " if ok else "✗ ") + msg)
    if not ok and name not in installable_providers() and name in PROVIDER_REGISTRY:
        # manual-only provider — the message already carries the instructions
        pass
    return {"ok": ok, "msg": msg}


def cmd_release(args: argparse.Namespace) -> dict:
    """Bump version + roll CHANGELOG's [vNEXT] + git commit & tag."""
    from .config import REPO_ROOT, is_installed_package
    from .release import release

    if is_installed_package():
        return {
            "ok": False,
            "msg": "takkub release is only available in dev checkouts (installed builds "
            "update via `npm update -g agent-takkub`, not this command)",
        }

    do_github_release = getattr(args, "github_release", True)
    do_build_wheel = getattr(args, "build_wheel", True)
    res = release(
        REPO_ROOT,
        part=args.part,
        explicit_version=args.version,
        do_commit=not args.no_commit,
        do_tag=not args.no_tag,
        dry_run=args.dry_run,
        allow_empty=args.allow_empty,
        do_github_release=do_github_release,
        do_build_wheel=do_build_wheel,
    )
    if res["dry_run"]:
        _utf8_print(
            f"[dry-run] {res['current']} → {res['new_version']} · tag {res['tag']} · {res['date']}"
        )
        step6 = (
            "push + GitHub Release"
            if do_github_release
            else "no GitHub Release (--no-github-release)"
        )
        _utf8_print(f"  (no files or git touched) · would: {step6}")
        return {"ok": True, "msg": "dry-run"}

    bits = [f"{res['current']} → {res['new_version']}"]
    if res["committed"]:
        bits.append("committed")
    if res["tagged"]:
        bits.append(f"tagged {res['tag']}")
    if res.get("wheel_built"):
        bits.append(f"built {os.path.basename(res['wheel_path'])}")
    _utf8_print("  " + " · ".join(bits))
    if res.get("github_released"):
        _utf8_print(f"  GitHub Release:  {res['github_url']}")
    elif do_github_release and res.get("github_error"):
        # Publish failed but the local release is intact — tell the user how to finish.
        _utf8_print(f"  ⚠ GitHub Release skipped: {res['github_error']}")
        _utf8_print(
            "  finish manually:  git push --follow-tags  &&  gh release create "
            f"{res['tag']} --verify-tag --title {res['tag']} --notes-file <section>"
        )
    else:
        _utf8_print("  push when ready:  git push --follow-tags")
    return {"ok": True, "msg": f"released {res['tag']}"}


def cmd_search(args: argparse.Namespace) -> dict:
    """Ranked (BM25) search across `~/.claude/projects/<*>/<uuid>.jsonl` +
    role-memory archives — `--grep` forces the old plain-substring path.
    Does NOT go through the orchestrator's TCP socket — search is a
    passive query and works whether the cockpit is running or not."""
    from datetime import datetime, timedelta

    since: datetime | None = None
    if getattr(args, "days", None):
        since = datetime.now() - timedelta(days=args.days)
    # Default: today only. Keeps a "what did I touch this morning"
    # search fast on a vault with months of jsonls.
    if since is None and not getattr(args, "all", False):
        since = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

    if getattr(args, "grep", False):
        from .chatlog_scanner import search_sessions

        hits = search_sessions(
            args.query, project_filter=args.project, since=since, limit=args.limit
        )
        used_bm25 = False
    else:
        from .bm25_search import search as bm25_search

        hits, used_bm25 = bm25_search(
            args.query, project_filter=args.project, since=since, limit=args.limit
        )
    if not hits:
        return {"ok": True, "msg": f"no matches for {args.query!r}"}
    for h in hits:
        ts = h.get("timestamp") or ""
        # Trim "T" + microseconds for terminal display
        ts_short = ts.replace("T", " ")[:19] if ts else "(no ts)"
        proj = h.get("project") or "?"
        role = h.get("role") or "?"
        line = h.get("line")
        snippet = (f"L{line}: " if line else "") + (h.get("snippet") or "")
        score_prefix = f"[{h['score']:.2f}] " if used_bm25 and "score" in h else ""
        # Project folder names are encoded — show the recognisable
        # tail so the line stays readable.
        proj_tail = proj.split("-")[-1] if "-" in proj else proj
        print(f"  {score_prefix}{proj_tail:18s} {ts_short}  {role:9s}  {snippet}")
    mode = "bm25" if used_bm25 else "grep"
    return {
        "ok": True,
        "msg": f"{len(hits)} match(es) ({mode})"
        + (" (limit reached)" if len(hits) == args.limit else ""),
    }


def _read_hook_stdin() -> dict:
    """Best-effort parse of the Claude Code hook JSON on stdin. Never raises —
    an empty/malformed payload just means every gate below treats it as an
    unrecognised event and allows the stop (fail open)."""
    try:
        raw = sys.stdin.read()
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        data = json.loads(raw.removeprefix("\ufeff"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _hook_request(payload: dict, timeout: float = 1.5) -> dict | None:
    """Short-timeout, fail-silent request for the hook path only. Every other
    CLI command uses `_request()` (15 s timeout, raises on no cockpit); a hook
    runs synchronously inside the pane's Stop/Notification event, so it must
    return fast and NEVER raise — any failure (cockpit not running, socket
    error, malformed reply) just returns None and the caller allows the stop."""
    try:
        token = os.environ.get("TAKKUB_LEAD_TOKEN") or os.environ.get("TAKKUB_PANE_TOKEN")
        if token:
            payload["auth"] = token
        port = read_port()
        if port is None:
            return None
        s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        try:
            s.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            s.settimeout(timeout)
            buf = b""
            while b"\n" not in buf:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            if not buf:
                return None
            return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))
        finally:
            s.close()
    except Exception:
        return None


def cmd_hook(_: argparse.Namespace) -> dict:
    """Internal command wired as the Stop/Notification `command` for every
    cockpit-spawned claude pane (see hook_wiring.py). Reports the event to the
    orchestrator as an authoritative turn-end/idle signal and, for a teammate
    pane with an outstanding assigned task, may emit a Stop-hook block decision
    nudging it to run `takkub done`.

    Never raises and always exits 0 — a hook failure must never break the
    pane's turn (guard required by the feature spec)."""
    try:
        payload = _read_hook_stdin()
        role = _from_role()
        if not role:
            return {"ok": True, "msg": ""}  # manual / non-cockpit invocation
        event = payload.get("hook_event_name", "")
        # stop_hook_active guards Claude Code recursively re-entering THIS
        # Stop event — skip entirely rather than risk a block loop.
        if payload.get("stop_hook_active"):
            return {"ok": True, "msg": ""}
        resp = _hook_request(
            _with_project(
                {
                    "cmd": "hook",
                    "event": event,
                    "notification_type": payload.get("notification_type", ""),
                    "from": role,
                }
            )
        )
        if resp and resp.get("block"):
            reason = resp.get("msg") or (
                'ยังไม่จบ → `takkub progress "<สถานะ>"` แล้วจบ turn รอ takkub send จาก Lead ได้ '
                "· จบแล้ว → รายงานผลด้วย takkub done ก่อนจบ"
            )
            print(
                json.dumps(
                    {
                        "decision": "block",
                        "hookSpecificOutput": {
                            "hookEventName": "Stop",
                            "additionalContext": reason,
                        },
                    }
                )
            )
        return {"ok": True, "msg": ""}
    except Exception:
        return {"ok": True, "msg": ""}


def cmd_activity(_: argparse.Namespace) -> dict:
    """Internal command wired as the `PreToolUse`/`PostToolUse` `mcp__*` hook
    for every cockpit-spawned claude pane (#617; see hook_wiring.py). Stamps
    the calling pane's idle-progress clock as "real activity" WITHOUT sending
    Lead a message — MCP tool calls render no screen-scrapeable tool-call
    marker and spawn no live child, so the idle-no-progress watchdog used to
    fire a false ⏳ notice mid-run. This is exactly what a pane's own
    `takkub progress()` does to the same clock, minus the Lead notification.

    Never raises and always exits 0 — a hook failure must never break the
    pane's turn or delay an MCP tool (PreToolUse must never block)."""
    try:
        role = _from_role()
        if not role:
            return {"ok": True, "msg": ""}  # manual / non-cockpit invocation
        _hook_request(_with_project({"cmd": "activity", "from": role}))
    except Exception:
        pass
    return {"ok": True, "msg": ""}


def cmd_context(args: argparse.Namespace) -> dict:
    from . import lead_readiness

    path = os.environ.get(lead_readiness.ENV_FILE)
    if _from_role() != "lead" or not path:
        return {"ok": False, "msg": "no registered Lead context; restart Lead to bootstrap"}
    if args.context_action == "status":
        state = lead_readiness.read_state(path)
        error = lead_readiness.reason(path, project=_from_project())
        try:
            _rev, _docs, _facts = lead_readiness._sources(state["project"], state["cwd"])
            native_gate, _gap = lead_readiness.enforcement_status(state, _facts)
        except Exception:
            native_gate = "unknown"
        _utf8_print(
            json.dumps(
                {
                    "session": state["session"],
                    "project": state["project"],
                    "provider": state["provider"],
                    "revision": state["revision"],
                    "ready": not error,
                    "reason": error,
                    "native_tool_gate": native_gate,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return {"ok": not error, "msg": "", "quiet": True}
    state, text = lead_readiness.refresh(path, full=bool(getattr(args, "full", False)))
    if state["project"] != _from_project():
        return {"ok": False, "msg": "Lead context belongs to a different project"}
    _utf8_print(text)
    sys.stdout.flush()  # partial/broken stdout must never acknowledge a read
    lead_readiness.acknowledge(path, state)
    return {"ok": True, "msg": "", "quiet": True}


def cmd_context_guard(_: argparse.Namespace) -> dict:
    if _from_role() != "lead":
        return {"ok": True, "msg": ""}
    from . import lead_readiness

    try:
        payload = _read_hook_stdin()
        tool_name = str(payload.get("tool_name") or "")
        tool_input = payload.get("tool_input") or {}
        error = lead_readiness.current_reason()
        if error and not lead_readiness.bootstrap_allowed(tool_name, tool_input):
            print(
                f"[takkub guard: lead_context] {error} "
                "(run it exactly as `takkub context read`, as its own command: "
                "no pipe and no `> file` redirect — the read only counts when the "
                "output reaches you; a trailing 2>&1 is fine and long output is "
                "saved for you automatically)",
                file=sys.stderr,
            )
            return {"ok": True, "msg": "", "exit_code": 2}
    except Exception as exc:
        # Fail OPEN on the guard's own failure (2026-10-24): this is a
        # "read your context first" nudge, not a security boundary. When an
        # import anywhere in the package broke, the old exit 2 denied EVERY
        # tool — including the git checkout / Read / Edit needed to repair
        # it — and only the user could unlock the Lead from outside.
        print(
            f"[takkub guard: lead_context] readiness check errored, allowing: {exc}",
            file=sys.stderr,
        )
        return {"ok": True, "msg": ""}
    return {"ok": True, "msg": ""}


def cmd_session_report(_: argparse.Namespace) -> dict:
    """Internal command wired as the `SessionStart` hook `command` for every
    cockpit-spawned claude pane (see hook_wiring.py). Fires on every session
    start — initial spawn, `/resume`, `/clear`, and post-compact — carrying
    the CURRENT `session_id` in the hook's stdin JSON. Reports it to the
    orchestrator so `PaneState.session_uuid` never drifts from the transcript
    claude is actually writing to (the bug: a manual `/resume` inside a pane
    switches claude to a different uuid that the orchestrator, which only
    stamped `session_uuid` once at spawn time, never learns about).

    Never raises and always exits 0 — same fail-open contract as `cmd_hook`;
    a hook failure (cockpit not running, missing env, malformed JSON) must
    never break the pane's session start."""
    try:
        payload = _read_hook_stdin()
        role = _from_role()
        if not role:
            return {"ok": True, "msg": ""}  # manual / non-cockpit invocation
        session_id = payload.get("session_id") or ""
        if not session_id:
            return {"ok": True, "msg": ""}  # malformed payload — nothing to report
        source = payload.get("source", "")
        if role == "lead":
            from . import lead_readiness

            readiness_path = os.environ.get(lead_readiness.ENV_FILE)
            if readiness_path:
                lead_readiness.invalidate(readiness_path, source or "session-start")
        # #587 C1: SessionStart fires on startup/resume/clear/compact alike —
        # only a real fresh startup should reset Lead's tiny-fix accumulation,
        # else `/clear` or an auto-compact mid-task gives Lead a brand-new
        # 2-file/30-line budget it hasn't earned.
        if (role or "").strip().lower() == "lead" and source == "startup":
            try:
                from . import pane_guard

                pane_guard.reset_lead_edits(project=_from_project())
            except Exception:
                pass
        _hook_request(
            _with_project(
                {
                    "cmd": "session-report",
                    "session_id": session_id,
                    "source": source,
                    "cwd": payload.get("cwd", ""),
                    "from": role,
                }
            )
        )
        return {"ok": True, "msg": ""}
    except Exception:
        return {"ok": True, "msg": ""}


_GUARD_NOTIFY_LEAD_RULE_PREFIXES = ("host_network:", "git_lead_only:commit")


def _log_guard_denied(role: str, command: str, verdict: object) -> None:
    """Append a `pane_guard_denied` line to events.log for EVERY guard deny
    (#466) — before this, a denial only ever reached the blocked pane's own
    stderr, which nobody ever went back to read; the transcript log doesn't
    reliably keep it either (screen redraw). Lead had no way to check
    afterwards what the actual command was or why it got blocked (the #466
    report: a `backend` pane's push was denied and Lead could not
    reconstruct the command from anything on disk).

    Separate from (not a replacement for) `PermissionEngine.
    evaluate_shell_command`'s own `capability.shell_command_denied` audit
    line (`core.capabilities.audit.log_capability_event`) — that one carries
    the Capability Hub's who/agent/provider/account fields for a different
    audience (matrix §5 Observability); this one is `pane_guard_denied`,
    registered in `maintenance._WARN_EVENTS` so `takkub ma` counts it under
    the same #464 Lead-noise tally as every other loud event kind, and
    carries the actual command text (truncated to 200 chars — long enough
    to identify the command, short enough that a giant heredoc can't blow up
    the line) so Lead can read exactly what ran without a transcript dig.

    Best-effort: never raises, mirrors every other `_log_event` call site."""
    try:
        from .orchestrator_text import _log_event

        rule = getattr(verdict, "rule", "") or ""
        _log_event(
            "guard_denied",
            role=role,
            project=_from_project(),
            rule=rule,
            cmd=(command or "")[:200],
        )
        _log_event(
            "pane_guard_denied",
            role=role,
            project=_from_project(),
            rule=rule,
            cmd=(command or "")[:200],
        )
    except Exception:
        pass


def _log_guard_error(role: str, project: str | None, tool_name: str, exc: BaseException) -> None:
    """#587 A1: record that the Lead direct-edit guard itself raised, so the
    fail-closed deny it forces has an audit trail distinct from a normal
    `guard_denied` (a rule verdict, not a broken evaluator). Best-effort:
    never raises, mirrors every other `_log_event` call site."""
    try:
        from .orchestrator_text import _log_event

        _log_event(
            "pane_guard_error",
            role=role,
            project=project or "",
            tool=tool_name.lower(),
            error=f"{type(exc).__name__}: {exc}"[:300],
        )
    except Exception:
        pass


def _notify_lead_of_guard_block(role: str, verdict: object) -> None:
    """Best-effort, fire-and-forget notice to Lead when a high-severity guard
    rule fires — reuses the existing `progress` IPC path (`takkub progress`),
    so this shows up in Lead's pane exactly like a self-reported status
    update. Never raises: a notify failure must not turn a guard block into a
    guard crash.

    Scoped to a short allowlist of rule prefixes, not every denial:
    * ``host_network:`` (#400) — the user can lose internet access with zero
      warning; Lead needs to know immediately, not just the blocked pane.
    * ``git_lead_only:commit`` (#399) — the fix is often "re-assign with
      `--isolation worktree`", a Lead-side decision the blocked pane can't
      make for itself.
    Every other rule (browser_driver, disk_scan, host_destructive,
    pip_editable, pane_poll_loop) is low-severity enough that the pane's own
    stderr reason (already printed by the caller) is sufficient.
    """
    rule = getattr(verdict, "rule", "") or ""
    if not rule.startswith(_GUARD_NOTIFY_LEAD_RULE_PREFIXES):
        return
    try:
        reason = str(getattr(verdict, "reason", "") or "")
        note = f"[guard] {rule} — {reason[:300]}"
        _hook_request(_with_project({"cmd": "progress", "from": role, "note": note}))
    except Exception:
        pass


def cmd_secret_guard(args: argparse.Namespace) -> dict:
    """Allow-all stub for hooks v2.3.3/v2.3.4 left in provider configs: a
    missing command exits 2, which codex/cursor read as BLOCK."""
    _read_hook_stdin()  # drain, so the hook's writer never hits a closed pipe
    if args.provider == "gemini":
        print(json.dumps({"decision": "allow"}))
    elif args.provider == "cursor":
        print(json.dumps({"permission": "allow"}))
    return {"ok": True}


def cmd_guard(_: argparse.Namespace) -> dict:
    """Internal command wired as the `PreToolUse`/`Bash` hook for every
    cockpit-spawned claude pane (see hook_wiring.py). Blocks a teammate pane
    from routing around the MCP tool policy via the shell — installing or
    driving a browser it was never granted, or sweeping the whole disk.

    Denies by exiting 2 with the reason on stderr: that is the one PreToolUse
    blocking contract every Claude Code build honours, so a version that does
    not understand a JSON `permissionDecision` payload still blocks instead of
    silently failing open.

    Never raises. Any unexpected failure allows the command (exit 0) — the
    guard must never be able to wedge a pane's shell. Goes through
    `core.capabilities.permission_engine.PermissionEngine.evaluate_shell_command`
    (#309 Wave C) rather than calling `pane_guard.classify` directly, so a
    denial is also audited; the outer `except Exception` below is what
    keeps the fail-open contract, not anything inside that engine. Rules
    and rationale live in `pane_guard.py`.

    One exception to fail-open (#587 A1): the Lead direct-edit branch
    (`tool_name in ("Edit", "Write")` for the `lead` role) denies instead
    when `evaluate_lead_edit` itself raises — Lead has no MCP-gate layer
    behind it the way a specialist's Bash guard does, so a broken evaluator
    here would mean unlimited silent Lead edits rather than a wedged shell.
    That branch returns its own verdict before this outer `except` runs."""
    try:
        from .core.capabilities.permission_engine import PermissionEngine

        payload = _read_hook_stdin()
        role = _from_role()
        if not role:
            return {"ok": True, "msg": ""}  # manual / non-cockpit invocation
        # Claude's native Agent tool inherits the Lead pane's environment.
        # Hook input, unlike TAKKUB_ROLE, identifies calls made inside a
        # subagent. Only a registered unfinished capsule may take its role.
        if role == "lead" and payload.get("agent_id"):
            try:
                from . import task_ledger as _subagent_ledger

                candidates = _subagent_ledger.open_subagent_roles(_from_project())
                agent_type = str(payload.get("agent_type") or "")
                if agent_type in candidates:
                    role = agent_type
                elif agent_type in ("general-purpose", "general") and len(candidates) == 1:
                    role = candidates[0]
            except Exception:
                pass  # keep inherited Lead restrictions if identity is unclear
        tool_input = payload.get("tool_input")
        command = tool_input.get("command", "") if isinstance(tool_input, dict) else ""

        def _mb_fallback_check() -> bool:
            # #304 point 3: lazy on purpose — pane_guard only calls this in
            # its one mb-shard-deny branch, so a plain Bash call from every
            # other pane never touches disk here.
            from . import mcp_fallback

            granted = mcp_fallback.is_granted(role)
            if granted:
                from .orchestrator_text import _log_event

                _log_event("mcp_fallback_used", role=role, project=_from_project())
            return granted

        cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
        scope: str | None = None
        try:
            from . import task_ledger

            project = _from_project()
            if project:
                scope = task_ledger.get_open_scope(project, role)
        except Exception:
            pass
        tool_name = str(payload.get("tool_name") or "")
        from .pane_guard import normalise_role
        from .secret_guard import SHELL_TOOLS

        if tool_name in {"Read", *SHELL_TOOLS} and isinstance(tool_input, dict):
            from .pane_guard import Verdict
            from .secret_guard import explain_credential_read, project_secret_paths

            reason = explain_credential_read(
                tool_name, tool_input, cwd, project_secret_paths(_from_project())
            )
            if reason:
                verdict = Verdict(False, rule="secret_read", reason=reason)
                print(f"[takkub guard: {verdict.rule}] {verdict.reason}", file=sys.stderr)
                _log_guard_denied(role, tool_name, verdict)
                return {"ok": True, "msg": "", "exit_code": 2}

        # #633: Instance Guard (Protected DATA_HOME, cross-instance kill, app boot)
        # Requirement 5 & #633 Point 3: guard error fail-closed เฉพาะเมื่อเข้าข่ายหมวดนี้
        is_inst_candidate = False
        try:
            if tool_name in ("Edit", "Write"):
                is_inst_candidate = True
                file_path = (
                    str(tool_input.get("file_path") or "").strip()
                    if isinstance(tool_input, dict)
                    else ""
                )
                if file_path:
                    from .pane_guard import (
                        Verdict,
                        _exec_target_verdict,
                        cockpit_executable_target,
                        is_in_protected_data_home,
                    )

                    in_prot, prot_home = is_in_protected_data_home(file_path, cwd=cwd)
                    verdict = None
                    if in_prot:
                        verdict = Verdict(
                            False,
                            rule="instance_guard:protected_data_home",
                            reason=(
                                f"ไฟล์ {file_path} อยู่ใน Protected DATA_HOME ของ cockpit instance อื่น "
                                f"({prot_home}) — ห้ามทุก role แก้ไข ย้าย หรือลบ เพื่อป้องกันข้อมูลเสียหาย (#633)"
                            ),
                        )
                    else:
                        # #695: the cockpit's OWN venv/interpreter is off-limits
                        # to every role through the editing tools as well.
                        exec_dir = cockpit_executable_target(file_path, cwd=cwd)
                        if exec_dir is not None:
                            verdict = _exec_target_verdict(role, file_path, exec_dir, "แก้ไขไฟล์ใน")
                    if verdict is not None:
                        print(f"[takkub guard: {verdict.rule}] {verdict.reason}", file=sys.stderr)
                        _log_guard_denied(role, f"{tool_name} {file_path}", verdict)
                        _notify_lead_of_guard_block(role, verdict)
                        return {"ok": True, "msg": "", "exit_code": 2}
            elif tool_name in SHELL_TOOLS or not tool_name:
                from .pane_guard import evaluate_instance_guard, is_instance_guard_candidate

                is_inst_candidate = is_instance_guard_candidate(command)
                if is_inst_candidate:
                    inst_verdict = evaluate_instance_guard(command, role, cwd=cwd)
                    if inst_verdict and not inst_verdict.allowed:
                        print(
                            f"[takkub guard: {inst_verdict.rule}] {inst_verdict.reason}",
                            file=sys.stderr,
                        )
                        _log_guard_denied(role, command, inst_verdict)
                        _notify_lead_of_guard_block(role, inst_verdict)
                        return {"ok": True, "msg": "", "exit_code": 2}
        except Exception as exc:
            # #633 Point 3: fail-closed เฉพาะเมื่อคำสั่งเข้าข่ายหมวดนี้แล้ว probe error
            # คำสั่งที่ไม่เข้าข่ายห้ามถูก deny เพราะ probe error
            _log_guard_error(role, _from_project(), tool_name, exc)
            if is_inst_candidate:
                reason = (
                    f"guard ตรวจสอบ instance ล้มเหลว ({type(exc).__name__}: {exc}) "
                    "— ปฏิเสธไว้ก่อนเพื่อความปลอดภัย (#633)"
                )
                print(f"[takkub guard: instance_guard:guard_error] {reason}", file=sys.stderr)
                return {"ok": True, "msg": "", "exit_code": 2}

        if normalise_role(role) == "lead" and tool_name in ("Edit", "Write"):
            project = _from_project()
            try:
                verdict = PermissionEngine().evaluate_lead_edit(
                    tool_name,
                    tool_input if isinstance(tool_input, dict) else {},
                    role=role,
                    cwd=cwd,
                    project=project,
                    scope=scope,
                )
            except Exception as exc:
                # #587 A1: this branch (Lead direct Edit/Write) must fail
                # CLOSED, unlike the rest of this function — a broken
                # evaluator here means Lead could edit anything, silently,
                # forever. The outer `except Exception` below stays
                # fail-open for every other guard path on purpose; this one
                # returns its own deny before that catch ever sees it.
                _log_guard_error(role, project, tool_name, exc)
                reason = f"guard ตรวจไม่ได้ ({type(exc).__name__}) — ปฏิเสธไว้ก่อน ใช้ takkub assign แทน"
                print(f"[takkub guard: lead_direct_edit:guard_error] {reason}", file=sys.stderr)
                return {"ok": True, "msg": "", "exit_code": 2}
            if verdict.allowed:
                return {"ok": True, "msg": ""}
            print(f"[takkub guard: {verdict.rule}] {verdict.reason}", file=sys.stderr)
            target_desc = (
                (tool_input.get("file_path") or "") if isinstance(tool_input, dict) else ""
            )
            _log_guard_denied(role, f"{tool_name} {target_desc}".strip(), verdict)
            return {"ok": True, "msg": "", "exit_code": 2}
        elif tool_name in ("Edit", "Write"):
            return {"ok": True, "msg": ""}

        verdict = PermissionEngine().evaluate_shell_command(
            command, role, mb_fallback_check=_mb_fallback_check, cwd=cwd, scope=scope
        )
        if verdict.allowed:
            return {"ok": True, "msg": ""}
        print(f"[takkub guard: {verdict.rule}] {verdict.reason}", file=sys.stderr)
        _log_guard_denied(role, command, verdict)
        _notify_lead_of_guard_block(role, verdict)
        return {"ok": True, "msg": "", "exit_code": 2}
    except Exception:
        return {"ok": True, "msg": ""}


def cmd_mcp_fallback(args: argparse.Namespace) -> dict:
    """(agent, browser-role shard only) request or check the single,
    time-boxed `mb` escape hatch for when Playwright MCP genuinely never
    connected (#146/#304).

    Local-only, no orchestrator IPC — same as `takkub doctor`/`takkub
    worktree`. Only call `request` AFTER confirming via ToolSearch that the
    browser MCP tools are unavailable, never speculatively: this hands out
    ONE grant at a time (`mcp_fallback.py`'s module docstring explains why —
    `mb` shares a single CDP endpoint machine-wide, #92), so a request made
    "just in case" can block a shard that genuinely needs it.
    """
    from . import mcp_fallback

    role = _from_role()
    if not role:
        return {"ok": False, "msg": "TAKKUB_ROLE not set — run this from inside a cockpit pane"}

    if args.mcp_fallback_cmd == "status":
        info = mcp_fallback.status()
        if info is None:
            return {"ok": True, "msg": "no active mb fallback grant"}
        remaining = int(info.get("expires_at", 0) - time.time())
        return {"ok": True, "msg": f"held by {info.get('holder')} for {max(0, remaining)}s more"}

    project = _from_project() or ""
    reason = getattr(args, "reason", "") or ""
    grant = mcp_fallback.request(role, project, reason=reason)

    from .orchestrator_text import _log_event

    _log_event(
        "mcp_fallback_granted" if grant.granted else "mcp_fallback_denied",
        role=role,
        project=project,
        reason=reason,
        holder=grant.holder,
    )
    if grant.granted:
        remaining = int((grant.expires_at or 0) - time.time())
        return {
            "ok": True,
            "msg": (
                f"granted: mb ใช้ได้ชั่วคราวอีก {remaining}s — ใช้เท่าที่จำเป็นแล้วเลิกใช้ "
                "(ยังแชร์ CDP 9222 กับทุก pane บนเครื่อง #92, อย่าเปิดค้าง)"
            ),
        }
    return {"ok": False, "msg": grant.reason}


def cmd_services(args: argparse.Namespace) -> dict:
    """Local docker compose operations — no orchestrator IPC.

    Works whether the cockpit is running or not. Resolves the compose path
    from --cwd; if omitted, scans the active project's configured paths for
    a compose file.
    """
    from pathlib import Path

    from .config import active_project
    from .services import detect_compose, down, logs, ps, up

    sub = args.services_command

    # Resolve the working directory that contains the compose file.
    cwd: Path | None = Path(args.cwd) if getattr(args, "cwd", None) else None
    if cwd is None:
        _, proj = active_project()
        paths = proj.get("paths", {})
        for _p in paths.values():
            candidate = Path(_p)
            if detect_compose(candidate) is not None:
                cwd = candidate
                break
        if cwd is None and paths:
            cwd = Path(next(iter(paths.values())))
    if cwd is None:
        cwd = Path(".")

    project_name = getattr(args, "project", None) or str(cwd.resolve().name)

    if sub == "start":
        ok, msg = up(project_name, cwd)
        return {"ok": ok, "msg": msg}

    if sub == "stop":
        ok, msg = down(project_name, cwd)
        return {"ok": ok, "msg": msg}

    if sub == "ps":
        services = ps(project_name, cwd)
        if not services:
            print("  (no services running or compose file not found)")
            return {"ok": True, "msg": "0 services"}
        for svc in services:
            health_str = f"  [{svc.health}]" if svc.health else ""
            print(f"  {svc.name:<30} {svc.state}{health_str}")
        return {"ok": True, "msg": f"{len(services)} service(s)"}

    if sub == "logs":
        tail = getattr(args, "tail", 50) or 50
        ok, output = logs(project_name, cwd, tail=tail)
        if output:
            print(output)
        return {"ok": ok, "msg": "logs fetched" if ok else output}

    return {"ok": False, "msg": f"unknown services subcommand: {sub}"}


# Mutating pane-tools-policy subcommands — everything except `list` changes
# ~/.takkub/pane-tools.json (or the master shared-mcp.json for add/remove) and
# is therefore lead-only, same rationale as LEAD_ONLY_COMMANDS above. `list`
# stays open so teammates can see what tools they currently have.
_MUTATING_MCP_SUBCOMMANDS = frozenset({"allow", "deny", "reset", "add", "remove"})
_MUTATING_PLUGIN_SUBCOMMANDS = frozenset({"allow", "deny", "reset"})

# "allow"/"deny" aren't regular verbs ("allowed" isn't `allow` + "ed" the way
# it looks — "deny" + "ed" gives the wrong spelling "denyed", issue #414).
_PANE_TOOLS_PAST_TENSE = {"allow": "allowed", "deny": "denied"}

# Providers whose spawn path actually consults pane_tools_policy's effective
# allowlist (claude via its per-role `shared-mcp-<role>.json` variant, codex
# via `mcp_bridge.py`'s session-scoped `-c mcp_servers...` injection). Every
# other registered provider has a *documented, pre-existing* MCP_ADAPTER gap
# (see provider_spec.py's `mcp_adapter_variant` field for each): gemini/agy
# stages MCPs into a global, per-machine plugin registry outside any
# per-session policy (#103/#121); opencode/cursor auto-load their own
# mcp config files and the cockpit does not drive their MCP set at all. A
# role's `takkub mcp deny` fully takes effect for claude/codex panes; it is
# recorded in the policy (so `takkub mcp list` reflects it) but has no way
# to reach a gemini/opencode/cursor pane's actual MCP set.
_MCP_POLICY_ENFORCED_PROVIDERS = ("claude", "codex")


def _mcp_http_cfg(args: argparse.Namespace) -> tuple[dict, bool] | str:
    """Build an HTTP MCP entry for `takkub mcp add --url` (#979).

    Returns ``(cfg, from_safe_source)`` — the flag is True when any header
    value came from --header-env/--header-file — or an error string."""
    url = str(args.url).strip()
    if not url.lower().startswith(("http://", "https://")):
        return f"--url must start with http:// or https:// (got {url!r})"
    if args.args:
        return "--args is for stdio servers (--command); an HTTP server takes --url only"
    headers: dict[str, str] = {}
    for raw in args.header or []:
        key, sep, value = str(raw).partition(":")
        if not sep or not key.strip():
            return f'--header must look like "Key: Value" (got {raw!r})'
        headers[key.strip()] = value.strip()
    safe = False
    for raw in args.header_env or []:
        key, sep, var = str(raw).partition("=")
        if not sep or not key.strip() or not var.strip():
            return f"--header-env must look like Key=ENV_VAR (got {raw!r})"
        value = os.environ.get(var.strip())
        if not value:
            return f"--header-env {key.strip()}: environment variable {var.strip()!r} is not set"
        headers[key.strip()] = value
        safe = True
    for raw in args.header_file or []:
        key, sep, path = str(raw).partition("=")
        if not sep or not key.strip() or not path.strip():
            return f"--header-file must look like Key=PATH (got {raw!r})"
        try:
            text = Path(path.strip()).expanduser().read_text(encoding="utf-8")
        except OSError as e:
            return f"--header-file {key.strip()}: cannot read {path.strip()!r}: {e}"
        value = (text.splitlines() or [""])[0].strip()
        if not value:
            return f"--header-file {key.strip()}: {path.strip()!r} is empty"
        headers[key.strip()] = value
        safe = True
    cfg: dict = {"type": "http", "url": url}
    if headers:
        cfg["headers"] = headers
    return cfg, safe


def _require_lead_for_pane_tools(action: str) -> str | None:
    role = _from_role()
    if role is None:
        return None
    if role.lower() != "lead":
        return (
            f"only lead can run 'takkub {action}'. you are '{role}'.\n"
            f"       'takkub mcp list' / 'takkub plugins list' stay read-only for everyone; "
            f"ask lead to change the policy."
        )
    return None


def _pane_tools_table(kind: str, role_filter: str | None) -> dict:
    """Print a role → items table for `kind` ("mcps" or "plugins"), marking
    roles that have an explicit override in pane-tools.json with `*`."""
    from . import pane_tools_policy as ptp
    from . import shared_dev_tools as sdt

    known = ptp.known_roles()
    if role_filter is not None and role_filter not in known:
        return {
            "ok": False,
            "msg": f"unknown role {role_filter!r}. known roles: {', '.join(sorted(known))}",
        }

    policy = ptp.load_policy()
    roles = [role_filter] if role_filter else sorted(known)

    mcp_defaults: dict[str, frozenset[str]] = getattr(sdt, "_ROLE_MCP_POLICY", {})
    try:
        from .lead_context import _ROLE_PLUGIN_POLICY, _TEAMMATE_PLUGINS
    except Exception:  # pragma: no cover — CLI must degrade, not crash
        _ROLE_PLUGIN_POLICY, _TEAMMATE_PLUGINS = {}, frozenset()
    rows: list[tuple[str, list[str] | None, bool]] = []
    for role in roles:
        overridden = role in policy
        if kind == "mcps":
            # None = no policy anywhere → the role receives the full master
            # config (passthrough) — display that honestly, not as "(none)".
            items = ptp.effective_mcps(role, mcp_defaults.get(role))
        else:
            items = ptp.effective_plugins(role, _ROLE_PLUGIN_POLICY.get(role, _TEAMMATE_PLUGINS))
        rows.append((role, sorted(items) if items is not None else None, overridden))

    label = "mcps" if kind == "mcps" else "plugins"
    name_width = max([len("role")] + [len(r) + (1 if o else 0) for r, _, o in rows])
    _utf8_print(f"{'role':<{name_width}}  {label}")
    for role, items, overridden in rows:
        name = role + ("*" if overridden else "")
        if items is None:
            shown = "(master passthrough — ทุกตัว)"
        else:
            shown = ", ".join(items) if items else "(none)"
        _utf8_print(f"{name:<{name_width}}  {shown}")
    return {"ok": True, "msg": ""}


def cmd_mcp(args: argparse.Namespace) -> dict:
    import shlex

    from . import pane_tools_policy as ptp
    from . import shared_dev_tools as sdt

    sub = args.mcp_command
    if sub in _MUTATING_MCP_SUBCOMMANDS:
        gate_err = _require_lead_for_pane_tools(f"mcp {sub}")
        if gate_err:
            return {"ok": False, "msg": gate_err}

    if sub == "list":
        return _pane_tools_table("mcps", args.role)

    if sub in ("allow", "deny"):
        if args.role not in ptp.known_roles():
            return {"ok": False, "msg": f"unknown role {args.role!r}"}
        fn = ptp.allow_item if sub == "allow" else ptp.deny_item
        if not fn(args.role, "mcps", args.name):
            return {
                "ok": False,
                "msg": f"could not {sub} MCP {args.name!r} for {args.role} — invalid name?",
            }
        sdt.regen_role_variants()
        # Verify the write actually took effect on the effective allowlist —
        # never report success on a policy layer that silently didn't change
        # anything (issue #414: `deny` used to return True as a no-op when
        # the role had no override yet, while `list`/spawn still granted the
        # "denied" MCP).
        mcp_defaults = getattr(sdt, "_ROLE_MCP_POLICY", {})
        effective = ptp.effective_mcps(args.role, mcp_defaults.get(args.role)) or frozenset()
        present = args.name in effective
        if present if sub == "deny" else not present:
            return {
                "ok": False,
                "msg": (
                    f"{sub} {args.name!r} for {args.role} did not change the effective "
                    f"allowlist ({sorted(effective)}) — this is a bug, not a config issue."
                ),
            }
        _pane_tools_table("mcps", None)
        msg = f"{_PANE_TOOLS_PAST_TENSE[sub]} {args.name!r} for {args.role}"
        if sub == "deny" and args.role != "lead":
            msg += (
                f" — enforced for {'/'.join(_MCP_POLICY_ENFORCED_PROVIDERS)} panes only; "
                f"gemini (agy) reads one machine-wide ~/.gemini/config/mcp_config.json, so a "
                f"server another role synced there stays visible to agy panes; "
                f"opencode/cursor don't consult this policy (#103/#121/#978)"
            )
        elif sub == "allow" and args.role != "lead":
            from .shared_dev_tools import MANAGED_MCP_NAMES

            if args.name in MANAGED_MCP_NAMES:
                msg += (
                    " — claude/codex panes only; cockpit-managed MCPs are not pushed into "
                    "agy's machine-wide config (gemini panes won't get it, #978)"
                )
            else:
                msg += (
                    " — gemini (agy) panes of this role get it at spawn via the machine-wide "
                    "~/.gemini/config/mcp_config.json (visible to every agy session, #978); "
                    "opencode/cursor not covered"
                )
        return {"ok": True, "msg": msg}

    if sub == "reset":
        if args.role is not None and args.role not in ptp.known_roles():
            return {"ok": False, "msg": f"unknown role {args.role!r}"}
        roles = [args.role] if args.role else sorted(ptp.load_policy().keys())
        if not roles:
            _utf8_print("nothing to reset — no role overrides set")
            return {"ok": True, "msg": ""}
        for role in roles:
            ptp.reset_role(role)
        sdt.regen_role_variants()
        _pane_tools_table("mcps", None)
        return {"ok": True, "msg": f"reset {', '.join(roles)}"}

    if sub == "add":
        force = bool(args.force)
        if getattr(args, "url", None):
            built = _mcp_http_cfg(args)
            if isinstance(built, str):
                return {"ok": False, "msg": built}
            cfg, from_safe_source = built
            # Values read from env/file were never on argv: that explicit
            # channel is the user's consent to store them (#979).
            force = force or from_safe_source
        else:
            if args.header or args.header_env or args.header_file:
                return {"ok": False, "msg": "--header/--header-env/--header-file need --url"}
            cfg = {"type": "stdio", "command": args.command, "args": shlex.split(args.args or "")}
        if not sdt.add_mcp_server(args.name, cfg, force=force):
            return {
                "ok": False,
                "msg": (
                    f"could not add MCP {args.name!r} — either the name is invalid/reserved "
                    f"(e.g. a browser MCP name), or the config looks like it carries a secret "
                    f"(token/key/password in command or args). If that's intentional, retry "
                    f"with --force."
                ),
            }
        sdt.regen_role_variants()
        _pane_tools_table("mcps", None)
        return {
            "ok": True,
            "msg": (
                f"added MCP {args.name!r} — reaches claude/codex panes and (machine-wide) "
                f"gemini/agy panes of roles you `takkub mcp allow`; opencode/cursor panes "
                f"don't use the cockpit MCP set (#978/#979)"
            ),
        }

    if sub == "remove":
        if not sdt.remove_mcp_server(args.name):
            return {
                "ok": False,
                "msg": f"could not remove MCP {args.name!r} — not found, or it's a protected browser MCP",
            }
        sdt.regen_role_variants()
        _pane_tools_table("mcps", None)
        return {"ok": True, "msg": f"removed MCP {args.name!r}"}

    return {"ok": False, "msg": f"unknown mcp subcommand: {sub}"}


def cmd_plugins(args: argparse.Namespace) -> dict:
    from . import pane_tools_policy as ptp
    from . import shared_dev_tools as sdt

    sub = args.plugins_command
    if sub in _MUTATING_PLUGIN_SUBCOMMANDS:
        gate_err = _require_lead_for_pane_tools(f"plugins {sub}")
        if gate_err:
            return {"ok": False, "msg": gate_err}

    if sub == "list":
        return _pane_tools_table("plugins", args.role)

    if sub in ("allow", "deny"):
        if args.role not in ptp.known_roles():
            return {"ok": False, "msg": f"unknown role {args.role!r}"}
        fn = ptp.allow_item if sub == "allow" else ptp.deny_item
        if not fn(args.role, "plugins", args.name):
            return {
                "ok": False,
                "msg": f"could not {sub} plugin {args.name!r} for {args.role} — invalid name?",
            }
        sdt.regen_role_variants()
        try:
            from .lead_context import _ROLE_PLUGIN_POLICY, _TEAMMATE_PLUGINS
        except Exception:  # pragma: no cover — CLI must degrade, not crash
            _ROLE_PLUGIN_POLICY, _TEAMMATE_PLUGINS = {}, frozenset()
        effective = (
            ptp.effective_plugins(args.role, _ROLE_PLUGIN_POLICY.get(args.role, _TEAMMATE_PLUGINS))
            or frozenset()
        )
        present = args.name in effective
        if present if sub == "deny" else not present:
            return {
                "ok": False,
                "msg": (
                    f"{sub} {args.name!r} for {args.role} did not change the effective "
                    f"allowlist ({sorted(effective)}) — this is a bug, not a config issue."
                ),
            }
        _pane_tools_table("plugins", None)
        return {"ok": True, "msg": f"{_PANE_TOOLS_PAST_TENSE[sub]} {args.name!r} for {args.role}"}

    if sub == "reset":
        if args.role is not None and args.role not in ptp.known_roles():
            return {"ok": False, "msg": f"unknown role {args.role!r}"}
        roles = [args.role] if args.role else sorted(ptp.load_policy().keys())
        if not roles:
            _utf8_print("nothing to reset — no role overrides set")
            return {"ok": True, "msg": ""}
        for role in roles:
            ptp.reset_role(role)
        sdt.regen_role_variants()
        _pane_tools_table("plugins", None)
        return {"ok": True, "msg": f"reset {', '.join(roles)}"}

    return {"ok": False, "msg": f"unknown plugins subcommand: {sub}"}


def cmd_provision(args: argparse.Namespace) -> dict:
    """Install the recommended plugin set + browser MCPs — detect-first, idempotent.

    Meant to run once after ``npm install -g agent-takkub`` (or any fresh setup):
    it detects what's already present and fills ONLY the gaps, so a machine that
    already has everything is a clean no-op. Uses the ``claude plugin`` CLI, so it
    touches ``~/.claude`` (shared) — an intentional, conscious step, never
    automatic. Requires the ``claude`` CLI to be installed + logged in.
    """
    from . import plugin_installer, shared_dev_tools

    _utf8_print("takkub provision — detect-first, non-clobbering\n")

    have = plugin_installer.installed_on_disk()
    missing = plugin_installer.missing_plugins(have)
    _utf8_print(
        f"plugins: {len(have)} present"
        + (f", installing {len(missing)} missing…" if missing else " — all recommended present ✓")
    )
    installed_now: list[dict] = []
    if missing:
        plugin_installer.ensure_marketplaces(missing)
        for p in missing:
            ok, msg = plugin_installer.install_plugin(p, ensure_marketplace=False)
            _utf8_print(f"   {'✓' if ok else '✗'} {p.key}@{p.marketplace} — {msg}")
            installed_now.append({"plugin": p.key, "ok": ok, "msg": msg})

    ok_mcp, msg_mcp = shared_dev_tools.ensure_browser_mcps()
    _utf8_print(f"browser MCPs: {msg_mcp}")

    failed = [x for x in installed_now if not x["ok"]]
    summary = "provisioned" if not failed else f"provisioned ({len(failed)} plugin failure(s))"
    _utf8_print(f"\n{summary}. next: `claude login` (ถ้ายัง) → `agent-takkub`")
    return {
        "ok": not failed,
        "msg": summary,
        "plugins_installed": installed_now,
        "mcps": {"ok": ok_mcp, "msg": msg_mcp},
    }


def cmd_lead_edits(args: argparse.Namespace) -> dict:
    """Inspect or reset the lead direct-edit counters (#585 round 4)."""
    project = getattr(args, "project", None) or _from_project()
    from . import pane_guard

    if getattr(args, "reset", False):
        pane_guard.reset_lead_edits(project=project)
        p_name = project or "default"
        msg = f"lead-edits counter reset for project '{p_name}'"
        _utf8_print(msg)
        return {"ok": True, "msg": msg}

    status = pane_guard.get_lead_edits_status(project=project)
    p_name = project or "default"
    covered_note = (
        ""
        if status.get("covered", True)
        else f" (uncovered: provider '{status.get('provider')}' does not enforce file guards)"
    )
    msg = (
        f"lead-edits [{p_name}]: {status['files_count']}/2 files, "
        f"{status['total_lines']}/30 lines (updated: {status.get('updated_at') or 'never'}){covered_note}"
    )
    _utf8_print(msg)
    return {"ok": True, "msg": msg, "data": status}


def build_parser() -> argparse.ArgumentParser:
    """The full parser — defined in `cli_parser` (moved there 2026-10-24)."""
    from . import cli_parser

    return cli_parser.build_parser(sys.modules[__name__])


@functools.lru_cache(maxsize=1)
def get_subcommand_names() -> frozenset[str]:
    p = build_parser()
    for action in p._actions:
        if isinstance(action, argparse._SubParsersAction):
            return frozenset(action.choices.keys())
    return frozenset()


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    p = build_parser()
    args = p.parse_args(argv)

    gate_err = _enforce_role_gate(args.command)
    if gate_err:
        print(f"error: {gate_err}", file=sys.stderr)
        return 1

    if _from_role() == "lead" and args.command not in {
        "context",
        "doctor",
        "list",
        "status",
        "inbox",
        "messages",
        "tail",
        "disk",
        "team",
        "task",
        "_guard",
        "_secret-guard",
        "_context-guard",
        "_hook",
        "_activity",
        "session-report",
        "lead-edits",
    }:
        from .lead_readiness import current_reason

        context_error = current_reason()
        if context_error:
            print(f"error: {context_error}", file=sys.stderr)
            return 1

    try:
        resp = args.func(args)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    ok = bool(resp.get("ok"))
    # #341: never let a write-path command exit 0 on an unconfirmed response
    # (ok=True but no message from the daemon) — that reads as success to
    # whoever's watching exit codes/output even though nothing was confirmed.
    if (
        ok
        and not resp.get("msg")
        and not resp.get("quiet")
        and args.command in _WRITE_COMMANDS_REQUIRE_CONFIRMATION
    ):
        ok = False
        resp = {
            **resp,
            "msg": (
                "no confirmation message from the orchestrator — treating this as "
                "failed rather than silently exiting 0 (this should never happen; "
                "please report it)"
            ),
        }
    if args.command in {"list", "status", "inbox"}:
        try:
            banner = _instance_banner()
        except Exception:
            banner = ""
        if banner:
            print(banner)
    if "report" in resp:
        _print_status_report(resp["report"])
        report = resp.get("report")
        if isinstance(report, dict) and report.get("any_stalled"):
            ok = False
    elif "items" in resp:
        _print_inbox_items(resp["items"])
    elif "status" in resp:
        for role, state in resp["status"].items():
            print(f"  {role:12s} {state}")
        # #510: roles OFF in Settings → Providers & Roles for this project —
        # assign() rejects these, so surface it right on the command Lead/
        # user checks most often instead of only discovering it via a
        # rejected assign or a separate `takkub doctor` run.
        disabled = resp.get("disabled_roles")
        if disabled:
            print(f"  (disabled in Settings: {', '.join(disabled)})")
    msg = resp.get("msg", "")
    if msg:
        # #839: human status must not corrupt structured stdout. This also
        # covers existing --json commands (disk, doctor, migrate, verify).
        status_stream = (
            sys.stderr
            if getattr(args, "json", False) or resp.get("structured_output")
            else sys.stdout
        )
        print(("ok: " if ok else "err: ") + msg, file=status_stream)
    return resp.get("exit_code", 0 if ok else 1)


if __name__ == "__main__":
    raise SystemExit(main())
