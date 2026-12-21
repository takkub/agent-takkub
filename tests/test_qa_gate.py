"""Unit tests for the canonical QA gate (#325).

Every test that would otherwise shell out to a *real* pytest/ruff/lint-imports
intercepts `subprocess.run` for those calls (never git — git plumbing here is
cheap and is exactly what's under test for worktree/venv resolution). This
proves the gate's own fail-fast/exit-code/env-var logic without ever running
the actual full suite recursively from inside a test of the suite itself.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys

import pytest

from agent_takkub import qa_gate


@pytest.fixture(autouse=True)
def _no_batch_scope_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    """#587 B3 added a `batch-scope` auto-tier row driven by `TAKKUB_PROJECT`
    / `config.active_project()`. This repo dogfoods its own cockpit, so a
    pane running these tests already has `TAKKUB_PROJECT` set for real —
    without this, the exact-step-list assertions below pass or fail
    depending on which machine (inside a live cockpit or not) runs them,
    the same contamination class as #584. Force "no project resolves" so
    every test here sees the same step list everywhere.
    """
    monkeypatch.delenv("TAKKUB_PROJECT", raising=False)
    monkeypatch.setattr("agent_takkub.config.active_project", lambda: (None, {}))


class _FakeCompleted:
    def __init__(self, returncode: int, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _fake_run_factory(recorder: list, returncodes: list[int]):
    """subprocess.run stand-in: passes real `git ...` calls through (needed
    for worktree_root/shared_venv_bin/_head_sha), fakes everything else
    (the pytest/ruff/lint-imports tool invocations) and records each call."""
    real_run = subprocess.run

    def fake_run(cmd, **kwargs):
        if cmd[0] == "git":
            return real_run(cmd, **kwargs)
        recorder.append((cmd, kwargs.get("env")))
        rc = returncodes.pop(0) if returncodes else 0
        return _FakeCompleted(rc, stdout="fake tool output\n")

    return fake_run


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "src").mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    (root / "README.md").write_text("x", encoding="utf-8")
    # Marks the tree as a Python project so the gate takes the pytest/ruff/
    # lint-imports path rather than #329's non-Python branch.
    (root / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)
    return root


def _bin_dir(root):
    return root / ".venv" / ("Scripts" if qa_gate._WIN else "bin")


def _make_complete_venv(root):
    bin_dir = _bin_dir(root)
    bin_dir.mkdir(parents=True)
    ext = ".exe" if qa_gate._WIN else ""
    for name in ("python", "pytest", "ruff", "lint-imports"):
        (bin_dir / f"{name}{ext}").write_text("", encoding="utf-8")
    return bin_dir


def test_shared_venv_bin_resolves_when_present(repo):
    bin_dir = _bin_dir(repo)
    bin_dir.mkdir(parents=True)
    assert qa_gate.shared_venv_bin(cwd=repo) == bin_dir


def test_shared_venv_bin_none_when_absent(repo):
    assert qa_gate.shared_venv_bin(cwd=repo) is None


def test_venv_check_refuses_when_python_itself_is_missing(repo, monkeypatch):
    """No `python` binary at all in the resolved venv is still a genuinely
    broken/incomplete install — a hard refuse, unlike #401's missing
    pytest/ruff/lint-imports (see the tests below)."""
    bin_dir = _bin_dir(repo)
    bin_dir.mkdir(parents=True)
    # python itself missing — nothing under bin_dir at all.

    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, []))

    report = qa_gate.run_gate(cwd=repo, write_report=False)

    assert [s.name for s in report.steps] == [
        "tidy",
        "venv-check",
        "pytest",
        "ruff",
        "lint-imports",
    ]
    vc = report.steps[1]
    assert vc.ok is False
    assert "refuse" in vc.detail
    assert all(s.skipped for s in report.steps[2:])
    assert report.ok is False
    # the footgun is refused before any tool is ever shelled out to
    assert recorder == []


def test_venv_check_passes_when_no_local_venv(repo, monkeypatch):
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    report = qa_gate.run_gate(cwd=repo, write_report=False)

    assert report.steps[1].ok is True
    assert "no shared .venv" in report.steps[1].detail


def test_fail_fast_skips_later_steps_and_preserves_exact_returncode(repo, monkeypatch):
    _make_complete_venv(repo)
    recorder: list = []
    # 127 is the historically real footgun code (#234-adjacent: a PyQt6
    # abort that a shell pipe used to swallow silently).
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [127]))

    report = qa_gate.run_gate(cwd=repo, write_report=False)

    assert [s.name for s in report.steps] == [
        "tidy",
        "venv-check",
        "pytest",
        "ruff",
        "lint-imports",
    ]
    pytest_step = report.steps[2]
    assert pytest_step.ok is False
    assert pytest_step.returncode == 127
    assert report.steps[3].skipped is True
    assert report.steps[4].skipped is True
    assert report.ok is False
    assert report.exit_code == 127
    # ruff/lint-imports were never actually invoked — fail-fast really stops work
    assert len(recorder) == 1


def test_full_gate_success_runs_all_three_steps_in_order(repo, monkeypatch):
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    report = qa_gate.run_gate(cwd=repo, write_report=False)

    assert [s.name for s in report.steps] == [
        "tidy",
        "venv-check",
        "pytest",
        "ruff",
        "lint-imports",
    ]
    assert report.ok is True
    assert report.exit_code == 0
    assert len(recorder) == 3
    assert recorder[0][0][0].endswith(("pytest", "pytest.exe"))
    assert recorder[1][0][0].endswith(("ruff", "ruff.exe"))
    assert recorder[1][0][1] == "check", "ruff must be invoked as `check`, never bare"
    assert recorder[2][0][0].endswith(("lint-imports", "lint-imports.exe"))


class TestDbPreflight:
    """#529: a missing/not-started test DB must fail fast with one clear
    message instead of letting pytest/the Node test suite run and print N
    connection-refused failures that read like a code regression."""

    def _closed_port(self) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_python_gate_fails_fast_when_test_db_unreachable(self, repo, monkeypatch):
        _make_complete_venv(repo)
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))
        monkeypatch.setenv("DATABASE_URL", f"postgres://u:p@127.0.0.1:{self._closed_port()}/x")

        report = qa_gate.run_gate(cwd=repo, write_report=False)

        assert [s.name for s in report.steps] == [
            "tidy",
            "venv-check",
            "test-db-preflight",
            "pytest",
            "ruff",
            "lint-imports",
        ]
        preflight = next(s for s in report.steps if s.name == "test-db-preflight")
        assert preflight.ok is False
        assert "unreachable" in preflight.detail
        assert report.steps[3].skipped is True  # pytest
        assert report.steps[4].skipped is True  # ruff
        assert report.steps[5].skipped is True  # lint-imports
        assert report.ok is False
        # pytest/ruff/lint-imports were never actually invoked
        assert recorder == []

    def test_python_gate_runs_normally_when_no_db_url_configured(self, repo, monkeypatch):
        _make_complete_venv(repo)
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

        report = qa_gate.run_gate(cwd=repo, write_report=False)

        assert "test-db-preflight" not in [s.name for s in report.steps]
        assert report.ok is True


def test_full_gate_writes_report_file_outside_the_repo(repo, monkeypatch, tmp_path):
    """The report is runtime state (DATA_HOME/runtime/qa-reports), never a
    file inside the checkout — the old docs/qa/ location left one committed
    1KB file per full gate behind."""
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))
    runtime = tmp_path / "data-home" / "runtime"
    monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: runtime)

    report = qa_gate.run_gate(cwd=repo, write_report=True)

    assert report.report_path is not None
    assert report.report_path.exists()
    content = report.report_path.read_text(encoding="utf-8")
    assert "Result: PASS" in content
    assert str(report.report_path).startswith(str(runtime / "qa-reports"))
    assert not (repo / "docs" / "qa").exists()
    assert not (repo / "runtime").exists()


def test_report_head_matches_repo_current_commit(repo, monkeypatch, tmp_path):
    """#501: the HEAD stamped in the report must be the real, current commit
    of the checkout the gate ran in — not a cached/stale value."""
    _make_complete_venv(repo)
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory([], [0, 0, 0]))
    monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: tmp_path / "data-home" / "runtime")

    real_head = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    report = qa_gate.run_gate(cwd=repo, write_report=True)

    content = report.report_path.read_text(encoding="utf-8")
    assert f"**HEAD:** `{real_head}`" in content
    assert report.worktree_drift_note == ""
    assert "worktree drift" not in content


def test_report_flags_worktree_drift_between_start_and_finish(repo, monkeypatch, tmp_path):
    """#501: if the checkout the gate ran against resolves to a DIFFERENT
    root by the time the report is written (a worktree removed/replaced
    mid-run), the report must say so instead of silently stamping HEAD from
    whichever checkout now happens to sit at that path — this is exactly how
    a report can cite a commit that turns out unreachable later."""
    _make_complete_venv(repo)
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory([], [0, 0, 0]))
    monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: tmp_path / "data-home" / "runtime")

    other_root = tmp_path / "other-repo"
    other_root.mkdir()

    real_worktree_root = qa_gate.worktree_root
    calls = {"n": 0}

    def flaky_worktree_root(cwd=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return real_worktree_root(cwd)
        return other_root

    monkeypatch.setattr(qa_gate, "worktree_root", flaky_worktree_root)

    report = qa_gate.run_gate(cwd=repo, write_report=True)

    assert report.worktree_drift_note != ""
    assert str(repo) in report.worktree_drift_note
    assert str(other_root) in report.worktree_drift_note
    content = report.report_path.read_text(encoding="utf-8")
    assert "⚠️ **worktree drift:**" in content


def test_targeted_mode_runs_pytest_only_and_writes_no_report(repo, monkeypatch):
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0]))

    report = qa_gate.run_gate(cwd=repo, targeted=["tests/test_x.py"], write_report=None)

    assert [s.name for s in report.steps] == ["venv-check", "pytest"]
    assert report.report_path is None
    assert recorder[0][0][-1] == "tests/test_x.py"


def test_full_gate_runs_pytest_under_xdist(repo, monkeypatch):
    _make_complete_venv(repo)
    monkeypatch.delenv("TAKKUB_QA_XDIST_N", raising=False)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, write_report=False)

    pytest_cmd = recorder[0][0]
    # A fixed worker count, never "auto" — see _xdist_worker_count's
    # docstring (#349: more workers than this box has headroom for risks a
    # commit-charge fault, not just a slower run).
    assert "-n" in pytest_cmd
    assert pytest_cmd[pytest_cmd.index("-n") + 1] == "4"
    # loadscope, not loadgroup: loadgroup only groups items explicitly marked
    # with @pytest.mark.xdist_group — everything else is freely distributed
    # with NO per-module/class grouping, which is unsafe for a suite that has
    # never been audited for cross-worker safety (see _pytest_cmd's docstring).
    assert "--dist" in pytest_cmd and "loadscope" in pytest_cmd
    # Timeout flags: full run gets 600s per test, xdist worker restart disabled.
    assert "--timeout=600" in pytest_cmd
    assert "--timeout-method=thread" in pytest_cmd
    assert "--max-worker-restart=0" in pytest_cmd


def test_full_gate_xdist_worker_count_overridable_via_env(repo, monkeypatch):
    _make_complete_venv(repo)
    monkeypatch.setenv("TAKKUB_QA_XDIST_N", "3")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, write_report=False)

    pytest_cmd = recorder[0][0]
    assert pytest_cmd[pytest_cmd.index("-n") + 1] == "3"


def test_full_gate_xdist_worker_count_ignores_bad_env(repo, monkeypatch):
    _make_complete_venv(repo)
    monkeypatch.setenv("TAKKUB_QA_XDIST_N", "not-a-number")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, write_report=False)

    pytest_cmd = recorder[0][0]
    assert pytest_cmd[pytest_cmd.index("-n") + 1] == "4"


def test_targeted_mode_never_uses_xdist(repo, monkeypatch):
    """A handful of mid-flight paths — worker spin-up would cost more than
    the run saves (team policy: full suite once at the batch gate)."""
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0]))

    qa_gate.run_gate(cwd=repo, targeted=["tests/test_x.py"], write_report=None)

    pytest_cmd = recorder[0][0]
    assert "-n" not in pytest_cmd
    # Targeted tier gets a shorter timeout than full (300s per test) and worker-restart disabled.
    assert "--timeout=300" in pytest_cmd
    assert "--timeout-method=thread" in pytest_cmd
    assert "--max-worker-restart=0" in pytest_cmd


def test_pythonpath_src_never_injected(repo, monkeypatch):
    """The gate must NOT add <root>/src to PYTHONPATH — that's the exact
    system-python footgun it exists to rule out: it leaks into
    test_installed_mode_gate's fresh wheel venvs and makes an installed
    build resolve agent_takkub from the checkout instead (fake packaging
    bug, gate run 2026-08-20-112822). A caller's own PYTHONPATH passes
    through untouched; resolution relies on the venv's editable install."""
    _make_complete_venv(repo)
    monkeypatch.setenv("PYTHONPATH", "/existing")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, write_report=False)

    _, env = recorder[0]
    assert str(repo / "src") not in env.get("PYTHONPATH", "").split(os.pathsep)
    assert env["PYTHONPATH"] == "/existing"


