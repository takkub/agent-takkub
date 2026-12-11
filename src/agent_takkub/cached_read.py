"""Stat-validated read cache for small config/state files that the Qt main
thread re-reads on a timer (#386).

Why this exists: the cockpit polls a handful of tiny JSON/JSONL files every
few seconds from the main thread — the task ledger (`project_nav`'s pending
list, 6s), `role-models` / `role-providers` mirrors (`effective_provider_for`
on every idle-check tick and status-header refresh), the projects registry
(`config.active_project`), `role_messages` (`_reap_role_messages`). Each read
is 3-4 syscalls (`exists` + `open` + `read` + `close`) plus a JSON parse. On a
healthy disk that is microseconds; on this machine's real stall traces
(2026-08-25, `boot.log` watchdog dumps over 06:32-06:45) the SAME reads sat
in `pathlib.open` / `read_text` for 1-10s each while the disk was wedged
(AV/OneDrive/WSL page-cache pressure — nothing the cockpit controls) and
stacked into 45 `main_thread_stall` events in 6h.

The files change rarely, so the fix is to not re-read them when they have
not changed: one `os.stat` per poll, and the parsed value is reused while
the ``(mtime_ns, size, inode)`` signature is unchanged. The stat is still a
syscall — but one instead of four, and it is the cheapest of them (no file
handle, no data transfer, no parse).

Freshness guard: a file whose mtime is within ``_RECENT_WRITE_S`` of "now"
is always re-read, so a rewrite that lands inside the filesystem's mtime
resolution (1s on some FS) with the same byte length can never serve a
stale parse. Everything else is exact — if the signature moved, we re-read.

Stdlib-only leaf: imported by ``core.storage.legacy_reader`` (Core V2 is the
bottom layer and must stay PyQt/engine-free) as well as by ``task_ledger``
and ``role_messages``.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# Files modified this recently are never served from cache (see module doc).
_RECENT_WRITE_S = 2.0

# #658: even the `os.stat` blocks for ~1 s on a wedged disk, and the main
# thread re-reads the same handful of files many times per 5 s tick (status
# header + idle watchdog + pane labels each resolve providers/models). An
# entry whose file was NOT recently written is served without touching the
# filesystem at all for this long after its last stat; in-process writers
# call `invalidate()` so their own saves are visible immediately, and a
# write from another process (the `takkub` CLI) shows up within this bound.
_STAT_TTL_S = 3.0

# review-2 #1061(a): `stale_ok` serves the last parse only while a stat
# confirmed it at most this long ago; past that the read is synchronous, so
# a write from another process (second instance, hand edit) is never hidden
# for an unbounded time behind one stale read.
_STALE_MAX_S = 10.0

# Per-thread "no stale reads" scope (`sync_reads()`): spawn-path env building
# must see the account/provider on disk now, not the last background parse.
_tls = threading.local()

# Bounded so a long-running cockpit that touches many per-project files can't
# grow this without limit. Way above the real working set (a few dozen).
_MAX_ENTRIES = 512

_lock = threading.Lock()
# (path, parser identity) -> (signature, parsed value, monotonic time of the
# last stat that confirmed the signature, True when that stat saw a recent write)
_cache: dict[tuple[str, str], tuple[tuple[int, int, int], Any, float, bool]] = {}
# Last successful parse of the keys read with `ui_nowait`. Outlives `_cache`
# (overflow clear, failed revalidate, invalidate) so the Qt thread never
# answers *missing* for a setting it has already read. Only a deleted file
# drops an entry. Bounded by the few `ui_nowait` callers.
_ui_keys: set[tuple[str, str]] = set()
_last_good: dict[tuple[str, str], Any] = {}
# Bumped by `invalidate()`. A read that was already past its `open()` when a
# writer replaced the file and invalidated used to store what it had read
# afterwards — the old content, back in the cache as if confirmed, and the
# next `stale_ok` reader was served it (removing an account left it in the
# Settings combo; CI ubuntu 2026-12-01). A read only stores its result when
# no invalidate happened since it started.
_epoch = 0
_path_epoch: dict[str, int] = {}


def read_cached(
    path: Path | str,
    parse: Callable[[str], Any],
    *,
    missing: Any = None,
    encoding: str = "utf-8",
    stale_ok: bool = False,
    ui_nowait: bool = False,
) -> Any:
    """Return ``parse(text_of(path))``, reusing the last parsed value while
    the file's stat signature is unchanged.

    *missing* is returned (and nothing cached) when the file does not exist.
    ``OSError`` from the read and any exception from *parse* propagate — the
    callers already have their own fail-open handling and expectations, this
    helper only removes the redundant I/O.

    *ui_nowait* (#1085): on the Qt thread never touch the disk, whatever the
    entry's age — serve the last parse (or *missing* when nothing is cached)
    and read on the shared pool. A caller using it must prime the cache at
    boot and after its own writes, or its first answer there is *missing*.
    Once a key was read successfully, that value (not *missing*) is served
    while the cache entry is gone, until the file itself is deleted.
    """
    path_key = os.fspath(path)
    parser_key = f"{parse.__module__}.{parse.__qualname__}"
    key = (path_key, parser_key)
    mono = time.monotonic()
    with _lock:
        if ui_nowait:
            _ui_keys.add(key)
        hit = _cache.get(key)
    if hit is not None and not hit[3] and mono - hit[2] < _STAT_TTL_S:
        return hit[1]
    if ui_nowait and _ui_thread_ident == _get_ident() and not getattr(_tls, "sync", 0):
        _revalidate_async(key, path_key, parse, missing, encoding)
        return _last_good.get(key, missing) if hit is None else hit[1]
    if (
        hit is not None
        and mono - hit[2] < _STALE_MAX_S
        and not getattr(_tls, "sync", 0)
        and (
            stale_ok
            # The GUI's Qt thread never waits on a re-stat of a file it has
            # already parsed (see `serve_stale_on_ui_thread`). A file written
            # in the last moments (`hit[3]`) is still read for real.
            or (_ui_thread_ident is not None and not hit[3] and _ui_thread_ident == _get_ident())
        )
    ):
        # #1061: callers on the Qt main thread (status header -> profile_for)
        # still paid the expired-TTL `os.stat` (~1 s each on a wedged disk).
        # Serve the last parse and revalidate on the shared pool; in-process
        # writers' `invalidate()` drops the entry, so their saves still read
        # synchronously on the next call.
        _revalidate_async(key, path_key, parse, missing, encoding)
        return hit[1]
    return _read_now(key, path_key, parse, missing, encoding, hit, mono)


_ui_thread_ident: int | None = None
_get_ident = threading.get_ident


def serve_stale_on_ui_thread(enabled: bool = True) -> None:
    """Call from the GUI process's Qt thread at startup.

    From then on every `read_cached` made on that thread behaves as
    `stale_ok`: past the TTL it returns the last parse and re-checks the file
    on the shared pool, instead of doing the `os.stat` itself. That stat is
    microseconds on an idle machine, but it was the second-largest source of
    `main_thread_stall` on prod (35 stalls, 41 s in the 24 h to 2026-12-01):
    while panes keep the disk and the other threads busy, the Qt thread waits
    for the call and then for the GIL. Only the callers that were known to run
    there had `stale_ok` (#1061); the settings/policy/quota reads on the same
    timer ticks did not.

    What a reader on that thread can miss: a change made by ANOTHER process is
    seen one read later than before (still within `_STALE_MAX_S`). A change
    made by this process calls `invalidate()` and is read at once, and
    `sync_reads()` (spawn path) still forces a real read. Off by default, so
    the CLI and tests are unaffected."""
    global _ui_thread_ident
    _ui_thread_ident = threading.get_ident() if enabled else None


@contextmanager
def sync_reads() -> Iterator[None]:
    """Within this block (calling thread only) `stale_ok` is ignored."""
    _tls.sync = getattr(_tls, "sync", 0) + 1
    try:
        yield
    finally:
        _tls.sync -= 1


_inflight: set[tuple[str, str]] = set()


def _revalidate_async(key, path_key, parse, missing, encoding) -> None:
    with _lock:
        if key in _inflight:
            return
        _inflight.add(key)

    def _run() -> None:
        try:
            with _lock:
                hit = _cache.get(key)
            _read_now(key, path_key, parse, missing, encoding, hit, time.monotonic())
        except Exception:
            with _lock:
                _cache.pop(key, None)  # next call re-reads and raises to its caller
        finally:
            with _lock:
                _inflight.discard(key)

    from . import bg_pool

    bg_pool.submit(_run)


def _read_now(key, path_key, parse, missing, encoding, hit, mono) -> Any:
    with _lock:
        started = (_epoch, _path_epoch.get(path_key, 0))
    try:
        st = os.stat(path_key)
    except FileNotFoundError:
        with _lock:
            _cache.pop(key, None)
            _last_good.pop(key, None)
        return missing
    sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    # abs(): a filesystem timestamp slightly AHEAD of time.time() (clock/FS
    # skew, seen on CI runners) is still "just written", not "old".
    recent = abs(time.time() - st.st_mtime) < _RECENT_WRITE_S
    if not recent and hit is not None and hit[0] == sig:
        with _lock:
            if started == (_epoch, _path_epoch.get(path_key, 0)):
                _cache[key] = (sig, hit[1], mono, False)
        return hit[1]
    with open(path_key, encoding=encoding) as fh:
        text = fh.read()
    value = parse(text)
    with _lock:
        if started == (_epoch, _path_epoch.get(path_key, 0)):
            if len(_cache) >= _MAX_ENTRIES:
                _cache.clear()
            _cache[key] = (sig, value, mono, recent)
            if key in _ui_keys:
                _last_good[key] = value
    return value


def invalidate(path: Path | str | None = None) -> None:
    """Drop every parser entry for one path (or everything when path is None)."""
    global _epoch
    with _lock:
        if path is None:
            _epoch += 1
            _path_epoch.clear()
            _cache.clear()
        else:
            path_key = os.fspath(path)
            if len(_path_epoch) >= _MAX_ENTRIES:
                _epoch += 1  # every in-flight read is discarded, then start over
                _path_epoch.clear()
            _path_epoch[path_key] = _path_epoch.get(path_key, 0) + 1
            for key in [key for key in _cache if key[0] == path_key]:
                _cache.pop(key, None)
