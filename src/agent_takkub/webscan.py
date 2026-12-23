"""`takkub webscan <url>`: scan a web server we own with Nikto, run from its
official Docker image (nothing is vendored: Nikto is GPLv3 and its database
files may not be redistributed).

Two profiles:

* ``safe`` (default) asks only for files, misconfiguration, information
  disclosure and software versions. It sends no injection, upload or
  denial-of-service probes, so it fits a running production host.
* ``full`` runs every Nikto test except denial of service. It fires injection
  probes, so it is refused for a non-local host unless the caller passes
  ``allow_remote_full`` (meant for a UAT host, never production).

Works the same on Windows and macOS: Docker is started with an argv list and
the report directory is the only bind mount.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from ._win_console import SUBPROCESS_NO_WINDOW

# Pinned to a full version (iron rule 2). Read from the registry, not invented.
NIKTO_IMAGE = "ghcr.io/sullo/nikto:2.6.1"
DOCKER_HOST_ALIAS = "host.docker.internal"

# Nikto -Tuning: 1 interesting file, 2 misconfiguration, 3 information
# disclosure, b software identification. "x6" = everything except DoS.
PROFILES: dict[str, str] = {"safe": "123b", "full": "x6"}

DEFAULT_MAXTIME_S = 600
MAX_MAXTIME_S = 3600
_LOOPBACK_NAMES = {"localhost", DOCKER_HOST_ALIAS}
_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?$")


class WebscanError(ValueError):
    """The scan cannot start; the message says what to change."""


def parse_target(url: str) -> tuple[str, str, int | None]:
    """Return (scheme, host, port) of an http(s) URL, or raise WebscanError."""
    raw = (url or "").strip()
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise WebscanError(f"URL ไม่ถูกต้อง: {raw!r} ({exc})") from exc
    host = (parts.hostname or "").strip()
    if parts.scheme not in {"http", "https"} or not host:
        raise WebscanError(f"ต้องเป็น URL เต็มที่ขึ้นต้นด้วย http:// หรือ https:// (ได้ {raw!r})")
    if parts.username or parts.password:
        raise WebscanError("ห้ามใส่ user:password ใน URL (จะไปค้างใน log และไฟล์รายงาน)")
    if not (_HOST_RE.match(host) or _is_ip(host)):
        raise WebscanError(f"ชื่อ host ไม่ถูกต้อง: {host!r}")
    return parts.scheme, host, port


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def is_loopback(host: str) -> bool:
    if host.lower() in _LOOPBACK_NAMES:
        return True
    return _is_ip(host) and ipaddress.ip_address(host).is_loopback


def is_local_target(host: str) -> bool:
    """True for this machine or a private network address (not the internet)."""
    if is_loopback(host):
        return True
    return _is_ip(host) and ipaddress.ip_address(host).is_private


def report_dir() -> Path:
    base = os.environ.get("TAKKUB_ARTIFACTS_DIR") or tempfile.gettempdir()
    return Path(base) / "webscan"


def build_docker_argv(
    url: str,
    out_dir: Path,
    out_name: str,
    *,
    profile: str = "safe",
    maxtime_s: int = DEFAULT_MAXTIME_S,
    pause_s: int = 0,
    allow_remote_full: bool = False,
) -> list[str]:
    """The exact `docker run` argv for one scan. Raises WebscanError when the
    target or the options are not acceptable."""
    scheme, host, port = parse_target(url)
    if profile not in PROFILES:
        raise WebscanError(f"profile ต้องเป็น {' หรือ '.join(PROFILES)} (ได้ {profile!r})")
    if profile == "full" and not is_local_target(host) and not allow_remote_full:
        raise WebscanError(
            "profile full ยิงคำขอทดสอบ injection ใส่เป้าหมาย จึงใช้ได้กับเครื่องนี้/วงในเท่านั้น "
            f"— {host} เป็น host ภายนอก: ใช้ profile safe หรือถ้าเป็น UAT ของเราเอง "
            "ให้ใส่ --allow-remote-full (ห้ามใช้กับ prod)"
        )
    if not 10 <= int(maxtime_s) <= MAX_MAXTIME_S:
        raise WebscanError(f"--maxtime ต้องอยู่ระหว่าง 10 ถึง {MAX_MAXTIME_S} วินาที")
    if not 0 <= int(pause_s) <= 30:
        raise WebscanError("--pause ต้องอยู่ระหว่าง 0 ถึง 30 วินาที")

    # A container cannot reach the host's loopback: go through Docker's alias.
    # No `-vhost`: Nikto 2.6.1 then fails to connect at all (seen live), so a
    # local server receives `Host: host.docker.internal`.
    scan_host = DOCKER_HOST_ALIAS if is_loopback(host) and host != DOCKER_HOST_ALIAS else host
    netloc = f"[{scan_host}]" if ":" in scan_host else scan_host
    if port:
        netloc = f"{netloc}:{port}"
    argv = [
        "docker", "run", "--rm",
        "--add-host", f"{DOCKER_HOST_ALIAS}:host-gateway",
        "-v", f"{out_dir.resolve()}:/out",
        NIKTO_IMAGE,
        "-h", f"{scheme}://{netloc}/",
        "-Tuning", PROFILES[profile],
        "-maxtime", f"{int(maxtime_s)}s",
        "-nointeractive", "-ask", "no", "-nocheck",
        "-Format", "json", "-o", f"/out/{out_name}",
    ]  # fmt: skip
    if pause_s:
        argv += ["-Pause", str(int(pause_s))]
    return argv


def load_findings(report: Path) -> list[dict]:
    """Findings from a Nikto JSON report; [] when it is missing or unreadable."""
    try:
        data = json.loads(report.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    hosts = data if isinstance(data, list) else [data]
    out: list[dict] = []
    for h in hosts:
        if isinstance(h, dict):
            out.extend(v for v in (h.get("vulnerabilities") or []) if isinstance(v, dict))
    return out


def format_summary(findings: list[dict]) -> str:
    """Console summary: grade line, a count per severity, then every finding
    grouped worst-first with its severity tag."""
    from . import webscan_report

    score, grade = webscan_report.score_and_grade(findings)
    by_sev = webscan_report.counts(findings)
    tally = " · ".join(
        f"{webscan_report._SEV_TH[s]} {by_sev[s]}"
        for s in webscan_report.SEVERITY_ORDER
        if by_sev[s]
    )
    lines = [
        f"เกรด {grade} ({score}/100) · พบ {len(findings)} รายการ" + (f" — {tally}" if tally else "")
    ]
    ranked = sorted(
        findings, key=lambda f: webscan_report.SEVERITY_ORDER.index(webscan_report.classify(f)[0])
    )
    for f in ranked:
        sev, impact, fix = webscan_report.classify(f)
        tag = webscan_report._SEV_TH[sev]
        where = f"{f.get('method', '')} {f.get('url', '')}".strip()
        lines.append(f"  [{tag}] ({webscan_report.engine_label(f)}) {where}: {f.get('msg', '')}")
        lines.append(f"      เสี่ยง: {impact}")
        lines.append(f"      แก้: {fix}")
    return "\n".join(lines)


NOT_COVERED = (
    "สิ่งที่ Nikto ไม่ได้ตรวจ: สิทธิ์เข้าถึงของ API, หน้าที่อยู่หลัง login, logic ของแอป "
    "และโค้ดฝั่งเซิร์ฟเวอร์ · ผลแต่ละข้อเป็นเบาะแส ต้องยืนยันกับของจริงก่อนสรุป "
    "(0 รายการไม่ได้แปลว่าปลอดภัย)"
)


def _stream_proc(
    argv: list[str], timeout_s: int, on_line, env: dict | None = None
) -> tuple[str, int]:
    """Run `argv`, calling on_line(line) for each stdout line as it arrives,
    and return (full_stdout, returncode). A watchdog kills the process after
    timeout_s so a hung docker/Nikto cannot block forever."""
    import threading

    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
        creationflags=SUBPROCESS_NO_WINDOW,
    )
    timer = threading.Timer(timeout_s, lambda: proc.kill())
    timer.start()
    lines: list[str] = []
    try:
        for line in proc.stdout or ():
            line = line.rstrip("\n")
            lines.append(line)
            try:
                on_line(line)
            except Exception:  # a UI callback must never break the scan
                pass
        proc.wait()
    finally:
        timer.cancel()
        try:
            if proc.stdout:
                proc.stdout.close()
        except OSError:
            pass
    return "\n".join(lines), proc.returncode


def run_scan(
    url: str,
    *,
    profile: str = "safe",
    maxtime_s: int = DEFAULT_MAXTIME_S,
    pause_s: int = 0,
    allow_remote_full: bool = False,
    out_dir: Path | None = None,
    on_line=None,
    write_html: bool = True,
    out_name: str | None = None,
) -> dict:
    """Run one Nikto scan and return {ok, msg, report, findings}. When `on_line` is
    given, each Nikto stdout line is streamed to it live (for a UI log)."""
    out_dir = out_dir or report_dir()
    _, host, _ = parse_target(url)
    out_name = out_name or (
        f"{re.sub(r'[^A-Za-z0-9.-]', '_', host)}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    )
    argv = build_docker_argv(
        url,
        out_dir,
        out_name,
        profile=profile,
        maxtime_s=maxtime_s,
        pause_s=pause_s,
        allow_remote_full=allow_remote_full,
    )
    if not shutil.which("docker"):
        raise WebscanError(
            "ไม่พบคำสั่ง docker — webscan รัน Nikto จาก Docker image ต้องติดตั้งและเปิด Docker ก่อน"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    deadline = int(maxtime_s) + 300  # image pull on first use
    try:
        if on_line is not None:
            stdout, returncode = _stream_proc(argv, deadline, on_line)
        else:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=deadline,
                check=False,
                creationflags=SUBPROCESS_NO_WINDOW,
            )
            stdout, returncode = (proc.stdout or ""), proc.returncode
    except subprocess.TimeoutExpired:
        return {"ok": False, "msg": "docker ไม่จบภายในเวลาที่กำหนด", "report": None, "findings": []}
    report = out_dir / out_name
    if returncode != 0 or not report.is_file():
        tail = "\n".join((stdout or "").strip().splitlines()[-8:])
        return {
            "ok": False,
            "msg": f"สแกนไม่สำเร็จ (docker exit {returncode}, ไม่มีไฟล์รายงาน)\n{tail}",
            "report": None,
            "findings": [],
        }
    findings = load_findings(report)
    # Nikto exits 0 and files "could not connect" as a finding with id FAIL.
    failed = [f for f in findings if str(f.get("id")) == "FAIL"]
    if failed:
        return {
            "ok": False,
            "msg": f"Nikto ต่อเป้าหมายไม่ได้: {failed[0].get('msg', '')}",
            "report": str(report),
            "findings": [],
        }
    cut = "maximum execution time" in (stdout or "")

    from . import webscan_report

    score, grade = webscan_report.score_and_grade(findings)
    html_report = report.with_suffix(".html")
    if write_html:
        _write_single_html(html_report, url, profile, findings, cut)
    return {
        "ok": True,
        "msg": f"{len(findings)} finding(s) · เกรด {grade} ({score}/100)"
        + (" · หยุดเพราะครบ --maxtime ผลอาจไม่ครบ" if cut else ""),
        "report": str(report),
        "report_html": str(html_report) if write_html else "",
        "findings": findings,
        "score": score,
        "grade": grade,
        "cut_short": cut,
    }


def _write_single_html(path: Path, url: str, profile: str, findings: list[dict], cut: bool) -> None:
    from . import webscan_report

    path.write_text(
        webscan_report.build_html(
            target=url,
            profile=profile,
            findings=findings,
            cut_short=cut,
            not_covered=NOT_COVERED,
        ),
        encoding="utf-8",
    )


# ── deep scan: every engine, one report ─────────────────────────────────
DEEP_NOT_COVERED = (
    "สิ่งที่เครื่องมืออัตโนมัติชุดนี้ยังจับไม่ได้: ช่องโหว่ใน logic ของธุรกิจ (ราคา การจอง การจ่ายเงิน) "
    "และสิทธิ์ข้ามผู้ใช้ที่ต้องเข้าใจว่าข้อมูลชิ้นไหนเป็นของใคร ส่วนนี้ต้องให้คนหรือสกิล security-audit "
    "ไล่จากซอร์สโค้ด · ผลแต่ละข้อเป็นเบาะแส ต้องยืนยันกับของจริงก่อนสรุป (0 รายการไม่ได้แปลว่าปลอดภัย)"
)
_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_ENGINE_DEADLINE_S = {"nuclei": 2700, "tls": 900, "semgrep": 1200, "osv": 600, "gitleaks": 600}


def check_profile(url: str, profile: str, allow_remote_full: bool) -> tuple[str, str, int | None]:
    """Validate one target for a profile; returns (scheme, host, port)."""
    scheme, host, port = parse_target(url)
    if profile not in PROFILES:
        raise WebscanError(f"profile ต้องเป็น {' หรือ '.join(PROFILES)} (ได้ {profile!r})")
    if profile == "full" and not is_local_target(host) and not allow_remote_full:
        raise WebscanError(
            "profile full ยิงคำขอโจมตีจริงใส่เป้าหมาย (injection และส่งฟอร์ม) จึงใช้ได้กับเครื่องนี้/วงในเท่านั้น "
            f"— {host} เป็น host ภายนอก: ใช้ profile safe หรือถ้าเป็น UAT ของเราเอง "
            "ให้ใส่ --allow-remote-full (ห้ามใช้กับ prod)"
        )
    return scheme, host, port


def container_url(url: str) -> str:
    """The same URL as a container must spell it: this machine's loopback is
    reached through Docker's host alias."""
    scheme, host, port = parse_target(url)
    if is_loopback(host):
        host = DOCKER_HOST_ALIAS
    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc = f"{netloc}:{port}"
    parts = urlsplit(url.strip())
    path = parts.path or "/"
    return f"{scheme}://{netloc}{path}" + (f"?{parts.query}" if parts.query else "")


