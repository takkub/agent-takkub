"""Tests for `takkub ma` — the maintenance sweep.

The command's whole value is that its report can be trusted without re-checking
by hand, so these pin the parts where a wrong answer would be actively
misleading: an empty result must read as "clean" and not as "nothing checked",
a missing tool must be reported rather than swallowed, and the plan must never
tell the operator to go look at findings that are not there.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from agent_takkub import maintenance


def _write_events(path: Path, records: list[dict]) -> Path:
    body = "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
    path.write_text(body + "\n" if body else "", encoding="utf-8")
    return path


class TestScanEvents:
    def test_missing_log_is_skip_not_ok(self, tmp_path: Path) -> None:
        """'no log file' and 'log file says everything is fine' must never
        render the same — the first means the check did not run."""
        check = maintenance.scan_events(tmp_path / "nope.log")
        assert check.status == "skip"

    def test_counts_severe_and_warn_separately(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {"ts": (now - timedelta(minutes=5)).isoformat(), "event": "stuck_pane_recover"},
                {"ts": (now - timedelta(minutes=4)).isoformat(), "event": "verify_failed"},
                {
                    "ts": (now - timedelta(minutes=3)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 900,
                },
                {"ts": (now - timedelta(minutes=2)).isoformat(), "event": "assign"},
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert check.status == "attention"
        assert check.data["severe"] == {"stuck_pane_recover": 1, "verify_failed": 1}
        assert check.data["warn"] == {"main_thread_stall": 1}

    def test_stall_next_to_sleep_gap_marker_is_a_process_pause_not_ui_stall(
        self, tmp_path: Path
    ) -> None:
        """#884-#887: a stall logged within ±120 s of
        `watchdog_clock_sleep_gap_absorbed` is the tail of the same machine-
        wide pause — reported on the 'ทั้ง process หยุด' line, never as 🟡 UI
        ค้าง, never as the worst UI stall. A stall far from any marker still is."""
        now = datetime(2026, 10, 16, 14, 40, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {
                    "ts": datetime(2026, 10, 16, 14, 37, 32).isoformat(),
                    "event": "watchdog_clock_sleep_gap_absorbed",
                    "gap_s": 80,
                },
                {
                    "ts": datetime(2026, 10, 16, 14, 38, 3).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 25984,
                    "watchdog_gap_ms": 18203,
                    "stack": ["pathlib.py:stat:1013"],
                },
                {
                    # Far from any marker, but the watchdog overslept 7.5 s.
                    "ts": datetime(2026, 10, 16, 13, 10, 59).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 29890,
                    "watchdog_gap_ms": 7484,
                },
                {
                    "ts": datetime(2026, 10, 16, 14, 20, 0).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 2500,
                    "watchdog_gap_ms": 40,
                    "stack": ["agent_takkub/x.py:f:1"],
                },
            ],
        )
        check = maintenance.scan_events(log, since_hours=2, now=now)
        assert check.data["warn"] == {"main_thread_stall": 1}
        assert check.data["worst_stall_ms"] == 2500
        assert check.data["process_paused"] == 2
        assert any("ทั้ง process หยุด" in d and "×2" in d and "29.9s" in d for d in check.details)

    def test_routine_delivery_failure_is_not_severe(self, tmp_path: Path) -> None:
        """#870: a teammate's own `takkub done --fail` logs
        `task_delivery_failed reason=agent_reported_failed` — the task did
        reach the pane, so the sweep must not call it 🔴. A real delivery
        failure (any other reason) still is."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        ts = (now - timedelta(minutes=5)).isoformat()
        log = _write_events(
            tmp_path / "events.log",
            [
                {"ts": ts, "event": "task_delivery_failed", "reason": "agent_reported_failed"},
                {"ts": ts, "event": "task_delivery_failed", "reason": "pane_closed"},
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert check.status == "ok"
        assert check.data["severe"] == {}
        assert any("agent_reported_failed" in d for d in check.details)

        _write_events(
            log,
            [{"ts": ts, "event": "task_delivery_failed", "reason": "boot_timeout"}],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert check.data["severe"] == {"task_delivery_failed": 1}

    def test_events_outside_the_window_are_ignored(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [{"ts": (now - timedelta(hours=48)).isoformat(), "event": "stuck_pane_recover"}],
        )
        check = maintenance.scan_events(log, since_hours=24, now=now)
        assert check.status == "ok"
        assert "ไม่มี event" in check.summary

    def test_pane_guard_denied_counted_as_warn(self, tmp_path: Path) -> None:
        """#466: `cli.cmd_guard` logs `pane_guard_denied` on every deny (see
        `cli._log_guard_denied`) — this pins that `takkub ma` actually counts
        it, not just that the event gets written somewhere."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=5)).isoformat(),
                    "event": "pane_guard_denied",
                    "role": "backend",
                    "project": "agent-takkub",
                    "rule": "git_lead_only:push",
                    "cmd": "rtk git push origin main --force",
                },
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert check.status == "attention"
        assert check.data["warn"] == {"pane_guard_denied": 1}

    def test_healthy_window_is_ok(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {"ts": (now - timedelta(minutes=5)).isoformat(), "event": "assign"},
                {"ts": (now - timedelta(minutes=4)).isoformat(), "event": "done"},
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert check.status == "ok"

    def test_long_stalls_are_called_out_individually(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=5)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 5200,
                    "active_panes": 2,
                },
                {
                    "ts": (now - timedelta(minutes=4)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 300,
                },
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert check.data["worst_stall_ms"] == 5200
        assert any("5.2s" in d for d in check.details)
        # The 0.3s one is noise on a busy box — counted, never named.
        assert not any("0.3s" in d for d in check.details)

    def test_most_common_stall_frame_is_called_out(self, tmp_path: Path) -> None:
        """#452: when ≥2s stall records carry a `stack`, the most-frequent
        top frame across them gets its own one-line callout so `takkub ma`
        stops requiring a manual boot.log dig for the common case."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=5)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 2400,
                    "stack": ["orchestrator.py:_check_x:100", "app.py:main:1018"],
                },
                {
                    "ts": (now - timedelta(minutes=4)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 3000,
                    "stack": ["orchestrator.py:_check_x:100", "app.py:main:1018"],
                },
                {
                    # below the ≥2s callout threshold — must not count toward the tally
                    "ts": (now - timedelta(minutes=3)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 300,
                    "stack": ["somewhere_else.py:other:1"],
                },
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert any("orchestrator.py:_check_x:100" in d and "×2/2" in d for d in check.details)

    def test_busy_thread_callout_is_preferred_over_stack_callout(self, tmp_path: Path) -> None:
        """#452 follow-up: when a ≥2s stall record carries `busy_threads`
        (the main thread was just parked at app.exec() while a worker held
        the GIL), the callout should name the actual busy thread instead of
        the uninformative main-thread frame."""
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=5)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 2400,
                    "stack": ["app.py:main:1018"],
                    "busy_threads": ["worker-1: orchestrator.py:_scan_repo:200"],
                },
                {
                    "ts": (now - timedelta(minutes=4)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 3000,
                    "stack": ["app.py:main:1018"],
                    "busy_threads": ["worker-1: orchestrator.py:_scan_repo:200"],
                },
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert any(
            "worker-1" in d and "orchestrator.py:_scan_repo:200" in d and "×2/2" in d
            for d in check.details
        )
        assert not any("app.py:main:1018" in d for d in check.details)

    def test_no_stack_data_omits_the_frame_callout(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = _write_events(
            tmp_path / "events.log",
            [
                {
                    "ts": (now - timedelta(minutes=5)).isoformat(),
                    "event": "main_thread_stall",
                    "duration_ms": 2400,
                }
            ],
        )
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert not any("ส่วนใหญ่ค้างที่" in d for d in check.details)

    def test_corrupt_lines_do_not_abort_the_scan(self, tmp_path: Path) -> None:
        now = datetime(2026, 8, 18, 12, 0, 0)
        log = tmp_path / "events.log"
        good = json.dumps(
            {"ts": (now - timedelta(minutes=1)).isoformat(), "event": "verify_failed"}
        )
        log.write_text("not json at all\n" + good + "\n", encoding="utf-8")
        check = maintenance.scan_events(log, since_hours=1, now=now)
        assert check.data["severe"] == {"verify_failed": 1}


class TestBuildActions:
    def test_plan_is_numbered_without_gaps(self) -> None:
        """A plan that jumps 1 -> 4 reads like steps were lost."""
        checks = [
            maintenance.Check("issues", "i", "ok", ""),
            maintenance.Check("prs", "p", "ok", ""),
            maintenance.Check("logs", "l", "ok", ""),
            maintenance.Check("repo", "r", "ok", ""),
        ]
        actions = maintenance.build_actions(checks)
        assert [a.split(".", 1)[0] for a in actions] == [str(i) for i in range(1, len(actions) + 1)]

    def test_does_not_point_at_red_findings_when_there_are_none(self) -> None:
        checks = [
            maintenance.Check(
                "logs",
                "l",
                "attention",
                "",
                data={"severe": {}, "warn": {"main_thread_stall": 3}},
            )
        ]
        actions = maintenance.build_actions(checks)
        assert any("\U0001f7e1" in a for a in actions)
        assert not any("\U0001f534" in a for a in actions)

    def test_points_at_red_findings_when_they_exist(self) -> None:
        checks = [
            maintenance.Check(
                "logs", "l", "attention", "", data={"severe": {"verify_failed": 1}, "warn": {}}
            )
        ]
        assert any("\U0001f534" in a for a in maintenance.build_actions(checks))

    def test_publish_is_always_last_and_gated_on_ci(self) -> None:
        actions = maintenance.build_actions([maintenance.Check("repo", "r", "ok", "")])
        assert "publish" in actions[-1]
        assert "CI" in actions[-1]


@pytest.fixture(autouse=True)
def _no_other_cockpit(monkeypatch):
    """Every test in this file runs on a real dev machine that may itself
    have a live ~/.agent-takkub/runtime/events.log — without this, the Lead
    noise check (#464) would silently merge in that real, non-deterministic
    data. Individual tests that specifically exercise the two-cockpit merge
    override this back with monkeypatch.setattr(...)."""
    monkeypatch.setattr(maintenance, "_other_cockpit_events_log", lambda _log: None)


class TestRunMaintenance:
    def test_no_net_skips_the_network_checks_but_still_reads_the_log(self, tmp_path: Path) -> None:
        log = _write_events(tmp_path / "events.log", [])
        report = maintenance.run_maintenance(
            tmp_path, include_network=False, log_path=log, since_hours=1
        )
        by_key = {c.key: c for c in report.checks}
        assert by_key["issues"].status == "skip"
        assert by_key["prs"].status == "skip"
        assert by_key["repo"].status == "skip"
        assert by_key["logs"].status != "skip"

    def test_report_serialises_for_json_output(self, tmp_path: Path) -> None:
        log = _write_events(tmp_path / "events.log", [])
        report = maintenance.run_maintenance(
            tmp_path, include_network=False, log_path=log, since_hours=1
        )
        payload = json.loads(json.dumps(report.to_dict(), ensure_ascii=False))
        assert payload["since_hours"] == 1
        assert {c["key"] for c in payload["checks"]} == {
            "issues",
            "prs",
            "code_scanning",
            "dependabot",
            "secret_scanning",
            "logs",
            "local_issues",
            "lead_noise",
            "scope_effort",
            "repo",
        }

    def test_render_lists_every_check(self, tmp_path: Path) -> None:
        log = _write_events(tmp_path / "events.log", [])
        report = maintenance.run_maintenance(
            tmp_path, include_network=False, log_path=log, since_hours=1
        )
        text = maintenance.render_report(report)
        for check in report.checks:
            assert check.title in text


class TestRunHelper:
    def test_missing_executable_is_reported_not_raised(self) -> None:
        ok, msg = maintenance._run(["takkub-does-not-exist-xyz"])
        assert ok is False
        assert "ไม่พบคำสั่ง" in msg


@pytest.mark.parametrize(("status", "conclusion"), [("completed", "failure"), ("queued", "")])
def test_repo_shippability_checks_ci_workflow_only(monkeypatch, tmp_path, status, conclusion):
    def run(argv, **kwargs):
        if argv[:3] == ["gh", "run", "list"]:
            assert argv[argv.index("--workflow") + 1] == "ci.yml"
            return True, json.dumps([{"status": status, "conclusion": conclusion}])
        if argv[1] == "rev-parse":
            return True, "main"
        if argv[1] == "rev-list":
            return True, "0 0"
        return True, ""

    monkeypatch.setattr(maintenance, "_run", run)
    check = maintenance.check_repo(tmp_path)
    assert check.status == "attention"
    assert check.details[-1].endswith(conclusion or status)


class TestLocalIssueBacklog:
    """#297: a cockpit bug that fell back to the local store is invisible —
    the existing warning goes to stderr, which a GUI-hosted cockpit never
    shows. `takkub ma` is where the operator would actually notice."""

    def test_no_store_is_ok(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.DATA_HOME", tmp_path)
        assert maintenance.check_local_issue_backlog().status == "ok"

    def test_open_local_issues_need_attention(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.DATA_HOME", tmp_path)
        (tmp_path / ".takkub_issues.json").write_text(
            json.dumps(
                [
                    {"number": 1, "title": "stuck pane", "status": "open"},
                    {"number": 2, "title": "already handled", "status": "closed"},
                ]
            ),
            encoding="utf-8",
        )
        check = maintenance.check_local_issue_backlog()
        assert check.status == "attention"
        assert check.data["count"] == 1
        assert any("stuck pane" in d for d in check.details)

    def test_closed_only_store_is_ok(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.DATA_HOME", tmp_path)
        (tmp_path / ".takkub_issues.json").write_text(
            json.dumps([{"number": 1, "title": "done", "status": "closed"}]), encoding="utf-8"
        )
        assert maintenance.check_local_issue_backlog().status == "ok"

    def test_corrupt_store_is_reported_not_swallowed(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr("agent_takkub.config.DATA_HOME", tmp_path)
        (tmp_path / ".takkub_issues.json").write_text("{not json", encoding="utf-8")
        assert maintenance.check_local_issue_backlog().status == "error"

    def test_plan_tells_you_to_send_the_backlog_first(self) -> None:
        checks = [
            maintenance.Check("local_issues", "l", "attention", "2 ใบ", data={"count": 2}),
        ]
        actions = maintenance.build_actions(checks)
        assert any("ค้างในเครื่อง" in a for a in actions)


class TestCheckCodeScanning:
    """Alerts on the GitHub Security tab never appear in `gh issue list` and CI
    stays green over them, so the sweep must surface them itself (alert #43)."""

    def _fake_run(self, monkeypatch, api_ok: bool, api_out: str, slug_ok: bool = True):
        calls: list[list[str]] = []

        def fake(cmd, cwd=None, timeout=60.0):
            calls.append(cmd)
            if cmd[:3] == ["gh", "repo", "view"]:
                return (True, "takkub/agent-takkub") if slug_ok else (False, "no remote")
            return api_ok, api_out

        monkeypatch.setattr(maintenance, "_run", fake)
        return calls

    def test_empty_is_ok_and_reads_clean(self, tmp_path: Path, monkeypatch) -> None:
        self._fake_run(monkeypatch, True, "[]")
        check = maintenance.check_code_scanning(tmp_path)
        assert check.status == "ok"
        assert check.key == "code_scanning"

    def test_open_alert_is_attention_with_path_line_and_url(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        rows = [
            {
                "number": 43,
                "html_url": "https://github.com/takkub/agent-takkub/security/code-scanning/43",
                "rule": {
                    "id": "py/overly-permissive-file",
                    "description": "Overly permissive file permissions",
                    "security_severity_level": "high",
                },
                "tool": {"name": "CodeQL"},
                "most_recent_instance": {
                    "location": {"path": "src/agent_takkub/resource_lock.py", "start_line": 101}
                },
            }
        ]
        calls = self._fake_run(monkeypatch, True, json.dumps(rows))
        check = maintenance.check_code_scanning(tmp_path)
        assert check.status == "attention"
        assert check.summary.startswith("1 ใบ")
        assert "high 1" in check.summary
        line = check.details[0]
        assert "#43" in line and "[high]" in line
        assert "resource_lock.py:101" in line
        assert "security/code-scanning/43" in line
        assert check.data["numbers"] == [43]
        api = next(c for c in calls if c[:2] == ["gh", "api"])
        assert "repos/takkub/agent-takkub/code-scanning/alerts?state=open" in api[2]

    def test_sorted_by_severity_not_by_recency(self, tmp_path: Path, monkeypatch) -> None:
        rows = [
            {"number": 9, "rule": {"id": "n", "security_severity_level": "low"}},
            {"number": 3, "rule": {"id": "c", "security_severity_level": "critical"}},
            {"number": 7, "rule": {"id": "m", "security_severity_level": "medium"}},
        ]
        self._fake_run(monkeypatch, True, json.dumps(rows))
        check = maintenance.check_code_scanning(tmp_path)
        assert check.data["numbers"] == [3, 7, 9]

    def test_scanning_not_enabled_is_skip_not_error(self, tmp_path: Path, monkeypatch) -> None:
        self._fake_run(monkeypatch, False, "HTTP 404: no analysis found for this repository")
        assert maintenance.check_code_scanning(tmp_path).status == "skip"

    def test_gh_failure_is_error_not_ok(self, tmp_path: Path, monkeypatch) -> None:
        self._fake_run(monkeypatch, False, "gh auth required")
        assert maintenance.check_code_scanning(tmp_path).status == "error"

    def test_no_slug_is_error(self, tmp_path: Path, monkeypatch) -> None:
        self._fake_run(monkeypatch, True, "[]", slug_ok=False)
        assert maintenance.check_code_scanning(tmp_path).status == "error"

    def test_plan_names_the_alerts_only_when_present(self) -> None:
        with_alert = maintenance.build_actions(
            [maintenance.Check("code_scanning", "c", "attention", "1 ใบ")]
        )
        assert any("code scanning" in a for a in with_alert)
        clean = maintenance.build_actions([maintenance.Check("code_scanning", "c", "ok", "")])
        assert not any("code scanning" in a for a in clean)

    def test_no_net_skips_code_scanning(self, tmp_path: Path) -> None:
        log = _write_events(tmp_path / "events.log", [])
        report = maintenance.run_maintenance(tmp_path, include_network=False, log_path=log)
        cs = [c for c in report.checks if c.key == "code_scanning"]
        assert cs and cs[0].status == "skip"


class TestSecurityTabFamilies:
    """The Security tab counts Dependabot + secret scanning too — checking code
    scanning alone said "no alerts" while GitHub showed 5 (2026-10-26)."""

    def _fake_run(self, monkeypatch, api_ok: bool, api_out: str):
        calls: list[list[str]] = []

        def fake(cmd, cwd=None, timeout=60.0):
            calls.append(cmd)
            if cmd[:3] == ["gh", "repo", "view"]:
                return True, "takkub/agent-takkub"
            return api_ok, api_out

        monkeypatch.setattr(maintenance, "_run", fake)
        return calls

    def test_empty_is_ok(self, tmp_path: Path, monkeypatch) -> None:
        self._fake_run(monkeypatch, True, "[]")
        assert maintenance.check_dependabot(tmp_path).status == "ok"
        assert maintenance.check_secret_scanning(tmp_path).status == "ok"

    def test_dependabot_sorted_by_severity_with_fix_version(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        rows = [
            {
                "number": 16,
                "security_advisory": {"severity": "low", "summary": "side files"},
                "dependency": {"package": {"name": "filelock"}, "manifest_path": "uv.lock"},
                "security_vulnerability": {"first_patched_version": {"identifier": "4.2.1"}},
            },
            {
                "number": 12,
                "security_advisory": {"severity": "high", "summary": "PS1 unescaped"},
                "dependency": {"package": {"name": "virtualenv"}, "manifest_path": "uv.lock"},
                "security_vulnerability": {"first_patched_version": {"identifier": "21.14.13"}},
            },
        ]
        calls = self._fake_run(monkeypatch, True, json.dumps(rows))
        check = maintenance.check_dependabot(tmp_path)
        assert check.status == "attention" and check.key == "dependabot"
        assert check.data["numbers"] == [12, 16]
        assert "high 1" in check.summary and "low 1" in check.summary
        assert "virtualenv → 21.14.13" in check.details[0]
        assert "uv.lock" in check.details[0]
        api = next(c for c in calls if c[:2] == ["gh", "api"])
        assert "repos/takkub/agent-takkub/dependabot/alerts?state=open" in api[2]

    def test_secret_alert_never_prints_the_secret(self, tmp_path: Path, monkeypatch) -> None:
        rows = [
            {
                "number": 2,
                "secret_type_display_name": "GitHub Personal Access Token",
                "secret": "ghp_SHOULD_NOT_APPEAR",
                "validity": "active",
                "html_url": "https://github.com/takkub/agent-takkub/security/secret-scanning/2",
            }
        ]
        calls = self._fake_run(monkeypatch, True, json.dumps(rows))
        check = maintenance.check_secret_scanning(tmp_path)
        assert check.status == "attention" and check.key == "secret_scanning"
        text = " ".join(check.details) + check.summary
        assert "ghp_SHOULD_NOT_APPEAR" not in text
        assert "GitHub Personal Access Token" in text and "ยังใช้งานได้" in text
        api = next(c for c in calls if c[:2] == ["gh", "api"])
        assert "repos/takkub/agent-takkub/secret-scanning/alerts?state=open" in api[2]

    def test_disabled_is_skip_and_failure_is_error(self, tmp_path: Path, monkeypatch) -> None:
        for fn in (maintenance.check_dependabot, maintenance.check_secret_scanning):
            self._fake_run(monkeypatch, False, "HTTP 403: alerts are disabled for this repository")
            assert fn(tmp_path).status == "skip"
            self._fake_run(monkeypatch, False, "gh auth required")
            assert fn(tmp_path).status == "error"

    def test_plan_mentions_each_family_only_when_present(self) -> None:
        for key, word in (("dependabot", "Dependabot"), ("secret_scanning", "Secret")):
            hit = maintenance.build_actions([maintenance.Check(key, "t", "attention", "1")])
            assert any(word in a for a in hit)
            clean = maintenance.build_actions([maintenance.Check(key, "t", "ok", "")])
            assert not any(word in a for a in clean)

    def test_no_net_skips_both(self, tmp_path: Path) -> None:
        log = _write_events(tmp_path / "events.log", [])
        report = maintenance.run_maintenance(tmp_path, include_network=False, log_path=log)
        by_key = {c.key: c for c in report.checks}
        assert by_key["dependabot"].status == "skip"
        assert by_key["secret_scanning"].status == "skip"


class TestCheckLeadNoise:
    """#464 — the countable half of the Lead noise audit: tally
    `lead_notice` events by `kind` and flag any averaging more than the
    threshold per hour."""

    def test_missing_log_is_skip_not_ok(self, tmp_path: Path) -> None:
        check = maintenance.check_lead_noise(tmp_path / "nope.log")
        assert check.status == "skip"

    def test_no_lead_notice_events_is_ok(self, tmp_path: Path) -> None:
        now = datetime(2026, 9, 1, 12, 0, 0)
        log = _write_events(tmp_path / "events.log", [{"ts": now.isoformat(), "event": "assign"}])
        check = maintenance.check_lead_noise(log, since_hours=24, now=now)
        assert check.status == "ok"

    def test_counts_by_kind_and_orders_by_frequency(self, tmp_path: Path) -> None:
        now = datetime(2026, 9, 1, 12, 0, 0)
        records = [
            {
                "ts": (now - timedelta(minutes=i)).isoformat(),
                "event": "lead_notice",
                "kind": "delivery-superseded",
                "emitter": "orchestrator.py:3432",
                "preview": "ยกเลิก 1 pending delivery",
            }
            for i in range(3)
        ] + [
            {
                "ts": (now - timedelta(minutes=1)).isoformat(),
                "event": "lead_notice",
                "kind": "progress",
                "emitter": "orchestrator.py:5630",
            }
        ]
        check = maintenance.check_lead_noise(
            _write_events(tmp_path / "events.log", records), since_hours=24, now=now
        )
        assert check.data["counts"] == {"delivery-superseded": 3, "progress": 1}
        # Loudest kind leads the detail list.
        assert check.details[0].startswith("delivery-superseded ×3")
        assert "orchestrator.py:3432" in check.details[0]
        assert "ยกเลิก 1 pending delivery" in check.details[0]

    def test_rate_above_threshold_is_attention_and_flagged(self, tmp_path: Path) -> None:
        now = datetime(2026, 9, 1, 12, 0, 0)
        # 5 in 1 hour = 5/hr, above the default 4/hr threshold.
        records = [
            {
                "ts": (now - timedelta(minutes=i * 10)).isoformat(),
                "event": "lead_notice",
                "kind": "worktree-spawn",
                "emitter": "orchestrator.py:3062",
            }
            for i in range(5)
        ]
        check = maintenance.check_lead_noise(
            _write_events(tmp_path / "events.log", records), since_hours=1, now=now
        )
        assert check.status == "attention"
        assert check.data["loud_kinds"] == ["worktree-spawn"]
        assert any("⚠ บ่อย" in d for d in check.details)
        assert any('takkub issue "notice worktree-spawn' in d for d in check.details)

    def test_rate_at_or_below_threshold_is_ok(self, tmp_path: Path) -> None:
        now = datetime(2026, 9, 1, 12, 0, 0)
        records = [
            {
                "ts": (now - timedelta(minutes=i * 20)).isoformat(),
                "event": "lead_notice",
                "kind": "progress",
                "emitter": "orchestrator.py:5630",
            }
            for i in range(3)  # 3/hr — at the default threshold, not above it
        ]
        check = maintenance.check_lead_noise(
            _write_events(tmp_path / "events.log", records), since_hours=1, now=now
        )
        assert check.status == "ok"
        assert not check.data["loud_kinds"]

    def test_done_reports_scale_with_assigned_tasks_not_the_hourly_rate(
        self, tmp_path: Path
    ) -> None:
        """ma 2026-11-05 flagged `done ×50 (8.3/ชม.) ⚠ บ่อย` on a day with 68
        assigned tasks — one report per task is the job, not noise. Only
        more reports than tasks (duplicates) is worth a look."""
        now = datetime(2026, 9, 1, 12, 0, 0)

        def recs(n_assign: int, n_done: int) -> list[dict]:
            out = [
                {"ts": (now - timedelta(minutes=i)).isoformat(), "event": "scope_assigned"}
                for i in range(n_assign)
            ]
            out += [
                {
                    "ts": (now - timedelta(minutes=i)).isoformat(),
                    "event": "lead_notice",
                    "kind": "done",
                    "emitter": "orchestrator.py:10730",
                }
                for i in range(n_done)
            ]
            return out

        busy = maintenance.check_lead_noise(
            _write_events(tmp_path / "a.log", recs(12, 10)), since_hours=1, now=now
        )
        assert busy.status == "ok" and not busy.data["loud_kinds"]

        replays = maintenance.check_lead_noise(
            _write_events(tmp_path / "b.log", recs(3, 12)), since_hours=1, now=now
        )
        assert replays.data["loud_kinds"] == ["done"]

    def test_explicit_threshold_overrides_default(self, tmp_path: Path) -> None:
        now = datetime(2026, 9, 1, 12, 0, 0)
        records = [
            {
                "ts": now.isoformat(),
                "event": "lead_notice",
                "kind": "progress",
                "emitter": "orchestrator.py:5630",
            }
        ]
        log = _write_events(tmp_path / "events.log", records)
        check = maintenance.check_lead_noise(log, since_hours=1, now=now, threshold_per_hour=0.5)
        assert check.status == "attention"
        assert check.data["threshold_per_hour"] == 0.5

    def test_env_threshold_used_when_no_explicit_override(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        monkeypatch.setenv("TAKKUB_NOISE_PER_HOUR", "0.5")
        now = datetime(2026, 9, 1, 12, 0, 0)
        records = [
            {
                "ts": now.isoformat(),
                "event": "lead_notice",
                "kind": "progress",
                "emitter": "orchestrator.py:5630",
            }
        ]
        log = _write_events(tmp_path / "events.log", records)
        check = maintenance.check_lead_noise(log, since_hours=1, now=now)
        assert check.data["threshold_per_hour"] == 0.5
        assert check.status == "attention"

    def test_reads_both_cockpits_events_log(self, tmp_path: Path, monkeypatch) -> None:
        """#464: dev + a packaged/prod cockpit each keep their own
        events.log — a kind noisy only on the OTHER instance must still
        surface here (#two-cockpits-two-data-homes)."""
        now = datetime(2026, 9, 1, 12, 0, 0)
        this_log = _write_events(
            tmp_path / "events.log",
            [
                {
                    "ts": now.isoformat(),
                    "event": "lead_notice",
                    "kind": "progress",
                    "emitter": "orchestrator.py:5630",
                }
            ],
        )
        other_log = _write_events(
            tmp_path / "other-events.log",
            [
                {
                    "ts": now.isoformat(),
                    "event": "lead_notice",
                    "kind": "progress",
                    "emitter": "orchestrator.py:5630",
                }
            ],
        )
        monkeypatch.setattr(maintenance, "_other_cockpit_events_log", lambda _log: other_log)
        check = maintenance.check_lead_noise(this_log, since_hours=1, now=now)
        assert check.data["counts"]["progress"] == 2

    def test_other_cockpit_events_log_defaults_to_none_in_tests(self, tmp_path: Path) -> None:
        """(#589) conftest's autouse fixture patches this to `None` by
        default — without it, this resolves to a REAL path outside any
        test's own `tmp_path` (`Path.home() / ".agent-takkub"/runtime/
        events.log` or this checkout's own runtime/events.log), so
        `check_lead_noise` could read (and get flaky counts from) whatever a
        real cockpit on the machine running the suite has actually logged."""
        assert maintenance._other_cockpit_events_log(tmp_path / "events.log") is None


def test_1130_late_context_record_dropped_only_when_task_went_out_without_it() -> None:
    """`attached=false` also means "the builder found nothing to attach"; only
    a missed deadline or an error is a task that lost its project context."""
    dropped = maintenance._ctx_late_dropped
    assert dropped({"attached": False, "outcome": "deadline", "elapsed_ms": 10400})
    assert dropped({"attached": False, "outcome": "error", "elapsed_ms": 400})
    assert not dropped({"attached": False, "outcome": "empty", "elapsed_ms": 400})
    # Records written before `outcome` existed ran under the 2 s deadline.
    assert dropped({"attached": False, "elapsed_ms": 2984})
    assert not dropped({"attached": False, "elapsed_ms": 484})
