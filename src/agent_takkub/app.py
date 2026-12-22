"""PyQt application entry point."""

from __future__ import annotations

import atexit
import faulthandler
import os
import signal
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

# config.py is a pure-leaf module (stdlib only, no agent_takkub imports), so
# importing it this early carries no circular-import risk despite app.py
# being the GUI entry point.
from ._restart_env import configure_multi_instance_port_file
from .config import DATA_HOME, RUNTIME_DIR

# Boot-time crash dump. pythonw.exe has no console, so a segfault or
# uncaught exception during MainWindow init looks like a silent
# disappearance. Route faulthandler + a small textual trace into
# runtime/boot.log so we can read it post-mortem. Uses config.RUNTIME_DIR
# (not a REPO_ROOT-relative path) so an installed build writes this under
# DATA_HOME instead of the read-only venv/site-packages tree it's running
# from (see docs/audit/2026-07-05-installed-build-audit-gemini.md, finding 1).
_BOOT_LOG = RUNTIME_DIR / "boot.log"
try:
    _BOOT_LOG.parent.mkdir(parents=True, exist_ok=True)
    # boot.log is append-only across every launch. Cap it so stale faulthandler
    # dumps from earlier builds don't accumulate forever — a 169 KB log of
    # historical "wedged 1s" lines from an old watchdog actively misled the
    # 2026-06-04 freeze post-mortem. Keep the tail when it grows past 256 KB.
    try:
        if _BOOT_LOG.exists() and _BOOT_LOG.stat().st_size > 256 * 1024:
            _tail = _BOOT_LOG.read_bytes()[-32 * 1024 :]
            _BOOT_LOG.write_bytes(b"--- (boot.log rotated, tail kept) ---\n" + _tail)
    except Exception:
        pass
    _BOOT_LOG_FH = _BOOT_LOG.open("a", encoding="utf-8", buffering=1)
    faulthandler.enable(_BOOT_LOG_FH)
    _BOOT_LOG_FH.write(f"\n--- boot {os.getpid()} ---\n")
    _BOOT_LOG_FH.write(f"[lifecycle] started at {datetime.now(UTC).isoformat()}\n")
except Exception:
    _BOOT_LOG_FH = None


def _boot_log(msg: str) -> None:
    if _BOOT_LOG_FH:
        try:
            _BOOT_LOG_FH.write(msg + "\n")
            _BOOT_LOG_FH.flush()
        except Exception:
            pass


def _run_desktop_event_loop(app) -> int:
    # Windows faulthandler can print a first-chance COM exception even if
    # native code handles it. Keep the normal Qt return in the same log so
    # the dump can be correlated with this PID's actual lifecycle.
    code = app.exec()
    stamp = datetime.now(UTC).isoformat()
    _boot_log(f"[lifecycle] Qt event loop returned {code} pid={os.getpid()} at {stamp}")
    return code


def _record_windows_predecessor_exit(pid: int) -> None:
    import psutil

    try:
        code = psutil.Process(pid).wait(timeout=15)
    except (psutil.Error, OSError):
        code = None
    result = f"0x{int(code) & 0xFFFFFFFF:08x}" if code is not None else "unavailable"
    _boot_log(f"[lifecycle] Windows predecessor pid={pid} exit={result}")


# #631: interpreter-exit control flow, never a cockpit bug. A Ctrl+C in the
# launching terminal surfaces as KeyboardInterrupt (sometimes inside a Qt
# slot/lambda — cf. boot_flow_window's `resultReady` handler — where it
# escapes through the exception hook), and SystemExit is an intentional exit.
# Both used to be filed as severity-high auto-issues.
_EXIT_EXCEPTIONS: tuple[type[BaseException], ...] = (KeyboardInterrupt, SystemExit)


def _log_unhandled(exc_type, exc_value, exc_tb, *, source: str) -> None:
    import traceback

    tb = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    _boot_log(f"\n--- UNHANDLED EXCEPTION ({source}) pid={os.getpid()} ---\n{tb}")
    try:
        if sys.__stderr__ is not None:
            sys.__stderr__.write(tb)
    except Exception:
        pass
    try:
        # #631: KeyboardInterrupt/SystemExit are process-control events, not
        # crashes — log (above) but never file an auto-issue. Filtered in this
        # one helper that sys.excepthook, threading.excepthook AND
        # unraisablehook all funnel through, so no path can bypass it.
        if exc_type is None or not issubclass(exc_type, _EXIT_EXCEPTIONS):
            from .auto_issue_capture import capture_cockpit_crash

            capture_cockpit_crash(exc_type, exc_value, exc_tb, source=source)
    except Exception:
        pass


def _install_exception_guard() -> None:
    """Stop PyQt6 from hard-aborting the process on a slot exception.

    When a Python exception escapes a slot / virtual / eventFilter that Qt
    invoked from C++, PyQt6's *default* behaviour is to call qFatal(), which
    fast-fails the whole process: Qt6Core __fastfail, SEH code 0xc0000409,
    exception subcode 0x7 (FAST_FAIL_FATAL_APP_EXIT). pythonw.exe has no
    console, so the Python traceback is lost and the cockpit just "vanishes" —
    this is the hard-crash seen on pane close (and the reason disabling the
    office-room / deferring the teardown didn't help: the crash is whatever
    slot raised, not those code paths).

    Installing a NON-default sys.excepthook flips PyQt6 to route the exception
    here and *continue* the event loop instead of aborting, and records the
    real traceback in boot.log so the offending slot can be found and fixed.
    Belt-and-suspenders: cover worker threads and unraisable (GC/__del__) paths
    too.
    """

    def _hook(exc_type, exc_value, exc_tb):
        _log_unhandled(exc_type, exc_value, exc_tb, source="sys.excepthook")

    sys.excepthook = _hook

    def _thread_hook(args):
        name = args.thread.name if args.thread is not None else "?"
        _log_unhandled(args.exc_type, args.exc_value, args.exc_traceback, source=f"thread:{name}")

    threading.excepthook = _thread_hook

    if hasattr(sys, "unraisablehook"):

        def _unraisable(unr):
            _log_unhandled(
                type(unr.exc_value),
                unr.exc_value,
                unr.exc_traceback,
                source="unraisable",
            )

        sys.unraisablehook = _unraisable


# Install immediately so exceptions during MainWindow construction (slots fired
# from C++ before the event loop even starts) are caught rather than aborting.
_install_exception_guard()


# Chromium throttles background timers, RAF and rendering for views that
# aren't the foreground tab. Because we host many xterm.js panes in one
# window, only one is "focused" at a time and the rest get paint-suppressed
# — output reaches xterm.js but the DOM doesn't repaint until the user
# pokes the view. Flip the throttles off before QtWebEngine boots.
# Software vs hardware compositing.
#
# History: GPU was force-disabled (--disable-gpu) because the *shared* Chromium
# GPU process could get overwhelmed with many xterm.js views (2+ project tabs)
# and crash — every view goes blank/white and the window stops responding (the
# classic QtWebEngine-on-Windows "white screen"; see
# docs/cockpit-freeze-rca-2026-05-29.md). The trade was "a little CPU" for GPU
# stability.
#
# In practice that "little CPU" is not little: software rasterising every pane
# pegs the CPU and makes the whole UI feel janky/stuttery even on a fast machine
# with a discrete GPU and plenty of RAM — exactly the case where hardware
# compositing is dramatically smoother. So the default is now **hardware GPU
# ON**. If the GPU process ever destabilises on a given machine (white screen),
# set TAKKUB_FORCE_SOFTWARE_GPU=1 to fall back to the old software path WITHOUT
# editing code.
# #977: the env var still forces either way (=1 software, =0 hardware); without
# it, a previous run that died natively inside a GPU module (Windows Event 1000,
# e.g. d3d11.dll after a driver update) switches the next boots to software for
# a week. See gpu_fallback.py.
try:
    from .gpu_fallback import decide as _gpu_decide

    _GPU_DECISION = _gpu_decide(RUNTIME_DIR, _BOOT_LOG)
    _force_software_gpu = _GPU_DECISION.software
except Exception:
    _GPU_DECISION = None
    _force_software_gpu = os.environ.get("TAKKUB_FORCE_SOFTWARE_GPU", "").strip().lower() not in (
        "",
        "0",
        "false",
        "no",
    )
_boot_log(f"[gpu] software={_force_software_gpu} ({getattr(_GPU_DECISION, 'reason', 'env')})")

