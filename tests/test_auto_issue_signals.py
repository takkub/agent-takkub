"""#297: auto-file cockpit issues from runtime signals, not just from crashes.

The bar these tests defend is "would a human have opened an issue about this".
Too low and the tracker fills with normal operation; too high and the feature
is decorative. The thresholds are stated against measured field data, so the
tests below use the same real numbers: the pre-fix #291 window (1,448 stalls /
6h, worst 21s) must fire, and the post-fix window (13 stalls / 1h, worst 3.3s)
must stay silent.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from agent_takkub import auto_issue_signals as sig


def _log(path: Path, records: list[dict]) -> Path:
    body = "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
    path.write_text(body + "\n" if body else "", encoding="utf-8")
    return path


def _stalls(now: datetime, count: int, duration_ms: int) -> list[dict]:
    return [
        {
            "ts": (now - timedelta(minutes=i % 300)).isoformat(),
            "event": "main_thread_stall",
            "duration_ms": duration_ms,
            "active_panes": 1,
        }
        for i in range(count)
    ]


class TestThresholds:
    def test_pre_fix_291_window_fires(self, tmp_path: Path) -> None:
        """The window that produced #291 by hand must produce it automatically."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(tmp_path / "events.log", _stalls(now, 60, 21000))
        hits = sig.scan_for_signals(log, now=now)
        assert [h.rule.key for h in hits] == ["main_thread_stall_severe"]
        assert hits[0].worst == 21000

    def test_post_fix_window_stays_silent(self, tmp_path: Path) -> None:
        """13 short stalls in an hour is a busy machine, not a defect."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(tmp_path / "events.log", _stalls(now, 13, 3300))
        assert sig.scan_for_signals(log, now=now) == []

    def test_many_short_stalls_alone_do_not_fire(self, tmp_path: Path) -> None:
        """Count alone must not be enough — the duration bar exists so a noisy
        but harmless machine never files a bug."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(tmp_path / "events.log", _stalls(now, 500, 900))
        assert sig.scan_for_signals(log, now=now) == []

    def test_one_long_stall_fires(self, tmp_path: Path) -> None:
        """#871: 2.2.17's single 16.2 s stall sat far below the count bar and
        stayed silent — one stall that long is user-visible on its own."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(tmp_path / "events.log", _stalls(now, 1, 16234) + _stalls(now, 12, 2500))
        hits = sig.scan_for_signals(log, now=now)
        assert [h.rule.key for h in hits] == ["main_thread_stall_long"]

    def test_long_stall_includes_worker_locations_without_thread_names(
        self, tmp_path: Path
    ) -> None:
        now = datetime(2026, 12, 13, 19, 2)
        rec = _stalls(now, 1, 12311)[0] | {
            "stack": ["agent_takkub/app.py:main:1576"],
            "busy_threads": [
                "private thread label: pathlib.py:stat:19 < agent_takkub/cached_read.py:read:42"
            ],
        }
        [hit] = sig.scan_for_signals(_log(tmp_path / "events.log", [rec]), now=now)
        _, body = sig.build_issue(hit)
        assert "worker snapshots: cached_read.py:read:42" in body
        assert "private thread label" not in body

    def test_long_whole_process_pause_does_not_fire(self, tmp_path: Path) -> None:
        """A pause the watchdog slept through too is the machine, not us."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        rec = _stalls(now, 1, 16234)[0] | {"whole_process": True}
        log = _log(tmp_path / "events.log", [rec])
        assert sig.scan_for_signals(log, now=now) == []

    def test_stall_amid_whole_process_pauses_does_not_fire(self, tmp_path: Path) -> None:
        """#946: prod 2026-10-27 11:15:35 — an 11.5 s stall reading a tiny
        json, 23 s after a 27.7 s whole-process pause; the sleep-gap marker
        only came 108 s later, after the scan had filed the issue. A
        neighbouring whole-process stall is the same machine-wide pause."""
        now = datetime(2026, 10, 27, 11, 16, 0)
        pause = {
            "ts": datetime(2026, 10, 27, 11, 15, 12).isoformat(),
            "event": "main_thread_stall",
            "duration_ms": 27687,
            "watchdog_gap_ms": 7437,
            "whole_process": True,
        }
        stall = {
            "ts": datetime(2026, 10, 27, 11, 15, 35).isoformat(),
            "event": "main_thread_stall",
            "duration_ms": 11563,
            "watchdog_gap_ms": 812,
            "stack": ["agent_takkub/cached_read.py:read_cached:99"],
        }
        log = _log(tmp_path / "events.log", [pause, stall])
        assert sig.scan_for_signals(log, now=now) == []
        _log(log, [stall])  # the same stall on its own is still a real hang
        assert [h.rule.key for h in sig.scan_for_signals(log, now=now)] == [
            "main_thread_stall_long"
        ]

    def test_stall_next_to_sleep_gap_marker_does_not_fire(self, tmp_path: Path) -> None:
        """#884-#887: prod 2026-10-16 14:38:03 logged a 26 s stall (stack:
        pathlib.stat) 31 s after the orchestrator absorbed an 80 s clock
        jump — the machine was paused, not the Qt thread. Both stall rules
        must skip it; the same stall without a marker nearby still fires."""
        now = datetime(2026, 10, 16, 14, 40, 0)
        stall = {
            "ts": datetime(2026, 10, 16, 14, 38, 3).isoformat(),
            "event": "main_thread_stall",
            "duration_ms": 25984,
            "watchdog_gap_ms": 18203,
            "stack": ["pathlib.py:stat:1013"],
        }
        marker = {
            "ts": datetime(2026, 10, 16, 14, 37, 32).isoformat(),
            "event": "watchdog_clock_sleep_gap_absorbed",
            "gap_s": 80,
        }
        log = _log(tmp_path / "events.log", [marker, stall])
        assert sig.scan_for_signals(log, now=now) == []
        severe_burst = [
            stall | {"ts": (now - timedelta(seconds=90 - i)).isoformat()} for i in range(45)
        ]
        _log(log, [marker, *severe_burst])
        assert sig.scan_for_signals(log, now=now) == []

        # No marker nearby, but the watchdog itself overslept 18 s — a record
        # written before app.py tagged such gaps `whole_process` (prod 10-16
        # 13:10–13:33: ten stalls like this, gaps 2.6–23 s, zero markers).
        _log(log, [stall])
        assert sig.scan_for_signals(log, now=now) == []

        # A genuine main-thread stall: watchdog on time, no marker → fires.
        _log(log, [stall | {"watchdog_gap_ms": 32}])
        assert [h.rule.key for h in sig.scan_for_signals(log, now=now)] == [
            "main_thread_stall_long"
        ]

    def test_repeated_watchdog_respawn_fires(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=m)).isoformat(),
                    "event": "stuck_pane_recover",
                    "role": "qa",
                }
                for m in (5, 30, 90)
            ],
        )
        hits = sig.scan_for_signals(log, now=now)
        assert [h.rule.key for h in hits] == ["stuck_pane_recover"]
        assert hits[0].count == 3

    def test_two_respawns_are_below_the_bar(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [
                {"ts": (now - timedelta(minutes=m)).isoformat(), "event": "stuck_pane_recover"}
                for m in (5, 30)
            ],
        )
        assert sig.scan_for_signals(log, now=now) == []

    def test_events_older_than_the_window_do_not_count(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [
                {"ts": (now - timedelta(hours=20)).isoformat(), "event": "stuck_pane_recover"}
                for _ in range(10)
            ],
        )
        assert sig.scan_for_signals(log, now=now) == []

    def test_normal_traffic_is_silent(self, tmp_path: Path) -> None:
        """A busy but healthy day must never file anything."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        records = []
        for i in range(400):
            for name in ("assign", "done", "send", "task_delivery_accepted", "close"):
                records.append(
                    {"ts": (now - timedelta(minutes=i % 300)).isoformat(), "event": name}
                )
        log = _log(tmp_path / "events.log", records)
        assert sig.scan_for_signals(log, now=now) == []

    def test_missing_log_is_silent(self, tmp_path: Path) -> None:
        assert sig.scan_for_signals(tmp_path / "nope.log") == []

    def test_corrupt_lines_do_not_abort(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = tmp_path / "events.log"
        good = "\n".join(
            json.dumps(
                {"ts": (now - timedelta(minutes=m)).isoformat(), "event": "stuck_pane_recover"}
            )
            for m in (1, 20, 40)  # >15 min apart: three chains (#427), not one
        )
        log.write_text("garbage\n" + good + "\n", encoding="utf-8")
        assert [h.rule.key for h in sig.scan_for_signals(log, now=now)] == ["stuck_pane_recover"]


class TestIssueBody:
    def test_body_carries_counts_not_payloads(self, tmp_path: Path) -> None:
        """The report leaves the user's machine, so it must contain the shape
        of the problem and nothing from the events themselves."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=m)).isoformat(),
                    "event": "stuck_pane_recover",
                    "role": role,
                    "cwd": "C:/Users/secret/project",
                    "note": "do not leak me",
                }
                for m, role in ((1, "qa"), (2, "devops"), (3, "reviewer"))  # 3 panes = 3 chains
            ],
        )
        hit = sig.scan_for_signals(log, now=now)[0]
        title, body = sig.build_issue(hit)
        assert "stuck_pane_recover" in title
        assert "×3" in title
        assert "do not leak me" not in body
        assert "C:/Users/secret" not in body
        assert "เกณฑ์" in body

    def test_body_carries_hostname_and_pid(self, tmp_path: Path) -> None:
        """#531: a repeat incident must be traceable back to its origin
        machine without cross-referencing which machine's events.log the
        window even belongs to."""
        import os
        import socket

        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=m)).isoformat(),
                    "event": "stuck_pane_recover",
                    "role": role,
                }
                for m, role in ((1, "qa"), (2, "devops"), (3, "reviewer"))
            ],
        )
        hit = sig.scan_for_signals(log, now=now)[0]
        _title, body = sig.build_issue(hit)
        assert f"hostname: {socket.gethostname()}" in body
        assert f"pid: {os.getpid()}" in body


