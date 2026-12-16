"""UsageMeter — the multi-provider usage readout that lives in the pane-tabs corner.

A small static Claude "spark" next to a compact readout for whichever tracked
provider is closest to its limit. Click (or hover for the quick summary) to
see every provider's detail in a popup card list.

Pure-leaf UI: no orchestrator/app/cli imports. The parent (LimitPanelMixin)
builds the ``ProviderUsage`` list from the usage payload(s) and calls
``set_usages()`` / ``set_offline()``; this widget only owns the drawing.

**Import constraint:** this module MUST NOT import ``app`` or ``cli``.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime

from PyQt6.QtCore import QPoint, QPointF, QRect, QSize, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPolygonF
from PyQt6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import cockpit_theme, usage_shared
from .auto_resume import CONFIRM_UTILIZATION_PCT as _AUTO_CONTINUE_HINT_PCT
from .provider_usage import ProviderUsage, split_visible

_BAR_HEIGHT = 6
_BAR_LABEL_WIDTH = 24

# Claude's brand coral — the spark's calm/default colour so the corner always
# reads as "a little Claude", not a grey system chip (cockpit_theme.METER_CLAY).
_CLAUDE_CORAL = cockpit_theme.METER_CLAY

# Display name per provider key. Unknown providers fall back to the raw key.
PROVIDER_LABELS: dict[str, str] = {
    "claude": "Claude",
    "codex": "Codex",
    "gemini": "Gemini",
    "opencode": "OpenCode",
    "cursor": "Cursor",
}

# Display label per `ProviderUsage.windows[i]["name"]` (#204's generic
# multi-window shape — codex's primary/secondary, gemini's grouped tiers,
# any future provider). `five_hour`/`seven_day` match claude's own long-
# standing short labels exactly (claude never reaches this map — see
# `_provider_body_entries`'s claude-only `raw_data["windows"]` branch — but
# the pair stays defined here too so a future caller can't silently diverge
# from what the compact chip already prints). Unknown names fall back to the
# raw key (`_window_label`) — never dropped.
WINDOW_LABELS: dict[str, str] = {
    "five_hour": "5h",
    "seven_day": "7d",
    "seven_day_sonnet": "7d Sonnet",
    "primary": "หลัก",
    "secondary": "รายสัปดาห์",
    "quota": "โควต้า",
}


def _window_label(name: str) -> str:
    return WINDOW_LABELS.get(name, name)


def _parse_window_resets_at(resets_at: str | None) -> datetime | None:
    """`ProviderUsage.windows[i]["resets_at"]` is an ISO string (or None) —
    never a `datetime` — since it crosses the same JSON-safe boundary
    `usage_to_dict()` serializes for the remote endpoint. Malformed input
    (there shouldn't be any — every writer round-trips `datetime.isoformat()`)
    degrades to no ETA rather than raising."""
    if not resets_at:
        return None
    try:
        return datetime.fromisoformat(resets_at)
    except ValueError:
        return None


def _claude_windows(u: ProviderUsage, now: datetime) -> dict:
    """#749/#750: `raw_data["windows"]` is a {name: {utilization, eta}} dict from
    LimitStore but a [{name, utilization, resets_at}] list from the shared-cache rows."""
    raw = (u.raw_data or {}).get("windows") or {}
    if isinstance(raw, dict):
        return raw
    return {
        w["name"]: {
            "utilization": w.get("utilization"),
            "eta": fmt_eta(_parse_window_resets_at(w.get("resets_at")), now),
        }
        for w in raw
        if isinstance(w, dict) and w.get("name")
    }


# Data older than 2x the (10 min) Claude poll interval is shown as stale, with its age.
_STALE_AGE_S = 1200.0
_DETAIL_POPUP_WIDTH = 380
_DETAIL_POPUP_SCREEN_MARGIN = 8


def _popup_position(
    anchor_global: QRect,
    popup_size: QSize,
    available: QRect,
    *,
    margin: int = _DETAIL_POPUP_SCREEN_MARGIN,
) -> QPoint:
    """Right-align a popup to its anchor and keep it inside the usable screen."""
    left_bound = available.x() + margin
    top_bound = available.y() + margin
    right_bound = available.x() + available.width() - margin
    bottom_bound = available.y() + available.height() - margin

    preferred_x = anchor_global.x() + anchor_global.width() - popup_size.width()
    max_x = max(left_bound, right_bound - popup_size.width())
    x = min(max(preferred_x, left_bound), max_x)

    below_y = anchor_global.y() + anchor_global.height()
    above_y = anchor_global.y() - popup_size.height()
    preferred_y = below_y if below_y + popup_size.height() <= bottom_bound else above_y
    max_y = max(top_bound, bottom_bound - popup_size.height())
    y = min(max(preferred_y, top_bound), max_y)
    return QPoint(x, y)


def fmt_eta(resets_at: datetime | None, now: datetime) -> str:
    """Compact 'time until reset', e.g. '2ชม. 14น.' or '3วัน 1ชม.'."""
    if resets_at is None:
        return ""
    if resets_at.tzinfo is None:
        resets_at = resets_at.replace(tzinfo=UTC)
    secs = (resets_at - now).total_seconds()
    if secs <= 0:
        return "now"
    mins = int(secs // 60)
    hours, mins = divmod(mins, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}วัน {hours}ชม."
    if hours:
        return f"{hours}ชม. {mins}น."
    return f"{mins}น."


def fmt_age(fetched_at: datetime | None, now: datetime) -> str:
    """Human age of a fetch, e.g. '3 นาทีที่แล้ว' or '2 เดือนที่แล้ว' (gemini's
    cache can be stale for a very long time — must stay legible that far out)."""
    if fetched_at is None:
        return ""
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=UTC)
    secs = max(0.0, (now - fetched_at).total_seconds())
    mins = int(secs // 60)
    if mins < 1:
        return "เมื่อครู่"
    hours, mins = divmod(mins, 60)
    days, hours = divmod(hours, 24)
    if days >= 30:
        return f"{days // 30} เดือนที่แล้ว"
    if days:
        return f"{days} วันที่แล้ว"
    if hours:
        return f"{hours} ชม.ที่แล้ว"
    return f"{mins} นาทีที่แล้ว"


def severity_color(pct: float | None) -> str:
    """Utilisation → chip colour. None (unknown) is deliberately NOT 0%/calm —
    it gets the neutral muted tone, never the "all clear" clay."""
    if pct is None:
        return cockpit_theme.TEXT_MUTED
    if pct >= 80:
        return cockpit_theme.STATE_ERROR_BRIGHT
    if pct >= 50:
        return cockpit_theme.METER_AMBER
    return _CLAUDE_CORAL


def _provider_body_entries(
    u: ProviderUsage, now: datetime
) -> list[tuple[str, str, str] | tuple[str, str, float, str, bool]]:
    """Per-provider detail entries for the popup card: ``("text", text, color)``
    for a plain line, or ``("bar", label, pct_used, color, stale)`` for a quota
    meter. Bar fill is always **% of quota already used** — the same number
    `severity_color()` takes and the same one Codex's/Claude's text already
    quotes ("ใช้ไป NN%") — so a card is never a bar meaning "left" next to a
    line meaning "used". Only real quota fractions (`utilization`/window
    `utilization`) get a bar; token-only providers (opencode's `spend`) and
    unsupported/loading/error providers never get a fabricated denominator."""
    if u.status == "unsupported":
        return [("text", "ไม่มีข้อมูลให้ดู (provider นี้ไม่รองรับ)", cockpit_theme.TEXT_FAINT)]
    if u.status == "loading":
        return [("text", "กำลังโหลด…", cockpit_theme.TEXT_MUTED)]
    if u.status == "error":
        # #454: `u.error` is a short, human-readable cause+fix sentence (see
        # provider_usage.classify_codex_error) — never a raw subprocess/HTTP
        # error body, so it is safe to show directly instead of the old
        # generic "ดึงข้อมูลไม่สำเร็จ". The raw text (if any) stays in
        # `u.detail`, which only ever reaches the tooltip, never this card.
        return [("text", u.error or "ดึงข้อมูลไม่สำเร็จ", cockpit_theme.STATE_ERROR_BRIGHT)]

    entries: list[tuple[str, str, str] | tuple[str, str, float, str, bool]] = []
    stale = u.status == "stale"
    claude_windows = _claude_windows(u, now) if u.provider == "claude" else None
    if claude_windows:
        for key, wlabel in (("five_hour", "5h"), ("seven_day", "7d")):
            w = claude_windows.get(key)
            if w is None:
                continue
            pct = w.get("utilization")
            text = "—" if pct is None else f"{round(pct)}%"
            eta = w.get("eta") or ""
            line = f"{wlabel}: {text}" + (f" · reset ใน {eta}" if eta else "")
            # #322: at/near the 5h window's limit, cockpit's own park→wake
            # (limit_autoresume.py) is a safety net, not the primary
            # mechanism — Claude Code 2.1.234+ auto-continues the pane's
            # own session the instant this window resets, no cockpit nudge
            # needed. Surfaced only for five_hour (the window that actually
            # blocks a pane mid-task) and only near/at the confirm threshold
            # auto-resume itself uses, so this never claims "will
            # auto-continue" for an ordinary, still-working utilization %.
            if key == "five_hour" and pct is not None and pct >= _AUTO_CONTINUE_HINT_PCT:
                line += " · pane จะทำงานต่อเอง (auto-continue)"
            color = severity_color(pct)
            if pct is not None:
                entries.append(("bar", wlabel, pct, color, stale))
            entries.append(("text", line, color))
        entries.append(("text", "ยอดรวมทั้งบัญชี ไม่ใช่ pane นี้เท่านั้น", cockpit_theme.TEXT_FAINT))
    elif u.windows:
        # #513 follow-up: every OTHER provider's multi-window snapshot
        # (codex's primary/secondary, gemini's grouped quota tiers, …) rides
        # in the generic `ProviderUsage.windows` list (#204) — claude alone
        # keeps its own dict-shaped `raw_data["windows"]` branch above
        # (unchanged, byte-for-byte) so its popup output can never drift.
        # Never drop a window this list actually carries: a missing % is
        # "—", never a fabricated 0%, and an unrecognized `name` still
        # renders under its own raw key via `_window_label`.
        for w in u.windows:
            name = w.get("name")
            if not name:
                continue
            wlabel = _window_label(name)
            pct = w.get("utilization")
            text = "—" if pct is None else f"{round(pct)}%"
            eta = fmt_eta(_parse_window_resets_at(w.get("resets_at")), now)
            line = f"{wlabel}: {text}" + (f" · reset ใน {eta}" if eta else "")
            color = severity_color(pct)
            if pct is not None:
                entries.append(("bar", wlabel, pct, color, stale))
            entries.append(("text", line, color))
    elif u.utilization is not None:
        pct_used = round(u.utilization)
        pct_left = max(0, round(100 - u.utilization))
        eta = fmt_eta(u.resets_at, now)
        line = f"เหลือ {pct_left}% (ใช้ไป {pct_used}%)"
        if eta:
            line += f" · reset ใน {eta}"
        color = severity_color(u.utilization)
        entries.append(("bar", "", u.utilization, color, stale))
        entries.append(("text", line, color))
    elif u.spend:
        bits = []
        input_tok = u.spend.get("input_tokens") or 0
        output_tok = u.spend.get("output_tokens") or 0
        total_tok = input_tok + output_tok
        if total_tok:
            bits.append(f"ใช้ไปแล้ว {total_tok:,} tokens")
        cost_usd = u.spend.get("cost_usd")
        if cost_usd:
            bits.append(f"${cost_usd:.2f}")
        if bits:
            # No quota denominator exists for a self-tallied token count — a
            # bar here would fabricate a "% full" that doesn't exist. Number
            # only, per contract (see docstring + provider_usage.py's own
            # "never blended into a utilization meter" rule).
            entries.append(("text", " · ".join(bits) + " (ไม่ใช่โควต้า)", cockpit_theme.TEXT_MUTED))
        else:
            entries.append(("text", "ไม่มีข้อมูลให้ดู", cockpit_theme.TEXT_FAINT))
    else:
        if stale and u.fetched_at:
            entries.append(("text", "ข้อมูลโควต้าหมดอายุ", cockpit_theme.TEXT_FAINT))
        else:
            entries.append(("text", "ไม่มีข้อมูลให้ดู", cockpit_theme.TEXT_FAINT))

    age = fmt_age(u.fetched_at, now)
    stale_enough = (
        u.fetched_at is not None and (now - _aware(u.fetched_at)).total_seconds() > _STALE_AGE_S
    )
    if age and (stale or stale_enough):
        entries.append(("text", f"ข้อมูลเมื่อ {age}", cockpit_theme.TEXT_FAINT))
    # Some channels cannot refresh themselves at all — gemini reads a cache
    # only the Antigravity desktop app writes, so "stale" there is permanent
    # until the user opens that app, not a poll that hasn't landed yet. Every
    # line above reads as "an update is on its way", which is the opposite of
    # the truth, so a stale snapshot carrying its adapter's own hint gets to
    # say why. `status == "error"` returned earlier, so this only ever renders
    # a hint attached to a stale (still-usable) snapshot.
    if stale and u.error:
        entries.append(("text", u.error, cockpit_theme.TEXT_FAINT))
    return entries


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class _Spark(QWidget):
    """A 4-point Claude sparkle — static (drawn once, no animation).

    Drawn with QPainter (no image asset → scales crisply at any DPI and never
    ships a binary). Deliberately still: an animated pulse in the corner of the
    eye is distracting, so the mark just sits calmly and re-tints by usage.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(18, 18)
        self._color = QColor(_CLAUDE_CORAL)

    def set_color(self, color: str) -> None:
        c = QColor(color)
        if c != self._color:
            self._color = c
            self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self.width() / 2, self.height() / 2
        r = self.width() / 2 - 1
        inner = r * 0.34  # waist of the sparkle → concave 4-point star

        # 8 vertices: outer tip, inner waist, outer tip, … around the circle.
        pts = []
        for i in range(8):
            ang = math.pi / 2 * (i / 2)  # 0, 45, 90, … degrees in radians
            rad = r if i % 2 == 0 else inner
            pts.append(
                (cx + rad * math.cos(ang - math.pi / 2), cy + rad * math.sin(ang - math.pi / 2))
            )
        poly = QPolygonF([QPointF(x, y) for x, y in pts])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(self._color))
        p.drawPolygon(poly)
        p.end()


class _UsageBar(QWidget):
    """Thin quota meter — fill = % of quota already used, same convention as
    ``severity_color()``'s input and the sibling text line's "ใช้ไป NN%".

    ``stale=True`` swaps the flat fill for a diagonal hatch instead of a
    reduced-alpha flat fill: a dimmed-but-still-solid green bar next to
    "ข้อมูลเมื่อ 5 เดือนที่แล้ว" would still read as "confirmed mostly free"
    at a glance, which is exactly the false all-clear the task calls out.
    """

    def __init__(
        self, pct_used: float, color: str, *, stale: bool = False, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._pct = max(0.0, min(100.0, pct_used))
        self._color = QColor(color)
        self._stale = stale
        self.setFixedHeight(_BAR_HEIGHT)
        self.setMinimumWidth(60)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect()
        radius = r.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor(cockpit_theme.GROUND_SELECT)))
        p.drawRoundedRect(r, radius, radius)

        fill_w = round(r.width() * self._pct / 100)
        if fill_w > 0:
            fill_rect = QRect(r.x(), r.y(), fill_w, r.height())
            if self._stale:
                p.setBrush(QBrush(self._color, Qt.BrushStyle.BDiagPattern))
            else:
                p.setBrush(QBrush(self._color))
            p.drawRoundedRect(fill_rect, radius, radius)
        p.end()