_chromium_flags = [
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
    # CalculateNativeWinOcclusion: classic QtWebEngine white-screen workaround.
    # HardwareMediaKeyHandling / GlobalMediaControls: on Windows these install a
    #   low-level keyboard hook (WH_KEYBOARD_LL via Chromium's MediaKeysListener)
    #   that sits in the system hook chain and can swallow the Windows/Super key
    #   while the cockpit window is focused — the Start menu then appears dead
    #   even though the key works fine before the app launches. The cockpit never
    #   plays media, so disabling these removes the hook with zero functional
    #   loss. (Multiple features go in ONE --disable-features= flag, comma-joined;
    #   a second flag would override the first.)
    "--disable-features=CalculateNativeWinOcclusion,HardwareMediaKeyHandling,GlobalMediaControls",
    # Cap renderer process count so dozens of panes (multi-project tabs) don't
    # each spawn a fresh Chromium renderer at ~150 MB baseline. With this flag
    # Chromium reuses renderer processes across views past the limit, trading
    # isolation for memory.
    "--renderer-process-limit=4",
]

if _force_software_gpu:
    # Legacy safe path: no GPU process at all (cannot take the UI down), at the
    # cost of CPU-bound software rasterisation.
    _chromium_flags += ["--disable-gpu", "--disable-gpu-compositing"]
else:
    # Hardware compositing + GPU rasterisation → smooth xterm.js scroll/paint
    # and the CPU freed from rasterising every pane. --ignore-gpu-blocklist
    # forces acceleration on even if Chromium's driver blocklist is overly
    # cautious (common on otherwise-capable Windows GPUs).
    _chromium_flags += [
        "--enable-gpu-rasterization",
        "--ignore-gpu-blocklist",
    ]

os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", " ".join(_chromium_flags))


def _should_allow_multi() -> bool:
    """True when TAKKUB_ALLOW_MULTI=1 is set — dev/test multi-instance mode."""
    return os.environ.get("TAKKUB_ALLOW_MULTI", "").strip() == "1"


def _wait_predecessor_exit(
    lock,
    timeout_s: float = 20.0,
    poll_s: float = 0.25,
    _sleep=None,
    _clock=None,
) -> bool:
    """Poll the single-instance lock until the exiting predecessor releases it.

    Used only on the `takkub restart` successor path (TAKKUB_RESTART_SUCCESSOR):
    the old cockpit is shutting down GRACEFULLY, so killing it or showing the
    "already running" dialog would be wrong — WebEngine teardown just takes a
    few seconds. Returns True once the lock is acquired, False on timeout
    (caller falls through to the normal auto-kill/dialog path).
    `_sleep`/`_clock` are injectable for tests.
    """
    sleep = _sleep or time.sleep
    clock = _clock or time.monotonic
    deadline = clock() + timeout_s
    while clock() < deadline:
        sleep(poll_s)
        if lock.tryLock(100):
            return True
    return False


# When running in multi-instance mode, steer cli_server to a per-PID port file
# so the second instance doesn't overwrite the main instance's runtime/port,
# and panes (which inherit this env) auto-connect to the right cockpit.
# Must be set BEFORE config is imported (config reads PORT_FILE at call time).
if _should_allow_multi():
    configure_multi_instance_port_file(
        os.environ,
        pid=os.getpid(),
        temp_dir=tempfile.gettempdir(),
    )


from PyQt6.QtCore import QLockFile  # noqa: E402
from PyQt6.QtGui import QFont  # noqa: E402 — PyQt must import after env setup above
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

# #506: bind the persisted theme variant BEFORE importing main_window — its
# import tree (project_nav/task_dock/agent_pane/…) snapshots some token values
# in module-level constants, so the variant must already be correct here, not
# just before the first window is constructed. (Qt isn't needed: "system"
# resolves via the OS registry/`defaults`; the Qt colorScheme probe is only a
# fallback and degrades safely with no QGuiApplication yet.)
from . import cockpit_theme, theme_settings  # noqa: E402

cockpit_theme.set_terminal_follow(theme_settings.load_terminal() == "follow")
cockpit_theme.apply_variant(theme_settings.resolve_variant(theme_settings.load()))

from .main_window import MainWindow  # noqa: E402
from .pty_session import wait_for_teardowns  # noqa: E402
from .update_worker import try_silent_self_update  # noqa: E402


def _instance_lock_key(data_home: Path | str | None = None) -> str:
    """Short stable key derived from DATA_HOME.

    Used to scope the single-instance lock (and the boot-audit breadcrumb) to
    *this* cockpit's data home rather than a single machine-wide lock file.
    Without this, opening a dev checkout and an installed prod build at the
    same time auto-kills whichever one loses the lock race — they have
    different DATA_HOME (and thus different runtime/state) but shared one
    lock (see docs/audit/2026-07-05-isolation-plan-crosscheck-codex.md,
    finding C1). `TAKKUB_RESTART_SUCCESSOR` still works unchanged: the
    successor process inherits the same env, so it resolves the identical
    DATA_HOME and therefore the identical key/lock path as its predecessor.
    """
    import hashlib

    home = Path(data_home if data_home is not None else DATA_HOME).resolve()
    return hashlib.sha1(str(home).encode("utf-8")).hexdigest()[:12]


# Temp-dir lock file prevents two cockpit processes SHARING A DATA_HOME from
# co-existing. OS-level advisory lock: automatically released when the
# process exits (even on force-kill), so a crashed cockpit never permanently
# blocks restart. Keyed by DATA_HOME so a dev checkout and an installed prod
# build (different DATA_HOME) can run concurrently without either auto-killing
# the other.
_LOCK_PATH = str(Path(tempfile.gettempdir()) / f"agent-takkub-cockpit-{_instance_lock_key()}.lock")
_instance_lock: QLockFile | None = None  # module-level ref keeps GC from releasing the lock

# Dead-man watchdog constants.
# 30-second threshold: normal Qt operations (modal dialogs, large snapshot
# writes) resolve in well under 10 s. Legitimate slow paths at startup don't
# exceed ~5 s. 30 s is conservative enough to never fire on transient slowness
# yet fast enough to catch the 21-minute zombie observed in issue #34.
_WATCHDOG_TIMEOUT_S = 30.0
# Poll at 250 ms so sub-second stalls are sampled (matches the 250 ms heartbeat).
_WATCHDOG_POLL_S = float(os.environ.get("TAKKUB_WATCHDOG_POLL_S", "0.25"))
# Soft-stall threshold: the main thread is hung for a couple seconds (UI freezes)
# but recovers before the 30 s hard kill. These transient freezes — e.g. a pane
# spawn that briefly blocks the Qt thread — never reach _WATCHDOG_TIMEOUT_S, so
# without a separate capture they leave no stack. On a soft stall we dump the
# main-thread stack to boot.log WITHOUT killing the process (once per episode).
# Lowered 3.0 → 1.5 so the shorter spawn freezes that started this investigation
# also leave a stack.
_WATCHDOG_SOFT_STALL_S = float(os.environ.get("TAKKUB_WATCHDOG_SOFT_STALL_S", "1.5"))
# Stall-log threshold: the watchdog records a structured `main_thread_stall`
# event to events.log for ANY freeze whose peak exceeds this — cheaper than a
# stack dump, and queryable. Set just above the normal age ceiling (~0.25–0.35 s
# with a 250 ms heartbeat) so routine operation never false-fires. Each event
# carries the peak duration and whether a pane spawn was in flight during the
# episode — the signal that confirms (or refutes) the spawn-induced-freeze
# hypothesis without guessing.
_WATCHDOG_STALL_LOG_S = float(os.environ.get("TAKKUB_STALL_LOG_S", "0.75"))

# HARD-stall dead-man's switch (#313, distinct class from the SOFT/wedge
# dumps above). Both of those are driven by this module's own
# `threading.Thread` daemon calling `faulthandler.dump_traceback()`
# directly — plain Python code that itself needs the GIL to run. Issue #313
# proved that class of watchdog is not sufficient: a native pty spawn call
# that hangs *without releasing the GIL* (reproduced directly against this
# repo's pywinpty dependency — see
# docs/audit/2026-08-20-issue-313-spawn-deadlock.md) freezes every Python
# thread in the process, this daemon included, which is exactly why
# boot.log went silent for the whole ~3 h incident instead of showing a
# wedge dump.
#
# faulthandler.dump_traceback_later() sidesteps that: it arms a dedicated
# C-level thread (PyThread_start_new_thread, not threading.Thread) whose
# deadline fires and dumps every thread's stack WITHOUT reacquiring the
# GIL first — empirically confirmed (same audit doc) to still fire and
# write a usable dump while the interpreter was wedged exactly like the
# real incident. _arm_hard_stall_deadman() below re-arms it on a coarse
# cadence while the main thread proves it's alive; if the process that
# re-arms it ever stops running, the last-armed deadline is simply left in
# place and fires on its own.
_HARD_STALL_TIMEOUT_S = float(os.environ.get("TAKKUB_HARD_STALL_TIMEOUT_S", "300"))
_HARD_STALL_REARM_INTERVAL_S = 60.0


