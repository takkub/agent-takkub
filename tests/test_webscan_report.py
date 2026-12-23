"""Severity classification, scoring/grade and the HTML report builder."""

from __future__ import annotations

import pytest

from agent_takkub import webscan_report as wr


def _f(msg: str, **kw) -> dict:
    return {"id": "x", "method": "GET", "url": "/", "msg": msg, **kw}


@pytest.mark.parametrize(
    "msg,severity",
    [
        ("SQL injection found in id param", "critical"),
        ("OS Command execution possible", "critical"),
        ("Default account 'admin' works", "high"),
        ("Possible XSS in search field", "high"),
        ("Directory indexing enabled", "high"),
        ("Suggested security header missing: strict-transport-security.", "medium"),
        ("Suggested security header missing: content-security-policy.", "medium"),
        ("Server appears to be outdated", "medium"),
        ("Retrieved x-powered-by header: Next.js", "low"),
        ("Suggested security header missing: referrer-policy.", "low"),
        ("Server is using a wildcard certificate: *.example.com", "low"),
        ("Cloudflare detected via cf-ray header", "info"),
        ("totally unrecognised message", "info"),
    ],
)
def test_classification(msg, severity):
    sev, impact, fix = wr.classify(_f(msg))
    assert sev == severity
    assert impact and fix  # every finding carries risk + fix text


def test_clean_scan_is_A_100():
    assert wr.score_and_grade([]) == (100, "A")


def test_info_only_findings_do_not_lower_score():
    findings = [_f("Cloudflare detected"), _f("alt-svc header found")]
    assert wr.score_and_grade(findings) == (100, "A")


def test_score_drops_with_severity():
    s_low, g_low = wr.score_and_grade([_f("Suggested security header missing: referrer-policy.")])
    s_crit, _ = wr.score_and_grade([_f("SQL injection found")])
    assert s_low == 97 and g_low == "A"
    assert s_crit == 60  # one critical = -40

    # A real-world mix (the live sabuytube safe scan shape) lands below A.
    mixed = [
        _f("Suggested security header missing: strict-transport-security."),
        _f("Suggested security header missing: content-security-policy."),
        _f("Suggested security header missing: referrer-policy."),
        _f("Suggested security header missing: permissions-policy."),
        _f("Suggested security header missing: x-content-type-options."),
        _f("Retrieved x-powered-by header: Next.js"),
    ]
    score, grade = wr.score_and_grade(mixed)
    assert score < 90 and grade in ("B", "C")


def test_counts_cover_every_severity_bucket():
    c = wr.counts([_f("SQL injection"), _f("Cloudflare detected")])
    assert c["critical"] == 1 and c["info"] == 1 and c["high"] == 0


def test_html_is_self_contained_and_shows_findings():
    findings = [
        _f("SQL injection found", references="https://example.com/sqli"),
        _f("Suggested security header missing: content-security-policy."),
    ]
    html = wr.build_html(target="https://app.example.com/", profile="safe", findings=findings)
    assert html.lstrip().startswith("<!DOCTYPE html>")
    assert "http://" not in html.split("<body", 1)[0]  # no external CSS/JS/font in head
    assert "วิกฤต" in html and "กลาง" in html  # severity labels rendered
    assert "SQL injection found" in html and "เสี่ยง" in html and "วิธีแก้" in html
    assert "https://example.com/sqli" in html  # reference linked


def test_html_escapes_finding_text():
    html = wr.build_html(
        target="https://app.example.com/",
        profile="safe",
        findings=[_f("<script>alert(1)</script>")],
    )
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_html_notes_cloudflare_and_cutoff():
    html = wr.build_html(
        target="https://app.example.com/",
        profile="safe",
        findings=[_f("Cloudflare detected via cf-ray header")],
        cut_short=True,
    )
    assert "Cloudflare" in html and "ผลอาจยังไม่ครบ" in html