_WINDOW_LABEL_WIDTH = 64
_LONG_LABEL_CHARS = 12


def _build_bar_row(
    label: str, pct_used: float, color: str, stale: bool, parent: QWidget, pct_text: str = ""
) -> QWidget:
    """``[label] [====bar====] [NN%]`` — one line per quota window. A long
    label (gemini's model-group names) goes on its own line above the bar
    instead of squeezing it."""
    if len(label) > _LONG_LABEL_CHARS:
        box = QWidget(parent)
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 2, 0, 0)
        v.setSpacing(2)
        tag = QLabel(label, box)
        tag.setWordWrap(True)
        tag.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED}; font-size:11px; font-weight:600;")
        v.addWidget(tag)
        v.addWidget(_build_bar_row("", pct_used, color, stale, box, pct_text))
        return box
    row = QWidget(parent)
    lay = QHBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    if label:
        tag = QLabel(label, row)
        # One fixed column per zone so every bar starts at the same x
        # ("5h", "หลัก", "รายสัปดาห์" all line up).
        tag.setMinimumWidth(max(_BAR_LABEL_WIDTH, _WINDOW_LABEL_WIDTH))
        tag.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED}; font-size:11px; font-weight:600;")
        lay.addWidget(tag)
    lay.addWidget(_UsageBar(pct_used, color, stale=stale, parent=row), 1)
    if pct_text:
        pct = QLabel(pct_text, row)
        pct.setMinimumWidth(34)
        pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pct.setStyleSheet(f"color:{color}; font-size:11px; font-weight:600;")
        lay.addWidget(pct)
    return row


