"""#441 — credential values are scrubbed at every cockpit forwarding hop
(done note → Lead digest, `takkub send`, remote mirror), key names kept."""

from __future__ import annotations

from unittest.mock import MagicMock

from agent_takkub.secret_redact import redact_secrets, redact_with_notice


def test_scrub_transcripts_only_changes_requested_day_on_apply(tmp_path) -> None:
    from agent_takkub.secret_redact import scrub_session_transcripts

    day = "2026-12-12"
    transcript = tmp_path / day / "project" / "backend.transcript.log"
    transcript.parent.mkdir(parents=True)
    original = b"DB_PASSWORD='fictional-value'\r\noutput\xff\r\n"
    transcript.write_bytes(original)
    unrelated = transcript.with_name("notes.md")
    unrelated.write_bytes(original)

    assert scrub_session_transcripts(tmp_path, day) == (1, 1)
    assert transcript.read_bytes() == original
    assert scrub_session_transcripts(tmp_path, day, apply=True) == (1, 1)
    assert transcript.read_bytes() == b"DB_PASSWORD='<redacted:DB_PASSWORD>'\r\noutput\xff\r\n"
    assert unrelated.read_bytes() == original
    assert scrub_session_transcripts(tmp_path, day, apply=True) == (1, 0)


class TestKeyValue:
    def test_quoted_env_credentials_with_spaces(self) -> None:
        text = (
            r'export APP_PASSWORD="synthetic phrase \"with spaces\""'
            "\n"
            "OTHER_PASSWORD='another synthetic secret'\n"
        )
        cleaned, names = redact_secrets(text)
        assert names == ["APP_PASSWORD", "OTHER_PASSWORD"]
        assert cleaned == (
            'export APP_PASSWORD="<redacted:APP_PASSWORD>"\n'
            "OTHER_PASSWORD='<redacted:OTHER_PASSWORD>'\n"
        )

    def test_powershell_project_password_with_spaces_and_quotes(self) -> None:
        out, names = redact_secrets("  7 │ $script:RootPassword = 'demo value with ''quotes'''\n")
        assert out == "  7 │ $script:RootPassword = '<redacted:RootPassword>'\n"
        assert names == ["RootPassword"]

    def test_env_line_value_replaced_key_kept(self) -> None:
        out, names = redact_secrets("PORT=8080\nGAMES_BFF_INTERNAL_SECRET=abcdef0123456789\n")
        assert "abcdef0123456789" not in out
        assert "GAMES_BFF_INTERNAL_SECRET=<redacted:GAMES_BFF_INTERNAL_SECRET>" in out
        assert "PORT=8080" in out
        assert names == ["GAMES_BFF_INTERNAL_SECRET"]

    def test_quoted_and_export_forms(self) -> None:
        text = "export DB_PASSWORD=\"s3cr3t-value\"\nAPI_KEY: 'zzzz-yyyy-1234'"
        out, names = redact_secrets(text)
        assert out == "export DB_PASSWORD=\"<redacted:DB_PASSWORD>\"\nAPI_KEY: '<redacted:API_KEY>'"
        assert names == ["DB_PASSWORD", "API_KEY"]

    def test_placeholders_left_alone(self) -> None:
        text = (
            "SECRET_KEY=${SECRET_KEY}\nAPI_TOKEN=<paste-here>\nJWT_SECRET=changeme\nX_KEY=xxxxxxxx"
        )
        out, names = redact_secrets(text)
        assert out == text
        assert names == []

    def test_prose_mentioning_key_not_touched(self) -> None:
        text = "ตั้ง API_KEY ในไฟล์ .env แล้ว restart"
        out, names = redact_secrets(text)
        assert out is text and names == []

    def test_sed_output_style_line(self) -> None:
        # what `sed -n '100,110p' deploy/.env.vps` prints inside a tool result
        text = "  GAMES_BFF_INTERNAL_SECRET=9f8e7d6c5b4a39281706f5e4d3c2b1a0"  # gitleaks:allow
        out, names = redact_secrets(text)
        assert "9f8e7d6c" not in out
        assert names == ["GAMES_BFF_INTERNAL_SECRET"]


