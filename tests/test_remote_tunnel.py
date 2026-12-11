"""Tests for `agent_takkub.remote.tunnel` (§6.6, X-check 5.1/5.2):
dual-mode config/URL generation, platform-specific launch, and tree-kill on
stop. Subprocess spawning itself is stubbed — this isn't a test of
cloudflared/bat scripts actually running, just of the code that launches and
tears them down.
"""

from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path

import psutil
import pytest
import yaml

from agent_takkub.remote import tunnel
from agent_takkub.remote.config import TunnelConfig

_UUID = "12345678-1234-1234-1234-123456789abc"


@pytest.fixture(autouse=True)
def _isolate_pid_file(monkeypatch, tmp_path):
    """#197: every test in this file runs against a tmp `_PID_FILE`, never
    the real `RUNTIME_DIR/tunnel/tunnel_pid.json` — `Tunnel.stop()` and
    `reap_orphan_tunnel()` both touch that path for real (including a real
    `_tree_kill`/taskkill on a genuinely-orphaned pid), and a dev machine
    running this suite may have a live cockpit whose actual tunnel that path
    points at."""
    monkeypatch.setattr(tunnel, "_PID_FILE", tmp_path / "tunnel_pid.json")


class _FakeProc:
    def __init__(
        self,
        pid: int = 4242,
        lines: list[bytes] | None = None,
        returncode: int | None = None,
    ) -> None:
        self.pid = pid
        self._lines = lines or []
        self.stdout = iter(self._lines)
        self.waited = False
        self.returncode = returncode  # None = still running, matches real Popen.poll()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.waited = True


class TestNamedTunnelConfigGeneration:
    def test_reads_tunnel_id_and_renders_template(self, tmp_path):
        creds = tmp_path / "creds.json"
        creds.write_text(json.dumps({"TunnelID": _UUID}), encoding="utf-8")
        cfg = TunnelConfig(type="cloudflared", credentials_json=str(creds))

        out = tunnel._write_named_config(cfg, "https://agent-takkub.example.com", 8899)

        parsed = yaml.safe_load(out.read_text(encoding="utf-8"))
        assert parsed["tunnel"] == _UUID
        assert parsed["credentials-file"] == str(creds)
        assert parsed["ingress"][0] == {
            "hostname": "agent-takkub.example.com",
            "service": "http://localhost:8899",  # never host.docker.internal
        }
        assert parsed["ingress"][1] == {"service": "http_status:404"}

    def test_missing_tunnel_id_raises(self, tmp_path):
        creds = tmp_path / "creds.json"
        creds.write_text(json.dumps({"AccountTag": "x"}), encoding="utf-8")
        cfg = TunnelConfig(type="cloudflared", credentials_json=str(creds))
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(cfg, "https://x.example.com", 8899)

    def test_non_uuid_tunnel_id_raises(self, tmp_path):
        creds = tmp_path / "creds.json"
        creds.write_text(json.dumps({"TunnelID": "abc-123"}), encoding="utf-8")
        cfg = TunnelConfig(type="cloudflared", credentials_json=str(creds))
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(cfg, "https://x.example.com", 8899)

    def test_unreadable_credentials_raises(self, tmp_path):
        cfg = TunnelConfig(type="cloudflared", credentials_json=str(tmp_path / "missing.json"))
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(cfg, "https://x.example.com", 8899)

    def test_relative_credentials_path_rejected(self, tmp_path):
        cfg = TunnelConfig(type="cloudflared", credentials_json="creds.json")
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(cfg, "https://x.example.com", 8899)


class TestPublicUrlInjectionGuard:
    """H-D: public_url ends up as an ingress hostname in generated YAML —
    anything but a bare https hostname must be rejected before it ever
    reaches the template, not just safely escaped."""

    def _cfg(self, tmp_path):
        creds = tmp_path / "creds.json"
        creds.write_text(json.dumps({"TunnelID": _UUID}), encoding="utf-8")
        return TunnelConfig(type="cloudflared", credentials_json=str(creds))

    def test_newline_injection_rejected(self, tmp_path):
        evil = "https://x.example.com\ningress:\n  - hostname: evil.example.com"
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(self._cfg(tmp_path), evil, 8899)

    def test_path_rejected(self, tmp_path):
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(self._cfg(tmp_path), "https://x.example.com/path", 8899)

    def test_non_https_scheme_rejected(self, tmp_path):
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(self._cfg(tmp_path), "http://x.example.com", 8899)

    def test_userinfo_rejected(self, tmp_path):
        with pytest.raises(tunnel.TunnelError):
            tunnel._write_named_config(self._cfg(tmp_path), "https://user@x.example.com", 8899)

    def test_valid_hostname_accepted(self, tmp_path):
        out = tunnel._write_named_config(self._cfg(tmp_path), "https://x.example.com", 8899)
        parsed = yaml.safe_load(out.read_text(encoding="utf-8"))
        assert parsed["ingress"][0]["hostname"] == "x.example.com"


