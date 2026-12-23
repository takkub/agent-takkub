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
        lines.append(f"  [{tag}] {f.get('method', '')} {f.get('url', '')}: {f.get('msg', '')}")
        lines.append(f"      เสี่ยง: {impact}")
        lines.append(f"      แก้: {fix}")
    return "\n".join(lines)


NOT_COVERED = (
    "สิ่งที่ Nikto ไม่ได้ตรวจ: สิทธิ์เข้าถึงของ API, หน้าที่อยู่หลัง login, logic ของแอป "
    "และโค้ดฝั่งเซิร์ฟเวอร์ · ผลแต่ละข้อเป็นเบาะแส ต้องยืนยันกับของจริงก่อนสรุป "
    "(0 รายการไม่ได้แปลว่าปลอดภัย)"
)


def _stream_proc(argv: list[str], timeout_s: int, on_line) -> tuple[str, int]:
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
) -> dict:
    """Run one scan and return {ok, msg, report, findings}. When `on_line` is
    given, each Nikto stdout line is streamed to it live (for a UI log)."""
    out_dir = out_dir or report_dir()
    _, host, _ = parse_target(url)
    out_name = f"{re.sub(r'[^A-Za-z0-9.-]', '_', host)}-{time.strftime('%Y%m%d-%H%M%S')}.json"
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
    html_report.write_text(
        webscan_report.build_html(
            target=url,
            profile=profile,
            findings=findings,
            cut_short=cut,
            not_covered=NOT_COVERED,
        ),
        encoding="utf-8",
    )
    return {
        "ok": True,
        "msg": f"{len(findings)} finding(s) · เกรด {grade} ({score}/100)"
        + (" · หยุดเพราะครบ --maxtime ผลอาจไม่ครบ" if cut else ""),
        "report": str(report),
        "report_html": str(html_report),
        "findings": findings,
        "score": score,
        "grade": grade,
        "cut_short": cut,
    }
