"""`serve_stale_on_ui_thread`: the GUI's Qt thread never waits on a re-stat.

Second-largest `main_thread_stall` source on prod in the 24 h to 2026-12-01
(35 stalls, 41 s): `read_cached -> _read_now` on the Qt thread, from the
settings / policy / quota reads its timer ticks make. Only a few callers had
`stale_ok`.
"""

from __future__ import annotations

import json
import os
import threading
import time

import pytest

from agent_takkub import cached_read


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch):
    cached_read.invalidate()
    monkeypatch.setattr(cached_read, "_STAT_TTL_S", 0.0)  # every read is "past the TTL"
    submitted: list = []
    monkeypatch.setattr(cached_read, "_revalidate_async", lambda *a: submitted.append(a))
    yield submitted
    cached_read.serve_stale_on_ui_thread(False)
    cached_read.invalidate()


_ages = iter(range(600, 10_000))


def _aged(path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    # Not a "recent write", and a different mtime on every call: two writes of
    # the same size inside one clock tick would otherwise have the same stat.
    t = time.time() - next(_ages)
    os.utime(path, (t, t))


def _no_real_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cached_read, "_read_now", lambda *a: pytest.fail("touched the disk"))


def test_ui_thread_gets_the_last_parse_and_a_background_recheck(tmp_path, _clean, monkeypatch):
    p = tmp_path / "policy.json"
    _aged(p, '{"v": 1}')
    assert cached_read.read_cached(p, json.loads) == {"v": 1}

    cached_read.serve_stale_on_ui_thread()
    _no_real_read(monkeypatch)
    assert cached_read.read_cached(p, json.loads) == {"v": 1}
    assert len(_clean) == 1  # re-check queued for the pool


def test_default_is_off_so_cli_and_tests_read_for_real(tmp_path, _clean):
    p = tmp_path / "policy.json"
    _aged(p, '{"v": 1}')
    cached_read.read_cached(p, json.loads)
    _aged(p, '{"v": 2}')
    assert cached_read.read_cached(p, json.loads) == {"v": 2}
    assert _clean == []


def test_other_threads_still_read_for_real(tmp_path, _clean):
    p = tmp_path / "policy.json"
    _aged(p, '{"v": 1}')
    cached_read.read_cached(p, json.loads)
    cached_read.serve_stale_on_ui_thread()
    _aged(p, '{"v": 2}')
    seen: list = []
    t = threading.Thread(target=lambda: seen.append(cached_read.read_cached(p, json.loads)))
    t.start()
    t.join(5)
    assert seen == [{"v": 2}]


def test_own_write_and_sync_reads_are_never_served_stale(tmp_path, _clean):
    p = tmp_path / "policy.json"
    _aged(p, '{"v": 1}')
    cached_read.read_cached(p, json.loads)
    cached_read.serve_stale_on_ui_thread()

    _aged(p, '{"v": 2}')
    with cached_read.sync_reads():  # spawn path
        assert cached_read.read_cached(p, json.loads) == {"v": 2}

    _aged(p, '{"v": 3}')
    cached_read.invalidate(p)  # what an in-process writer does
    assert cached_read.read_cached(p, json.loads) == {"v": 3}


def test_a_file_written_moments_ago_is_read_for_real(tmp_path, _clean):
    p = tmp_path / "policy.json"
    p.write_text('{"v": 1}', encoding="utf-8")  # recent write: flagged in the cache
    cached_read.read_cached(p, json.loads)
    cached_read.serve_stale_on_ui_thread()
    p.write_text('{"v": 22}', encoding="utf-8")
    assert cached_read.read_cached(p, json.loads) == {"v": 22}


def test_ui_nowait_never_falls_back_to_missing_after_the_entry_is_dropped(
    tmp_path, _clean, monkeypatch
):
    """review round 2 N3: an overflow `_cache.clear()` or a failed revalidate
    made the Qt thread answer the default (quota policy `park` -> `reroute`)."""
    p = tmp_path / "quota-policy.json"
    _aged(p, '{"policy": "park"}')

    def read():
        return cached_read.read_cached(p, json.loads, missing={}, ui_nowait=True)

    assert read() == {"policy": "park"}
    cached_read.serve_stale_on_ui_thread()

    cached_read._cache.clear()  # overflow
    assert read() == {"policy": "park"}
    cached_read.invalidate()  # same state a failed revalidate leaves behind
    assert read() == {"policy": "park"}

    p.unlink()  # a deleted file really does mean the default
    cached_read._read_now(
        (os.fspath(p), "json.loads"), os.fspath(p), json.loads, {}, "utf-8", None, 0.0
    )
    assert read() == {}
