"""Turn raw Nikto findings into a graded HTML report.

Nikto does not rate its own findings, so severity and the fix text come from a
small rule table keyed on the finding message (not the numeric id, which is not
a reliable severity signal). The first matching rule wins; anything unmatched is
reported as ``info`` with a generic note, never silently dropped.

The report is a single self-contained HTML file (no external CSS/JS/fonts), so
it opens the same from the artifacts dir, an email attachment or `takkub
report`. All author-facing text is Thai; the owner is the reader.
"""

from __future__ import annotations

import html
import re
import time
from dataclasses import dataclass

# Severity order, worst first. Weight = points removed from a 100 score for one
# finding of that level; info never moves the score.
SEVERITY_ORDER = ("critical", "high", "medium", "low", "info")
_WEIGHT = {"critical": 40, "high": 20, "medium": 8, "low": 3, "info": 0}
_SEV_TH = {
    "critical": "วิกฤต",
    "high": "สูง",
    "medium": "กลาง",
    "low": "ต่ำ",
    "info": "ข้อสังเกต",
}
_SEV_COLOR = {
    "critical": "#b00020",
    "high": "#d83a00",
    "medium": "#b26a00",
    "low": "#2f6f3e",
    "info": "#4a5568",
}


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    severity: str
    impact: str
    fix: str


def _r(regex: str, severity: str, impact: str, fix: str) -> Rule:
    return Rule(re.compile(regex, re.IGNORECASE), severity, impact, fix)