def test_v2_flags_forces_all_five_env_vars(repo, monkeypatch):
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, v2_flags=True, write_report=False)

    _, env = recorder[0]
    for name in qa_gate.V2_FLAG_ENV_VARS:
        assert env[name] == "1"


def test_v2_flags_off_by_default(repo, monkeypatch):
    _make_complete_venv(repo)
    for name in qa_gate.V2_FLAG_ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, write_report=False)

    _, env = recorder[0]
    for name in qa_gate.V2_FLAG_ENV_VARS:
        assert env.get(name) != "1"


def test_render_table_smoke(repo, monkeypatch):
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))
    report = qa_gate.run_gate(cwd=repo, write_report=False)

    table = qa_gate.render_table(report)
    assert "GATE: PASS" in table
    assert "pytest" in table and "ruff" in table and "lint-imports" in table


# ── #329: a tree with no Python in it ─────────────────────────────────────


@pytest.fixture
def node_repo(tmp_path):
    """A git repo that is a Node project and nothing else — no pyproject.toml,
    no tests/, exactly the saas_admin shape that used to die on
    `No module named pytest`."""
    root = tmp_path / "node-repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    (root / "package.json").write_text('{"scripts": {"test": "vitest run"}}', encoding="utf-8")
    (root / "tsconfig.json").write_text("{}", encoding="utf-8")
    (root / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)
    return root


class TestDetectProjectKind:
    def test_python_marker_wins_over_a_package_json(self, tmp_path) -> None:
        """A Python project that also carries package.json for tooling must
        still take the Python gate."""
        (tmp_path / "pyproject.toml").write_text("", encoding="utf-8")
        (tmp_path / "package.json").write_text("{}", encoding="utf-8")
        assert qa_gate.detect_project_kind(tmp_path) == "python"

    def test_a_bare_tests_dir_is_enough_to_count_as_python(self, tmp_path) -> None:
        """Refusing a Python project that merely packages itself unusually
        would be a worse failure than the one this replaces."""
        (tmp_path / "tests").mkdir()
        assert qa_gate.detect_project_kind(tmp_path) == "python"

    def test_node_project_with_a_tests_dir_is_node_1119(self, tmp_path) -> None:
        """package.json + tests/ and no Python config: the gate picked pytest
        and stopped on "No module named pytest"."""
        (tmp_path / "package.json").write_text("{}", encoding="utf-8")
        (tmp_path / "tests").mkdir()
        assert qa_gate.detect_project_kind(tmp_path) == "node"

    def test_node_markers(self, tmp_path) -> None:
        (tmp_path / "pnpm-workspace.yaml").write_text("", encoding="utf-8")
        assert qa_gate.detect_project_kind(tmp_path) == "node"

    def test_neither(self, tmp_path) -> None:
        assert qa_gate.detect_project_kind(tmp_path) == "unknown"


