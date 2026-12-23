"""`takkub webscan` deep scan: the extra engines' docker argv, their parsers,
the run plan and its guards, and the fix list. No Docker and no network here;
the engines themselves were exercised live against a local test server."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_takkub import webscan
from agent_takkub import webscan_engines as eng
from agent_takkub import webscan_report as wr

SECRET = "s3cret-token-value"


def test_every_image_is_pinned_by_digest():
    for name, image in eng.IMAGES.items():
        tag, _, digest = image.partition("@sha256:")
        assert len(digest) == 64, name
        assert ":" in tag and not tag.endswith(":latest"), name


def test_login_secret_never_reaches_an_argv(tmp_path):
    nuclei = eng.nuclei_argv(
        "https://a.example/", tmp_path, "n.jsonl", profile="safe", auth_header="Cookie"
    )
    zap = eng.zap_argv(
        "https://a.example/",
        "a.example",
        tmp_path,
        "z.json",
        profile="safe",
        minutes=2,
        auth_header="Cookie",
    )
    for argv in (nuclei, zap):
        assert SECRET not in " ".join(argv)
    # the value travels by env name only
    assert nuclei[nuclei.index("-e") + 1] == eng.AUTH_ENV_VALUE
    assert eng.ZAP_AUTH_ENV_VALUE in zap and "ZAP_AUTH_HEADER=Cookie" in zap
    assert "ZAP_AUTH_HEADER_SITE=a.example" in zap


def test_safe_profile_sends_no_attack_requests(tmp_path):
    nuclei = eng.nuclei_argv("https://a.example/", tmp_path, "n.jsonl", profile="safe")
    skipped = nuclei[nuclei.index("-exclude-tags") + 1].split(",")
    assert {"dos", "fuzz", "intrusive", "bruteforce"} <= set(skipped)
    zap = eng.zap_argv(
        "https://a.example/", "a.example", tmp_path, "z.json", profile="safe", minutes=1
    )
    assert "zap-baseline.py" in zap and "zap-full-scan.py" not in zap
    full = eng.zap_argv(
        "https://a.example/", "a.example", tmp_path, "z.json", profile="full", minutes=1
    )
    assert "zap-full-scan.py" in full
    # even the full profile never floods the target
    full_nuclei = eng.nuclei_argv("https://a.example/", tmp_path, "n.jsonl", profile="full")
    assert "dos" in full_nuclei[full_nuclei.index("-exclude-tags") + 1]


def test_source_tree_is_mounted_read_only(tmp_path):
    for engine in eng.SOURCE_ENGINES:
        argv = eng.source_argv(engine, tmp_path, tmp_path, "o.json")
        mount = argv[argv.index("-v") + 1]
        assert mount.endswith(":/src:ro"), engine
    # gitleaks must not print the secrets it finds into our report
    assert "--redact" in eng.source_argv("gitleaks", tmp_path, tmp_path, "o.json")


def test_full_profile_refused_on_a_public_host():
    with pytest.raises(webscan.WebscanError, match="allow-remote-full"):
        webscan.run_deep(["https://app.example.com/"], profile="full")


def test_bad_inputs_are_refused_before_docker_runs(tmp_path):
    with pytest.raises(webscan.WebscanError, match="ไม่รู้จัก engine"):
        webscan.run_deep(["https://app.example.com/"], engines=["nikto", "sqlmap"])
    with pytest.raises(webscan.WebscanError, match="--source"):
        webscan.run_deep([], source=tmp_path / "missing")
    with pytest.raises(webscan.WebscanError, match="ไม่มี engine"):
        webscan.run_deep([])
    with pytest.raises(webscan.WebscanError, match="header"):
        webscan.run_deep(["https://app.example.com/"], auth_header="Bad Name", auth_value="x")
    with pytest.raises(webscan.WebscanError, match="header"):
        webscan.run_deep(["https://app.example.com/"], auth_header="Cookie", auth_value="a\nb")


def test_engine_plan_follows_what_was_given(tmp_path):
    assert webscan.resolve_engines(None, has_targets=True, source=None) == list(eng.URL_ENGINES)
    assert webscan.resolve_engines(None, has_targets=False, source=tmp_path) == list(
        eng.SOURCE_ENGINES
    )
    assert webscan.resolve_engines(["zap", "osv"], has_targets=True, source=tmp_path) == [
        "zap",
        "osv",
    ]


def test_loopback_url_is_rewritten_for_the_container():
    assert webscan.container_url("http://127.0.0.1:8080/app?x=1") == (
        "http://host.docker.internal:8080/app?x=1"
    )
    assert webscan.container_url("https://app.example.com") == "https://app.example.com/"


def _write(path: Path, data) -> Path:
    text = data if isinstance(data, str) else json.dumps(data)
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_nuclei(tmp_path):
    line = {
        "template-id": "CVE-2021-1234",
        "matched-at": "https://a.example/x",
        "matcher-name": "v1",
        "info": {
            "name": "Demo RCE",
            "severity": "critical",
            "remediation": "Upgrade to 2.0",
            "reference": ["https://ref.example/a"],
            "classification": {"cve-id": ["CVE-2021-1234"]},
        },
    }
    rows = eng.parse_nuclei(_write(tmp_path / "n.jsonl", json.dumps(line) + "\nnot json\n"))
    assert len(rows) == 1
    r = rows[0]
    assert (r["engine"], r["sev"], r["url"]) == ("nuclei", "critical", "https://a.example/x")
    assert "CVE-2021-1234" in r["msg"] and "v1" in r["msg"]
    assert r["fix"] == "Upgrade to 2.0" and r["references"] == "https://ref.example/a"


def test_parse_tls_keeps_weaknesses_only(tmp_path):
    rows = eng.parse_tls(
        _write(
            tmp_path / "t.json",
            [
                {
                    "id": "TLS1",
                    "severity": "LOW",
                    "finding": "offered",
                    "ip": "a/1.2.3.4",
                    "port": "443",
                },
                {"id": "TLS1_3", "severity": "OK", "finding": "offered", "ip": "a", "port": "443"},
                {
                    "id": "BEAST",
                    "severity": "MEDIUM",
                    "finding": "vulnerable",
                    "cve": "CVE-2011-3389",
                },
                {"id": "banner", "severity": "INFO", "finding": "x"},
            ],
        )
    )
    assert [(r["sev"], r["msg"].split(":")[0]) for r in rows] == [
        ("low", "TLS1"),
        ("medium", "BEAST"),
    ]
    assert "CVE-2011-3389" in rows[1]["msg"]


def test_parse_zap(tmp_path):
    report = {
        "site": [
            {
                "@name": "https://a.example",
                "alerts": [
                    {
                        "name": "SQL Injection",
                        "riskcode": "3",
                        "cweid": "89",
                        "desc": "<p>Injection may be possible.</p>",
                        "solution": "<p>Use prepared statements.</p>",
                        "reference": "<p>https://owasp.org/sqli</p>",
                        "instances": [
                            {"uri": "https://a.example/u?id=1", "method": "GET"},
                            {"uri": "https://a.example/v?id=1", "method": "GET"},
                        ],
                    }
                ],
            }
        ]
    }
    (r,) = eng.parse_zap(_write(tmp_path / "z.json", report))
    assert r["sev"] == "high" and r["method"] == "GET"
    assert r["msg"] == "SQL Injection (CWE-89)"
    assert r["url"] == "https://a.example/u?id=1 (+1 จุด)"
    assert r["fix"] == "Use prepared statements." and r["references"] == "https://owasp.org/sqli"


def test_parse_osv_groups_per_package_and_ignores_commit_hashes(tmp_path):
    report = {
        "results": [
            {
                "source": {"path": "/src/requirements.txt"},
                "packages": [
                    {
                        "package": {"name": "flask", "version": "0.12.0"},
                        "vulnerabilities": [
                            {
                                "id": "GHSA-1",
                                "affected": [
                                    {
                                        "ranges": [
                                            {
                                                "events": [
                                                    {"fixed": "0.12.3"},
                                                    {
                                                        "fixed": "70f906c51ce49c485f1d355703e9cc3386b1cc2b"
                                                    },
                                                ]
                                            }
                                        ]
                                    }
                                ],
                            },
                            {
                                "id": "GHSA-2",
                                "affected": [{"ranges": [{"events": [{"fixed": "2.2.5"}]}]}],
                            },
                        ],
                        "groups": [
                            {"ids": ["GHSA-1"], "aliases": ["CVE-2018-1"], "max_severity": "7.5"},
                            {"ids": ["GHSA-2"], "aliases": ["CVE-2023-2"], "max_severity": "9.8"},
                        ],
                    }
                ],
            }
        ]
    }
    (r,) = eng.parse_osv(_write(tmp_path / "o.json", report))
    assert r["sev"] == "critical" and r["url"] == "requirements.txt"
    assert "CVE-2018-1" in r["msg"] and "CVE-2023-2" in r["msg"] and "2 รายการ" in r["msg"]
    assert r["fix"] == "อัปเกรด flask เป็น 2.2.5 ขึ้นไป"


def test_parse_semgrep_and_gitleaks(tmp_path):
    semgrep = {
        "results": [
            {
                "check_id": "python.lang.security.audit.subprocess-shell-true",
                "path": "/src/app.py",
                "start": {"line": 7},
                "extra": {"severity": "ERROR", "message": "shell=True is dangerous", "fix": "x"},
            }
        ]
    }
    (s,) = eng.parse_semgrep(_write(tmp_path / "s.json", semgrep))
    assert (s["sev"], s["url"]) == ("high", "app.py:7") and s["msg"].startswith(
        "subprocess-shell-true"
    )
    leaks = [
        {"Description": "AWS key", "File": "/src/config.env", "StartLine": 2, "Secret": "REDACTED"}
    ]
    (g,) = eng.parse_gitleaks(_write(tmp_path / "g.json", leaks))
    assert (g["sev"], g["url"]) == ("high", "config.env:2")


def test_missing_or_broken_reports_give_no_findings(tmp_path):
    bad = _write(tmp_path / "bad.json", "{not json")
    for parser in eng.PARSERS.values():
        assert parser(tmp_path / "missing.json") == []
        assert parser(bad) == []


def test_engine_findings_are_scored_by_their_own_severity():
    f = {"engine": "zap", "sev": "high", "msg": "SQL Injection", "fix": "", "impact": ""}
    sev, impact, fix = wr.classify(f)
    assert sev == "high" and impact == eng.DEFAULT_IMPACT["zap"] and fix == eng.DEFAULT_FIX["zap"]
    assert wr.score_and_grade([f])[0] == 80
    assert wr.engine_label(f) == "OWASP ZAP" and wr.engine_label({"msg": "x"}) == "Nikto"


def test_fix_prompt_lists_what_to_change_worst_first():
    findings = [
        {
            "engine": "zap",
            "sev": "low",
            "msg": "Cookie No HttpOnly Flag",
            "url": "/",
            "fix": "Set HttpOnly",
        },
        {
            "engine": "osv",
            "sev": "critical",
            "msg": "flask@0.12.0: 2 รายการ",
            "url": "requirements.txt",
        },
        {"engine": "nuclei", "sev": "info", "msg": "Tech detect", "url": "/"},
    ]
    text = wr.fix_prompt(["https://a.example/"], findings)
    assert text.index("flask@0.12.0") < text.index("Cookie No HttpOnly Flag")
    assert "Tech detect" not in text  # observations are not work items
    assert "1. [วิกฤต]" in text and "วิธีแก้: Set HttpOnly" in text and "สแกนซ้ำ" in text
    assert "ไม่พบรายการที่ต้องแก้" in wr.fix_prompt(["x"], [findings[2]])


def test_report_shows_coverage_and_a_copyable_fix_list():
    coverage = [
        {"label": "OWASP ZAP", "scope": "crawl", "target": "https://a.example/", "status": "failed",
         "note": "ไม่มีไฟล์ผลลัพธ์", "count": 0},
    ]  # fmt: skip
    html = wr.build_html(
        target="https://a.example/",
        profile="safe",
        findings=[{"engine": "zap", "sev": "high", "msg": "<script>x</script>", "url": "/"}],
        coverage=coverage,
        fix_text="1. แก้ <b>นี่</b>",
    )
    assert "ล้มเหลว" in html and "ไม่มีไฟล์ผลลัพธ์" in html  # a failed engine is never hidden
    assert "คัดลอกทั้งหมด" in html and "1. แก้ &lt;b&gt;นี่&lt;/b&gt;" in html
    assert "<script>x</script>" not in html
    summary = wr.summarize([], coverage)
    assert summary["coverage"][0]["status"] == "failed"


def test_parser_accepts_many_urls_and_source():
    from agent_takkub.cli import build_parser

    args = build_parser().parse_args(
        [
            "webscan",
            "https://a.example",
            "https://b.example",
            "--source",
            "src",
            "--auth-header",
            "Cookie",
        ]
    )
    assert args.urls == ["https://a.example", "https://b.example"]
    assert (args.source, args.auth_header, args.profile) == ("src", "Cookie", "safe")
    assert not hasattr(args, "auth_value")  # the secret is never a flag


def test_version_pattern_stays_fast_on_a_long_bad_value():
    """Code-scanning alert 70: the old pattern took exponential time on a long
    run of digits followed by a character it rejects."""
    import time

    for good in ("1.2.3", "v1.2", "1.2.3rc1", "1.2.3-beta.1", "1.2.3+build5", "1.2.3.4.5.6"):
        assert eng._VERSION_RE.match(good), good
    for bad in ("1", "abc", "a1b2c3d4e5f6a7b8", "1.2.3-", "1.2..3", "1.2.3_4"):
        assert not eng._VERSION_RE.match(bad), bad
    started = time.perf_counter()
    for hostile in ("1.0" + "0" * 5000 + "!", "1.0" + ".0" * 5000 + "!", "1.0" + "-a" * 5000 + "!"):
        assert not eng._VERSION_RE.match(hostile)
    assert time.perf_counter() - started < 2