# Matched top-to-bottom against the finding message. Keep attack confirmations
# (injection/exec/upload) above the softer info-disclosure rules. Each rule
# carries both why it matters (impact) and how to close it (fix).
RULES: tuple[Rule, ...] = (
    _r(
        r"sql inj|sqli",
        "critical",
        "ผู้โจมตีอาจอ่าน/แก้/ลบข้อมูลทั้งฐานข้อมูล หรือข้ามการยืนยันตัวตนได้",
        "ยืนยันด้วยมือว่าพารามิเตอร์ตัวไหน แล้วใช้ query แบบ parameterized/ORM ทุกจุด "
        "ห้ามต่อสตริง SQL เอง และ validate input ฝั่งเซิร์ฟเวอร์",
    ),
    _r(
        r"command exec|os command|remote shell|code exec",
        "critical",
        "ผู้โจมตีสั่งรันคำสั่งบนเซิร์ฟเวอร์ได้ = ยึดเครื่องได้ทั้งเครื่อง",
        "อย่าส่ง input ของผู้ใช้เข้า shell/eval เลิกใช้ `shell=True` ส่ง argv เป็น list "
        "และ allowlist ค่าที่ยอมรับ",
    ),
    _r(
        r"remote file (incl|retriev)|file inclusion|\blfi\b|\brfi\b",
        "critical",
        "ดึงไฟล์ภายในเซิร์ฟเวอร์หรือโหลดโค้ดจากภายนอกมารันได้",
        "ปิดการ include path จาก input ของผู้ใช้ ใช้ allowlist ของไฟล์/หน้า และปิด url wrappers",
    ),
    _r(
        r"default (account|credential|password)|admin.{0,8}(console|login)",
        "high",
        "บัญชี/รหัส default เดาได้ หรือหน้า admin เปิดให้คนนอกเข้าถึง",
        "ลบ/เปลี่ยนบัญชีและรหัส default และกันหน้า admin ไม่ให้เข้าถึงจากภายนอก (IP allowlist / auth)",
    ),
    _r(
        r"directory (index|listing|traversal)|\.\./",
        "high",
        "คนนอกเห็นรายชื่อไฟล์ หรืออ่านไฟล์นอกโฟลเดอร์ที่ควรเข้าถึงได้",
        "ปิด directory listing ที่เว็บเซิร์ฟเวอร์ และ normalize path กัน traversal",
    ),
    _r(
        r"file upload|unrestricted upload",
        "high",
        "อัปโหลดไฟล์อันตราย (เช่น webshell) แล้วสั่งรันบนเซิร์ฟเวอร์ได้",
        "จำกัดชนิด/ขนาดไฟล์ เก็บนอก web root ตั้งชื่อใหม่ ไม่ให้ไฟล์อัปโหลดถูกรันเป็นสคริปต์",
    ),
    _r(
        r"\bxss\b|cross.?site script|script inject",
        "high",
        "ฝังสคริปต์ขโมย session/ข้อมูลของผู้ใช้คนอื่นที่เปิดหน้านั้นได้",
        "escape output ตาม context ตั้ง Content-Security-Policy และกรอง HTML ที่ผู้ใช้ส่ง",
    ),
    _r(
        r"strict-transport-security",
        "medium",
        "ไม่มี HSTS ผู้ใช้อาจถูกดักลดการเชื่อมต่อลงเป็น HTTP แล้วถูกดักข้อมูล",
        "เพิ่ม header `Strict-Transport-Security: max-age=31536000; includeSubDomains` "
        "(ตั้งที่แอปหรือที่ Cloudflare) เพื่อบังคับ HTTPS",
    ),
    _r(
        r"content-security-policy",
        "medium",
        "ไม่มี CSP ทำให้ XSS/injection ที่หลุดเข้ามาทำงานได้เต็มที่ ไม่มีชั้นกันสุดท้าย",
        "ตั้ง `Content-Security-Policy` ที่จำกัด default-src/script-src ให้แคบที่สุด "
        "ช่วยกัน XSS และ data injection ชั้นสำคัญ",
    ),
    _r(
        r"outdated|appears to be",
        "medium",
        "ซอฟต์แวร์เก่ามักมีช่องโหว่ที่เปิดเผยแล้ว ผู้โจมตีใช้ exploit สำเร็จรูปได้",
        "อัปเดตซอฟต์แวร์เซิร์ฟเวอร์/เฟรมเวิร์กให้อยู่ในรุ่นที่ยัง support และตามแพตช์ (กฎเหล็กข้อ 1)",
    ),
    _r(
        r"(x-powered-by|server).{0,30}(header|banner)|retrieved .*header|server leaks",
        "low",
        "บอกชนิด/เวอร์ชันซอฟต์แวร์ ช่วยให้ผู้โจมตีเล็งช่องโหว่ได้ตรงขึ้น",
        "ปิดการโชว์เวอร์ชัน: Next.js ตั้ง `poweredByHeader: false` และซ่อน/แก้ header `Server` ที่ edge",
    ),
    _r(
        r"suggested security header missing|x-content-type-options|x-frame-options|referrer-policy|permissions-policy",
        "low",
        "ขาดการป้องกันพื้นฐานฝั่ง browser (เช่น clickjacking, MIME sniffing, รั่ว referrer)",
        "เพิ่ม header ที่ขาด (เช่น `X-Content-Type-Options: nosniff`, `Referrer-Policy`, "
        "`Permissions-Policy`) ตั้งรวมที่เดียวทั้งไซต์",
    ),
    _r(
        r"\bcookie\b",
        "low",
        "cookie ที่ไม่ได้ตั้ง flag อาจถูกขโมยผ่าน JS หรือส่งผ่าน HTTP",
        "ตั้ง cookie ให้มี `Secure`, `HttpOnly` และ `SameSite` ตามการใช้งาน",
    ),
    _r(
        r"wildcard certificate",
        "low",
        "key ใบเดียวครอบทุก subdomain ถ้า key หลุดกระทบทุก subdomain พร้อมกัน",
        "ใบ wildcard ใช้ได้แต่ key ใบเดียวครอบทุก subdomain เก็บ private key ให้ดีและจำกัดการเข้าถึง",
    ),
    _r(
        r"cloudflare|alt-svc|http/3|quic|uncommon header|cgi dir",
        "info",
        "เป็นข้อมูลเชิงสังเกต ไม่ใช่ช่องโหว่โดยตรง",
        "เป็นข้อสังเกตจากขอบ CDN/โปรโตคอล ไม่ใช่ช่องโหว่โดยตรง รับรู้ไว้ประกอบการตรวจเชิงลึก",
    ),
)