class TestNodeProjectGate:
    def test_auto_lint_failure_writes_report_and_runs_following_checks(
        self, node_repo, monkeypatch, tmp_path
    ):
        (node_repo / "package.json").write_text(
            '{"scripts":{"verify":"npm run lint && npm run typecheck && npm test",'
            '"typecheck":"tsc --noEmit","test":"vitest run"}}',
            encoding="utf-8",
        )
        monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: tmp_path / "runtime")
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], [1, 0, 0]))
        report = qa_gate.run_gate(cwd=node_repo, auto=True)
        assert not report.ok
        assert next(s for s in report.steps if s.name == "typecheck").ok
        assert next(s for s in report.steps if s.name == "test").ok
        assert report.report_path and report.report_path.is_file()
        assert next(s for s in report.steps if s.name == "verify").log_path.is_file()

    def test_runs_the_projects_own_checks_instead_of_pytest(self, node_repo, monkeypatch) -> None:
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        ran = [cmd for cmd, _env in recorder]
        assert not any("pytest" in " ".join(map(str, cmd)) for cmd in ran), (
            "a Node project must never be handed pytest — that IS #329"
        )
        assert any("tsc" in " ".join(map(str, cmd)) for cmd in ran)
        assert report.ok

    def test_a_failing_check_fails_the_gate_and_runs_independent_checks(
        self, node_repo, monkeypatch
    ) -> None:
        # detect step is free; the first real check fails.
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], [1]))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        assert not report.ok
        assert report.exit_code != 0
        assert any(s.name == "typecheck" and not s.skipped for s in report.steps)
        assert any(s.name == "test" and not s.skipped for s in report.steps)

    def test_targeted_paths_are_reported_as_ignored_not_swallowed(
        self, node_repo, monkeypatch
    ) -> None:
        """The original complaint: `--targeted apps/frontend ...` vanished with
        no word that it had done nothing."""
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(
            cwd=node_repo, targeted=["apps/frontend", "packages/ui"], write_report=False
        )

        note = next(s for s in report.steps if s.name == "targeted")
        assert note.skipped
        assert "apps/frontend" in note.detail

    def test_typecheck_red_fails_the_gate_even_when_test_would_pass(
        self, node_repo, monkeypatch
    ) -> None:
        """#368: vitest transpiles via esbuild and never sees a type error —
        a spec calling `new CustomerController(platform)` after the ctor
        grew a 2nd arg passed the old gate (`npm test` only) and went red at
        CI with TS2554. Typecheck now runs first; red there = gate FAIL."""
        recorder: list = []
        # rc sequence for the non-git calls: typecheck=1, (test would be 0)
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, [1, 0]))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        names = [s.name for s in report.steps]
        assert names.index("typecheck") < names.index("test")
        assert not report.ok
        assert next(s for s in report.steps if s.name == "typecheck").ok is False
        assert next(s for s in report.steps if s.name == "test").ok

    def test_verify_script_is_preferred_and_uses_the_lockfile_pm(
        self, node_repo, monkeypatch
    ) -> None:
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "turbo run test", "verify": "turbo run typecheck test"}}',
            encoding="utf-8",
        )
        (node_repo / "tsconfig.json").unlink()
        (node_repo / "pnpm-lock.yaml").write_text("", encoding="utf-8")
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))
        # #607: this test is about #600's force-full-output flags, not
        # platform-dependent concurrency capping — pin it off Windows so the
        # expected command shape is the same on every CI runner.
        monkeypatch.setattr(qa_gate, "_WIN", False)

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        ran = [cmd for cmd, _env in recorder]
        # #600: turbo-backed verify must force a real, fully-logged run.
        # #608: `--continue` so one workspace failing doesn't fail-fast-kill
        # every other workspace's task.
        assert len(ran) == 1 and ran[0][1:] == [
            "exec",
            "turbo",
            "run",
            "typecheck",
            "test",
            "--output-logs=full",
            "--force",
            "--continue",
        ]
        assert "pnpm" in str(ran[0][0])
        assert recorder[0][1].get("TURBO_FORCE") == "true"
        assert report.ok

    def test_targeted_still_typechecks_whole_project(self, node_repo, monkeypatch) -> None:
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))

        qa_gate.run_gate(cwd=node_repo, targeted=["src/x.ts"], write_report=False)

        assert any("tsc" in " ".join(map(str, cmd)) for cmd, _ in recorder)

    def test_db_preflight_fails_fast_before_the_test_check_but_typecheck_still_ran(
        self, node_repo, monkeypatch
    ) -> None:
        """#529: typecheck doesn't touch the DB — only `test` does — so a
        missing test DB must fail-fast right before `test`, not skip
        typecheck too."""
        closed = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        closed.close()
        monkeypatch.setenv("DATABASE_URL", f"postgres://u:p@127.0.0.1:{port}/x")
        recorder: list = []
        # rc for the one real check that runs before the DB preflight fires: typecheck=0
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, [0]))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        names = [s.name for s in report.steps]
        assert "test-db-preflight" in names
        preflight = next(s for s in report.steps if s.name == "test-db-preflight")
        assert preflight.ok is False
        typecheck = next(s for s in report.steps if s.name == "typecheck")
        assert typecheck.ok is True and not typecheck.skipped
        test_step = next(s for s in report.steps if s.name == "test")
        assert test_step.skipped is True
        assert not report.ok
        # `test` was never actually invoked once the preflight failed
        assert len(recorder) == 1

    def test_a_node_project_with_nothing_runnable_refuses_clearly(
        self, node_repo, monkeypatch
    ) -> None:
        (node_repo / "package.json").write_text('{"name": "x"}', encoding="utf-8")
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        assert not report.ok
        assert any("refuse" in s.detail for s in report.steps)


# ── #607/#608: Windows worker-pool timeout retry + turbo fail-fast/stale DB ─


class TestNodeConcurrencyAndWorkerTimeoutRetry:
    def test_windows_limits_turbo_concurrency(self, node_repo, monkeypatch) -> None:
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "turbo run test"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", True)
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))

        qa_gate.run_gate(cwd=node_repo, write_report=False)

        ran = [cmd for cmd, _env in recorder]
        assert len(ran) == 1 and "--concurrency=1" in ran[0]

    def test_non_windows_no_contention_leaves_concurrency_unlimited(
        self, node_repo, monkeypatch
    ) -> None:
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "turbo run test"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))

        qa_gate.run_gate(cwd=node_repo, write_report=False)

        ran = [cmd for cmd, _env in recorder]
        assert len(ran) == 1 and "--concurrency=1" not in ran[0]

    def test_worker_timeout_signature_retries_serial_and_passes(
        self, node_repo, monkeypatch
    ) -> None:
        """#607: a vitest-pool worker timeout alongside a real passed-tests
        summary is machine-load, not a regression — one serial retry, and it
        must count as PASS, not FAIL."""
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "turbo run test"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        real_run = subprocess.run
        calls = {"n": 0}

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            calls["n"] += 1
            if calls["n"] == 1:
                return _FakeCompleted(
                    1,
                    stdout="Tests  42 passed\n"
                    "[vitest-pool] Timeout waiting for worker to respond\n",
                )
            assert "--concurrency=1" in cmd  # the serial retry itself
            return _FakeCompleted(0, stdout="Tests  42 passed\n")

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        test_step = next(s for s in report.steps if s.name == "test")
        assert calls["n"] == 2
        assert test_step.ok is True
        assert "retry serial" in test_step.detail
        assert report.ok

    def test_worker_timeout_retry_preserves_attempt1_log(
        self, node_repo, monkeypatch, tmp_path
    ) -> None:
        """#607 H3: the retry must not silently overwrite attempt 1's log in
        place — it's copied aside to `<name>.attempt1.log` before the retry
        runs, and the final report detail must mention both rounds."""
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "turbo run test"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: tmp_path / "data-home" / "runtime")
        real_run = subprocess.run
        calls = {"n": 0}
        attempt1_output = "Tests  42 passed\n[vitest-pool] Timeout waiting for worker to respond\n"
        attempt2_output = "Tests  42 passed\n"

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            calls["n"] += 1
            if calls["n"] == 1:
                return _FakeCompleted(1, stdout=attempt1_output)
            assert "--concurrency=1" in cmd
            return _FakeCompleted(0, stdout=attempt2_output)

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, write_report=True)

        test_step = next(s for s in report.steps if s.name == "test")
        assert calls["n"] == 2
        assert test_step.ok is True
        assert "round 1 (worker timeout)" in test_step.detail
        assert "round 2 (retry serial)" in test_step.detail
        assert test_step.log_path is not None
        assert test_step.log_path.read_text(encoding="utf-8") == attempt2_output
        attempt1_log = test_step.log_path.with_name(
            f"{test_step.log_path.stem}.attempt1{test_step.log_path.suffix}"
        )
        assert attempt1_log.read_text(encoding="utf-8") == attempt1_output

    def test_worker_timeout_retries_serial_for_a_direct_non_turbo_vitest_script(
        self, node_repo, monkeypatch
    ) -> None:
        """Regression: a bare `vitest run` script's actual argv is `npm run
        test ...` — it never contains the literal word "vitest", so the
        retry-command builder must derive the runner from
        `_detect_node_test_runner` (package.json), not by sniffing the argv
        (caught only by a real, non-mocked run against a real npm/vitest
        shim — see the #607 manual verification)."""
        # node_repo's own package.json already has {"test": "vitest run"};
        # add a declared vitest version <4 so H4's version gate (#607) picks
        # the poolOptions flag family this test asserts on.
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "vitest run"}, "devDependencies": {"vitest": "^2.0.0"}}',
            encoding="utf-8",
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        real_run = subprocess.run
        calls = {"n": 0}

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            calls["n"] += 1
            if calls["n"] == 1:
                return _FakeCompleted(
                    1,
                    stdout="Tests  42 passed\n"
                    "[vitest-pool] Timeout waiting for worker to respond\n",
                )
            assert "--poolOptions.forks.maxForks=1" in cmd  # vitest single-fork serial retry
            return _FakeCompleted(0, stdout="Tests  42 passed\n")

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        test_step = next(s for s in report.steps if s.name == "test")
        assert calls["n"] == 2
        assert test_step.ok is True
        assert report.ok

    def test_worker_timeout_retry_uses_maxworkers_on_vitest4(
        self, node_repo, monkeypatch, tmp_path
    ) -> None:
        """#607 H4: Vitest 4 dropped `--poolOptions.forks.maxForks` — CLI
        parsing rejects it outright. The serial retry must use
        `--maxWorkers=N` once the declared vitest version is >=4, verified
        against a real Vitest 4.0.0/3.2.4 binary A/B (see the batch-2.1.9
        review fixture)."""
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "vitest run"}, "devDependencies": {"vitest": "^4.0.0"}}',
            encoding="utf-8",
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        real_run = subprocess.run
        calls = {"n": 0}

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            calls["n"] += 1
            if calls["n"] == 1:
                return _FakeCompleted(
                    1,
                    stdout="Tests  42 passed\n"
                    "[vitest-pool] Timeout waiting for worker to respond\n",
                )
            assert "--maxWorkers=1" in cmd
            assert "--poolOptions.forks.maxForks=1" not in cmd
            return _FakeCompleted(0, stdout="Tests  42 passed\n")

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        test_step = next(s for s in report.steps if s.name == "test")
        assert calls["n"] == 2
        assert test_step.ok is True
        assert report.ok

    def test_worker_timeout_retry_skipped_when_vitest_version_unknown(
        self, node_repo, monkeypatch
    ) -> None:
        """#607 H4: with no node_modules and no declared vitest version to
        read, guessing either flag family risks a hard CLI-parse failure —
        skip the retry (fail-safe) and stay FAIL rather than gamble."""
        # node_repo's own package.json is {"scripts": {"test": "vitest run"}}
        # with no devDependencies entry for vitest at all.
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        real_run = subprocess.run
        recorder: list = []

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            recorder.append(cmd)
            return _FakeCompleted(
                1,
                stdout="Tests  42 passed\n[vitest-pool] Timeout waiting for worker to respond\n",
            )

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        test_step = next(s for s in report.steps if s.name == "test")
        assert len(recorder) == 1  # no retry attempted — version unknown
        assert test_step.ok is False
        assert not report.ok

    def test_mixed_real_failure_and_worker_timeout_stays_fail_no_retry(
        self, node_repo, monkeypatch, tmp_path
    ) -> None:
        """#607 H3: a real assertion failure mixed into the same output as
        an unrelated worker-timeout signature must never be retried away —
        the retry's evidence would silently bury the original FAIL. The
        attempt's own log must also survive untouched (no retry ever ran to
        overwrite it)."""
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "turbo run test"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: tmp_path / "data-home" / "runtime")
        real_run = subprocess.run
        recorder: list = []
        mixed_output = (
            "FAIL authorization.test.ts: expected false to be true\n"
            "Tests  1 failed | 41 passed (42)\n"
            "[vitest-pool] Timeout waiting for worker to respond\n"
        )

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            recorder.append(cmd)
            return _FakeCompleted(1, stdout=mixed_output)

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, write_report=True)

        test_step = next(s for s in report.steps if s.name == "test")
        assert len(recorder) == 1  # no retry attempted
        assert test_step.ok is False
        assert not report.ok
        assert test_step.log_path is not None
        assert test_step.log_path.read_text(encoding="utf-8") == mixed_output
        attempt1_log = test_step.log_path.with_name(
            f"{test_step.log_path.stem}.attempt1{test_step.log_path.suffix}"
        )
        assert not attempt1_log.exists()  # never created — no retry happened

    def test_real_assertion_failure_is_not_retried(self, node_repo, monkeypatch) -> None:
        """A genuine red test (no worker-timeout signature) must stay FAIL
        and must NOT get a bonus retry attempt."""
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "turbo run test"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(qa_gate, "_WIN", False)
        recorder: list = []
        real_run = subprocess.run

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            recorder.append(cmd)
            return _FakeCompleted(1, stdout="Tests  1 failed, 41 passed\nFAIL src/x.test.ts\n")

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        test_step = next(s for s in report.steps if s.name == "test")
        assert len(recorder) == 1  # no retry attempted
        assert test_step.ok is False
        assert not report.ok


