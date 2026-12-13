"""Secret redaction for text the cockpit *forwards* (#441).

A pane that runs ``cat .env.prod`` gets the real values in its own tool
output — that part is the CLI's, not ours. What IS ours is every hop the
cockpit itself makes with that text afterwards: the ``takkub done`` note
and its digest, ``takkub send`` bodies, the merge proposal, and the remote
(mobile) mirror that re-reads the Lead transcript. Each of those copies the
value into a second place (Lead transcript, inbox file, phone) the project's
``.gitignore`` never covered — so the value is scrubbed here, at the
cockpit layer, for every provider alike (a model-side rule would only ever
bind on the provider that read it).

Pure, stdlib-only, no I/O — callable from any thread and from the remote
scanner. Three families of match (the third: a labelled credential inside a
sentence, `_INLINE_CRED_RE`):

* **key = value** lines whose key name looks like a credential
  (``*_SECRET``, ``*PASSWORD``, ``*TOKEN``, ``*API_KEY``, ``*PRIVATE_KEY``,
  ``*_KEY``). The key name is kept and the value becomes
  ``<redacted:KEY_NAME>`` so the line stays debuggable ("which variable was
  it") without carrying the value.
* **bare literals** with a recognisable credential shape (JWT, ``sk-…``,
  ``ghp_``/``github_pat_``, Slack ``xox?-``, AWS ``AKIA…``, PEM private-key
  blocks). These become ``<redacted:jwt>`` etc.

Obvious placeholders (``${VAR}``, ``<paste-here>``, ``xxxx``, ``changeme``,
``...``) are left alone so an example snippet in a task spec still reads as
written.
"""

from __future__ import annotations

import re
from pathlib import Path

REDACTED_FMT = "<redacted:{name}>"

# `KEY=value` / `KEY: value` / `export KEY=value` with a credential-looking
# key. Value may be bare or quoted; a quoted value keeps its quotes so the
# line still parses. Anchored per line so a prose sentence never matches.
_KEY_VALUE_RE = re.compile(
    r"(?im)^(?P<lead>[ \t]*(?:export[ \t]+)?)"
    r"(?P<key>[A-Za-z_][A-Za-z0-9_]*?"
    r"(?:SECRET|PASSWORD|PASSWD|TOKEN|API_KEY|PRIVATE_KEY|_KEY|ACCESS_KEY|CLIENT_SECRET))"
    r"(?P<sep>[ \t]*[=:][ \t]*)"
    r"""(?P<val>"(?:\\[^\r\n]|[^"\\\r\n])*"|'[^'\r\n]*'|[^\s"']{4,})"""
)

# PowerShell assignments can contain spaces and escape a quote by doubling it.
# Match the complete quoted value before applying the generic credential rules.
_POWERSHELL_CREDENTIAL_RE = re.compile(
    r"(?im)^(?P<lead>[^\S\r\n]*(?:\d+[ \t]+[│|][ \t]*)?\$(?:(?:env|script|global|local):)?)"
    r"(?P<key>[A-Za-z_]\w*?(?:SECRET|PASSWORD|PASSWD|TOKEN|API_?KEY|PRIVATE_KEY|_KEY))"
    r"(?P<sep>[ \t]*=[ \t]*)"
    r"""(?P<value>'(?:''|[^'\r\n])*'|"(?:`[^\r\n]|[^"`\r\n])*")"""
)

# A credential written into a SENTENCE — "creds prod … Username: x  Password:
# S3cr3t!" — which the line-anchored pattern above never sees. Prod
# 2026-11-12: a production login went through `takkub send` exactly like
# that and sat in plain text in the message log, the handoff file and two
# transcripts. The label may be anywhere on the line; the value must look
# like a secret (letters AND digits, 6+ chars, no spaces) so prose such as
# "password: required", "token: res.data.token" or "รหัสผ่าน: ต้องยาว 8 ตัว"
# is left alone. An all-letter password is the documented miss.
_INLINE_CRED_RE = re.compile(
    r"(?i)(?P<label>\b(?:pass(?:word|wd)?|pwd|secret|token|api[ _-]?key)\b|รหัสผ่าน|พาสเวิร์ด)"
    r"(?P<sep>[ \t]*[:=][ \t]*)"
    r"(?P<q>[\"'`]?)(?P<val>(?=[^\s\"'`]*[A-Za-z])(?=[^\s\"'`]*\d)[^\s\"'`]{6,})(?P=q)"
)