def _watchdog_should_exit(heartbeat_ts: float, now: float, timeout_s: float) -> bool:
    """Pure helper: True when the main-thread heartbeat has been stale too long.

    Extracted for unit-testability — the daemon thread calls this in a loop.
    """
    return (now - heartbeat_ts) > timeout_s


# #871: a stall is tagged `whole_process` when the watchdog's own oversleep
# covers at least this share of it (see `_StallTracker.update`).
_WHOLE_PROCESS_GAP_RATIO = 0.8
# #884-#887: ...or when the watchdog overslept by this much in absolute terms.
# Measured on prod 2026-10-14→18: 47 stalls ≥ 10 s carried watchdog gaps of
# 3–23 s yet only 8 met the 0.8 ratio, so 39 were filed as "main thread stuck
# on I/O" with stacks all over the place (stat, which, deepcopy, pyte…). A
# watchdog thread that cannot run for seconds means the whole process was
# starved (machine saturated by a browser e2e batch), whatever the ratio.
_WHOLE_PROCESS_GAP_ABS_S = 2.0


class _StallTracker:
    """Episode tracker for sub-hard-kill main-thread stalls (pure, testable).

    Fed one (age, spawn_in_progress) sample per watchdog poll. While `age`
    stays above the log threshold the episode is "active": it tracks the peak
    age and latches whether a pane spawn was ever in flight during it (latching
    survives a spawn that finishes mid-episode, which a single instantaneous
    read would miss). When `age` falls back below the threshold the episode
    ends and `update()` returns a record dict to log exactly once; otherwise
    returns None.

    `should_snapshot_stack`/`record_stack` (#452) let the impure caller decide
    WHEN to pay for a `sys._current_frames()` sample (this class stays frame-
    agnostic and testable without touching real threads): once on entering an
    episode, then again only if `age` has at least doubled since the last
    snapshot — chasing the peak without sampling on every ~250ms poll tick.
    `record_stack`'s optional `busy_threads` (#452 follow-up) rides the same
    snapshot timing to attach the other threads found genuinely running
    Python at the same moment — see `_format_stall_threads`.
    """

    def __init__(self, log_threshold_s: float) -> None:
        self._th = log_threshold_s
        self._active = False
        self._peak = 0.0
        self._saw_spawn = False
        self._max_gap = 0.0
        self._stack: list[str] = []
        self._stack_age = 0.0
        self._busy_threads: list[str] = []

    def update(self, age: float, spawn_in_progress: bool, loop_gap: float = 0.0) -> dict | None:
        """*loop_gap* (#871): how far the watchdog's own poll overslept on
        this tick. A main-thread stall leaves the watchdog running on time;
        when the watchdog ALSO missed most of the episode, the whole process
        was paused (system sleep / OS throttling of a background app, or a
        native call holding the GIL) — not the Qt thread stuck on I/O."""
        if age > self._th:
            self._active = True
            self._peak = max(self._peak, age)
            self._max_gap = max(self._max_gap, loop_gap)
            self._saw_spawn = self._saw_spawn or bool(spawn_in_progress)
            return None
        if self._active:
            rec: dict = {
                "duration_ms": round(self._peak * 1000),
                "spawn_in_progress": self._saw_spawn,
            }
            if self._max_gap > 0:
                rec["watchdog_gap_ms"] = round(self._max_gap * 1000)
                if (
                    self._max_gap >= _WHOLE_PROCESS_GAP_RATIO * self._peak
                    or self._max_gap >= _WHOLE_PROCESS_GAP_ABS_S
                ):
                    rec["whole_process"] = True
            self._max_gap = 0.0
            if self._stack:
                rec["stack"] = self._stack
            if self._busy_threads:
                rec["busy_threads"] = self._busy_threads
            self._active = False
            self._peak = 0.0
            self._saw_spawn = False
            self._stack = []
            self._stack_age = 0.0
            self._busy_threads = []
            return rec
        return None

    def should_snapshot_stack(self, age: float) -> bool:
        """True when a stack sample is worth taking right now: the first
        moment `age` crosses the log threshold, or a later sample whose age
        has at least doubled the last one captured. Never true once the
        episode is no longer active (age back at/under threshold)."""
        if age <= self._th:
            return False
        if not self._stack:
            return True
        return age >= self._stack_age * 2

    def record_stack(
        self, frames: list[str], age: float, busy_threads: list[str] | None = None
    ) -> None:
        self._stack = frames
        self._stack_age = age
        if busy_threads:
            self._busy_threads = busy_threads


def _arm_hard_stall_deadman() -> None:
    """(Re-)arm the GIL-independent HARD-stall dead-man's switch (#313).

    Cancels any previously-armed deadline and starts a fresh one
    `_HARD_STALL_TIMEOUT_S` out. Cheap enough to call on a coarse interval
    (see `_HARD_STALL_REARM_INTERVAL_S`) but not so cheap it should be
    called every heartbeat tick — each call starts a new native thread.
    """
    if _BOOT_LOG_FH is None:
        return
    try:
        faulthandler.cancel_dump_traceback_later()
        faulthandler.dump_traceback_later(
            _HARD_STALL_TIMEOUT_S, repeat=False, file=_BOOT_LOG_FH, exit=False
        )
    except Exception:
        pass


_arm_hard_stall_deadman()


# Top-N frames captured per stall episode (#452) — enough to see WHERE the
# main thread was without the record ballooning; every retained SOFT-stall
# dump so far shows the main thread parked at `main()`'s `app.exec()` call
# with nothing deeper (Qt's C event loop, invisible to Python frame
# introspection), so 5 is already generous, not a tuning knob to raise.
_STALL_STACK_MAX_FRAMES = 5


def _memory_pressure() -> dict:
    """#1123: RAM and commit use at the moment a stall is recorded. An 11 s
    stall whose stack was only the Qt event loop could not be told apart from
    a machine out of memory (commit was at 93 % that day)."""
    try:
        import psutil

        return {
            "mem_pct": round(psutil.virtual_memory().percent),
            "swap_pct": round(psutil.swap_memory().percent),
        }
    except Exception:
        return {}


def _format_main_thread_frames(max_frames: int = _STALL_STACK_MAX_FRAMES) -> list[str]:
    """Best-effort top frames of the MAIN thread's Python stack as
    "relative/path.py:function:line" strings, closest frame first.

    Called from the watchdog daemon thread via `sys._current_frames()` — a
    read of the main thread's existing frame chain, not a call that runs
    bytecode ON the main thread, so it's safe (and cheap: a handful of
    attribute reads, no traceback formatting) even while that thread is
    genuinely wedged. Paths are trimmed relative to this package's parent
    directory (falling back to a bare filename for anything outside it, e.g.
    stdlib) so a captured frame never leaks the user's home directory into
    events.log. Returns [] on any failure — e.g. the interpreter is wedged
    badly enough that even `sys._current_frames()` can't be trusted — never
    raises into the watchdog loop.
    """
    try:
        root = Path(__file__).resolve().parent.parent
        frame = sys._current_frames().get(threading.main_thread().ident)
        frames: list[str] = []
        own_seen = False
        own_extra = 0
        while frame is not None:
            path = Path(frame.f_code.co_filename)
            try:
                rel = path.resolve().relative_to(root).as_posix()
            except ValueError:
                rel = path.name
            own = rel.startswith("agent_takkub/")
            if len(frames) < max_frames:
                frames.append(f"{rel}:{frame.f_code.co_name}:{frame.f_lineno}")
                own_seen = own_seen or own
            elif own_seen:
                break
            elif own:
                # #871: a stall inside stdlib (`subprocess.run` → `communicate`
                # → `join`) filled all five frames with stdlib and never named
                # the cockpit call site — append the first frames of ours.
                # #1044: three, not one — the first is usually a shared
                # wrapper (`worktree_manager._default_runner`, 25 stalls with
                # no caller named).
                frames.append(f"… {rel}:{frame.f_code.co_name}:{frame.f_lineno}")
                own_extra += 1
                if own_extra >= 3:
                    break
            frame = frame.f_back
        return frames
    except Exception:
        return []


