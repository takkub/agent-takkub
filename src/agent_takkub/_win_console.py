"""Windows-only helper: hide console windows that appear during PTY spawn.

pywinpty (ConPTY or WinPTY backend) often surfaces a `ConsoleWindowClass`
window owned by `conhost.exe` / `cmd.exe` when launching a console app from a
GUI process. Functionally harmless but visually disruptive.

`ConsoleWindowClass` is only the conhost-era half of it. On Windows 11 the
default terminal application is Windows Terminal, and Windows COM-activates
it to host a newly allocated console — which surfaces as
`CASCADIA_HOSTING_WINDOW_CLASS` (WindowsTerminal.exe) plus
`PseudoConsoleWindow` (OpenConsole.exe), neither of which this module could
see while it matched one class name. Captured live on a 26200 box: a
"Terminal" window appearing seconds after a pane closed, parented to
`svchost.exe` -> `services.exe` (the COM launch service), i.e. NOT in the
cockpit's process tree at all.

That COM parentage matters for `hide_own_console_windows`: its descendancy
proof walks the window owner's parents looking for the cockpit, and a
COM-activated terminal never leads back there. Such a window can therefore
only be attributed by the SPAWN-TIME path, whose "new since the snapshot we
took a moment before spawning" test does not depend on parentage.

Strategy: snapshot all ConsoleWindowClass HWNDs before spawn, then after
spawn diff against a fresh snapshot and `ShowWindow(hwnd, SW_HIDE)` any new
HWNDs.

Also exports `SUBPROCESS_NO_WINDOW` — a `creationflags` value that callers
pass to `subprocess.run/Popen` so console child processes (git, npm, codex,
gemini, npx) don't flash a conhost window when spawned from the PyQt GUI.
Zero on non-Windows so the same call site works cross-platform.
"""

from __future__ import annotations

import subprocess
import sys

SUBPROCESS_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def gate_popen_kwargs() -> dict[str, object]:
    """Extra `subprocess.run`/`Popen` kwargs that run a QA-gate child process
    (pytest, ruff, lint-imports, unittest, Node typecheck/test, prisma,
    docker) at reduced OS scheduling priority instead of the default, so a
    full gate no longer pegs the whole machine to 100% CPU/RAM while it runs
    (#487).

    Windows: `BELOW_NORMAL_PRIORITY_CLASS` added to `creationflags` (on top
    of `SUBPROCESS_NO_WINDOW`, which this always includes too) — a child
    process of a below-normal-priority parent inherits that same priority
    class by default (documented Win32 `CreateProcess` behavior), so
    pytest-xdist workers spawned BY the gate subprocess get it for free,
    with no separate flag needed for each one.

    POSIX: `os.nice(10)` via `preexec_fn`, which only runs in the forked
    child — `preexec_fn` is fork-only and raises on Windows, hence the
    platform branch rather than always setting it.
    """
    if sys.platform == "win32":
        # getattr, not a bare attribute access: this constant only exists on
        # a Windows-built `subprocess` module, and tests monkeypatch
        # `sys.platform` to exercise this branch on non-Windows CI runners
        # too (a bare access would raise AttributeError there).
        below_normal = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
        return {"creationflags": SUBPROCESS_NO_WINDOW | below_normal}
    import os

    def _lower_priority() -> None:
        # A sandbox may forbid changing priority (#1113: a codex Lead's
        # workspace-write sandbox). An exception here aborts the whole
        # spawn with "Exception occurred in preexec_fn", so run the child
        # at normal priority instead.
        try:
            os.nice(10)
        except OSError:
            pass

    return {"preexec_fn": _lower_priority}


# Every window class that can host a console on Windows. `ConsoleWindowClass`
# is conhost; the other two are what Windows 11 raises when the default
# terminal application is Windows Terminal (see the module docstring).
CONSOLE_WINDOW_CLASSES: frozenset[str] = frozenset(
    {"ConsoleWindowClass", "PseudoConsoleWindow", "CASCADIA_HOSTING_WINDOW_CLASS"}
)

# Classes the PERIODIC sweeper refuses to touch. `CASCADIA_HOSTING_WINDOW_CLASS`
# IS the user's Windows Terminal UI, and a COM-activated one cannot be proven
# ours by the parent walk (see the module docstring) — so on that path there is
# no way to tell "the terminal Windows raised to host OUR console" from "the
# terminal the user just opened", and hiding the wrong one makes a window the
# user is typing in vanish. The spawn-time path may still hide it: there
# ownership comes from "new since the snapshot taken moments before we
# spawned", which needs no parentage. `PseudoConsoleWindow` is not in here —
# a healthy terminal keeps its ConPTY host window hidden, so a VISIBLE one is
# already the anomaly.
_UNOWNABLE_WINDOW_CLASSES: frozenset[str] = frozenset({"CASCADIA_HOSTING_WINDOW_CLASS"})


def snapshot_console_hwnds() -> set[int]:
    """Return set of HWNDs (int) for top-level console-hosting windows."""
    if sys.platform != "win32":
        return set()

    import ctypes
    import ctypes.wintypes as wt

    # ma 2026-11-05: this used EnumWindows with a Python callback — one GIL
    # re-acquire per top-level window (376 on a normal desktop) every 250 ms
    # on the console-sweeper thread. Under load each re-acquire waits out the
    # switch interval, so the sweep stretched to seconds and the main thread
    # froze behind the convoy (UI freeze 2.3 s attributed to `_cb`). The
    # class match now happens inside user32: FindWindowExW per class only
    # crosses into Python for the handful of matching windows.
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    find = user32.FindWindowExW
    find.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
    find.restype = wt.HWND

    out: set[int] = set()
    for cls in CONSOLE_WINDOW_CLASSES:
        hwnd = None
        for _ in range(4096):  # bound: never spin on a racy window list
            hwnd = find(None, hwnd, cls, None)
            if not hwnd:
                break
            out.add(int(hwnd))
    return out


