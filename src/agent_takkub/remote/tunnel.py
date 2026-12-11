"""tunnel.py — spawn the user's tunnel process (§6.6, dual-mode).

Mode A (`type: "cloudflared"`, named tunnel + domain): the user drops in
their `credentials_json` + `public_url` + `bind_port`; we read the
`TunnelID` out of the credentials file, render `runtime/tunnel/config.yml`
from a template, and spawn `cloudflared ... run` directly. The URL is
`public_url` and is never captured from output.

Mode B (`type: "bat"`, quick tunnel / any other provider): the user's own
script is spawned with the port as arg + `TAKKUB_REMOTE_PORT` env, and its
stdout is scraped for a public URL via regex.

Both modes: spawned through `cmd /d /c` on Windows / `/bin/sh -c` on posix
for predictable quoting (X-check 5.1), and torn down with
`pty_session._tree_kill` (X-check 5.2) so a `cloudflared`/provider
grandchild the wrapping shell doesn't directly own is never orphaned.

H-E (outlive-crash defense): a graceful `Tunnel.stop()` (via `_tree_kill`)
only covers the case where our own process is still alive to call it.
Two more layers cover the case where it isn't:
  * Windows: the spawned process is assigned to a Job Object created with
    `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` — the OS closes our handles
    (including the job's) whenever this process dies, by any means, which
    kills every process still in the job. Kernel-enforced; survives a hard
    crash that no signal handler gets a chance to run for.
  * POSIX: `_spawn`'s `start_new_session=True` already makes the child the
    leader of its own process group (mirrors ptyprocess's `setsid`), so
    `_tree_kill`'s `killpg` reaps the whole descendant tree in one signal —
    there's no portable POSIX equivalent of Windows' kernel-level
    parent-death notification available here (Linux's `PR_SET_PDEATHSIG`
    needs a `preexec_fn`, which is unsafe in a multi-threaded process —
    this cockpit has several PTY/HTTP worker threads running by the time a
    tunnel spawns). The atexit/signal/`aboutToQuit` hooks wired into
    `RemoteControl`/`app.py`'s `_kill_all` are the POSIX defense-in-depth
    layer instead: they cover every graceful-ish termination path
    (Ctrl+C, SIGTERM, quit) even when this process wasn't the one that
    called `Tunnel.stop()` for cockpit-generic reasons.

Note: `TunnelConfig.credentials_json` is reused as "the one file/script path
the user supplied" for both modes (the cloudflared credentials JSON in Mode
A, the .bat/.sh script path in Mode B) — this matches the field the P0
scaffold already froze (`remote/config.py`), not a new convention invented
here.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path

import yaml

from ..config import RUNTIME_DIR
from ..pty_session import TEARDOWN_WAIT_CAP_S, _tree_kill, run_teardown
from .config import TunnelConfig

_log = logging.getLogger(__name__)

_URL_RE = re.compile(
    r"https://[^\s]+\.(?:trycloudflare\.com|ngrok[^\s]*|loca\.lt|lhr\.life|ts\.net)"
)
_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# H-D: strict hostname shape (labels of alnum/hyphen, no leading/trailing
# hyphen, 1-63 chars each) — anything that doesn't fully match this can't be
# a raw newline/colon/space smuggled through `urlsplit`'s lenient parsing.
_HOSTNAME_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))+$")
_TUNNEL_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class TunnelError(RuntimeError):
    pass


def scrapes_public_url(config: TunnelConfig) -> bool:
    """True for the modes whose public URL is assigned by the provider on
    every connect (cloudflared quick tunnel, ngrok random) and scraped from
    stdout — never known up front, never the same twice. Named cloudflared
    and ngrok-fixed know their hostname from config; `bat` honours whatever
    `public_url` the user typed for their own script."""
    return config.type == "quick" or (config.type == "ngrok" and config.url_mode == "random")


def _validate_public_url(public_url: str) -> str:
    """H-D: `public_url` ends up as the ingress hostname in a generated YAML
    config. Reject anything that isn't a bare `https://<hostname>` — no
    path/query/fragment/userinfo, no port, hostname matching a strict
    allowlist regex — so it can't smuggle extra YAML keys (a new ingress
    rule, a retargeted service) into the file. Returns the validated
    hostname.

    The control-character check runs on the raw string, before
    `urlsplit`: newer `urllib.parse` silently strips `\\t`/`\\r`/`\\n` while
    parsing (its own hardening against header/URL injection), which would
    otherwise make an injection attempt merely *look* like a harmless
    hostname by the time this function ever sees it split apart."""
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in public_url):
        raise TunnelError("public_url contains control characters")
    parsed = urllib.parse.urlsplit(public_url)
    if parsed.scheme != "https":
        raise TunnelError("public_url must be an https:// URL")
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
        raise TunnelError("public_url must be a bare https hostname (no path/query/fragment)")
    hostname = parsed.hostname or ""
    if not _HOSTNAME_RE.match(hostname):
        raise TunnelError(f"public_url has an invalid hostname: {hostname!r}")
    return hostname


def _read_tunnel_id(credentials_json: str) -> str:
    # H-D: absolute path only — this string is written verbatim into the
    # generated config.yml's `credentials-file:` value.
    if not Path(credentials_json).is_absolute():
        raise TunnelError("credentials_json must be an absolute path")
    try:
        data = json.loads(Path(credentials_json).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TunnelError(f"can't read tunnel credentials: {exc}") from exc
    tunnel_id = data.get("TunnelID") if isinstance(data, dict) else None
    if not tunnel_id or not _TUNNEL_ID_RE.match(tunnel_id):
        raise TunnelError("credentials json is missing a valid TunnelID (UUID)")
    return tunnel_id


def _write_named_config(tunnel: TunnelConfig, public_url: str, port: int) -> Path:
    # H-D: build the config as a dict and let `yaml.safe_dump` handle all
    # escaping — no more hand-rolled string templating that a newline/colon
    # in any of these values could break out of.
    import os

    hostname = _validate_public_url(public_url)
    tunnel_id = _read_tunnel_id(tunnel.credentials_json)
    config = {
        "tunnel": tunnel_id,
        "credentials-file": tunnel.credentials_json,
        "protocol": "auto",
        "ingress": [
            # localhost, always — never host.docker.internal or similar;
            # loopback is the whole point of "we bind LocalHost only" (§7.2).
            {"hostname": hostname, "service": f"http://localhost:{port}"},
            {"service": "http_status:404"},
        ],
    }
    out_dir = RUNTIME_DIR / "tunnel"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "config.yml"
    # #578: write atomically (temp + replace) to avoid partial reads on Windows
    # under xdist — a bare write_text can leave the file empty if the read
    # happens mid-write before flush completes.
    tmp_path = out_path.with_name(out_path.name + ".tmp")
    tmp_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    os.replace(tmp_path, out_path)
    return out_path


def _spawn(argv: list[str], extra_env: dict | None = None) -> subprocess.Popen:
    """5.1: platform-specific launch for predictable quoting — not because a
    direct `Popen([exe, *args])` is known to fail on this host."""
    env = {**os.environ, **extra_env} if extra_env else None
    if sys.platform == "win32":
        # cmd.exe reparses list2cmdline's output; escape its control
        # metacharacters so a config-supplied executable/script path cannot
        # append another command. Keep the wrapper for existing .bat support.
        command = subprocess.list2cmdline(argv)
        escaped: list[str] = []
        quoted = False
        for char in command:
            if char == '"':
                quoted = not quoted
            if not quoted and char in "&|<>^()":
                escaped.append("^")
            escaped.append(char)
        command = "".join(escaped)
        launch = ["cmd", "/d", "/c", command]
        return subprocess.Popen(
            launch,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            env=env,
        )
    launch = ["/bin/sh", "-c", shlex.join(argv)]
    return subprocess.Popen(
        launch,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,  # own process group, mirrors ptyprocess's setsid (5.2)
        creationflags=_CREATE_NO_WINDOW,
        env=env,
    )


if sys.platform == "win32":

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", ctypes.c_uint32),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", ctypes.c_uint32),
            ("Affinity", ctypes.c_void_p),
            ("PriorityClass", ctypes.c_uint32),
            ("SchedulingClass", ctypes.c_uint32),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("RO", "WO", "OO", "RT", "WT", "OT")]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOBOBJECTINFOCLASS_EXTENDED_LIMIT = 9

# Named-tunnel liveness check (bug: a friend's fresh machine reported
# remote-control silently not working, root-caused to cloudflared exiting
# immediately — bad/expired cert, a `credentials_json` copied verbatim from
# another machine's `remote.json`, etc. — with zero surfacing: `_spawn`
# only fails if the executable itself can't launch, so a same-process exit
# used to look identical to "started fine" all the way up to the pairing
# URL shown to the user). Short and best-effort on purpose: long enough to
# catch a same-process startup failure, short enough not to make every
# successful Enable click feel sluggish.
_STARTUP_CHECK_S = 0.4
_MAX_DRAINED_LINES = 20

# #197 (orphan tunnel on hard-kill): the Job Object layer above is
# best-effort and documented as such — `_create_kill_on_close_job` returns
# `None` on any failure (AV interference, `OpenProcess` denied, a Windows
# without job nesting) and `_own_job_if_windows` just logs and moves on.
# Proven by repro (docs/audit/2026-08-14-remote-tunnel-orphan-repro.md): with
# that layer absent, a hard-kill (TerminateProcess — Task Manager "End Task",
# a crash, `Stop-Process -Force`) of the cockpit process leaves the tunnel's
# `cmd.exe` wrapper + child alive forever with zero recovery. This PID file
# is the fallback: written on every successful `Tunnel.start()`, read once at
# boot by `reap_orphan_tunnel()` (called unconditionally from
# `RemoteControl.maybe_start`, before the `enabled` check — an orphan from a
# PREVIOUS session must be reaped even if THIS session doesn't want remote
# control on) so a genuinely-abandoned tunnel gets cleaned up on the very
# next launch instead of running forever.
#
# `owner_pid`/`owner_create_time` (not just `owner_pid`) guard against PID
# reuse: if the cockpit process that wrote this file has exited and Windows
# has since handed that PID to an unrelated process, comparing `create_time`
# (psutil, via `GetProcessTimes`) tells the two apart — a bare PID-liveness
# check alone would wrongly call the tunnel "still owned" forever.
# `instance_lock_id` is a fresh uuid4 per `Tunnel.start()` call, kept purely
# for log/debug correlation across a fleet of dev+prod instances.
_PID_FILE = RUNTIME_DIR / "tunnel" / "tunnel_pid.json"


def _write_pid_file(pid: int, config_path: str | None) -> None:
    """Best-effort: a failure here must not prevent the tunnel itself from
    running — it only means this particular start() won't be reapable if it
    later gets orphaned."""
    try:
        import psutil

        owner = psutil.Process(os.getpid())
        payload = {
            "pid": pid,
            "started_at": time.time(),
            "config_path": config_path,
            "instance_lock_id": str(uuid.uuid4()),
            "owner_pid": os.getpid(),
            "owner_create_time": owner.create_time(),
        }
        _PID_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _PID_FILE.with_suffix(_PID_FILE.suffix + ".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(_PID_FILE)
    except Exception:
        _log.exception("remote tunnel: failed to write pid file")


def _clear_pid_file() -> None:
    try:
        _PID_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def _clear_pid_file_if_matches(pid: int) -> None:
    """Used by `Tunnel.stop()` — only clear the file if it's actually still
    recording *this* tunnel's pid, so a stale/racing pid file from a
    different `Tunnel` instance (a quick restart, two instances) is never
    blown away by the wrong one's stop()."""
    try:
        if not _PID_FILE.exists():
            return
        data = json.loads(_PID_FILE.read_text(encoding="utf-8"))
        if data.get("pid") == pid:
            _PID_FILE.unlink(missing_ok=True)
    except (OSError, json.JSONDecodeError):
        pass