_FALLBACK_IMPACT = "Nikto รายงานไว้แต่ไม่เข้ากฎที่รู้จัก ต้องประเมินความเสี่ยงด้วยมือ"
_FALLBACK_FIX = "ยืนยันด้วยมือว่าเป็นช่องโหว่จริงหรือไม่ แล้วแก้ที่ต้นเหตุตามประเภทที่พบ"


def classify(finding: dict) -> tuple[str, str, str]:
    """Return (severity, impact_th, fix_th) for one finding. Nikto findings are
    matched against RULES; every other engine states its own severity."""
    engine = str(finding.get("engine") or "nikto")
    if engine != "nikto":
        from . import webscan_engines as eng

        sev = finding.get("sev") if finding.get("sev") in SEVERITY_ORDER else "info"
        impact = finding.get("impact") or eng.DEFAULT_IMPACT.get(engine, _FALLBACK_IMPACT)
        fix = finding.get("fix") or eng.DEFAULT_FIX.get(engine, _FALLBACK_FIX)
        return sev, impact, fix
    msg = str(finding.get("msg") or "")
    for rule in RULES:
        if rule.pattern.search(msg):
            return rule.severity, rule.impact, rule.fix
    return "info", _FALLBACK_IMPACT, _FALLBACK_FIX


def counts(findings: list[dict]) -> dict[str, int]:
    out = dict.fromkeys(SEVERITY_ORDER, 0)
    for f in findings:
        out[classify(f)[0]] += 1
    return out


# Many small findings must not bury the score: a site missing ten optional
# headers is not as bad as one with a single SQL injection.
_PENALTY_CAP = {"low": 15, "medium": 40}


def score_and_grade(findings: list[dict]) -> tuple[int, str]:
    """0-100 score and an A-F grade. A clean scan is 100/A; `info`-only stays
    100 because those are observations, not weaknesses. Low and medium
    findings stop costing points at a cap; high and critical never do."""
    by_sev = counts(findings)
    penalty = sum(min(_WEIGHT[sev] * n, _PENALTY_CAP.get(sev, 10**6)) for sev, n in by_sev.items())
    score = max(0, 100 - penalty)
    grade = (
        "A"
        if score >= 90
        else "B"
        if score >= 80
        else "C"
        if score >= 70
        else "D"
        if score >= 60
        else "F"
    )
    return score, grade


def _esc(value: object) -> str:
    return html.escape(str(value or ""))


def engine_label(finding: dict) -> str:
    from . import webscan_engines as eng

    return eng.ENGINE_LABEL.get(str(finding.get("engine") or "nikto"), "Nikto")


def fix_prompt(targets: list[str], findings: list[dict]) -> str:
    """Plain text to paste to a developer or an AI agent: every finding that
    needs a change, worst first, with where it is and how to close it."""
    rows = []
    for f in findings:
        sev, impact, fix = classify(f)
        if sev != "info":
            rows.append((SEVERITY_ORDER.index(sev), sev, f, impact, fix))
    rows.sort(key=lambda r: r[0])
    head = "แก้ช่องโหว่จากผลสแกนความปลอดภัยของ " + ", ".join(targets)
    if not rows:
        return head + "\n\nไม่พบรายการที่ต้องแก้จากการสแกนรอบนี้ (มีแต่ข้อสังเกต)\n"
    lines = [
        head,
        "",
        f"มี {len(rows)} รายการ เรียงจากร้ายแรงที่สุด แก้ทีละข้อที่ต้นเหตุ ห้ามปิดอาการด้วยการซ่อนข้อความ error",
        "",
    ]
    for i, (_, sev, f, impact, fix) in enumerate(rows, 1):
        where = f"{f.get('method', '')} {f.get('url', '')}".strip()
        lines.append(f"{i}. [{_SEV_TH[sev]}] {f.get('msg', '')}")
        lines.append(f"   พบที่: {where or '-'} (ตรวจโดย {engine_label(f)})")
        lines.append(f"   ความเสี่ยง: {impact}")
        lines.append(f"   วิธีแก้: {fix}")
        if f.get("references"):
            lines.append(f"   อ้างอิง: {f['references']}")
        lines.append("")
    lines += [
        "เมื่อแก้ครบ:",
        "- ยืนยันแต่ละข้อกับระบบจริงว่าปิดแล้ว ข้อไหนเป็น false positive ให้บอกพร้อมหลักฐาน",
        "- สแกนซ้ำด้วย takkub webscan ด้วยค่าเดิม แล้วรายงานคะแนนก่อนและหลัง",
        "- ห้ามแก้บน production ตรงๆ ให้แก้ที่ UAT ทดสอบ แล้วค่อยขึ้นระบบจริง",
        "",
    ]
    return "\n".join(lines)


