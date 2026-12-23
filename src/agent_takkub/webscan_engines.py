"""Scan engines `takkub webscan` runs next to Nikto, each from its own pinned
Docker image (nothing is vendored):

* ``nuclei``  known-CVE and misconfiguration templates
* ``tls``     testssl.sh: protocol, cipher and certificate weaknesses
* ``zap``     OWASP ZAP: crawls the site (optionally logged in through a
              request header) and reports what it sees; in the ``full``
              profile it also attacks every form and parameter it found
* ``semgrep`` / ``osv`` / ``gitleaks``  source tree: risky code patterns,
              dependencies with known CVEs, secrets committed to the repo

Every builder returns the exact ``docker run`` argv and every parser returns
findings in one shape, so the report and the score treat all engines alike:
``{engine, sev, method, url, msg, impact, fix, references}``.

A login secret never appears in an argv: it travels in the child process
environment and Docker copies it into the container (``-e NAME``).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

DOCKER_HOST_ALIAS = "host.docker.internal"

# Pinned to full versions (iron rule 2). Read from the registries, not invented.
IMAGES: dict[str, str] = {
    "nuclei": (
        "projectdiscovery/nuclei:v3.11.1"
        "@sha256:582d5546902e67052097cb2d07296c642d50a1afc5e44623cb038845df9a32eb"
    ),
    "tls": (  # 3.2.5; the registry only has the moving tag "3.2", so the digest is the pin
        "ghcr.io/testssl/testssl.sh:3.2"
        "@sha256:58f2a1aeca252dbc41b2cac0b04ddda1819ffcadbc60bc873f27b29eb61692dd"
    ),
    "zap": (
        "ghcr.io/zaproxy/zaproxy:2.17.1"
        "@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c"
    ),
    "semgrep": (
        "semgrep/semgrep:1.189.0"
        "@sha256:2408c330d17e5454690bb878ecbe48161ca20dca131c763128f0dc4b01e27d40"
    ),
    "osv": (
        "ghcr.io/google/osv-scanner:v2.8.0"
        "@sha256:ac5adadd5ad1bedcb2b09b68f7955084237754dbcc2cb77220fdb05d3d71cb7e"
    ),
    "gitleaks": (
        "zricethezav/gitleaks:v8.30.1"
        "@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"
    ),
}

URL_ENGINES = ("nikto", "nuclei", "tls", "zap", "login")
SOURCE_ENGINES = ("semgrep", "osv", "gitleaks")
ENGINE_LABEL = {
    "nikto": "Nikto",
    "nuclei": "Nuclei",
    "tls": "testssl.sh",
    "zap": "OWASP ZAP",
    "login": "ตรวจหน้า login",
    "semgrep": "Semgrep",
    "osv": "OSV-Scanner",
    "gitleaks": "Gitleaks",
}
# What each engine looks at, for the coverage table of the report.
ENGINE_SCOPE = {
    "nikto": "ไฟล์ที่หลุด การตั้งค่าเซิร์ฟเวอร์ และเวอร์ชันซอฟต์แวร์",
    "nuclei": "ช่องโหว่ที่มี CVE และการตั้งค่าผิดที่รู้จัก",
    "tls": "โปรโตคอล cipher และใบรับรอง HTTPS",
    "zap": "ไล่ทุกหน้าที่เข้าถึงได้ (รวมหลังล็อกอินเมื่อใส่ header) ฟอร์ม cookie และ header",
    "login": "หน้า login จำกัดจำนวนครั้งที่ใส่รหัสผิดหรือไม่ (เฉพาะ profile full)",
    "semgrep": "รูปแบบโค้ดที่เสี่ยงในซอร์ส",
    "osv": "dependency ที่มีช่องโหว่ซึ่งประกาศแล้ว",
    "gitleaks": "รหัสผ่าน คีย์ และ token ที่ค้างในซอร์ส",
}

# The env names Docker copies into the container for a logged-in scan.
AUTH_ENV_VALUE = "TAKKUB_WEBSCAN_AUTH_VALUE"
ZAP_AUTH_ENV_VALUE = "ZAP_AUTH_HEADER_VALUE"  # the name ZAP's own scripts read

_NUCLEI_CACHE = "takkub-nuclei-templates"
# Never sent to a host that is not ours to break: floods, fuzzing, password
# guessing and templates that change data.
_NUCLEI_SAFE_SKIP = "dos,fuzz,intrusive,bruteforce"


def _base(out_dir: Path) -> list[str]:
    return [
        "docker", "run", "--rm",
        "--add-host", f"{DOCKER_HOST_ALIAS}:host-gateway",
        "-v", f"{out_dir.resolve()}:/out",
    ]  # fmt: skip


def nuclei_argv(
    url: str, out_dir: Path, out_name: str, *, profile: str, auth_header: str = ""
) -> list[str]:
    skip = _NUCLEI_SAFE_SKIP if profile == "safe" else "dos"
    flags = [
        "-u", url, "-jsonl", "-o", f"/out/{out_name}",
        "-no-color", "-exclude-tags", skip,
        "-rate-limit", "30" if profile == "safe" else "100",
        "-concurrency", "10" if profile == "safe" else "25",
        "-timeout", "10",
    ]  # fmt: skip
    if profile == "safe":
        flags.append("-no-interactsh")
    argv = [*_base(out_dir), "-v", f"{_NUCLEI_CACHE}:/root/nuclei-templates"]
    if not auth_header:
        return [*argv, IMAGES["nuclei"], *flags]
    # The header value is expanded inside the container, never on our argv.
    quoted = " ".join("'" + f.replace("'", "'\\''") + "'" for f in flags)
    script = f'exec nuclei {quoted} -H "{auth_header}: ${AUTH_ENV_VALUE}"'
    return [
        *argv, "-e", AUTH_ENV_VALUE, "--entrypoint", "sh", IMAGES["nuclei"], "-c", script,
    ]  # fmt: skip


def tls_argv(host: str, port: int | None, out_dir: Path, out_name: str) -> list[str]:
    return [
        *_base(out_dir), "--user", "0:0", IMAGES["tls"],
        "--jsonfile", f"/out/{out_name}",
        "--quiet", "--color", "0", "--warnings", "batch",
        f"{host}:{port or 443}",
    ]  # fmt: skip


def zap_argv(
    url: str,
    host: str,
    out_dir: Path,
    out_name: str,
    *,
    profile: str,
    minutes: int,
    auth_header: str = "",
) -> list[str]:
    argv = [
        "docker", "run", "--rm", "--user", "0:0",
        "--add-host", f"{DOCKER_HOST_ALIAS}:host-gateway",
        "-v", f"{out_dir.resolve()}:/zap/wrk:rw",
    ]  # fmt: skip
    if auth_header:
        argv += [
            "-e", f"ZAP_AUTH_HEADER={auth_header}",
            "-e", f"ZAP_AUTH_HEADER_SITE={host}",
            "-e", ZAP_AUTH_ENV_VALUE,
        ]  # fmt: skip
    script = "zap-baseline.py" if profile == "safe" else "zap-full-scan.py"
    # -I: findings are data for the report, not a reason to fail the run.
    return [
        *argv, IMAGES["zap"], script,
        "-t", url, "-J", out_name, "-m", str(max(1, int(minutes))), "-I",
    ]  # fmt: skip


def source_argv(engine: str, src: Path, out_dir: Path, out_name: str) -> list[str]:
    base = [
        "docker", "run", "--rm",
        "-v", f"{src.resolve()}:/src:ro",
        "-v", f"{out_dir.resolve()}:/out",
    ]  # fmt: skip
    out = f"/out/{out_name}"
    if engine == "semgrep":
        return [
            *base, IMAGES["semgrep"], "semgrep", "scan", "--config", "p/default",
            "--json", "--output", out, "--metrics=off", "--quiet", "/src",
        ]  # fmt: skip
    if engine == "osv":
        return [
            *base, IMAGES["osv"], "scan", "source", "--recursive",
            "--format", "json", "--output", out, "/src",
        ]  # fmt: skip
    if engine == "gitleaks":
        return [
            *base, IMAGES["gitleaks"], "dir", "/src",
            "--report-format", "json", "--report-path", out,
            "--redact", "--no-banner", "--exit-code", "0",
        ]  # fmt: skip
    raise ValueError(f"unknown source engine {engine!r}")


# ── parsers ─────────────────────────────────────────────────────────────
def _finding(engine: str, sev: str, msg: str, **kw: str) -> dict:
    return {
        "engine": engine,
        "sev": sev if sev in {"critical", "high", "medium", "low", "info"} else "info",
        "method": kw.get("method", ""),
        "url": kw.get("url", ""),
        "msg": " ".join(str(msg or "").split())[:400],
        "impact": kw.get("impact", ""),
        "fix": " ".join(str(kw.get("fix") or "").split())[:600],
        "references": kw.get("references", ""),
    }


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def parse_nuclei(report: Path) -> list[dict]:
    out: list[dict] = []
    try:
        lines = report.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        info = r.get("info") or {}
        refs = info.get("reference") or []
        cves = ((info.get("classification") or {}).get("cve-id")) or []
        name = info.get("name") or r.get("template-id") or "nuclei finding"
        if r.get("matcher-name"):
            name = f"{name}: {r['matcher-name']}"
        if cves:
            name = f"{name} ({', '.join(cves)})"
        out.append(
            _finding(
                "nuclei",
                str(info.get("severity") or "info").lower(),
                name,
                url=r.get("matched-at") or r.get("host") or "",
                impact=" ".join(str(info.get("description") or "").split())[:300],
                fix=info.get("remediation") or "",
                references=refs[0] if isinstance(refs, list) and refs else "",
            )
        )
    return out


_TLS_SEV = {"critical": "critical", "high": "high", "medium": "medium", "low": "low"}


# testssl lines that restate another line, or belong to another engine.
_TLS_NOISE = (
    "cipher-", "cipher_order", "FS_", "cert_notAfter", "cert_trust", "security_headers",
    "overall_grade", "DNS_", "BEAST_CBC", "engine_problem",
)  # fmt: skip
_TLS_FIX = {
    "TLS1": "ปิด TLS 1.0 ที่เซิร์ฟเวอร์หรือ CDN ให้รับต่ำสุดที่ TLS 1.2",
    "TLS1_1": "ปิด TLS 1.1 ที่เซิร์ฟเวอร์หรือ CDN ให้รับต่ำสุดที่ TLS 1.2",
    "SSLv2": "ปิด SSLv2 ทันที",
    "SSLv3": "ปิด SSLv3 ทันที",
    "HSTS": "เพิ่ม header Strict-Transport-Security: max-age=31536000; includeSubDomains",
    "cert_expirationStatus": "ต่ออายุใบรับรองก่อนหมด และตั้งการต่ออายุอัตโนมัติ",
    "cipherlist_OBSOLETED": "ปิด cipher แบบ CBC รุ่นเก่า เหลือเฉพาะ AEAD (GCM, CHACHA20)",
}


def parse_tls(report: Path) -> list[dict]:
    """One finding per weakness: testssl repeats every line for each address
    of the host, and lists each weak cipher on its own line."""
    data = _read_json(report)
    out: list[dict] = []
    seen: set[str] = set()
    for r in data if isinstance(data, list) else []:
        if not isinstance(r, dict):
            continue
        sev = _TLS_SEV.get(str(r.get("severity") or "").lower())
        ident = str(r.get("id") or "")
        if not sev or ident in seen or ident.startswith(_TLS_NOISE):
            continue  # OK / INFO / WARN lines are not weaknesses
        seen.add(ident)
        cve = str(r.get("cve") or "").strip()
        msg = f"{ident}: {r.get('finding', '')}" + (f" ({cve})" if cve else "")
        host = str(r.get("ip") or "").split("/")[0]
        out.append(
            _finding(
                "tls", sev, msg, url=f"{host}:{r.get('port', '')}", fix=_TLS_FIX.get(ident, "")
            )
        )
    return out


_ZAP_SEV = {"3": "high", "2": "medium", "1": "low", "0": "info"}


def _strip_tags(text: object) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", str(text or "")).split())


def parse_zap(report: Path) -> list[dict]:
    data = _read_json(report)
    out: list[dict] = []
    for site in (data or {}).get("site") or [] if isinstance(data, dict) else []:
        for a in site.get("alerts") or []:
            inst = a.get("instances") or []
            first = inst[0] if inst else {}
            where = str(first.get("uri") or site.get("@name") or "")
            if len(inst) > 1:
                where += f" (+{len(inst) - 1} จุด)"
            cwe = str(a.get("cweid") or "")
            name = str(a.get("name") or a.get("alert") or "ZAP alert")
            if cwe and cwe not in {"-1", "0"}:
                name += f" (CWE-{cwe})"
            ref = _strip_tags(a.get("reference")).split(" ")[0]
            out.append(
                _finding(
                    "zap",
                    _ZAP_SEV.get(str(a.get("riskcode")), "info"),
                    name,
                    method=str(first.get("method") or ""),
                    url=where,
                    impact=_strip_tags(a.get("desc"))[:300],
                    fix=_strip_tags(a.get("solution")),
                    references=ref,
                )
            )
    return out


_SEMGREP_SEV = {
    "critical": "critical", "error": "high", "high": "high",
    "warning": "medium", "medium": "medium", "info": "low", "low": "low",
}  # fmt: skip


def parse_semgrep(report: Path) -> list[dict]:
    data = _read_json(report)
    out: list[dict] = []
    for r in (data or {}).get("results") or [] if isinstance(data, dict) else []:
        extra = r.get("extra") or {}
        meta = extra.get("metadata") or {}
        refs = meta.get("references") or []
        path = str(r.get("path") or "").removeprefix("/src/")
        line = (r.get("start") or {}).get("line", "")
        out.append(
            _finding(
                "semgrep",
                _SEMGREP_SEV.get(str(extra.get("severity") or "").lower(), "low"),
                f"{str(r.get('check_id') or '').rsplit('.', 1)[-1]}: {extra.get('message', '')}",
                url=f"{path}:{line}",
                references=refs[0] if isinstance(refs, list) and refs else "",
            )
        )
    return out


def _cvss_sev(value: object) -> str:
    try:
        score = float(str(value))
    except ValueError:
        return "medium"  # unknown score: do not hide it as a note
    if score >= 9:
        return "critical"
    if score >= 7:
        return "high"
    if score >= 4:
        return "medium"
    return "low"


# a release number, not a commit hash (OSV lists both as "fixed")
# Every part starts with a character the part before it cannot end on, so one
# string matches in only one way (no backtracking blow-up on a long bad value).
_VERSION_RE = re.compile(r"^v?\d+(\.\d+){1,4}(?:[A-Za-z][A-Za-z0-9]*)?([.\-+][A-Za-z0-9]+)*$")
_SEV_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _version_key(version: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", version)[:4])


def parse_osv(report: Path) -> list[dict]:
    """One finding per vulnerable package: its worst severity, every advisory
    id, and the lowest version that clears all of them."""
    data = _read_json(report)
    out: list[dict] = []
    for res in (data or {}).get("results") or [] if isinstance(data, dict) else []:
        src = str((res.get("source") or {}).get("path") or "").removeprefix("/src/")
        for pkg in res.get("packages") or []:
            p = pkg.get("package") or {}
            vulns = {
                v.get("id"): v for v in pkg.get("vulnerabilities") or [] if isinstance(v, dict)
            }
            labels: list[str] = []
            sevs: list[str] = []
            need: list[str] = []  # per advisory: the lowest fixed version above ours
            first_id = ""
            for g in pkg.get("groups") or []:
                ids = [i for i in g.get("ids") or [] if i]
                if not ids:
                    continue
                first_id = first_id or ids[0]
                cves = [i for i in g.get("aliases") or ids if str(i).startswith("CVE-")]
                labels.append(cves[0] if cves else ids[0])
                sevs.append(_cvss_sev(g.get("max_severity")))
                fixed = sorted(
                    {
                        str(ev["fixed"])
                        for i in ids
                        for aff in (vulns.get(i) or {}).get("affected") or []
                        for rng in aff.get("ranges") or []
                        for ev in rng.get("events") or []
                        if ev.get("fixed") and _VERSION_RE.match(str(ev["fixed"]))
                    },
                    key=_version_key,
                )
                if fixed:
                    need.append(fixed[-1])
            if not labels:
                continue
            name, version = p.get("name", ""), p.get("version", "")
            shown = ", ".join(labels[:6]) + (f" และอีก {len(labels) - 6}" if len(labels) > 6 else "")
            target = max(need, key=_version_key) if need else ""
            out.append(
                _finding(
                    "osv",
                    min(sevs, key=_SEV_RANK.__getitem__),
                    f"{name}@{version}: ช่องโหว่ที่ประกาศแล้ว {len(labels)} รายการ ({shown})",
                    url=src,
                    fix=f"อัปเกรด {name} เป็น {target} ขึ้นไป" if target else "",
                    references=f"https://osv.dev/vulnerability/{first_id}",
                )
            )
    return out


def parse_gitleaks(report: Path) -> list[dict]:
    data = _read_json(report)
    out: list[dict] = []
    for r in data if isinstance(data, list) else []:
        if not isinstance(r, dict):
            continue
        path = str(r.get("File") or "").removeprefix("/src/")
        out.append(
            _finding(
                "gitleaks",
                "high",
                f"พบ secret ในซอร์ส: {r.get('Description') or r.get('RuleID') or ''}",
                url=f"{path}:{r.get('StartLine', '')}",
            )
        )
    return out


PARSERS = {
    "nuclei": parse_nuclei,
    "tls": parse_tls,
    "zap": parse_zap,
    "semgrep": parse_semgrep,
    "osv": parse_osv,
    "gitleaks": parse_gitleaks,
}

# Shown when the engine itself gave no remediation text.
DEFAULT_IMPACT = {
    "nuclei": "ตรงกับลายเซ็นช่องโหว่หรือการตั้งค่าผิดที่รู้จัก ผู้โจมตีใช้เครื่องมือเดียวกันหาเจอได้",
    "tls": "การเข้ารหัส HTTPS อ่อนกว่ามาตรฐาน ข้อมูลระหว่างทางอาจถูกดักหรือถอดรหัส",
    "zap": "ZAP พบจุดอ่อนในหน้าที่ไล่ถึง",
    "semgrep": "โค้ดตรงกับรูปแบบที่มักนำไปสู่ช่องโหว่",
    "osv": "dependency นี้มีช่องโหว่ที่ประกาศแล้ว ใครก็ค้นวิธีโจมตีได้",
    "gitleaks": "ใครที่อ่าน repo ได้จะได้ secret นี้ไป และมันอยู่ในประวัติ git แม้ลบไฟล์แล้ว",
}
DEFAULT_FIX = {
    "nuclei": "อัปเดตหรือปิดส่วนที่ตรงกับช่องโหว่นี้ตามเอกสารอ้างอิง แล้วสแกนซ้ำ",
    "tls": "ปิดโปรโตคอล/cipher ที่อ่อน เปิดเฉพาะ TLS 1.2 ขึ้นไป และต่ออายุหรือแก้ใบรับรองตามที่รายงาน",
    "zap": "แก้ตามคำแนะนำของ ZAP ที่จุดที่พบ แล้วสแกนซ้ำ",
    "semgrep": "แก้โค้ดบรรทัดที่ระบุตามคำอธิบายของกฎ แล้วสแกนซ้ำ",
    "osv": "อัปเกรด dependency เป็นเวอร์ชันที่แก้แล้ว แล้ว build และทดสอบใหม่",
    "gitleaks": "ยกเลิกและออก secret ใหม่ทันที ย้ายไปเก็บใน secret store แล้วลบออกจากซอร์ส",
}
