"""#1078: a normal FAIL report was delivered as `[qa BLOCKED]` "missing
credential", flagged "missing EVIDENCE", and sent twice.
#1079: browser windows piled up on the user's desktop during a long QA task."""

from __future__ import annotations

import json
import pathlib

import pytest

from agent_takkub import agent_browser
from agent_takkub import shared_dev_tools as sdt
from agent_takkub.lead_inbox import done_roles_in_notice
from agent_takkub.orchestrator_text import done_report_warnings
from agent_takkub.routing_planner import classify_blocked

# The field note, shortened: everything passed except one finding.
_FAIL_NOTE = (
    "STATUS: FAIL เล็ก 1 ข้อ (verdict 4/5) · ผ่านทั้ง A (เมนูลูกค้า ค้นหา ตัวกรอง drawer 429 "
    "สิทธิ์ 3 บทบาท mobile) · FAIL: หลังพนักงานเคลียร์ ลูกค้าไม่ได้แจ้งเตือนบนเว็บ · "
    "ไม่ได้ตรวจ: LINE push จริง · EVIDENCE report C:/x/w107-e2e.md shots .../w107-01.png · "
    "CHANGED: None (repo สะอาด) · REMOVED: stack w107 ลบแล้ว · REMAINING: ตัดสินเรื่องแจ้งเตือน"
)


def test_fail_report_with_a_finding_is_not_a_credential_blocker() -> None:
    assert classify_blocked(_FAIL_NOTE) == (False, "")


@pytest.mark.parametrize(
    "note",
    [
        "ตัวกรอง drawer 429 สิทธิ์ 3 บทบาท",  # รอ inside กรอง
        "ค่าของ token ผิด",  # ขอ inside ของ
        "รองรับสิทธิ์ 3 แบบ",
        "ขอบเขตของ permission ผิด",
        "รอบแรก login ผ่าน",
        "verdict 3/5 — ไม่มีรหัสผ่านก็เข้าได้ (บั๊ก)",  # the flow ran: a finding
    ],
)
def test_word_fragments_and_ran_verdicts_are_not_blockers(note: str) -> None:
    assert classify_blocked(note)[0] is False, note


@pytest.mark.parametrize(
    "note",
    [
        "ต้องรอรหัสผ่านจากเจ้าของ",
        "รอ token จากลูกค้า",
        "รอบัญชีทดสอบ",
        "ขอสิทธิ์เข้า staging ก่อน",
        "ยังรอสิทธิ์อยู่",
        "สร้าง tenant ไม่ได้เพราะไม่มีรหัสผ่าน super admin",
    ],
)
def test_real_absence_cues_still_block(note: str) -> None:
    assert classify_blocked(note)[0] is True, note


def test_dot_separated_evidence_section_without_colon_counts() -> None:
    assert done_report_warnings(_FAIL_NOTE) == []


def test_blocked_notice_counts_as_a_delivered_done_report() -> None:
    assert done_roles_in_notice("[qa BLOCKED] STATUS: FAIL ...") == {"qa"}


# ── #1079 ────────────────────────────────────────────────────────────────────
@pytest.fixture
def mcp_file(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> pathlib.Path:
    target = tmp_path / "shared-mcp.json"
    monkeypatch.setattr(sdt, "SHARED_MCP_FILE", target)
    monkeypatch.delenv(sdt.HEADED_ENV, raising=False)
    sdt.ensure_browser_mcps()
    return target


def _browser_args(path: str | None) -> dict[str, list[str]]:
    assert path is not None
    servers = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))["mcpServers"]
    return {name: servers[name]["args"] for name in ("playwright", "chrome-devtools")}


def test_pane_browser_mcps_run_without_a_window(mcp_file: pathlib.Path) -> None:
    for name, args in _browser_args(sdt.browser_profile_mcp_config_path("qa", None, "p")).items():
        assert args.count("--headless") == 1, name


def test_headed_switch_keeps_the_windows(
    mcp_file: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(sdt.HEADED_ENV, "1")
    for name, args in _browser_args(sdt.browser_profile_mcp_config_path("qa", None, "p")).items():
        assert "--headless" not in args, name


def test_each_pane_has_its_own_agent_browser_namespace() -> None:
    names = {
        agent_browser.pane_namespace("shop", "qa"),
        agent_browser.pane_namespace("shop", "qa#2"),
        agent_browser.pane_namespace("shop", "frontend"),
        agent_browser.pane_namespace("other", "qa"),
    }
    assert len(names) == 4
    assert all(len(n) <= 24 for n in names)  # short: macOS socket path limit


def test_task_end_closes_every_session_the_pane_opened(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.setattr(agent_browser.config, "RUNTIME_DIR", tmp_path)
    monkeypatch.delenv(agent_browser.READY_ENV, raising=False)
    monkeypatch.setattr(agent_browser, "_ready_cache", True)
    calls: list[tuple[list[str], str]] = []

    def fake_run(argv, *, timeout, env=None):
        calls.append((argv[1:], env["AGENT_BROWSER_NAMESPACE"]))
        return 0, "Active sessions:\n  adm\n  cust\n"

    monkeypatch.setattr(agent_browser, "_run", fake_run)
    assert agent_browser.close_session("shop", "qa") is True
    ns = agent_browser.pane_namespace("shop", "qa")
    assert calls == [(["session", "list"], ns), (["close", "--all"], ns)]
