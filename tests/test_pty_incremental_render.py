"""The per-batch screen render only re-renders the rows pyte marked dirty.

It used to re-render the whole screen in Python on every PTY batch, for every
pane — the top GIL holder in py-spy samples of the prod cockpit (2026-12-01),
and time the Qt thread spent waiting for the GIL. Everything that reads the
screen (ready-state, stuck detection, drafts) depends on these rows, so the
incremental result must equal a full render after any sequence of output.
"""

from __future__ import annotations

import random

import pyte
import pytest

from agent_takkub import pty_session as ps

_TEXT = [
    "hello world",
    "แก้ไฟล์ src/app/page.tsx แล้ว",
    "กำลังทดสอบ ที่นี่ น้ำ ผู้ใช้",
    "漢字かな交じり文",
    "✅ done ⠋ Thinking… (12s)",
    "é café",
    "x" * 90,
    "  ",
]
_CTRL = [
    "\r\n",
    "\n",
    "\r",
    "\x1b[2K",
    "\x1b[K",
    "\x1b[1K",
    "\x1b[J",
    "\x1b[2J",
    "\x1b[H",
    "\x1b[A",
    "\x1b[B",
    "\x1b[5C",
    "\x1b[3D",
    "\x1b[L",
    "\x1b[2M",
    "\x1b[3P",
    "\x1b[2@",
    "\x1b[2m",
    "\x1b[0m",
    "\x1b[1;31m",
    "\x1b[S",
    "\x1b[T",
    "\x1bM",
    "\x1b[?25l",
    "\x08",
    "\t",
]


def _chunk(rng: random.Random, rows: int, cols: int) -> bytes:
    parts = []
    for _ in range(rng.randint(1, 6)):
        r = rng.random()
        if r < 0.45:
            parts.append(rng.choice(_TEXT))
        elif r < 0.8:
            parts.append(rng.choice(_CTRL))
        else:
            parts.append(f"\x1b[{rng.randint(1, rows)};{rng.randint(1, cols)}H")
    return "".join(parts).encode("utf-8")


@pytest.mark.parametrize("seed", range(12))
def test_incremental_rows_always_equal_a_full_render(seed: int) -> None:
    rng = random.Random(seed)
    rows, cols = rng.choice([(24, 80), (12, 40), (40, 120)])
    screen = ps._DimAwareScreen(cols, rows)
    stream = pyte.ByteStream(screen)
    cache = ps._safe_screen_display(screen)
    screen.dirty.clear()
    for step in range(400):
        stream.feed(_chunk(rng, rows, cols))
        ps._render_rows_incremental(screen, cache)
        assert cache == ps._safe_screen_display(screen), f"seed {seed} diverged at step {step}"


def test_a_batch_that_touches_one_row_rerenders_one_row(monkeypatch) -> None:
    screen = ps._DimAwareScreen(100, 40)
    stream = pyte.ByteStream(screen)
    for r in range(40):
        stream.feed(f"\x1b[{r + 1};1Hrow {r} with some text".encode())
    cache = ps._safe_screen_display(screen)
    screen.dirty.clear()
    rendered: list[int] = []
    real = ps._render_row
    monkeypatch.setattr(
        ps,
        "_render_row",
        lambda line, columns, skip_dim=False: rendered.append(1) or real(line, columns, skip_dim),
    )
    stream.feed(b"\x1b[40;1H\x1b[2K\xe2\xa0\x8b Thinking (3s)")
    ps._render_rows_incremental(screen, cache)
    assert len(rendered) == 1
    assert cache[39].startswith("⠋ Thinking (3s)")


def _session(cols: int = 60, rows: int = 10) -> ps.PtySession:
    s = ps.PtySession.__new__(ps.PtySession)
    s.screen = ps._DimAwareScreen(cols, rows)
    s.stream = pyte.ByteStream(s.screen)
    s._output_generation = 0
    s._display_cache_generation = -1
    s._display_lines_cache = ()
    return s


def test_session_display_follows_output_and_resize() -> None:
    s = _session()
    for i in range(150):  # crosses the periodic whole-screen re-sync
        s.stream.feed(f"\x1b[{i % 10 + 1};1Hline {i} ข้อความ".encode())
        s._output_generation += 1
        assert s._display_lines_locked() == ps._safe_screen_display(s.screen)
    s.screen.resize(6, 30)
    s._display_cache_generation = -1
    s.__dict__["_display_rows"] = None
    assert s._display_lines_locked() == ps._safe_screen_display(s.screen)
    assert len(s._display_lines_locked()) == 6


def test_a_swapped_screen_is_not_served_from_the_old_rows() -> None:
    s = _session()
    s.stream.feed(b"old screen text")
    s._output_generation += 1
    assert "old screen text" in s._display_lines_locked()[0]
    s.screen = ps._DimAwareScreen(60, 10)
    s._output_generation += 1
    assert s._display_lines_locked()[0].strip() == ""