class TestPlatformSpecificLaunch:
    def test_windows_wraps_with_cmd(self, monkeypatch):
        monkeypatch.setattr(tunnel.sys, "platform", "win32")
        captured = {}

        def _fake_popen(argv, **kwargs):
            captured["argv"] = argv
            captured["kwargs"] = kwargs
            return _FakeProc()

        monkeypatch.setattr(tunnel.subprocess, "Popen", _fake_popen)
        tunnel._spawn(["cloudflared", "tunnel", "run"])
        assert captured["argv"][:3] == ["cmd", "/d", "/c"]
        assert "creationflags" in captured["kwargs"]

    def test_posix_wraps_with_sh(self, monkeypatch):
        monkeypatch.setattr(tunnel.sys, "platform", "linux")
        captured = {}

        def _fake_popen(argv, **kwargs):
            captured["argv"] = argv
            captured["kwargs"] = kwargs
            return _FakeProc()

        monkeypatch.setattr(tunnel.subprocess, "Popen", _fake_popen)
        tunnel._spawn(["./tunnel.sh", "8899"])
        assert captured["argv"][:2] == ["/bin/sh", "-c"]
        assert captured["kwargs"].get("start_new_session") is True

    def test_extra_env_is_merged_not_replaced(self, monkeypatch):
        monkeypatch.setattr(tunnel.sys, "platform", "linux")
        captured = {}
        monkeypatch.setenv("EXISTING_VAR", "keep-me")

        def _fake_popen(argv, **kwargs):
            captured["env"] = kwargs.get("env")
            return _FakeProc()

        monkeypatch.setattr(tunnel.subprocess, "Popen", _fake_popen)
        tunnel._spawn(["./tunnel.sh"], extra_env={"TAKKUB_REMOTE_PORT": "8899"})
        assert captured["env"]["TAKKUB_REMOTE_PORT"] == "8899"
        assert captured["env"]["EXISTING_VAR"] == "keep-me"


class TestModeBUrlCapture:
    def test_scans_stdout_for_a_tunnel_url(self, monkeypatch):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(
            lines=[
                b"starting up...\n",
                b"your url is: https://random-name.trycloudflare.com\n",
            ]
        )
        t._scan_for_url()
        assert t.captured_url == "https://random-name.trycloudflare.com"

    def test_named_tunnel_keeps_the_configured_public_url(self):
        cfg = TunnelConfig(type="cloudflared", credentials_json="creds.json")
        t = tunnel.Tunnel(cfg, public_url="https://agent-takkub.example.com", port=8899)
        assert t.captured_url == "https://agent-takkub.example.com"


class TestStopTreeKill:
    def test_stop_calls_tree_kill_with_the_process_pid(self, monkeypatch):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(pid=9999)

        killed = {}
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: killed.setdefault("pid", pid))
        t.stop(wait=True)
        assert killed["pid"] == 9999
        assert t._proc is None

    def test_stop_on_never_started_tunnel_is_a_no_op(self):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t.stop()  # must not raise


class TestIsAliveAndLastOutput:
    """`Tunnel.is_alive`/`last_output` — surfaced by the sidebar tunnel dot
    (status_header._refresh_tunnel_indicator) to catch a tunnel dying well
    after a clean start, not just at initial startup (`_verify_named_started`
    only covers the latter)."""

    def test_never_started_is_not_alive(self):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        assert t.is_alive is False

    def test_running_process_is_alive(self):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(returncode=None)
        assert t.is_alive is True

    def test_exited_process_is_not_alive(self):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(returncode=1)
        assert t.is_alive is False

    def test_last_output_empty_by_default(self):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        assert t.last_output == ""

    def test_last_output_joins_drained_lines(self):
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._last_output = ["line one", "line two"]
        assert t.last_output == "line one\nline two"


