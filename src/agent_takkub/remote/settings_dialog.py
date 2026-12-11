"""settings_dialog.py — the 🌐 Remote status-bar chip's settings dialog.

Lives inside `remote/` (delete-to-uninstall, see `__init__.py`'s module
docstring): the chip and its click handler (`status_header.py` /
`user_actions.py`) reach this module only through `importlib.import_module`,
never a static import, so `rm -rf remote/` turns the chip into a silent
no-op instead of an ImportError at cockpit boot.

`RemoteSettingsDialog` never imports `MainWindow` — the caller injects an
`on_apply(config, enable) -> (ok, msg, pairing_url)` callable instead, so
this module stays fully decoupled from the cockpit shell's shape. The
pure helpers (`derive_hostname`, `derive_cloudflared_bin`, `build_config`)
take no Qt import and are tested without a QApplication; only the dialog
class itself touches Qt.

Two providers, three tunnel modes total (addendum, user-confirmed — see
remote-control-plan/P3-addendum-2modes.md):
  * Cloudflare "named" — user has their own domain: pick a cloudflared
               credentials .json, hostname auto-derived from a sibling
               config.yml.
  * Cloudflare "quick" — no domain: cockpit spawns `cloudflared tunnel
               --url http://localhost:9999` itself and scrapes the random
               *.trycloudflare.com URL from stdout (`tunnel.py`'s existing
               `_scan_for_url`, reused via `TunnelConfig.type == "quick"`).
  * ngrok (`TunnelConfig.type == "ngrok"`) — provider chosen instead of
               Cloudflare. "random" scrapes a `*.ngrok-free.app` URL from
               stdout the same way quick-tunnel does; "fixed" uses the
               user's reserved domain (`ngrok_domain`), known upfront. An
               optional authtoken field runs `ngrok config add-authtoken`
               once at Enable time (`_run_ngrok_authtoken`) so the user
               never has to open a terminal — the token itself is never
               persisted to `RemoteConfig`, only handed to that one-shot
               subprocess call.

Third auth factor (addendum 2, user-confirmed): a password the user sets
here at Enable time, hashed via `auth.hash_password` before it ever reaches
`RemoteConfig`/disk — the plaintext lives only in this dialog's QLineEdit
for the duration of the click. It's never embedded in the pairing URL/QR,
so a leaked link alone still can't get in (see `auth.py` + `http_server.py`).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
)

from .. import cockpit_theme
from .._win_console import SUBPROCESS_NO_WINDOW
from .auth import hash_password
from .config import RemoteConfig, TunnelConfig

# Fixed per task spec — the user only ever supplies the credentials .json
# (named mode) or nothing at all (quick mode).
_FIXED_PORT = 9999
_IDLE_EXPIRE_MIN = 240
_LOCKOUT_AFTER_FAILS = 5
# L4: a password reachable with just secret-path + token (it *is* the
# password gate) needs a minimum length so it can't be brute-forced in a
# practical window even under the PBKDF2 + lockout throttling in auth.py.
_MIN_PASSWORD_LENGTH = 8

_CLOUDFLARED_BIN_NAMES = ("cloudflared.exe", "cloudflared")

_CONTROL_WARNING = (
    "⚠ Control mode lets a paired phone send commands to Lead — anyone with\n"
    "the pairing URL can act as you. Only use it on a trusted device/network."
)
_PAIRING_WARNING = "⚠ Don't share this URL — it's the key to this machine."
_QUICK_TUNNEL_NOTE = (
    "Quick tunnel: cockpit runs cloudflared itself and gets a random\n"
    "*.trycloudflare.com address — no domain or credentials file needed."
)
_NGROK_NOTE = (
    "ngrok: cockpit runs `ngrok http 9999` itself. Leave the authtoken\n"
    "blank if this machine already has one set (`ngrok config\n"
    "add-authtoken ...`) — otherwise paste it here and it's applied\n"
    "automatically when you click Enable."
)


def derive_hostname(credentials_json: str) -> str | None:
    """Best-effort: peek at a `config.yml` sitting next to the user's
    cloudflared credentials file and pull the first `ingress[].hostname`
    out of it, so Public URL can be prefilled instead of copy-pasted by
    hand. Returns None on anything but a clean match — a malformed or
    missing sibling file just means "no auto-fill", never an error."""
    if not credentials_json:
        return None
    sibling = Path(credentials_json).parent / "config.yml"
    if not sibling.is_file():
        return None
    try:
        data = yaml.safe_load(sibling.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    ingress = data.get("ingress")
    if not isinstance(ingress, list):
        return None
    for entry in ingress:
        if isinstance(entry, dict) and entry.get("hostname"):
            return str(entry["hostname"])
    return None


def derive_cloudflared_bin(credentials_json: str) -> str | None:
    """Best-effort: look for a cloudflared executable sitting next to the
    user's credentials file — a common setup is a tunnel repo folder
    holding both — so Enable uses it instead of downloading another copy
    when cloudflared isn't on PATH. Returns None when nothing is found."""
    if not credentials_json:
        return None
    folder = Path(credentials_json).parent
    for name in _CLOUDFLARED_BIN_NAMES:
        candidate = folder / name
        if candidate.is_file():
            return str(candidate)
    return None