class TestNodeStaleTestDbMarker:
    def test_stale_marker_with_reset_script_runs_it_before_test(
        self, node_repo, monkeypatch
    ) -> None:
        """#608: a marker left over from a killed previous run must trigger
        the project's own reset script before `test` runs."""
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "vitest run", "db:test:reset": "prisma migrate reset --force"}}',
            encoding="utf-8",
        )
        (node_repo / "tsconfig.json").unlink()
        marker = qa_gate._node_test_marker_path(node_repo)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("99999999", encoding="utf-8")
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        names = [s.name for s in report.steps]
        assert names.index("test-db-reset") < names.index("test")
        reset_step = next(s for s in report.steps if s.name == "test-db-reset")
        assert reset_step.ok is True and not reset_step.skipped
        ran = [cmd for cmd, _env in recorder]
        assert any("db:test:reset" in cmd for cmd in ran)
        assert not marker.exists()  # cleared once the test step itself finished

    def test_stale_marker_without_reset_script_only_warns(self, node_repo, monkeypatch) -> None:
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "vitest run"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        (node_repo / "docker-compose.yml").write_text(
            "services:\n  test-db:\n    image: postgres:16\n", encoding="utf-8"
        )
        marker = qa_gate._node_test_marker_path(node_repo)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("99999999", encoding="utf-8")
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        reset_step = next(s for s in report.steps if s.name == "test-db-reset")
        assert reset_step.warn is True
        assert reset_step.skipped is True
        ran = [cmd for cmd, _env in recorder]
        assert not any("test-db-reset" in " ".join(map(str, cmd)) for cmd in ran)

    def test_no_marker_no_reset_step_at_all(self, node_repo, monkeypatch) -> None:
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "vitest run", "db:test:reset": "x"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        assert not any(s.name == "test-db-reset" for s in report.steps)

    def test_marker_with_no_db_signal_at_all_is_ignored(self, node_repo, monkeypatch) -> None:
        """A plain Node project with no reset script and no compose db
        service has nothing to reset — a leftover marker must not warn."""
        (node_repo / "package.json").write_text(
            '{"scripts": {"test": "vitest run"}}', encoding="utf-8"
        )
        (node_repo / "tsconfig.json").unlink()
        marker = qa_gate._node_test_marker_path(node_repo)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("99999999", encoding="utf-8")
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        assert not any(s.name == "test-db-reset" for s in report.steps)


# ── #469: Node gate wiring for the Prisma drift/checksum checks ───────────
# `prisma_gate.py` itself is unit-tested in `test_prisma_gate.py`; these only
# prove `_non_python_gate` calls into it at the right time and the result
# actually fails/passes the overall report.


@pytest.fixture
def node_repo_with_prisma(tmp_path):
    """Same shape as `node_repo`, plus one already-"applied" migration — on a
    branch literally named `main` so `check_migration_integrity`'s
    merge-base lookup is deterministic regardless of the machine's
    `init.defaultBranch`."""
    root = tmp_path / "node-prisma-repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    (root / "package.json").write_text('{"scripts": {"test": "vitest run"}}', encoding="utf-8")
    (root / "tsconfig.json").write_text("{}", encoding="utf-8")
    (root / "prisma").mkdir()
    (root / "prisma" / "schema.prisma").write_text("// v1\n", encoding="utf-8")
    mig_dir = root / "prisma" / "migrations" / "20260101000000_init"
    mig_dir.mkdir(parents=True)
    (mig_dir / "migration.sql").write_text("CREATE TABLE x (id INT);\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)
    return root


class TestNodePrismaGate:
    def test_no_prisma_project_has_no_prisma_steps_at_all(self, node_repo, monkeypatch) -> None:
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        assert not any(s.name.startswith("prisma-") for s in report.steps)

    def test_schema_drift_fails_the_gate(self, node_repo_with_prisma, monkeypatch) -> None:
        # rc sequence for non-git calls: prisma-drift=2 (diff detected), then
        # typecheck/test default to 0 via the empty-list fallback.
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], [2]))

        report = qa_gate.run_gate(cwd=node_repo_with_prisma, write_report=False)

        drift = next(s for s in report.steps if s.name == "prisma-drift")
        assert drift.ok is False
        assert drift.skipped is False
        assert not report.ok

    def test_modified_applied_migration_fails_the_gate(
        self, node_repo_with_prisma, monkeypatch
    ) -> None:
        mig_file = (
            node_repo_with_prisma
            / "prisma"
            / "migrations"
            / "20260101000000_init"
            / "migration.sql"
        )
        mig_file.write_text("CREATE TABLE x (id INT, extra TEXT);\n", encoding="utf-8")
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], [0]))  # prisma-drift passes

        report = qa_gate.run_gate(cwd=node_repo_with_prisma, write_report=False)

        integrity = next(s for s in report.steps if s.name == "prisma-migration-integrity")
        assert integrity.ok is False
        assert not report.ok

    def test_clean_prisma_project_passes_with_both_checks_present(
        self, node_repo_with_prisma, monkeypatch
    ) -> None:
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=node_repo_with_prisma, write_report=False)

        assert report.ok
        assert any(s.name == "prisma-drift" for s in report.steps)
        assert any(s.name == "prisma-migration-integrity" for s in report.steps)

    def test_style_only_auto_tier_never_runs_prisma_checks(
        self, node_repo_with_prisma, monkeypatch
    ) -> None:
        """#436 auto-tier: a style-only diff (untouched schema/migrations)
        must not even attempt the prisma checks."""
        (node_repo_with_prisma / "README.md").write_text("hello\n", encoding="utf-8")
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=node_repo_with_prisma, auto=True, write_report=False)

        assert not any(s.name.startswith("prisma-") for s in report.steps)