class TestKillOnCloseJob:
    """H-E: Windows Job Object with KILL_ON_JOB_CLOSE — kernel-enforced
    cleanup for the case our own process dies without calling Tunnel.stop()."""

    @pytest.mark.skipif(sys.platform != "win32", reason="Job Objects are Windows-only")
    def test_real_job_object_kills_process_on_handle_close(self):
        import subprocess
        import time

        job = tunnel._create_kill_on_close_job()
        assert job is not None
        proc = subprocess.Popen(
            ["ping", "-t", "127.0.0.1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        try:
            tunnel._assign_to_job(job, proc.pid)
            time.sleep(0.3)
            assert proc.poll() is None, "process should still be running before the job closes"
            tunnel.ctypes.windll.kernel32.CloseHandle(job)
            # Not an assertion on how fast the kernel kills the process — just a
            # safety bound against a hung test. Under heavy load (8 xdist workers +
            # concurrent tasks) kernel job-object teardown can take well over 5s
            # even though production behavior is correct; 30s avoids that flake
            # without weakening what the test actually verifies (see #349 flaky #5).
            proc.wait(timeout=30)
            assert proc.returncode is not None
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_own_job_is_a_no_op_off_windows(self, monkeypatch):
        monkeypatch.setattr(tunnel.sys, "platform", "linux")
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(pid=1234)
        t._own_job_if_windows()
        assert t._job is None

    def test_own_job_assigns_the_spawned_process_when_windows(self, monkeypatch):
        monkeypatch.setattr(tunnel.sys, "platform", "win32")
        calls = {}
        monkeypatch.setattr(tunnel, "_create_kill_on_close_job", lambda: 555)
        monkeypatch.setattr(
            tunnel, "_assign_to_job", lambda job, pid: calls.setdefault((job, pid), True)
        )
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(pid=4242)
        t._own_job_if_windows()
        assert t._job == 555
        assert calls == {(555, 4242): True}

    def test_own_job_leaves_job_none_and_closes_handle_when_assign_fails(self, monkeypatch):
        # Job Object hardening: `_assign_to_job` returning False (e.g.
        # OpenProcess denied) must not leave `_job` set — a caller reading
        # `_job is not None` as "this process is crash-protected" would
        # otherwise be wrong.
        monkeypatch.setattr(tunnel.sys, "platform", "win32")
        closed = []
        fake_kernel32 = types.SimpleNamespace(CloseHandle=lambda h: closed.append(h))
        monkeypatch.setattr(
            tunnel.ctypes, "windll", types.SimpleNamespace(kernel32=fake_kernel32), raising=False
        )
        monkeypatch.setattr(tunnel, "_create_kill_on_close_job", lambda: 777)
        monkeypatch.setattr(tunnel, "_assign_to_job", lambda job, pid: False)
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(pid=4242)
        t._own_job_if_windows()
        assert t._job is None
        assert closed == [777]

    def test_assign_to_job_returns_false_when_open_process_fails(self, monkeypatch):
        fake_kernel32 = types.SimpleNamespace(OpenProcess=lambda *a, **kw: 0)
        monkeypatch.setattr(
            tunnel.ctypes, "windll", types.SimpleNamespace(kernel32=fake_kernel32), raising=False
        )
        assert tunnel._assign_to_job(555, 4242) is False

    def test_assign_to_job_returns_false_when_assign_call_fails(self, monkeypatch):
        fake_kernel32 = types.SimpleNamespace(
            OpenProcess=lambda *a, **kw: 99,
            AssignProcessToJobObject=lambda job, handle: 0,
            CloseHandle=lambda h: None,
        )
        monkeypatch.setattr(
            tunnel.ctypes, "windll", types.SimpleNamespace(kernel32=fake_kernel32), raising=False
        )
        assert tunnel._assign_to_job(555, 4242) is False

    def test_stop_closes_the_job_handle(self, monkeypatch):
        closed = []
        fake_kernel32 = types.SimpleNamespace(CloseHandle=lambda h: closed.append(h))
        monkeypatch.setattr(
            tunnel.ctypes, "windll", types.SimpleNamespace(kernel32=fake_kernel32), raising=False
        )
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: None)
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(pid=1234)
        t._job = 424242
        t.stop()
        assert closed == [424242]
        assert t._job is None


class TestStartRouting:
    def test_named_mode_requires_credentials_and_public_url(self):
        cfg = TunnelConfig(type="cloudflared", credentials_json="")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        with pytest.raises(tunnel.TunnelError):
            t.start()

    def test_bat_mode_requires_a_script_path(self):
        cfg = TunnelConfig(type="bat", credentials_json="")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        with pytest.raises(tunnel.TunnelError):
            t.start()


class TestNamedTunnelLivenessCheck:
    """`_verify_named_started` (bug: a friend's fresh machine reported
    remote-control not working, root-caused to cloudflared exiting
    immediately with zero surfacing) — `_spawn` succeeding only proves the
    executable launched, not that it stayed up."""

    def _cfg(self, tmp_path):
        creds = tmp_path / "creds.json"
        creds.write_text(json.dumps({"TunnelID": _UUID}), encoding="utf-8")
        return TunnelConfig(type="cloudflared", credentials_json=str(creds))

    def _patched(self, monkeypatch, proc):
        monkeypatch.setattr(tunnel, "_spawn", lambda argv, extra_env=None: proc)
        monkeypatch.setattr(tunnel.Tunnel, "_own_job_if_windows", lambda self: None)
        monkeypatch.setattr(tunnel.time, "sleep", lambda s: None)

    def test_process_still_alive_after_check_does_not_raise(self, monkeypatch, tmp_path):
        proc = _FakeProc(returncode=None)
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(self._cfg(tmp_path), public_url="https://x.example.com", port=8899)
        t.start()  # must not raise
        assert t._proc is proc

    def test_process_dead_after_check_raises_with_captured_output(self, monkeypatch, tmp_path):
        proc = _FakeProc(
            returncode=1,
            lines=[b"error parsing config: config file does not exist\n"],
        )
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(self._cfg(tmp_path), public_url="https://x.example.com", port=8899)
        with pytest.raises(tunnel.TunnelError, match="config file does not exist"):
            t.start()
        assert t._proc is None

    def test_process_dead_with_no_output_falls_back_to_exit_code(self, monkeypatch, tmp_path):
        proc = _FakeProc(returncode=1, lines=[])
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(self._cfg(tmp_path), public_url="https://x.example.com", port=8899)
        with pytest.raises(tunnel.TunnelError, match="exit code 1"):
            t.start()


class TestQuickTunnelMode:
    """Addendum (no-domain path): cockpit spawns cloudflared's own quick
    tunnel directly — no credentials file, no config.yml, no public_url up
    front — and scrapes the random URL the same way Mode B (bat) does."""

    def _patched(self, monkeypatch):
        captured = {}

        def _fake_spawn(argv, extra_env=None):
            captured["argv"] = argv
            captured["extra_env"] = extra_env
            return _FakeProc(lines=[b"https://random-name.trycloudflare.com\n"])

        monkeypatch.setattr(tunnel, "_spawn", _fake_spawn)
        monkeypatch.setattr(tunnel.Tunnel, "_own_job_if_windows", lambda self: None)
        monkeypatch.setattr(tunnel.time, "sleep", lambda s: None)
        monkeypatch.setattr("shutil.which", lambda name: None)
        # #710: a copy the cockpit downloaded into DATA_HOME/bin is the third
        # candidate — point it at nothing so this machine's real install
        # (CI runners have one) can't change the precedence under test.
        from agent_takkub.remote import cloudflared_install

        monkeypatch.setattr(
            cloudflared_install, "installed_path", lambda: Path("/nonexistent/cloudflared")
        )
        return captured

    def test_needs_no_credentials_or_public_url(self, monkeypatch):
        captured = self._patched(monkeypatch)
        cfg = TunnelConfig(type="quick")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        t.start()  # must not raise
        assert captured["argv"] == ["cloudflared", "tunnel", "--url", "http://localhost:9999"]

    def test_uses_configured_cloudflared_bin_over_path(self, monkeypatch):
        captured = self._patched(monkeypatch)
        cfg = TunnelConfig(type="quick", cloudflared_bin="/opt/tunnel/cloudflared")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        t.start()
        assert captured["argv"][0] == "/opt/tunnel/cloudflared"

    def test_scrapes_the_random_url_from_stdout(self, monkeypatch):
        self._patched(monkeypatch)
        cfg = TunnelConfig(type="quick")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        assert t.captured_url is None
        t.start()
        t._reader.join(timeout=1)
        assert t.captured_url == "https://random-name.trycloudflare.com"


class TestNgrokMode:
    """ngrok provider (addendum): "random" scrapes a *.ngrok-free.app URL
    from stdout the same way quick-tunnel does; "fixed" passes the user's
    reserved domain via `--url` and needs no scraping (`captured_url` is
    pre-set from `public_url` by the caller)."""

    def _patched(self, monkeypatch, lines=None):
        captured = {}

        def _fake_spawn(argv, extra_env=None):
            captured["argv"] = argv
            captured["extra_env"] = extra_env
            return _FakeProc(lines=lines or [])

        monkeypatch.setattr(tunnel, "_spawn", _fake_spawn)
        monkeypatch.setattr(tunnel.Tunnel, "_own_job_if_windows", lambda self: None)
        monkeypatch.setattr(tunnel.time, "sleep", lambda s: None)
        # Deterministic regardless of whether this machine happens to have a
        # real ngrok on PATH — tests that care about a configured/PATH bin
        # override `shutil.which` themselves.
        monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)
        return captured

    def test_random_mode_argv(self, monkeypatch):
        captured = self._patched(monkeypatch)
        cfg = TunnelConfig(type="ngrok", url_mode="random")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        t.start()
        assert captured["argv"] == ["ngrok", "http", "9999", "--log", "stdout"]

    def test_uses_configured_ngrok_bin_over_path(self, monkeypatch):
        captured = self._patched(monkeypatch)
        cfg = TunnelConfig(type="ngrok", url_mode="random", ngrok_bin="/opt/homebrew/bin/ngrok")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        t.start()
        assert captured["argv"][0] == "/opt/homebrew/bin/ngrok"

    def test_fixed_mode_uses_configured_ngrok_bin_over_path(self, monkeypatch):
        captured = self._patched(monkeypatch)
        cfg = TunnelConfig(
            type="ngrok",
            url_mode="fixed",
            ngrok_domain="takkub.ngrok-free.app",
            ngrok_bin="/usr/local/bin/ngrok",
        )
        t = tunnel.Tunnel(cfg, public_url="https://takkub.ngrok-free.app", port=9999)
        t.start()
        assert captured["argv"][0] == "/usr/local/bin/ngrok"

    def test_random_mode_scrapes_url_from_stdout(self, monkeypatch):
        self._patched(monkeypatch, lines=[b"url=https://abcd1234.ngrok-free.app\n"])
        cfg = TunnelConfig(type="ngrok", url_mode="random")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        assert t.captured_url is None
        t.start()
        t._reader.join(timeout=1)
        assert t.captured_url == "https://abcd1234.ngrok-free.app"

    def test_fixed_mode_argv(self, monkeypatch):
        captured = self._patched(monkeypatch)
        cfg = TunnelConfig(type="ngrok", url_mode="fixed", ngrok_domain="takkub.ngrok-free.app")
        t = tunnel.Tunnel(cfg, public_url="https://takkub.ngrok-free.app", port=9999)
        t.start()
        assert captured["argv"] == [
            "ngrok",
            "http",
            "9999",
            "--url",
            "https://takkub.ngrok-free.app",
            "--log",
            "stdout",
        ]

    def test_fixed_mode_keeps_the_configured_public_url(self, monkeypatch):
        self._patched(monkeypatch)
        cfg = TunnelConfig(type="ngrok", url_mode="fixed", ngrok_domain="takkub.ngrok-free.app")
        t = tunnel.Tunnel(cfg, public_url="https://takkub.ngrok-free.app", port=9999)
        assert t.captured_url == "https://takkub.ngrok-free.app"

    def test_fixed_mode_missing_domain_raises(self):
        cfg = TunnelConfig(type="ngrok", url_mode="fixed", ngrok_domain="")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        with pytest.raises(tunnel.TunnelError):
            t.start()

    def test_fixed_mode_invalid_domain_raises(self):
        cfg = TunnelConfig(type="ngrok", url_mode="fixed", ngrok_domain="not a hostname!")
        t = tunnel.Tunnel(cfg, public_url="", port=9999)
        with pytest.raises(tunnel.TunnelError):
            t.start()


