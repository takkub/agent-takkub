"""#1094: after a batch passed once, a low/cosmetic fix must not cost another
full round; the refusal is enforced in code and never asks the user."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from agent_takkub import (
    backlog,
    cli,
    config,
    decide,
    secret_redact,
    task_scope,
    typesafe_bridge,
    verify_ladder,
)
from agent_takkub.orchestrator import Orchestrator

PROJECT = "ladder-test"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RUNTIME_DIR", tmp_path / "runtime")
    monkeypatch.setattr(verify_ladder, "batch_key", lambda project: "2026-12-11|batch")
    for name in ("TAKKUB_ROLE", "TAKKUB_PROJECT"):
        monkeypatch.delenv(name, raising=False)


def _git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")
    _write(root, "web/style.css", "a {}\n")
    _write(root, "api/schema.prisma", "model A {}\n")
    _write(root, "api/users.service.ts", "export const a = 1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "init")
    return root


def _write(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("files", "level"),
    [
        (["web/app.scss", "web/locales/th.json", "docs/a.md", "public/logo.png"], "visual"),
        (["api/users.service.ts", "web/app.css"], "targeted"),
        (["something.unknown"], "targeted"),
        (["web/app.css", "prisma/schema.prisma"], "full"),
        (["api/auth/guard.ts"], "full"),
        (["src/authService.ts"], "full"),
        (["db/migrations/001_init.sql"], "full"),
        (["pnpm-lock.yaml"], "full"),
        (["package.json"], "full"),
        (["apps/api/Dockerfile"], "full"),
        (["docker-compose.yml"], "full"),
        ([".github/workflows/ci.yml"], "full"),
        ([], "visual"),
        (None, "targeted"),
    ],
)
def test_levels_by_file(files, level):
    assert verify_ladder.classify_changes(files)[0] == level


def test_a_component_is_never_visual_and_pre_deploy_is_full():
    assert verify_ladder.classify_changes(["a.tsx"])[0] == "targeted"
    assert verify_ladder.classify_changes(["a.css"], task="ตรวจก่อน deploy")[0] == "full"


def _passed(cwd, *keys):
    for kind, role in keys:
        verify_ladder.record_pass(PROJECT, kind, cwd, role=role)


def test_incident_low_fix_does_not_buy_another_full_round(repo):
    cwd = str(repo)
    assert verify_ladder.check_repeat(PROJECT, "e2e", role="qa", cwd=cwd).allowed
    _passed(cwd, ("gate", ""))
    verify_ladder.start_round(PROJECT, "qa", "e2e", cwd)
    verify_ladder.finish_round(PROJECT, "qa", True)

    _write(repo, "web/style.css", "a { color: red }\n")
    for kind in ("e2e", "gate"):
        denied = verify_ladder.check_repeat(PROJECT, kind, role="qa", cwd=cwd)
        assert not denied.allowed, kind
        assert denied.level == "visual"
        assert "--full-reason" in denied.message

    _write(repo, "api/users.service.ts", "export const a = 2\n")
    denied = verify_ladder.check_repeat(PROJECT, "e2e", role="qa#2", cwd=cwd)
    assert denied.level == "targeted"
    assert "api/users.service.ts" in denied.message

    _write(repo, "api/schema.prisma", "model B {}\n")
    assert verify_ladder.check_repeat(PROJECT, "e2e", role="qa", cwd=cwd).allowed


def test_what_was_dirty_at_the_pass_is_not_a_change_since(repo):
    _write(repo, "api/schema.prisma", "model A2 {}\n")
    verify_ladder.record_pass(PROJECT, "e2e", str(repo), role="qa")
    assert verify_ladder.current_level(PROJECT, str(repo))[2] == []
    _git(repo, "commit", "-qam", "lead commits the passed tree")
    assert verify_ladder.current_level(PROJECT, str(repo))[2] == []


def test_override_needs_a_real_reason_and_is_kept(repo):
    cwd = str(repo)
    verify_ladder.record_pass(PROJECT, "e2e", cwd, role="qa")
    _write(repo, "web/style.css", "a { color: blue }\n")
    assert not verify_ladder.check_repeat(
        PROJECT, "e2e", role="qa", full_reason="สั้น", cwd=cwd
    ).allowed
    reason = "ลูกค้าจะเดโมพรุ่งนี้ เช้า"
    assert verify_ladder.check_repeat(
        PROJECT, "e2e", role="qa", full_reason=reason, cwd=cwd
    ).allowed
    # read back from disk: survives a restart and a change of Lead provider
    state = verify_ladder.load(PROJECT)
    assert state["passes"]["e2e:qa"]["tokens"] == "unsupported"
    assert [r["reason"] for r in state["log"] if r["action"] == "override"] == [reason]
    summary = verify_ladder.summary(PROJECT)
    assert "override e2e" in summary and "unsupported" in summary


def test_a_new_batch_starts_clean(repo, monkeypatch):
    verify_ladder.record_pass(PROJECT, "e2e", str(repo), role="qa")
    monkeypatch.setattr(verify_ladder, "batch_key", lambda project: "2026-12-12|next")
    assert verify_ladder.check_repeat(PROJECT, "e2e", role="qa", cwd=str(repo)).allowed


@pytest.mark.parametrize(
    ("plan", "reports", "recorded"),
    [
        (False, [("qa#1", True), ("qa#2", False)], False),
        (False, [("qa#1", False), ("qa#2", True)], False),
        (False, [("qa#1", True), ("qa#2", True)], True),
        (False, [("qa", True)], True),  # subagent fan-out: one pane, one done
        (True, [("qa", True)], False),  # the planner verifies nothing
        (True, [("qa", True), ("qa#1", True)], True),
    ],
)
def test_when_a_round_counts_as_passed(repo, plan, reports, recorded):
    verify_ladder.start_round(PROJECT, "qa", "e2e", str(repo), plan=plan)
    for role, ok in reports:
        verify_ladder.finish_round(PROJECT, role, ok)
    assert ("e2e:qa" in verify_ladder.load(PROJECT)["passes"]) is recorded


def test_a_round_never_run_is_never_refused(repo):
    cwd = str(repo)
    _passed(cwd, ("e2e", "qa"))
    # another checker, tester and gate have not run yet in this batch
    for kind, role in (("e2e", "critic"), ("e2e", "tester"), ("gate", "")):
        assert verify_ladder.check_repeat(PROJECT, kind, role=role, cwd=cwd).allowed
    _passed(cwd, ("gate", ""))
    assert not verify_ladder.check_repeat(PROJECT, "gate", cwd=cwd).allowed


@pytest.mark.parametrize(
    ("role", "kind"),
    [("qa", "e2e"), ("critic#2", "e2e"), ("devops", None), ("frontend", None), ("reviewer", None)],
)
def test_which_assigns_are_full_rounds(role, kind):
    assert verify_ladder.round_kind(role) == kind


def _args(argv):
    return cli.build_parser().parse_args(argv)


def test_assign_of_a_second_qa_round_is_refused_before_any_request(repo, monkeypatch):
    monkeypatch.setenv("TAKKUB_PROJECT", PROJECT)
    verify_ladder.record_pass(PROJECT, "e2e", str(repo), role="qa")
    _write(repo, "web/style.css", "a { color: red }\n")
    monkeypatch.chdir(repo)
    sent = []
    monkeypatch.setattr(cli, "_request", lambda payload: sent.append(payload) or {"ok": True})
    for argv in (
        ["assign", "--role", "qa", "--cwd", str(repo), "ตรวจซ้ำ"],
        ["assign", "--role", "reviewer", "--mode", "e2e", "--cwd", str(repo), "ตรวจซ้ำ"],
        ["e2e", "--cwd", str(repo), "ตรวจซ้ำ"],
        ["backlog", "assign", "abc123", "--role", "qa"],
    ):
        args = _args(argv)
        resp = args.func(args)
        assert resp["ok"] is False and resp["exit_code"] == 4, argv
        assert "--full-reason" in resp["msg"]
    assert sent == []


def test_parser_takes_the_override_flag():
    assert _args(["assign", "--role", "qa", "--full-reason", "x" * 12, "t"]).full_reason
    assert _args(["qa-gate", "--full-reason", "x" * 12]).full_reason
    assert _args(["verify-level", "--summary"]).summary


@pytest.mark.parametrize(
    ("changed", "ran", "ok"),
    [
        (("web/style.css",), [], False),  # visual: skipped, not a pass
        (("api/jobs.py", "web/style.css"), [(["tests/test_jobs.py"], False)], True),
        (("api/users.service.ts",), [], False),  # nothing to narrow to: refused
        (("api/schema.prisma",), [(None, True)], True),  # full-tier: runs
    ],
)
def test_second_gate_is_lowered(repo, monkeypatch, changed, ran, ok):
    from agent_takkub import qa_gate

    monkeypatch.setenv("TAKKUB_PROJECT", PROJECT)
    monkeypatch.chdir(repo)
    verify_ladder.record_pass(PROJECT, "gate", str(repo))
    for name in changed:
        _write(repo, name, "changed = 1\n")
    if changed[0] == "api/jobs.py":
        _write(repo, "tests/test_jobs.py", "")  # itself part of the change set
    calls = []

    def fake_gate(**kwargs):
        calls.append((kwargs["targeted"], kwargs["auto"]))
        return SimpleNamespace(
            ok=True, env_gap=False, partial=False, exit_code=0, steps=[], report_path=None
        )

    monkeypatch.setattr(qa_gate, "run_gate", fake_gate)
    monkeypatch.setattr(qa_gate, "render_table", lambda report: "")
    resp = cli.cmd_qa_gate(_args(["qa-gate", "--auto"]))
    assert calls == ran
    assert resp["ok"] is ok


REVIEWER_NOTE = """STATUS: PASS
MUST-FIX (medium+):
- ไม่มี
BACKLOG (low/observation):
- ระยะห่างปุ่มไม่เท่ากัน
- คำสะกดในหน้า help
"""
QA_NOTE = """## MUST-FIX (medium+)
- กดบันทึกแล้วขึ้น 500
## BACKLOG (low/observation)
1. สีเส้นขอบจาง
EVIDENCE: shots/a.png
"""


def test_split_findings():
    assert verify_ladder.split_findings(REVIEWER_NOTE) == (
        [],
        ["ระยะห่างปุ่มไม่เท่ากัน", "คำสะกดในหน้า help"],
        True,
    )
    assert verify_ladder.split_findings(QA_NOTE) == (
        ["กดบันทึกแล้วขึ้น 500"],
        ["สีเส้นขอบจาง"],
        True,
    )
    assert verify_ladder.split_findings("PASS ทั้งหมด") == ([], [], False)


def test_lows_become_one_card_and_a_notice_line(monkeypatch):
    cards: list[dict] = []
    monkeypatch.setattr(backlog, "list_items", lambda project: cards)
    monkeypatch.setattr(
        backlog,
        "add_item",
        lambda project, title, **kw: cards.append({"id": "abcdef123456", **kw}) or cards[-1],
    )
    orch = SimpleNamespace()
    for _ in range(2):
        lines = Orchestrator._verify_ladder_lines(orch, PROJECT, "reviewer", REVIEWER_NOTE)
        assert lines[0].startswith("MUST-FIX 0 · BACKLOG 2 → การ์ด abcdef12")
    assert len(cards) == 1 and cards[0]["severity"] == "low"


@pytest.mark.parametrize(("note", "failed"), [(REVIEWER_NOTE, False), (QA_NOTE, True)])
def test_checker_fail_with_only_lows_reads_as_pass(monkeypatch, note, failed):
    monkeypatch.setenv("TAKKUB_ROLE", "qa")
    args = SimpleNamespace(fail=True)
    cli._verify_before_done(note, args)
    assert args.fail is failed


def test_fixer_done_carries_the_level_to_lead(repo, monkeypatch):
    monkeypatch.setenv("TAKKUB_ROLE", "frontend")
    monkeypatch.setenv("TAKKUB_PROJECT", PROJECT)
    monkeypatch.chdir(repo)
    verify_ladder.record_pass(PROJECT, "e2e", str(repo), role="qa")
    _write(repo, "web/style.css", "a { color: red }\n")
    cli._verify_before_done("แก้แล้ว", SimpleNamespace(fail=False))
    lines = Orchestrator._verify_ladder_lines(SimpleNamespace(), PROJECT, "frontend", "x")
    assert len(lines) == 1 and lines[0].startswith("🪜 verify: visual — ")
    assert Orchestrator._verify_ladder_lines(SimpleNamespace(), PROJECT, "frontend", "x") == []


def test_checker_task_gets_the_report_format_once():
    task = verify_ladder.add_report_format("ตรวจ", "qa#2")
    assert "BACKLOG (low/observation)" in task
    assert verify_ladder.add_report_format(task, "qa") == task
    assert verify_ladder.add_report_format("ทำ", "backend") == "ทำ"


# ── review round 1 (B1/B3/S2/S3/S4) ──────────────────────────────────────────

_LOWS = "\nBACKLOG (low/observation):\n- ระยะห่างปุ่ม\n"


@pytest.mark.parametrize(
    "findings",
    [
        "MUST-FIX:\n### Security\n- SQL injection",
        "MUST-FIX:\n**Auth**\n- token leak",
        "MUST-FIX:\nXSS: unescaped input at a.py:3",
        "MUST-FIX - login returns 500",
        "MUST-FIX — login returns 500",
        "1. MUST-FIX: login 500",
        "FAIL login 500",
        "",
        "BLOCKER: x\nMUST-FIX: ไม่มี",
        "MUST-FIX: ไม่มี\nREMAINING: login ยัง 500",
        "STATUS: FAILED - login 500\nMUST-FIX: ไม่มี",
        "MUST-FIX: ไม่มี\nBACKLOG:\n- x\n## BLOCKER\n- login 500",
        "MUST-FIX: ไม่มี\nBACKLOG:\n- x\nlogin 500 ด้วย",
    ],
)
def test_a_fail_that_cannot_be_read_stays_failed(monkeypatch, findings):
    monkeypatch.setenv("TAKKUB_ROLE", "qa")
    args = SimpleNamespace(fail=True)
    cli._verify_before_done(findings + _LOWS, args)
    assert args.fail is True


def test_a_full_report_with_only_lows_is_still_a_pass():
    note = (
        "[task ab12] STATUS: FAILED\nMUST-FIX (medium+):\n- ไม่มี\n"
        + _LOWS
        + "CHANGED: ไม่มี\nEVIDENCE: เปิดหน้า /help แล้ว\n- shots/a.png\nREMOVED: None\nREMAINING: None\n"
    )
    assert verify_ladder.backlog_only(note)


def test_edits_made_while_the_checker_ran_are_not_verified(repo):
    cwd = str(repo)
    verify_ladder.start_round(PROJECT, "qa", "e2e", cwd)
    _write(repo, "api/auth.py", "x = 1\n")
    verify_ladder.finish_round(PROJECT, "qa", True)
    assert verify_ladder.check_repeat(PROJECT, "e2e", role="qa", cwd=cwd).allowed


def test_a_sibling_repo_of_the_project_is_part_of_the_snapshot(repo, tmp_path, monkeypatch):
    sibling = tmp_path / "api"
    sibling.mkdir()
    _git(sibling, "init", "-q")
    _git(
        sibling,
        "-c",
        "user.email=t@example.invalid",
        "-c",
        "user.name=t",
        "commit",
        "-qm",
        "init",
        "--allow-empty",
    )
    projects = {"projects": {PROJECT: {"paths": {"web": str(repo), "api": str(sibling)}}}}
    monkeypatch.setattr(config, "load_projects", lambda: projects)
    verify_ladder.record_pass(PROJECT, "e2e", str(repo), role="qa")
    _write(sibling, "auth.py", "x = 1\n")
    assert verify_ladder.check_repeat(PROJECT, "e2e", role="qa", cwd=str(repo)).allowed


def test_a_repo_the_pass_never_saw_means_never_verified(repo, tmp_path):
    verify_ladder.record_pass(PROJECT, "e2e", str(repo), role="qa")
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    assert verify_ladder.check_repeat(PROJECT, "e2e", role="qa", cwd=str(other)).allowed


@pytest.mark.parametrize(
    "name",
    "requirements/prod.txt constraints.txt CMakeLists.txt composer.lock Pipfile.lock pom.xml "
    "build.gradle app.csproj .npmrc vercel.json azure-pipelines.yml Containerfile Caddyfile "
    "deploy.sh middleware.ts roles.guard.ts rbac.ts acl.py JWTStrategy.ts models.py".split(),
)
def test_risky_files_are_full(name):
    assert verify_ladder.classify_file(name) == "full"


@pytest.mark.parametrize(
    "task",
    [
        "แก้การตัดเงินกระเป๋า wallet",
        "ปรับโครงสร้างตาราง orders",
        "ลบข้อมูลลูกค้าเก่าทิ้ง",
        "add column to users table",
        "เพิ่มคอลัมน์ในตารางลูกค้า",
        "change how we verify passwords",
        "this is not a tiny change: delete old customer records",
        "refund flow for failed orders",
    ],
)
def test_money_tables_and_deletion_stay_deep(task):
    assert task_scope.has_risk_evidence(task)
    assert task_scope.classify(task).scope == "deep"


def test_tiny_is_a_label_not_a_word_in_a_sentence():
    assert task_scope._explicit_scope_marker("W340 tiny: ปรับปุ่ม") == "tiny"
    assert task_scope._explicit_scope_marker("ปรับสีปุ่ม (tiny)") == "tiny"
    for headline in ("this is not a tiny change: rework storage", "ขยายปุ่ม tiny และเขียนระบบใหม่"):
        assert task_scope._explicit_scope_marker(headline) is None


def test_a_screen_dump_hides_secrets():
    screen = "\n".join(
        [
            "DATABASE_URL=postgres://app:S3cretPass99@db/x",
            "Authorization: Bearer abc.def-ghi_jkl123",
            "│ export API_TOKEN=zzz111yyy222",
            "> MY_SECRET=qqq333www444",
            "curl -u admin:hunter2pass http://x",
            "env value wrapped: KNOWNVAL",
            "│ UE-9988776655",
        ]
    )
    out = secret_redact.redact_screen(screen, [("SESSION_KEY", "KNOWNVALUE-9988776655")])
    for secret in (
        "S3cretPass99",
        "abc.def",
        "zzz111",
        "qqq333",
        "hunter2",
        "KNOWNVAL",
        "9988776655",
    ):
        assert secret not in out, secret


# ── task size (W340 / W347) ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("task", "jev", "expected"),
    [
        ("W340 tiny: ปรับระยะห่างปุ่มในหน้า wallet", ("deep", 0.73), "tiny"),
        ("W347 เปลี่ยนรูป banner หน้าแรกเป็นรูปใหม่", ("deep", 0.48), "normal"),
        ("แก้ CSS การ์ดให้ชิดซ้าย", ("deep", 0.90), "normal"),
        ("tiny: เพิ่ม column ใน database schema และ migration", ("deep", 0.90), "deep"),
        ("แก้ระบบ auth token refresh", ("normal", 0.40), "deep"),
    ],
)
def test_deep_needs_evidence(monkeypatch, task, jev, expected):
    monkeypatch.setattr(decide, "mode", lambda: "on")
    monkeypatch.setattr(decide, "_on_qt_main_thread", lambda: False)
    monkeypatch.setattr(decide, "_log", lambda *a, **k: None)
    monkeypatch.setattr(typesafe_bridge, "available", lambda: True)
    monkeypatch.setattr(decide, "_ask_jev", lambda text: (*jev, None, 1, "m"))
    assert decide.scope(task).scope == expected


# ── bg-wait ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("cpu_step", "warned"), [(5.0, False), (0.0, True)])
def test_bg_wait_warns_only_when_the_job_is_flat(monkeypatch, cpu_step, warned):
    from agent_takkub import bg_pool, orchestrator
    from agent_takkub.spawn_engine import PaneState

    monkeypatch.setattr(bg_pool, "submit", lambda fn, *a: fn(*a))
    monkeypatch.setattr(orchestrator, "_log_event", lambda *a, **k: None)
    cpu = {"t": 0.0}

    def snapshot(project, role, session, *, sync):
        cpu["t"] += cpu_step
        return {101: cpu["t"]}

    notices: list[str] = []
    orch = SimpleNamespace(
        _live_non_scaffolding_children_cpu_snapshot=snapshot,
        _notify_lead=lambda project, text, **kw: notices.append(text),
    )
    orch._sample_background_cpu = lambda *a: Orchestrator._sample_background_cpu(orch, *a)
    session = SimpleNamespace(
        is_at_ready_prompt_cached=lambda: True, has_background_work=lambda: True
    )
    pane = SimpleNamespace(session=session, state="working")
    ps = PaneState()
    for tick in range(0, 1900, 30):
        Orchestrator._track_background_wait(orch, PROJECT, "qa", pane, ps, 1000.0 + tick)
    assert bool(notices) is warned