def body_rows(u: ProviderUsage, now: datetime) -> list[tuple]:
    """`_provider_body_entries` with each bar and the text line that restates it
    (``"หลัก: 79% · reset ใน 3ชม."``) collapsed into one row — the old card
    printed every window's label and % twice. Rows are
    ``("bar", label, pct_used, color, stale, pct_text, tail)`` or
    ``("text", text, color)``; shared by the Qt popup and the web chrome."""
    entries = _provider_body_entries(u, now)
    rows: list[tuple] = []
    i = 0
    while i < len(entries):
        entry = entries[i]
        if entry[0] == "bar":
            _, bar_label, pct_used, color, stale = entry
            nxt = entries[i + 1] if i + 1 < len(entries) else None
            prefix = f"{bar_label}: "
            if bar_label and nxt is not None and nxt[0] == "text" and nxt[1].startswith(prefix):
                pct_text, _, tail = nxt[1][len(prefix) :].partition(" · ")
                rows.append(("bar", bar_label, pct_used, color, stale, pct_text, tail))
                i += 2
                continue
            rows.append(("bar", bar_label, pct_used, color, stale, "", ""))
        else:
            rows.append(entry)
        i += 1
    return rows


def _add_body(lay: QVBoxLayout, u: ProviderUsage, now: datetime, parent: QWidget) -> None:
    """Render `body_rows` compactly: bar row with the % on the right, plus a
    faint line for the reset/hint tail only."""
    for row in body_rows(u, now):
        if row[0] != "bar":
            _, text, color = row
            line = QLabel(text, parent)
            line.setWordWrap(True)
            line.setStyleSheet(f"color:{color}; font-size:11px;")
            lay.addWidget(line)
            continue
        _, bar_label, pct_used, color, stale, pct_text, tail = row
        lay.addWidget(_build_bar_row(bar_label, pct_used, color, stale, parent, pct_text))
        if tail:
            sub = QLabel(tail, parent)
            sub.setWordWrap(True)
            # Under the bar's start: past the label column, or flush
            # left when a long label sits on its own line.
            indent = (
                0
                if len(bar_label) > _LONG_LABEL_CHARS
                else max(_BAR_LABEL_WIDTH, _WINDOW_LABEL_WIDTH) + 8
            )
            sub.setContentsMargins(indent, 0, 0, 2)
            sub.setStyleSheet(f"color:{cockpit_theme.TEXT_FAINT}; font-size:10px;")
            lay.addWidget(sub)