class TestScrapedModeIgnoresStalePublicUrl:
    """Review 2026-09-23 (remote/tunnel.py:461): a quick tunnel / ngrok-random
    URL is assigned fresh on every connect, but the Enable flow persists the
    one it scraped into `remote.json` `public_url`. On the next boot
    `RemoteControl` handed that dead hostname back in as `public_url`,
    `Tunnel.__init__` pre-seeded `captured_url` with it, and `_scan_for_url`
    (which only records a match while `captured_url is None`) ignored the
    new `*.trycloudflare.com` line cloudflared just printed — the pairing
    URL and every report link stayed on the previous run's hostname."""

    def _patched(self, monkeypatch, lines):
        monkeypatch.setattr(tunnel, "_spawn", lambda argv, extra_env=None: _FakeProc(lines=lines))
        monkeypatch.setattr(tunnel.Tunnel, "_own_job_if_windows", lambda self: None)
        monkeypatch.setattr(tunnel.time, "sleep", lambda s: None)
        monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)

    def test_quick_mode_starts_with_no_url_even_when_public_url_is_set(self):
        cfg = TunnelConfig(type="quick")
        t = tunnel.Tunnel(cfg, public_url="https://stale-name.trycloudflare.com", port=9999)
        assert t.captured_url is None

    def test_quick_mode_captures_the_fresh_url_over_a_stale_public_url(self, monkeypatch):
        self._patched(monkeypatch, [b"https://fresh-name.trycloudflare.com\n"])
        cfg = TunnelConfig(type="quick")
        t = tunnel.Tunnel(cfg, public_url="https://stale-name.trycloudflare.com", port=9999)
        t.start()
        t._reader.join(timeout=1)
        assert t.captured_url == "https://fresh-name.trycloudflare.com"

    def test_ngrok_random_captures_the_fresh_url_over_a_stale_public_url(self, monkeypatch):
        self._patched(monkeypatch, [b"url=https://fresh1234.ngrok-free.app\n"])
        cfg = TunnelConfig(type="ngrok", url_mode="random")
        t = tunnel.Tunnel(cfg, public_url="https://stale1234.ngrok-free.app", port=9999)
        assert t.captured_url is None
        t.start()
        t._reader.join(timeout=1)
        assert t.captured_url == "https://fresh1234.ngrok-free.app"

    def test_fixed_url_modes_still_keep_the_configured_public_url(self):
        named = tunnel.Tunnel(
            TunnelConfig(type="cloudflared", credentials_json="c.json"),
            public_url="https://agent-takkub.example.com",
            port=9999,
        )
        fixed = tunnel.Tunnel(
            TunnelConfig(type="ngrok", url_mode="fixed", ngrok_domain="takkub.ngrok-free.app"),
            public_url="https://takkub.ngrok-free.app",
            port=9999,
        )
        bat = tunnel.Tunnel(
            TunnelConfig(type="bat", credentials_json="./my-tunnel.sh"),
            public_url="https://my.fixed.example.com",
            port=9999,
        )
        assert named.captured_url == "https://agent-takkub.example.com"
        assert fixed.captured_url == "https://takkub.ngrok-free.app"
        assert bat.captured_url == "https://my.fixed.example.com"

    def test_scrapes_public_url_predicate(self):
        assert tunnel.scrapes_public_url(TunnelConfig(type="quick")) is True
        assert tunnel.scrapes_public_url(TunnelConfig(type="ngrok", url_mode="random")) is True
        assert tunnel.scrapes_public_url(TunnelConfig(type="ngrok", url_mode="fixed")) is False
        assert tunnel.scrapes_public_url(TunnelConfig(type="cloudflared")) is False
        assert tunnel.scrapes_public_url(TunnelConfig(type="bat")) is False


