"""`takkub qa-gate` (#325) CLI wiring — pure-local like `doctor`/`migrate`,
callable by every role (not gated by LEAD_ONLY_COMMANDS). Heavy lifting is
tested directly in test_qa_gate.py; here we only prove argparse wiring +
dispatch + exit-code propagation, so `qa_gate.run_gate` itself is stubbed."""

from __future__ import annotations

import subprocess

from agent_takkub import cli, qa_gate, smoke_gate


def _fake_report(ok: bool, exit_code: int = 0) -> qa_gate.GateReport:
    r = qa_gate.GateReport()
    r.steps.append(qa_gate.StepResult("venv-check", True, False, 0.01, "using .venv"))
    r.steps.append(
        qa_gate.StepResult(
            "pytest", ok, False, 0.02, "1 passed" if ok else "1 failed", 0 if ok else exit_code
        )
    )
    r.steps.append(qa_gate.StepResult("ruff", ok, not ok, 0.01, "clean" if ok else "skipped"))
    r.steps.append(
        qa_gate.StepResult("lint-imports", ok, not ok, 0.01, "clean" if ok else "skipped")
    )
    return r


def test_qa_gate_success_prints_table_and_returns_zero(monkeypatch, capsys):
    captured: dict = {}

    def fake_run_gate(**kwargs):
        captured.update(kwargs)
        return _fake_report(True)

    monkeypatch.setattr(qa_gate, "run_gate", fake_run_gate)
    rc = cli.main(["qa-gate"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "GATE: PASS" in out
    assert captured["targeted"] is None
    assert captured["v2_flags"] is False


def test_qa_gate_failure_returns_the_failing_steps_exact_returncode(monkeypatch, capsys):
    def fake_run_gate(**kwargs):
        return _fake_report(False, exit_code=3)

    monkeypatch.setattr(qa_gate, "run_gate", fake_run_gate)
    rc = cli.main(["qa-gate"])

    assert rc == 3
    out = capsys.readouterr().out
    assert "GATE: FAIL" in out


def test_qa_gate_targeted_passes_paths_through(monkeypatch):
    captured: dict = {}

    def fake_run_gate(**kwargs):
        captured.update(kwargs)
        return _fake_report(True)

    monkeypatch.setattr(qa_gate, "run_gate", fake_run_gate)
    cli.main(["qa-gate", "--targeted", "tests/test_x.py", "tests/test_y.py"])

    assert captured["targeted"] == ["tests/test_x.py", "tests/test_y.py"]


def test_qa_gate_v2_flags_flag_passed_through(monkeypatch):
    captured: dict = {}

    def fake_run_gate(**kwargs):
        captured.update(kwargs)
        return _fake_report(True)

    monkeypatch.setattr(qa_gate, "run_gate", fake_run_gate)
    cli.main(["qa-gate", "--v2-flags"])

    assert captured["v2_flags"] is True


def test_qa_gate_is_not_lead_only():
    # qa pane, backend pane, and a bare user terminal must all be able to run
    # this — it must never land in LEAD_ONLY_COMMANDS/TEAMMATE_ONLY_COMMANDS.
    assert "qa-gate" not in cli.LEAD_ONLY_COMMANDS


# ── #401: --exec passthrough + ENV_GAP exit-code plumbing ──────────────────


def test_qa_gate_exec_flag_defaults_to_none(monkeypatch):
    captured: dict = {}

    def fake_run_gate(**kwargs):
        captured.update(kwargs)
        return _fake_report(True)

    monkeypatch.setattr(qa_gate, "run_gate", fake_run_gate)
    cli.main(["qa-gate"])

    assert captured["exec_prefix"] is None


def test_qa_gate_exec_flag_is_shlex_split_into_a_list(monkeypatch):
    captured: dict = {}

    def fake_run_gate(**kwargs):
        captured.update(kwargs)
        return _fake_report(True)

    monkeypatch.setattr(qa_gate, "run_gate", fake_run_gate)
    cli.main(["qa-gate", "--exec", "docker compose exec -T gateway"])

    assert captured["exec_prefix"] == ["docker", "compose", "exec", "-T", "gateway"]


def test_qa_gate_env_gap_reports_non_zero_exit_with_distinct_message(monkeypatch, capsys):
    def fake_run_gate(**kwargs):
        r = qa_gate.GateReport()
        r.steps.append(qa_gate.StepResult("venv-check", True, False, 0.0, "using .venv"))
        r.steps.append(
            qa_gate.StepResult(
                "pytest", True, False, 0.0, "ENV_GAP: pytest not found", env_gap=True
            )
        )
        return r

    monkeypatch.setattr(qa_gate, "run_gate", fake_run_gate)
    rc = cli.main(["qa-gate"])

    assert rc == qa_gate.ENV_GAP_EXIT_CODE
    out = capsys.readouterr().out
    assert "GAP" in out


# ── #1094 review S1/S5 ─────────────────────────────────────────────────────


def test_narrower_run_never_reads_as_the_full_gate():
    report = _fake_report(True)
    report.reduced = "--targeted paths only"
    for text in (qa_gate.render_table(report), qa_gate.render_report_md(report, "abc")):
        assert "REDUCED" in text
        assert "GATE: PASS" not in text and "Result: PASS" not in text


_COMPOSE = "services:\n  api:\n    build: ./api\n  web:\n    build: ./web\n"


def _write_files(root, files):
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")


def test_compose_changed_outside_git_builds_everything(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    _write_files(tmp_path, {"compose.yml": _COMPOSE, "api/main.py": "", "web/a.js": ""})
    out = smoke_gate.compose_changed_report(tmp_path)
    assert "build ALL" in out and "no service to rebuild" not in out


def test_compose_changed_only_denies_a_rebuild_with_a_base(tmp_path):
    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    _write_files(tmp_path, {"compose.yml": _COMPOSE, "api/main.py": "", "web/a.js": ""})
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "base")
    _write_files(tmp_path, {"docs/notes.md": "x"})
    assert "build ALL" in smoke_gate.compose_changed_report(tmp_path)  # no upstream
    assert "no service to rebuild" in smoke_gate.compose_changed_report(tmp_path, since="HEAD")
    _write_files(tmp_path, {"uv.lock": "x"})
    assert "build ALL" in smoke_gate.compose_changed_report(tmp_path, since="HEAD")
    (tmp_path / "uv.lock").unlink()
    _write_files(tmp_path, {"compose.override.yml": "services: {}\n"})
    assert "override file" in smoke_gate.compose_changed_report(tmp_path, since="HEAD")