def popup_model(usages: list[ProviderUsage], now: datetime) -> dict:
    """Everything the detail popup shows, as plain data (web chrome)."""
    usages, hidden = split_visible(usages)
    zones = []
    for provider, rows in _group_by_provider(usages):
        single = len(rows) == 1 and not rows[0].account
        if single:
            side = rows[0].plan or ""
        else:
            side = f"{len(rows)} บัญชี" if len(rows) > 1 else ""
        accounts = [
            {
                "who": "" if single else " · ".join(b for b in (u.account, u.plan) if b),
                "rows": body_rows(u, now),
            }
            for u in rows
        ]
        zones.append(
            {"title": PROVIDER_LABELS.get(provider, provider), "side": side, "accounts": accounts}
        )
    enabled = usage_shared.auto_fetch_enabled()
    status = autofetch_status_line(usages, now, enabled)
    if hidden:
        names = ", ".join(PROVIDER_LABELS.get(p, p) for p in hidden)
        status = " · ".join(b for b in (status, f"ซ่อน {names} (ปิดไว้หรือไม่มีข้อมูลโควตา)") if b)
    return {"zones": zones, "auto": enabled, "status": status}


def _group_by_provider(usages: list[ProviderUsage]) -> list[tuple[str, list[ProviderUsage]]]:
    """Zones in first-seen provider order, every account of a provider
    together (the old status/% sort scattered two Codex accounts apart)."""
    zones: dict[str, list[ProviderUsage]] = {}
    for u in usages:
        zones.setdefault(u.provider, []).append(u)
    return list(zones.items())


