"""Make the Qt thread get the GIL back quickly after every small syscall.

Root cause of the cockpit's `main_thread_stall`s (prod, 24 h to 2026-12-01:
395 stalls, 555 s): the Qt thread does many tiny file calls per timer tick
(stat/open/read — each one releases the GIL), and to continue it has to get
the GIL back from whichever worker thread is running Python (pane output
parsing, transcript reads, process scans). CPython makes the waiter sleep
`sys.getswitchinterval()` before it asks the holder to let go — and on Windows
that sleep is rounded up to the system timer tick, 15.6 ms by default. So each
syscall cost the Qt thread 16-31 ms, whatever the interval was set to.

Measured on this machine with 3 busy pure-Python worker threads, a tick of 40
`os.stat` calls on the "UI" thread:

    default timer, interval 5 ms (before)    1,997 ms
    default timer, interval 1 ms             1,658 ms   (the timer tick dominates)
    1 ms timer,    interval 5 ms               746 ms
    1 ms timer,    interval 1 ms (this)        189 ms   CPU unchanged

An interval below 1 ms is NOT used: Windows turns it into a zero-length wait,
the waiting threads spin, and the same test burned 2.1-3.7 cores instead of 1
while the workers got 13x less done.

Stdlib-only leaf. No effect on what any thread computes — only on how soon a
waiting thread is let in.
"""

from __future__ import annotations

import os
import sys

SWITCH_INTERVAL_S = 0.001
_TIMER_RESOLUTION_MS = 1


def apply() -> dict:
    """Call once, early in the GUI process. Returns what was set (for the boot
    log). `TAKKUB_GIL_HANDOFF=0` leaves the interpreter defaults. Never raises."""
    result: dict = {"applied": False, "switch_interval_ms": None, "timer_ms": None}
    if os.environ.get("TAKKUB_GIL_HANDOFF", "1").strip() == "0":
        return result
    if sys.platform == "win32":
        try:
            import ctypes

            # 0 = TIMERR_NOERROR. Per-process since Windows 10 2004; held for
            # the life of the process (the OS releases it at exit).
            if ctypes.windll.winmm.timeBeginPeriod(_TIMER_RESOLUTION_MS) == 0:
                result["timer_ms"] = _TIMER_RESOLUTION_MS
        except Exception:
            pass
    try:
        sys.setswitchinterval(SWITCH_INTERVAL_S)
        result["switch_interval_ms"] = SWITCH_INTERVAL_S * 1000
        result["applied"] = True
    except Exception:
        pass
    return result