class TestScrapedModeLivenessCheck:
    """Review 2026-09-23: `_start_quick`/`_start_ngrok` never looked at
    `proc.poll()` (only named mode did), so a cloudflared/ngrok that exited
    at once was indistinguishable from one still waiting to print its URL —
    `captured_url` just never landed and nothing said why."""

    def _patched(self, monkeypatch, proc):
        monkeypatch.setattr(tunnel, "_spawn", lambda argv, extra_env=None: proc)
        monkeypatch.setattr(tunnel.Tunnel, "_own_job_if_windows", lambda self: None)
        monkeypatch.setattr(tunnel.time, "sleep", lambda s: None)
        monkeypatch.setattr(tunnel.shutil, "which", lambda name: None)

    def test_quick_mode_dead_process_raises_with_its_output(self, monkeypatch):
        proc = _FakeProc(returncode=1, lines=[b"failed to connect to the edge\n"])
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(TunnelConfig(type="quick"), public_url="", port=9999)
        with pytest.raises(tunnel.TunnelError, match="cloudflared exited immediately"):
            t.start()
        assert t._proc is None
        assert "failed to connect to the edge" in t.last_output
        assert not tunnel._PID_FILE.exists()

    def test_ngrok_random_dead_process_raises(self, monkeypatch):
        proc = _FakeProc(returncode=1, lines=[b"ERROR: authentication failed\n"])
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(TunnelConfig(type="ngrok", url_mode="random"), public_url="", port=9999)
        with pytest.raises(tunnel.TunnelError, match="ngrok exited immediately"):
            t.start()
        assert t._proc is None
        assert "authentication failed" in t.last_output

    def test_quick_mode_live_process_starts_and_keeps_an_output_tail(self, monkeypatch):
        proc = _FakeProc(
            returncode=None,
            lines=[b"starting...\n", b"https://fresh-name.trycloudflare.com\n"],
        )
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(TunnelConfig(type="quick"), public_url="", port=9999)
        t.start()
        t._reader.join(timeout=1)
        assert t._proc is proc
        assert t.captured_url == "https://fresh-name.trycloudflare.com"
        assert t.last_output == "starting...\nhttps://fresh-name.trycloudflare.com"


