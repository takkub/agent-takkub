"""Usage meter zones (2026-10-08): every account of a provider is listed
together, and the PWA's /api/usage carries the same rows as the desktop meter
(it used to send one provider-level row each — a second Codex account never
reached the phone)."""

from __future__ import annotations

from agent_takkub import provider_usage
from agent_takkub.provider_usage import ProviderUsage


class _Store:
    def __init__(self, cache, accounts):
        self._cache, self._accounts = cache, accounts

    def get_all(self):
        return dict(self._cache)

    def get_all_account_usages(self):
        return list(self._accounts)


def _two_codex_store():
    return _Store(
        {"gemini": ProviderUsage(provider="gemini", status="active")},
        [
            ProviderUsage(provider="codex", status="active", account="a@x", utilization=79),
            ProviderUsage(provider="gemini", status="active"),
            ProviderUsage(provider="codex", status="active", account="b@x", utilization=16),
        ],
    )


def test_display_rows_group_every_account_in_provider_order() -> None:
    rows = provider_usage.display_rows(_two_codex_store())
    assert [r.provider for r in rows] == [
        "claude",
        "codex",
        "codex",
        "gemini",
        "opencode",
        "cursor",
    ]
    assert [r.account for r in rows if r.provider == "codex"] == ["a@x", "b@x"]


def test_remote_usage_endpoint_sends_every_account(monkeypatch) -> None:
    from agent_takkub.remote import api

    monkeypatch.setattr(provider_usage, "get_store", _two_codex_store)
    body = api.usage()
    codex = [p for p in body["providers"] if p["provider"] == "codex"]
    assert [p["account"] for p in codex] == ["a@x", "b@x"]


def test_popup_zones_keep_accounts_together() -> None:
    from agent_takkub.usage_meter import _group_by_provider

    rows = [
        ProviderUsage(provider="codex", status="active", account="a@x"),
        ProviderUsage(provider="claude", status="active"),
        ProviderUsage(provider="codex", status="active", account="b@x"),
    ]
    zones = _group_by_provider(rows)
    assert [(p, [r.account for r in rs]) for p, rs in zones] == [
        ("codex", ["a@x", "b@x"]),
        ("claude", [None]),
    ]


def test_cards_that_can_never_say_anything_are_left_out(monkeypatch) -> None:
    """Owner's screenshot 2026-12-16: a switched-off OpenCode and a Cursor with
    no quota channel took two cards of the popup."""
    from datetime import UTC, datetime

    from agent_takkub import provider_state
    from agent_takkub.remote import api
    from agent_takkub.usage_meter import popup_model

    rows = [
        ProviderUsage(provider="claude", status="active", utilization=1.0),
        ProviderUsage(provider="codex", status="error", error="login หมดอายุ"),
        ProviderUsage(provider="opencode", status="active", spend={"input_tokens": 5}),
        ProviderUsage(provider="cursor", status="unsupported"),
    ]
    monkeypatch.setattr(provider_state, "all_disabled", lambda: {"opencode"})
    out = popup_model(rows, datetime.now(tz=UTC))
    assert [z["title"] for z in out["zones"]] == ["Claude", "Codex"]
    assert "ซ่อน OpenCode, Cursor" in out["status"]

    monkeypatch.setattr(provider_usage, "get_store", lambda: None)
    monkeypatch.setattr(provider_usage, "display_rows", lambda _store: rows)
    assert [p["provider"] for p in api.usage()["providers"]] == ["claude", "codex"]


def test_claude_5h_row_survives_a_block_that_has_not_started() -> None:
    """0% with a null reset is what the API sends between 5h blocks; the row
    used to vanish, leaving only 7d."""
    from datetime import UTC, datetime

    from agent_takkub import limit_status
    from agent_takkub.usage_meter import body_rows

    now = datetime.now(tz=UTC)
    idle = limit_status._parse_window("five_hour", {"utilization": 0, "resets_at": None})
    assert idle is not None and idle.resets_at is None
    assert limit_status._parse_window("five_hour", {"resets_at": None}) is None
    data = limit_status.UsageData(
        plan="Max", windows=[idle], extra_usage_enabled=False, fetched_at=now
    )
    data = limit_status._deserialize_usage(limit_status._serialize_usage(data))
    assert data is not None
    row = body_rows(provider_usage._claude_usage_from_data(data), now)[0]
    assert row[:3] == ("bar", "5h", 0.0) and row[5:] == ("0%", "")