def window_class(hwnd: int) -> str:
    if sys.platform != "win32":
        return ""
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    buf = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(wt.HWND(hwnd), buf, 64)
    return buf.value


def _window_pid(hwnd: int) -> int | None:
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value) or None


def _is_descendant_of(pid: int, root_pid: int, max_depth: int = 16) -> bool:
    """Walk *pid*'s parents looking for *root_pid*.

    Walking UP is deliberate: the alternative — enumerating every descendant
    of the cockpit — is a full process-table scan (this box routinely has 400+
    processes), and this runs on a timer. A parent chain is a handful of hops.
    `max_depth` guards against a cycle in a lying/racy parent table.
    """
    import psutil

    try:
        proc = psutil.Process(pid)
        for _ in range(max_depth):
            proc = proc.parent()
            if proc is None:
                return False
            if proc.pid == root_pid:
                return True
    except Exception:
        # Process exited mid-walk, or access denied — not ours as far as we
        # can prove, and proving it is the whole point of this check.
        return False
    return False


# Upper bound on genuinely-new windows ruled on per sweep. A process storm
# (pytest-xdist, codex's per-call pwsh) can raise dozens of console windows
# between two sweeps; the rest simply wait for the next 250 ms tick instead
# of one sweep stretching into seconds (#437).
_MAX_NEW_WINDOWS_PER_SWEEP = 16


def hide_own_console_windows(
    root_pid: int, already_seen: set[int], *, max_new: int = _MAX_NEW_WINDOWS_PER_SWEEP
) -> set[int]:
    """Hide console windows belonging to *root_pid*'s process tree.

    Why the ownership check, when spawn-time hiding never needed one: that
    pass only had to cover the few hundred milliseconds around a PTY spawn, so
    "any console window that is new since a snapshot taken a moment ago" was
    safe. Console windows that appear LATER cannot be swept the same way —
    codex opens `pwsh.exe` for every shell tool call it makes, minutes into a
    session (#286 already records pwsh as codex scaffolding), and a blind
    periodic sweep would just as happily hide a terminal the USER opened.

    *already_seen* is a caller-owned set of HWNDs this has already ruled on;
    it is mutated in place and returned. It keeps each sweep to an
    `EnumWindows` plus a parent walk for genuinely new windows only — at most
    *max_new* of them per call; the remainder are left unseen for the next
    sweep. Runs on the console-sweeper thread (#437), never the GUI thread.
    """
    if sys.platform != "win32":
        return already_seen
    fresh = snapshot_console_hwnds() - already_seen
    if not fresh:
        return already_seen
    mine: set[int] = set()
    for hwnd in sorted(fresh)[:max_new]:
        already_seen.add(hwnd)
        if window_class(hwnd) in _UNOWNABLE_WINDOW_CLASSES:
            continue
        pid = _window_pid(hwnd)
        if pid is not None and _is_descendant_of(pid, root_pid):
            mine.add(hwnd)
    if mine:
        hide_hwnds(mine)
    return already_seen


def hide_hwnds(hwnds: set[int]) -> int:
    """Hide each HWND. Returns number actually hidden."""
    if sys.platform != "win32" or not hwnds:
        return 0

    import ctypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    SW_HIDE = 0
    hidden = 0
    for h in hwnds:
        if user32.IsWindowVisible(h):
            user32.ShowWindow(h, SW_HIDE)
            hidden += 1
    return hidden


def sanitize_win32_mb_shims() -> list[str]:
    """On Windows, extensionless POSIX shell scripts named 'mb' (created by npm
    or bash installers under %APPDATA%\\npm\\mb or ~/.local/bin/mb) break Win32
    SearchPathW / ShellExecute resolution (issue #156). Because the file has
    no extension, Win32 finds 'mb' as a literal match before checking PATHEXT
    (.cmd/.exe), and then ShellExecute pops the Windows 'Select an app to open'
    dialog because extensionless files have no registered verb.

    Renaming extensionless 'mb' to 'mb.sh' when 'mb.cmd' exists resolves 'mb'
    cleanly to 'mb.cmd' for all Win32 apps (agy.exe, codex.exe, cmd.exe).
    """
    if sys.platform != "win32":
        return []

    import os
    import shutil
    from pathlib import Path

    cleaned: list[str] = []
    candidates: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "npm" / "mb")
    candidates.append(Path.home() / ".local" / "bin" / "mb")

    for cand in candidates:
        if cand.is_file() and not cand.name.endswith(
            (".cmd", ".exe", ".bat", ".ps1", ".sh", ".sh_bak")
        ):
            cmd_sibling = cand.with_name("mb.cmd")
            if cmd_sibling.is_file() or shutil.which("mb.cmd"):
                target = cand.with_name("mb.sh")
                try:
                    if target.exists():
                        target.unlink()
                    cand.rename(target)
                    cleaned.append(str(cand))
                except OSError:
                    pass
    return cleaned
