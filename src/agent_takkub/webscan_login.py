"""`takkub webscan` login check (profile full only): does the login endpoint stop
repeated wrong passwords?

Finds the login form (or takes its URL), sends a fixed number of wrong passwords
for an account name that cannot exist, and reports whether the server ever
answers differently: HTTP 429/423, a Retry-After header, a lock or captcha
message, or a dropped connection. It never guesses real passwords and never
uses a real account name, so no user is locked out by the check.

Pure stdlib and no Docker: it runs from this machine, so a loopback target is
reached directly.
"""

from __future__ import annotations

import http.cookiejar
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

ATTEMPTS = 15
PAUSE_S = 0.2
TIMEOUT_S = 10
_MAX_BODY = 300_000
_UA = "takkub-webscan-login-check"

FORM_PATHS = (
    "", "/login", "/signin", "/sign-in", "/auth/login", "/user/login", "/users/sign_in",
    "/account/login", "/admin/login", "/admin", "/wp-login.php",
)  # fmt: skip
API_PATHS = (
    "/api/auth/login", "/api/login", "/api/v1/auth/login", "/api/v1/login",
    "/api/auth/signin", "/auth/login", "/api/users/login", "/api/session",
)  # fmt: skip

_LIMIT_STATUS = {429, 423}
_LIMIT_WORDS = re.compile(
    r"too many|rate.?limit|temporarily (locked|blocked)|account (is )?locked|try again (later|in)"
    r"|ลองใหม่(อีกครั้ง)?ภายหลัง|มากเกินไป|ถูกล็อก|ถูกระงับ|บ่อยเกินไป",
    re.IGNORECASE,
)
_CAPTCHA_WORDS = re.compile(r"g-recaptcha|recaptcha|hcaptcha|cf-turnstile|captcha", re.IGNORECASE)
_LOGIN_API_WORDS = re.compile(
    r"password|credential|email|username|invalid|unauthori|รหัสผ่าน|ไม่ถูกต้อง", re.IGNORECASE
)
_USER_FIELD = re.compile(r"user|email|login|account|phone|tel|name|id", re.IGNORECASE)

IMPACT = "ผู้โจมตีเดารหัสผ่าน หรือนำรหัสที่หลุดจากเว็บอื่นมาลองกับบัญชีของผู้ใช้ได้ไม่จำกัดจำนวนครั้ง จนเข้าบัญชีได้"
FIX = (
    "จำกัดจำนวนครั้งที่ล็อกอินผิดต่อบัญชีและต่อ IP (เช่น 5 ครั้งใน 15 นาที แล้วตอบ HTTP 429 พร้อม "
    "Retry-After) หน่วงเวลาเพิ่มขึ้นทุกครั้งที่ผิด หรือเพิ่ม captcha หลังผิดหลายครั้ง และแจ้งเตือนเจ้าของบัญชี"
)