def _build_provider_zone(provider: str, rows: list[ProviderUsage], now: datetime) -> QWidget:
    """One bordered zone per provider: name (+ account count) on top, then a
    block per account — email · plan, its bars — split by hairlines."""
    card = QFrame()
    card.setObjectName("usageProviderCard")
    card.setStyleSheet(
        f"QFrame#usageProviderCard {{"
        f" background: {cockpit_theme.GROUND_PANEL};"
        f" border: 1px solid {cockpit_theme.BORDER_HAIRLINE};"
        f" border-radius: {cockpit_theme.RADIUS_SM}px; }}"
    )
    lay = QVBoxLayout(card)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(3)

    head = QWidget(card)
    head_lay = QHBoxLayout(head)
    head_lay.setContentsMargins(0, 0, 0, 2)
    title = QLabel(PROVIDER_LABELS.get(provider, provider), head)
    title.setStyleSheet(f"color:{cockpit_theme.TEXT_PRIMARY}; font-size:13px; font-weight:700;")
    head_lay.addWidget(title)
    head_lay.addStretch(1)
    single = len(rows) == 1 and not rows[0].account
    side = rows[0].plan if single else (f"{len(rows)} บัญชี" if len(rows) > 1 else "")
    if side:
        side_lbl = QLabel(side, head)
        side_lbl.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED}; font-size:11px;")
        head_lay.addWidget(side_lbl)
    lay.addWidget(head)

    for idx, u in enumerate(rows):
        if idx:
            rule = QFrame(card)
            rule.setFixedHeight(1)
            rule.setStyleSheet(f"background:{cockpit_theme.BORDER_HAIRLINE}; border:none;")
            lay.addSpacing(3)
            lay.addWidget(rule)
            lay.addSpacing(3)
        if not single and (u.account or u.plan):
            who = " · ".join(b for b in (u.account, u.plan) if b)
            acct = QLabel(who, card)
            acct.setWordWrap(True)
            acct.setStyleSheet(
                f"color:{cockpit_theme.TEXT_PRIMARY}; font-size:11px; font-weight:600;"
            )
            lay.addWidget(acct)
        _add_body(lay, u, now, card)

    return card