# Values that are clearly not a real secret — leave them so docs/examples
# survive the pass unchanged.
_PLACEHOLDER_RE = re.compile(
    r"^(?:\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|<[^>]*>|\.{3,}|x{4,}|\*{4,}|changeme|change_me|"
    r"your[-_][a-z_-]+|placeholder|redacted|<redacted:[^>]*>|none|null|true|false)$",
    re.I,
)

_LITERAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # PEM block first — it spans lines and would otherwise be chewed up
    # piecemeal by the shorter patterns below.
    (
        "private-key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    ),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")),
    ("aws-access-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("openai-key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
)

# Name test for env vars whose *value* must never reach a transcript (#853).
_SECRET_NAME_RE = re.compile(
    r"(?i)(?:SECRET|PASSWORD|PASSWD|TOKEN|API_KEY|APIKEY|PRIVATE_KEY|_KEY|ACCESS_KEY)$"
)
_ENV_LINE_RE = re.compile(
    r"^[ \t]*(?:export[ \t]+)?(?P<key>[A-Za-z_][A-Za-z0-9_]*)[ \t]*=[ \t]*(?P<val>.*?)[ \t]*$"
)
# Shorter values collide with ordinary words/numbers in pane output.
_MIN_SECRET_VALUE_LEN = 12


def redaction_pairs(env: dict | None = None, cwd: str | None = None) -> list[tuple[str, str]]:
    """``(name, value)`` pairs a pane could print verbatim: its own env plus
    the ``.env*`` files at *cwd* (what a project test/script loads). Longest
    value first so a value that contains another is replaced whole. Never
    raises — an unreadable file only means fewer values to scrub."""
    found: dict[str, str] = {}

    def _take(key: str, val: str) -> None:
        val = val.strip().strip("\"'")
        if (
            len(val) >= _MIN_SECRET_VALUE_LEN
            and _SECRET_NAME_RE.search(key)
            and not _is_placeholder(val)
        ):
            found.setdefault(val, key)

    for key, val in (env or {}).items():
        if isinstance(key, str) and isinstance(val, str):
            _take(key, val)
    if cwd:
        from pathlib import Path

        try:
            candidates = sorted(Path(cwd).glob(".env*"))
        except OSError:
            candidates = []
        for path in candidates:
            if path.name.endswith((".example", ".sample", ".template")):
                continue
            try:
                if not path.is_file() or path.stat().st_size > 256_000:
                    continue
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                m = _ENV_LINE_RE.match(line)
                if m:
                    _take(m.group("key"), m.group("val"))
    return sorted(((k, v) for v, k in found.items()), key=lambda kv: -len(kv[1]))


def redact_known_values(text: str, values: list[tuple[str, str]]) -> str:
    """Replace each known secret *value* wherever it appears (no key needed —
    an assert message prints the bare value), then the shape-based pass."""
    for name, value in values:
        if value in text:
            text = text.replace(value, REDACTED_FMT.format(name=name))
    return redact_secrets(text)[0]


# A terminal screen shows credentials in shapes a stored document does not:
# behind a gutter, in a URL, in a header or on a curl line.
_SCREEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("url-credential", re.compile(r"(?<=://)[^\s/:@]*:(?P<val>[^\s/@]+)(?=@)")),
    ("authorization", re.compile(r"(?i)\b(?:bearer|basic)\s+(?P<val>[A-Za-z0-9._~+/=-]{8,})")),
    ("curl-user", re.compile(r"(?:\s-u|--user)[\s=]+['\"]?[^\s:'\"]+:(?P<val>[^\s'\"]+)")),
    (
        "assignment",
        re.compile(
            r"(?i)\b\w*(?:SECRET|PASSWORD|PASSWD|TOKEN|API_?KEY|_KEY)[ \t]*[=:][ \t]*"
            r"['\"]?(?P<val>[^\s'\"<$][^\s'\"]{3,})"
        ),
    ),
)
# What a hard-wrapped row puts between two halves of one value.
_WRAP = r"(?:[ \t]*\n[ \t│┃|>]*)?"


def redact_screen(text: str, values: list[tuple[str, str]]) -> str:
    """Redaction for a pane screen written to disk: the pane's known values
    (also when the terminal wrapped them), screen-only shapes, then the
    normal pass."""
    for name, value in values:
        if value:
            pattern = _WRAP.join(map(re.escape, value))
            text = re.sub(pattern, lambda _m, n=name: REDACTED_FMT.format(name=n), text)
    for name, pattern in _SCREEN_PATTERNS:

        def _mask(m: re.Match[str], name: str = name) -> str:
            if _is_placeholder(m.group("val")):
                return m.group(0)
            cut = m.start("val") - m.start()
            return m.group(0)[:cut] + REDACTED_FMT.format(name=name)

        text = pattern.sub(_mask, text)
    return redact_secrets(text)[0]