def test_real_platform_constant_is_sane():
    # Sanity check the module imported cleanly on whatever OS is running
    # this test — CI runs both windows-latest and macos-latest.
    assert sys.platform in ("win32", "darwin", "linux")


class _FakePsutilProcess:
    def __init__(self, create_time: float) -> None:
        self._create_time = create_time

    def create_time(self) -> float:
        return self._create_time


class TestPidFileWriteAndClear:
    """#197: `Tunnel.start()`/`stop()` write/clear the pid file that
    `reap_orphan_tunnel()` later reads at boot."""

    def _cfg(self, tmp_path):
        creds = tmp_path / "creds.json"
        creds.write_text(json.dumps({"TunnelID": _UUID}), encoding="utf-8")
        return TunnelConfig(type="cloudflared", credentials_json=str(creds))

    def _patched(self, monkeypatch, proc):
        monkeypatch.setattr(tunnel, "_spawn", lambda argv, extra_env=None: proc)
        monkeypatch.setattr(tunnel.Tunnel, "_own_job_if_windows", lambda self: None)
        monkeypatch.setattr(tunnel.time, "sleep", lambda s: None)

    def test_start_writes_pid_file_with_owner_identity(self, monkeypatch, tmp_path):
        proc = _FakeProc(returncode=None, pid=54321)
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(self._cfg(tmp_path), public_url="https://x.example.com", port=8899)
        t.start()

        assert tunnel._PID_FILE.exists()
        data = json.loads(tunnel._PID_FILE.read_text(encoding="utf-8"))
        assert data["pid"] == 54321
        assert data["owner_pid"] == os.getpid()
        assert data["owner_create_time"] == pytest.approx(psutil.Process(os.getpid()).create_time())
        assert data["config_path"]  # named-tunnel mode records the rendered config.yml path
        assert data["instance_lock_id"]

    def test_start_writes_no_pid_file_when_named_verification_fails(self, monkeypatch, tmp_path):
        proc = _FakeProc(returncode=1, lines=[])
        self._patched(monkeypatch, proc)
        t = tunnel.Tunnel(self._cfg(tmp_path), public_url="https://x.example.com", port=8899)
        with pytest.raises(tunnel.TunnelError):
            t.start()
        assert not tunnel._PID_FILE.exists()

    def test_stop_clears_a_matching_pid_file(self, monkeypatch):
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: None)
        tunnel._PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        tunnel._PID_FILE.write_text(json.dumps({"pid": 4242}), encoding="utf-8")
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(pid=4242)

        t.stop(wait=True)

        assert not tunnel._PID_FILE.exists()

    def test_stop_leaves_a_different_tunnels_pid_file_alone(self, monkeypatch):
        """A stale/racing pid file recording some OTHER tunnel's pid must
        never be deleted by the wrong `Tunnel.stop()`."""
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: None)
        tunnel._PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        tunnel._PID_FILE.write_text(json.dumps({"pid": 9999}), encoding="utf-8")
        cfg = TunnelConfig(type="bat", credentials_json="./quick-tunnel.sh")
        t = tunnel.Tunnel(cfg, public_url="", port=8899)
        t._proc = _FakeProc(pid=4242)

        t.stop(wait=True)

        assert tunnel._PID_FILE.exists()
        assert json.loads(tunnel._PID_FILE.read_text(encoding="utf-8"))["pid"] == 9999