# ── #475: smoke test against a running stack, full tier only ──────────────
# `smoke_gate.py` itself is unit-tested in `test_smoke_gate.py`; these only
# prove `_non_python_gate`/`run_gate` call into it at the right time (and
# only the right time) and that its result actually fails/passes the report.


@pytest.fixture
def node_repo_with_smoke(tmp_path):
    """Same shape as `node_repo`, plus a `smoke` script and a docker-compose
    file — the two things #475's opt-in requires."""
    root = tmp_path / "node-smoke-repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    (root / "package.json").write_text(
        '{"scripts": {"test": "vitest run", "smoke": "playwright test smoke"}}',
        encoding="utf-8",
    )
    (root / "tsconfig.json").write_text("{}", encoding="utf-8")
    (root / "docker-compose.yml").write_text("", encoding="utf-8")
    (root / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)
    return root


def _smoke_fake_run_factory(recorder: list, *, compose_rc=0, compose_stdout="gw\n", script_rc=0):
    """Like `_fake_run_factory`, but tells `docker compose ps` and the smoke
    script itself apart from typecheck/test so each can be controlled
    independently."""
    real_run = subprocess.run

    def fake_run(cmd, **kwargs):
        if cmd[0] == "git":
            return real_run(cmd, **kwargs)
        recorder.append(cmd)
        if cmd[0] == "docker":
            return _FakeCompleted(compose_rc, stdout=compose_stdout)
        if cmd[-2:] == ["run", "smoke"]:
            return _FakeCompleted(script_rc, stdout="smoke output\n")
        return _FakeCompleted(0, stdout="fake tool output\n")

    return fake_run


class TestNodeSmokeGate:
    def test_no_smoke_step_when_no_script(self, node_repo, monkeypatch) -> None:
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=node_repo, write_report=False)

        assert not any(s.name == "smoke" for s in report.steps)

    def test_runs_and_passes_when_script_and_stack_present(
        self, node_repo_with_smoke, monkeypatch
    ) -> None:
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _smoke_fake_run_factory(recorder))

        report = qa_gate.run_gate(cwd=node_repo_with_smoke, write_report=False)

        smoke = next(s for s in report.steps if s.name == "smoke")
        assert smoke.ok is True
        assert smoke.skipped is False
        assert report.ok

    def test_a_failing_script_fails_the_gate(self, node_repo_with_smoke, monkeypatch) -> None:
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _smoke_fake_run_factory(recorder, script_rc=1))

        report = qa_gate.run_gate(cwd=node_repo_with_smoke, write_report=False)

        smoke = next(s for s in report.steps if s.name == "smoke")
        assert smoke.ok is False
        assert smoke.skipped is False
        assert not report.ok

    def test_skips_not_fails_when_stack_not_running(
        self, node_repo_with_smoke, monkeypatch
    ) -> None:
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _smoke_fake_run_factory(recorder, compose_stdout=""))

        report = qa_gate.run_gate(cwd=node_repo_with_smoke, write_report=False)

        smoke = next(s for s in report.steps if s.name == "smoke")
        assert smoke.ok is True
        assert smoke.skipped is True
        assert report.ok
        assert not any(cmd[-2:] == ["run", "smoke"] for cmd in recorder), (
            "stack not running — the smoke script itself must never be invoked"
        )

    def test_manual_targeted_never_runs_smoke(self, node_repo_with_smoke, monkeypatch) -> None:
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _smoke_fake_run_factory(recorder))

        report = qa_gate.run_gate(
            cwd=node_repo_with_smoke, targeted=["src/x.ts"], write_report=False
        )

        assert not any(s.name == "smoke" for s in report.steps)
        assert not any(cmd[0] == "docker" for cmd in recorder)

    def test_auto_targeted_tier_never_runs_smoke(self, node_repo_with_smoke, monkeypatch) -> None:
        (node_repo_with_smoke / "app").mkdir()
        (node_repo_with_smoke / "app" / "Menu.tsx").write_text("export {}", encoding="utf-8")
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _smoke_fake_run_factory(recorder))

        report = qa_gate.run_gate(cwd=node_repo_with_smoke, auto=True, write_report=False)

        tier_row = next(s for s in report.steps if s.name == "auto-tier")
        assert "targeted" in tier_row.detail
        assert not any(s.name == "smoke" for s in report.steps)
        assert not any(cmd[0] == "docker" for cmd in recorder)

    def test_auto_full_tier_runs_smoke(self, node_repo_with_smoke, monkeypatch) -> None:
        (node_repo_with_smoke / "app" / "api").mkdir(parents=True)
        (node_repo_with_smoke / "app" / "api" / "route.ts").write_text(
            "export {}", encoding="utf-8"
        )
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _smoke_fake_run_factory(recorder))

        report = qa_gate.run_gate(cwd=node_repo_with_smoke, auto=True, write_report=False)

        tier_row = next(s for s in report.steps if s.name == "auto-tier")
        assert "full" in tier_row.detail
        assert any(s.name == "smoke" for s in report.steps)

    def test_disabled_via_env_var(self, node_repo_with_smoke, monkeypatch) -> None:
        monkeypatch.setenv("TAKKUB_QA_SMOKE", "0")
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _smoke_fake_run_factory(recorder))

        report = qa_gate.run_gate(cwd=node_repo_with_smoke, write_report=False)

        assert not any(s.name == "smoke" for s in report.steps)
        assert not any(cmd[0] == "docker" for cmd in recorder)

    def test_skips_smoke_when_an_earlier_step_already_failed(
        self, node_repo_with_smoke, monkeypatch
    ) -> None:
        """A real stack hit is expensive — never pay for it once typecheck
        has already failed the gate."""
        recorder: list = []
        real_run = subprocess.run

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            recorder.append(cmd)
            if cmd[0] == "docker":
                return _FakeCompleted(0, stdout="gw\n")
            return _FakeCompleted(1, stdout="", stderr="type error")

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo_with_smoke, write_report=False)

        assert not report.ok
        assert not any(s.name == "smoke" for s in report.steps)
        assert not any(cmd[0] == "docker" for cmd in recorder)


# ── #349: PYTHONFAULTHANDLER default, memory sampling, native-abort detail ─


def test_pythonfaulthandler_defaults_on(repo, monkeypatch):
    monkeypatch.delenv("PYTHONFAULTHANDLER", raising=False)
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, write_report=False)

    _, env = recorder[0]
    assert env["PYTHONFAULTHANDLER"] == "1"


def test_pythonfaulthandler_explicit_override_preserved(repo, monkeypatch):
    monkeypatch.setenv("PYTHONFAULTHANDLER", "0")
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    qa_gate.run_gate(cwd=repo, write_report=False)

    _, env = recorder[0]
    assert env["PYTHONFAULTHANDLER"] == "0"


def test_memory_log_written_alongside_step_log(repo, monkeypatch):
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    report = qa_gate.run_gate(cwd=repo, write_report=True)

    pytest_step = next(s for s in report.steps if s.name == "pytest")
    assert pytest_step.memory_log_path is not None
    assert pytest_step.memory_log_path.exists()
    content = pytest_step.memory_log_path.read_text(encoding="utf-8")
    assert "system_available=" in content
    assert "subprocess_rss=" in content


def test_no_memory_log_when_report_not_written(repo, monkeypatch):
    _make_complete_venv(repo)
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

    report = qa_gate.run_gate(cwd=repo, write_report=False)

    assert next(s for s in report.steps if s.name == "pytest").memory_log_path is None


def test_sample_memory_line_never_raises(monkeypatch):
    import psutil

    def _boom(*a, **k):
        raise RuntimeError("permission denied")

    monkeypatch.setattr(psutil, "virtual_memory", _boom)
    line = qa_gate._sample_memory_line()
    assert "memory sample failed" in line


class TestSilentAbortDetection:
    def test_defined_pytest_exit_code_is_not_flagged_as_abort(self):
        # exit 1 = normal "tests failed", pytest's own documented code.
        assert not qa_gate._is_silent_pytest_abort("pytest", 1, "= 2 failed, 3 passed in 1.2s =")

    def test_undefined_exit_code_with_summary_is_not_flagged(self):
        # summary line present → pytest reached its own reporting, not an abort.
        assert not qa_gate._is_silent_pytest_abort("pytest", 127, "= 5 passed in 0.1s =")

    def test_undefined_exit_code_with_no_summary_is_the_349_signature(self):
        assert qa_gate._is_silent_pytest_abort("pytest", 127, "..F..s..\n(cut off, no summary)")

    def test_only_applies_to_the_pytest_step(self):
        assert not qa_gate._is_silent_pytest_abort("ruff", 127, "no summary here at all")

    def test_native_abort_marks_step_detail_and_points_at_349(self, repo, monkeypatch):
        _make_complete_venv(repo)
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [127]))

        report = qa_gate.run_gate(cwd=repo, write_report=False)

        pytest_step = next(s for s in report.steps if s.name == "pytest")
        assert pytest_step.ok is False
        assert pytest_step.returncode == 127
        assert "NATIVE ABORT" in pytest_step.detail
        assert "#349" in pytest_step.detail