def build_config(
    *,
    tunnel_type: str,
    credentials_json: str,
    public_url: str,
    cloudflared_bin: str,
    mode: str,
    password_hash: str,
    url_mode: str = "random",
    ngrok_domain: str = "",
    ngrok_bin: str = "",
    secret_path: str = "",
    token: str = "",
    idle_expire_min: int = _IDLE_EXPIRE_MIN,
    url_only_auth: bool = False,
) -> RemoteConfig:
    """Assemble a `RemoteConfig` from the dialog's inputs plus the fixed
    "middle of the road" defaults from task spec §2 — the user never has
    to see or tune these. `password_hash` must already be hashed (see
    `auth.hash_password`) — this function never sees the plaintext.
    `url_mode`/`ngrok_domain`/`ngrok_bin` are only meaningful for
    `tunnel_type == "ngrok"` — ignored (kept at their defaults) by the
    Cloudflare modes.

    #252/#260: `secret_path`/`token` default to "" (mint fresh, same as
    always — every existing caller/test that omits them keeps that behavior
    for a brand-new setup). The dialog passes an existing pairing identity
    through only while it still exists in `current`: an idle auto-suspend
    preserves it so the next cockpit launch can reconnect without a re-scan,
    while an explicit Disable revokes it before a later Enable reaches here.

    Deliberately not rotated merely because the tunnel identity changes (new
    domain/provider/mode): the secret_path/token pair authenticates a
    session against *this server*, independent of which transport carries
    the request, and the old pairing link already stops resolving the
    moment `public_url` changes — forcing a rotate on top of that adds
    friction with no security upside. Manual Disable is the explicit
    revocation boundary; unrelated field changes are not.
    """
    return RemoteConfig(
        enabled=False,  # caller flips this on only after a successful start
        mode=mode,
        bind_port=_FIXED_PORT,
        public_url=public_url.strip(),
        secret_path=secret_path.strip(),
        token=token.strip(),
        tunnel=TunnelConfig(
            type=tunnel_type,
            credentials_json=credentials_json.strip(),
            cloudflared_bin=cloudflared_bin.strip(),
            url_mode=url_mode,
            ngrok_domain=ngrok_domain.strip(),
            ngrok_bin=ngrok_bin.strip(),
        ),
        auto_start_tunnel=True,
        idle_expire_min=idle_expire_min,
        lockout_after_fails=_LOCKOUT_AFTER_FAILS,
        password_hash=password_hash,
        url_only_auth=url_only_auth,
    )


def _run_ngrok_authtoken(token: str) -> tuple[bool, str]:
    """Best-effort ``ngrok config add-authtoken <token>`` so the user never
    has to open a terminal to set it up. Returns (ok, message) — a failure
    here is surfaced via `QMessageBox`, never a crash. Not called at all
    when the authtoken field is left blank (ngrok already configured on
    this machine, or the user is relying on an env-var-based setup)."""
    try:
        result = subprocess.run(
            ["ngrok", "config", "add-authtoken", token],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=SUBPROCESS_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc).replace(token, "[redacted]")
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "").strip()
        return False, message.replace(token, "[redacted]")
    return True, ""