def autofetch_status_line(usages: list[ProviderUsage], now: datetime, enabled: bool) -> str:
    """'อัปเดตล่าสุด X · ดึงอัตโนมัติปิดอยู่' footer text (empty when nothing to say)."""
    stamps = [_aware(u.fetched_at) for u in usages if u.fetched_at is not None]
    parts = []
    if stamps:
        parts.append(f"อัปเดตล่าสุด {fmt_age(max(stamps), now)}")
    if not enabled:
        parts.append("ดึงอัตโนมัติปิดอยู่")
    return " · ".join(parts)


def _build_autofetch_footer(usages: list[ProviderUsage], now: datetime, parent: QWidget) -> QWidget:
    """Switch for THIS instance's quota polling + freshness of what is shown."""
    box = QWidget(parent)
    lay = QVBoxLayout(box)
    lay.setContentsMargins(2, 2, 2, 0)
    lay.setSpacing(2)
    enabled = usage_shared.auto_fetch_enabled()
    check = QCheckBox("ดึงข้อมูลโควตาอัตโนมัติ", box)
    check.setChecked(enabled)
    check.setStyleSheet(f"color:{cockpit_theme.TEXT_PRIMARY}; font-size:11px;")
    status = QLabel(autofetch_status_line(usages, now, enabled), box)
    status.setWordWrap(True)
    status.setStyleSheet(f"color:{cockpit_theme.TEXT_FAINT}; font-size:10px;")

    def _toggled(on: bool) -> None:
        usage_shared.set_auto_fetch_enabled(on)
        status.setText(autofetch_status_line(usages, datetime.now(tz=UTC), on))

    check.toggled.connect(_toggled)
    lay.addWidget(check)
    lay.addWidget(status)
    return box


