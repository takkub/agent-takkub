"""Tests for moving pyte parsing off the Qt main thread.

stream.feed() now runs in the reader thread (via _feed_and_log) while the main
thread reads the screen (display_lines / is_at_*_prompt). A lock guards the
pyte screen. These tests verify the screen still updates correctly and that
concurrent feed+read can't crash. See docs/cockpit-freeze-rca-2026-05-29.md.
"""

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock

import pytest

import agent_takkub.pty_session as pty_mod
from agent_takkub.pty_session import PtySession


def test_feed_and_log_updates_screen() -> None:
    s = PtySession(cols=80, rows=24)
    s._feed_and_log(b"hello world")
    assert "hello world" in "\n".join(s.display_lines())


def test_watchdog_predicates_render_once_per_output_generation(monkeypatch) -> None:
    """#312: one timer tick's predicates share the render made by feed()."""
    real_render = pty_mod._safe_screen_display
    render_calls = 0

    def _counted_render(screen):
        nonlocal render_calls
        render_calls += 1
        return real_render(screen)

    # After the first whole-screen render a batch only re-renders its dirty
    # rows (`_render_rows_incremental`), so that is the second render to count.
    real_incremental = pty_mod._render_rows_incremental
    incremental_calls = 0

    def _counted_incremental(screen, rows):
        nonlocal incremental_calls
        incremental_calls += 1
        return real_incremental(screen, rows)

    monkeypatch.setattr(pty_mod, "_safe_screen_display", _counted_render)
    monkeypatch.setattr(pty_mod, "_render_rows_incremental", _counted_incremental)
    s = PtySession(cols=80, rows=24)
    assert render_calls == 0

    s._feed_and_log(b"bypass permissions")
    assert render_calls == 1

    for _ in range(5):
        s.display_lines()
        s.is_at_ready_prompt()
        s.is_blocked_on_tty_prompt()
        s.is_blocked_on_permission_prompt()
        s.tool_running_marker("claude")
        s.rate_limit_reset_at("claude")
    assert render_calls == 1

    s._feed_and_log(b"\r\nnext output")
    assert (render_calls, incremental_calls) == (1, 1)
    assert "next output" in "\n".join(s.display_lines())
    assert (render_calls, incremental_calls) == (1, 1)


def test_on_bytes_no_longer_feeds_pyte() -> None:
    # _on_bytes runs on the main thread and must only emit (render + notify);
    # the pyte feed is the reader thread's job (_feed_and_log).
    s = PtySession(cols=80, rows=24)
    s._on_bytes(b"should-not-be-parsed-into-screen")
    assert "should-not-be-parsed" not in "\n".join(s.display_lines())


def test_feed_and_log_never_raises_on_bad_chunk() -> None:
    s = PtySession(cols=80, rows=24)
    # Partial / garbage escape sequences must not propagate out.
    s._feed_and_log(b"\x1b[")  # truncated CSI
    s._feed_and_log(b"\xff\xfe random")
    # still usable
    s._feed_and_log(b"ok")
    assert "ok" in "\n".join(s.display_lines())