class TestLiterals:
    def test_jwt_and_github_token(self) -> None:
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"  # gitleaks:allow
        text = f"Authorization: Bearer {jwt}\ntoken ghp_abcdefghijklmnopqrstuvwxyz0123"
        out, names = redact_secrets(text)
        assert jwt not in out and "ghp_abcdefghij" not in out
        assert "<redacted:jwt>" in out and "<redacted:github-token>" in out
        assert names == ["jwt", "github-token"]

    def test_pem_block(self) -> None:
        pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nAAAA\n-----END RSA PRIVATE KEY-----"  # gitleaks:allow
        out, names = redact_secrets(f"key:\n{pem}\nend")
        assert out == "key:\n<redacted:private-key>\nend"
        assert names == ["private-key"]

    def test_clean_text_returns_same_object(self) -> None:
        text = "deploy เสร็จ nginx reload แล้ว"
        out, names = redact_secrets(text)
        assert out is text and names == []


class TestNotice:
    def test_trailer_names_what_was_scrubbed(self) -> None:
        out = redact_with_notice("A_SECRET=abcd1234\nB_TOKEN=efgh5678")
        assert out.endswith("⚠ cockpit redacted 2 secret value(s): A_SECRET, B_TOKEN (#441)")

    def test_clean_text_unchanged(self) -> None:
        text = "nothing here"
        assert redact_with_notice(text) is text


class TestHops:
    def test_orchestrator_send_and_notify_use_redaction(self, monkeypatch) -> None:
        from PyQt6.QtCore import QObject

        from agent_takkub import orchestrator as orch_mod
        from agent_takkub.orchestrator import Orchestrator

        o = Orchestrator.__new__(Orchestrator)
        QObject.__init__(o)
        events: list[dict] = []
        monkeypatch.setattr(orch_mod, "_log_event", lambda ev, **kw: events.append({ev: kw}))
        out = o._redact_forwarded_text("X_SECRET=abcd1234", "P", hop="send", from_role="backend")
        assert "abcd1234" not in out and "<redacted:X_SECRET>" in out
        assert events and "forwarded_secret_redacted" in events[0]
        assert events[0]["forwarded_secret_redacted"]["names"] == ["X_SECRET"]
        # clean text: no event, same object back
        events.clear()
        clean = "done"
        assert o._redact_forwarded_text(clean, "P", hop="send") is clean
        assert events == []

    def test_remote_mirror_redacts_text_field(self, monkeypatch) -> None:
        from agent_takkub.remote import notify

        scanner = MagicMock()
        scanner.read_messages.return_value = [
            {"text": "DB_PASSWORD=hunter22222", "kind": "lead"},
            {"text": "ok", "kind": "me"},
            {"kind": "sys"},
        ]
        monkeypatch.setattr(notify, "_read_from_conversation_store_v2", lambda *_a, **_kw: None)
        monkeypatch.setattr(notify, "history_scanner", lambda _p: scanner)
        rows = notify.read_recent_lead_messages(MagicMock(), 10, provider="claude", project_ns="P")
        assert "hunter22222" not in rows[0]["text"]
        assert "<redacted:DB_PASSWORD>" in rows[0]["text"]
        assert rows[1] == {"text": "ok", "kind": "me"}
        assert rows[2] == {"kind": "sys"}


# ── #853: pane env / project .env values scrubbed from the PTY transcript ──


def test_secret_values_from_env_and_dotenv(tmp_path) -> None:
    from agent_takkub.secret_redact import redaction_pairs

    # Built at runtime so the gitleaks pre-commit hook doesn't flag a fixture.
    byteplus = "bp-" + "fake" * 4
    (tmp_path / ".env").write_text(
        f'BYTEPLUS_{"API"}_KEY="{byteplus}"\nDEBUG=1\nOTHER_TOKEN=short\n',
        encoding="utf-8",
    )
    (tmp_path / ".env.example").write_text("EXAMPLE_API_KEY=example-value-long\n")
    pairs = redaction_pairs(
        {"GEMINI_API_KEY": "gem-abcdefghijklmnop", "PATH": "x" * 40}, str(tmp_path)
    )
    assert dict(pairs) == {
        "GEMINI_API_KEY": "gem-abcdefghijklmnop",
        "BYTEPLUS_API_KEY": byteplus,
    }