class _ProviderDetailPopup(QWidget):
    """Frameless auto-dismissing popup listing every tracked provider.

    ``Qt.WindowType.Popup`` grabs the mouse and closes itself on the first
    click outside, so no explicit focus-out wiring is needed.
    """

    def __init__(self, usages: list[ProviderUsage], anchor: QWidget) -> None:
        super().__init__(anchor.window(), Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        now = datetime.now(tz=UTC)
        usages, _hidden = split_visible(usages)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(self)
        frame.setObjectName("usagePopupFrame")
        frame.setStyleSheet(
            f"QFrame#usagePopupFrame {{"
            f" background: {cockpit_theme.GROUND_WINDOW};"
            f" border: 1px solid {cockpit_theme.BORDER_HAIRLINE};"
            f" border-radius: {cockpit_theme.RADIUS_MD}px; }}"
        )
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(12, 12, 12, 12)
        inner.setSpacing(8)
        for provider, rows in _group_by_provider(usages):
            inner.addWidget(_build_provider_zone(provider, rows, now))
        inner.addWidget(_build_autofetch_footer(usages, now, frame))
        outer.addWidget(frame)
        self.adjustSize()


class UsageMeter(QWidget):
    """Spark + compact multi-provider readout, mounted in the active tab's corner.

    Header shows only the provider closest to its limit (plus a '+N' count of
    other tracked providers) so the corner never gets cluttered by 6 chips —
    unsupported providers never appear here, only in the click-through popup.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(5)
        self._spark = _Spark(self)
        self._label = QLabel("—", self)
        self._label.setStyleSheet(f"QLabel {{ color:{cockpit_theme.TEXT_MUTED}; font-size:11px; }}")
        lay.addWidget(self._spark)
        lay.addWidget(self._label)
        self._usages: list[ProviderUsage] = []
        self.chip: tuple[str, str] = ("—", cockpit_theme.TEXT_MUTED)

    def usages(self) -> list[ProviderUsage]:
        return list(self._usages)

    def set_usages(
        self, usages: list[ProviderUsage], *, primary_provider: str | None = None
    ) -> None:
        """Show usage with the active Lead provider in the compact header.

        Older callers may omit ``primary_provider`` and retain the original
        worst-utilisation selection.  The popup always keeps every provider.
        """
        self._usages = list(usages)
        now = datetime.now(tz=UTC)
        primary = next((u for u in usages if u.provider == (primary_provider or "").lower()), None)
        candidates = [
            u for u in usages if u.status in ("active", "stale") and u.utilization is not None
        ]
        if primary is not None:
            leading = primary
            label = PROVIDER_LABELS.get(leading.provider, leading.provider)
            # Claude tracks two rolling windows (5h + 7d); `leading.utilization`
            # is max(known_utils) across both (see limit_panel._claude_provider_usage),
            # which can silently surface the 7-day % here instead of the 5-hour
            # one users actually watch during a session. Pull the 5h window
            # directly so the compact chip always matches the old pre-multi-
            # provider format: countdown + percent for the window that matters.
            five_hour_pct: float | None = None
            five_hour_eta = ""
            if leading.provider == "claude":
                five_hour = _claude_windows(leading, now).get("five_hour") or {}
                five_hour_pct = five_hour.get("utilization")
                five_hour_eta = five_hour.get("eta") or ""
            if five_hour_pct is not None:
                text = f"{label} {round(five_hour_pct)}%"
                if five_hour_eta:
                    text += f" · {five_hour_eta}"
                color = severity_color(five_hour_pct)
            elif leading.utilization is not None:
                text = f"{label} {round(leading.utilization)}%"
                color = severity_color(leading.utilization)
            elif leading.status == "loading":
                text, color = f"{label} …", cockpit_theme.TEXT_MUTED
            elif leading.status == "error":
                text, color = f"{label} !", cockpit_theme.STATE_ERROR_BRIGHT
            elif leading.spend:
                spend = leading.spend or {}
                total_tok = (spend.get("input_tokens") or 0) + (spend.get("output_tokens") or 0)
                text, color = f"{label} {total_tok:,} tok", cockpit_theme.TEXT_MUTED
            else:
                text, color = f"{label} —", cockpit_theme.TEXT_FAINT
            if leading.status == "stale":
                text += " ⏳"
                color = cockpit_theme.TEXT_MUTED
            extra = sum(
                1 for u in usages if u is not leading and u.status in ("active", "stale", "loading")
            )
            if extra:
                text += f" +{extra}"
        elif candidates:
            leading = max(candidates, key=lambda u: u.utilization)
            label = PROVIDER_LABELS.get(leading.provider, leading.provider)
            text = f"{label} {round(leading.utilization)}%"
            color = (
                cockpit_theme.TEXT_MUTED
                if leading.status == "stale"
                else severity_color(leading.utilization)
            )
            if leading.status == "stale":
                text += " ⏳"
            extra = sum(
                1 for u in usages if u is not leading and u.status in ("active", "stale", "loading")
            )
            if extra:
                text += f" +{extra}"
        else:
            token_only = next(
                (u for u in usages if u.status == "active" and u.spend),
                None,
            )
            if token_only:
                label = PROVIDER_LABELS.get(token_only.provider, token_only.provider)
                spend = token_only.spend or {}
                total_tok = (spend.get("input_tokens") or 0) + (spend.get("output_tokens") or 0)
                text = f"{label} {total_tok:,} tok"
                color = cockpit_theme.TEXT_MUTED
            else:
                text, color = "usage —", cockpit_theme.TEXT_FAINT

        self.chip = (text, color)
        self._spark.set_color(color)
        self._label.setText(text)
        self._label.setStyleSheet(f"QLabel {{ color:{color}; font-size:11px; }}")
        self.setToolTip(self._quick_tooltip(now))

    def _quick_tooltip(self, now: datetime) -> str:
        lines = ["คลิกเพื่อดูรายละเอียดแต่ละ provider"]
        if not usage_shared.auto_fetch_enabled():
            lines.append("ดึงอัตโนมัติปิดอยู่ — แสดงข้อมูลจากแคชร่วม")
        for u in self._usages:
            if u.status == "unsupported":
                continue
            label = PROVIDER_LABELS.get(u.provider, u.provider)
            if u.account:
                label += f" · {u.account}"
            if u.utilization is not None:
                lines.append(f"{label}: เหลือ {max(0, round(100 - u.utilization))}%")
            elif u.status == "loading":
                lines.append(f"{label}: กำลังโหลด…")
            elif u.status == "error":
                lines.append(f"{label}: {u.error or 'ดึงข้อมูลไม่สำเร็จ'}")
                if u.detail:
                    lines.append(f"  {u.detail}")
            elif u.spend:
                total_tok = (u.spend.get("input_tokens") or 0) + (u.spend.get("output_tokens") or 0)
                lines.append(f"{label}: ใช้ไป {total_tok:,} tok (ไม่ใช่โควต้า)")
            else:
                lines.append(f"{label}: ไม่มีข้อมูล")
        return "\n".join(lines)

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.MouseButton.LeftButton and self._usages:
            popup = _ProviderDetailPopup(self._usages, self)
            screen = self.screen()
            available = screen.availableGeometry()
            popup.setFixedWidth(
                max(
                    1, min(_DETAIL_POPUP_WIDTH, available.width() - 2 * _DETAIL_POPUP_SCREEN_MARGIN)
                )
            )
            popup.adjustSize()
            anchor_global = QRect(self.mapToGlobal(self.rect().topLeft()), self.size())
            popup.move(_popup_position(anchor_global, popup.size(), available))
            self._detail_popup = popup
            popup.show()
        super().mousePressEvent(ev)

    def set_offline(self) -> None:
        """Dim state when usage is unavailable (offline / not logged in)."""
        self._usages = []
        self.chip = ("—", cockpit_theme.TEXT_FAINT)
        self._spark.set_color(cockpit_theme.TEXT_FAINT)
        self._label.setText("—")
        self._label.setStyleSheet(f"QLabel {{ color:{cockpit_theme.TEXT_FAINT}; font-size:11px; }}")