class TestEnableSwitch:
    def test_default_is_on(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.SETTINGS_HOME", tmp_path)
        monkeypatch.delenv("TAKKUB_AUTO_ISSUE", raising=False)
        assert sig.auto_issue_enabled() is True

    def test_toggle_persists(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.SETTINGS_HOME", tmp_path)
        monkeypatch.delenv("TAKKUB_AUTO_ISSUE", raising=False)
        sig.set_auto_issue_enabled(False)
        assert sig.auto_issue_enabled() is False
        sig.set_auto_issue_enabled(True)
        assert sig.auto_issue_enabled() is True

    def test_env_can_force_off(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.SETTINGS_HOME", tmp_path)
        sig.set_auto_issue_enabled(True)
        monkeypatch.setenv("TAKKUB_AUTO_ISSUE", "0")
        assert sig.auto_issue_enabled() is False

    def test_corrupt_flag_file_defaults_to_on(self, tmp_path, monkeypatch) -> None:
        """A broken settings file must not silently disable reporting."""
        monkeypatch.setattr("agent_takkub.config.SETTINGS_HOME", tmp_path)
        monkeypatch.delenv("TAKKUB_AUTO_ISSUE", raising=False)
        (tmp_path / "auto-issue.json").write_text("{not json", encoding="utf-8")
        assert sig.auto_issue_enabled() is True

    def test_disabled_means_no_scan(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.SETTINGS_HOME", tmp_path)
        monkeypatch.setenv("TAKKUB_AUTO_ISSUE", "off")
        now = datetime(2026, 8, 18, 12, 0, 0)
        _log(tmp_path / "events.log", _stalls(now, 60, 21000))
        assert sig.run_scan_once(tmp_path / "events.log") == []


class TestSharedRateCap:
    def test_signals_share_the_crash_reporter_cap(self, monkeypatch) -> None:
        """Two independently-capped channels would let a bad hour file twice
        the intended maximum, each believing it obeyed the cap."""
        from agent_takkub import auto_issue_capture

        calls: list[str] = []
        monkeypatch.setattr(
            auto_issue_capture, "reserve_signature", lambda s: calls.append(s) or False
        )
        monkeypatch.setattr(auto_issue_capture, "_auto_issue_suppressed", lambda: False)
        monkeypatch.setattr(sig, "auto_issue_enabled", lambda: True)

        hit = sig.SignalHit(sig.RULES[0], 3, 0.0, [])
        sig.file_signal_issue(hit)

        assert calls == [f"signal:{sig.RULES[0].key}"]

    def test_suppressed_process_files_nothing(self, monkeypatch) -> None:
        from agent_takkub import auto_issue_capture

        monkeypatch.setattr(auto_issue_capture, "_auto_issue_suppressed", lambda: True)
        called: list[str] = []
        monkeypatch.setattr(
            auto_issue_capture, "reserve_signature", lambda s: called.append(s) or True
        )
        sig.file_signal_issue(sig.SignalHit(sig.RULES[0], 3, 0.0, []))
        assert called == []


def _delivery_failures(now: datetime, count: int, reason: str | None) -> list[dict]:
    return [
        {
            "ts": (now - timedelta(minutes=i * 5)).isoformat(),
            "event": "task_delivery_failed",
            "role": "backend",
            **({"reason": reason} if reason else {}),
        }
        for i in range(count)
    ]


class TestDeliveryFailureReasons:
    """#331 was filed over four ordinary `takkub done --failed` reports.
    `task_delivery_failed` is emitted for outcomes that are nothing alike —
    the task never reaching the pane (a real defect), a pane being closed with
    a delivery on the books (routine), and a teammate reporting the task
    failed (routine, and the delivery worked). Only the first is a bug."""

    def test_agent_reported_failures_never_file_an_issue(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 21, 12, 0, 0)
        log = _log(tmp_path / "events.log", _delivery_failures(now, 8, "agent_reported_failed"))
        assert sig.scan_for_signals(log, now=now) == []

    def test_pane_close_failures_never_file_an_issue(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 21, 12, 0, 0)
        log = _log(tmp_path / "events.log", _delivery_failures(now, 8, "pane_closed"))
        assert sig.scan_for_signals(log, now=now) == []

    def test_session_replaced_failures_never_file_an_issue(self, tmp_path: Path) -> None:
        """#963: a respawn/restart swapping the session mid-delivery is the
        pane_closed shape — the replacing path owns the task."""
        now = datetime(2026, 8, 21, 12, 0, 0)
        log = _log(tmp_path / "events.log", _delivery_failures(now, 8, "session_replaced"))
        assert sig.scan_for_signals(log, now=now) == []

    def test_real_delivery_failures_still_fire(self, tmp_path: Path) -> None:
        """The rule must not be neutered — a task that genuinely never reached
        the pane is exactly what this signal is for."""
        now = datetime(2026, 8, 21, 12, 0, 0)
        log = _log(tmp_path / "events.log", _delivery_failures(now, 4, "writer_queue_full"))
        hits = sig.scan_for_signals(log, now=now)
        assert [h.rule.key for h in hits] == ["task_delivery_failed"]
        assert hits[0].count == 4

    def test_routine_reasons_do_not_pad_the_count_of_real_ones(self, tmp_path: Path) -> None:
        """Mixed window: two real failures (below the bar of 3) alongside a
        pile of routine ones must stay silent, not be pushed over by them."""
        now = datetime(2026, 8, 21, 12, 0, 0)
        records = _delivery_failures(now, 2, "writer_queue_full") + _delivery_failures(
            now, 20, "agent_reported_failed"
        )
        log = _log(tmp_path / "events.log", records)
        assert sig.scan_for_signals(log, now=now) == []

    def test_an_event_with_no_reason_still_counts(self, tmp_path: Path) -> None:
        """Logs written by an older build carry no `reason`. Treating those as
        routine would silently blind the rule against the very history it was
        calibrated on."""
        now = datetime(2026, 8, 21, 12, 0, 0)
        log = _log(tmp_path / "events.log", _delivery_failures(now, 4, None))
        assert [h.rule.key for h in sig.scan_for_signals(log, now=now)] == ["task_delivery_failed"]

    def test_the_reason_reaches_the_issue_body(self, tmp_path: Path) -> None:
        """An auto-filed issue that only says "×4" gives its reader nothing to
        act on — which is precisely what #331 looked like."""
        now = datetime(2026, 8, 21, 12, 0, 0)
        log = _log(tmp_path / "events.log", _delivery_failures(now, 3, "writer_queue_full"))
        hits = sig.scan_for_signals(log, now=now)
        assert hits[0].samples, "no sample carried — all() below proves nothing"
        assert all("writer_queue_full" in s for s in hits[0].samples)


class TestAutoMigrateAndDriftSignals:
    """#361 — `auto_migrate_rolled_back` fires at most once per boot, so it
    uses `min_count=1` over a 24h window (wider than the 6h scan default)
    rather than the repeated-N-times shape every other rule above uses.
    (`model_pin_v2_drift` used to be covered here too — retired by #504's
    cut half, which removed the V1-vs-V2 shadow-read it was drift telemetry
    for.)"""

    def test_single_rollback_within_24h_fires(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 23, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(hours=20)).isoformat(),
                    "event": "auto_migrate_rolled_back",
                    "failing_step": "state",
                }
            ],
        )
        hits = sig.scan_for_signals(log, now=now)
        assert [h.rule.key for h in hits] == ["auto_migrate_rolled_back"]

    def test_rollback_older_than_24h_does_not_fire(self, tmp_path: Path) -> None:
        """The 6h scan default would already exclude this, but the point of
        the rule's own `window_hours=24` override is that a 20h-old event
        (past the default, within the rule's own window) still counts — this
        proves the OTHER edge, past even the rule's own wider window."""
        now = datetime(2026, 8, 23, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [{"ts": (now - timedelta(hours=25)).isoformat(), "event": "auto_migrate_rolled_back"}],
        )
        assert sig.scan_for_signals(log, now=now) == []

    def test_a_20h_old_rollback_survives_alongside_events_past_the_6h_default(
        self, tmp_path: Path
    ) -> None:
        """Regression guard for the widened pre-filter cutoff: a normal
        6h-windowed rule's own old events must not accidentally widen ITS
        window too, and the 24h rule's event must not be pruned by the 6h
        default before ever reaching its own per-rule check."""
        now = datetime(2026, 8, 23, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(hours=20)).isoformat(),
                    "event": "auto_migrate_rolled_back",
                },
                {"ts": (now - timedelta(hours=20)).isoformat(), "event": "stuck_pane_recover"},
            ],
        )
        hits = sig.scan_for_signals(log, now=now)
        assert [h.rule.key for h in hits] == ["auto_migrate_rolled_back"]

    def test_issue_body_reports_the_rules_own_window_not_the_scan_default(
        self, tmp_path: Path
    ) -> None:
        now = datetime(2026, 8, 23, 12, 0, 0)
        log = _log(
            tmp_path / "events.log",
            [{"ts": (now - timedelta(hours=20)).isoformat(), "event": "auto_migrate_rolled_back"}],
        )
        hit = sig.scan_for_signals(log, now=now)[0]
        title, _body = sig.build_issue(hit)
        assert "/24h" in title
