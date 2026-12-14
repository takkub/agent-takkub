"""Remove the credential-guard hooks that v2.3.3/v2.3.4 wrote into provider configs.

ponytail: one-off migration; delete once no install can still carry the residue.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from collections.abc import Mapping
from pathlib import Path
from tempfile import NamedTemporaryFile

_log = logging.getLogger(__name__)


def _home() -> Path:
    return Path.home()


def _codex_homes(env: Mapping[str, str]) -> list[Path]:
    """Every CODEX_HOME that v2.3.3/v2.3.4 may have written a hook into."""
    from .config import DATA_HOME
    from .user_profile import profiles_for_provider

    home = _home()
    homes = [home / ".codex", *home.glob(".codex-*")]
    for data_home in (home / ".agent-takkub", DATA_HOME):
        homes += [data_home / "codex-home", *data_home.glob("codex-home-*")]
    if env.get("CODEX_HOME"):
        homes.append(Path(env["CODEX_HOME"]))
    homes += [Path(p["config_dir"]) for p in profiles_for_provider("codex") if p.get("config_dir")]
    return list(dict.fromkeys(homes))


def _provider_hook_paths(provider: str, env: Mapping[str, str]) -> list[Path]:
    if provider == "codex":
        return [d / "hooks.json" for d in _codex_homes(env)]
    if provider == "gemini":
        return [_home() / ".gemini" / "config" / "hooks.json"]
    return [_home() / ".cursor" / "hooks.json"]


def _drop_commands(holder: dict, event: str, command: str) -> bool:
    """Remove `command` from `holder[event]`, both flat (cursor) and grouped
    (codex/gemini) entries. Containers emptied by this removal go with it."""
    entries = holder.get(event)
    if not isinstance(entries, list):
        return False
    kept = []
    changed = False
    for entry in entries:
        if isinstance(entry, dict):
            if entry.get("command") == command:
                changed = True
                continue
            inner = entry.get("hooks")
            if isinstance(inner, list):
                rest = [
                    h for h in inner if not (isinstance(h, dict) and h.get("command") == command)
                ]
                if len(rest) != len(inner):
                    changed = True
                    if not rest:
                        continue
                    entry = {**entry, "hooks": rest}
        kept.append(entry)
    if changed:
        if kept:
            holder[event] = kept
        else:
            del holder[event]
    return changed


def cleanup_all_legacy_secret_hooks(env: Mapping[str, str] | None = None) -> None:
    """Clean every provider, not just the one being spawned. Runs at cockpit
    boot and on spawn; `takkub _secret-guard` stays an allow-all stub for any
    leftover this cannot reach."""
    env = os.environ if env is None else env
    for provider in ("codex", "gemini", "cursor", "opencode"):
        try:
            cleanup_legacy_secret_hooks(provider, env)
        except (AttributeError, OSError, ValueError):
            _log.debug("could not clean up legacy hooks for %s", provider, exc_info=True)


def cleanup_legacy_secret_hooks(provider: str, env: Mapping[str, str]) -> None:
    """Idempotent. Only our own entries go; user hooks are kept. A missing or
    unreadable file is left alone."""
    if provider == "opencode":
        from .config import RUNTIME_DIR

        shutil.rmtree(RUNTIME_DIR / "opencode-secret-guard", ignore_errors=True)
        return
    if provider not in {"codex", "gemini", "cursor"}:
        return

    for path in _provider_hook_paths(provider, env):
        try:
            _strip_hook(provider, path)
        except OSError:
            _log.debug("could not clean up %s", path, exc_info=True)


def _strip_hook(provider: str, path: Path) -> None:
    try:
        config = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return
    if not isinstance(config, dict):
        return

    key = "takkub-secret-guard" if provider == "gemini" else "hooks"
    holder = config.get(key)
    if not isinstance(holder, dict):
        return
    event = "preToolUse" if provider == "cursor" else "PreToolUse"
    if not _drop_commands(holder, event, f"takkub _secret-guard {provider}"):
        return
    if provider == "gemini" and not holder:
        del config[key]

    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as stream:
        temporary = Path(stream.name)
        stream.write(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