def summarize(findings: list[dict], coverage: list[dict] | None = None) -> dict:
    """A JSON-friendly result for the cockpit UI: score, grade, per-severity
    counts and each finding with its severity label, risk and fix."""
    score, grade = score_and_grade(findings)
    rows = []
    for f in findings:
        sev, impact, fix = classify(f)
        rows.append(
            {
                "sev": sev,
                "sevTh": _SEV_TH[sev],
                "color": _SEV_COLOR[sev],
                "engine": engine_label(f),
                "where": f"{f.get('method', '')} {f.get('url', '')}".strip(),
                "msg": str(f.get("msg") or ""),
                "impact": impact,
                "fix": fix,
            }
        )
    rows.sort(key=lambda r: SEVERITY_ORDER.index(r["sev"]))
    by_sev = counts(findings)
    return {
        "score": score,
        "grade": grade,
        "counts": [
            {"sev": s, "sevTh": _SEV_TH[s], "color": _SEV_COLOR[s], "n": by_sev[s]}
            for s in SEVERITY_ORDER
            if by_sev[s]
        ],
        "items": rows,
        "coverage": [
            {k: c.get(k) for k in ("label", "target", "status", "note", "count", "seconds")}
            for c in coverage or []
        ],
    }


def build_html(
    *,
    target: str,
    profile: str,
    findings: list[dict],
    cut_short: bool = False,
    not_covered: str = "",
    scanned_at: str | None = None,
    coverage: list[dict] | None = None,
    fix_text: str = "",
) -> str:
    """A self-contained HTML report. `findings` is the raw Nikto list, or the
    merged list of every engine (each carrying its own `engine` and `sev`)."""
    scanned_at = scanned_at or time.strftime("%Y-%m-%d %H:%M:%S")
    score, grade = score_and_grade(findings)
    by_sev = counts(findings)
    cf = any("cloudflare" in str(f.get("msg", "")).lower() for f in findings)

    rows: list[tuple[str, dict, str, str]] = []
    for f in findings:
        sev, impact, fix = classify(f)
        rows.append((sev, f, impact, fix))
    rows.sort(key=lambda r: SEVERITY_ORDER.index(r[0]))

    chips = "".join(
        f'<span class="chip" style="background:{_SEV_COLOR[s]}">{_SEV_TH[s]} {by_sev[s]}</span>'
        for s in SEVERITY_ORDER
        if by_sev[s]
    )

    body_rows = "".join(
        f"""<tr>
      <td><span class="sev" style="background:{_SEV_COLOR[sev]}">{_SEV_TH[sev]}</span></td>
      <td class="where">{_esc(f.get("method"))} {_esc(f.get("url"))}
        <div class="eng">{_esc(engine_label(f))}</div></td>
      <td>{_esc(f.get("msg"))}
        <div class="impact">⚠ เสี่ยง: {_esc(impact)}</div>{
            f'<div class="ref">อ้างอิง: <a href="{_esc(f.get("references"))}" rel="noreferrer noopener">{_esc(f.get("references"))}</a></div>'
            if f.get("references")
            else ""
        }</td>
      <td class="fix">{_esc(fix)}</td>
    </tr>"""
        for sev, f, impact, fix in rows
    )
    if not rows:
        body_rows = '<tr><td colspan="4" class="empty">ไม่พบรายการจากการสแกนรอบนี้</td></tr>'

    status_th = {"ok": "สำเร็จ", "partial": "ไม่ครบ", "failed": "ล้มเหลว", "skipped": "ข้าม"}
    status_color = {
        "ok": "#2f6f3e",
        "partial": "#b26a00",
        "failed": "#b00020",
        "skipped": "#4a5568",
    }
    cov_rows = "".join(
        f"""<tr><td><b>{_esc(c.get("label"))}</b><div class="eng">{_esc(c.get("scope"))}</div></td>
      <td class="where">{_esc(c.get("target"))}</td>
      <td><span class="sev" style="background:{status_color.get(c.get("status"), "#4a5568")}">{
            status_th.get(c.get("status"), "-")
        }</span></td>
      <td>{_esc(c.get("count"))}</td><td>{_esc(c.get("note"))}</td></tr>"""
        for c in coverage or []
    )
    cov_html = (
        f"""<div class="box"><h2>เครื่องมือที่รันและสิ่งที่แต่ละตัวตรวจ</h2>
    <table><thead><tr><th>เครื่องมือ</th><th>เป้าหมาย</th><th>ผล</th><th>รายการ</th><th>หมายเหตุ</th></tr></thead>
    <tbody>{cov_rows}</tbody></table></div>"""
        if coverage
        else ""
    )
    fix_html = (
        f"""<div class="box"><h2>สิ่งที่ต้องแก้ (คัดลอกไปสั่งงานทีมหรือ AI ได้เลย)</h2>
    <button type="button" class="copy" onclick="copyFix(this)">คัดลอกทั้งหมด</button>
    <textarea id="fix" readonly>{_esc(fix_text)}</textarea></div>
<script>
function copyFix(b) {{
  var t = document.getElementById('fix'); t.select();
  var done = function () {{ b.textContent = 'คัดลอกแล้ว'; setTimeout(function () {{ b.textContent = 'คัดลอกทั้งหมด'; }}, 1600); }};
  if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t.value).then(done, function () {{ document.execCommand('copy'); done(); }});
  else {{ document.execCommand('copy'); done(); }}
}}
</script>"""
        if fix_text
        else ""
    )
    engines_used = (
        " + ".join(dict.fromkeys(str(c.get("label")) for c in coverage)) if coverage else "Nikto"
    )

    grade_color = "#2f6f3e" if grade in ("A", "B") else "#b26a00" if grade == "C" else "#b00020"
    notes = []
    if cut_short:
        notes.append("⚠️ มีเครื่องมือที่หยุดก่อนจบ (ครบเวลา หรือเป้าหมายตอบไม่ทัน) ผลอาจยังไม่ครบ")
    if cf:
        notes.append(
            "ℹ️ เป้าหมายอยู่หลัง Cloudflare — การสแกนจากภายนอกชนขอบ CDN ไม่ใช่เซิร์ฟเวอร์ตรงๆ "
            "และบาง test ถูก CDN กรอง ผลจึงไม่ครอบคลุมโค้ดหลังบ้าน"
        )
    note_html = (
        "".join(f"<li>{_esc(n)}</li>" for n in notes)
        if notes
        else "<li>ไม่มีข้อจำกัดพิเศษเพิ่มเติมจากการรันครั้งนี้</li>"
    )

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>รายงานสแกนเว็บ · {_esc(target)}</title>
<style>
  :root {{ color-scheme: light dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; font-family:-apple-system,"Segoe UI",system-ui,"Noto Sans Thai",sans-serif;
         background:#f4f5f7; color:#1a202c; line-height:1.55; }}
  .wrap {{ max-width:960px; margin:0 auto; padding:24px 20px 56px; }}
  header {{ background:#1e293b; color:#fff; border-radius:14px; padding:24px;
            display:flex; gap:20px; align-items:center; flex-wrap:wrap; }}
  header h1 {{ font-size:18px; margin:0 0 4px; word-break:break-all; }}
  header .meta {{ font-size:13px; opacity:.8; }}
  .grade {{ margin-left:auto; text-align:center; min-width:120px; }}
  .grade .g {{ font-size:52px; font-weight:800; line-height:1; color:{grade_color};
               background:#fff; border-radius:12px; padding:8px 0; }}
  .grade .s {{ font-size:13px; opacity:.85; margin-top:6px; }}
  .chips {{ margin:18px 0 8px; display:flex; gap:8px; flex-wrap:wrap; }}
  .chip {{ color:#fff; border-radius:999px; padding:4px 12px; font-size:13px; font-weight:600; }}
  table {{ width:100%; border-collapse:collapse; background:#fff; border-radius:12px;
           overflow:hidden; box-shadow:0 1px 3px rgba(0,0,0,.08); margin-top:10px; }}
  th,td {{ text-align:left; padding:11px 13px; font-size:14px; vertical-align:top;
           border-bottom:1px solid #edf0f3; }}
  th {{ background:#f0f2f5; font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
  .sev {{ color:#fff; border-radius:6px; padding:2px 9px; font-size:12px; font-weight:600;
          white-space:nowrap; }}
  .where {{ font-family:ui-monospace,"Cascadia Code",Consolas,monospace; font-size:12.5px;
            color:#334155; word-break:break-all; }}
  .fix {{ color:#1f3a2a; }}
  .impact {{ margin-top:5px; font-size:12.5px; color:#8a3a00; }}
  .ref a {{ font-size:12px; word-break:break-all; }}
  table.main {{ table-layout:fixed; margin-top:18px; }}
  table.main th:nth-child(1) {{ width:92px; }} table.main th:nth-child(2) {{ width:24%; }}
  table.main th:nth-child(4) {{ width:28%; }}
  .box table {{ box-shadow:none; }}
  .eng {{ font-family:inherit; font-size:11.5px; color:#64748b; margin-top:3px; }}
  textarea#fix {{ width:100%; height:260px; margin-top:10px; padding:10px; border-radius:8px;
                  border:1px solid #d5dae1; font:12.5px/1.5 ui-monospace,Consolas,monospace;
                  background:#f8fafc; color:#1a202c; resize:vertical; }}
  .copy {{ background:#1e293b; color:#fff; border:0; border-radius:8px; padding:7px 14px;
           font-size:13px; cursor:pointer; }}
  .empty {{ text-align:center; color:#4a5568; padding:22px; }}
  .box {{ background:#fff; border-radius:12px; padding:16px 18px; margin-top:18px;
          box-shadow:0 1px 3px rgba(0,0,0,.08); }}
  .box h2 {{ font-size:14px; margin:0 0 8px; }}
  .box ul {{ margin:0; padding-left:20px; font-size:13.5px; color:#334155; }}
  footer {{ margin-top:22px; font-size:12px; color:#64748b; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>{_esc(target)}</h1>
      <div class="meta">{_esc(engines_used)} · โหมด {_esc(profile)} · {_esc(scanned_at)}</div>
    </div>
    <div class="grade">
      <div class="g">{grade}</div>
      <div class="s">คะแนน {score}/100</div>
    </div>
  </header>

  <div class="chips">{chips or '<span class="chip" style="background:#2f6f3e">ไม่พบรายการ</span>'}</div>

  {cov_html}
  {fix_html}

  <table class="main">
    <thead><tr><th>ระดับ</th><th>จุดที่พบ</th><th>สิ่งที่เจอ</th><th>วิธีแก้ / ปิดช่องโหว่</th></tr></thead>
    <tbody>{body_rows}</tbody>
  </table>

  <div class="box">
    <h2>ขอบเขตและข้อจำกัดของการสแกนนี้</h2>
    <ul>{note_html}<li>{_esc(not_covered)}</li></ul>
  </div>

  <footer>
    คะแนน = 100 ลบตามน้ำหนักของแต่ละรายการ (วิกฤต 40 · สูง 20 · กลาง 8 · ต่ำ 3 · ข้อสังเกต 0)
    โดยระดับกลางหักรวมไม่เกิน 40 และระดับต่ำไม่เกิน 15
    · เกรด A≥90 B≥80 C≥70 D≥60 ไม่ถึง = F · รายงานนี้เป็นจุดตั้งต้น ไม่ใช่ใบรับรองความปลอดภัย
  </footer>
</div>
</body>
</html>
"""