# Frame markers (filename, function-name-or-None) that identify a thread
# parked in a known blocking wait rather than actually running Python — the
# `_wait_for_tstate_lock`/`Condition.wait` machinery `threading.py` shares
# under Event.wait(), Queue.get(), and (so) concurrent.futures' pool workers;
# selectors/select's poll loop under blocking socket I/O. A None function
# name matches any function in that file (the whole module is wait-shaped).
_STALL_KNOWN_WAIT_FRAMES: tuple[tuple[str, str | None], ...] = (
    ("threading.py", "wait"),
    ("threading.py", "_wait_for_tstate_lock"),
    ("selectors.py", None),
    ("select.py", None),
    ("queue.py", "get"),
    ("socket.py", "recv"),
    ("socket.py", "recvfrom"),
    ("socket.py", "recv_into"),
    ("socket.py", "accept"),
    # #658: pywinpty's `PtyProcess.read` (loopback `socket.recv`, a builtin
    # with no Python frame) and its `_read_in_thread` (native read + 1 ms
    # sleep), plus POSIX ptyprocess's blocking read — every frame in that
    # module is wait-shaped. Without this they were reported as the "busy"
    # threads of a GIL convoy they were not part of, sending the diagnosis
    # after the wrong suspect.
    ("ptyprocess.py", None),
    # #871: an idle ThreadPoolExecutor worker blocks in `SimpleQueue.get` — C
    # code with no Python frame — so its top frame is `thread.py:_worker`
    # itself (a running job would show the job's own frames on top). Both
    # loops below block the same way (`SimpleQueue.get` / a pipe read). All
    # three were reported as the "busy" culprits of 2.2.17's 16 s stall while
    # every one of them was idle.
    ("thread.py", "_worker"),
    ("orchestrator_text.py", "_event_writer_loop"),
    ("tunnel.py", "_drain"),
    # `subprocess.run`'s pipe readers — a blocking read, same shape.
    ("subprocess.py", "_readerthread"),
)
# Threads other than the watchdog itself that are named, not this-thread
# excluded — kept as a name fallback in case this is ever called from a
# thread other than the watchdog daemon (e.g. a future caller / a test).
_STALL_SELF_THREAD_NAMES = frozenset({"cockpit-deadman"})

_STALL_THREAD_MAX = 6
_STALL_THREAD_MAX_DEPTH = 2


def _is_known_wait_frame(frame) -> bool:
    filename = Path(frame.f_code.co_filename).name
    func = frame.f_code.co_name
    if func == "sleep":  # time.sleep has no Python frame of its own; belt & suspenders
        return True
    for fname, wanted_func in _STALL_KNOWN_WAIT_FRAMES:
        if filename == fname and (wanted_func is None or func == wanted_func):
            return True
    return False


def _format_stall_threads(
    max_threads: int = _STALL_THREAD_MAX, max_depth: int = _STALL_THREAD_MAX_DEPTH
) -> list[str]:
    """Best-effort top frame(s) of every NON-main thread that is genuinely
    running Python right now, as "<thread name>: rel/path.py:func:line".

    `_format_main_thread_frames` only ever shows the main thread parked at
    `app.exec()` during a stall (#452) — that's Qt's C event loop blocked on
    a worker thread holding the GIL, not the culprit itself. This closes
    that gap: a snapshot of every OTHER thread's top frame(s), skipping the
    main thread, the watchdog thread calling this, and any thread whose top
    frame is a known blocking wait (`threading.py` Condition/Event wait —
    which is what Queue.get() and a concurrent.futures pool worker idle on
    too — or a selectors/socket poll loop) so what's left is only threads
    plausibly holding the GIL. Capped at `max_threads` threads and
    `max_depth` frames each. Thread names come from `threading.enumerate()`
    on a best-effort basis (an ident with no matching Thread object falls
    back to its bare ident). Returns [] on any failure — same fail-safe
    contract as `_format_main_thread_frames`.
    """
    try:
        root = Path(__file__).resolve().parent.parent
        current_frames = sys._current_frames()
        main_ident = threading.main_thread().ident
        self_ident = threading.current_thread().ident
        names_by_ident = {t.ident: t.name for t in threading.enumerate()}
        results: list[str] = []
        for ident, frame in current_frames.items():
            if frame is None or ident in (main_ident, self_ident):
                continue
            name = names_by_ident.get(ident, f"thread-{ident}")
            if name in _STALL_SELF_THREAD_NAMES:
                continue
            if _is_known_wait_frame(frame):
                continue
            chain: list[str] = []
            f = frame
            while f is not None and len(chain) < max_depth:
                path = Path(f.f_code.co_filename)
                try:
                    rel = path.resolve().relative_to(root).as_posix()
                except ValueError:
                    rel = path.name
                chain.append(f"{rel}:{f.f_code.co_name}:{f.f_lineno}")
                f = f.f_back
            results.append(f"{name}: " + " < ".join(chain))
            if len(results) >= max_threads:
                break
        return results
    except Exception:
        return []


def _dump_main_stack(header: str) -> None:
    """Write *header* + a faulthandler all-threads dump to boot.log.

    Called from the watchdog daemon thread; the dump includes the (possibly
    wedged) main thread's frames, which is the whole point. Best-effort.
    """
    try:
        if _BOOT_LOG_FH:
            _BOOT_LOG_FH.write(header + "\n")
            _BOOT_LOG_FH.flush()
            faulthandler.dump_traceback(file=_BOOT_LOG_FH, all_threads=True)
            _BOOT_LOG_FH.flush()
    except Exception:
        pass


def _start_deadman_watchdog(window: MainWindow, _stop: threading.Event | None = None) -> None:
    """Start a background daemon that LOGS (never kills) Qt main-thread wedges.

    MainWindow._heartbeat_timer ticks _heartbeat_ts every ~1 s from the Qt event
    loop. If the heartbeat stops advancing for _WATCHDOG_TIMEOUT_S seconds the
    main thread is blocked — a busy-loop, a blocking subprocess.run call on the
    Qt thread, or a deadlock.

    HARD-KILL DISABLED (user request 2026-06-10): the old behaviour called
    os._exit(1) on a wedge, which nuked the whole cockpit on resume-from-sleep
    (the heartbeat is frozen during system suspend, so on wake the age is huge
    and the watchdog fired instantly) and on any transient native wedge. Per
    user: never auto-kill — if the UI wedges they close it manually. The daemon
    is kept purely for diagnostics: it dumps the wedged main-thread stack to
    boot.log so freezes stay debuggable, but it no longer terminates children,
    snapshots, or exits.

    _stop is an optional threading.Event used only in tests to halt the daemon
    cleanly.
    """

    # Registered once, synchronously, on the main thread — lead_inbox's
    # submit-verify loop reads this live (via orchestrator._main_thread_heartbeat_age)
    # to defer a swallow verdict while the Qt event loop was recently backlogged
    # (#133). Reading window._heartbeat_ts directly from the caller's own
    # closure is safe: it's a plain float, written only by the main thread's
    # own heartbeat timer, same atomicity reasoning as PtySession._last_output_ts.
    from .orchestrator import set_main_thread_heartbeat_probe

    set_main_thread_heartbeat_probe(lambda: time.monotonic() - window._heartbeat_ts)

    def _run() -> None:
        soft_dumped = False
        hard_dumped = False
        wedge_logged = False
        stall_tracker = _StallTracker(_WATCHDOG_STALL_LOG_S)
        last_hard_stall_rearm = time.monotonic()
        last_tick = time.monotonic()
        while not (_stop is not None and _stop.is_set()):
            time.sleep(_WATCHDOG_POLL_S)
            if _stop is not None and _stop.is_set():
                return
            now = time.monotonic()
            loop_gap = max(0.0, now - last_tick - _WATCHDOG_POLL_S)  # #871
            last_tick = now
            age = now - window._heartbeat_ts
            # Kick the HARD-stall dead-man's switch (#313) on a coarse
            # cadence while the heartbeat is healthy, pushing its deadline
            # back out. Deliberately gated on THIS loop's own liveness: if
            # this thread itself ever stops running (the same GIL-hostage
            # scenario the switch exists to catch), the re-arm simply stops
            # happening and the last-armed deadline fires on its own.
            if (
                age < _WATCHDOG_SOFT_STALL_S
                and now - last_hard_stall_rearm >= _HARD_STALL_REARM_INTERVAL_S
            ):
                _arm_hard_stall_deadman()
                last_hard_stall_rearm = now
            # Soft stall: UI hung a few seconds but not yet at the hard kill.
            # Capture the main-thread stack once per episode (re-arm on recovery)
            # so transient spawn freezes — which recover before 30 s — still
            # leave a diagnosable stack. Does NOT kill the process.
            if not _watchdog_should_exit(window._heartbeat_ts, now, _WATCHDOG_TIMEOUT_S):
                if age > _WATCHDOG_SOFT_STALL_S and not soft_dumped:
                    _dump_main_stack(f"[watchdog] SOFT stall {age:.1f}s — main-thread stack:")
                    soft_dumped = True
                elif age <= _WATCHDOG_SOFT_STALL_S:
                    soft_dumped = False
                # Structured stall record (cheaper than a stack dump, queryable
                # from events.log). Latch whether a pane spawn was in flight so
                # we can confirm/refute the spawn-induced-freeze hypothesis. The
                # orchestrator's `_spawn_in_progress` bool is read cross-thread
                # (atomic under the GIL); never mutate orchestrator state here.
                spawn_active = bool(
                    getattr(getattr(window, "orch", None), "_spawn_in_progress", False)
                )
                if stall_tracker.should_snapshot_stack(age):
                    frames = _format_main_thread_frames()
                    if frames:
                        busy_threads = _format_stall_threads()
                        stall_tracker.record_stack(frames, age, busy_threads)
                rec = stall_tracker.update(age, spawn_active, loop_gap)
                if rec is not None:
                    rec.update(_memory_pressure())
                    try:
                        recorder = getattr(
                            getattr(window, "orch", None), "record_main_thread_stall", None
                        )
                        if callable(recorder):
                            recorder(rec)
                        else:
                            from .orchestrator import _log_event

                            _log_event("main_thread_stall", **rec)
                    except Exception:
                        pass
            # Wedge detected. DIAGNOSTIC ONLY — never kill the process (see the
            # docstring: hard-kill disabled per user request). Dump the wedged
            # main-thread stack to boot.log once per episode (re-arm when the
            # heartbeat recovers) so the freeze stays debuggable, then leave the
            # process completely alone. If it stays wedged the user closes it.
            if _watchdog_should_exit(window._heartbeat_ts, now, _WATCHDOG_TIMEOUT_S):
                age = now - window._heartbeat_ts
                if not hard_dumped:
                    _boot_log(
                        f"[watchdog] main thread wedged for {age:.0f}s"
                        " — hard-kill disabled, leaving process alive"
                    )
                    _dump_main_stack(f"[watchdog] main-thread stack at wedge (age {age:.0f}s):")
                    hard_dumped = True
                # #977: `main_thread_stall` is only written when the heartbeat
                # RECOVERS — a wedge that ends in a crash (3 min inside
                # app.exec, then d3d11 access violation) left nothing in
                # events.log. Record it while still wedged, once per episode,
                # and only when this thread itself ran without a gap (a gap
                # means the machine slept and the "wedge" is the wake-up).
                if not wedge_logged and loop_gap < 5.0:
                    wedge_logged = True
                    try:
                        from .orchestrator import _log_event

                        _log_event(
                            "main_thread_wedged",
                            age_s=int(age),
                            stack=_format_main_thread_frames(),
                        )
                    except Exception:
                        pass
            else:
                hard_dumped = False
                wedge_logged = False

    t = threading.Thread(target=_run, daemon=True, name="cockpit-deadman")
    t.start()


