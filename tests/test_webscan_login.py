"""`takkub webscan` login check against a real local HTTP server: a login that
never limits wrong passwords is reported, one that does is not, and the check
never posts to a host that is not the scanned target."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent_takkub import webscan
from agent_takkub import webscan_engines as eng
from agent_takkub import webscan_login as wl

FORM = (
    '<html><body><form method="post" action="/session">'
    '<input type="hidden" name="csrf" value="tok-1">'
    '<input type="email" name="email"><input type="password" name="password">'
    '<button type="submit">เข้าสู่ระบบ</button></form></body></html>'
)


def _server(*, limit_after: int = 0, page: str = FORM, api: bool = False):
    """A login server. limit_after=N answers 429 from wrong attempt N+1 on."""
    posts: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def _send(self, code: int, body: str, ctype: str = "text/html; charset=utf-8"):
            raw = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if not api and self.path in {"/login", "/"}:
                self._send(200, page if self.path == "/login" else "<html>home</html>")
            else:
                self._send(404, "not found")

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            wanted = "/api/auth/login" if api else "/session"
            if self.path != wanted:
                self._send(404, "not found")
                return
            posts.append({"path": self.path, "body": body})
            if limit_after and len(posts) > limit_after:
                self._send(429, "Too many attempts")
            elif api:
                self._send(401, json.dumps({"error": "invalid credentials"}), "application/json")
            else:
                self._send(200, page + "<p>อีเมลหรือรหัสผ่านไม่ถูกต้อง</p>")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", posts


@pytest.fixture
def serve():
    started = []

    def start(**kw):
        srv, url, posts = _server(**kw)
        started.append(srv)
        return url, posts

    yield start
    for srv in started:
        srv.shutdown()
        srv.server_close()


def test_login_without_a_limit_is_reported(serve):
    url, posts = serve()
    status, note, rows = wl.probe(url, attempts=8, pause_s=0)
    assert status == "ok" and note == ""
    assert len(posts) == 8
    assert len(rows) == 1 and rows[0]["sev"] == "medium" and rows[0]["engine"] == "login"
    assert rows[0]["url"] == url + "/session" and "8 ครั้ง" in rows[0]["msg"]
    # the hidden token travels, the account cannot exist, no password repeats
    assert all("csrf=tok-1" in p["body"] for p in posts)
    assert all("example.invalid" in p["body"] for p in posts)
    assert len({p["body"] for p in posts}) == 8


def test_login_that_limits_attempts_is_not_reported(serve):
    url, posts = serve(limit_after=5)
    status, note, rows = wl.probe(url, attempts=15, pause_s=0)
    assert status == "ok" and rows == []
    assert "ครั้งที่ 6" in note and "429" in note
    assert len(posts) == 6  # stops at the first refusal


def test_json_login_api_is_found_and_checked(serve):
    url, _posts = serve(api=True)
    status, _note, rows = wl.probe(url, attempts=4, pause_s=0)
    assert status == "ok" and len(rows) == 1
    assert rows[0]["url"] == url + "/api/auth/login" and rows[0]["method"] == "POST"


def test_captcha_on_the_form_means_no_attempts(serve):
    url, posts = serve(page=FORM.replace("<button", '<div class="g-recaptcha"></div><button'))
    status, note, rows = wl.probe(url, attempts=5, pause_s=0)
    assert status == "ok" and rows == [] and "captcha" in note
    assert posts == []


def test_form_posting_to_another_host_is_never_shot(serve):
    url, posts = serve(page=FORM.replace('action="/session"', 'action="https://idp.example/x"'))
    status, note, rows = wl.probe(url, attempts=5, pause_s=0)
    assert status == "skipped" and rows == [] and "idp.example" in note
    assert posts == []


def test_no_login_page_is_skipped_not_passed(serve):
    url, _posts = serve(page="<html>no form here</html>")
    status, note, rows = wl.probe(url, attempts=3, pause_s=0)
    assert status == "skipped" and rows == [] and "login" in note


def test_login_url_on_another_host_is_refused(serve):
    url, posts = serve()
    status, _note, rows = wl.probe(url, login_url="http://127.0.0.2:9/login", attempts=3)
    assert status == "skipped" and rows == [] and posts == []


def test_login_engine_is_planned_for_urls_only(tmp_path):
    assert (
        "login" in eng.URL_ENGINES and "login" in eng.ENGINE_LABEL and "login" in eng.ENGINE_SCOPE
    )
    assert "login" in webscan.resolve_engines(None, has_targets=True, source=None)
    assert "login" not in webscan.resolve_engines(None, has_targets=False, source=tmp_path)


def test_run_deep_skips_the_login_check_in_safe_and_runs_it_in_full(serve, tmp_path, monkeypatch):
    url, posts = serve()
    monkeypatch.setattr(webscan.shutil, "which", lambda _n: "docker")
    safe = webscan.run_deep([url], profile="safe", engines=["login"], out_dir=tmp_path)
    assert [c["status"] for c in safe["coverage"]] == ["skipped"] and posts == []
    full = webscan.run_deep([url], profile="full", engines=["login"], out_dir=tmp_path)
    assert [c["status"] for c in full["coverage"]] == ["ok"]
    assert len(full["findings"]) == 1 and len(posts) == wl.ATTEMPTS
    assert "หน้า login ไม่จำกัดจำนวนครั้ง" in full["fix_text"]


def test_run_deep_refuses_a_login_url_off_the_scanned_host(tmp_path, monkeypatch):
    monkeypatch.setattr(webscan.shutil, "which", lambda _n: "docker")
    with pytest.raises(webscan.WebscanError):
        webscan.run_deep(
            ["http://127.0.0.1:1/"], profile="full", engines=["login"],
            login_url="http://localhost:1/login", out_dir=tmp_path,
        )  # fmt: skip
