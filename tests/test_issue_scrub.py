"""Text bound for the public cockpit tracker carries no project name or path."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from agent_takkub import issue_scrub
from agent_takkub.issue_scrub import scrub_public
from agent_takkub.issues import close_issue, new_issue


@pytest.fixture(autouse=True)
def _projects(monkeypatch):
    projects = {
        "projects": {
            "shopx": {"paths": {"main": "C:/work/shopx-monorepo", "web": "C:/work/shopx/frontend"}},
            "agent-takkub": {"paths": {"main": "C:/work/agent-takkub"}},
        }
    }
    monkeypatch.setattr("agent_takkub.config.load_projects", lambda: projects)


@pytest.mark.parametrize(
    "text",
    [
        r'File "C:\Users\bob\WebstormProjects\shopx\web\src\app.tsx", line 3',
        r'File "C:\\Users\\bob\\work\\client\\app.py"',
        "cwd=/home/ann/work/client/api",
        "log at ~/proj/x.log",
        r"\\nas\share\client\dump.sql",
        "แก้ web/src/pages/login.tsx:10 แล้วพัง",
        "../other/thing.py",
    ],
)
def test_paths_are_removed(text: str) -> None:
    out = scrub_public(text)
    assert issue_scrub.PATH_MARK in out
    for leak in ("bob", "ann", "client", "login.tsx", "thing.py", "WebstormProjects", "nas"):
        assert leak not in out


def test_project_names_are_removed_but_cockpit_and_role_words_stay() -> None:
    out = scrub_public("ShopX: frontend pane ของ shopx-monorepo ค้าง (agent-takkub 2.3.17)")
    assert "shopx" not in out.casefold()
    assert out.count(issue_scrub.PROJECT_MARK) == 2
    assert "frontend pane" in out and "agent-takkub 2.3.17" in out


def test_cockpit_code_and_library_paths_keep_their_tail() -> None:
    out = scrub_public(
        r'File "C:\Users\bob\.agent-takkub\app\agent_takkub\spawn_engine.py", line 12'
        "\n"
        r"C:\Users\bob\.venv\Lib\site-packages\PyQt6\QtCore.py:44"
        "\nsrc/agent_takkub/orchestrator.py:99 tests/test_x.py"
    )
    assert "bob" not in out
    assert 'File "agent_takkub/spawn_engine.py", line 12' in out
    assert "PyQt6/QtCore.py:44" in out
    assert "src/agent_takkub/orchestrator.py:99 tests/test_x.py" in out


def test_ordinary_text_and_urls_are_untouched() -> None:
    text = (
        "tiny/normal/deep, claude/codex, v2.3.15/2.3.16, and/or "
        "https://github.com/takkub/agent-takkub/issues/12 `takkub assign --role backend`"
    )
    assert scrub_public(text) == text


def test_folders_below_a_project_name_are_removed_and_scrub_is_stable() -> None:
    once = scrub_public("ดู shopx/atlantic/api/ และ runtime/sessions/2026-11-04/shopx/devops-1.md")
    assert "atlantic" not in once and "devops-1" not in once
    assert "runtime/sessions/2026-11-04/<project>/<path>" in once
    assert scrub_public(once) == once


def test_new_issue_sends_only_scrubbed_text_and_no_project_label() -> None:
    with (
        patch("agent_takkub.issues._ensure_labels") as ensure,
        patch("agent_takkub.issues._gh") as gh,
    ):
        gh.side_effect = [
            "takkub/agent-takkub",
            "https://github.com/takkub/agent-takkub/issues/5\n",
        ]
        new_issue(
            "shopx pane ค้าง",
            r"เกิดที่ C:\Users\bob\work\shopx\api\main.py",
            noticed_in="shopx",
        )
    sent = " ".join(str(a) for call in gh.call_args_list for a in call.args)
    assert "shopx" not in sent and "bob" not in sent
    assert not any(lbl.startswith("noticed-in:") for lbl in ensure.call_args[0][0])


def test_close_issue_note_is_scrubbed() -> None:
    with patch("agent_takkub.issues._gh") as gh:
        gh.side_effect = [
            "takkub/agent-takkub",
            "",
            "https://github.com/takkub/agent-takkub/issues/5",
        ]
        close_issue("5", note="แก้แล้วใน shopx ที่ /home/ann/work/shopx/x.py")
    sent = " ".join(str(a) for call in gh.call_args_list for a in call.args)
    assert "shopx" not in sent and "ann" not in sent