def _install_signal_handlers(window: MainWindow) -> None:
    """Ensure spawned claude/pty children die with us, and that every pane's
    PTY reader/writer QThread is stopped BEFORE Qt tears the app down — even on
    the quit paths that bypass ``closeEvent``.

    ``closeEvent`` only fires when a window is actually closed (the red X / Alt+F4).
    macOS ⌘Q, the app-menu Quit, ``QApplication.quit()`` and a SIGTERM all end the
    event loop WITHOUT a ``closeEvent`` — leaving each pane's still-running QThread
    to be destroyed by Qt, which is a fatal error ("QThread: Destroyed while thread
    is still running" → SIGABRT). Connecting the same teardown to ``aboutToQuit``
    (emitted for every quit path before QObject destruction) closes that gap, and
    atexit + signal handlers cover hard kills / crashes."""

    def _kill_all() -> None:
        # H-E: stop the remote-control bolt-on (HTTP server + tunnel
        # subprocess) on every teardown path this function already covers —
        # atexit, aboutToQuit, and SIGINT/SIGTERM/SIGBREAK — not just
        # aboutToQuit (RemoteControl's own hookup). A crash/kill that skips
        # aboutToQuit would otherwise leave the tunnel subprocess running,
        # pointed at a now-dead loopback port a future process could reuse.
        try:
            remote = getattr(window, "_remote", None)
            if remote is not None:
                remote.stop()
        except Exception:
            pass
        # Walk EVERY project namespace, not just the active tab, so background
        # tabs' panes are torn down too (mirrors MainWindow.closeEvent).
        try:
            projects = list(window.orch._panes_by_project.values())
        except Exception:
            projects = []
        for project_panes in projects:
            for pane in list(project_panes.values()):
                if pane.session is not None:
                    try:
                        pane.mark_expected_exit()
                        pane.session.terminate()
                    except Exception:
                        pass
        # Planted AGENTS.md/GEMINI.md must not outlive the cockpit — an IDE
        # CLI opening that project afterwards would read them as a pane.
        try:
            window.orch.release_all_planted_context()
        except Exception:
            pass
        try:
            window.orch.close_native_chrome()
        except Exception:
            pass
        try:
            window.cli.close()
        except Exception:
            pass
        # One bounded wait for all the kills started above, so a half-run
        # daemon thread can't orphan a process tree.
        try:
            wait_for_teardowns()
        except Exception:
            pass

    atexit.register(_kill_all)

    # Primary graceful path for ⌘Q / menu-Quit / quit(): runs while the QThreads
    # are still joinable, before Qt destroys them. terminate() is idempotent, so
    # this is safe even when closeEvent already ran.
    app = QApplication.instance()
    if app is not None:
        app.aboutToQuit.connect(_kill_all)

    # SIGINT (Ctrl+C in launching terminal) + SIGTERM. Windows raises
    # SIGBREAK on Ctrl+Break — handle it the same way.
    def _on_signal(_sig: int, _frame: object | None) -> None:
        _kill_all()
        # let Qt clean up gracefully too
        QApplication.quit()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                # not all signals are settable on all platforms
                pass


# #631: Ctrl+C between process start and `_install_signal_handlers` — i.e.
# while the boot-flow wizard (or the headless auto-migrate gate) is on screen —
# used to surface as a KeyboardInterrupt with NO graceful handler installed. It
# escaped through the non-default sys.excepthook (→ filed as a severity-high
# auto-issue) and was then swallowed, so the cockpit just kept booting. These two
# hooks close that window: the signal requests a graceful quit instead.
_quit_requested = False


def _request_quit() -> None:
    """Idempotent "shut the app down" flag, set from the boot-phase signal
    handler. main() checks it after the boot flow so a Ctrl+C during the wizard
    aborts the boot (never constructing a MainWindow it's about to tear down)."""
    global _quit_requested
    _quit_requested = True
    app = QApplication.instance()
    if app is not None:
        app.quit()


def _install_boot_phase_signal_handlers() -> None:
    """Route SIGINT / SIGTERM / SIGBREAK to a graceful quit BEFORE the boot-flow
    wizard exists. The full teardown handler in `_install_signal_handlers`
    re-registers the same three signals once the MainWindow is live, replacing
    these stubs."""
    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, lambda _sig, _frame: _request_quit())
            except (ValueError, OSError):
                # not all signals are settable on all platforms
                pass


def _check_cli_bin_present() -> None:
    """Installed builds must find a real ``takkub`` binary in
    ``config.CLI_BIN_DIR`` — that's the dir every spawned pane's PATH is
    prefixed with so it dials back into *this* cockpit instead of a stale
    ``takkub`` elsewhere on PATH (code-version skew). If the console script
    is missing (e.g. a wheel install without proper entry-point generation,
    or a `pythonw`/shortcut launch whose executable dir differs from the
    venv's script dir), every pane's `send`/`done`/`_hook` silently breaks.
    This never crashes the app — it only leaves a `cli_bin_missing`
    breadcrumb in events.log so the failure is diagnosable instead of
    silently eating every pane's cross-process command (see
    docs/audit/2026-07-05-isolation-plan-crosscheck-codex.md, finding 1)."""
    from . import config

    if not config.is_installed_package():
        return
    names = ("takkub.exe", "takkub") if sys.platform == "win32" else ("takkub",)
    if any((config.CLI_BIN_DIR / name).exists() for name in names):
        return
    try:
        from .orchestrator import _log_event

        _log_event("cli_bin_missing", cli_bin_dir=str(config.CLI_BIN_DIR))
    except Exception:
        pass


def _reconcile_inherited_pane_env() -> None:
    """#354 follow-up: a cockpit launched from another cockpit's pane shell
    inherits that pane's TAKKUB_PORT_FILE/TAKKUB_ROLE/... — fix the process
    env before anything reads it, and leave a breadcrumb."""
    try:
        from . import config
        from .orchestrator import _log_event

        changed = config.reconcile_inherited_pane_env()
        if changed:
            _log_event(
                "inherited_pane_env_reconciled",
                pid=os.getpid(),
                changed=changed,
                port_file=str(config._effective_port_file_for_app()),
            )
    except Exception:
        pass


