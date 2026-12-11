"""Tests for auto-resume (🌙) — always-on since #515 (see module docstring),
plus its tuning constants."""

from __future__ import annotations

import json

import pytest

from agent_takkub import auto_resume, cached_read, config


@pytest.fixture
def _temp_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_HOME", tmp_path / "settings")
    monkeypatch.setattr(config, "DATA_HOME", tmp_path)
    monkeypatch.setattr(config, "PROJECTS_JSON", tmp_path / "projects.json")
    cached_read.invalidate()
    yield tmp_path
    cached_read.serve_stale_on_ui_thread(False)
    cached_read.invalidate()


# ── per-project setters persist (they used to import a missing function) ───


def test_project_setters_persist(_temp_store):
    config.PROJECTS_JSON.write_text(
        json.dumps({"active": "p", "projects": {"p": {"paths": {}}}}), encoding="utf-8"
    )
    auto_resume.set_quota_policy("park", "p")
    auto_resume.set_quota_exclude_providers(["Codex"], "p")
    auto_resume.set_park_account_failover_enabled(True, "p")

    stored = json.loads(config.PROJECTS_JSON.read_text(encoding="utf-8"))
    assert stored["projects"]["p"]["quota_reroute"] == {
        "policy": "park",
        "exclude_providers": ["codex"],
        "account_failover": True,
    }
    assert auto_resume.quota_policy("p") == "park"
    assert auto_resume.quota_exclude_providers("p") == {"codex"}
    assert auto_resume.park_account_failover_enabled("p") is True
    assert auto_resume.quota_policy() == "reroute"  # global untouched


def test_unknown_project_is_neither_created_nor_written_globally(_temp_store):
    auto_resume.set_quota_policy("park", "nope")
    assert not config.PROJECTS_JSON.exists()
    assert auto_resume.quota_policy() == "reroute"


# ── #1085: the Qt thread never waits on the policy file ─────────────────────


def test_ui_thread_policy_reads_never_touch_the_disk(_temp_store, monkeypatch):
    auto_resume.set_quota_policy("park")
    submitted: list = []
    monkeypatch.setattr(cached_read, "_revalidate_async", lambda *a: submitted.append(a))
    monkeypatch.setattr(cached_read, "_STAT_TTL_S", 0.0)
    monkeypatch.setattr(cached_read, "_STALE_MAX_S", 0.0)  # entry as old as it gets
    cached_read.serve_stale_on_ui_thread()
    with monkeypatch.context() as m:
        m.setattr(cached_read, "_read_now", lambda *a: pytest.fail("touched the disk"))
        assert auto_resume.account_switch_allowed() is False
        cached_read.invalidate()  # entry gone: last good value, real read on the pool
        submitted.clear()
        assert auto_resume.quota_policy() == "park"
        assert submitted


def test_ui_thread_sees_its_own_write_at_once(_temp_store):
    cached_read.serve_stale_on_ui_thread()
    auto_resume.set_quota_policy("park")
    assert auto_resume.quota_policy() == "park"
    auto_resume.set_quota_policy("reroute")
    assert auto_resume.quota_policy() == "reroute"
    auto_resume.set_park_fallback_enabled(False)
    assert auto_resume.park_fallback_enabled() is False


def test_warm_cache_serves_the_saved_policy_on_the_ui_thread(_temp_store):
    config.SETTINGS_HOME.mkdir(parents=True)
    (config.SETTINGS_HOME / "quota-policy.json").write_text('{"policy": "park"}', encoding="utf-8")
    auto_resume.warm_cache()
    cached_read.serve_stale_on_ui_thread()
    assert auto_resume.quota_policy() == "park"


def test_always_on():
    assert auto_resume.current() is True
    assert auto_resume.is_enabled() is True


def test_archives_legacy_toggle_file_once(tmp_path, monkeypatch):
    """A pre-#515 `autoresume.json` is moved to `backups/`, never deleted."""
    monkeypatch.setattr(config, "SETTINGS_HOME", tmp_path)
    legacy = tmp_path / "autoresume.json"
    legacy.write_text('{"enabled": true}', encoding="utf-8")  # real prod shape

    assert auto_resume.current() is True

    assert not legacy.exists()
    assert (tmp_path / "backups" / "autoresume.json").is_file()


def test_constants_are_sane():
    assert auto_resume.MAX_PARK_ROUNDS >= 1
    assert auto_resume.RELIMIT_GRACE_S > 0
    assert auto_resume.WAKE_BUFFER_S >= 0
    assert 0 < auto_resume.CONFIRM_UTILIZATION_PCT <= 100


# ── park-as-last-resort toggle (#514) ───────────────────────────────────────


def test_park_fallback_defaults_true_when_no_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_HOME", tmp_path)
    assert auto_resume.park_fallback_enabled() is True


def test_set_park_fallback_then_read_back(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_HOME", tmp_path)
    auto_resume.set_park_fallback_enabled(False)
    assert auto_resume.park_fallback_enabled() is False
    auto_resume.set_park_fallback_enabled(True)
    assert auto_resume.park_fallback_enabled() is True


def test_park_fallback_corrupt_file_defaults_true(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_HOME", tmp_path)
    (tmp_path / "park-fallback.json").write_text("{not valid json", encoding="utf-8")
    assert auto_resume.park_fallback_enabled() is True