class TestReapOrphanTunnel:
    """#197: boot-time cleanup for a tunnel whose owning cockpit died
    without calling `Tunnel.stop()` (hard-kill, crash — proven live via
    docs/audit/2026-08-14-remote-tunnel-orphan-repro.md)."""

    def _write_pid_file(self, pid: int, owner_pid: int, owner_create_time: float) -> None:
        tunnel._PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        tunnel._PID_FILE.write_text(
            json.dumps(
                {
                    "pid": pid,
                    "owner_pid": owner_pid,
                    "owner_create_time": owner_create_time,
                    "instance_lock_id": "test-lock",
                }
            ),
            encoding="utf-8",
        )

    def test_no_pid_file_is_a_no_op(self, monkeypatch):
        killed = []
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: killed.append(pid))
        tunnel.reap_orphan_tunnel()
        assert killed == []

    def test_corrupt_pid_file_is_cleared_without_raising(self, monkeypatch):
        tunnel._PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        tunnel._PID_FILE.write_text("{not json", encoding="utf-8")
        tunnel.reap_orphan_tunnel()  # must not raise
        assert not tunnel._PID_FILE.exists()

    def test_dead_tunnel_process_just_clears_the_file(self, monkeypatch):
        self._write_pid_file(pid=999999, owner_pid=os.getpid(), owner_create_time=0.0)
        monkeypatch.setattr(psutil, "pid_exists", lambda pid: False)
        killed = []
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: killed.append(pid))

        tunnel.reap_orphan_tunnel()

        assert killed == []
        assert not tunnel._PID_FILE.exists()

    def test_live_tunnel_with_live_matching_owner_is_left_alone(self, monkeypatch):
        """The common non-orphan case: a live cockpit still legitimately owns
        this tunnel (this IS the running session, or a restart-successor
        checking mid-handoff) — must not be touched."""
        real_create_time = psutil.Process(os.getpid()).create_time()
        self._write_pid_file(pid=12345, owner_pid=os.getpid(), owner_create_time=real_create_time)
        monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
        killed = []
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: killed.append(pid))

        tunnel.reap_orphan_tunnel()

        assert killed == []
        assert tunnel._PID_FILE.exists()

    def test_live_tunnel_with_dead_owner_is_reaped(self, monkeypatch):
        self._write_pid_file(pid=12345, owner_pid=999998, owner_create_time=111.0)

        def _pid_exists(pid):
            return pid == 12345  # tunnel alive, owner (999998) is not

        monkeypatch.setattr(psutil, "pid_exists", _pid_exists)
        killed = []
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: killed.append(pid))

        tunnel.reap_orphan_tunnel()

        assert killed == [12345]
        assert not tunnel._PID_FILE.exists()

    def test_live_tunnel_with_reused_owner_pid_is_reaped(self, monkeypatch):
        """PID-reuse guard: `owner_pid` is alive, but it's a DIFFERENT
        process now (create_time mismatch) — must still be treated as
        orphaned, not "still owned"."""
        self._write_pid_file(pid=12345, owner_pid=os.getpid(), owner_create_time=1.0)
        monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
        monkeypatch.setattr(psutil, "Process", lambda pid: _FakePsutilProcess(create_time=999.0))
        killed = []
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: killed.append(pid))

        tunnel.reap_orphan_tunnel()

        assert killed == [12345]
        assert not tunnel._PID_FILE.exists()

    def test_non_int_pid_clears_the_file_without_killing(self, monkeypatch):
        tunnel._PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        tunnel._PID_FILE.write_text(json.dumps({"pid": "not-a-pid"}), encoding="utf-8")
        killed = []
        monkeypatch.setattr(tunnel, "_tree_kill", lambda pid: killed.append(pid))

        tunnel.reap_orphan_tunnel()

        assert killed == []
        assert not tunnel._PID_FILE.exists()
