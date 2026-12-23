"""`takkub webscan`: target validation and the docker argv (no docker is run)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_takkub import webscan
from agent_takkub.cli import build_parser


def _argv(url: str, tmp_path: Path, **kw) -> list[str]:
    return webscan.build_docker_argv(url, tmp_path, "r.json", **kw)


def test_safe_profile_is_default_and_sends_no_attack_categories(tmp_path):
    argv = _argv("https://app.example.com", tmp_path)
    assert argv[argv.index("-Tuning") + 1] == "123b"
    assert webscan.NIKTO_IMAGE in argv
    assert argv[argv.index("-h") + 1] == "https://app.example.com/"
    assert "-nointeractive" in argv and argv[argv.index("-ask") + 1] == "no"


@pytest.mark.parametrize(
    "url",
    [
        "app.example.com",
        "ftp://app.example.com",
        "-h evil",
        "https://",
        "https://user:pw@app.example.com",
        "https://bad_host$(id).com",
        "https://a.com --mount x",
    ],
)
def test_bad_targets_are_refused(url, tmp_path):
    with pytest.raises(webscan.WebscanError):
        _argv(url, tmp_path)


def test_full_profile_refused_on_public_host_unless_allowed(tmp_path):
    with pytest.raises(webscan.WebscanError):
        _argv("https://app.example.com", tmp_path, profile="full")
    argv = _argv("https://uat.example.com", tmp_path, profile="full", allow_remote_full=True)
    assert argv[argv.index("-Tuning") + 1] == "x6"  # never the DoS category


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "192.168.1.20", "10.0.0.5"])
def test_full_profile_allowed_on_local_targets(host, tmp_path):
    assert "x6" in _argv(f"http://{host}:8080", tmp_path, profile="full")


def test_loopback_goes_through_docker_host_alias(tmp_path):
    argv = _argv("http://localhost:3000/", tmp_path)
    assert argv[argv.index("-h") + 1] == "http://host.docker.internal:3000/"
    assert "-vhost" not in argv  # Nikto 2.6.1 cannot connect with it


@pytest.mark.parametrize("kw", [{"maxtime_s": 5}, {"maxtime_s": 99999}, {"pause_s": 99}])
def test_limits_are_bounded(kw, tmp_path):
    with pytest.raises(webscan.WebscanError):
        _argv("https://app.example.com", tmp_path, **kw)


def test_findings_and_summary(tmp_path):
    report = tmp_path / "r.json"
    report.write_text(
        json.dumps(
            [
                {
                    "vulnerabilities": [
                        {"id": "1", "method": "GET", "url": "/", "msg": "something odd"}
                    ]
                }
            ]
        ),
        encoding="utf-8",
    )
    findings = webscan.load_findings(report)
    assert len(findings) == 1
    summary = webscan.format_summary(findings)
    assert "something odd" in summary and "เกรด" in summary and "เสี่ยง:" in summary
    assert webscan.load_findings(tmp_path / "missing.json") == []


def test_parser_defaults():
    args = build_parser().parse_args(["webscan", "https://app.example.com"])
    assert (args.profile, args.maxtime, args.pause, args.allow_remote_full) == (
        "safe",
        600,
        0,
        False,
    )