def resolve_engines(engines, *, has_targets: bool, source: Path | None) -> list[str]:
    """The engines to run, in a fixed order. None = every engine that applies."""
    from . import webscan_engines as eng

    known = (*eng.URL_ENGINES, *eng.SOURCE_ENGINES)
    wanted = [str(e).strip().lower() for e in (engines or known) if str(e).strip()]
    bad = [e for e in wanted if e not in known]
    if bad:
        raise WebscanError(f"ไม่รู้จัก engine {', '.join(bad)} (มี: {', '.join(known)})")
    out = [e for e in eng.URL_ENGINES if e in wanted and has_targets]
    out += [e for e in eng.SOURCE_ENGINES if e in wanted and source is not None]
    if not out:
        raise WebscanError("ไม่มี engine ให้รัน: ใส่ URL อย่างน้อยหนึ่งตัว หรือ --source <โฟลเดอร์ซอร์ส>")
    return out


def _run_engine(
    argv: list[str], deadline_s: int, on_line, env: dict, secret: str
) -> tuple[str, int, bool]:
    """Run one engine container. Returns (output, returncode, timed_out); the
    login secret is masked in every line that leaves this function."""
    started = time.monotonic()

    def emit(line: str) -> None:
        if on_line is not None:
            on_line(line.replace(secret, "***") if secret else line)

    stdout, code = _stream_proc(argv, deadline_s, emit, env=env)
    if secret:
        stdout = stdout.replace(secret, "***")
    timed_out = code != 0 and time.monotonic() - started >= deadline_s - 1
    return stdout, code, timed_out


