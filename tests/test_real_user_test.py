"""Real-user test rule: attached to screen/flow test tasks automatically, and
by `takkub e2e`. The skill it names must ship and reach every project."""

from __future__ import annotations

import argparse
import pathlib

import pytest

from agent_takkub import cli, real_user_test
from agent_takkub.core.capabilities import skill_store

REPO = pathlib.Path(__file__).parent.parent


@pytest.mark.parametrize(
    ("role", "task"),
    [
        ("qa", "เทสหน้า login ให้หน่อย"),
        ("qa", "เช็คหน้าเว็บหน่อย"),
        ("qa", "e2e smoke หลัง deploy staging"),
        ("qa#2", "ทดสอบหน้า profile"),
        ("critic", "รีวิว UI หน้า dashboard"),
        ("frontend", "เทสแบบผู้ใช้จริงว่าฟอร์มสมัครใช้ง่ายไหม"),
        ("frontend", "UI audit every page of the admin"),
    ],
)
def test_screen_tests_get_the_rule_without_being_asked(role: str, task: str) -> None:
    out = real_user_test.with_block(role, task)
    assert out.startswith(task) and real_user_test.MARKER in out
    assert f"`{real_user_test.SKILL_NAME}`" in out
    assert real_user_test.with_block(role, out) == out  # never twice


@pytest.mark.parametrize(
    ("role", "task"),
    [
        ("qa", "รัน pytest ของ module billing แล้วรายงาน"),
        ("qa", "ตรวจ migration ว่า rollback ได้"),
        ("frontend", "แก้ปุ่ม save ให้เป็นสีเขียว แล้ว screenshot ยืนยัน"),
        ("frontend", "เพิ่มหน้า settings ใหม่"),
        ("backend", "เทสหน้า login"),
        ("devops", "check the deploy page"),
        ("reviewer", "review the login page code"),
        ("qa", "เทสหน้า login [no-real-user-test]"),
    ],
)
def test_other_work_is_left_alone(role: str, task: str) -> None:
    assert real_user_test.with_block(role, task) == task


def test_the_named_skill_ships_and_is_seeded_into_every_project() -> None:
    skill = REPO / "capabilities" / "skills" / real_user_test.SKILL_NAME / "SKILL.md"
    assert f"name: {real_user_test.SKILL_NAME}" in skill.read_text(encoding="utf-8")
    assert real_user_test.SKILL_NAME in skill_store.GLOBAL_SHIPPED_SKILLS


def test_e2e_command_sends_a_real_user_test_to_the_browser_test_slot(monkeypatch) -> None:
    seen: dict[str, argparse.Namespace] = {}

    def fake_assign(args: argparse.Namespace) -> dict:
        seen["args"] = args
        return {"ok": True, "msg": "sent"}

    monkeypatch.setattr(cli, "cmd_assign", fake_assign)
    args = cli.build_parser().parse_args(
        ["e2e", "หน้า login", "--url", "http://localhost:3000", "--persona", "mobile"]
    )
    assert args.func(args) == {"ok": True, "msg": "sent"}
    sent = seen["args"]
    assert (sent.role, sent.mode) == ("reviewer", "e2e")
    assert "หน้า login" in sent.task and "http://localhost:3000" in sent.task
    assert "mobile" in sent.task and real_user_test.MARKER in sent.task
    assert "e2e" in cli.LEAD_ONLY_COMMANDS


def test_e2e_on_a_preset_without_a_tester_tells_the_lead_to_test(monkeypatch) -> None:
    monkeypatch.setattr(
        cli,
        "cmd_assign",
        lambda a: {"ok": False, "msg": "role reviewer ไม่เปิดใน team preset 'ทำเอง'"},
    )
    args = cli.build_parser().parse_args(["e2e", "หน้า login"])
    resp = args.func(args)
    assert resp["ok"] is False
    assert real_user_test.SKILL_NAME in resp["msg"] and "หน้า login" in resp["msg"]