class RemoteSettingsDialog(cockpit_theme.CockpitDialog):
    """🌐 Remote chip's dialog: pick a tunnel mode, flip Enable/Disable.

    2026-09-08 design review: used to inherit plain ``QDialog`` — never
    picked up the app's theme (see `cockpit_theme.CockpitDialog`), the root
    cause of the "pitch black inputs on a light frame" finding.

    `on_apply` does the actual live start/stop (owned by MainWindow, which
    holds the `_remote` handle) — this dialog only collects input and
    displays whatever `on_apply` reports back.
    """

    def __init__(
        self,
        parent,
        *,
        is_live: bool,
        current: RemoteConfig,
        on_apply,
        on_logout_all=None,
        on_stop_tunnel=None,
    ) -> None:
        super().__init__(parent)
        self._on_apply = on_apply
        self._on_logout_all = on_logout_all
        # #197 item 5: optional — a stand-in role/older caller that doesn't
        # pass it just doesn't get the button, never a crash.
        self._on_stop_tunnel = on_stop_tunnel
        self._is_live = is_live
        # #252/#260: an idle auto-suspend leaves this identity intact, but a
        # successful manual Disable clears it below. That makes the lifecycle
        # distinction explicit even when the user disables and re-enables
        # without closing this dialog.
        self._current = current
        self.setWindowTitle("🌐 Remote Control")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)

        intro = QLabel("Control this cockpit's Lead from your phone over a tunnel.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        # ── provider: Cloudflare vs ngrok ─────────────────────────────────
        provider_row = QHBoxLayout()
        self._provider_cloudflare = QRadioButton("Cloudflare")
        self._provider_ngrok = QRadioButton("ngrok")
        self._provider_group = QButtonGroup(self)
        self._provider_group.addButton(self._provider_cloudflare)
        self._provider_group.addButton(self._provider_ngrok)
        is_ngrok_provider = current.tunnel.type == "ngrok"
        (self._provider_ngrok if is_ngrok_provider else self._provider_cloudflare).setChecked(True)
        provider_row.addWidget(self._provider_cloudflare)
        provider_row.addWidget(self._provider_ngrok)
        layout.addLayout(provider_row)
        self._provider_cloudflare.toggled.connect(self._refresh_visibility)

        # ── Cloudflare tunnel mode: named (custom domain) vs quick (none) ─
        tunnel_mode_row = QHBoxLayout()
        self._tunnel_named = QRadioButton("Named tunnel (I have a domain)")
        self._tunnel_quick = QRadioButton("Quick tunnel (no domain)")
        self._tunnel_group = QButtonGroup(self)
        self._tunnel_group.addButton(self._tunnel_named)
        self._tunnel_group.addButton(self._tunnel_quick)
        is_quick = current.tunnel.type == "quick"
        (self._tunnel_quick if is_quick else self._tunnel_named).setChecked(True)
        tunnel_mode_row.addWidget(self._tunnel_named)
        tunnel_mode_row.addWidget(self._tunnel_quick)
        layout.addLayout(tunnel_mode_row)
        self._tunnel_named.toggled.connect(self._refresh_visibility)

        self._form = QFormLayout()
        layout.addLayout(self._form)

        self._cred_row = QHBoxLayout()
        self._cred_edit = QLineEdit(current.tunnel.credentials_json)
        self._cred_edit.setReadOnly(True)
        self._cred_edit.setPlaceholderText("required for named tunnel — credentials .json")
        self._browse_btn = QPushButton("Browse…")
        self._browse_btn.clicked.connect(self._on_browse_credentials)
        self._cred_row.addWidget(self._cred_edit, 1)
        self._cred_row.addWidget(self._browse_btn, 0)
        self._form.addRow("Credentials .json:", self._cred_row)

        self._public_url_edit = QLineEdit(current.public_url)
        self._public_url_edit.setPlaceholderText("https://your-tunnel-hostname.example.com")
        self._form.addRow("Public URL:", self._public_url_edit)

        self._quick_note = QLabel(_QUICK_TUNNEL_NOTE)
        self._quick_note.setWordWrap(True)
        self._quick_note.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED};")
        layout.addWidget(self._quick_note)

        # No cloudflared path field: both Cloudflare modes find the binary
        # themselves at Enable (`_ensure_cloudflared`) and download the
        # official release into DATA_HOME/bin when there is none (#710).

        # ── ngrok provider fields ─────────────────────────────────────────
        self._ngrok_token_edit = QLineEdit()
        self._ngrok_token_edit.setPlaceholderText(
            "optional — blank if already set (`ngrok config add-authtoken`)"
        )
        self._form.addRow("ngrok authtoken:", self._ngrok_token_edit)

        self._ngrok_url_mode_row = QHBoxLayout()
        self._ngrok_random = QRadioButton("Random")
        self._ngrok_fixed = QRadioButton("Fixed")
        self._ngrok_url_mode_group = QButtonGroup(self)
        self._ngrok_url_mode_group.addButton(self._ngrok_random)
        self._ngrok_url_mode_group.addButton(self._ngrok_fixed)
        (
            self._ngrok_fixed if current.tunnel.url_mode == "fixed" else self._ngrok_random
        ).setChecked(True)
        self._ngrok_url_mode_row.addWidget(self._ngrok_random)
        self._ngrok_url_mode_row.addWidget(self._ngrok_fixed)
        self._form.addRow("ngrok URL:", self._ngrok_url_mode_row)
        self._ngrok_fixed.toggled.connect(self._refresh_visibility)

        self._ngrok_domain_edit = QLineEdit(current.tunnel.ngrok_domain)
        self._ngrok_domain_edit.setPlaceholderText("e.g. takkub.ngrok-free.app")
        self._form.addRow("ngrok domain:", self._ngrok_domain_edit)

        self._ngrok_bin_row = QHBoxLayout()
        self._ngrok_bin_edit = QLineEdit(current.tunnel.ngrok_bin)
        self._ngrok_bin_edit.setPlaceholderText("blank = auto-detect (PATH or Browse…)")
        self._ngrok_bin_browse_btn = QPushButton("Browse…")
        self._ngrok_bin_browse_btn.clicked.connect(self._on_browse_ngrok_bin)
        self._ngrok_bin_row.addWidget(self._ngrok_bin_edit, 1)
        self._ngrok_bin_row.addWidget(self._ngrok_bin_browse_btn, 0)
        self._form.addRow("ngrok executable:", self._ngrok_bin_row)

        self._ngrok_note = QLabel(_NGROK_NOTE)
        self._ngrok_note.setWordWrap(True)
        self._ngrok_note.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED};")
        layout.addWidget(self._ngrok_note)

        port_label = QLabel(str(_FIXED_PORT))
        port_label.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED};")
        self._form.addRow("Port (fixed):", port_label)

        access_row = QHBoxLayout()
        self._access_view = QRadioButton("View (read-only, safe)")
        self._access_control = QRadioButton("Control (Lead commands)")
        self._access_group = QButtonGroup(self)
        self._access_group.addButton(self._access_view)
        self._access_group.addButton(self._access_control)
        (self._access_control if current.mode == "control" else self._access_view).setChecked(True)
        access_row.addWidget(self._access_view)
        access_row.addWidget(self._access_control)
        self._form.addRow("Access mode:", access_row)

        self._access_warning = QLabel(_CONTROL_WARNING)
        self._access_warning.setWordWrap(True)
        self._access_warning.setStyleSheet(f"color:{cockpit_theme.STATE_WARN_ALT};")
        self._access_warning.setVisible(current.mode == "control")
        layout.addWidget(self._access_warning)
        self._access_control.toggled.connect(self._access_warning.setVisible)

        # Third auth factor (addendum 2): required every time Enable is
        # clicked — only the hash is ever kept (see build_config/_on_toggle),
        # so there's no plaintext to prefill even when re-opening this dialog
        # while already live.
        pw_row = QHBoxLayout()
        self._password_edit = QLineEdit()
        self._password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._password_edit.setPlaceholderText(
            f"required, min {_MIN_PASSWORD_LENGTH} chars — asked again on every Enable"
        )
        self._password_show_btn = QPushButton("👁")
        self._password_show_btn.setCheckable(True)
        self._password_show_btn.setFixedWidth(32)
        self._password_show_btn.toggled.connect(self._on_password_show_toggled)
        pw_row.addWidget(self._password_edit, 1)
        pw_row.addWidget(self._password_show_btn, 0)
        self._form.addRow("Password:", pw_row)

        password_note = QLabel(
            "Only the hash is ever stored — never in the pairing URL/QR, so a\n"
            "leaked link alone still can't get in without this password."
        )
        password_note.setWordWrap(True)
        password_note.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED};")
        layout.addWidget(password_note)

        # #252 item 3: was hardcoded to 240 with no UI knob — now a real
        # setting. 0 = auto-expire off (`AuthGate.idle_expired()` already
        # treats `idle_expire_min <= 0` as "never expire").
        self._idle_expire_spin = QSpinBox()
        self._idle_expire_spin.setRange(0, 1440)
        self._idle_expire_spin.setSuffix(" min")
        self._idle_expire_spin.setSpecialValueText("off (never auto-suspend)")
        self._idle_expire_spin.setValue(current.idle_expire_min)
        self._form.addRow("Idle auto-suspend after:", self._idle_expire_spin)

        # URL-only access (user request 2026-08-30): open the plain link on the
        # phone, no `#token=` fragment, no pairing screen. Password stays
        # mandatory, so the gate is secret-path + password instead of
        # secret-path + token + password.
        self._url_only_check = QCheckBox(
            "URL-only access — plain link, no #token= (password still required)"
        )
        self._url_only_check.setChecked(bool(getattr(current, "url_only_auth", False)))
        self._url_only_check.setToolTip(
            "The phone just opens https://host/<secret>/ and goes straight to the "
            "password prompt. Anyone holding the link + password can get in — keep "
            "the link private. Off = the link carries a per-pairing token as well."
        )
        self._form.addRow("", self._url_only_check)

        pairing_policy_note = QLabel(
            "Idle auto-suspend keeps this pairing link, so the phone can reconnect after "
            "the next cockpit launch. Disable & revoke pairing permanently invalidates "
            "the link; enabling again creates a new one that phones must re-scan."
        )
        pairing_policy_note.setWordWrap(True)
        layout.addWidget(pairing_policy_note)

        # #196 requirement 4: a way to kill every phone's session without
        # waiting for its idle-expire window — e.g. a phone was lost/stolen,
        # or the user just wants a clean slate. Always available (not gated
        # on `is_live`) since a stale session file can outlive the server
        # that minted it.
        logout_row = QHBoxLayout()
        self._logout_all_btn = QPushButton("Log out all devices")
        self._logout_all_btn.clicked.connect(self._on_logout_all_clicked)
        logout_row.addWidget(self._logout_all_btn)
        logout_row.addStretch(1)
        layout.addLayout(logout_row)

        defaults_note = QLabel("Preset: lockout after 5 fails · tunnel auto-start.")
        defaults_note.setWordWrap(True)
        defaults_note.setStyleSheet(f"color:{cockpit_theme.TEXT_MUTED};")
        layout.addWidget(defaults_note)

        self._toggle_btn = QPushButton()
        self._toggle_btn.clicked.connect(self._on_toggle)
        layout.addWidget(self._toggle_btn)

        # #197 item 5: kill just the tunnel subprocess (server/notifier stay
        # up) — for a misbehaving tunnel, or going loopback-only on demand
        # without a full Disable+Enable round trip. Only shown while live.
        self._stop_tunnel_btn = QPushButton("⏹ Stop tunnel only")
        self._stop_tunnel_btn.clicked.connect(self._on_stop_tunnel_clicked)
        self._stop_tunnel_btn.setVisible(is_live and self._on_stop_tunnel is not None)
        layout.addWidget(self._stop_tunnel_btn)

        self._pairing_label = QLabel(_PAIRING_WARNING)
        self._pairing_label.setWordWrap(True)
        self._pairing_label.setStyleSheet(f"color:{cockpit_theme.STATE_WARN_ALT};")
        self._pairing_edit = QLineEdit()
        self._pairing_edit.setReadOnly(True)
        self._copy_btn = QPushButton("📋 Copy")
        self._copy_btn.clicked.connect(self._on_copy)
        pairing_row = QHBoxLayout()
        pairing_row.addWidget(self._pairing_edit, 1)
        pairing_row.addWidget(self._copy_btn, 0)
        layout.addWidget(self._pairing_label)
        layout.addLayout(pairing_row)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

        self._refresh_visibility()
        self._render_state(pairing_url=current.pairing_url() if is_live else "")

    # ── HTML front (TAKKUB_WEB_DIALOGS) ───────────────────────────────
    # This Qt dialog stays the *model*: it is built exactly as before (never
    # shown while the web front is up), the page's values are written into its
    # widgets and its own handlers (`_on_toggle`, `_on_browse_*`,
    # `_on_logout_all_clicked`, `_on_stop_tunnel_clicked`, `_on_copy`) run, then
    # the page is refreshed from the widgets. One copy of the logic; any failure
    # to load the page shows this Qt dialog instead. Modeless like the original.
    _web = None

    def show(self) -> None:
        if self._open_web():
            return
        super().show()

    def raise_(self) -> None:
        if self._web is not None:
            self._web.raise_()
        else:
            super().raise_()

    def activateWindow(self) -> None:
        if self._web is not None:
            self._web.activateWindow()
        else:
            super().activateWindow()

    def _open_web(self) -> bool:
        from .. import dialog_web

        if self._web is not None:
            return True
        if not dialog_web.enabled():
            return False
        try:
            schema, _vals = self._web_schema()
            dlg = dialog_web.WebDialog(self.parentWidget(), schema, on_action=self._web_action)
            dlg.finished.connect(lambda _c, d=dlg: self._web_closed(d))
            self._web = dlg
            dlg.open_nonblocking(self.parentWidget())
        except Exception:
            self._web = None
            return False
        return True

    def _web_closed(self, dlg) -> None:
        self._web = None
        failed = bool(getattr(dlg, "failed", False))
        dlg.deleteLater()
        if failed:  # page could not load / renderer died: the Qt dialog it is
            QDialog.show(self)
        else:
            self.accept()  # same as the Qt Close button (caller's finished handler)

    def _web_values(self) -> dict:
        return {
            "provider": "ngrok" if self._provider_ngrok.isChecked() else "cloudflare",
            "tunnel": "named" if self._tunnel_named.isChecked() else "quick",
            "cred": self._cred_edit.text(),
            "public_url": self._public_url_edit.text(),
            "ngrok_token": self._ngrok_token_edit.text(),
            "ngrok_url": "fixed" if self._ngrok_fixed.isChecked() else "random",
            "ngrok_domain": self._ngrok_domain_edit.text(),
            "ngrok_bin": self._ngrok_bin_edit.text(),
            "access": "control" if self._access_control.isChecked() else "view",
            "password": self._password_edit.text(),
            "show_pw": False,
            "idle": str(self._idle_expire_spin.value()),
            "url_only": self._url_only_check.isChecked(),
            "pairing_url": self._pairing_edit.text(),
        }

    def _web_schema(self) -> tuple[dict, dict]:
        v = self._web_values()
        live = self._is_live
        cf = [["provider", "cloudflare"]]
        named = [["provider", "cloudflare"], ["tunnel", "named"]]
        ng = [["provider", "ngrok"]]
        blocks: list[dict] = [
            {"type": "text", "text": "Control this cockpit's Lead from your phone over a tunnel."},
            {
                "type": "segmented",
                "id": "provider",
                "label": "Provider",
                "value": v["provider"],
                "disabled": live,
                "options": [["cloudflare", "Cloudflare"], ["ngrok", "ngrok"]],
            },
            {
                "type": "segmented",
                "id": "tunnel",
                "label": "Cloudflare tunnel",
                "value": v["tunnel"],
                "disabled": live,
                "when": cf,
                "options": [
                    ["named", "Named tunnel (I have a domain)"],
                    ["quick", "Quick tunnel (no domain)"],
                ],
            },
            {
                "type": "field",
                "id": "cred",
                "label": "Credentials .json",
                "value": v["cred"],
                "placeholder": "required for named tunnel — credentials .json",
                "readonly": True,
                "mono": True,
                "browse": "browse_cred",
                "disabled": live,
                "when": named,
            },
            {
                "type": "field",
                "id": "public_url",
                "label": "Public URL",
                "value": v["public_url"],
                "placeholder": "https://your-tunnel-hostname.example.com",
                "disabled": live,
                "when": named,
            },
            {
                "type": "text",
                "text": _QUICK_TUNNEL_NOTE.replace("\n", " "),
                "tone": "mute",
                "when": [["provider", "cloudflare"], ["tunnel", "quick"]],
            },
            {
                "type": "field",
                "id": "ngrok_token",
                "label": "ngrok authtoken",
                "value": v["ngrok_token"],
                "placeholder": "optional — blank if already set (`ngrok config add-authtoken`)",
                "password": True,
                "disabled": live,
                "when": ng,
            },
            {
                "type": "segmented",
                "id": "ngrok_url",
                "label": "ngrok URL",
                "value": v["ngrok_url"],
                "disabled": live,
                "when": ng,
                "options": [["random", "Random"], ["fixed", "Fixed"]],
            },
            {
                "type": "field",
                "id": "ngrok_domain",
                "label": "ngrok domain",
                "value": v["ngrok_domain"],
                "placeholder": "e.g. takkub.ngrok-free.app",
                "disabled": live,
                "when": [["provider", "ngrok"], ["ngrok_url", "fixed"]],
            },
            {
                "type": "field",
                "id": "ngrok_bin",
                "label": "ngrok executable",
                "value": v["ngrok_bin"],
                "placeholder": "blank = auto-detect (PATH or Browse…)",
                "mono": True,
                "browse": "browse_ngrok",
                "disabled": live,
                "when": ng,
            },
            {"type": "text", "text": _NGROK_NOTE.replace("\n", " "), "tone": "mute", "when": ng},
            {
                "type": "segmented",
                "id": "access",
                "label": "Access mode",
                "value": v["access"],
                "disabled": live,
                "options": [
                    ["view", "View (read-only, safe)"],
                    ["control", "Control (Lead commands)"],
                ],
            },
            {
                "type": "text",
                "text": _CONTROL_WARNING.replace("\n", " "),
                "tone": "warn",
                "when": [["access", "control"]],
            },
            {
                "type": "field",
                "id": "password",
                "label": "Password",
                "value": v["password"],
                "placeholder": f"required, min {_MIN_PASSWORD_LENGTH} chars — asked again on every Enable",
                "password": True,
                "reveal": "show_pw",
                "disabled": live,
                "hint": "Only the hash is ever stored — never in the pairing URL/QR, so a leaked "
                "link alone still can't get in without this password.",
            },
            {
                "type": "check",
                "id": "show_pw",
                "label": "Show password",
                "value": False,
                "disabled": live,
            },
            {
                "type": "field",
                "id": "idle",
                "label": "Idle auto-suspend after (min — 0 = never)",
                "value": v["idle"],
                "number": True,
                "disabled": live,
            },
            {
                "type": "check",
                "id": "url_only",
                "label": "URL-only access — plain link, no #token= (password still required)",
                "value": v["url_only"],
                "disabled": live,
                "hint": "The phone just opens https://host/<secret>/ and goes straight to the "
                "password prompt. Anyone holding the link + password can get in — keep the link "
                "private. Off = the link carries a per-pairing token as well.",
            },
            {
                "type": "text",
                "tone": "mute",
                "text": "Idle auto-suspend keeps this pairing link, so the phone can reconnect after "
                "the next cockpit launch. Disable & revoke pairing permanently invalidates "
                "the link; enabling again creates a new one that phones must re-scan.",
            },
        ]
        actions = [
            {
                "id": "toggle",
                "text": "Disable & revoke pairing" if live else "Enable",
                "kind": "danger" if live else "primary",
            },
            {"id": "logout", "text": "Log out all devices", "kind": "ghost"},
        ]
        if live and self._on_stop_tunnel is not None:
            actions.insert(1, {"id": "stop_tunnel", "text": "Stop tunnel only", "icon": "x"})
        blocks.append({"type": "actions", "items": actions})
        blocks.append(
            {
                "type": "text",
                "tone": "mute",
                "text": "Port (fixed): 9999 · Preset: lockout after 5 fails · tunnel auto-start.",
            }
        )
        if v["pairing_url"]:
            blocks.append({"type": "text", "text": _PAIRING_WARNING, "tone": "warn"})
            blocks.append(
                {
                    "type": "field",
                    "id": "pairing_url",
                    "label": "Pairing URL",
                    "value": v["pairing_url"],
                    "readonly": True,
                    "mono": True,
                }
            )
            blocks.append(
                {"type": "actions", "items": [{"id": "copy", "text": "Copy", "icon": "copy"}]}
            )
        schema = {
            "title": "Remote Control",
            "icon": "globe",
            "width": 580,
            "blocks": blocks,
            "buttons": [{"id": "close", "text": "Close", "kind": "primary"}],
            "default": "close",
            "cancel": "close",
        }
        return schema, v

    def _web_sync_to_model(self, v: dict) -> None:
        """Page values -> the model widgets the original handlers read."""
        (
            self._provider_ngrok if v.get("provider") == "ngrok" else self._provider_cloudflare
        ).setChecked(True)
        (self._tunnel_quick if v.get("tunnel") == "quick" else self._tunnel_named).setChecked(True)
        self._cred_edit.setText(str(v.get("cred", "")))
        self._public_url_edit.setText(str(v.get("public_url", "")))
        self._ngrok_token_edit.setText(str(v.get("ngrok_token", "")))
        (self._ngrok_fixed if v.get("ngrok_url") == "fixed" else self._ngrok_random).setChecked(
            True
        )
        self._ngrok_domain_edit.setText(str(v.get("ngrok_domain", "")))
        self._ngrok_bin_edit.setText(str(v.get("ngrok_bin", "")))
        (self._access_control if v.get("access") == "control" else self._access_view).setChecked(
            True
        )
        self._password_edit.setText(str(v.get("password", "")))
        try:
            self._idle_expire_spin.setValue(int(str(v.get("idle", "")).strip()))
        except ValueError:
            pass  # a half-typed number keeps the spinbox's last value
        self._url_only_check.setChecked(bool(v.get("url_only")))

    def _web_action(self, dlg, name: str, args: dict) -> None:
        self._web_sync_to_model(args.get("values") or {})
        handler = {
            "browse_cred": self._on_browse_credentials,
            "browse_ngrok": self._on_browse_ngrok_bin,
            "toggle": self._on_toggle,
            "logout": self._on_logout_all_clicked,
            "stop_tunnel": self._on_stop_tunnel_clicked,
            "copy": self._on_copy,
        }.get(name)
        if handler is not None:
            handler()
        schema, vals = self._web_schema()
        dlg.update_schema({"blocks": schema["blocks"], "values": vals})

    # ──────────────────────────────────────────────────────────────
    def _refresh_visibility(self, *_args) -> None:
        """Single source of truth for which rows are shown, driven by two
        independent choices: provider (Cloudflare vs ngrok) and, within
        Cloudflare, tunnel mode (Named vs Quick). Connected to every radio
        button whose state affects visibility, so it also runs as a plain
        no-arg call from `__init__` — `*_args` absorbs whichever `toggled`
        signal triggered it (bool) without caring about the value."""
        is_cloudflare = self._provider_cloudflare.isChecked()
        is_named = self._tunnel_named.isChecked()
        self._tunnel_named.setVisible(is_cloudflare)
        self._tunnel_quick.setVisible(is_cloudflare)
        self._form.setRowVisible(self._cred_row, is_cloudflare and is_named)
        self._form.setRowVisible(self._public_url_edit, is_cloudflare and is_named)
        self._quick_note.setVisible(is_cloudflare and not is_named)

        is_ngrok = not is_cloudflare
        is_fixed = self._ngrok_fixed.isChecked()
        self._form.setRowVisible(self._ngrok_token_edit, is_ngrok)
        self._form.setRowVisible(self._ngrok_url_mode_row, is_ngrok)
        self._form.setRowVisible(self._ngrok_domain_edit, is_ngrok and is_fixed)
        self._form.setRowVisible(self._ngrok_bin_row, is_ngrok)
        self._ngrok_note.setVisible(is_ngrok)

    def _on_stop_tunnel_clicked(self) -> None:
        if self._on_stop_tunnel is None:
            return
        self._on_stop_tunnel()
        self._stop_tunnel_btn.setEnabled(False)
        QMessageBox.information(
            self,
            "หยุด tunnel แล้ว",
            "หยุด process ของ tunnel แล้ว remote server ยังทำงานเฉพาะ loopback — "
            "กด Disable เพื่อปิด remote control ทั้งหมด "
            "หรือเปิดหน้าต่างนี้ใหม่หลัง Enable เพื่อเริ่ม tunnel ใหม่",
        )

    def _render_state(self, *, pairing_url: str) -> None:
        self._toggle_btn.setText("Disable & revoke pairing" if self._is_live else "Enable")
        self._stop_tunnel_btn.setVisible(self._is_live and self._on_stop_tunnel is not None)
        self._stop_tunnel_btn.setEnabled(True)
        editable = not self._is_live
        for w in (
            self._provider_cloudflare,
            self._provider_ngrok,
            self._tunnel_named,
            self._tunnel_quick,
            self._browse_btn,
            self._public_url_edit,
            self._ngrok_token_edit,
            self._ngrok_random,
            self._ngrok_fixed,
            self._ngrok_domain_edit,
            self._ngrok_bin_edit,
            self._ngrok_bin_browse_btn,
            self._access_view,
            self._access_control,
            self._password_edit,
            self._password_show_btn,
            self._idle_expire_spin,
        ):
            w.setEnabled(editable)
        if editable:
            # No plaintext survives a disable — always start blank so a
            # re-enable can't accidentally reuse a stale value on screen.
            self._password_edit.clear()
            self._ngrok_token_edit.clear()

        self._pairing_edit.setText(pairing_url)
        show_pairing = bool(pairing_url)
        self._pairing_label.setVisible(show_pairing)
        self._pairing_edit.setVisible(show_pairing)
        self._copy_btn.setVisible(show_pairing)

    def _on_logout_all_clicked(self) -> None:
        if self._on_logout_all is not None:
            self._on_logout_all()
        QMessageBox.information(
            self,
            "ออกจากระบบแล้ว",
            "ล้าง session ของทุกอุปกรณ์แล้ว — โทรศัพท์ทุกเครื่องต้องใส่รหัสผ่านใหม่",
        )

    def _on_password_show_toggled(self, checked: bool) -> None:
        self._password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _on_browse_credentials(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select cloudflared credentials JSON", "", "JSON files (*.json)"
        )
        if not path:
            return
        self._cred_edit.setText(path)
        if not self._public_url_edit.text().strip():
            hostname = derive_hostname(path)
            if hostname:
                self._public_url_edit.setText(f"https://{hostname}")

    def _on_browse_ngrok_bin(self) -> None:
        # No filter — a Mac ngrok binary has no `.exe` extension a filter
        # could match on.
        path, _ = QFileDialog.getOpenFileName(self, "Select ngrok executable")
        if path:
            self._ngrok_bin_edit.setText(path)

    def _on_copy(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._pairing_edit.text())

    def _on_toggle(self) -> None:
        if self._is_live:
            ok, msg, _pairing_url = self._on_apply(None, False)
            if not ok:
                QMessageBox.critical(self, "ปิดไม่สำเร็จ", msg or "ไม่ทราบสาเหตุ")
                return
            # #260: keep the dialog's in-memory config consistent with the
            # persisted revocation performed by `_apply_remote_config`.
            # Otherwise Disable -> Enable in this same dialog could resurrect
            # the old lost-phone pairing even though a newly opened dialog is
            # safe because it reloads the blank identity from disk.
            self._current.secret_path = ""
            self._current.token = ""
            self._is_live = False
            self._render_state(pairing_url="")
            return

        password = self._password_edit.text()
        if self._provider_cloudflare.isChecked():
            result = self._collect_cloudflare_fields()
        else:
            result = self._collect_ngrok_fields()
        if result is None:
            return
        (
            tunnel_type,
            credentials_json,
            public_url,
            cloudflared_bin,
            url_mode,
            ngrok_domain,
            ngrok_bin,
        ) = result

        if len(password) < _MIN_PASSWORD_LENGTH:
            QMessageBox.warning(
                self,
                "รหัสผ่านสั้นเกินไป",
                f"ตั้งรหัสผ่านอย่างน้อย {_MIN_PASSWORD_LENGTH} ตัวอักษร — เป็นด่านสุดท้ายถ้า pairing URL หลุด",
            )
            return

        mode = "control" if self._access_control.isChecked() else "view"
        # #252/#260: reuse is valid only when an identity still exists — the
        # idle watchdog preserves it, while manual Disable clears it both on
        # disk and in this dialog. Blank values make `_start()` mint a fresh
        # pairing for the next explicit Enable.
        config = build_config(
            tunnel_type=tunnel_type,
            credentials_json=credentials_json,
            public_url=public_url,
            cloudflared_bin=cloudflared_bin,
            mode=mode,
            password_hash=hash_password(password),
            url_mode=url_mode,
            ngrok_domain=ngrok_domain,
            ngrok_bin=ngrok_bin,
            secret_path=self._current.secret_path,
            token=self._current.token,
            idle_expire_min=self._idle_expire_spin.value(),
            url_only_auth=self._url_only_check.isChecked(),
        )
        ok, msg, pairing_url = self._on_apply(config, True)
        if not ok:
            QMessageBox.critical(self, "เปิดไม่สำเร็จ", msg or "ไม่ทราบสาเหตุ")
            return
        self._is_live = True
        self._render_state(pairing_url=pairing_url)
        if msg:
            # #193: non-fatal diagnostics (port fallback, stale ingress
            # hostname, failed reachability probe) — remote DID come up
            # (pairing_url is already showing), this is a heads-up, not a
            # reason to treat Enable as failed.
            QMessageBox.warning(self, "เปิด remote แล้ว — มีข้อควรทราบ", msg)

    def _collect_cloudflare_fields(self) -> tuple[str, str, str, str, str, str, str] | None:
        """Validate + gather the Cloudflare-provider fields for `_on_toggle`.
        Returns None (having already shown the warning) on a validation
        failure — same contract as `_collect_ngrok_fields`."""
        is_named = self._tunnel_named.isChecked()
        tunnel_type = "cloudflared" if is_named else "quick"
        credentials_json = self._cred_edit.text().strip()
        public_url = self._public_url_edit.text().strip()

        if is_named and not credentials_json:
            QMessageBox.warning(
                self, "ยังไม่มี credentials", "เลือกไฟล์ credentials .json ของ cloudflared ก่อน"
            )
            return None
        if is_named and not public_url:
            QMessageBox.warning(
                self,
                "ยังไม่มี Public URL",
                "กรอก Public URL ของ tunnel (เช่น https://your-domain.com)",
            )
            return None

        # #710: neither mode asks for a cloudflared path — a machine with no
        # cloudflared anywhere gets the official binary fetched into
        # DATA_HOME/bin here, instead of failing at Enable with "the tunnel
        # couldn't start" and a manual install chase.
        cloudflared_bin = self._ensure_cloudflared(
            self._preferred_cloudflared_bin(credentials_json if is_named else "")
        )
        if cloudflared_bin is None:
            return None
        return (
            tunnel_type,
            credentials_json if is_named else "",
            public_url if is_named else "",
            cloudflared_bin,
            "random",
            "",
            "",
        )

    def _preferred_cloudflared_bin(self, credentials_json: str) -> str:
        """A cloudflared the user already has that `resolve_cloudflared`
        would not find on its own: the path saved by an earlier Enable (kept
        only while it still exists — there is no field left to fix a stale
        one), else a binary sitting next to the named-tunnel credentials."""
        saved = self._current.tunnel.cloudflared_bin
        if saved and Path(saved).is_file():
            return saved
        return derive_cloudflared_bin(credentials_json) or ""

    def _ensure_cloudflared(self, explicit: str) -> str | None:
        """#710: the cloudflared path the tunnel will run, downloading the
        official release into DATA_HOME/bin when nothing is installed.
        Returns None (after telling the user) when it cannot be provided.
        The download runs on a plain worker thread and this dialog polls it
        with a QTimer — never a QThread parented to this dialog (#688)."""
        import threading

        from PyQt6.QtCore import QLocale, QTimer
        from PyQt6.QtWidgets import QProgressDialog

        from . import cloudflared_install

        try:
            found = cloudflared_install.resolve_cloudflared(explicit)
        except Exception:
            found = None
        if found:
            return found

        progress = QProgressDialog("Downloading cloudflared…", None, 0, 100, self)
        progress.setWindowTitle("cloudflared setup")
        _fonts = (
            cockpit_theme.ensure_fonts_loaded()
        )  # a QProgressDialog is its own window: no inherited QSS
        progress.setStyleSheet(
            cockpit_theme.build_stylesheet(str(_fonts["sans"]), str(_fonts["mono"]))
        )
        progress.setObjectName("cockpitDialog")
        progress.setLocale(QLocale.c())  # a Thai locale prints Thai digits
        progress.setStyleSheet(progress.styleSheet() + cockpit_theme.progress_qss())
        progress.setMinimumDuration(0)
        progress.setValue(0)
        state: dict = {"done": False, "path": None, "error": None, "pct": 0}

        def _on_progress(done: int, total: int) -> None:
            state["pct"] = int(done * 100 / total) if total else 0

        def _work() -> None:
            try:
                state["path"] = cloudflared_install.resolve_cloudflared(
                    explicit, download=True, progress=_on_progress
                )
            except Exception as exc:  # surfaced below, never raised into Qt
                state["error"] = str(exc)
            state["done"] = True

        threading.Thread(target=_work, name="cloudflared-download", daemon=True).start()
        poll = QTimer(self)
        poll.setInterval(150)

        def _tick() -> None:
            progress.setValue(max(progress.value(), state["pct"]))
            if state["done"]:
                poll.stop()
                progress.close()

        poll.timeout.connect(_tick)
        poll.start()
        while not state["done"]:
            QApplication.processEvents()
            threading.Event().wait(0.05)
        poll.stop()
        progress.close()
        if state["error"] or not state["path"]:
            QMessageBox.warning(
                self,
                "ไม่มี cloudflared",
                "Cloudflare tunnel ต้องใช้ cloudflared และ cockpit ดาวน์โหลดไม่สำเร็จ "
                f"({state['error'] or 'ไม่ทราบสาเหตุ'}) ติดตั้งเอง "
                "(winget install Cloudflare.cloudflared / brew install cloudflared) "
                "ให้อยู่ใน PATH แล้วลองใหม่",
            )
            return None
        return str(state["path"])

    def _collect_ngrok_fields(self) -> tuple[str, str, str, str, str, str, str] | None:
        """Validate + gather the ngrok-provider fields for `_on_toggle`,
        including the one-shot `ngrok config add-authtoken` call when a
        token was pasted in. Returns None (having already shown the
        warning/error) on a validation or authtoken failure."""
        ngrok_bin = self._ngrok_bin_edit.text().strip()
        if shutil.which("ngrok") is None and not ngrok_bin:
            QMessageBox.warning(
                self,
                "ไม่พบ ngrok",
                "ติดตั้ง ngrok ให้อยู่ใน PATH แล้วลองใหม่ (หรือกด Browse เลือกไฟล์โปรแกรมด้านบน)",
            )
            return None
        url_mode = "fixed" if self._ngrok_fixed.isChecked() else "random"
        ngrok_domain = self._ngrok_domain_edit.text().strip()
        if url_mode == "fixed" and not ngrok_domain:
            QMessageBox.warning(
                self,
                "ยังไม่มีโดเมน",
                "กรอกโดเมน ngrok ที่จองไว้ (เช่น takkub.ngrok-free.app)",
            )
            return None
        authtoken = self._ngrok_token_edit.text().strip()
        if authtoken:
            ok_token, err = _run_ngrok_authtoken(authtoken)
            if not ok_token:
                QMessageBox.critical(self, "ตั้ง ngrok authtoken ไม่สำเร็จ", err or "ไม่ทราบสาเหตุ")
                return None
        public_url = f"https://{ngrok_domain}" if url_mode == "fixed" else ""
        return "ngrok", "", public_url, "", url_mode, ngrok_domain, ngrok_bin


__all__ = [
    "RemoteSettingsDialog",
    "build_config",
    "derive_cloudflared_bin",
    "derive_hostname",
]
