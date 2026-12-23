"""Tests for clickable-link path resolution in the terminal panes.

Covers `_resolve_open_path` — the pure helper that turns a path-looking
token clicked in a pane into an existing filesystem path (or None). The
Qt open handlers and the JS link provider are exercised by live e2e.
"""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import QUrl

from agent_takkub.terminal_widget import _resolve_open_path


def test_image_click_opens_viewer_instead_of_code_editor(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    import agent_takkub.terminal_widget as terminal_mod

    path = tmp_path / "screen shot.png"
    path.write_bytes(b"image")
    urls = []
    monkeypatch.setattr(
        terminal_mod.QDesktopServices, "openUrl", lambda url: urls.append(url.toLocalFile()) or True
    )
    pane = SimpleNamespace(
        _cwd=str(tmp_path), _log_link_event=MagicMock(), openInEditorRequested=MagicMock()
    )
    terminal_mod.TerminalWidget._on_open_path(pane, f'"{path}"')
    assert [_resolve_open_path(value) for value in urls] == [path]
    pane.openInEditorRequested.emit.assert_not_called()


def test_url_click_and_copy_use_allowed_schemes(_qt_session_app, monkeypatch):
    from types import SimpleNamespace

    import agent_takkub.terminal_widget as terminal_mod

    events = []
    opens = []
    copied = []
    monkeypatch.setattr(
        terminal_mod.QDesktopServices, "openUrl", lambda url: opens.append(url.toString()) or True
    )
    monkeypatch.setattr(
        terminal_mod.QGuiApplication, "clipboard", lambda: SimpleNamespace(setText=copied.append)
    )
    opened_paths = []
    pane = SimpleNamespace(
        _log_link_event=lambda kind, value: events.append((kind, value)),
        _on_open_path=opened_paths.append,
    )
    terminal_mod.TerminalWidget._on_open_url(pane, "https://example.com/path")
    terminal_mod.TerminalWidget._on_copy_url(pane, "https://example.com/path")
    # A clicked OSC 8 file:// hyperlink (Claude Code's [file] card) must be
    # routed through _on_open_path (which has the exec-guard), not dropped.
    file_uri = "file:///C:/private.txt"
    terminal_mod.TerminalWidget._on_open_url(pane, file_uri)
    terminal_mod.TerminalWidget._on_copy_url(pane, "javascript:alert(1)")
    assert opens == ["https://example.com/path"]
    assert copied == ["https://example.com/path"]
    # file:// delegated, not dropped. QUrl.toLocalFile() renders a Windows-drive
    # URI differently per OS ("C:/..." on Windows, "/C:/..." on Linux/macOS), so
    # expect exactly what the handler hands to _on_open_path on THIS platform.
    assert opened_paths == [QUrl(file_uri).toLocalFile()]
    assert events == [
        ("open_url", "https://example.com/path"),
        ("copy_url", "https://example.com/path"),
    ]


def test_osc8_file_url_with_tilde_delegates_to_open_path(_qt_session_app, monkeypatch):
    from types import SimpleNamespace

    import agent_takkub.terminal_widget as terminal_mod

    # Claude Code's SendUserFile card points at a scratchpad path under the
    # home dir; the OSC 8 hyperlink carries an absolute file:// URI.
    opened_paths = []
    pane = SimpleNamespace(_log_link_event=lambda *a: None, _on_open_path=opened_paths.append)
    file_uri = "file:///C:/Users/me/AppData/Local/Temp/report.html"
    terminal_mod.TerminalWidget._on_open_url(pane, file_uri)
    assert opened_paths == [QUrl(file_uri).toLocalFile()]


def test_url_open_failure_is_reported(_qt_session_app, monkeypatch):
    from types import SimpleNamespace

    import agent_takkub.terminal_widget as terminal_mod

    events = []
    messages = []
    monkeypatch.setattr(terminal_mod.QDesktopServices, "openUrl", lambda url: False)
    monkeypatch.setattr(terminal_mod.QMessageBox, "warning", lambda *args: messages.append(args))
    pane = SimpleNamespace(_log_link_event=lambda kind, value: events.append((kind, value)))
    terminal_mod.TerminalWidget._on_open_url(pane, "https://example.com/")
    assert events == [("open_url_failed", "https://example.com/")]
    assert messages and messages[0][-1] == ("เบราว์เซอร์หลักเปิดลิงก์นี้ไม่ได้:\nhttps://example.com/")


class TestResolveOpenPath:
    def test_absolute_existing(self, tmp_path):
        f = tmp_path / "report.html"
        f.write_text("ok", encoding="utf-8")
        assert _resolve_open_path(str(f)) == f

    def test_absolute_missing_returns_none(self, tmp_path):
        assert _resolve_open_path(str(tmp_path / "nope.md")) is None

    def test_relative_resolves_against_cwd(self, tmp_path):
        (tmp_path / "docs").mkdir()
        f = tmp_path / "docs" / "design-review.md"
        f.write_text("x", encoding="utf-8")
        assert _resolve_open_path("docs/design-review.md", cwd=str(tmp_path)) == f

    def test_relative_resolves_against_extra_base(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        f = repo / "ARCHITECTURE.md"
        f.write_text("x", encoding="utf-8")
        # cwd has no such file; the extra base (repo root) does
        got = _resolve_open_path("ARCHITECTURE.md", cwd=str(tmp_path), extra_bases=(str(repo),))
        assert got == f

    def test_cwd_wins_over_extra_base(self, tmp_path):
        cwd = tmp_path / "proj"
        repo = tmp_path / "repo"
        cwd.mkdir()
        repo.mkdir()
        (cwd / "x.md").write_text("a", encoding="utf-8")
        (repo / "x.md").write_text("b", encoding="utf-8")
        assert _resolve_open_path("x.md", cwd=str(cwd), extra_bases=(str(repo),)) == cwd / "x.md"

    def test_trailing_sentence_punctuation_stripped(self, tmp_path):
        f = tmp_path / "notes.md"
        f.write_text("x", encoding="utf-8")
        # path printed mid-sentence: "see C:/.../notes.md."
        assert _resolve_open_path(str(f) + ".") == f
        assert _resolve_open_path(f"({f})") == f

    def test_surrounding_quotes_stripped(self, tmp_path):
        f = tmp_path / "a b.md"  # space in name → often quoted
        f.write_text("x", encoding="utf-8")
        assert _resolve_open_path(f'"{f}"') == f

    def test_empty_and_blank(self):
        assert _resolve_open_path("") is None
        assert _resolve_open_path("   ") is None
        assert _resolve_open_path(".") is None

    def test_relative_with_no_base_is_none(self, tmp_path):
        # nothing to resolve against → cannot confirm existence
        assert _resolve_open_path("docs/x.md") is None


class TestExecExtensionGuard:
    """M3#13: clicked paths to OS-executable files must be flagged so the open
    handler reveals-in-folder instead of running them."""

    def test_windows_executables_flagged(self):
        from pathlib import Path

        from agent_takkub.terminal_widget import _is_exec_path

        for ext in (".exe", ".bat", ".cmd", ".ps1", ".hta", ".lnk", ".msi", ".vbs", ".scr"):
            assert _is_exec_path(Path(f"payload{ext}")) is True, ext

    def test_extension_check_is_case_insensitive(self):
        from pathlib import Path

        from agent_takkub.terminal_widget import _is_exec_path

        assert _is_exec_path(Path("Payload.EXE")) is True
        assert _is_exec_path(Path("run.Bat")) is True

    def test_documents_and_source_not_flagged(self):
        from pathlib import Path

        from agent_takkub.terminal_widget import _is_exec_path

        for name in ("report.html", "notes.md", "main.py", "app.js", "diagram.png", "data.json"):
            assert _is_exec_path(Path(name)) is False, name


class TestClickOpensAnyLocalPath:
    """Owner decision 2026-12-21: a clicked path opens wherever it is on this
    machine. The old cwd/repo-only rule dropped scratchpad and home paths
    without a word (13 dead clicks in one morning's log)."""

    def _pane(self, cwd):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        return SimpleNamespace(
            _cwd=str(cwd),
            _log_link_event=MagicMock(),
            _link_notice=MagicMock(),
            openInEditorRequested=MagicMock(),
        )

    def test_file_outside_the_project_opens_in_the_editor(self, tmp_path):
        import agent_takkub.terminal_widget as terminal_mod

        cwd = tmp_path / "proj"
        cwd.mkdir()
        outside = tmp_path / "scratchpad" / "note.txt"
        outside.parent.mkdir()
        outside.write_text("x", encoding="utf-8")
        pane = self._pane(cwd)
        terminal_mod.TerminalWidget._on_open_path(pane, str(outside))
        pane.openInEditorRequested.emit.assert_called_once_with(str(outside))

    def test_home_relative_path_is_expanded(self, tmp_path, monkeypatch):
        from agent_takkub.terminal_widget import _resolve_open_path

        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        f = tmp_path / "AppData" / "note.txt"
        f.parent.mkdir()
        f.write_text("x", encoding="utf-8")
        assert _resolve_open_path("~/AppData/note.txt") == f

    def test_missing_path_tells_the_user_instead_of_doing_nothing(self, tmp_path):
        import agent_takkub.terminal_widget as terminal_mod

        pane = self._pane(tmp_path)
        terminal_mod.TerminalWidget._on_open_path(pane, "/root/on-the-server.txt")
        pane._link_notice.assert_called_once()
        pane.openInEditorRequested.emit.assert_not_called()

    def test_executable_outside_the_project_is_revealed_not_run(self, tmp_path, monkeypatch):
        import agent_takkub.terminal_widget as terminal_mod

        exe = tmp_path / "tool.bat"
        exe.write_text("x", encoding="utf-8")
        opened = []
        monkeypatch.setattr(
            terminal_mod.QDesktopServices,
            "openUrl",
            lambda url: opened.append(url.toLocalFile()) or True,
        )
        pane = self._pane(tmp_path / "proj")
        terminal_mod.TerminalWidget._on_open_path(pane, str(exe))
        assert [Path(p) for p in opened] == [tmp_path]
        pane.openInEditorRequested.emit.assert_not_called()


class TestStripOsc52:
    """M3#14: OSC 52 clipboard-set escapes must be stripped from outbound render
    text; a sequence split across flush batches is held back via `carry`."""

    def _strip(self, text):
        from agent_takkub.terminal_widget import _strip_osc52

        return _strip_osc52(text)

    def test_strips_complete_bel_terminated(self):
        # ESC ] 52 ; c ; <base64> BEL
        seq = "\x1b]52;c;aGVsbG8=\x07"
        cleaned, carry = self._strip(f"before{seq}after")
        assert cleaned == "beforeafter"
        assert carry == ""

    def test_strips_complete_st_terminated(self):
        # ESC ] 52 ; c ; <base64> ESC \  (ST)
        seq = "\x1b]52;c;aGVsbG8=\x1b\\"
        cleaned, carry = self._strip(f"x{seq}y")
        assert cleaned == "xy"
        assert carry == ""

    def test_strips_multiple(self):
        s = "a\x1b]52;c;Zm9v\x07b\x1b]52;p;YmFy\x07c"
        cleaned, carry = self._strip(s)
        assert cleaned == "abc"
        assert carry == ""

    def test_leaves_other_osc_untouched(self):
        # OSC 0 (set title) and OSC 8 (hyperlink) are legitimate — must survive.
        title = "\x1b]0;my title\x07"
        cleaned, carry = self._strip(f"{title}hello")
        assert cleaned == f"{title}hello"
        assert carry == ""

    def test_incomplete_trailing_held_as_carry(self):
        # head of an OSC52 with no terminator yet → cleaned excludes it, carry has it
        cleaned, carry = self._strip("visible\x1b]52;c;aGVsb")
        assert cleaned == "visible"
        assert carry == "\x1b]52;c;aGVsb"

    def test_carry_recombines_and_strips(self):
        # simulate split across two batches: first returns carry, prepend to next
        cleaned1, carry1 = self._strip("out\x1b]52;c;aGVs")
        assert cleaned1 == "out"
        cleaned2, carry2 = self._strip(carry1 + "bG8=\x07done")
        assert cleaned2 == "done"
        assert carry2 == ""

    def test_oversized_partial_not_held(self):
        from agent_takkub.terminal_widget import _OSC52_CARRY_MAX

        big = "\x1b]52;c;" + ("A" * (_OSC52_CARRY_MAX + 10))
        cleaned, carry = self._strip(big)
        # too long to plausibly be mid-sequence → passes through, not held
        assert carry == ""
        assert cleaned == big

    def test_plain_text_unchanged(self):
        cleaned, carry = self._strip("just normal output\nwith newlines\n")
        assert cleaned == "just normal output\nwith newlines\n"
        assert carry == ""


class TestOscColorReplies:
    """OSC 10/11 fg/bg queries (codex's boot-time theme detection) must be
    answered from Python immediately — the xterm.js reply arrives a
    QWebChannel round-trip too late and gets typed into codex's composer as
    literal ']10;rgb:…\\' text."""

    def _replies(self, text, tail=""):
        from agent_takkub.terminal_widget import _osc_color_replies

        return _osc_color_replies(text, tail)

    def test_answers_fg_and_bg_with_theme_colors(self):
        replies, _tail = self._replies("\x1b]10;?\x1b\\\x1b]11;?\x1b\\")
        assert replies == ("\x1b]10;rgb:e6e6/e6e6/e6e6\x1b\\\x1b]11;rgb:0a0a/0a0a/0c0c\x1b\\")

    def test_reply_mirrors_bel_terminator(self):
        replies, _tail = self._replies("\x1b]11;?\x07")
        assert replies == "\x1b]11;rgb:0a0a/0a0a/0c0c\x07"

    def test_query_split_across_chunks_answered_once(self):
        replies1, tail = self._replies("boot noise\x1b]10;?")
        assert replies1 == ""
        replies2, _tail = self._replies("\x1b\\more output", tail)
        assert replies2 == "\x1b]10;rgb:e6e6/e6e6/e6e6\x1b\\"

    def test_query_inside_carried_tail_not_answered_twice(self):
        # A complete BEL query is 7 chars — exactly the carried overlap. The
        # chunk after it must not re-answer the copy sitting in the tail.
        replies1, tail = self._replies("\x1b]10;?\x07")
        assert replies1 == "\x1b]10;rgb:e6e6/e6e6/e6e6\x07"
        replies2, _tail = self._replies("plain output", tail)
        assert replies2 == ""

    def test_set_color_and_other_osc_ignored(self):
        # OSC 10 with an actual color (a SET, not a query) and unrelated OSC
        # sequences must produce no reply.
        replies, _tail = self._replies("\x1b]10;#ffffff\x07\x1b]0;title\x07\x1b]12;?\x07")
        assert replies == ""

    def test_reply_policy_per_provider(self):
        # Only TUIs confirmed to PARSE an OSC color reply get one — codex's
        # crossterm/ratatui types the reply into its composer as literal
        # text (seen live 2026-09-17), unconfirmed TUIs stay safe-default off.
        from agent_takkub.provider_spec import PROVIDER_REGISTRY

        assert PROVIDER_REGISTRY["claude"].handles_osc_color_reply is True
        assert PROVIDER_REGISTRY["gemini"].handles_osc_color_reply is True
        for provider in ("codex", "opencode", "cursor"):
            assert PROVIDER_REGISTRY[provider].handles_osc_color_reply is False

    def test_late_xterm_reply_is_recognized_for_dropping(self):
        from agent_takkub.terminal_widget import _OSC_COLOR_REPLY

        late = "\x1b]10;rgb:e6e6/e6e6/e6e6\x1b\\\x1b]11;rgb:0a0a/0a0a/0c0c\x1b\\"
        assert _OSC_COLOR_REPLY.sub("", late) == ""
        # a real keystroke sharing the batch must survive
        assert _OSC_COLOR_REPLY.sub("", late + "a") == "a"


class TestLinkEventLog1062:
    """A clicked link is one JSON event, and never carries a query string."""

    def test_report_key_is_not_logged(self):
        from agent_takkub.terminal_widget import _loggable_link

        logged = _loggable_link("https://reports.example/abc/r/proj/report.html?k=SECRETKEY#top")
        assert "SECRETKEY" not in logged
        assert logged == "https://reports.example/abc/r/proj/report.html?…"

    def test_userinfo_is_dropped_and_plain_values_kept(self):
        from agent_takkub.terminal_widget import _loggable_link

        assert _loggable_link("https://user:pw@host.example/x") == "https://host.example/x"
        assert _loggable_link("http://127.0.0.1:8123") == "http://127.0.0.1:8123"
        assert _loggable_link(r"C:\work\notes?.txt") == r"C:\work\notes?.txt"

    def test_event_line_is_json(self, tmp_path, monkeypatch):
        import json
        import sys
        from types import SimpleNamespace

        import agent_takkub.config as config_mod
        import agent_takkub.terminal_widget as terminal_mod

        log = tmp_path / "events.log"
        monkeypatch.setattr(config_mod, "EVENTS_LOG", log)
        monkeypatch.setattr(config_mod, "ensure_runtime", lambda: None)
        monkeypatch.setitem(sys.modules, "agent_takkub.orchestrator", None)
        terminal_mod.TerminalWidget._log_link_event(
            SimpleNamespace(), "open_url", "https://h.example/r.html?k=SECRETKEY"
        )
        rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        assert rows[0]["event"] == "open_url"
        assert rows[0]["target"] == "https://h.example/r.html?…"
        assert "SECRETKEY" not in log.read_text(encoding="utf-8")