def _dedupe(findings: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    out = []
    for f in findings:
        key = (f.get("engine"), f.get("method"), f.get("url"), f.get("msg"))
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


def run_deep(
    targets: list[str],
    *,
    profile: str = "safe",
    engines=None,
    source: str | Path | None = None,
    auth_header: str = "",
    auth_value: str = "",
    login_url: str = "",
    allow_remote_full: bool = False,
    maxtime_s: int = DEFAULT_MAXTIME_S,
    pause_s: int = 0,
    out_dir: Path | None = None,
    on_line=None,
) -> dict:
    """Run every requested engine against every target (and the source tree),
    then write one JSON, one HTML report and one fix list.

    An engine that fails or is skipped never hides: it is listed in
    `coverage` with the reason, and the report shows it."""
    from . import webscan_engines as eng
    from . import webscan_report

    targets = [t.strip() for t in targets if t and t.strip()]
    checked = [(t, *check_profile(t, profile, allow_remote_full)) for t in targets]
    src = Path(source).expanduser() if source else None
    if src is not None and not src.is_dir():
        raise WebscanError(f"--source ต้องเป็นโฟลเดอร์ที่มีอยู่จริง (ได้ {str(source)!r})")
    plan = resolve_engines(engines, has_targets=bool(checked), source=src)
    auth_header = (auth_header or "").strip()
    if auth_header or auth_value:
        if not _HEADER_NAME_RE.match(auth_header):
            raise WebscanError("ชื่อ header สำหรับล็อกอินไม่ถูกต้อง (เช่น Authorization หรือ Cookie)")
        if not auth_value or "\n" in auth_value or "\r" in auth_value:
            raise WebscanError("ต้องใส่ค่าของ header สำหรับล็อกอิน และห้ามมีการขึ้นบรรทัดใหม่")
    login_url = (login_url or "").strip()
    if login_url:
        # the same local/remote rule as a target: a login URL is shot at too
        _, login_host, _ = check_profile(login_url, profile, allow_remote_full)
        if login_host.lower() not in {h.lower() for _, _, h, _ in checked}:
            raise WebscanError(f"URL หน้า login ต้องอยู่บน host เดียวกับ URL ที่สแกน (ได้ {login_host})")
    if not 10 <= int(maxtime_s) <= MAX_MAXTIME_S:
        raise WebscanError(f"--maxtime ต้องอยู่ระหว่าง 10 ถึง {MAX_MAXTIME_S} วินาที")
    if not shutil.which("docker"):
        raise WebscanError(
            "ไม่พบคำสั่ง docker — webscan รันเครื่องมือสแกนจาก Docker image ต้องติดตั้งและเปิด Docker ก่อน"
        )
    out_dir = out_dir or report_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    env = dict(os.environ)
    if auth_header:
        env[eng.AUTH_ENV_VALUE] = env[eng.ZAP_AUTH_ENV_VALUE] = auth_value

    def say(line: str) -> None:
        if on_line is not None:
            on_line(line)

    findings: list[dict] = []
    coverage: list[dict] = []

    def record(
        engine: str, where: str, status: str, note: str, rows: list[dict], t0: float
    ) -> None:
        for r in rows:
            r.setdefault("engine", engine)
            r["target"] = where
        findings.extend(rows)
        coverage.append(
            {
                "engine": engine,
                "label": eng.ENGINE_LABEL[engine],
                "scope": eng.ENGINE_SCOPE[engine],
                "target": where,
                "status": status,
                "note": note,
                "count": len(rows),
                "seconds": int(time.monotonic() - t0),
            }
        )
        say(
            f"== {eng.ENGINE_LABEL[engine]}: {status} · {len(rows)} รายการ"
            + (f" · {note}" if note else "")
        )

    def run_container(
        engine: str, where: str, argv: list[str], report: Path, deadline: int
    ) -> None:
        t0 = time.monotonic()
        say(f"== เริ่ม {eng.ENGINE_LABEL[engine]} → {where}")
        try:
            stdout, code, timed_out = _run_engine(argv, deadline, on_line, env, auth_value)
        except OSError as exc:
            record(engine, where, "failed", f"รัน docker ไม่ได้: {exc}", [], t0)
            return
        rows = eng.PARSERS[engine](report) if report.is_file() else []
        if not report.is_file():
            tail = " | ".join((stdout or "").strip().splitlines()[-3:])[:300]
            record(engine, where, "failed", f"ไม่มีไฟล์ผลลัพธ์ (exit {code}) {tail}", [], t0)
        elif timed_out:
            record(engine, where, "partial", "หยุดเพราะครบเวลา ผลอาจไม่ครบ", rows, t0)
        elif engine == "nuclei" and "unresponsive permanently" in stdout:
            record(
                engine, where, "partial",
                "เป้าหมายตอบไม่ทันจน Nuclei ข้ามไปบางส่วน ผลไม่ครบ ลองสแกนซ้ำตอนโหลดน้อย", rows, t0,
            )  # fmt: skip
        else:
            record(engine, where, "ok", "", rows, t0)

    for url, scheme, host, port in checked:
        slug = re.sub(r"[^A-Za-z0-9.-]", "_", host)
        c_url = container_url(url)
        c_host = DOCKER_HOST_ALIAS if is_loopback(host) else host
        for engine in (e for e in plan if e in eng.URL_ENGINES):
            name = f"{slug}-{stamp}-{engine}.json"
            if engine == "nikto":
                t0 = time.monotonic()
                say(f"== เริ่ม Nikto → {url}")
                try:
                    res = run_scan(
                        url, profile=profile, maxtime_s=maxtime_s, pause_s=pause_s,
                        allow_remote_full=allow_remote_full, out_dir=out_dir,
                        on_line=on_line or (lambda _l: None), write_html=False, out_name=name,
                    )  # fmt: skip
                except (WebscanError, OSError) as exc:
                    record(engine, url, "failed", str(exc), [], t0)
                    continue
                if not res["ok"]:
                    record(engine, url, "failed", res["msg"].splitlines()[0], [], t0)
                else:
                    note = "หยุดเพราะครบ --maxtime ผลอาจไม่ครบ" if res.get("cut_short") else ""
                    record(engine, url, "partial" if note else "ok", note, res["findings"], t0)
            elif engine == "tls":
                if scheme != "https":
                    record(
                        engine,
                        url,
                        "skipped",
                        "เป้าหมายไม่ใช่ HTTPS จึงไม่มี TLS ให้ตรวจ",
                        [],
                        time.monotonic(),
                    )
                    continue
                argv = eng.tls_argv(c_host, port, out_dir, name)
                run_container(engine, url, argv, out_dir / name, _ENGINE_DEADLINE_S["tls"])
            elif engine == "nuclei":
                name = f"{slug}-{stamp}-nuclei.jsonl"
                argv = eng.nuclei_argv(
                    c_url, out_dir, name, profile=profile, auth_header=auth_header
                )
                run_container(engine, url, argv, out_dir / name, _ENGINE_DEADLINE_S["nuclei"])
            elif engine == "zap":
                minutes = max(1, min(15, int(maxtime_s) // 120))
                argv = eng.zap_argv(
                    c_url, c_host, out_dir, name,
                    profile=profile, minutes=minutes, auth_header=auth_header,
                )  # fmt: skip
                # crawl time + passive wait; the full profile adds the attack phase
                deadline = minutes * 60 + (900 if profile == "safe" else 5400)
                run_container(engine, url, argv, out_dir / name, deadline)
            elif engine == "login":
                t0 = time.monotonic()
                if profile != "full":
                    record(
                        engine, url, "skipped",
                        "ต้องส่งรหัสผิดซ้ำหลายครั้ง จึงตรวจเฉพาะ profile full", [], t0,
                    )  # fmt: skip
                    continue
                from . import webscan_login

                say(f"== เริ่ม {eng.ENGINE_LABEL[engine]} → {url}")
                try:
                    status, note, rows = webscan_login.probe(
                        url, login_url=login_url, on_line=on_line
                    )
                except Exception as exc:  # one engine never takes the whole scan down
                    status, note, rows = "failed", f"ตรวจหน้า login ไม่ได้: {exc}", []
                record(engine, url, status, note, rows, t0)
    if src is not None:
        for engine in (e for e in plan if e in eng.SOURCE_ENGINES):
            name = f"source-{stamp}-{engine}.json"
            argv = eng.source_argv(engine, src, out_dir, name)
            run_container(engine, str(src), argv, out_dir / name, _ENGINE_DEADLINE_S[engine])

    findings = _dedupe(findings)
    label = re.sub(r"[^A-Za-z0-9.-]", "_", checked[0][2]) if checked else "source"
    if len(checked) > 1:
        label += f"-and-{len(checked) - 1}-more"
    base = f"{label}-{stamp}"  # the host has dots: never Path.with_suffix here
    shown_targets = targets + ([f"ซอร์ส: {src}"] if src is not None else [])
    score, grade = webscan_report.score_and_grade(findings)
    fix_text = webscan_report.fix_prompt(shown_targets, findings)
    meta = {
        "targets": shown_targets,
        "profile": profile,
        "logged_in": bool(auth_header),
        "score": score,
        "grade": grade,
        "coverage": coverage,
        "findings": findings,
    }
    json_path, html_path, fix_path = (
        out_dir / (base + ext) for ext in (".json", ".html", ".fix.md")
    )
    json_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    fix_path.write_text(fix_text, encoding="utf-8")
    html_path.write_text(
        webscan_report.build_html(
            target=" · ".join(shown_targets),
            profile=profile + (" · ล็อกอินด้วย header" if auth_header else ""),
            findings=findings,
            cut_short=any(c["status"] == "partial" for c in coverage),
            not_covered=DEEP_NOT_COVERED,
            coverage=coverage,
            fix_text=fix_text,
        ),
        encoding="utf-8",
    )
    ran = [c for c in coverage if c["status"] in {"ok", "partial"}]
    failed = [c for c in coverage if c["status"] == "failed"]
    msg = f"{len(findings)} รายการ · เกรด {grade} ({score}/100) · รันสำเร็จ {len(ran)}/{len(coverage)} เครื่องมือ"
    if failed:
        msg += " · ล้มเหลว: " + ", ".join(sorted({c["label"] for c in failed}))
    return {
        "ok": bool(ran),
        "msg": msg,
        "report": str(json_path),
        "report_html": str(html_path),
        "fix_path": str(fix_path),
        "fix_text": fix_text,
        "findings": findings,
        "coverage": coverage,
        "score": score,
        "grade": grade,
        "cut_short": any(c["status"] == "partial" for c in coverage),
    }