class TestUnknownProjectGate:
    def test_refuses_with_a_readable_message_not_no_module_named_pytest(
        self, tmp_path, monkeypatch
    ) -> None:
        root = tmp_path / "plain"
        root.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=root, write_report=False)

        assert not report.ok
        detail = next(s for s in report.steps if s.name == "detect").detail
        assert "refuse" in detail
        assert "pyproject.toml" in detail and "package.json" in detail


# ── #401: a venv with `python` but no pytest/ruff/lint-imports on purpose ──


def _make_venv_missing(root, *missing_names: str):
    """A venv with `python` present but the named tools absent — the #401
    shape (e.g. a unittest-only project designed to run its tests in
    Docker), distinct from `test_venv_check_refuses_when_python_itself_is_
    missing`'s genuinely broken venv."""
    bin_dir = _bin_dir(root)
    bin_dir.mkdir(parents=True)
    ext = ".exe" if qa_gate._WIN else ""
    for name in ("python", "pytest", "ruff", "lint-imports"):
        if name in missing_names:
            continue
        (bin_dir / f"{name}{ext}").write_text("", encoding="utf-8")
    return bin_dir


class TestEnvGap:
    def test_venv_check_reports_gap_not_refuse_when_only_pytest_missing(self, repo) -> None:
        _make_venv_missing(repo, "pytest")
        vc = qa_gate._venv_check(_bin_dir(repo))
        assert vc.ok is True
        assert vc.env_gap is False  # venv-check itself is informational only
        assert "env gap" in vc.detail
        assert "pytest" in vc.detail

    def test_missing_pytest_with_no_tests_dir_is_env_gap(self, repo, monkeypatch) -> None:
        _make_venv_missing(repo, "pytest", "ruff", "lint-imports")
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, []))

        report = qa_gate.run_gate(cwd=repo, write_report=False)

        pytest_step = next(s for s in report.steps if s.name == "pytest")
        assert pytest_step.env_gap is True
        assert pytest_step.ok is True
        assert "ENV_GAP" in pytest_step.detail
        assert "pip install pytest" in pytest_step.detail
        # a real broken-venv refuse never shells out; an env gap likewise
        # never invokes the missing tool.
        assert recorder == []
        # ruff/lint-imports are independently missing too -> also ENV_GAP,
        # not skipped as a fail-fast cascade (nothing actually failed).
        ruff_step = next(s for s in report.steps if s.name == "ruff")
        li_step = next(s for s in report.steps if s.name == "lint-imports")
        assert ruff_step.env_gap is True
        assert li_step.env_gap is True
        assert report.ok is True
        assert report.env_gap is True
        assert report.exit_code == qa_gate.ENV_GAP_EXIT_CODE

    def test_missing_pytest_with_a_tests_dir_falls_back_to_unittest_discover(
        self, repo, monkeypatch
    ) -> None:
        _make_venv_missing(repo, "pytest", "ruff", "lint-imports")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_x.py").write_text("import unittest\n", encoding="utf-8")

        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0]))

        report = qa_gate.run_gate(cwd=repo, write_report=False)

        pytest_step = next(s for s in report.steps if s.name == "pytest")
        assert pytest_step.env_gap is False
        assert pytest_step.ok is True
        assert "unittest discover fallback" in pytest_step.detail
        assert len(recorder) == 1
        cmd = recorder[0][0]
        assert cmd[1:4] == ["-m", "unittest", "discover"]
        assert str(repo / "tests") in cmd

    def test_unittest_fallback_failure_still_fails_the_gate(self, repo, monkeypatch) -> None:
        """A real unittest failure in fallback mode must behave exactly like
        a real pytest failure — fail-fast, non-zero exit — not get waved
        through as an env gap."""
        _make_venv_missing(repo, "pytest")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_x.py").write_text("import unittest\n", encoding="utf-8")

        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [1]))

        report = qa_gate.run_gate(cwd=repo, write_report=False)

        pytest_step = next(s for s in report.steps if s.name == "pytest")
        assert pytest_step.env_gap is False
        assert pytest_step.ok is False
        assert next(s for s in report.steps if s.name == "ruff").skipped is True
        assert report.ok is False
        assert report.exit_code == 1

    def test_targeted_mode_notes_the_fallback_is_unnarrowed(self, repo, monkeypatch) -> None:
        _make_venv_missing(repo, "pytest")
        (repo / "tests").mkdir()
        (repo / "tests" / "test_x.py").write_text("import unittest\n", encoding="utf-8")
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0]))

        report = qa_gate.run_gate(cwd=repo, targeted=["tests/test_x.py"], write_report=None)

        pytest_step = next(s for s in report.steps if s.name == "pytest")
        assert "unnarrowed" in pytest_step.detail

    def test_missing_ruff_and_lint_imports_only_are_gap_after_pytest_passes(
        self, repo, monkeypatch
    ) -> None:
        bin_dir = _bin_dir(repo)
        bin_dir.mkdir(parents=True)
        ext = ".exe" if qa_gate._WIN else ""
        (bin_dir / f"python{ext}").write_text("", encoding="utf-8")
        (bin_dir / f"pytest{ext}").write_text("", encoding="utf-8")
        # ruff/lint-imports missing.
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0]))

        report = qa_gate.run_gate(cwd=repo, write_report=False)

        assert len(recorder) == 1  # only the real pytest call
        assert next(s for s in report.steps if s.name == "pytest").env_gap is False
        assert next(s for s in report.steps if s.name == "ruff").env_gap is True
        assert next(s for s in report.steps if s.name == "lint-imports").env_gap is True
        assert report.ok is True
        assert report.env_gap is True

    def test_render_table_shows_gap_label_and_footer_note(self, repo, monkeypatch) -> None:
        _make_venv_missing(repo, "pytest", "ruff", "lint-imports")
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory([], []))

        report = qa_gate.run_gate(cwd=repo, write_report=False)
        table = qa_gate.render_table(report)

        assert "GAP" in table
        assert "#401" in table
        assert "GATE: PASS" in table  # nothing genuinely failed

    def test_exec_prefix_bypasses_local_venv_and_env_gap_entirely(self, repo, monkeypatch) -> None:
        """#401's `--exec`: the target is trusted to own its own toolchain —
        no ENV_GAP detection, no local venv resolution, every command is
        prefixed verbatim."""
        # No .venv at all under repo — proves --exec doesn't need one.
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))

        report = qa_gate.run_gate(
            cwd=repo, write_report=False, exec_prefix=["docker", "compose", "exec", "-T", "gw"]
        )

        assert all(not s.env_gap for s in report.steps)
        assert report.ok is True
        assert len(recorder) == 3
        assert recorder[0][0][:5] == ["docker", "compose", "exec", "-T", "gw"]
        assert recorder[0][0][5] == "pytest"
        assert recorder[1][0][:6] == ["docker", "compose", "exec", "-T", "gw", "ruff"]
        assert recorder[2][0][:5] == ["docker", "compose", "exec", "-T", "gw"]
        assert recorder[2][0][5] == "lint-imports"

    def test_exec_prefix_missing_tool_on_target_is_a_real_fail_not_env_gap(
        self, repo, monkeypatch
    ) -> None:
        recorder: list = []
        monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [127]))

        report = qa_gate.run_gate(
            cwd=repo, write_report=False, exec_prefix=["docker", "compose", "exec", "-T", "gw"]
        )

        pytest_step = next(s for s in report.steps if s.name == "pytest")
        assert pytest_step.env_gap is False
        assert pytest_step.ok is False
        assert report.env_gap is False
        assert report.exit_code == 127


class TestLogStem:
    """#378: step names double as log filenames; `:` is illegal on NTFS and
    `/` is a path separator everywhere, so the full gate died before its
    first step on a Node monorepo (`typecheck:apps/admin`)."""

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("pytest", "pytest"),
            ("typecheck:apps/admin", "typecheck-apps-admin"),
            ("typecheck:packages/ui", "typecheck-packages-ui"),
            ("test:apps\\api", "test-apps-api"),
            ("lint-imports", "lint-imports"),
            ("weird name*?<>|", "weird-name"),
            ("", "step"),
        ],
    )
    def test_sanitised(self, name: str, expected: str) -> None:
        assert qa_gate._log_stem(name) == expected

    def test_run_step_writes_log_for_colon_slash_name(self, tmp_path, monkeypatch) -> None:
        log_dir = tmp_path / "exports"
        step = qa_gate._run_step(
            "typecheck:apps/admin",
            [sys.executable, "-c", "print('hi')"],
            dict(os.environ),
            tmp_path,
            log_dir,
        )
        assert step.log_path == log_dir / "typecheck-apps-admin.log"
        assert step.log_path.read_text(encoding="utf-8").strip() == "hi"
        assert (log_dir / "typecheck-apps-admin-memory.log").exists()