class _Forms(HTMLParser):
    """Every <form> of a page with its inputs; the ones with a password field matter."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.forms: list[dict] = []
        self._cur: dict | None = None

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "form":
            self._cur = {
                "action": a.get("action", ""),
                "method": a.get("method", "get").lower(),
                "inputs": [],
            }
            self.forms.append(self._cur)
        elif tag == "input" and self._cur is not None:
            self._cur["inputs"].append(
                {
                    "name": a.get("name", ""),
                    "type": a.get("type", "text").lower(),
                    "value": a.get("value", ""),
                }
            )

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._cur = None


def find_login_form(html: str) -> dict | None:
    parser = _Forms()
    try:
        parser.feed(html)
    except Exception:
        return None
    for form in parser.forms:
        if any(i["type"] == "password" and i["name"] for i in form["inputs"]):
            return form
    return None


def form_payload(form: dict, user: str, password: str) -> dict[str, str]:
    """The fields a browser would post, with our account name and wrong password."""
    data: dict[str, str] = {}
    user_done = False
    for i in form["inputs"]:
        name, kind = i["name"], i["type"]
        if not name or kind in {"submit", "button", "image", "file", "reset"}:
            continue
        if kind == "password":
            data[name] = password
        elif kind in {"text", "email", "tel"} and not user_done and _USER_FIELD.search(name):
            data[name] = user
            user_done = True
        elif kind in {"checkbox", "radio"}:
            continue
        else:
            data[name] = i["value"]  # hidden CSRF tokens travel as the page gave them
    if not user_done:
        for i in form["inputs"]:
            if i["name"] and i["type"] in {"text", "email", "tel"}:
                data[i["name"]] = user
                break
    return data


def _same_host(a: str, b: str) -> bool:
    pa, pb = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
    return (pa.hostname or "").lower() == (pb.hostname or "").lower() and pa.port == pb.port


class _Client:
    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )

    def send(self, url: str, data: bytes | None = None, ctype: str = "") -> dict:
        """One request. Returns status, headers, body and the final URL; a network
        failure comes back as status 0 with the reason."""
        headers = {"User-Agent": _UA, "Accept": "text/html,application/json,*/*"}
        if ctype:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with self._opener.open(req, timeout=TIMEOUT_S) as resp:
                body = resp.read(_MAX_BODY)
                return _reply(resp.status, resp.headers, body, resp.geturl())
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read(_MAX_BODY)
            except Exception:
                body = b""
            return _reply(exc.code, exc.headers, body, exc.geturl() or url)
        except (OSError, ValueError) as exc:
            return {"status": 0, "retry_after": "", "body": "", "url": url, "error": str(exc)}


def _reply(status: int, headers, body: bytes, url: str) -> dict:
    return {
        "status": int(status),
        "retry_after": (headers.get("Retry-After") or "") if headers else "",
        "body": body.decode("utf-8", errors="replace"),
        "url": url,
        "error": "",
    }


def limit_reason(reply: dict, first: dict | None) -> str:
    """Why this reply counts as the server refusing more attempts ('' = it does not)."""
    if reply["status"] in _LIMIT_STATUS:
        return f"HTTP {reply['status']}"
    if reply["retry_after"]:
        return "header Retry-After"
    if reply["status"] == 0:
        # refused before any attempt worked = the site is down, not a limit
        return "ตัดการเชื่อมต่อ" if first is not None and first["status"] != 0 else ""
    if _LIMIT_WORDS.search(reply["body"]):
        return "ข้อความแจ้งว่าลองมากเกินไปหรือบัญชีถูกล็อก"
    if _CAPTCHA_WORDS.search(reply["body"]) and (
        first is None or not _CAPTCHA_WORDS.search(first["body"])
    ):
        return "ขึ้น captcha"
    return ""


def _discover(client: _Client, target: str, login_url: str, say) -> tuple[dict | None, str]:
    """Find what to post to. Returns (plan, note); plan is None when nothing was found."""
    base = target if target.endswith("/") else target + "/"
    pages = (
        [login_url]
        if login_url
        else [urllib.parse.urljoin(base, p.lstrip("/")) for p in FORM_PATHS]
    )
    seen: set[str] = set()
    for page in pages:
        got = client.send(page)
        if got["status"] == 0 or got["url"] in seen:
            continue
        seen.add(got["url"])
        form = find_login_form(got["body"])
        if form is None:
            continue
        action = urllib.parse.urljoin(got["url"], form["action"] or got["url"])
        if not _same_host(action, target):
            host = urllib.parse.urlsplit(action).hostname
            return None, f"ฟอร์ม login ส่งไปที่ {host} ซึ่งไม่ใช่เป้าหมายที่สแกน จึงไม่ยิง"
        say(f"พบฟอร์ม login ที่ {got['url']}")
        plan = {"kind": "form", "page": got["url"], "action": action, "form": form}
        if _CAPTCHA_WORDS.search(got["body"]):
            plan["captcha"] = True
        return plan, ""
    apis = (
        [login_url] if login_url else [urllib.parse.urljoin(base, p.lstrip("/")) for p in API_PATHS]
    )
    for api in apis:
        if not _same_host(api, target):
            continue
        got = client.send(api, _json_body("probe", "probe"), "application/json")
        looks_like_login = got["status"] == 401 or (
            got["status"] in {400, 403, 422} and _LOGIN_API_WORDS.search(got["body"])
        )
        if looks_like_login or (login_url and got["status"] not in {0, 404, 405}):
            say(f"พบ API login ที่ {api}")
            return {"kind": "api", "action": api}, ""
    return None, (
        "ไม่พบฟอร์มหรือ API login ที่ URL ที่ใส่"
        if login_url
        else "หาหน้า login เองไม่เจอ ใส่ URL หน้า login ในช่อง login แล้วสแกนซ้ำ"
    )


def _json_body(user: str, password: str) -> bytes:
    return json.dumps({"email": user, "username": user, "password": password}).encode("utf-8")


def probe(
    target: str, *, login_url: str = "", attempts: int = ATTEMPTS, pause_s: float = PAUSE_S,
    on_line=None,
) -> tuple[str, str, list[dict]]:  # fmt: skip
    """Run the check against one target. Returns (status, note, findings) in the
    shape of the other engines: status is ok, skipped or failed."""

    def say(line: str) -> None:
        if on_line is not None:
            on_line(line)

    login_url = (login_url or "").strip()
    if login_url and not _same_host(login_url, target):
        return "skipped", "URL หน้า login อยู่คนละ host กับเป้าหมายนี้ จึงไม่ยิง", []
    client = _Client()
    plan, note = _discover(client, target, login_url, say)
    if plan is None:
        return "skipped", note, []
    if plan.get("captcha"):
        return "ok", "ฟอร์ม login มี captcha ตั้งแต่ครั้งแรก จึงไม่ยิงซ้ำ", []

    user = f"takkub-scan-{secrets.token_hex(4)}@example.invalid"
    first: dict | None = None
    for n in range(1, attempts + 1):
        password = "wrong-" + secrets.token_hex(6)
        if plan["kind"] == "form":
            form = plan["form"]
            if n > 1:  # a fresh page each time: CSRF tokens are often single-use
                page = client.send(plan["page"])
                form = find_login_form(page["body"]) or form
            data = urllib.parse.urlencode(form_payload(form, user, password)).encode("utf-8")
            if form["method"] == "get":
                reply = client.send(plan["action"] + "?" + data.decode("ascii"))
            else:
                reply = client.send(plan["action"], data, "application/x-www-form-urlencoded")
        else:
            reply = client.send(plan["action"], _json_body(user, password), "application/json")
        if n == 1 and reply["status"] == 0:
            return "failed", f"ส่งคำขอ login ไม่ได้: {reply['error'][:160]}", []
        reason = limit_reason(reply, first)
        if reason:
            say(f"ครั้งที่ {n}: ถูกจำกัด ({reason})")
            return "ok", f"มีการจำกัด: หยุดรับที่ครั้งที่ {n} ({reason})", []
        if first is None:
            first = reply
        time.sleep(pause_s)
    say(f"ลองรหัสผิด {attempts} ครั้ง ไม่ถูกจำกัด")
    finding = {
        "engine": "login",
        "sev": "medium",
        "method": "POST" if plan["kind"] == "api" or plan["form"]["method"] != "get" else "GET",
        "url": plan["action"],
        "msg": (
            f"หน้า login ไม่จำกัดจำนวนครั้ง: ส่งรหัสผ่านผิด {attempts} ครั้งติดกันจาก IP เดียว "
            f"ได้ HTTP {first['status'] if first else '-'} ทุกครั้ง ไม่มี 429 ไม่มีการล็อก ไม่มี captcha "
            f"(ถ้าระบบตั้งเพดานไว้สูงกว่า {attempts} ครั้ง การตรวจนี้จะไม่เห็น)"
        ),
        "impact": IMPACT,
        "fix": FIX,
        "references": "",
    }
    return "ok", "", [finding]
