"""Regressions for the 2.3.8 batch: a non-claude Lead in a dev checkout gets the
cockpit policy, and #1107 / #1108 / #1110."""

from __future__ import annotations

import time
from unittest.mock import patch

import pytest

from agent_takkub import pane_guard, provider_config
from agent_takkub.orchestrator import LEAD, PaneState
from agent_takkub.task_delivery import DeliveryManager, DeliveryState
from tests.test_lead_provider_unlock import _spawn_lead_and_capture
from tests.test_task_delivery_supersede_586 import _live_session, _register, orch, qapp  # noqa: F401

_WT = "/home/dev/.agent-takkub/worktrees/shop/backend-1797291202"
_SHARED = "/home/dev/shop"


def test_codex_lead_gets_the_policy_when_cwd_is_data_home(qapp, monkeypatch, tmp_path):  # noqa: F811
    """Dev checkout: DATA_HOME is the project itself. `takkub ma` got "hello"."""
    monkeypatch.setattr("agent_takkub.spawn_engine.DATA_HOME", tmp_path)
    call, _agents, _ensure = _spawn_lead_and_capture(
        qapp,
        monkeypatch,
        tmp_path,
        "codex",
        patch("agent_takkub.codex_helper.find_codex_executable", return_value="codex"),
        patch("agent_takkub.mcp_bridge._codex_resolved_mcp_names", return_value=[]),
        patch("agent_takkub.spawn_engine.build_lead_agents_text", return_value="LEAD POLICY TEXT"),
    )
    assert call["cwd"] == str(tmp_path)
    assert any("LEAD POLICY TEXT" in a for a in call["argv"])


class TestHeredocCommit1107:
    _JS = "cat > /tmp/p.js <<'EOF'\nfor (const x of [1]) {}\ncd /elsewhere\nEOF\n"

    @pytest.mark.parametrize(
        "command",
        [
            f"cd {_WT}/apps/api && {_JS}node /tmp/p.js && cd ../.. && git commit -m x",
            f"cd {_WT} && git commit -F - <<'EOF'\nfix: x for y\n\ncd ../.. note\nEOF",
        ],
    )
    def test_heredoc_body_is_not_shell(self, command: str) -> None:
        assert pane_guard.classify(command, "backend", cwd=_WT).allowed

    @pytest.mark.parametrize(
        "command",
        [
            f"cd {_WT} && bash <<'EOF'\ncd {_SHARED}\ngit commit -m x\nEOF",
            f"cd {_WT} && cat <<'EOF' | bash\ncd {_SHARED}\ngit commit -m x\nEOF",
            f"cd {_WT} && {_JS}cd {_SHARED} && git commit -m x",
        ],
    )
    def test_shared_tree_commit_still_denied(self, command: str) -> None:
        verdict = pane_guard.classify(command, "backend", cwd=_WT)
        assert not verdict.allowed and verdict.rule == "git_lead_only:commit"


class TestUncertainDelivery1108:
    def _uncertain(self, orch):  # noqa: F811
        _register(orch, LEAD.name, _live_session())
        _register(orch, "backend", _live_session())
        manager = DeliveryManager(default_ttl_sec=120)
        delivery = manager.create(
            task_id="t1", project_id="P", pane_id="backend", session_generation=0, payload="Do"
        )
        manager.begin_write(delivery.delivery_id, 0)
        manager.mark_written(delivery.delivery_id)
        manager.mark_uncertain(delivery.delivery_id)
        orch._delivery_manager = manager
        orch._last_delivery_ids[("P", "backend")] = delivery.delivery_id
        orch._pane_state["P::backend"] = PaneState(last_assigned_task="Do", assign_ts=time.time())
        return delivery

    def _send(self, orch, to: str, frm: str) -> list[str]:  # noqa: F811
        with patch.object(orch, "_notify_lead") as notify:
            orch.send(to, "hi", from_role=frm, project="P")
        return [c.kwargs.get("kind", "") for c in notify.call_args_list]

    def test_message_from_the_pane_settles_it(self, orch) -> None:  # noqa: F811
        delivery = self._uncertain(orch)
        self._send(orch, "lead", "backend")
        assert delivery.state == DeliveryState.RUNNING
        assert "delivery-unconfirmed-on-send" not in self._send(orch, "backend", "lead")

    def test_working_pane_is_not_reported(self, orch) -> None:  # noqa: F811
        delivery = self._uncertain(orch)
        with patch.object(orch, "_pane_shows_real_progress", return_value=True):
            assert "delivery-unconfirmed-on-send" not in self._send(orch, "backend", "lead")
        assert delivery.state == DeliveryState.RUNNING

    def test_silent_pane_is_reported_once(self, orch) -> None:  # noqa: F811
        self._uncertain(orch)
        with patch.object(orch, "_pane_shows_real_progress", return_value=False):
            assert "delivery-unconfirmed-on-send" in self._send(orch, "backend", "lead")
            assert "delivery-unconfirmed-on-send" not in self._send(orch, "backend", "lead")


class TestConfiguredProviders1110:
    def test_unmapped_machine_is_unrestricted(self, monkeypatch) -> None:
        monkeypatch.setattr(provider_config, "load_providers", lambda project=None: {})
        assert provider_config.configured_providers("p") is None

    def test_only_mapped_clis_count(self, monkeypatch) -> None:
        monkeypatch.setattr(
            provider_config, "load_providers", lambda project=None: {"devops": "codex"}
        )
        monkeypatch.setattr(
            provider_config, "_provider_from_role_models", lambda key, project=None: "claude"
        )
        # the forced "opencode"/"gemini"/"cursor" slots exist everywhere
        assert provider_config.configured_providers("p") == {"codex", "claude"}