def test_concurrent_feed_and_read_no_crash() -> None:
    """A reader thread feeding pyte while the main thread reads screen state
    must never raise (the screen lock serialises access)."""
    s = PtySession(cols=80, rows=24)
    errors: list[Exception] = []

    def feeder() -> None:
        try:
            for i in range(3000):
                s._feed_and_log(b"line %d data here\r\n" % i)
        except Exception as e:  # pragma: no cover
            errors.append(e)

    def reader() -> None:
        try:
            for _ in range(3000):
                s.display_lines()
                s.is_at_ready_prompt()
                s.is_at_trust_prompt()
                s.cursor()
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [
        threading.Thread(target=feeder),
        threading.Thread(target=reader),
        threading.Thread(target=reader),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"concurrent feed/read raised: {errors!r}"


def test_tree_kill_preserves_protected_process_and_its_descendants(monkeypatch) -> None:
    """Windows cleanup must not use taskkill /T across a Docker branch."""
    import sys
    import types

    root = MagicMock()
    ordinary = MagicMock()
    docker = MagicMock()
    docker_child = MagicMock()
    sibling = MagicMock()
    root.children.return_value = [ordinary, sibling]
    ordinary.children.return_value = [docker]
    docker.children.return_value = [docker_child]
    sibling.children.return_value = []
    docker_child.children.return_value = []
    ordinary.name.return_value = "worker.exe"
    docker.name.return_value = "Docker Desktop.exe"
    docker_child.name.return_value = "com.docker.backend.exe"
    sibling.name.return_value = "other.exe"
    fake_psutil = types.SimpleNamespace(Process=lambda pid: root)
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    monkeypatch.setattr(pty_mod.sys, "platform", "win32")
    run = MagicMock()
    monkeypatch.setattr(pty_mod.subprocess, "run", run)

    pty_mod._tree_kill(1234)

    run.assert_not_called()
    ordinary.kill.assert_called_once_with()
    sibling.kill.assert_called_once_with()
    docker.kill.assert_not_called()
    docker_child.kill.assert_not_called()
    root.kill.assert_called_once_with()


def test_feed_and_log_caches_ready_state() -> None:
    """#106: _feed_and_log must classify ready state under the SAME lock
    acquisition it already uses to feed pyte, so is_at_ready_prompt_cached()
    (the lock-free accessor _sync_idle_flag polls) reflects the screen
    without a separate lock-guarded call on the main thread."""
    s = PtySession(cols=80, rows=24)
    assert s.is_at_ready_prompt_cached() is False  # nothing fed yet

    s._feed_and_log(b"bypass permissions")
    assert s.is_at_ready_prompt_cached() is True
    assert s.is_at_ready_prompt_cached() == s.is_at_ready_prompt()

    s._feed_and_log(b"\r\n(esc to interrupt) working...")
    assert s.is_at_ready_prompt_cached() is False
    assert s.is_at_ready_prompt_cached() == s.is_at_ready_prompt()


def test_feed_and_log_bad_chunk_leaves_cached_ready_unchanged() -> None:
    """A chunk that makes stream.feed() raise must not corrupt the cached
    verdict — it just stays at whatever the last good feed computed, same as
    display_lines() staying at its last good content (see
    test_feed_and_log_never_raises_on_bad_chunk)."""
    s = PtySession(cols=80, rows=24)
    s._feed_and_log(b"bypass permissions")
    assert s.is_at_ready_prompt_cached() is True

    def _boom(data: bytes) -> None:
        raise ValueError("simulated pyte choke")

    s.stream.feed = _boom  # type: ignore[method-assign]
    s._feed_and_log(b"anything")  # must not raise out of _feed_and_log
    assert s.is_at_ready_prompt_cached() is True


def test_resize_is_thread_safe_with_feed() -> None:
    s = PtySession(cols=80, rows=24)
    errors: list[Exception] = []

    def feeder() -> None:
        try:
            for _ in range(2000):
                s._feed_and_log(b"x" * 60 + b"\r\n")
        except Exception as e:  # pragma: no cover
            errors.append(e)

    def resizer() -> None:
        try:
            for i in range(500):
                s.resize(60 + (i % 40), 20 + (i % 15))
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=feeder), threading.Thread(target=resizer)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"resize/feed race raised: {errors!r}"


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_terminate_does_not_wait_for_a_slow_tree_kill(monkeypatch, platform) -> None:
    """Closing a pane froze the UI 9.5 s behind `taskkill /T` on a busy box."""
    import psutil

    killed = threading.Event()

    def _slow_kill(*_args, **_kwargs) -> None:
        time.sleep(0.5)
        killed.set()

    def _no_psutil(_pid):
        raise psutil.NoSuchProcess(_pid)

    monkeypatch.setattr(pty_mod.sys, "platform", platform)
    monkeypatch.setattr(psutil, "Process", _no_psutil)
    monkeypatch.setattr(pty_mod.subprocess, "run", _slow_kill)
    monkeypatch.setattr(pty_mod.os, "getpgid", lambda pid: pid, raising=False)
    monkeypatch.setattr(pty_mod.os, "killpg", _slow_kill, raising=False)
    monkeypatch.setattr("signal.SIGKILL", 9, raising=False)
    s = PtySession(cols=80, rows=24)
    s._pid = 4242

    started = time.monotonic()
    s.terminate()

    assert time.monotonic() - started < 0.2
    assert not killed.is_set()
    assert s.terminate_requested is True
    # App shutdown's single bounded wait covers the kill in flight.
    assert pty_mod.wait_for_teardowns(5.0)
    assert killed.is_set()