# ── #1093: a failed step must never end in GATE: PASS ───────────────────────


def _swallowing_pnpm(tmp_path) -> str:
    """Stand-in for pnpm's real behaviour: the script fails, but with bail off
    (`npm_config_bail=false` and no overriding flag) `pnpm run` exits 0."""
    fake = tmp_path / "fake_pnpm.py"
    fake.write_text(
        "import os, sys\n"
        "bail = os.environ.get('npm_config_bail') != 'false'\n"
        "sys.exit(1 if bail or '--config.bail=true' in sys.argv else 0)\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        shim = tmp_path / "pnpm.cmd"
        shim.write_text(f'@"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
    else:
        shim = tmp_path / "pnpm"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)
    return str(shim)


@pytest.mark.parametrize("bail_key", ["npm_config_bail", "NPM_CONFIG_BAIL"])
def test_step_exit_1_is_gate_fail_even_with_pnpm_bail_off(tmp_path, bail_key) -> None:
    env = {**os.environ, bail_key: "false"}
    step = qa_gate._run_step(
        "test", [_swallowing_pnpm(tmp_path), "run", "test"], env, tmp_path, None
    )
    report = qa_gate.GateReport(steps=[step])

    assert step.returncode == 1
    assert "GATE: FAIL" in qa_gate.render_table(report)


def test_step_exit_1_is_gate_fail(tmp_path) -> None:
    cmd = [sys.executable, "-c", "raise SystemExit(1)"]
    step = qa_gate._run_step("test", cmd, dict(os.environ), tmp_path, None)

    assert "GATE: FAIL" in qa_gate.render_table(qa_gate.GateReport(steps=[step]))


# ── #436: --auto picks the tier from the diff ────────────────────────────────


def _ignore_venv(root):
    """The fixture venv is untracked; a real project gitignores its own."""
    (root / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    _commit_all(root, "gitignore")


def _commit_all(root, msg="c"):
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=root, check=True)


def test_auto_style_only_diff_runs_no_test_suite(repo, monkeypatch):
    """A CSS/asset/wording-only diff is the #436 case — the gate must say so
    and run nothing, not the whole suite."""
    _make_complete_venv(repo)
    _ignore_venv(repo)
    (repo / "src" / "app.css").write_text(".x{padding:2px}", encoding="utf-8")
    (repo / "README.md").write_text("y", encoding="utf-8")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, []))

    report = qa_gate.run_gate(cwd=repo, auto=True)

    assert report.ok
    assert report.steps[0].name == "auto-tier"
    assert report.steps[0].detail.startswith("style:")
    assert report.steps[1].name == "tidy"
    assert recorder == []  # no pytest/ruff/lint-imports launched at all
    assert all(s.skipped for s in report.steps[2:])
    assert report.report_path is None


def test_auto_module_logic_runs_only_the_mapped_tests(repo, monkeypatch):
    _make_complete_venv(repo)
    _ignore_venv(repo)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_widget.py").write_text("def test_a(): pass", encoding="utf-8")
    _commit_all(repo)
    (repo / "src" / "widget.py").write_text("X = 2", encoding="utf-8")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0]))

    report = qa_gate.run_gate(cwd=repo, auto=True)

    assert report.steps[0].detail.startswith("targeted:")
    assert [s.name for s in report.steps] == ["auto-tier", "tidy", "venv-check", "pytest"]
    assert recorder[0][0][-1] == "tests/test_widget.py"
    assert report.report_path is None


def test_auto_source_without_a_test_widens_to_full(repo, monkeypatch):
    _make_complete_venv(repo)
    _ignore_venv(repo)
    (repo / "src" / "orphan.py").write_text("X = 2", encoding="utf-8")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))
    monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: repo.parent / "rt")

    report = qa_gate.run_gate(cwd=repo, auto=True)

    assert report.steps[0].detail.startswith("full:")
    assert [s.name for s in report.steps] == [
        "auto-tier",
        "tidy",
        "venv-check",
        "pytest",
        "ruff",
        "lint-imports",
    ]


def test_auto_prints_batch_scope_when_a_project_resolves(repo, monkeypatch, tmp_path):
    """#587 B3: `qa-gate --auto` must surface WHY the batch does/doesn't
    earn a full gate, reading straight from the ledger — not just from
    prose in a doc nobody re-checks at the moment it matters."""
    from agent_takkub import task_ledger

    monkeypatch.setattr(task_ledger, "RUNTIME_DIR", tmp_path)
    monkeypatch.setenv("TAKKUB_PROJECT", "demo")
    task_ledger.create_assignment(
        "demo", "backend", "/api", "auth rewrite", "goal", "feat", "claude", scope="deep"
    )

    _make_complete_venv(repo)
    _ignore_venv(repo)
    (repo / "src" / "app.css").write_text(".x{padding:2px}", encoding="utf-8")
    (repo / "README.md").write_text("y", encoding="utf-8")
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory([], []))

    report = qa_gate.run_gate(cwd=repo, auto=True)

    names = [s.name for s in report.steps]
    assert "batch-scope" in names
    step = report.steps[names.index("batch-scope")]
    assert "deep" in step.detail
    assert "demo" in step.detail


def test_auto_omits_batch_scope_when_no_project_resolves(repo, monkeypatch):
    """No `TAKKUB_PROJECT` and no active project (a raw checkout, or a
    human running qa-gate outside any cockpit pane) → no row, not a
    misleading default."""
    _make_complete_venv(repo)
    _ignore_venv(repo)
    (repo / "src" / "app.css").write_text(".x{padding:2px}", encoding="utf-8")
    (repo / "README.md").write_text("y", encoding="utf-8")
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory([], []))

    report = qa_gate.run_gate(cwd=repo, auto=True)

    assert "batch-scope" not in [s.name for s in report.steps]


def test_auto_tooling_or_schema_change_is_full_tier(repo, monkeypatch):
    _make_complete_venv(repo)
    (repo / "pyproject.toml").write_text('[project]\nname = "y"\n', encoding="utf-8")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0, 0, 0]))
    monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: repo.parent / "rt")

    report = qa_gate.run_gate(cwd=repo, auto=True)

    assert report.steps[0].detail.startswith("full:")
    assert "pyproject.toml" in report.steps[0].detail


def test_auto_clean_tree_reads_the_last_commit(repo):
    """After the specialist committed, the diff to gate is HEAD~1..HEAD."""
    (repo / "src" / "app.css").write_text(".x{}", encoding="utf-8")
    _commit_all(repo)
    tier = qa_gate.classify_diff(repo, "python")
    assert tier.tier == "style"
    assert tier.files == ["src/app.css"]


def test_auto_explicit_targeted_wins_over_auto(repo, monkeypatch):
    _make_complete_venv(repo)
    (repo / "src" / "app.css").write_text(".x{}", encoding="utf-8")
    recorder: list = []
    monkeypatch.setattr(qa_gate.subprocess, "run", _fake_run_factory(recorder, [0]))
    report = qa_gate.run_gate(cwd=repo, auto=True, targeted=["tests/test_x.py"])
    assert [s.name for s in report.steps] == ["venv-check", "pytest"]


def test_classify_node_style_vs_logic(tmp_path):
    root = tmp_path / "n"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "package.json").write_text('{"scripts": {"test": "vitest run"}}', encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "i"],
        cwd=root,
        check=True,
    )
    (root / "app").mkdir()
    (root / "app" / "menu.module.css").write_text(".m{}", encoding="utf-8")
    assert qa_gate.classify_diff(root, "node").tier == "style"
    (root / "app" / "Menu.tsx").write_text("export {}", encoding="utf-8")
    assert qa_gate.classify_diff(root, "node").tier == "targeted"
    (root / "app" / "api").mkdir()
    (root / "app" / "api" / "route.ts").write_text("export {}", encoding="utf-8")
    assert qa_gate.classify_diff(root, "node").tier == "full"


def test_auto_non_python_logic_change_widens_to_full_not_empty_targeted(repo, monkeypatch):
    """`--targeted []` would silently be a full pytest run with a 'targeted'
    label — a script/binary change must be called full out loud instead."""
    _make_complete_venv(repo)
    _ignore_venv(repo)
    (repo / "tools.sh").write_text("echo hi", encoding="utf-8")
    tier = qa_gate.classify_diff(repo, "python")
    assert tier.tier == "full"
    assert tier.targeted == []


# ── #482: Node targeted narrowing (jest/vitest --findRelatedTests) ──────────