def _is_placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER_RE.match(value.strip()))


def redact_secrets(text: str, *, inline: bool = True) -> tuple[str, list[str]]:
    """Return ``(redacted_text, names)`` — *names* lists what was scrubbed
    (the env key for key=value hits, the literal family otherwise), in order
    of first appearance, deduplicated. Empty list = nothing touched and the
    text is returned as-is (same object), so callers can branch cheaply.
    *inline* False skips the in-sentence credential family — for text a human
    typed to their own Lead on purpose.
    """
    if not text:
        return text, []
    names: list[str] = []

    def _remember(name: str) -> None:
        if name not in names:
            names.append(name)

    def _kv(m: re.Match[str]) -> str:
        val = m.group("val")
        q = val[0] if val.startswith(("'", '"')) else ""
        if q:
            val = val[1:-1]
        if not val or _is_placeholder(val):
            return m.group(0)
        key = m.group("key")
        _remember(key)
        return f"{m.group('lead')}{key}{m.group('sep')}{q}{REDACTED_FMT.format(name=key)}{q}"

    def _powershell_kv(m: re.Match[str]) -> str:
        value = m.group("value")
        if not value[1:-1] or _is_placeholder(value[1:-1]):
            return m.group(0)
        key = m.group("key")
        _remember(key)
        q = value[0]
        return f"{m.group('lead')}{key}{m.group('sep')}{q}{REDACTED_FMT.format(name=key)}{q}"

    out = _POWERSHELL_CREDENTIAL_RE.sub(_powershell_kv, text)
    out = _KEY_VALUE_RE.sub(_kv, out)

    def _inline(m: re.Match[str]) -> str:
        val = m.group("val")
        if _is_placeholder(val) or val.startswith("<redacted:"):
            return m.group(0)
        _remember("password" if "pass" in m.group("label").lower() else "credential")
        q = m.group("q")
        return f"{m.group('label')}{m.group('sep')}{q}{REDACTED_FMT.format(name='credential')}{q}"

    if inline:
        out = _INLINE_CRED_RE.sub(_inline, out)
    for family, pat in _LITERAL_PATTERNS:

        def _lit(m: re.Match[str], family: str = family) -> str:
            _remember(family)
            return REDACTED_FMT.format(name=family)

        out = pat.sub(_lit, out)
    if not names:
        return text, []
    return out, names


def redact_with_notice(text: str, *, prefix: str = "⚠ ") -> str:
    """`redact_secrets` + a one-line trailer naming what was scrubbed, so the
    reader (Lead, phone) knows the message was altered instead of wondering
    why a value reads ``<redacted:…>``. Unchanged text comes back untouched."""
    out, names = redact_secrets(text)
    if not names:
        return text
    shown = ", ".join(names[:6]) + (" …" if len(names) > 6 else "")
    return f"{out}\n{prefix}cockpit redacted {len(names)} secret value(s): {shown} (#441)"


def scrub_session_transcripts(root: Path, day: str, *, apply: bool = False) -> tuple[int, int]:
    """Count or replace credential-shaped values in a single day's transcripts."""
    import os
    import tempfile
    from datetime import date

    if date.fromisoformat(day).isoformat() != day:
        raise ValueError("use YYYY-MM-DD for --date")
    directory = root / day
    if not directory.is_dir() or directory.resolve() != root.resolve() / day:
        raise ValueError("session directory for this date does not exist in this cockpit")
    directory = directory.resolve()
    checked = changed = 0
    for path in directory.rglob("*.transcript.log"):
        if path.is_symlink() or not path.resolve().is_relative_to(directory) or not path.is_file():
            continue
        checked += 1
        text = path.read_bytes().decode("utf-8", errors="surrogateescape")
        scrubbed, names = redact_secrets(text)
        if not names:
            continue
        changed += 1
        if apply:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                temporary = stream.name
                try:
                    stream.write(scrubbed.encode("utf-8", errors="surrogateescape"))
                    stream.close()
                    os.replace(temporary, path)
                finally:
                    if os.path.exists(temporary):
                        os.unlink(temporary)
    return checked, changed