def _log_instance_boot() -> None:
    """One events.log breadcrumb per boot with the fully-resolved instance
    identity — DATA_HOME, SETTINGS_HOME, ASSETS_ROOT, CLI_BIN_DIR, effective
    port file, and single-instance lock path. Lets a two-instance session (or
    a "pane dialed the wrong cockpit" report) be diagnosed straight from
    events.log instead of re-deriving path resolution by hand (see
    docs/audit/2026-07-05-isolation-plan-crosscheck-codex.md, finding C2)."""
    try:
        from . import config
        from .orchestrator import _log_event

        _log_event(
            "instance_boot",
            mode="installed" if config.DATA_HOME != config.REPO_ROOT else "dev",
            pid=os.getpid(),
            data_home=str(config.DATA_HOME),
            settings_home=str(config.SETTINGS_HOME),
            assets_root=str(config.ASSETS_ROOT),
            cli_bin_dir=str(config.CLI_BIN_DIR),
            port_file=str(config._effective_port_file_for_app()),
            lock_path=_LOCK_PATH,
        )
    except Exception:
        pass


def _configure_webengine_profile() -> None:
    """Give QtWebEngine's default profile a DATA_HOME-scoped cache/storage
    path so two cockpit instances with different DATA_HOME (dev + prod, or
    two different AGENT_TAKKUB_HOME overrides) never share Chromium's on-disk
    cache/cookies/local-storage — same ``applicationName`` would otherwise
    point both at the same OS-default profile directory (see
    docs/audit/2026-07-05-isolation-plan-crosscheck-codex.md, finding C4).
    Must run before any QWebEngineView is constructed — the default
    profile's storage paths are fixed at first use."""
    try:
        from PyQt6.QtWebEngineCore import QWebEngineProfile

        from .config import RUNTIME_DIR

        base = RUNTIME_DIR / "webengine"
        profile = QWebEngineProfile.defaultProfile()
        profile.setPersistentStoragePath(str(base / "storage"))
        profile.setCachePath(str(base / "cache"))
    except Exception:
        pass


def _load_custom_roles() -> None:
    """Boot hook (A6): register every user-created role from
    ~/.takkub/custom-roles.json so `roles.by_name()` resolves it and
    `--role <custom>` spawns work from a cold start, not just after the Role
    Manager dialog registers one live. Never blocks boot on failure."""
    try:
        from . import custom_roles

        custom_roles.load_and_register_all()
    except Exception:
        pass


def _bootstrap_prod_claude_profile() -> None:
    """First-boot only: an installed instance's default Claude profile
    (``DATA_HOME/claude-config``) is cloned from a small allowlist of
    ``~/.claude`` items (CLAUDE.md, settings, agents/commands/skills/plugins,
    plus the most recent session transcripts — never credentials) so a
    fresh prod cockpit starts with the user's config and recent chat
    history instead of an empty slate. The account itself still needs a
    fresh `claude login` under that CLAUDE_CONFIG_DIR — see the
    `prod_profile_authenticated` doctor check. No-op for dev checkouts and
    for any installed instance where the profile dir already exists (see
    docs/audit/2026-07-05-isolation-plan-crosscheck-codex.md, finding C5)."""
    try:
        from . import user_profile
        from .orchestrator import _log_event

        if user_profile.bootstrap_default_profile(log_event=_log_event):
            _log_event(
                "prod_claude_profile_bootstrapped",
                dest=str(user_profile._DEFAULT_CONFIG_DIR),
            )
    except Exception:
        pass


def _data_home_write_error() -> str | None:
    """Probe DATA_HOME for writability, returning a message when it fails.

    Field report (2026-08-19, macOS): ``~/.agent-takkub`` was not writable,
    and NOTHING said so. The boot log itself lives under RUNTIME_DIR, so its
    own write failure is swallowed (see `_BOOT_LOG` above); the cockpit came
    up, panes spawned, messages reached Lead — while claude's prod profile,
    the port file, events.log and every provider home under DATA_HOME failed
    to write. Only `takkub doctor` reported it, and only if the user thought
    to run it. This makes the same condition loud at boot instead.
    """
    from .config import DATA_HOME

    probe = DATA_HOME / ".takkub-write-probe"
    try:
        DATA_HOME.mkdir(parents=True, exist_ok=True)
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return None
    except OSError as e:
        return f"{DATA_HOME}\n\n{type(e).__name__}: {e}"


def _warn_if_data_home_unwritable() -> None:
    detail = _data_home_write_error()
    if detail is None:
        return
    try:
        from .orchestrator import _log_event

        _log_event("data_home_unwritable")
    except Exception:
        pass
    fix = (
        'sudo chown -R "$(id -un)" ~/.agent-takkub && chmod -R u+rwX ~/.agent-takkub'
        if sys.platform != "win32"
        else "check the folder's permissions (Properties -> Security)"
    )
    try:
        from PyQt6.QtWidgets import QMessageBox

        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("agent-takkub — storage not writable")
        box.setText(
            "Takkub cannot write to its data directory. Sessions, provider "
            "logins and the Remote mirror will all fail silently until this "
            "is fixed."
        )
        box.setInformativeText(f"{detail}\n\nFix:\n{fix}")
        box.exec()
    except Exception:
        _boot_log(f"DATA_HOME not writable: {detail}")


def _boot_main_window() -> MainWindow:
    """Construct MainWindow, gated by the boot-time provider-update splash
    (#313) unless the user opted out with ``TAKKUB_BOOT_UPDATE=0``.

    The splash (if shown) runs every installed+enabled provider's update
    once, before any pane can exist to race it — see
    ``boot_update_window.py`` / ``provider_update.py`` /
    ``docs/audit/2026-08-20-boot-update-policy.md``. A failed/timed-out
    provider never blocks the cockpit itself from opening; only that
    provider's row reports the failure.
    """
    from . import provider_config
    from .boot_flow_window import boot_update_enabled, run_boot_flow_gate
    from .orchestrator_text import boot_phase

    provider_config.start_background_provider_discovery()
    boot_phase("gate_start", wizard=boot_update_enabled())
    if not boot_update_enabled():
        # No provider-update/migration wizard to piggyback a progress surface
        # on (TAKKUB_BOOT_UPDATE=0, normally a dev/test opt-out) — the
        # storage-layout auto-migrate gate (#361) must still run and still
        # finish before MainWindow spawns any pane; only the UI progress
        # surface is skipped, logged to the boot log instead.
        _run_auto_migrate_headless()
        boot_phase("gate_end", wizard=False)
        return _build_main_window()
    return run_boot_flow_gate(_build_main_window, quit_requested=lambda: _quit_requested)


def _build_main_window():
    """Runs after the storage-layout gate (so V2 files exist) and before any
    pane spawns: rewrite settings still naming a removed provider (#725)."""
    try:
        from .removed_providers import migrate_removed_provider_settings

        changed = migrate_removed_provider_settings()
        if any(v > 0 for v in changed.values()):
            _boot_log(f"removed-provider settings rewritten: {changed}")
    except Exception as e:  # pragma: no cover - defensive, must never block boot
        _boot_log(f"removed-provider migration errored: {type(e).__name__}: {e}")
    try:
        # Leftovers of removed integrations — once per install, with
        # backup, so every machine gets the cleanup, not just one.
        from .removed_integrations import run_boot_cleanups

        cleaned = run_boot_cleanups()
        if cleaned:
            _boot_log(f"removed-integration cleanup: {cleaned}")
    except Exception as e:  # pragma: no cover - defensive, must never block boot
        _boot_log(f"removed-integration cleanup errored: {type(e).__name__}: {e}")
    try:
        # An enabled start-at-sign-in entry follows the venv this cockpit
        # runs from (reinstall / moved install). No-op when the switch is off.
        from . import autostart

        if autostart.refresh_if_stale():
            _boot_log("autostart entry re-pointed at the current interpreter")
    except Exception as e:  # pragma: no cover - defensive, must never block boot
        _boot_log(f"autostart refresh errored: {type(e).__name__}: {e}")
    _start_legacy_hook_cleanup()
    return MainWindow()