def reap_orphan_tunnel() -> None:
    """Boot-time cleanup (#197): if a previous session's tunnel PID file
    still points at a live process, and the cockpit that spawned it is gone
    (or that PID has been reused by something else since), the tunnel is
    genuinely orphaned — kill its whole process tree and clear the file.

    Never touches a process this cockpit didn't itself register: a
    cloudflared instance the user started outside the cockpit has no PID
    file here in the first place (issue #197 hypothesis 4) and is left
    alone. Best-effort and silent on any internal failure — this must never
    prevent the rest of boot from proceeding.
    """
    try:
        if not _PID_FILE.exists():
            return
        try:
            data = json.loads(_PID_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # Corrupt/unreadable — there's nothing to act on, but leaving a
            # file behind that will never parse would just wedge every
            # future boot's reaper the same way. Clear it and move on.
            _clear_pid_file()
            return
        pid = data.get("pid")
        owner_pid = data.get("owner_pid")
        owner_create_time = data.get("owner_create_time")
        if not isinstance(pid, int):
            _clear_pid_file()
            return

        import psutil

        if not psutil.pid_exists(pid):
            # Tunnel process is already gone — nothing to reap, just tidy up.
            _clear_pid_file()
            return

        owner_alive = False
        if isinstance(owner_pid, int) and psutil.pid_exists(owner_pid):
            try:
                owner_alive = psutil.Process(owner_pid).create_time() == owner_create_time
            except psutil.Error:
                owner_alive = False
        if owner_alive:
            # A live cockpit still claims this tunnel (e.g. mid-shutdown, or
            # this really is a legitimate still-running session) — do not
            # touch a process another live owner may still be using.
            return

        _log.warning(
            "remote tunnel: reaping orphaned tunnel pid=%s (owner pid=%s gone/reused, "
            "instance_lock_id=%s)",
            pid,
            owner_pid,
            data.get("instance_lock_id"),
        )
        _tree_kill(pid)
        _clear_pid_file()
    except Exception:
        _log.exception("remote tunnel: orphan reaper failed")


def is_tunnel_alive() -> bool:
    """Best-effort, disk-only "is a tunnel subprocess this cockpit spawned
    still alive right now" (#367 Remote Reports needs this from `cli.py`'s
    `report publish`/`list`, which cannot reach the live `RemoteControl`
    instance living inside the Qt process — no IPC round trip, just the same
    pid file `Tunnel.start()`/`stop()`/`reap_orphan_tunnel()` already
    maintain). Never raises: any read/parse/psutil failure reads as "not
    alive" rather than surfacing to a caller that only wants a yes/no."""
    try:
        if not _PID_FILE.exists():
            return False
        data = json.loads(_PID_FILE.read_text(encoding="utf-8"))
        pid = data.get("pid")
        if not isinstance(pid, int):
            return False
        import psutil

        return psutil.pid_exists(pid)
    except Exception:
        return False


def _create_kill_on_close_job() -> int | None:
    """H-E, Windows: a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
    If this process ever dies without running `Tunnel.stop()` first — a
    crash, a hard kill, power loss of the parent — Windows itself closes
    every handle this process held, including the job handle, which then
    kills every process still assigned to the job (the tunnel + whatever it
    spawned). This is kernel-enforced and survives death modes no
    atexit/signal handler ever could; the atexit/signal hooks in
    `RemoteControl`/`app.py` cover the *graceful* shutdown paths instead.
    Best-effort: never raises, a failure here just means H-E's Windows layer
    is absent and the process-group + atexit/signal layer is all that's left.
    """
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = kernel32.SetInformationJobObject(
            job,
            _JOBOBJECTINFOCLASS_EXTENDED_LIMIT,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            kernel32.CloseHandle(job)
            return None
        return job
    except Exception:
        return None


def _assign_to_job(job: int, pid: int) -> bool:
    """Returns whether the process is actually now protected by `job` — a
    caller that ignores this and assumes success believes a crash kills the
    child when in fact assignment silently failed (e.g. OpenProcess denied,
    already assigned to another job on old Windows without job nesting)."""
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        _PROCESS_ALL_ACCESS = 0x1F0FFF
        handle = kernel32.OpenProcess(_PROCESS_ALL_ACCESS, False, pid)
        if not handle:
            return False
        try:
            return bool(kernel32.AssignProcessToJobObject(job, handle))
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return False


class Tunnel:
    """Owns one running tunnel subprocess. `start()`/`stop()` only —
    `RemoteControl` decides when those fire."""

    def __init__(self, tunnel_config: TunnelConfig, public_url: str, port: int) -> None:
        self._config = tunnel_config
        self._public_url = public_url
        self._port = port
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._job: int | None = None
        # Mode A: URL is known upfront. Mode B: filled in by _scan_for_url.
        # A scraped mode always starts at None: `public_url` there is only
        # ever the hostname a PREVIOUS run was assigned (the Enable flow
        # persists it), and `_scan_for_url` only records the first match
        # while this is None — pre-seeding it kept the dead hostname and
        # ignored the fresh one every cockpit restart.
        self.captured_url: str | None = (
            None if scrapes_public_url(tunnel_config) else (public_url or None)
        )
        # Bounded tail of the child's stdout/stderr (merged) — kept so a
        # same-process startup failure (see `_verify_started`) can be
        # reported with cloudflared's own error text instead of nothing.
        self._last_output: list[str] = []
        # Named-tunnel mode only — the rendered config.yml path, kept so
        # `#197`'s pid file can record it (reaper diagnostics + `#193`'s
        # ingress-hostname-mismatch check both want to know which config a
        # still-running cloudflared process was launched with).
        self._config_path: str | None = None

    def start(self) -> None:
        if self._config.type == "cloudflared":
            self._start_named()
        elif self._config.type == "quick":
            self._start_quick()
        elif self._config.type == "ngrok":
            self._start_ngrok()
        else:
            self._start_bat()
        if self._proc is not None:
            _write_pid_file(self._proc.pid, self._config_path)

    @property
    def pid(self) -> int | None:
        """The wrapper process's pid (`cmd.exe`/`sh` on the spawn platform),
        not the real tunnel binary's grandchild pid — same identity
        `_tree_kill`/the pid file already key off of. Surfaced for the UI's
        "tunnel running (pid N)" status (#197 item 5)."""
        return self._proc.pid if self._proc is not None else None

    def _cloudflared_bin(self) -> str:
        # #710: explicit config → PATH → the copy `cloudflared_install`
        # downloaded into DATA_HOME/bin → bare name (so the launch error
        # names the binary instead of a blank).
        from .cloudflared_install import resolve_cloudflared

        try:
            found = resolve_cloudflared(self._config.cloudflared_bin)
        except Exception:
            found = None
        return found or self._config.cloudflared_bin or "cloudflared"

    def _ngrok_bin(self) -> str:
        return self._config.ngrok_bin or shutil.which("ngrok") or "ngrok"

    def _own_job_if_windows(self) -> None:
        if sys.platform != "win32" or self._proc is None:
            return
        job = _create_kill_on_close_job()
        if job is None:
            return
        if _assign_to_job(job, self._proc.pid):
            self._job = job
        else:
            _log.warning("remote tunnel: process not assigned to kill-on-close job object")
            try:
                ctypes.windll.kernel32.CloseHandle(job)  # type: ignore[attr-defined]
            except Exception:
                pass

    def _start_named(self) -> None:
        if not self._config.credentials_json or not self._public_url:
            raise TunnelError("named tunnel needs credentials_json + public_url")
        config_path = _write_named_config(self._config, self._public_url, self._port)
        self._config_path = str(config_path)
        argv = [
            self._cloudflared_bin(),
            "tunnel",
            "--config",
            str(config_path),
            "--credentials-file",
            self._config.credentials_json,
            "run",
        ]
        self._proc = _spawn(argv)
        self._own_job_if_windows()
        self._drain_output()
        self._verify_started("cloudflared")

    def _verify_started(self, name: str) -> None:
        """`_spawn`'s `Popen(...)` only raises if the executable itself
        can't be launched — it has no idea whether cloudflared then exits
        immediately because `--config`/`--credentials-file` don't parse
        (bad JSON, expired cert, a `credentials_json` path that doesn't
        exist on this machine), or a quick tunnel / ngrok dies on a bad
        authtoken, a blocked edge, an unsupported flag. Left unchecked, that
        dead process looks identical to a healthy one all the way up to the
        pairing URL shown to the user (and, for a scraped mode, to a
        `captured_url` that simply never lands). Best-effort and short:
        `proc.poll()` after a brief wait, not a real health check — a
        process that's still alive after this window is assumed to have
        started."""
        proc = self._proc
        if proc is None:
            return
        time.sleep(_STARTUP_CHECK_S)
        if proc.poll() is None:
            return
        if self._reader is not None:
            self._reader.join(timeout=1)
        self._proc = None
        detail = "\n".join(self._last_output) or f"exit code {proc.returncode}"
        raise TunnelError(f"{name} exited immediately: {detail}")

    def _start_quick(self) -> None:
        """Mode "quick" (addendum, no-domain path): cockpit spawns
        cloudflared's own quick-tunnel mode directly — no credentials file,
        no config.yml, no `public_url` up front. The random
        `*.trycloudflare.com` URL cloudflared prints to stdout is scraped by
        the same `_scan_for_url` Mode B (bat) already uses."""
        argv = [self._cloudflared_bin(), "tunnel", "--url", f"http://localhost:{self._port}"]
        self._proc = _spawn(argv)
        self._own_job_if_windows()
        self._reader = threading.Thread(target=self._scan_for_url, daemon=True)
        self._reader.start()
        self._verify_started("cloudflared")

    def _start_ngrok(self) -> None:
        """ngrok provider (addendum): "random" scrapes the assigned
        `*.ngrok-free.app` URL from stdout via `_scan_for_url`, same as
        quick-tunnel mode; "fixed" passes the user's reserved domain via
        `--url` — its `captured_url` is already set from `public_url`
        (`RemoteControl._start()`/dialog set it upfront), so the reader
        thread only drains stdout in that case. Authtoken setup (`ngrok
        config add-authtoken`) is the dialog's job at Enable time, not
        this class's — by the time `start()` runs, ngrok is assumed to
        already be authenticated on this machine."""
        if self._config.url_mode == "fixed":
            domain = self._config.ngrok_domain.strip()
            if not domain or not _HOSTNAME_RE.match(domain):
                raise TunnelError("ngrok fixed mode needs a valid domain")
            argv = [
                self._ngrok_bin(),
                "http",
                str(self._port),
                "--url",
                f"https://{domain}",
                "--log",
                "stdout",
            ]
        else:
            argv = [self._ngrok_bin(), "http", str(self._port), "--log", "stdout"]
        self._proc = _spawn(argv)
        self._own_job_if_windows()
        self._reader = threading.Thread(target=self._scan_for_url, daemon=True)
        self._reader.start()
        self._verify_started("ngrok")

    def _start_bat(self) -> None:
        script = self._config.credentials_json
        if not script:
            raise TunnelError("bat tunnel needs a script path")
        argv = [script, str(self._port)]
        self._proc = _spawn(argv, extra_env={"TAKKUB_REMOTE_PORT": str(self._port)})
        self._own_job_if_windows()
        self._reader = threading.Thread(target=self._scan_for_url, daemon=True)
        self._reader.start()

    def _drain_output(self) -> None:
        """Named-tunnel mode doesn't need the URL scraped, but the child's
        stdout pipe must still be drained or cloudflared blocks once its own
        log output fills the pipe buffer. The last `_MAX_DRAINED_LINES`
        lines are kept (not discarded) so `_verify_started` can report
        *why* cloudflared exited, instead of just that it did."""

        def _drain() -> None:
            proc = self._proc
            if proc is None or proc.stdout is None:
                return
            for line in proc.stdout:
                self._last_output.append(line.decode("utf-8", errors="replace").rstrip())
                del self._last_output[:-_MAX_DRAINED_LINES]

        self._reader = threading.Thread(target=_drain, daemon=True)
        self._reader.start()

    def _scan_for_url(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        for line in proc.stdout:
            text = line.decode("utf-8", errors="replace")
            self._last_output.append(text.rstrip())
            del self._last_output[:-_MAX_DRAINED_LINES]
            if self.captured_url is None:
                match = _URL_RE.search(text)
                if match:
                    self.captured_url = match.group(0)
                    _log.info("remote tunnel URL captured")

    @property
    def is_alive(self) -> bool:
        """Best-effort liveness check for the spawned process — a fresh
        `poll()`, not a cached flag, so a tunnel that dies well after
        `start()` returned (the silent-death bug this guards against) is
        caught the next time a caller asks, not just at startup."""
        return self._proc is not None and self._proc.poll() is None

    @property
    def last_output(self) -> str:
        """Tail of the child's recent stdout/stderr, newline-joined — kept
        by both reader threads (`_drain_output` for named mode,
        `_scan_for_url` for the scraped modes) so `_verify_started` and the
        sidebar's tunnel dot can show the provider's own error text."""
        return "\n".join(self._last_output)

    def stop(self, wait: bool = False) -> None:
        """Tear the tunnel down. The tree-kill runs off-thread (callers are on
        the Qt main thread); app shutdown waits via ``wait_for_teardowns``."""
        proc = self._proc
        self._proc = None
        job = self._job
        self._job = None
        if job is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(job)  # type: ignore[attr-defined]
            except Exception:
                pass
        if proc is None:
            return
        kill, clear_pid_file = _tree_kill, _clear_pid_file_if_matches

        def _kill() -> None:
            kill(proc.pid)
            clear_pid_file(proc.pid)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass

        thread = run_teardown(_kill, "tunnel-teardown")
        if wait and thread is not None:
            thread.join(TEARDOWN_WAIT_CAP_S)
