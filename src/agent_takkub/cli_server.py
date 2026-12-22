"""CLI server: listens on a local TCP port for JSON requests from the `takkub` CLI.

Protocol (newline-delimited JSON):

  request:  {"cmd": "send|assign|spawn|close|done|subagent-done|list|hook|session-report", ...args}
  response: {"ok": bool, "msg": str, ...extras}

Runs on the Qt main thread via QTcpServer so all calls into Orchestrator are
serialised naturally.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import time
from collections.abc import Callable
from datetime import datetime

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket

from . import browser_chrome
from .config import write_port
from .orchestrator import Orchestrator, _human_duration, resolve_auto_assign_mode
from .orchestrator_text import _log_event
from .spawn_queue_health import SpawnQueueHealthMonitor

# Maximum allowed frame size (bytes). Frames larger than this are rejected so
# a malicious or buggy client cannot force the Qt main thread to parse/process
# an arbitrarily large JSON blob.
_MAX_FRAME_BYTES = 64 * 1024  # 64 KiB

# Maximum number of concurrent loopback connections. Keeps the connection table
# bounded; local-only threat model means no legitimate use case needs more.
_MAX_CONNECTIONS = 32

# Seconds an open connection may exist with no complete newline-terminated
# frame before it is closed. Prevents unbounded read-buffer accumulation when
# a client opens a socket but never writes a newline.
_IDLE_CONNECTION_TIMEOUT_S = 30.0

# #233: window in which an identical (project, role, task) `assign` is treated
# as a retry of a request the client already sent, not a fresh dispatch. The
# CLI's own response wait has a hard deadline (`cli._RESPONSE_TIMEOUT_S`), so
# an operator who sees "no response" and reruns the exact same `takkub assign`
# must not risk a duplicate spawn/task-paste (worst case: a side-effecting
# task like a migration or docker compose up running twice concurrently) if
# the first request actually did land, just slower than the client waited.
_ASSIGN_DEDUP_WINDOW_S = 8.0

# Commands that mutate cockpit structure — only the Lead pane is allowed to
# run these. The gate is enforced server-side so raw TCP clients that bypass
# the cli.py role check (including confused teammate shells) are rejected.
_LEAD_ONLY_CMDS = frozenset(
    {
        "spawn",
        "assign",
        "subagent-done",
        "close",
        "close-all",
        "kill",  # #430
        "submit",  # #819
        "service-stop",  # #429
        "harvest",
        "harvest-done",
        "pipeline-run",
        "goal",
        "end-session",  # Lead-only: only Lead summarises + closes the session
        "restart",  # Lead-only: kills every pane and relaunches the app
        # inbox is read-only, not a mutation, but reuses this same gate
        # (#231): its payload is other panes' report bodies — the same
        # M3#16 sensitivity as status's transcript_tail, not something a
        # confused teammate shell should be able to read cold.
        "inbox",
        # wait-* (#242): blocks on other panes' delivery pipeline, same
        # read-sensitivity rationale as inbox — a teammate pane has no
        # business polling another role's completion state either.
        "wait-begin",
        "wait-poll",
        "wait-end",
        "wait-cancel",
        # messages (#277): the send-audit log carries other roles' full
        # instruction text — same read-sensitivity call as `inbox` above.
        "messages",
        # #390: same Lead-only call as `report` itself (cli.py's
        # `LEAD_ONLY_COMMANDS` — `cmd_report` normally never talks to
        # cli_server at all, see its docstring, but `publish --send`'s push
        # does) — enforced here too so a raw TCP client bypassing cli.py's
        # gate can't push into the mobile feed either.
        "report-send",
        # Skill Learning (2c6cb77c): forces a reflection = a model call on
        # the user's quota — Lead decides, not a teammate shell.
        "skill-learn",
        # PM pane → another project's Lead (`takkub pm send`). Lead token
        # required here; the dispatch branch also requires the caller's
        # project to be the PM project.
        "pm-send",
    }
)

# Commands that ANY pane may call, but where claiming `from: lead` in the
# payload would let a teammate (or any local process) forge a message that
# appears in another pane as if Lead authored it. Whenever the caller
# stamps `from: lead` on one of these, require the Lead token — same gate
# as _LEAD_ONLY_CMDS, just scoped to the spoofing surface. Listed here
# rather than added to _LEAD_ONLY_CMDS so legitimate peer-to-peer use
# (e.g. backend → qa) keeps working without the token.
_LEAD_SPOOF_GUARDED_CMDS = frozenset({"send"})

# What a project Lead sees ahead of a `takkub pm send` task (after the
# `[PM → lead] ` header). Self-describing on purpose, so no Lead doc has to
# teach it what a PM message means.
PM_SEND_PREFIX = "สั่งงาน (เจ้าของสั่งผ่านแท็บ PM ทำเหมือนเจ้าของพิมพ์มาเอง แล้วตอบผลในแท็บนี้): "


class CliServer(QObject):
    started = pyqtSignal(int)  # port
    # #408: worker-thread → Qt-thread hop. A worker emits a zero-arg callable
    # here; Qt's auto connection sees the emitting thread differs from this
    # QObject's and queues it, so the callable runs on the main thread.
    _mainThreadCall = pyqtSignal(object)

    def __init__(self, orchestrator: Orchestrator, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._orch = orchestrator
        self._mainThreadCall.connect(self._invoke_on_main)
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._on_new_connection)
        # {socket: connect_time} — track open connections for the idle-timeout
        # reaper and the connection cap.
        self._open_connections: dict[object, float] = {}
        # #233: {(project, role, task_hash): last_seen_ts} — recent `assign`
        # fingerprints so a client retry of the identical request within
        # _ASSIGN_DEDUP_WINDOW_S is acked without a second dispatch. Pruned
        # alongside the idle-connection reaper (same 1s tick).
        self._recent_assign_fingerprints: dict[tuple[str, str, str, str], float] = {}
        self._pending_spec_assigns: set[tuple[str, str, str, str]] = set()
        # #1122: sockets whose request is being worked on off the Qt thread
        # (`done` collecting git facts can take over a minute). The idle
        # reaper must not close them: the CLI then saw the connection end
        # with no reply ("no response from orchestrator") and retried a done
        # that was still being recorded.
        self._awaiting_reply: set = set()
        # (project, role) -> start time of a `done` still being collected.
        self._done_inflight: dict[tuple[str, str], float] = {}
        # Reap idle (no newline received) connections once per second.
        self._reaper = QTimer(self)
        self._reaper.setInterval(1_000)
        self._reaper.timeout.connect(self._reap_idle_connections)
        self._reaper.start()
        # Spawn staggering (#44/#38). Concurrent `takkub assign` (parallel
        # fan-out / shard fan-out) would otherwise schedule N deferred (0ms)
        # spawns that fire back-to-back on one tick; the 2nd+ ConPTY COM call
        # lands during the 1st spawn's input-synchronous WebEngine dispatch and
        # Windows rejects it (RPC_E_CANTCALLOUT) → spawn_failed_warned. We reserve
        # a time slot per spawn so the actual spawns are spaced apart (non-blocking
        # — QTimer via _fire_staggered, never a main-thread sleep, which would
        # re-introduce the freeze).
        self._spawn_gap_ms = int(os.environ.get("TAKKUB_SPAWN_STAGGER_MS", "400"))
        # codex needs a bigger gap: each codex child runs `npm i -g @openai/codex`
        # on boot (codex v0.137 has no off-switch), and two overlapping global-npm
        # installs collide on EBUSY on Windows (#38). Space codex spawns further so
        # their update windows don't overlap.
        self._codex_gap_ms = int(os.environ.get("TAKKUB_CODEX_SPAWN_STAGGER_MS", "10000"))
        # #177 mitigation (not a proven fix — see docs/audit/2026-08-04-issue-146-
        # playwright-shards.md's H1/H2): a browser-role shard (qa#N/critic#N/
        # designer#N) spawns TWO npx MCP server processes (playwright +
        # chrome-devtools) on top of its own claude.exe, and claude code's MCP
        # connect/startup window has no configurable timeout. N shards' MCP-init
        # firing near-simultaneously is the leading (unproven, no live repro yet)
        # hypothesis for "shard doesn't connect, single pane does" reports. Widen
        # the gap for these spawns specifically, same mechanism as the codex gap
        # above, so MCP-init windows overlap less without slowing down non-browser
        # fan-out (backend/frontend shards keep the tight 400ms gap).
        self._browser_shard_gap_ms = int(
            os.environ.get("TAKKUB_BROWSER_SHARD_SPAWN_STAGGER_MS", "3000")
        )
        self._spawn_slot_until = 0.0  # monotonic ms; next non-codex spawn may start
        self._codex_slot_until = 0.0  # monotonic ms; next codex spawn may start
        self._browser_shard_slot_until = 0.0  # monotonic ms; next browser-shard spawn may start
        # #141: read-only spawn-arbiter wedge diagnostics for `takkub doctor --live`.
        self._spawn_health = SpawnQueueHealthMonitor(orchestrator, parent=self)

    def _is_codex_spawn(self, role: str | None, project: str | None) -> bool:
        """True iff this spawn will actually be backed by the codex CLI.

        Resolves the EFFECTIVE provider (per-project role→CLI mapping) rather than
        sniffing the role name, so it (a) catches a role REMAPPED to codex via
        role-providers.json (e.g. backend→codex) and (b) does NOT apply the codex
        gap to a `codex` role that has degraded to claude (codex toggled off / not
        installed) — that pane runs no npm self-update, so it needs no gap.
        Best-effort: falls back to the name heuristic if resolution fails."""
        base = (role or "").split("#", 1)[0].strip().lower()
        if not base:
            return False
        try:
            from .provider_config import CODEX, effective_provider_for

            return effective_provider_for(base, project) == CODEX
        except Exception:
            return base == "codex"

    @staticmethod
    def _is_browser_shard_spawn(role: str | None) -> bool:
        """True iff *role* is a fan-out shard (`#N` suffix) of a browser role
        (qa/critic/designer) — see `_browser_shard_gap_ms`'s comment for why
        these specifically get a wider spawn gap (#177 mitigation)."""
        raw = (role or "").strip().lower()
        if "#" not in raw:
            return False
        base = raw.split("#", 1)[0]
        return base in browser_chrome.BROWSER_ROLES

    def _spawn_block_note(self) -> str:
        """#1066: suffix for an assign/spawn ack when the spawn gate is
        already closed, so the caller is not told a bare "ok"."""
        fn = getattr(self._orch, "spawn_block_reason", None)
        try:
            reason = fn() if callable(fn) else ""
        except Exception:
            reason = ""
        return f"\n⚠️ spawn ถูกพักไว้: {reason}" if isinstance(reason, str) and reason else ""

    def _next_spawn_delay_ms(self, role: str | None, project: str | None = None) -> int:
        """Reserve the next spawn time slot and return the delay (ms) until it.

        Three slots, each additive on top of the general one: a general slot
        spaces ALL spawns ≥ _spawn_gap_ms apart (the ConPTY collision fix,
        #44); a codex slot additionally spaces codex spawns ≥ _codex_gap_ms
        apart (the npm-EBUSY mitigation, #38); a browser-shard slot
        additionally spaces qa#N/critic#N/designer#N spawns ≥
        _browser_shard_gap_ms apart (the MCP cold-start mitigation, #177). A
        spawn outside a given slot's category is not penalised by that slot
        (it only waits on the general one); after several spawns IN that
        category the general slot itself gets dragged forward by the
        in-flight window, which is benign (the system is mid-install/
        mid-MCP-init anyway). The first spawn in an idle period yields delay
        0, so a lone `takkub assign` is unchanged. Runs on the Qt main thread
        (QTcpServer), so no locking is needed. codex detection resolves the
        effective provider (see _is_codex_spawn) so remapped→codex roles are
        covered and a degraded-to-claude codex role is not over-staggered."""
        now = time.monotonic() * 1000.0
        is_codex = self._is_codex_spawn(role, project)
        is_browser_shard = self._is_browser_shard_spawn(role)
        start = max(now, self._spawn_slot_until)
        if is_codex:
            start = max(start, self._codex_slot_until)
        if is_browser_shard:
            start = max(start, self._browser_shard_slot_until)
        # General slot advances for every spawn; the other two only for
        # spawns in their own category.
        self._spawn_slot_until = start + self._spawn_gap_ms
        if is_codex:
            self._codex_slot_until = start + self._codex_gap_ms
        if is_browser_shard:
            self._browser_shard_slot_until = start + self._browser_shard_gap_ms
        return max(0, int(start - now))

    def _invoke_on_main(self, fn: object) -> None:
        if callable(fn):
            fn()

    def _service_command(self, cmd: str, req: dict, from_project: str | None) -> tuple[bool, str]:
        """#429 `spawn-service` / `service-list` / `service-stop` — the service
        is spawned by THIS (cockpit) process so it sits outside every pane's
        job/tree; see `service_spawner`'s docstring."""
        from . import service_spawner
        from .config import RUNTIME_DIR

        _resolve = getattr(self._orch, "_resolve_project", None)
        project_ns = _resolve(from_project) if callable(_resolve) else (from_project or "default")
        by_role = str(req.get("from") or "?")
        try:
            if cmd == "service-list":
                rows = service_spawner.list_services(RUNTIME_DIR, project_ns)
                if not rows:
                    return True, f"no live services in project '{project_ns}'"
                lines = [
                    f"  {r.get('name'):20s} pid {r.get('pid')}  by {r.get('by_role')}  "
                    f"log {r.get('log_path')}"
                    for r in rows
                ]
                return True, f"{len(rows)} live service(s):\n" + "\n".join(lines)
            if cmd == "service-stop":
                ok, msg = service_spawner.stop(RUNTIME_DIR, project_ns, str(req.get("name") or ""))
                _log_event(
                    "service_stop", project=project_ns, name=req.get("name"), ok=ok, by=by_role
                )
                return ok, msg
            argv = req.get("argv")
            if not isinstance(argv, list) or not argv:
                return False, "missing argv — usage: takkub spawn-service --name X -- <cmd...>"
            record = service_spawner.spawn(
                RUNTIME_DIR,
                project_ns,
                str(req.get("name") or ""),
                [str(a) for a in argv],
                cwd=req.get("cwd"),
                by_role=by_role,
            )
        except service_spawner.ServiceSpawnError as exc:
            return False, str(exc)
        _log_event(
            "service_spawned",
            project=project_ns,
            name=record.name,
            pid=record.pid,
            by=by_role,
            cmd=" ".join(record.cmd)[:200],
        )
        return True, (
            f"service '{record.name}' started (pid {record.pid}) outside this pane's tree — "
            f"survives `takkub done`/`close` · log: {record.log_path} · "
            f"stop: `takkub service-stop --name {record.name}` (lead)"
        )

    def _run_off_thread(self, work: Callable[[], object], then: Callable[[object], None]) -> None:
        """(#408) Run *work* on a daemon thread, then *then(result)* back on
        the Qt thread via `_mainThreadCall`. *work* raising delivers
        ``None`` to *then* — the callers here all treat None as "fall back
        to the synchronous behaviour", never as data.

        This exists for the two IPC commands whose orchestrator handlers
        shelled out to git inline — `done` (merge-tree / diff --stat /
        status for the digest + merge proposal) and `assign --isolation
        worktree` (`git worktree add`) — each a multi-second main-thread
        freeze on a big repo, caught repeatedly by the boot.log SOFT-stall
        dumps while Lead's typed input sat unrendered."""

        def _runner() -> None:
            try:
                result = work()
            except Exception:
                result = None
            self._mainThreadCall.emit(lambda: then(result))

        threading.Thread(target=_runner, name="cli-server-git-offload", daemon=True).start()

    def run_off_thread(self, work: Callable[[], object], then: Callable[[object], None]) -> None:
        """Public entry to `_run_off_thread` for other main-thread owners
        (#640: `MainWindow` starts remote control through it). Same contract:
        *work* on a daemon thread, *then(result)* back on the Qt thread,
        ``None`` if *work* raised."""
        self._run_off_thread(work, then)

    def _fire_staggered(self, delay_ms: int, callback: Callable[[], None]) -> None:
        """Run *callback* once after *delay_ms*, via a QTimer parented to
        `self` instead of the `QTimer.singleShot()` static call this replaces
        (#345). `QTimer.singleShot()` builds its own anonymous, unparented
        timer with no handle to stop — harmless once the app is running (it
        self-cleans after firing), but a full test run schedules ~230 of
        these (one per staggered spawn/assign/pipeline-run dispatch) and ends
        most of those tests well before the delay elapses, so #344's leak
        tracker finds them still active at teardown with nothing anyone can
        stop. Parenting to `self` gives tests a handle again — `shutdown_timers()`
        below finds and stops every pending one via `findChildren`, same as it
        already does for `_reaper` — and `timeout.connect(timer.deleteLater)`
        makes a timer that DOES fire clean itself up immediately after, so a
        long-running production server doesn't grow an ever-larger pile of
        spent child timers either."""
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(callback)
        timer.timeout.connect(timer.deleteLater)
        timer.start(delay_ms)

    def shutdown_timers(self) -> None:
        """Stop every QTimer this CliServer (recursively) owns — the
        repeating idle-connection reaper, `_spawn_health`'s poll timer, and
        any spawn-stagger single-shot from `_fire_staggered` still pending.
        Test-only entrypoint mirroring `Orchestrator.shutdown_timers` (#344):
        production never calls this, the process just exits. Deterministic
        by design — tests call it explicitly at teardown rather than relying
        on this CliServer getting garbage-collected (a signal connection
        closing over `self` keeps it reachable via a reference cycle, so GC
        timing is not guaranteed, same reason `_reaper` needed this before)."""
        for timer in self.findChildren(QTimer):
            timer.stop()

    def listen(self, port: int = 0) -> int:
        # bind to loopback only — other machines on the LAN must not reach us
        if not self._server.listen(QHostAddress.SpecialAddress.LocalHost, port):
            raise RuntimeError(f"failed to bind cli server: {self._server.errorString()}")
        actual = int(self._server.serverPort())
        try:
            write_port(actual)
        except Exception:
            self._server.close()
            raise
        self.started.emit(actual)
        return actual

    def close(self) -> None:
        self._server.close()

    # ──────────────────────────────────────────────────────────────
    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            sock: QTcpSocket = self._server.nextPendingConnection()
            if len(self._open_connections) >= _MAX_CONNECTIONS:
                # #1122: say why, instead of closing with no reply.
                self._reply(
                    sock,
                    ok=False,
                    msg="cockpit has too many open CLI connections; retry in a few seconds",
                )
                sock.disconnectFromHost()
                sock.deleteLater()
                continue
            connect_ts = time.time()
            self._open_connections[sock] = connect_ts
            sock.readyRead.connect(lambda s=sock: self._on_ready_read(s))
            # Remove from tracking only when fully disconnected — keeps the
            # connection counted against _MAX_CONNECTIONS for its whole lifetime
            # and allows the reaper to evict it on inactivity.
            sock.disconnected.connect(lambda s=sock: self._open_connections.pop(s, None))
            sock.disconnected.connect(sock.deleteLater)

    def _reap_idle_connections(self) -> None:
        """Close connections idle longer than _IDLE_CONNECTION_TIMEOUT_S.

        Uses last-activity timestamp: updated to now() each time a valid frame
        arrives, so a client that sends one frame then holds the connection does
        NOT escape the reaper — it just gets a fresh 30-second window.  Prevents
        both unbounded read-buffer accumulation (no newline) and connection-cap
        bypass (valid frame then idle)."""
        cutoff = time.time() - _IDLE_CONNECTION_TIMEOUT_S
        awaiting = self.__dict__.get("_awaiting_reply") or ()
        stale = [
            s for s, ts in list(self._open_connections.items()) if ts < cutoff and s not in awaiting
        ]
        for sock in stale:
            self._open_connections.pop(sock, None)
            try:
                sock.disconnectFromHost()
            except Exception:
                pass
        fp_cutoff = time.time() - _ASSIGN_DEDUP_WINDOW_S
        stale_fps = [k for k, ts in self._recent_assign_fingerprints.items() if ts < fp_cutoff]
        for k in stale_fps:
            self._recent_assign_fingerprints.pop(k, None)

    @staticmethod
    def _assign_fingerprint(
        project_ns: str, role: str, task: str, mode: str = "pane"
    ) -> tuple[str, str, str, str]:
        task_hash = hashlib.blake2b(
            (task or "").encode("utf-8", "replace"), digest_size=8
        ).hexdigest()
        return (project_ns or "default", role, task_hash, mode)

    def _queued_no_pane_suffix(self, project_ns: str, role: str) -> str:
        """#479: the async assign ack below replies to the client BEFORE the
        deferred `orch.assign()` runs — its own `_queued_no_pane_notice`
        append (see `Orchestrator.assign`) never reaches this socket because
        the reply is already sent by the time it would fire. Compute the
        same notice here instead, synchronously: it only reads already-queued
        role messages off disk, so it doesn't need the pane to actually spawn
        first. `getattr` degrades to no notice for a fake/older orchestrator
        that doesn't have the method (see tests/test_cli_server.py)."""
        notice_fn = getattr(self._orch, "_queued_no_pane_notice", None)
        if not callable(notice_fn):
            return ""
        return notice_fn(project_ns, role) or ""

    def _run_queued_assign(self, role: str, kwargs: dict) -> None:
        """Dispatch an already-acknowledged assign and surface late refusals.

        The CLI has replied ``task queued`` before this callback runs, so the
        caller cannot receive ``assign()``'s eventual ``(False, message)``.
        Keep all async assign paths on this one notice route.
        """
        project_for_fp = kwargs.get("project")
        resolve_for_fp = getattr(self._orch, "_resolve_project", None)
        if callable(resolve_for_fp):
            project_for_fp = resolve_for_fp(project_for_fp)
        project_for_fp = project_for_fp or "default"
        fp = self._assign_fingerprint(
            project_for_fp, role, kwargs.get("task", ""), kwargs.get("mode", "pane")
        )
        try:
            result = self._orch.assign(role, **kwargs)
        finally:
            self._pending_spec_assigns.discard(fp)
        if not isinstance(result, tuple) or len(result) < 2 or result[0] is not False:
            return
        # A rejected confirmation must be retryable immediately. The dedup
        # fingerprint was recorded when the request was first acknowledged.
        self._recent_assign_fingerprints.pop(fp, None)
        notify = getattr(self._orch, "_notify_lead", None)
        if not callable(notify):
            return
        project = kwargs.get("project")
        resolve_project = getattr(self._orch, "_resolve_project", None)
        if callable(resolve_project):
            try:
                project = resolve_project(project)
            except Exception:
                pass
        project = project or "default"
        forget_queued = getattr(self._orch, "forget_assign_queued", None)
        if callable(forget_queued):
            forget_queued(project, role)
        message = str(result[1] or "assign ถูกปฏิเสธ")
        if "ยืนยัน spec" in message:
            next_step = "เปิดหน้าต่าง cockpit กดยืนยัน spec แล้วสั่ง assign งานนี้ใหม่"
        elif "เพดาน" in message and "ยืนยัน" in message:
            next_step = "ตรวจสถานะงานและกดยืนยันในหน้าต่าง cockpit แล้วสั่ง assign ใหม่"
        else:
            next_step = "ทำตามเงื่อนไขที่แจ้งด้านบน แล้วสั่ง assign งานนี้ใหม่"
        notify(
            project,
            f"⚠️ assign ของ {role} ถูกปฏิเสธหลัง CLI ตอบรับคิวแล้ว:\n{message}\nวิธีทำต่อ: {next_step}",
            from_role=role,
            note=message[:200],
            kind="assign-rejected",
        )

    def _on_ready_read(self, sock: QTcpSocket) -> None:
        # Reject connections whose buffered data exceeds the frame cap without a
        # terminating newline — canReadLine() will be False while bytesAvailable()
        # grows, indicating a partial / unterminated oversized frame.
        available = sock.bytesAvailable() if hasattr(sock, "bytesAvailable") else 0
        if available > _MAX_FRAME_BYTES and not sock.canReadLine():
            self._reply(sock, ok=False, msg="frame too large (unterminated)")
            sock.disconnectFromHost()
            self._open_connections.pop(sock, None)
            return

        # read everything currently available, split on newline, dispatch each
        while sock.canReadLine():
            # Cap each frame to _MAX_FRAME_BYTES.  Pass maxSize to readLine() so
            # Qt truncates at the boundary rather than buffering a giant line.
            raw_bytes = bytes(sock.readLine(_MAX_FRAME_BYTES + 2))
            if len(raw_bytes) > _MAX_FRAME_BYTES:
                self._reply(sock, ok=False, msg="frame too large")
                sock.disconnectFromHost()
                self._open_connections.pop(sock, None)
                return
            line = raw_bytes.decode("utf-8", "replace").strip()
            if not line:
                continue
            # Update last-activity timestamp so the reaper gives this connection
            # another full idle window.  Keep it in _open_connections (don't pop)
            # so the connection still counts toward _MAX_CONNECTIONS.
            self._open_connections[sock] = time.time()
            try:
                req = json.loads(line)
            except json.JSONDecodeError as e:
                self._reply(sock, ok=False, msg=f"bad json: {e}")
                continue
            if not isinstance(req, dict):
                self._reply(sock, ok=False, msg="request must be a JSON object")
                continue
            # Validate required field types early — malformed values for cmd/from/auth
            # would otherwise raise AttributeError inside _dispatch.
            for _field in ("cmd", "from", "auth"):
                _val = req.get(_field)
                if _val is not None and not isinstance(_val, str):
                    self._reply(sock, ok=False, msg=f"field {_field!r} must be a string")
                    break
            else:
                self._dispatch(sock, req)

    def _peer_runs_under_a_pane(self, sock) -> bool | None:
        """#842: True when the TCP client process descends from a cockpit
        pane's process (so it is an agent, whatever `from`/env it claims),
        False when it provably does not (a human terminal), None when that
        could not be established. Identity from the OS, not the request."""
        try:
            import psutil

            peer_port = int(sock.peerPort())
            server_port = int(self._server.serverPort())
            pid = next(
                (
                    c.pid
                    for c in psutil.net_connections(kind="tcp")
                    if c.laddr
                    and c.raddr
                    and c.laddr.port == peer_port
                    and c.raddr.port == server_port
                    and c.pid
                ),
                None,
            )
            if pid is None:
                return None
            pane_pids = set()
            for panes in getattr(self._orch, "_panes_by_project", {}).values():
                for pane in panes.values():
                    session = getattr(pane, "session", None)
                    pane_pid = getattr(session, "_pid", None)
                    if isinstance(pane_pid, int):
                        pane_pids.add(pane_pid)
            chain = {pid} | {p.pid for p in psutil.Process(pid).parents()}
            return bool(chain & pane_pids)
        except Exception:
            return None

    def _pm_send(self, from_project: str | None, req: dict) -> tuple[bool, str]:
        """`takkub pm send --project X "<msg>"` — the PM pane hands work to
        project X's Lead. The Lead-token gate already ran (`pm-send` is in
        `_LEAD_ONLY_CMDS`); this adds the PM-only rule and the target checks.
        Delivery goes through `Orchestrator.send`, so an unopened project's
        message waits for its Lead the same way any send to an unspawned role
        does. Known limit: the Lead token is per-cockpit, not per-project, so
        the PM check trusts the caller's `from_project` like every other
        Lead-token command does."""
        from . import config
        from .pm_project import is_pm_project

        if not is_pm_project(from_project):
            return False, "pm send ใช้ได้เฉพาะจาก Lead ของแท็บ PM"
        target = str(req.get("project") or "").strip()
        text = str(req.get("msg") or "").strip()
        if not target or not text:
            return False, "pm send ต้องมี --project <ชื่อ> และข้อความงาน"
        if is_pm_project(target):
            return False, "pm send ส่งเข้าแท็บ PM เองไม่ได้"
        known = (config.load_projects().get("projects") or {}).keys()
        if target not in known:
            return False, f"ไม่รู้จักโปรเจค '{target}' (ดูชื่อได้จาก takkub pm projects)"
        lead_pane = self._orch._project_panes(target).get("lead")
        lead_running = bool(
            lead_pane is not None and lead_pane.session is not None and lead_pane.session.is_alive
        )
        ok, msg = self._orch.send(
            "lead",
            msg=f"{PM_SEND_PREFIX}{text}",
            from_role="PM",
            project=target,
            kind=req.get("kind", "instruction"),
        )
        if ok and not lead_running:
            # The stock queued reply tells the sender to `takkub assign --role
            # lead`, which PM can't do. Say what actually happens instead.
            msg = (
                f"แท็บ {target} ยังไม่เปิด (ไม่มี Lead รันอยู่) เก็บงานไว้แล้ว "
                f"จะส่งให้ Lead ของ {target} ทันทีที่เปิดแท็บนั้น"
            )
        elif ok:
            msg = f"ส่งงานถึง Lead ของ {target} แล้ว ({msg})"
        return ok, msg

    def _caller_is_lead(self, req: dict) -> bool:
        """True if the request carries the Lead capability token. Used to gate
        sensitive read-only payloads (M3#16) without timing side-channels."""
        lead_token = getattr(self._orch, "_lead_token", None)
        caller_auth = req.get("auth") or ""
        return bool(
            lead_token
            and caller_auth
            and secrets.compare_digest(caller_auth.encode(), lead_token.encode())
        )

    def _dispatch(self, sock: QTcpSocket, req: dict) -> None:
        cmd = (req.get("cmd") or "").lower()
        # `from_project` is stamped by the cli when the calling pane was
        # spawned with TAKKUB_PROJECT set. Manual terminal invocations
        # don't carry it; the orchestrator falls back to the active
        # project in that case. Reserved for the multi-tab refactor —
        # currently informational and only used to scope `list`.
        from_project = req.get("from_project")

        # Layer 1 — role gate: check the stamped `from` field before the
        # token check.  cli.py stamps `from: _from_role()` on every request
        # so the server can see who is calling.  If the field is absent or is
        # not "lead", reject lifecycle commands immediately.  This blocks
        # confused teammate panes that open the TCP socket directly and try to
        # call assign/spawn/close without the lead token (Gap B hardening).
        # #684: every backlog verb is Lead's planning surface (and
        # backlog-assign fires a real assign), so gate them like the rest —
        # exact-set membership can't express the family, so add the prefix.
        _is_lead_only = cmd in _LEAD_ONLY_CMDS or cmd.startswith("backlog-")
        # #852: a pane may read the messages addressed to ITS OWN role — the
        # identity comes from its pane token, never the caller-supplied `from`.
        if cmd == "messages" and not req.get("drop") and not self._caller_is_lead(req):
            pane_tokens = getattr(self._orch, "_pane_tokens", {})
            identity = (
                pane_tokens.get(req.get("auth") or "") if isinstance(pane_tokens, dict) else None
            )
            if identity and identity[1] == (req.get("role") or ""):
                _is_lead_only = False
                from_project = identity[0]
        if _is_lead_only:
            from_role = (req.get("from") or "").lower().strip()
            if from_role != "lead":
                self._reply(sock, ok=False, msg=f"role gate: only lead can {cmd}")
                return

        # Layer 2 — capability token: verify TAKKUB_LEAD_TOKEN so that even a
        # process that spoofs `from: "lead"` cannot proceed without the token
        # injected into the Lead pane's env by the orchestrator.
        # secrets.compare_digest prevents timing-side-channel attacks.
        if _is_lead_only:
            lead_token = getattr(self._orch, "_lead_token", None)
            caller_auth = req.get("auth") or ""
            if not lead_token or not secrets.compare_digest(
                caller_auth.encode(), lead_token.encode()
            ):
                self._reply(
                    sock,
                    ok=False,
                    msg=f"unauthorized: lead-only command {self._instance_context()}",
                )
                return

        # A raw shell pane executes text without a specialist task boundary.
        # In a restricted project, sending commands there would let Lead route
        # implementation around the visible specialist assignment policy.
        if cmd in {"assign", "spawn", "send", "submit"}:
            target_role = str(req.get("to") if cmd == "send" else req.get("role") or "")
            if target_role.split("#", 1)[0].lower() == "shell":
                from .lead_enforcement import lead_is_restricted

                if lead_is_restricted(from_project):
                    _log_event(
                        "lead_policy_denied",
                        role="lead",
                        project=from_project,
                        task="",
                        tool=cmd,
                        target="shell",
                        reason="unscoped_shell_pane",
                    )
                    self._reply(
                        sock,
                        ok=False,
                        msg="restricted project cannot route commands through an unscoped shell pane",
                    )
                    return

        # Layer 3 — send-as-lead guard. `send` isn't lead-only (teammates
        # message each other peer-to-peer), but a payload claiming
        # `from: lead` would otherwise inject a `[lead → x]` message into
        # another pane that any local process can forge. Demand the Lead
        # token whenever the caller claims to *be* Lead, regardless of which
        # non-lifecycle command they ran. Skipped when `from` is empty
        # (manual terminal invocations) or any other role.
        from_role_norm = (req.get("from") or "").lower().strip()
        if cmd in _LEAD_SPOOF_GUARDED_CMDS and from_role_norm == "lead":
            lead_token = getattr(self._orch, "_lead_token", None)
            caller_auth = req.get("auth") or ""
            if not lead_token or not secrets.compare_digest(
                caller_auth.encode(), lead_token.encode()
            ):
                self._reply(sock, ok=False, msg=f"unauthorized: {cmd} as lead requires token")
                return

        # done/progress: reject from_role == "lead" — Lead never closes (or
        if from_role_norm == "lead" and cmd in {
            "assign",
            "spawn",
            "send",
            "close",
            "close-all",
            "kill",
            "submit",
            "service-stop",
            "pipeline-run",
            "goal",
            "end-session",
            "restart",
            "report-send",
            "skill-learn",
            "subagent-done",
            "pm-send",
        }:
            state = getattr(self._orch, "_pane_state", {}).get(f"{from_project}::lead")
            readiness_file = getattr(state, "lead_readiness_file", "")
            if isinstance(readiness_file, str) and readiness_file:
                from .lead_readiness import reason

                error = reason(readiness_file, project=from_project)
                if error:
                    self._reply(sock, ok=False, msg=error)
                    return

        # done/progress: reject from_role == "lead" — Lead never closes (or
        # progress-reports on) itself. This guard lives at the orchestrator
        # level too; both layers protect against the done→close chain
        # accidentally targeting the Lead pane.
        if cmd in ("done", "progress") and from_role_norm == "lead":
            self._reply(sock, ok=False, msg=f"lead cannot call {cmd}")
            return

        # #510/#512 M3 (review 2026-09-07): `assign --role lead --team
        # <preset> "task"` sets a per-task team_preset override that, for
        # solo-lead/pair, LIFTS Lead's own Edit/Write caps (see
        # pane_guard.evaluate_lead_direct_edit's team_preset.lead_may_implement
        # check, #587 A3). `assign` is lead-only (Layer
        # 1 above already requires from_role == "lead" to even reach here),
        # so a running Lead pane calling this on itself is Lead granting
        # itself write access to the very project the guard exists to
        # restrict it from — the one caller this permission escalation must
        # never come from. `--team` is only legitimate from a surface the
        # user actually drives: Settings, `takkub team set` from a non-pane
        # terminal (from_role empty), or the mobile app. cli_server already
        # has from_role_norm computed above — reject here before the
        # override ever reaches `Orchestrator.assign`.
        if (
            cmd == "assign"
            and from_role_norm == "lead"
            and (str(req.get("team", "") or "").strip())
        ):
            self._reply(
                sock,
                ok=False,
                msg=(
                    "lead cannot set --team on itself — this would let Lead lift its own "
                    "edit-permission guard unsupervised. Use Settings or `takkub team set` "
                    "from a non-pane terminal instead."
                ),
            )
            return

        # Layer 4 — per-pane capability token for `done`, `progress`, `send`,
        # `answer-picker`, `design` (publish/approve/revise), and every
        # `preview` action except the read-only `status` (#365 phase 3+5
        # review MUST-FIX: these two used to trust the caller-supplied
        # `from_project` outright — reachable by ANY local process with no
        # token at all — letting a spoofed `from_project` open/close another
        # project's Preview or publish/approve/revise a design artifact
        # under its name; `preview status` alone stays at the same
        # trust-local tier as `list`/`ram-status`, matching the module
        # docstring above `Orchestrator.preview_command`).
        #
        # Each non-Lead pane receives TAKKUB_PANE_TOKEN in its env at spawn time.
        # The token is bound to (project, role) server-side. For these commands,
        # callers MUST present their token in the `auth` field. The server derives
        # caller identity (from_role, from_project) from the token instead of
        # trusting the caller-supplied `from`/`from_project` fields.
        #
        # Raw clients that haven't been spawned by the orchestrator have no token
        # and are rejected for these commands.
        _gated_preview = cmd == "preview" and (req.get("action") or "") != "status"
        _token_gated_cmds = (
            "done",
            "progress",
            "activity",  # #617: MCP-tool progress stamp from the pane's own hook
            "spawn-service",  # #429: identity of the starting pane is recorded
            "service-list",
            "send",
            "answer-picker",
            "hook",
            "session-report",
            "design",
        )
        if cmd in _token_gated_cmds or _gated_preview:
            caller_auth = req.get("auth") or ""
            pane_tokens: dict[str, tuple[str, str]] = getattr(self._orch, "_pane_tokens", {})
            retired = getattr(self._orch, "_retired_pane_tokens", {})
            retired = retired if isinstance(retired, dict) else {}
            bindings = getattr(self._orch, "_pane_token_sessions", {})
            bindings = bindings if isinstance(bindings, dict) else {}
            identity = pane_tokens.get(caller_auth)
            stale_session = False
            if identity and caller_auth in bindings:
                current = self._orch._project_panes(identity[0]).get(identity[1])
                stale_session = current is None or current.session is not bindings[caller_auth]
            recovery_send = cmd == "send" and req.get("to") == "lead"
            # Lead token is valid for `send` (Lead sends task specs to teammates),
            # `hook` and `session-report` (Lead's own claude session also fires
            # Stop/Notification/SessionStart hooks — the done-gate itself is a
            # no-op for Lead) but not `done`/`progress` (Lead cannot report on
            # itself). `answer-picker` is remote-mobile-only (remote AskUserQuestion fix: Remote's
            # `api.lead_say` never sends `from: lead`, always `from: remote`,
            # same as `send` already does for chat messages) — it reuses this
            # same lead-token branch rather than `_LEAD_ONLY_CMDS` because it
            # isn't Lead calling itself, it's the mobile client relaying key
            # presses into the Lead pane's own PTY.
            lead_token = getattr(self._orch, "_lead_token", None)
            if (
                lead_token
                and caller_auth
                and secrets.compare_digest(caller_auth.encode(), lead_token.encode())
            ):
                # Lead is sending — identity already verified by the lead-spoof
                # guard above; allow through with the caller-supplied from/project.
                pass
            elif identity and (not stale_session or recovery_send):
                # Valid pane token — derive identity from the server's registry,
                # overriding whatever the caller put in `from`/`from_project`.
                _tok_project, _tok_role = pane_tokens[caller_auth]
                req = {**req, "from": _tok_role, "from_project": _tok_project}
                from_project = _tok_project
                from_role_norm = _tok_role
            elif caller_auth in retired and recovery_send:
                _tok_project, _tok_role = retired[caller_auth]
                req = {
                    **req,
                    "from": _tok_role,
                    "from_project": _tok_project,
                    "msg": "[retired session recovery] " + str(req.get("msg", "")),
                }
                from_project = _tok_project
                from_role_norm = _tok_role
            else:
                recovery_hint = ""
                if cmd == "done":
                    recovery_hint = (
                        ' Recovery: takkub send --to lead "done rejected; please recover this pane"'
                    )
                    # Never attribute a forged role/project from an invalid request.
                    known = identity or retired.get(caller_auth)
                    target_project, target_role = known or (
                        self._orch._resolve_project(None),
                        "unknown",
                    )
                    warned = getattr(self, "_done_auth_warned", set())
                    if (target_project, target_role) not in warned:
                        self._orch._notify_lead(
                            target_project,
                            f"[done-auth-rejected] {target_role}: completion rejected; recover pane/session credentials.",
                            from_role="system",
                            note="done_auth_rejected",
                            kind="done-auth-rejected",
                        )
                        warned.add((target_project, target_role))
                        self._done_auth_warned = warned
                self._reply(
                    sock,
                    ok=False,
                    msg=(
                        f"unauthorized: {cmd} requires a valid pane token (TAKKUB_PANE_TOKEN) "
                        f"{self._instance_context()}{recovery_hint}"
                    ),
                )
                return

        # list/status: intentionally open — trust-local model; any local process
        # may query pane state without a token.  If the threat model is tightened
        # to require tokens for every command, add them to _LEAD_ONLY_CMDS or the
        # pane-token gate above.

        try:
            if cmd in ("spawn", "assign"):
                # Spawning a pane is heavy (QWebEngine init) and runs on THIS
                # thread — the same one serving IPC + UI. Doing it inline blocked
                # the reply until the pane was up, routinely blowing the client's
                # 15 s timeout and making `takkub` look hung. Ack immediately and
                # run the spawn on the next event-loop tick (the reply is already
                # flushed to the socket by then). The real outcome shows up via
                # `takkub list` / done events; failures are logged in spawn().
                role = req.get("role")
                if not role:
                    self._reply(sock, ok=False, msg="missing arg: 'role'")
                    return
                from .removed_providers import is_removed_provider, removed_provider_message

                if is_removed_provider(role):  # #725
                    self._reply(sock, ok=False, msg=removed_provider_message(role))
                    return
                # #510: same "reply synchronously, don't just let the deferred
                # orch.assign()/spawn() reject it" reasoning as the cwd/
                # worktree-collision pre-checks below — a disabled role's
                # spawn is fired off the QTimer AFTER the "queued" ack goes
                # out, so without this the caller sees a false ok=True.
                from .pipeline_config import is_role_enabled

                _resolve_project_role = getattr(self._orch, "_resolve_project", None)
                project_ns_role = (
                    _resolve_project_role(from_project)
                    if _resolve_project_role is not None
                    else None
                )
                if not isinstance(project_ns_role, str):
                    # A stub orchestrator without a real `_resolve_project`
                    # (or one returning something un-project-like, e.g. a
                    # bare `MagicMock()` in tests) degrades to the same
                    # "default namespace" fallback the cwd-validation
                    # pre-check above uses, rather than handing a non-string
                    # into pipeline_config's on-disk path resolution.
                    project_ns_role = from_project or "default"
                if not is_role_enabled(str(role), project_ns_role):
                    base_role_disabled = str(role).split("#", 1)[0].strip().lower()
                    self._reply(
                        sock,
                        ok=False,
                        msg=(
                            f"role {base_role_disabled} ถูกปิดใน Settings ของโปรเจคนี้ "
                            f"({project_ns_role}) — เปิดที่ Providers & Roles หรือใช้ role อื่น"
                        ),
                    )
                    return
                # #512: same "reply synchronously" reasoning as the #510 check
                # just above — a role the project's team preset doesn't
                # include in its roster never reaches the deferred assign()/
                # spawn() either.
                from .team_preset import can_spawn as _team_can_spawn_precheck

                _team_ok, _team_msg = _team_can_spawn_precheck(str(role), project_ns_role)
                if not _team_ok:
                    self._reply(sock, ok=False, msg=_team_msg)
                    return
                if cmd == "assign":
                    from .team_preset import can_use_substitute_slot

                    _slot_ok, _slot_msg = can_use_substitute_slot(
                        str(role), str(req.get("task") or ""), project_ns_role, req.get("provider")
                    )
                    if not _slot_ok:
                        self._reply(sock, ok=False, msg=_slot_msg)
                        return
                # #143: cwd escaping the project's configured paths used to be
                # caught only inside spawn() — which runs AFTER the "task
                # queued" ack below (async, next event-loop tick). The Lead
                # saw a false "ok" and only found out it failed once the
                # deferred [spawn-failed] notice arrived. Validate here,
                # synchronously, before any ack goes out.
                cwd_req = req.get("cwd")
                if cwd_req:
                    _resolve_project = getattr(self._orch, "_resolve_project", None)
                    project_ns = (
                        _resolve_project(from_project)
                        if _resolve_project is not None
                        else (from_project or "default")
                    )
                    if project_ns != "default":
                        from .orchestrator_text import cwd_validation_error

                        cwd_err = cwd_validation_error(str(cwd_req), project_ns, role)
                        if cwd_err:
                            self._reply(sock, ok=False, msg=cwd_err)
                            return
                if cmd == "assign":
                    req_base_role = role.split("#", 1)[0].strip().lower()
                    mode_requested = req.get("mode")
                    if req_base_role == "reviewer":
                        if mode_requested is None:
                            mode_requested = "code"
                        elif mode_requested not in {"code", "e2e", "ui", "pane", "subagent"}:
                            self._reply(
                                sock,
                                ok=False,
                                msg="--mode for reviewer must be code, e2e, or ui",
                            )
                            return
                    else:
                        from .routing_planner import REVIEWER_MODE_ALIASES

                        alias_mode = REVIEWER_MODE_ALIASES.get(req_base_role)
                        if alias_mode is not None:
                            # #613: qa/critic ARE reviewer --mode e2e/ui — the
                            # client already resolved a bare role to this
                            # alias mode, so it must not bounce back here.
                            if mode_requested is None:
                                mode_requested = alias_mode
                            elif mode_requested == alias_mode:
                                pass
                            elif mode_requested in {"code", "e2e", "ui"}:
                                self._reply(
                                    sock,
                                    ok=False,
                                    msg=(
                                        f"--role {req_base_role} ผูกกับ --mode {alias_mode} "
                                        f"อยู่แล้ว (#513) — ใช้ --role reviewer --mode "
                                        f"{mode_requested} แทนถ้าต้องการโหมดนั้น"
                                    ),
                                )
                                return
                            elif mode_requested not in {"pane", "subagent"}:
                                self._reply(sock, ok=False, msg="--mode must be pane or subagent")
                                return
                        else:
                            if mode_requested in {"code", "e2e", "ui"}:
                                self._reply(
                                    sock,
                                    ok=False,
                                    msg=f"--mode {mode_requested} is only valid for --role reviewer",
                                )
                                return
                            if mode_requested is not None and mode_requested not in {
                                "pane",
                                "subagent",
                            }:
                                self._reply(sock, ok=False, msg="--mode must be pane or subagent")
                                return
                    # #1029: a worktree assign to a bare role whose pane is
                    # mid-task used to be refused ("type reviewer#2 yourself")
                    # while the same assign in shared mode queued. Open the
                    # next free instance instead — every later step sees the
                    # `role#N` name exactly as if the Lead had typed it.
                    instance_note = ""
                    if (
                        str(req.get("isolation", "shared") or "shared") == "worktree"
                        and mode_requested != "subagent"
                        and int(req.get("shard_total", 0) or 0) == 0
                        and not bool(req.get("plan", False))
                        and "#" not in str(role)
                    ):
                        _next_instance_fn = getattr(self._orch, "next_worktree_instance", None)
                        _next_instance = None
                        if callable(_next_instance_fn):
                            from .routing_planner import _MODE_TO_LEGACY_ROLE as _MODE_PANE

                            _pane_role = (
                                _MODE_PANE.get(str(mode_requested or ""), req_base_role)
                                if req_base_role == "reviewer"
                                else req_base_role
                            )
                            try:
                                _next_instance = _next_instance_fn(
                                    str(role), from_project, _pane_role
                                )
                            except Exception:
                                _next_instance = None
                        if isinstance(_next_instance, str) and _next_instance:
                            instance_note = (
                                f"[{role} กำลังทำงานอยู่ → เปิด {_next_instance} ให้ "
                                "(pane + worktree ของตัวเอง ไม่แตะงานที่ค้างอยู่) #1029]"
                            )
                            _log_event(
                                "assign_worktree_next_instance",
                                role=role,
                                project=from_project,
                                instance=_next_instance,
                            )
                            role = _next_instance
                    # #364 lever 2: when the caller left --mode unset, decide
                    # pane vs. subagent here instead of defaulting straight to
                    # "pane" — an explicit --mode from the caller always wins
                    # (resolve_auto_assign_mode returns it unchanged).
                    # #641: `--shards N` resolved client-side to ONE pane + N
                    # native subagents arrives as `subagent_fanout: N`.
                    subagent_fanout_req = int(req.get("subagent_fanout", 0) or 0)
                    if subagent_fanout_req > 1 and mode_requested == "subagent":
                        self._reply(
                            sock,
                            ok=False,
                            msg=(
                                "subagent fan-out (--shards N) ใช้กับ --mode subagent ไม่ได้ — "
                                "ใช้ --fanout pane หรือตัด --mode ออก"
                            ),
                        )
                        return
                    mode, auto_mode_note = resolve_auto_assign_mode(
                        role,
                        req.get("task", ""),
                        requested_mode=mode_requested,
                        isolation=str(req.get("isolation", "shared") or "shared"),
                        model=(str(req.get("model", "") or "").strip() or None),
                        provider=(str(req.get("provider", "") or "").strip().lower() or None),
                        effort=(str(req.get("effort", "") or "").strip().lower() or None),
                        plan=bool(req.get("plan", False)),
                        shard_total=int(req.get("shard_total", 0)),
                        project=from_project,
                        subagent_fanout=subagent_fanout_req,
                    )
                    if auto_mode_note:
                        _log_event(
                            "auto_assign_mode",
                            role=role,
                            project=from_project,
                            mode=mode,
                            note=auto_mode_note,
                        )
                    from .provider_config import (
                        assign_effort_override_error,
                        assign_model_override_error,
                        assign_provider_override_error,
                    )

                    provider_req = str(req.get("provider", "") or "").strip().lower() or None
                    if provider_req:
                        provider_error = assign_provider_override_error(provider_req)
                        if provider_error:
                            self._reply(sock, ok=False, msg=provider_error)
                            return
                    model_error = assign_model_override_error(
                        role,
                        req.get("model"),
                        from_project,
                        provider_override=provider_req,
                    )
                    if model_error:
                        self._reply(sock, ok=False, msg=model_error)
                        return
                    effort_error = assign_effort_override_error(
                        role,
                        req.get("effort"),
                        from_project,
                        provider_override=provider_req,
                    )
                    if effort_error:
                        self._reply(sock, ok=False, msg=effort_error)
                        return
                    # #162: assign() itself already rejects this, but it runs
                    # deferred (QTimer below) and its return value is never
                    # relayed back to the socket — the ack a few lines down
                    # is unconditionally ok=True regardless of what the
                    # deferred call returns. Without this synchronous
                    # pre-check a rejected worktree collision would look like
                    # a success to the caller. Mirrors the cwd check above.
                    isolation_req = str(req.get("isolation", "shared") or "shared")
                    if isolation_req == "worktree":
                        _collision_check = getattr(
                            self._orch, "_worktree_bare_role_collision", None
                        )
                        if _collision_check is not None:
                            collision_err = _collision_check(role, from_project)
                            if collision_err:
                                self._reply(sock, ok=False, msg=collision_err)
                                return
                    # #233: dedup an identical (project, role, task) assign seen
                    # again within _ASSIGN_DEDUP_WINDOW_S — makes a client retry
                    # after a client-side timeout safe (never a double-dispatch)
                    # without needing the caller to pass an explicit request id.
                    _resolve_project_fp = getattr(self._orch, "_resolve_project", None)
                    project_ns_fp = (
                        _resolve_project_fp(from_project)
                        if _resolve_project_fp is not None
                        else (from_project or "default")
                    )
                    fp = self._assign_fingerprint(project_ns_fp, role, req.get("task", ""), mode)
                    from .work_discipline import (
                        is_spec_confirmation_enabled,
                        needs_spec_confirmation,
                    )

                    awaiting_spec = (
                        cmd == "assign"
                        and is_spec_confirmation_enabled()
                        and needs_spec_confirmation(str(req.get("task", "") or ""))
                    )
                    now_fp = time.time()
                    # #936: stamped only once the assign is accepted (below) —
                    # a rejected one (closed --backlog, impact error) must not
                    # make the corrected retry look like a duplicate.
                    last_seen = self._recent_assign_fingerprints.get(fp)
                    if last_seen is not None and (now_fp - last_seen) < _ASSIGN_DEDUP_WINDOW_S:
                        self._reply(
                            sock,
                            ok=True,
                            msg=(
                                f"รอผู้ใช้ยืนยัน spec ในหน้าต่าง cockpit สำหรับ {role} "
                                "(คำขอเดิมยังรออยู่ ไม่ส่งซ้ำ)"
                                if awaiting_spec and fp in self._pending_spec_assigns
                                else f"task already queued for {role} moments ago "
                                "(deduped — safe retry, not re-dispatched)"
                            ),
                        )
                        return
                # #714: backlog is the mandatory entry point for new work —
                # every assign runs under a card (`--backlog <id>`, or one
                # created from the task text), and starting new work reports
                # what else is still pending. Synchronous so a bad id fails
                # the ack and the card id + pending list ride back on it.
                if cmd == "assign":
                    from .impact_contract import plan_from_task

                    _impact_plan, impact_error = plan_from_task(
                        str(req.get("task", "") or ""), str(req.get("scope", "normal") or "normal")
                    )
                    if impact_error:
                        self._reply(sock, ok=False, msg=impact_error)
                        return
                backlog_note = ""
                _backlog_fn = getattr(self._orch, "backlog_for_assign", None)
                if (
                    cmd == "assign"
                    and callable(_backlog_fn)
                    and str(role).split("#", 1)[0].strip().lower() != "lead"
                ):
                    _ack = str(req.get("ack_ceiling", "") or "").strip()
                    try:
                        b_res = _backlog_fn(
                            from_project,
                            str(role),
                            str(req.get("task", "") or ""),
                            (str(req.get("backlog_id", "") or "").strip() or None),
                            **({"ack_ceiling": _ack} if _ack else {}),
                        )
                    except Exception:
                        # Backlog trouble never blocks the assign itself.
                        b_res = None
                    if isinstance(b_res, tuple) and len(b_res) == 3:
                        b_ok, b_note, _b_id = b_res
                        if b_ok is False:
                            self._reply(sock, ok=False, msg=str(b_note))
                            return
                        backlog_note = b_note if isinstance(b_note, str) else ""
                if cmd == "assign" and req.get("fresh_worktree") and backlog_note:
                    _forget = getattr(self._orch, "worktree_reuse_forget", None)
                    _act = getattr(self._orch, "activate_assign_backlog", None)
                    if callable(_act):
                        _act(from_project, str(role), str(req.get("task", "") or ""))
                    if callable(_forget):
                        _forget(from_project, str(role))
                if cmd == "assign":
                    self._recent_assign_fingerprints[fp] = now_fp
                if cmd == "assign" and mode == "subagent":
                    ok, msg = self._orch.assign(
                        role,
                        cwd=req.get("cwd"),
                        task=req.get("task", ""),
                        requires_commit=bool(req.get("requires_commit", False)),
                        auto_chain=bool(req.get("auto_chain", False)),
                        shard_total=int(req.get("shard_total", 0)),
                        isolation=str(req.get("isolation", "shared") or "shared"),
                        project=from_project,
                        feature=str(req.get("feature", "") or ""),
                        mode=mode,
                        team=(str(req.get("team", "") or "").strip().lower() or None),
                        base_ref=(str(req.get("base_ref", "") or "").strip() or None),
                        wt_branch=(str(req.get("wt_branch", "") or "").strip() or None),
                        distinct_from=(
                            str(req.get("distinct_from", "") or "").strip().lower() or None
                        ),
                        scope=str(req.get("scope", "auto") or "auto"),
                        spec_confirmation=(str(req.get("spec_confirmation", "") or "") or None),
                        budget_confirmation=(str(req.get("budget_confirmation", "") or "") or None),
                    )
                    if auto_mode_note:
                        msg = f"{msg}\n[{auto_mode_note}]"
                    if backlog_note:
                        msg = f"{msg}\n{backlog_note}"
                    self._reply(sock, ok=ok, msg=msg)
                    return
                if cmd == "spawn":
                    # #641 round 2: an external `spawn role#N` would otherwise
                    # walk straight past the assign gate and open the sibling
                    # pane anyway. Internal fan-out spawns never come through
                    # this socket path.
                    from .shard_fanout import direct_instance_assign_error

                    _spawn_instance_err = direct_instance_assign_error(
                        str(role), project=from_project
                    )
                    if _spawn_instance_err:
                        self._reply(sock, ok=False, msg=_spawn_instance_err)
                        return
                delay = self._next_spawn_delay_ms(role, from_project)
                if cmd == "spawn":
                    self._fire_staggered(
                        delay,
                        lambda: self._orch.spawn(role, cwd=req.get("cwd"), project=from_project),
                    )
                    self._reply(
                        sock,
                        ok=True,
                        msg=f"spawning {role} (async, +{delay}ms){self._spawn_block_note()}",
                    )
                else:
                    if awaiting_spec:
                        self._pending_spec_assigns.add(fp)
                    # #497: stamp the just-accepted assign BEFORE the actual
                    # dispatch below (staggered off the QTimer, may not run
                    # for `delay`ms) so a `takkub wait` issued in the same
                    # breath can see this role via `begin_wait`'s auto-detect
                    # instead of finding nothing yet and failing outright.
                    _note_queued_fn = getattr(self._orch, "note_assign_queued", None)
                    if callable(_note_queued_fn):
                        _note_queued_fn(project_ns_fp, role)
                    _assign_kwargs = dict(
                        cwd=req.get("cwd"),
                        task=req.get("task", ""),
                        requires_commit=bool(req.get("requires_commit", False)),
                        auto_chain=bool(req.get("auto_chain", False)),
                        shard_total=int(req.get("shard_total", 0)),
                        plan=bool(req.get("plan", False)),
                        isolation=str(req.get("isolation", "shared") or "shared"),
                        project=from_project,
                        feature=str(req.get("feature", "") or ""),
                        model=(str(req.get("model", "") or "").strip() or None),
                        provider=(str(req.get("provider", "") or "").strip().lower() or None),
                        effort=(str(req.get("effort", "") or "").strip().lower() or None),
                        team=(str(req.get("team", "") or "").strip().lower() or None),
                        base_ref=(str(req.get("base_ref", "") or "").strip() or None),
                        wt_branch=(str(req.get("wt_branch", "") or "").strip() or None),
                        distinct_from=(
                            str(req.get("distinct_from", "") or "").strip().lower() or None
                        ),
                        mode=mode,
                        scope=str(req.get("scope", "auto") or "auto"),
                        spec_confirmation=(str(req.get("spec_confirmation", "") or "") or None),
                        budget_confirmation=(str(req.get("budget_confirmation", "") or "") or None),
                        subagent_fanout=subagent_fanout_req,
                    )
                    _wt_inputs_fn = getattr(self._orch, "worktree_assign_inputs", None)
                    if _assign_kwargs["isolation"] == "worktree" and callable(_wt_inputs_fn):
                        # #408: `git worktree add` off the Qt thread, then the
                        # ordinary assign with the prepared worktree.
                        def _staged_worktree_assign(_role=role, _kw=_assign_kwargs):
                            try:
                                _act = getattr(self._orch, "activate_assign_backlog", None)
                                if callable(_act):
                                    _act(_kw["project"], _role, _kw["task"])
                                inputs = _wt_inputs_fn(
                                    _role,
                                    _kw["cwd"],
                                    _kw["project"],
                                    _kw.get("base_ref"),
                                    wt_branch=_kw.get("wt_branch"),
                                )
                            except Exception:
                                inputs = None
                            if not isinstance(inputs, dict) or not inputs:
                                self._run_queued_assign(_role, _kw)
                                return

                            def _create(_inp=inputs):
                                from .worktree_manager import WorktreeInfo, WorktreeManager

                                if _inp.get("reuse"):
                                    return WorktreeInfo.from_dict(_inp["reuse"]), ""
                                created = WorktreeManager().create(
                                    _inp["base_cwd"],
                                    _inp["project_ns"],
                                    _inp["role"],
                                    _inp["ts"],
                                    exclude_ports=_inp["exclude_ports"],
                                    base_ref=_inp.get("base_ref"),
                                    branch_override=_inp.get("wt_branch"),
                                )
                                # #1023: plant the skill copies here, on this
                                # worker. The spawn that follows does the same
                                # job on the GUI thread (`copytree` of every
                                # skill — 8.6 s once) and now finds it done.
                                try:
                                    _new_wt = created[0] if isinstance(created, tuple) else None
                                    if _new_wt is not None and getattr(_new_wt, "path", None):
                                        from .skill_scan import ensure_project_skill_links

                                        ensure_project_skill_links(
                                            _new_wt.path, _inp["project_ns"], copy=True
                                        )
                                except Exception:
                                    pass  # the spawn path repeats it
                                return created

                            def _dispatch_prepared(prepared, _role=_role, _kw=_kw):
                                if prepared is None:
                                    prepared = (
                                        None,
                                        "git worktree add ล้มเหลว (worker) — ใช้ shared cwd แทน",
                                    )
                                _prepared_kw = {**_kw, "worktree_prepared": prepared}
                                self._run_queued_assign(_role, _prepared_kw)

                            self._run_off_thread(_create, _dispatch_prepared)

                        self._fire_staggered(delay, _staged_worktree_assign)
                    else:
                        self._fire_staggered(
                            delay,
                            lambda _role=role, _kw=_assign_kwargs: self._run_queued_assign(
                                _role, _kw
                            ),
                        )
                    ack_msg = (
                        f"รอผู้ใช้ยืนยัน spec ในหน้าต่าง cockpit ก่อนส่งงานให้ {role}"
                        if awaiting_spec
                        else f"task queued for {role} (spawning async, +{delay}ms)"
                        + self._spawn_block_note()
                    )
                    target_role = role
                    if (role or "").strip().lower() == "reviewer" and mode in {"code", "e2e", "ui"}:
                        from .routing_planner import _MODE_TO_LEGACY_ROLE

                        resolved_pane = _MODE_TO_LEGACY_ROLE.get(mode, "reviewer")
                        target_role = resolved_pane
                        ack_msg += f" → pane: {resolved_pane}"
                    # #590 item D: `orchestrator.assign()` runs staggered off
                    # a QTimer and its return value (which includes the
                    # "qa = reviewer --mode e2e · provider ... (ตามแถว
                    # Reviewer)" resolution banner, #590 item B) is never
                    # relayed back to this socket — without this, the CLI
                    # caller had no way to see which Settings row actually
                    # backed a qa/critic (or reviewer --mode e2e/ui) spawn
                    # until the pane showed up. Built from the same
                    # `team_preset.assign_resolution_line` helper the
                    # deferred assign() itself uses, so the two can't drift.
                    from .team_preset import assign_resolution_line as _assign_resolution_line

                    resolution_line = _assign_resolution_line(
                        role,
                        mode,
                        project_ns_fp,
                        provider_override=provider_req,
                        model_override=(str(req.get("model", "") or "").strip() or None),
                    )
                    if resolution_line:
                        ack_msg = f"{resolution_line}{ack_msg}"
                    if cmd == "assign" and auto_mode_note:
                        ack_msg = f"{ack_msg}\n[{auto_mode_note}]"
                    if cmd == "assign" and instance_note:
                        ack_msg = f"{ack_msg}\n{instance_note}"
                    # #831: stale message cleanup belongs to the target execution role,
                    # not the unmapped alias (e.g. reviewer --mode e2e resolves to qa)
                    queued_notice = self._queued_no_pane_suffix(project_ns_fp, target_role)
                    if queued_notice:
                        ack_msg = f"{ack_msg}\n{queued_notice}"
                    if backlog_note:
                        ack_msg = f"{ack_msg}\n{backlog_note}"
                    self._reply(sock, ok=True, msg=ack_msg)
                return
            elif cmd == "send":
                ok, msg = self._orch.send(
                    req["to"],
                    msg=req.get("msg", ""),
                    from_role=req.get("from"),
                    project=from_project,
                    kind=req.get("kind", "instruction"),
                )
            elif cmd == "pm-send":
                ok, msg = self._pm_send(from_project, req)
            elif cmd == "report-send":
                # `project` (an explicit `--project` on the CLI) wins over
                # the auto-stamped `from_project` — mirrors `cmd_report`'s
                # own `getattr(args, "project", None) or _from_project()`
                # resolution, so a report published under a non-active
                # project's namespace pushes to that same project's SSE
                # clients, not whichever project happens to be active.
                ok, msg = self._orch.push_report(
                    req.get("name") or "",
                    req.get("url") or "",
                    req.get("label") or "",
                    int(req.get("size_bytes") or 0),
                    bool(req.get("attachment", False)),
                    project=req.get("project") or from_project,
                )
            elif cmd == "answer-picker":
                ok, msg = self._orch.answer_picker(
                    req.get("key_sequence", ""), project=from_project
                )
            elif cmd == "close" and req.get("cancel"):
                # #1068: Lead calls the task off — recorded as cancelled, not FAILED.
                ok, msg = self._orch.cancel_task(
                    req["role"], project=from_project, reason=str(req.get("reason") or "")
                )
            elif cmd == "close":
                ok, msg = self._orch.close(req["role"], project=from_project)
            elif cmd == "close-all":
                ok, msg = self._orch.close_all_teammates(project=from_project)
            elif cmd == "kill":
                # #430: Lead kills processes under another pane, audited.
                ok, msg = self._orch.kill_pane_children(
                    req.get("role") or "",
                    project=from_project,
                    pid=req.get("pid"),
                    by=req.get("from") or "lead",
                )
            elif cmd == "submit":
                ok, msg = self._orch.submit_composer(req.get("role") or "", project=from_project)
            elif cmd in ("spawn-service", "service-list", "service-stop"):
                ok, msg = self._service_command(cmd, req, from_project)
            elif cmd == "skill-learn":
                ok, msg = self._orch.skill_learn_now(
                    str(req.get("role") or ""),
                    project=from_project,
                    note=str(req.get("note") or ""),
                )
            elif cmd == "restart":
                # Full cockpit restart (persist state → relaunch). The
                # orchestrator emits deferred so this reply flushes first.
                ok, msg = self._orch.request_restart()
            elif cmd == "done":
                _done_role = req.get("from") or ""
                _done_kwargs = dict(
                    note=req.get("note", ""),
                    project=from_project,
                    failed=bool(req.get("failed", False)),
                    blocked=bool(req.get("blocked", False)),
                    force=bool(req.get("force", False)),
                )
                if req.get("cancelled"):
                    _done_kwargs["cancelled"] = True
                # #408: gather the git facts done() needs on a worker thread
                # first, then run done() itself (fast, state-only) on the Qt
                # thread and reply. Orchestrators without the hook (test
                # fakes) or panes with no state take the original inline path.
                _inputs_fn = getattr(self._orch, "done_git_inputs", None)
                _git_inputs = None
                if callable(_inputs_fn):
                    try:
                        _git_inputs = _inputs_fn(_done_role, project=from_project)
                    except Exception:
                        _git_inputs = None
                _impact_active = None
                try:
                    from .task_ledger import open_impact

                    # #1124: a failed/blocked/cancelled report is never checked
                    # against the plan, so it must not wait for the revision.
                    if not (
                        _done_kwargs["failed"]
                        or _done_kwargs["blocked"]
                        or _done_kwargs.get("cancelled")
                    ):
                        _impact_active = open_impact(from_project, _done_role)
                    if not isinstance(_impact_active, dict) or not isinstance(
                        _impact_active.get("impact"), dict
                    ):
                        _impact_active = None
                except Exception:
                    _impact_active = None
                # isinstance, not truthiness: a MagicMock orchestrator (tests)
                # returns a truthy mock here and must stay on the inline path.
                if (isinstance(_git_inputs, dict) and _git_inputs) or _impact_active:
                    _done_key = (str(from_project or ""), _done_role)
                    _inflight = self.__dict__.setdefault("_done_inflight", {})
                    _started = _inflight.get(_done_key)
                    if _started is not None:
                        # #1122: a retry while the first done is still being
                        # recorded must not report the task twice.
                        self._reply(
                            sock,
                            ok=False,
                            msg=(
                                f"done from {_done_role} is already being recorded "
                                f"(started {int(time.time() - _started)}s ago) - do not resend; "
                                "check `takkub list` in a minute"
                            ),
                        )
                        return
                    _inflight[_done_key] = time.time()
                    self.__dict__.setdefault("_awaiting_reply", set()).add(sock)

                    def _collect(_inp=_git_inputs, _impact=_impact_active, _proj=from_project):
                        facts = {}
                        if isinstance(_inp, dict) and _inp:
                            from .worktree_manager import WorktreeManager

                            facts = WorktreeManager().collect_done_git_facts(**_inp)
                        if _impact:
                            from .impact_contract import git_revision

                            facts["impact_revision"] = git_revision(_impact["cwd"], _proj) or ""
                        return facts

                    def _finish(
                        facts, _sock=sock, _role=_done_role, _kw=_done_kwargs, _key=_done_key
                    ):
                        self.__dict__.get("_done_inflight", {}).pop(_key, None)
                        self.__dict__.get("_awaiting_reply", set()).discard(_sock)
                        try:
                            ok, msg = self._orch.done(_role, git_facts=facts, **_kw)
                        except Exception as exc:
                            ok, msg = False, f"done failed: {exc}"
                        self._reply(_sock, ok=ok, msg=msg)

                    self._run_off_thread(_collect, _finish)
                    return
                ok, msg = self._orch.done(_done_role, **_done_kwargs)
            elif cmd == "subagent-done":
                _sa_role = req.get("role") or ""
                _sa_kwargs = dict(
                    note=req.get("note", ""),
                    project=from_project,
                    failed=bool(req.get("failed", False)),
                    **({"cancelled": True} if req.get("cancelled") else {}),
                )
                # #1070: the impact revision may scan sub-repos — read it off
                # the Qt thread (#1061) with the same git_revision `done` uses.
                _sa_cwd = ""
                if not req.get("failed") and not req.get("cancelled"):
                    try:
                        from .task_ledger import open_impact

                        _sa_active = open_impact(from_project, _sa_role)
                        if isinstance(_sa_active, dict) and isinstance(
                            _sa_active.get("impact"), dict
                        ):
                            _sa_cwd = str(_sa_active.get("cwd") or "")
                    except Exception:
                        _sa_cwd = ""
                if _sa_cwd:

                    def _sa_collect(_cwd=_sa_cwd, _proj=from_project):
                        from .impact_contract import git_revision

                        return git_revision(_cwd, _proj) or ""

                    self.__dict__.setdefault("_awaiting_reply", set()).add(sock)

                    def _sa_finish(rev, _sock=sock, _role=_sa_role, _kw=_sa_kwargs):
                        self.__dict__.get("_awaiting_reply", set()).discard(_sock)
                        try:
                            ok, msg = self._orch.subagent_done(
                                _role,
                                **({"impact_revision": rev} if rev is not None else {}),
                                **_kw,
                            )
                        except Exception as exc:
                            ok, msg = False, f"subagent-done failed: {exc}"
                        self._reply(_sock, ok=ok, msg=msg)

                    self._run_off_thread(_sa_collect, _sa_finish)
                    return
                ok, msg = self._orch.subagent_done(_sa_role, **_sa_kwargs)
            elif cmd == "progress":
                # #234: status update that does NOT schedule the pane's
                # teardown — see Orchestrator.progress() docstring.
                ok, msg = self._orch.progress(
                    req.get("from") or "",
                    note=req.get("note", ""),
                    project=from_project,
                )
            elif cmd == "activity":
                # #617: MCP-tool activity stamp — silent (no Lead notice),
                # the same `_real_progress_ts` clock a pane's own
                # `takkub progress()` primes, minus the notification.
                ok, msg = self._orch.stamp_activity(
                    req.get("from") or "",
                    project=from_project,
                )
            elif cmd == "hook":
                ok, blocked, msg = self._orch.consume_pane_hook(
                    req.get("from") or "",
                    project=from_project,
                    event=req.get("event", ""),
                    notification_type=req.get("notification_type", ""),
                )
                self._reply(sock, ok=ok, msg=msg, block=blocked)
                return
            elif cmd == "session-report":
                from_role = req.get("from") or ""
                # #587 C1: only a fresh startup resets Lead's direct-edit
                # budget — resume/clear/compact fire SessionStart too but must
                # not reset it (see orchestrator.consume_session_report).
                if (from_role or "").split("#", 1)[0].strip().lower() == "lead" and req.get(
                    "source", ""
                ) == "startup":
                    try:
                        from . import pane_guard

                        pane_guard.reset_lead_edits(project=from_project)
                    except Exception:
                        pass
                ok, msg = self._orch.consume_session_report(
                    from_role,
                    project=from_project,
                    session_id=req.get("session_id", ""),
                    source=req.get("source", ""),
                    cwd=req.get("cwd", ""),
                )
            elif cmd == "compose-keep":
                ok, msg = self._orch.compose_keep(project=from_project, off=bool(req.get("off")))
            elif cmd == "end-session":
                ok, msg = self._orch.end_session(project=from_project, note=req.get("note", ""))
            elif cmd == "goal":
                # #50: set / clear / show the session objective. Lead-only
                # (gated above). `clear` wins over `text`; absent both = show.
                if req.get("clear"):
                    ok, msg = self._orch.clear_session_goal(project=from_project)
                elif (req.get("text") or "").strip():
                    ok, msg = self._orch.set_session_goal(req["text"], project=from_project)
                else:
                    current = self._orch.get_session_goal(project=from_project)
                    ok, msg = True, (f"current goal: {current}" if current else "no goal set")
            elif cmd == "list":
                detailed = self._orch.list_status_detailed(project=from_project)
                status: dict[str, str] = {}
                for role, info in detailed.items():
                    # #263: show the unified display_state (login-required /
                    # booting / waiting-delivery / busy / unknown) so `takkub
                    # list` can't silently disagree with what the screen
                    # actually shows; falls back to the raw state if a caller
                    # somehow gets a dict predating this key.
                    state = info.get("display_state", info["state"])
                    stall_min = info.get("stall_minutes")
                    if stall_min is not None:
                        state = f"{state} (stalled {stall_min}m)"
                    # #301: quote the quota reset window right on the compact
                    # `takkub list` line too, not just the detailed `status`
                    # report — this is the line a Lead skims most often.
                    quota_resets_at = info.get("quota_resets_at") or 0.0
                    if quota_resets_at:
                        state = f"{state} (resets {_human_duration(quota_resets_at - time.time())})"
                    model = info.get("model")
                    if model:
                        state = f"{state} [{model}]"
                    status[role] = state
                # #510: surface roles OFF in Settings → Providers & Roles for
                # this project right on `takkub list` — the command Lead/user
                # checks most often — instead of only via `takkub doctor` or
                # a rejected assign.
                from .pipeline_config import disabled_roles as _disabled_roles_fn

                _resolve_project_list = getattr(self._orch, "_resolve_project", None)
                project_ns_list = (
                    _resolve_project_list(from_project)
                    if _resolve_project_list is not None
                    else None
                )
                if not isinstance(project_ns_list, str):
                    project_ns_list = from_project or "default"
                self._reply(
                    sock,
                    ok=True,
                    msg="status",
                    status=status,
                    disabled_roles=_disabled_roles_fn(project=project_ns_list),
                )
                return
            elif cmd == "ping":
                from . import config

                self._reply(
                    sock,
                    ok=True,
                    msg="pong",
                    pid=os.getpid(),
                    port=self._server.serverPort(),
                    data_home=str(config.DATA_HOME),
                )
                return
            elif cmd in ("instance-identity", "version"):
                # #354/#564: read-only, same trust level as `list` — lets
                # `takkub doctor` (and cross-instance CLI banners) query instance
                # identity, reported version, and data home.
                from . import config

                self._reply(
                    sock,
                    ok=True,
                    msg="instance identity",
                    pid=os.getpid(),
                    port=self._server.serverPort(),
                    data_home=str(config.DATA_HOME),
                    version=config.instance_display_version(),
                    label=config.instance_identity_label(),
                )
                return
            elif cmd == "worktree-live-paths":
                # #187: read-only, same trust level as `list` — lets `takkub
                # worktree clean` (which is otherwise pure-local/no-socket by
                # design, see cli.py cmd_worktree) refuse to touch a
                # checkout a currently-alive pane still holds.
                paths = sorted(self._orch.live_worktree_paths(project=from_project))
                self._reply(sock, ok=True, msg=f"{len(paths)} live worktree(s)", paths=paths)
                return
            elif cmd == "spawn-queue-status":
                # #141: read-only spawn-arbiter wedge diagnostics. Open like
                # list/status (trust-local model) — no cwd/task content, only
                # a depth/bool/age summary.
                snap = self._spawn_health.snapshot()
                self._reply(
                    sock,
                    ok=True,
                    msg="spawn queue status",
                    queue_depth=snap.queue_depth,
                    spawn_in_progress=snap.spawn_in_progress,
                    spawn_in_progress_age_s=snap.spawn_in_progress_age_s,
                    oldest_queued_age_s=snap.oldest_queued_age_s,
                )
                return
            elif cmd == "performance-status":
                status = self._orch.performance_status(project=from_project)
                self._reply(sock, ok=True, msg="performance status", **status)
                return
            elif cmd == "ram-status":
                # #364 lever 6: read-only, same trust level as
                # performance-status — `takkub doctor --ram`'s live per-pane
                # RAM breakdown.
                ram = self._orch.ram_status()
                self._reply(sock, ok=True, msg="ram status", **ram)
                return
            elif cmd == "workspace-status":
                # #365 phase 10: read-only, same trust level as ram-status —
                # `takkub doctor --workspace`'s live editor/preview/design
                # artifact/watcher diagnostics.
                ws = self._orch.workspace_status(project=from_project)
                self._reply(sock, ok=True, msg="workspace status", **ws)
                return
            elif cmd == "ram-profile":
                # #364 lever 5: read-only, same trust level as ram-status —
                # `takkub doctor --ram --ram-profile`'s opt-in main-process
                # tracemalloc/gc snapshot. Briefly enables tracemalloc if it
                # wasn't already on; never left running (see
                # ram_report.collect_main_process_profile's docstring).
                profile = self._orch.ram_profile()
                self._reply(sock, ok=True, msg="ram profile", **profile)
                return
            elif cmd == "remote-mirror-status":
                # 2026-08-13 remote-mirror-blank fix: `takkub doctor --live`
                # diagnostic for "phone shows nothing back from Lead".
                # Interpretation lives in doctor.check_remote_mirror_live —
                # this handler only gathers the raw live-only facts doctor's
                # pure-logic checks structurally cannot see (in-memory pane
                # state) AND cannot import (the `remote-bolt-on-isolation`
                # import-linter contract forbids both cli_server.py and
                # doctor.py from depending on `agent_takkub.remote`, so this
                # deliberately duplicates remote/notify.py's small uuid/path
                # resolution instead of importing it).
                self._reply(sock, **self._remote_mirror_status(from_project))
                return
            elif cmd == "status":
                since_ts: float | None = None
                since_hhmm = req.get("since")
                if since_hhmm:
                    try:
                        h, m = str(since_hhmm).split(":")
                        now_dt = datetime.now()
                        since_dt = now_dt.replace(
                            hour=int(h), minute=int(m), second=0, microsecond=0
                        )
                        if since_dt > now_dt:
                            from datetime import timedelta

                            since_dt -= timedelta(days=1)
                        since_ts = since_dt.timestamp()
                    except (ValueError, AttributeError):
                        self._reply(
                            sock,
                            ok=False,
                            msg=f"bad --since format: {since_hhmm!r} (use HH:MM)",
                        )
                        return
                report = self._orch.pane_status_report(
                    project=from_project, since_ts=since_ts, role=req.get("role")
                )
                # M3#16: transcript tails can contain secrets and screenshot paths
                # leak the filesystem layout. Surface them only to a caller holding
                # the Lead token; any other local caller (a teammate pane, a manual
                # shell) still gets per-pane state/stall but not the raw content.
                # (The cockpit's own status bar reads pane_status_report directly,
                # not over IPC, so the UI is unaffected.)
                if not self._caller_is_lead(req):
                    for _info in (report.get("panes") or {}).values():
                        if isinstance(_info, dict):
                            _info.pop("transcript_tail", None)
                            _info.pop("transcript_path", None)
                            _info.pop("exit_hint", None)
                            _info.pop("last_screenshot", None)
                self._reply(sock, ok=True, msg="status report", report=report)
                return
            elif cmd == "inbox":
                # #231: `takkub status` could only ever say a role's report was
                # "queued — not yet delivered"; nothing let Lead read the
                # content back out short of hand-Glob'ing runtime/sessions.
                # Lead-only (see _LEAD_ONLY_CMDS above) — same M3#16
                # rationale as status's transcript_tail gate.
                items = self._orch.inbox_report(project=from_project, role=req.get("role"))
                cancelled_count = sum(1 for i in items if i.get("queue") == "cancelled")
                pending_count = len(items) - cancelled_count
                msg = f"{pending_count} pending item(s)"
                if cancelled_count:
                    msg += f" · {cancelled_count} cancelled delivery(s)"
                self._reply(sock, ok=True, msg=msg, items=items)
                return
            elif cmd == "wait-begin":
                # #242: register (or attach to) a wait for one or more roles.
                # See lead_wait.py — this is the single per-project poll
                # registration `takkub wait` blocks on client-side, replacing
                # the hand-rolled `takkub status` loops Lead used to write.
                _resolve_project_wb = getattr(self._orch, "_resolve_project", None)
                project_ns_wb = (
                    _resolve_project_wb(from_project)
                    if _resolve_project_wb is not None
                    else (from_project or "default")
                )
                result = self._orch.begin_wait(
                    project_ns_wb,
                    req.get("roles") or [],
                    float(req.get("timeout") or 0.0),
                )
                self._reply(sock, **result)
                return
            elif cmd == "wait-poll":
                _resolve_project_wp = getattr(self._orch, "_resolve_project", None)
                project_ns_wp = (
                    _resolve_project_wp(from_project)
                    if _resolve_project_wp is not None
                    else (from_project or "default")
                )
                result = self._orch.poll_wait(project_ns_wp, str(req.get("wait_id") or ""))
                self._reply(sock, **result)
                return
            elif cmd == "wait-end":
                _resolve_project_we = getattr(self._orch, "_resolve_project", None)
                project_ns_we = (
                    _resolve_project_we(from_project)
                    if _resolve_project_we is not None
                    else (from_project or "default")
                )
                self._orch.end_wait(project_ns_we, str(req.get("wait_id") or ""))
                self._reply(sock, ok=True, msg="wait ended")
                return
            elif cmd == "wait-cancel":
                # #249 item 5: `takkub wait --cancel` — releases whatever
                # registration is active for this project without needing a
                # wait_id (a fresh CLI invocation never has one).
                _resolve_project_wc = getattr(self._orch, "_resolve_project", None)
                project_ns_wc = (
                    _resolve_project_wc(from_project)
                    if _resolve_project_wc is not None
                    else (from_project or "default")
                )
                cancelled, cancel_msg = self._orch.cancel_wait(project_ns_wc)
                self._reply(sock, ok=cancelled, msg=cancel_msg)
                return
            elif cmd == "harvest":
                harvest_since_ts: float | None = None
                harvest_since_hhmm = req.get("since")
                if harvest_since_hhmm:
                    try:
                        h, m = str(harvest_since_hhmm).split(":")
                        now_dt = datetime.now()
                        since_dt = now_dt.replace(
                            hour=int(h), minute=int(m), second=0, microsecond=0
                        )
                        if since_dt > now_dt:
                            from datetime import timedelta

                            since_dt -= timedelta(days=1)
                        harvest_since_ts = since_dt.timestamp()
                    except (ValueError, AttributeError):
                        self._reply(
                            sock,
                            ok=False,
                            msg=f"bad --since format: {harvest_since_hhmm!r} (use HH:MM)",
                        )
                        return
                harvest_limit = int(req.get("limit", 100))
                harvest_role = req.get("role", "")

                def _do_harvest():
                    return self._orch.harvest_info(
                        harvest_role,
                        project=from_project,
                        since_ts=harvest_since_ts,
                        limit=harvest_limit,
                    )

                def _on_harvest_done(result):
                    if result is None:
                        self._reply(sock, ok=False, msg="harvest failed")
                        return
                    ok_h, msg_h, payload_h = result
                    if ok_h:
                        self._reply(sock, ok=True, msg=msg_h, **payload_h)
                    else:
                        self._reply(sock, ok=False, msg=msg_h)

                self._run_off_thread(_do_harvest, _on_harvest_done)
                return
            elif cmd == "task-show":
                task_role = req.get("role", "")
                ok_t, msg_t, payload_t = self._orch.task_show_info(task_role, project=from_project)
                if ok_t:
                    self._reply(sock, ok=True, msg=msg_t, **payload_t)
                else:
                    self._reply(sock, ok=False, msg=msg_t)
                return
            elif cmd == "messages":
                if req.get("drop"):
                    # #705: Lead-only — retire every still-deliverable message.
                    if not self._caller_is_lead(req):
                        self._reply(sock, ok=False, msg="unauthorized: --drop requires lead token")
                        return
                    ok_d, msg_d, count_d = self._orch.drop_role_messages(
                        req.get("role", ""), project=from_project
                    )
                    self._reply(sock, ok=ok_d, msg=msg_d, dropped=count_d, lines=[])
                    return
                # #277: read-only audit of `takkub send` traffic for one role.
                ok_m, msg_m, lines_m = self._orch.role_message_log(
                    req.get("role", ""),
                    project=from_project,
                    limit=int(req.get("limit", 20) or 20),
                )
                self._reply(sock, ok=ok_m, msg=msg_m, lines=lines_m)
                return
            elif cmd == "tail":
                lines_count = int(req.get("lines", 20) or 20)
                role = (req.get("role") or "").strip()
                if not role:
                    self._reply(sock, ok=False, msg="missing required argument: 'role'")
                    return
                from_role = (req.get("from") or "").lower().strip()
                if from_role and from_role != "lead":
                    self._reply(sock, ok=False, msg="role gate: only lead can tail")
                    return
                if not self._caller_is_lead(req) and from_role == "lead":
                    self._reply(sock, ok=False, msg="unauthorized: tail as lead requires token")
                    return
                ok_t, msg_t, payload_t = self._orch.tail_role_transcript(
                    role, project=from_project, lines=lines_count
                )
                if ok_t:
                    self._reply(sock, ok=True, msg=msg_t, **payload_t)
                else:
                    self._reply(sock, ok=False, msg=msg_t)
                return
            elif cmd == "task-reconcile":
                ok, msg = self._orch.task_reconcile(
                    project=from_project, dry_run=bool(req.get("dry_run", False))
                )
            elif cmd == "task-close":
                ok, msg = self._orch.task_close_role(
                    req.get("role", ""),
                    project=from_project,
                    force=bool(req.get("force", False)),
                    dry_run=bool(req.get("dry_run", False)),
                )
            elif cmd == "task-cancel":
                ok, msg = self._orch.cancel_task_delivery(
                    req.get("role", ""),
                    project=from_project,
                )
            elif cmd.startswith("backlog-"):
                # #684: project backlog verbs. All resolve project the same way
                # and reply with a payload; the orchestrator owns the store.
                ok_b, msg_b, payload_b = self._orch.backlog_command(
                    cmd[len("backlog-") :], req, project=from_project
                )
                self._reply(sock, ok=ok_b, msg=msg_b, **payload_b)
                return
            elif cmd == "harvest-done":
                harvest_role = req.get("role", "")
                harvest_note = req.get("note", "harvested by lead")
                ok, msg = self._orch.done(harvest_role, note=harvest_note, project=from_project)
            elif cmd == "pipeline-run":
                template_id = (req.get("template_id") or "").strip()
                if not template_id:
                    self._reply(sock, ok=False, msg="missing arg: 'template_id'")
                    return
                # Pre-check before the async schedule so we don't ack ok=true for
                # a missing/empty template that run_pipeline would reject silently.
                pre_ok, pre_msg = self._orch.pipeline_precheck(template_id, project=from_project)
                if not pre_ok:
                    self._reply(sock, ok=False, msg=pre_msg)
                    return
                # #592 item 5: name every skip (disabled role / not in the
                # project's team preset) and every Reviewer-row substitution
                # (qa/critic, #590) BEFORE the run starts, not just in the
                # event log after `_fire_pipeline_hop` hits them.
                from . import pipeline_config as _pipeline_config
                from . import team_preset as _team_preset

                tpl = next(
                    (
                        t
                        for t in _pipeline_config.load(project=from_project).get("templates", [])
                        if t["id"] == template_id
                    ),
                    None,
                )
                summary_lines = (
                    _team_preset.pipeline_hop_summary_lines(tpl["hops"], from_project)
                    if tpl is not None
                    else []
                )
                summary_text = ("\n" + "\n".join(summary_lines)) if summary_lines else ""
                pl_delay = self._next_spawn_delay_ms(None, from_project)
                self._fire_staggered(
                    pl_delay,
                    lambda tid=template_id: self._orch.run_pipeline(
                        template_id=tid,
                        project=from_project,
                    ),
                )
                self._reply(
                    sock,
                    ok=True,
                    msg=f"pipeline {template_id!r} starting (async, +{pl_delay}ms){summary_text}",
                )
                return
            elif cmd == "preview":
                # #365 phase 5. Not lead-only — see Orchestrator.preview_command's
                # docstring for the trust-model rationale.
                ok_p, msg_p, payload_p = self._orch.preview_command(
                    req.get("action", ""),
                    project=from_project,
                    url=req.get("url"),
                    path=req.get("path"),
                    device=req.get("device"),
                )
                self._reply(sock, ok=ok_p, msg=msg_p, **payload_p)
                return
            elif cmd == "team":
                # #512: `takkub team set|clear-override` — round-trips through
                # the socket (unlike `status`, read directly by the CLI) so a
                # LIVE Lead pane gets the `[system]` broadcast this project's
                # orchestrator instance owns.
                team_action = req.get("action", "")
                # A restricted Lead can start a detached helper that no longer
                # appears below its pane in the process tree. For any CLI
                # caller, never let this network route lift a protected
                # project's Lead policy; a human can use the Settings UI.
                from . import team_preset

                try:
                    current_policy = team_preset.current(from_project)
                    if not current_policy.get("lead_may_implement", False):
                        target = (
                            team_preset.resolve(str(req.get("preset", "")), project=from_project)
                            if team_action == "set"
                            else team_preset.resolve(
                                team_preset.current_preset_id(from_project), project=from_project
                            )
                            if team_action == "clear-override"
                            else current_policy
                        )
                        if target.get("lead_may_implement", False):
                            _log_event(
                                "lead_policy_denied",
                                role="lead",
                                project=from_project,
                                task="",
                                tool=f"team {team_action}",
                                target=str(
                                    req.get("preset") or team_preset.current_preset_id(from_project)
                                )[:80],
                                reason="restricted_policy_unlock",
                            )
                            self._reply(
                                sock,
                                ok=False,
                                msg="CLI cannot unlock a restricted Lead team policy; use Settings and restart Lead",
                            )
                            return
                except ValueError:
                    pass  # Unknown preset gets the normal validation error below.
                except Exception:
                    self._reply(sock, ok=False, msg="cannot verify team policy; refusing change")
                    return
                # #842: `from` and env are the caller's own claims — a Lead can
                # clear TAKKUB_ROLE/the token and look like a human terminal.
                # The token or the client's process ancestry decides instead;
                # unverifiable callers are treated as panes (fail closed).
                caller_is_agent = (
                    from_role_norm == "lead"
                    or self._caller_is_lead(req)
                    or self._peer_runs_under_a_pane(sock) is not False
                )
                if team_action == "set" and caller_is_agent:
                    # B-M1 (round2 review 2026-09-07): the same escalation
                    # M3 above already blocks for `assign --team` — a running
                    # Lead setting the project's STANDING preset to one with
                    # `lead_may_implement=True` (solo-lead/pair) lifts its
                    # own Edit/Write deny-list for every future task in this
                    # project, not just the current one, unsupervised. `team
                    # suggest`/`clear-override` aren't gated: suggest never
                    # writes, and clear-override only reverts to whatever
                    # standing preset a human already set via Settings.
                    from . import team_preset

                    try:
                        would_unlock = team_preset.resolve(
                            str(req.get("preset", "") or "").strip(), project=from_project
                        )["lead_may_implement"]
                    except ValueError:
                        would_unlock = False  # unknown id — reported below as normal
                    if would_unlock:
                        self._reply(
                            sock,
                            ok=False,
                            msg=(
                                "lead cannot set a team preset that unlocks its own edit "
                                "permission ('solo-lead'/'pair') — this would let Lead lift "
                                "its own edit-guard unsupervised. Use Settings or `takkub "
                                "team set` from a non-pane terminal instead."
                            ),
                        )
                        return
                if team_action == "set":
                    ok_t, msg_t = self._orch.set_team_preset(
                        req.get("preset", ""), project=from_project
                    )
                elif team_action == "clear-override":
                    ok_t, msg_t = self._orch.clear_team_preset_override(project=from_project)
                else:
                    ok_t, msg_t = False, f"unknown team action: {team_action!r}"
                self._reply(sock, ok=ok_t, msg=msg_t)
                return
            elif cmd == "design":
                design_action = req.get("action", "")
                if design_action == "publish":
                    ok_d, msg_d, payload_d = self._orch.design_publish(
                        from_project,
                        req.get("path", ""),
                        req.get("title", ""),
                        req.get("mode", ""),
                        from_role=req.get("from"),
                    )
                elif design_action == "approve":
                    ok_d, msg_d, payload_d = self._orch.design_approve(
                        from_project, req.get("artifact_id", "")
                    )
                elif design_action == "revise":
                    ok_d, msg_d, payload_d = self._orch.design_revise(
                        from_project, req.get("artifact_id", ""), feedback=req.get("feedback", "")
                    )
                else:
                    ok_d, msg_d, payload_d = False, f"unknown design action: {design_action!r}", {}
                # Nested under "artifact" (never splatted at the top level like
                # preview's payload above) — a design artifact record carries
                # its own `status` field, which would collide with cli.py
                # main()'s generic `"status" in resp` pane-status-dict printer
                # if merged flat.
                self._reply(sock, ok=ok_d, msg=msg_d, artifact=payload_d)
                return
            else:
                ok, msg = False, f"unknown cmd: {cmd}"
        except KeyError as e:
            ok, msg = False, f"missing arg: {e}"
        except Exception as e:  # pragma: no cover - defensive
            ok, msg = False, f"error: {e}"

        self._reply(sock, ok=ok, msg=msg)

    def _remote_mirror_status(self, from_project: str | None) -> dict:
        """Live facts behind `takkub doctor --live`'s remote-mirror check
        (2026-08-13): which provider actually backs this project's Lead
        pane, whether that provider has a registered remote-history scanner
        at all, and — for claude, the only provider with a fixed uuid-exact
        transcript path — whether that exact file exists on disk. Mirrors
        remote/notify.py's `pane_provider_name`/`_lead_session_uuid`/
        `_resolve_claude_jsonl_path` logic verbatim rather than importing
        it (forbidden by the `remote-bolt-on-isolation` contract)."""
        resolve_project = getattr(self._orch, "_resolve_project", None)
        project_ns = (
            resolve_project(from_project)
            if resolve_project is not None
            else (from_project or "default")
        )

        panes_by_project = getattr(self._orch, "_panes_by_project", None)
        pane_state = getattr(self._orch, "_pane_state", None)
        panes = panes_by_project.get(project_ns) if isinstance(panes_by_project, dict) else None
        lead_pane = panes.get("lead") if isinstance(panes, dict) else None

        provider = None
        model = getattr(lead_pane, "model", None)
        model_provider = getattr(model, "provider_name", None)
        if isinstance(model_provider, str) and model_provider.strip():
            provider = model_provider.strip().lower()
        else:
            from .provider_config import effective_provider_for

            provider = str(effective_provider_for("lead", project_ns) or "").strip().lower()

        from .provider_spec import PROVIDER_REGISTRY

        spec = PROVIDER_REGISTRY.get(provider)
        supports_remote_history = bool(spec is not None and spec.supports_remote_history)

        session_uuid = None
        ps = None
        if isinstance(pane_state, dict):
            from .orchestrator_text import _exit_key

            ps = pane_state.get(_exit_key(project_ns, "lead"))
            uuid_val = getattr(ps, "session_uuid", None) if ps is not None else None
            if isinstance(uuid_val, str) and uuid_val.strip():
                session_uuid = uuid_val.strip()

        # Only claude resolves a Lead session by an exact uuid->jsonl glob
        # (codex/gemini pick their own file by cwd + mtime, so "does the
        # uuid's file exist" isn't a meaningful question for them — None
        # means "not applicable", never a false negative).
        transcript_exists: bool | None = None
        # c9255cf8 (#964 follow-up): name the file the uuid really resolves
        # to, so "PWA shows the wrong conversation" is answerable from status.
        transcript_path: str | None = None
        transcript_originator: str | None = None
        if provider == "claude" and session_uuid:
            try:
                from .user_profile import config_dir_for

                base = config_dir_for(project_ns) / "projects"
                hit = next(iter(base.glob(f"*/{session_uuid}.jsonl")), None)
                transcript_exists = hit is not None
                transcript_path = str(hit) if hit is not None else None
            except OSError:
                transcript_exists = False
        elif provider == "codex" and session_uuid:
            # Bound from the pane's own developer-message marker (#964), so
            # this is an exact id lookup, not the newest-for-cwd guess.
            try:
                from .codex_helper import read_codex_session_meta, resolve_codex_jsonl_for_cwd
                from .config import lead_cwd

                hit = resolve_codex_jsonl_for_cwd(
                    getattr(ps, "session_uuid_cwd", "") or lead_cwd(project_ns) or "",
                    session_uuid,
                    project=project_ns,
                )
                transcript_exists = hit is not None
                if hit is not None:
                    transcript_path = str(hit)
                    transcript_originator = (
                        str(read_codex_session_meta(hit).get("originator") or "") or None
                    )
            except OSError:
                transcript_exists = False

        return {
            "ok": True,
            "msg": "remote mirror status",
            "project": project_ns,
            "provider": provider,
            "supports_remote_history": supports_remote_history,
            "lead_pane_open": lead_pane is not None,
            "session_uuid": session_uuid,
            "transcript_exists": transcript_exists,
            "transcript_path": transcript_path,
            "transcript_originator": transcript_originator,
        }

    def _reply(self, sock: QTcpSocket, *, ok: bool, msg: str, **extra) -> None:
        payload = {"ok": ok, "msg": msg, **extra}
        try:
            sock.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            sock.flush()
        except RuntimeError:
            # #557: sock can outlive its C++ QTcpSocket when the reply is
            # queued async (e.g. _run_off_thread's _mainThreadCall hop for
            # `done`'s git-facts collection) — the client disconnecting in
            # the meantime fires `disconnected -> sock.deleteLater()`
            # (_on_new_connection), and deleteLater can run on the Qt event
            # loop before our queued reply does. Touching the now-deleted
            # sip wrapper raises RuntimeError, not any Python exception a
            # caller could pre-check for (isValid()/state() on a deleted
            # wrapper raises the same way). The client is already gone, so
            # there is nothing left to reply to — log and drop instead of
            # crashing the reactor.
            _log_event("cli_reply_dropped_deleted_socket", msg=str(msg)[:200])

    def _instance_context(self) -> str:
        """Short 'which cockpit answered' tag appended to auth-rejection
        messages (#354). A stale/misrouted port file makes a valid token look
        "unauthorized" from the caller's perspective — this points a confused
        caller at the routing problem (wrong port/DATA_HOME) instead of a
        wrong-token dead end. Provider-neutral: no wording tied to any one
        pane provider."""
        from . import config

        return (
            f"(answered by cockpit port={self._server.serverPort()} DATA_HOME={config.DATA_HOME})"
        )