def _start_legacy_hook_cleanup() -> None:
    """Strip the v2.3.3/v2.3.4 credential hooks even if no codex/gemini pane is
    ever spawned. Off the Qt thread: it walks several home directories."""
    try:
        from .provider_secret_hooks import cleanup_all_legacy_secret_hooks

        if os.environ.get("TAKKUB_BOOT_SWEEP_SYNC"):
            cleanup_all_legacy_secret_hooks()
            return
        threading.Thread(
            target=cleanup_all_legacy_secret_hooks, daemon=True, name="legacy-hook-cleanup"
        ).start()
    except Exception as e:  # pragma: no cover - defensive, must never block boot
        _boot_log(f"legacy hook cleanup errored: {type(e).__name__}: {e}")


def _run_auto_migrate_headless() -> None:
    try:
        from .auto_migrate_boot import run_boot_stage

        run_boot_stage(progress_cb=_boot_log)
    except Exception as e:  # pragma: no cover - defensive, must never block boot
        _boot_log(f"auto-migrate boot stage errored: {type(e).__name__}: {e}")


def _set_macos_app_name(name: str = "agent-takkub") -> None:
    """Set native macOS application/process name so the top menu bar (next to
    the Apple logo) displays 'agent-takkub' instead of generic 'Python' / 'python3.x'."""
    if sys.platform != "darwin":
        return
    try:
        import ctypes
        import ctypes.util

        objc_lib = ctypes.util.find_library("objc")
        if not objc_lib:
            return
        objc = ctypes.cdll.LoadLibrary(objc_lib)
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = [ctypes.c_char_p]

        NSString = objc.objc_getClass(b"NSString")
        sel_stringWithUTF8String = objc.sel_registerName(b"stringWithUTF8String:")
        objc_msgSend_str = ctypes.cast(
            objc.objc_msgSend,
            ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p),
        )
        app_name = objc_msgSend_str(NSString, sel_stringWithUTF8String, name.encode("utf-8"))

        NSProcessInfo = objc.objc_getClass(b"NSProcessInfo")
        sel_processInfo = objc.sel_registerName(b"processInfo")
        objc_msgSend_p = ctypes.cast(
            objc.objc_msgSend,
            ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p),
        )
        process_info = objc_msgSend_p(NSProcessInfo, sel_processInfo)

        sel_setProcessName = objc.sel_registerName(b"setProcessName:")
        objc_msgSend_set = ctypes.cast(
            objc.objc_msgSend,
            ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p),
        )
        objc_msgSend_set(process_info, sel_setProcessName, app_name)

        NSBundle = objc.objc_getClass(b"NSBundle")
        sel_mainBundle = objc.sel_registerName(b"mainBundle")
        main_bundle = objc_msgSend_p(NSBundle, sel_mainBundle)
        sel_infoDictionary = objc.sel_registerName(b"infoDictionary")
        info_dict = objc_msgSend_p(main_bundle, sel_infoDictionary)
        if info_dict:
            sel_setObjectForKey = objc.sel_registerName(b"setObject:forKey:")
            key_name = objc_msgSend_str(NSString, sel_stringWithUTF8String, b"CFBundleName")
            key_disp = objc_msgSend_str(NSString, sel_stringWithUTF8String, b"CFBundleDisplayName")
            objc_msgSend_set_dict = ctypes.cast(
                objc.objc_msgSend,
                ctypes.CFUNCTYPE(
                    None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
                ),
            )
            objc_msgSend_set_dict(info_dict, sel_setObjectForKey, app_name, key_name)
            objc_msgSend_set_dict(info_dict, sel_setObjectForKey, app_name, key_disp)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    from . import config
    from .config import ensure_gui_path
    from .orchestrator_text import boot_phase, mark_boot_start

    mark_boot_start()  # #640: origin for every boot_phase event

    ensure_gui_path()
    # #631: install the Ctrl+C/termination handlers before the boot-flow wizard,
    # so a keypress during boot quits cleanly instead of being swallowed as a
    # KeyboardInterrupt by the exception guard (and filed as an auto-issue).
    _install_boot_phase_signal_handlers()
    # Layer C: silent fast-forward pull before UI starts.  If a pull
    # succeeds, os.execv re-execs into the new code — execution never
    # reaches the next line.  Any failure returns False silently.
    try_silent_self_update()
    _check_cli_bin_present()
    _reconcile_inherited_pane_env()
    _log_instance_boot()
    # Before any window: Windows takes the toast/taskbar identity from this.
    dev_instance = config.DATA_HOME == config.REPO_ROOT
    try:
        from . import desktop_toast

        icon = Path(__file__).parent / "static" / "icon.png"
        desktop_toast.set_windows_identity(dev_instance, icon)
    except Exception as e:
        _boot_log(f"[app-identity] not applied: {e!r}")
    # UI stalls: the Qt thread waited a full Windows timer tick for the GIL
    # after every small syscall — see gil_handoff.py for the measurements.
    try:
        from . import gil_handoff
        from .orchestrator import _log_event as _log_gil_event

        _log_gil_event("gil_handoff", **gil_handoff.apply())
    except Exception as e:
        _boot_log(f"[gil-handoff] not applied: {e!r}")
    try:
        from . import auto_resume, cached_read

        auto_resume.warm_cache()  # #1085: its reads never touch disk on the UI thread
        cached_read.serve_stale_on_ui_thread()
    except Exception as e:
        _boot_log(f"[cached-read] ui-thread mode not applied: {e!r}")
    _bootstrap_prod_claude_profile()
    _load_custom_roles()
    _set_macos_app_name("agent-takkub [dev]" if dev_instance else "agent-takkub")

    # Check effective port file before constructing QApplication so any socket
    # probe runs outside the Qt main thread event loop. If dead, remove the
    # stale port file so MainWindow._boot -> cli_server.listen -> write_port
    # doesn't repeat the socket probe on the Qt main thread.
    if not _should_allow_multi():
        _effective_pf = config._effective_port_file_for_app()
        if _effective_pf.exists():
            try:
                _ep = int(_effective_pf.read_text(encoding="utf-8").strip())
            except (ValueError, OSError):
                _ep = None
            if _ep is not None:
                _alive, _info = config.check_cockpit_port_alive(_ep, timeout=0.5)
                if _alive:
                    _pid_str = f" (pid {_info.get('pid')})" if _info and _info.get("pid") else ""
                    _boot_log(
                        f"[single-instance] active cockpit already running on port {_ep}{_pid_str} "
                        f"for DATA_HOME={config.DATA_HOME} — refusing second instance"
                    )
                    try:
                        if sys.__stderr__ is not None:
                            sys.__stderr__.write(
                                f"agent-takkub already running on port {_ep}{_pid_str}\n"
                            )
                    except Exception:
                        pass
                    return 1
                else:
                    try:
                        _effective_pf.unlink(missing_ok=True)
                    except OSError:
                        pass

    if _force_software_gpu:
        # #977: Qt's own compositing off D3D11 too (Chromium flags above only
        # cover the GPU process).
        try:
            from .gpu_fallback import apply_qt_software_rendering

            apply_qt_software_rendering()
        except Exception as e:
            _boot_log(f"[gpu] software Qt rendering not applied: {e!r}")
    if _GPU_DECISION is not None and _GPU_DECISION.events:
        try:
            from .orchestrator import _log_event

            for _ev_name, _ev_details in _GPU_DECISION.events:
                _log_event(_ev_name, **_ev_details)
        except Exception:
            pass
    app = QApplication(argv or sys.argv)
    app.setApplicationName("agent-takkub")
    _warn_if_data_home_unwritable()
    app.setApplicationDisplayName("agent-takkub")
    app.setDesktopFileName("agent-takkub")

    # Window/Dock/App-Switcher icon is set once MainWindow is constructed
    # (main_window.py sets both self.setWindowIcon and the QApplication
    # instance icon) — no need to duplicate the icon_path probe here.

    _configure_webengine_profile()
    try:  # TAKKUB_WEB_DIALOGS=1: QMessageBox helpers drawn as HTML (Qt original on failure)
        from . import dialog_web

        dialog_web.install()
    except Exception:
        pass
    # Segoe UI ships on Windows; on macOS it is absent, which triggers a
    # costly font-alias scan + fallback at startup. Pick the native UI font
    # per platform (both branches present so neither OS is left out).
    if sys.platform == "win32":
        _ui_family = "Segoe UI"
    elif sys.platform == "darwin":
        _ui_family = "Helvetica Neue"
    else:
        _ui_family = "sans-serif"
    # Design-system UI font (Inter + Noto Sans Thai, bundled, OFL) at the
    # mockup's 13px; the platform family above is only the fallback.
    try:
        from . import cockpit_theme as _ct

        _ui_family = str(_ct.ensure_fonts_loaded().get("sans") or _ui_family)
    except Exception:
        pass
    f = QFont(_ui_family)
    f.setPixelSize(13)
    app.setFont(f)

    # Single-instance guard: refuse to open a second cockpit window.
    # tryLock(100) waits at most 100 ms so startup delay is imperceptible.
    # TAKKUB_ALLOW_MULTI=1 skips the lock entirely for dev/test multi-instance runs.
    global _instance_lock
    if _should_allow_multi():
        _boot_log(f"[single-instance] TAKKUB_ALLOW_MULTI=1 — skipping lock (pid={os.getpid()})")
    else:
        _instance_lock = QLockFile(_LOCK_PATH)
    if not _should_allow_multi() and not _instance_lock.tryLock(100):
        # `takkub restart` successor: the predecessor is EXPECTED to still be
        # exiting (WebEngine teardown takes seconds) — wait for it to release
        # the lock instead of racing into auto-kill / the "already running"
        # dialog. Falls through to the normal path only if the wait times out.
        restart_successor = os.environ.pop("TAKKUB_RESTART_SUCCESSOR", None) == "1"
        if restart_successor and sys.platform == "win32":
            lock_known, predecessor_pid, _, _ = _instance_lock.getLockInfo()
            if lock_known and predecessor_pid > 0:
                from . import bg_pool

                bg_pool.submit(_record_windows_predecessor_exit, predecessor_pid)
        if restart_successor and _wait_predecessor_exit(_instance_lock):
            _boot_log("[single-instance] restart successor — predecessor exited, lock acquired")
            w = _boot_main_window()
            boot_phase("main_window_built", restart_successor=True)
            if _quit_requested:
                # #631: Ctrl+C/SIGTERM landed during the boot flow — abort before
                # wiring a window we were just asked to close.
                return 0
            _install_signal_handlers(w)
            _start_deadman_watchdog(w)
            w.show()
            boot_phase("window_shown", restart_successor=True)
            return _run_desktop_event_loop(app)

        # Before attempting auto-kill, probe whether the existing instance is
        # actually alive and listening on its port. If alive, refuse duplicate boot
        # without touching the running instance.
        effective_port_file = config._effective_port_file_for_app()
        existing_port = None
        if effective_port_file.exists():
            try:
                existing_port = int(effective_port_file.read_text(encoding="utf-8").strip())
            except (ValueError, OSError):
                existing_port = None
        alive, info = (
            config.check_cockpit_port_alive(existing_port)
            if existing_port is not None
            else (False, None)
        )
        if alive:
            pid_str = f" (pid {info.get('pid')})" if info and info.get("pid") else ""
            _boot_log(
                f"[single-instance] active cockpit already running on port {existing_port}{pid_str} "
                f"for DATA_HOME={config.DATA_HOME} — refusing second instance"
            )
            try:
                if sys.__stderr__ is not None:
                    sys.__stderr__.write(
                        f"agent-takkub already running on port {existing_port}{pid_str}\n"
                    )
            except Exception:
                pass
            QMessageBox.warning(
                None,
                "agent-takkub เปิดอยู่แล้ว",
                f"มีหน้าต่าง cockpit เปิดอยู่แล้ว (พอร์ต {existing_port}{pid_str})\n\n"
                "ปิดหน้าต่างเดิมก่อนเปิดใหม่\n\n"
                "ถ้าหน้าต่างเดิมไม่ตอบสนอง ให้จบ process 'pythonw.exe'\n"
                "ใน Task Manager แล้วลองใหม่",
            )
            return 1

        _boot_log(
            f"[single-instance] lock held — attempting auto-kill of stale process (pid={os.getpid()})"
        )
        # Auto-kill the existing process if it's still running.
        # getLockInfo() returns (success: bool, pid: int, hostname: str, appname: str).
        lock_info = _instance_lock.getLockInfo()
        success = lock_info[0] if lock_info else False
        old_pid = lock_info[1] if (lock_info and len(lock_info) > 1) else 0
        if success and old_pid > 0 and old_pid != os.getpid():
            _boot_log(f"[single-instance] killing old process pid={old_pid}")
            try:
                import psutil

                proc = psutil.Process(old_pid)
                # Kill the whole process tree (cockpit + spawned panes/CLIs)
                # — except services started via `takkub spawn-service`
                # (#429): those are cockpit children on purpose so they
                # outlive panes, and must outlive a cockpit restart too.
                try:
                    from .service_spawner import registered_pids

                    _keep = registered_pids(RUNTIME_DIR)
                except Exception:
                    _keep = set()
                for child in proc.children(recursive=True):
                    if child.pid in _keep:
                        continue
                    try:
                        child.kill()
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                proc.kill()
                proc.wait(timeout=3)  # wait for process to die
                _boot_log("[single-instance] old process killed, retrying lock")
            except (
                psutil.NoSuchProcess,
                psutil.AccessDenied,
                psutil.TimeoutExpired,
                Exception,
            ) as e:
                _boot_log(f"[single-instance] kill failed: {e}")
                # Fall through to dialog below.
            # Retry lock after kill.
            time.sleep(0.1)  # small delay for OS to release lock
            if _instance_lock.tryLock(100):
                _boot_log("[single-instance] lock acquired after auto-kill")
            else:
                _boot_log("[single-instance] lock still held after kill — showing dialog")
                QMessageBox.warning(
                    None,
                    "agent-takkub เปิดอยู่แล้ว",
                    "มีหน้าต่าง cockpit เปิดอยู่แล้ว\n\n"
                    "ปิดหน้าต่างเดิมก่อนเปิดใหม่\n\n"
                    "ถ้าหน้าต่างเดิมไม่ตอบสนอง ให้จบ process 'pythonw.exe'\n"
                    "ใน Task Manager แล้วลองใหม่",
                )
                return 1
        else:
            _boot_log(
                f"[single-instance] cannot read PID from lock (success={success}, pid={old_pid}) — showing dialog"
            )
            QMessageBox.warning(
                None,
                "agent-takkub เปิดอยู่แล้ว",
                "มีหน้าต่าง cockpit เปิดอยู่แล้ว\n\n"
                "ปิดหน้าต่างเดิมก่อนเปิดใหม่\n\n"
                "ถ้าหน้าต่างเดิมไม่ตอบสนอง ให้จบ process 'pythonw.exe'\n"
                "ใน Task Manager แล้วลองใหม่",
            )
            return 1

    # Defense in depth: even if _instance_lock was acquired (e.g. separate worktree lock path),
    # verify that the effective port file is not owned by an active running cockpit.
    if not _should_allow_multi():
        effective_port_file = config._effective_port_file_for_app()
        if effective_port_file.exists():
            try:
                existing_port = int(effective_port_file.read_text(encoding="utf-8").strip())
            except (ValueError, OSError):
                existing_port = None
            if existing_port is not None:
                alive, info = config.check_cockpit_port_alive(existing_port)
                if alive:
                    pid_str = f" (pid {info.get('pid')})" if info and info.get("pid") else ""
                    _boot_log(
                        f"[single-instance] cockpit already running on port {existing_port}{pid_str} "
                        f"for {effective_port_file} — refusing second instance"
                    )
                    try:
                        if sys.__stderr__ is not None:
                            sys.__stderr__.write(
                                f"agent-takkub already running on port {existing_port}{pid_str}\n"
                            )
                    except Exception:
                        pass
                    QMessageBox.warning(
                        None,
                        "agent-takkub เปิดอยู่แล้ว",
                        f"มีหน้าต่าง cockpit เปิดอยู่แล้วที่พอร์ต {existing_port}{pid_str} สำหรับ {config.DATA_HOME}\n\n"
                        "ปิดหน้าต่างเดิมก่อนเปิดใหม่",
                    )
                    return 1

    w = _boot_main_window()
    from . import bg_pool, provider_model_catalog

    bg_pool.submit(provider_model_catalog.refresh_boot_catalog)
    boot_phase("main_window_built")
    if _quit_requested:
        # #631: Ctrl+C/SIGTERM landed during the boot-flow wizard (or the
        # headless migrate gate). The MainWindow constructor merely SCHEDULES
        # pane spawns on the event loop, so nothing has been spawned and there
        # is nothing to tear down — quit cleanly instead of spinning up a window
        # that was just asked to close.
        return 0
    _install_signal_handlers(w)
    _start_deadman_watchdog(w)
    # #297: report cockpit defects that never raise. The crash hook above only
    # sees unhandled exceptions; every field defect so far (UI freezes, the
    # watchdog killing a working pane, deliveries lost before they landed) was
    # visible only as a pattern in events.log. Own daemon thread — reading that
    # log on the Qt main thread is the very bug it exists to report (#291).
    try:
        from .auto_issue_signals import start_watch

        start_watch()
    except Exception:
        pass
    w.show()
    boot_phase("window_shown")
    return _run_desktop_event_loop(app)


if __name__ == "__main__":
    raise SystemExit(main())