def test_transcript_chunk_redacts_bare_values_byte_exact() -> None:
    from agent_takkub.pty_session import _redact_transcript_chunk

    secrets = [("GEMINI_API_KEY", "gem-abcdefghijklmnop")]
    chunk = b"AssertionError: 'gem-abcdefghijklmnop' != ''\r\n"
    out = _redact_transcript_chunk(chunk, secrets)
    assert b"gem-abcdefghijklmnop" not in out
    assert b"<redacted:GEMINI_API_KEY>" in out
    google = ("key AIza" + "B" * 35 + "\n").encode()
    assert b"<redacted:google-api-key>" in _redact_transcript_chunk(google, ())
    # an untouched chunk (incl. a split multi-byte char) comes back as-is
    split = "ไทย".encode()[:-1]
    assert _redact_transcript_chunk(split, secrets) is split


class TestCredentialInsideASentence:
    """Prod 2026-11-12: a production login went through `takkub send` as
    "creds prod https://… — Username: x  Password: <value>" and stayed in
    plain text in the message log, the handoff file and two transcripts —
    the line-anchored KEY=value pattern never sees a label mid-sentence."""

    # Built at runtime so the gitleaks pre-commit hook doesn't flag a fixture.
    VALUE = "Xy" + "." + "987654" + "!"

    def test_login_written_in_a_sentence_is_scrubbed(self) -> None:
        text = f"creds prod https://app.example.test — Username: someone  Password: {self.VALUE}  (ห้ามเขียนลงไฟล์)"
        out, names = redact_secrets(text)
        assert self.VALUE not in out
        # Whole-string compare: everything except the password survives as is
        # (and no URL substring check for CodeQL to read as a sanitizer).
        assert out == text.replace(self.VALUE, "<redacted:credential>")
        assert names == ["password"]

    def test_thai_label_quotes_and_other_labels(self) -> None:
        for text in (
            f"รหัสผ่าน: {self.VALUE}",
            f"pwd=`{self.VALUE}`",
            f'ใช้ token: "{self.VALUE}" ยิง API',
            f"api key = {self.VALUE}",
        ):
            out, names = redact_secrets(text)
            assert self.VALUE not in out and names, text

    def test_prose_and_code_about_passwords_are_left_alone(self) -> None:
        for text in (
            "password: required",
            "รหัสผ่าน: ต้องยาวอย่างน้อย 8 ตัว",
            "token: res.data.token",
            "password: hashPassword(dto.password)",
            "ลืม password แล้ว reset ที่หน้า login",
            "Password: <paste-here>",
            "the password field is empty; token expired",
        ):
            out, names = redact_secrets(text)
            assert out is text and names == [], text

    def test_a_humans_own_message_can_opt_out(self) -> None:
        text = f"Password: {self.VALUE}"
        out, names = redact_secrets(text, inline=False)
        assert out is text and names == []


def test_send_strips_a_login_and_tells_the_sender(monkeypatch) -> None:
    from PyQt6.QtCore import QCoreApplication

    from agent_takkub.orchestrator import Orchestrator, _exit_key

    _app = QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(Orchestrator, "_resolve_project", staticmethod(lambda p: p or "proj"))
    orch = Orchestrator()
    orch.shutdown_timers()
    pane = MagicMock()
    pane.state = "working"
    pane.session.is_alive = True
    pane.session.is_at_ready_prompt.return_value = False
    orch._panes_by_project.setdefault("proj", {})["qa"] = pane
    orch._ps(_exit_key("proj", "qa"))
    value = TestCredentialInsideASentence.VALUE
    ok, msg = orch.send("qa", f"login prod — Password: {value}", from_role="lead", project="proj")
    assert ok, msg
    assert "ตัดค่า secret" in msg and ".env" in msg  # the sender is told, with the way out
    written = b"".join(
        c.args[0] if isinstance(c.args[0], bytes) else str(c.args[0]).encode()
        for c in pane.session.write.call_args_list
        if c.args
    )
    assert value.encode() not in written
    from agent_takkub import config, role_messages

    logged = role_messages.read(config.RUNTIME_DIR, "proj", role="qa")
    assert logged and all(value not in rec["body"] for rec in logged)