def test_classify_node_detects_jest_and_narrows(tmp_path):
    root = tmp_path / "jest-repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "package.json").write_text('{"scripts": {"test": "jest"}}', encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "i"],
        cwd=root,
        check=True,
    )
    (root / "src").mkdir()
    (root / "src" / "widget.ts").write_text("export {}", encoding="utf-8")

    tier = qa_gate.classify_diff(root, "node")

    assert tier.tier == "targeted"
    assert tier.targeted == ["src/widget.ts"]
    assert "jest --findRelatedTests" in tier.reason


def test_classify_node_no_runner_detected_widens_to_full(tmp_path):
    """No jest/vitest to narrow with — must widen and say so, never quietly
    run everything under a 'targeted' label (#482)."""
    root = tmp_path / "no-runner-repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "package.json").write_text('{"scripts": {"test": "mocha"}}', encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "i"],
        cwd=root,
        check=True,
    )
    (root / "src").mkdir()
    (root / "src" / "widget.ts").write_text("export {}", encoding="utf-8")

    tier = qa_gate.classify_diff(root, "node")

    assert tier.tier == "full"
    assert "no jest/vitest detected" in tier.reason


def test_classify_node_verify_script_cannot_narrow_widens_to_full(tmp_path):
    """A `verify` script combines checks into one command — there's no place
    to inject --findRelatedTests, so this must widen too, not silently narrow
    only the `test` script while `verify` (what actually runs) stays full."""
    root = tmp_path / "verify-repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "package.json").write_text(
        '{"scripts": {"verify": "turbo run typecheck test", "test": "jest"}}',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "i"],
        cwd=root,
        check=True,
    )
    (root / "src").mkdir()
    (root / "src" / "widget.ts").write_text("export {}", encoding="utf-8")

    tier = qa_gate.classify_diff(root, "node")

    assert tier.tier == "full"
    assert "verify" in tier.reason


class TestNodeTargetedNarrowing:
    def test_narrows_test_to_related_files_and_keeps_typecheck_whole(
        self, node_repo, monkeypatch
    ) -> None:
        (node_repo / "app").mkdir()
        (node_repo / "app" / "Menu.tsx").write_text("export {}", encoding="utf-8")
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))

        report = qa_gate.run_gate(cwd=node_repo, auto=True, write_report=False)

        tier_row = next(s for s in report.steps if s.name == "auto-tier")
        assert "targeted" in tier_row.detail
        narrow_row = next(s for s in report.steps if s.name == "targeted")
        assert "narrowed" in narrow_row.detail
        assert any(s.name == "test:vitest-related" for s in report.steps)
        ran = [cmd for cmd, _env in recorder]
        matched = next(cmd for cmd in ran if "related" in cmd)
        assert "app/Menu.tsx" in matched
        assert any(
            "tsc" in " ".join(map(str, cmd)) or "typecheck" in " ".join(map(str, cmd))
            for cmd in ran
        )
        assert not any(s.name == "smoke" for s in report.steps)

    def test_related_cmd_passes_with_no_tests_for_both_runners(self) -> None:
        """Review 2026-09-23: vitest defaults passWithNoTests=false, so
        `vitest related` on a changed file no spec imports exits 1 ("No test
        files found") — a healthy diff failed the gate that the jest branch
        (which always carried the flag) passed."""
        for runner in ("jest", "vitest"):
            cmd = qa_gate._node_related_test_cmd("npm", runner, ["src/util.ts"])
            assert "--passWithNoTests" in cmd, runner
            assert cmd[-1] == "src/util.ts", runner

    def test_vitest_related_with_no_matching_spec_passes_the_gate(
        self, node_repo, monkeypatch
    ) -> None:
        """Same bug at gate level: the fake vitest behaves like the real one
        — exit 1 unless --passWithNoTests is on the command line."""
        (node_repo / "app").mkdir()
        (node_repo / "app" / "util.ts").write_text("export {}", encoding="utf-8")
        real_run = subprocess.run

        def fake_run(cmd, **kwargs):
            if cmd[0] == "git":
                return real_run(cmd, **kwargs)
            if "related" in cmd and "--passWithNoTests" not in cmd:
                return _FakeCompleted(1, stdout="No test files found, exiting with code 1\n")
            return _FakeCompleted(0, stdout="fake tool output\n")

        monkeypatch.setattr(subprocess, "run", fake_run)

        report = qa_gate.run_gate(cwd=node_repo, auto=True, write_report=False)

        related = next(s for s in report.steps if s.name == "test:vitest-related")
        assert related.ok, related.detail
        assert report.ok

    def test_never_acquires_the_full_gate_lock(self, node_repo, monkeypatch) -> None:
        (node_repo / "app").mkdir()
        (node_repo / "app" / "Menu.tsx").write_text("export {}", encoding="utf-8")
        monkeypatch.setattr(subprocess, "run", _fake_run_factory([], []))
        calls: list = []
        real_acquire = qa_gate.acquire_full_gate_lock

        def spy(*a, **kw):
            calls.append((a, kw))
            return real_acquire(*a, **kw)

        monkeypatch.setattr(qa_gate, "acquire_full_gate_lock", spy)

        qa_gate.run_gate(cwd=node_repo, auto=True, write_report=False)

        assert calls == [], "a narrowed Node targeted run must stay lock-free, like Python's"

    def test_falls_back_to_full_when_no_runner_and_says_so(self, node_repo, monkeypatch) -> None:
        """mocha (or anything that isn't jest/vitest) — `classify_diff` already
        widened to full tier; this proves `run_gate` actually runs the full
        set of checks rather than a silently-unnarrowed 'targeted' one."""
        (node_repo / "package.json").write_text('{"scripts": {"test": "mocha"}}', encoding="utf-8")
        _commit_all(node_repo)
        (node_repo / "app").mkdir()
        (node_repo / "app" / "Menu.tsx").write_text("export {}", encoding="utf-8")
        recorder: list = []
        monkeypatch.setattr(subprocess, "run", _fake_run_factory(recorder, []))
        monkeypatch.setattr(qa_gate, "_runtime_dir", lambda: node_repo.parent / "rt")

        report = qa_gate.run_gate(cwd=node_repo, auto=True)

        tier_row = next(s for s in report.steps if s.name == "auto-tier")
        assert "full" in tier_row.detail
        assert "no jest/vitest detected" in tier_row.detail
        assert not any(s.name.startswith("test:") and "related" in s.name for s in report.steps)


# ── #482: clean-tree auto-tier must widen past just HEAD~1..HEAD ────────────


def test_auto_clean_tree_widens_to_all_unpushed_commits_not_just_last(tmp_path):
    """Batch gate after merge: several unpushed commits exist and the diff to
    gate must be all of them, not just the last one — a style-only tail
    commit must not hide real logic changes further back (#482)."""
    bare = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)

    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "checkout", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t.test"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    (root / "README.md").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=root, check=True)
    subprocess.run(["git", "remote", "add", "origin", str(bare)], cwd=root, check=True)
    subprocess.run(["git", "push", "-q", "-u", "origin", "main"], cwd=root, check=True)
    subprocess.run(
        ["git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"],
        cwd=root,
        check=True,
    )

    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("X = 1", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "logic change"], cwd=root, check=True)

    (root / "README.md").write_text("y", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "docs tweak"], cwd=root, check=True)

    files, source = qa_gate._changed_files(root)

    assert set(files) == {"src/app.py", "README.md"}
    assert "unpushed commits" in source


def test_auto_clean_tree_with_nothing_anywhere_recommends_full(repo):
    """A single-commit repo with no remote and a clean tree: HEAD~1 doesn't
    even exist. Must say plainly that nothing was found and to run full
    directly — never silently pass as a style-only diff (#482)."""
    tier = qa_gate.classify_diff(repo, "python")

    assert tier.tier == "none"
    assert "run" in tier.reason and "full" in tier.reason


def test_auto_none_tier_skip_message_differs_from_style(repo):
    report = qa_gate.run_gate(cwd=repo, auto=True)

    pytest_skip = next(s for s in report.steps if s.name == "pytest")
    assert "nothing to gate" in pytest_skip.detail
    assert "no logic changed" not in pytest_skip.detail


@pytest.mark.parametrize("config", ["pnpm-workspace.yaml", ".npmrc"])
def test_bail_false_project_fails_on_log_signature_and_warns(tmp_path, config):
    """#1093: nested `pnpm run` under bail:false exits 0 — the log is the evidence."""
    cmd = [sys.executable, "-c", "print('Tests:       7 failed, 1903 passed, 1910 total')"]
    env = dict(os.environ)
    (tmp_path / ".git").mkdir()
    assert qa_gate._run_step("test", cmd, env, tmp_path, None).ok
    (tmp_path / config).write_text("bail: false\n" if "yaml" in config else "bail=false\n")
    step = qa_gate._run_step("test", cmd, env, tmp_path, None)
    assert not step.ok
    table = qa_gate.render_table(qa_gate.GateReport(steps=[step]))
    assert "GATE: FAIL" in table and "bail:false" in table
