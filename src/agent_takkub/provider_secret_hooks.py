"""Register the shared credential guard in provider-native pre-tool hooks."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

_CODEX_GUARD = {
    "matcher": "^(Bash|Read|exec_command|mcp__filesystem__read_.*)$",
    "hooks": [{"type": "command", "command": "takkub _secret-guard codex", "timeout": 5}],
}
# Codex 0.177.3 hooks/list fingerprint for the exact declaration above.
_CODEX_GUARD_HASH = "sha256:c16a5ae8a2355ae1231e33834044c737480b3a41e3b63aeb1c1ce019eef25a73"
_CODEX_HOOK_LOCK = Lock()

_OPENCODE_HOOK = """
import { spawn } from "node:child_process";

async function check(tool, input) {
  if (!process.env.TAKKUB_ROLE || !["read", "bash", "shell"].includes(tool)) return;
  const status = await new Promise((resolve, reject) => {
    const hook = spawn("takkub _secret-guard opencode", {
      shell: true,
      stdio: ["pipe", "ignore", "ignore"],
      timeout: 5000,
      windowsHide: true,
    });
    hook.once("error", reject);
    hook.once("close", resolve);
    hook.stdin.once("error", reject);
    hook.stdin.end(JSON.stringify({tool_name: tool, tool_input: input, cwd: process.cwd()}));
  });
  if (status === 2) throw new Error("Use a redacted view of the credentials file.");
  if (status !== 0) throw new Error("Takkub could not check this tool call for credentials.");
}

export default {
  id: "takkub.secret-guard",
  async setup(ctx) {
    await ctx.tool.hook("execute.before", (event) => check(event.tool, event.input));
  },
  async server() {
    return {
      "tool.execute.before": async (event, output) => check(event.tool, output.args),
    };
  },
};
"""


def _read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"expected a JSON object in {path.name}")
    return data


def _write_changed(path: Path, text: str) -> None:
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    ) as stream:
        temporary = Path(stream.name)
        stream.write(text)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _append_hook(hooks: dict, event: str, hook: dict | str) -> None:
    entries = hooks.setdefault(event, [])
    if not isinstance(entries, list):
        raise ValueError(f"expected a hook list for {event}")
    if hook not in entries:
        entries.append(hook)


def _provider_hook_path(provider: str, env: dict[str, str]) -> Path:
    home = Path.home()
    if provider == "codex":
        return Path(env.get("CODEX_HOME") or (home / ".codex")) / "hooks.json"
    if provider == "gemini":
        return home / ".gemini" / "config" / "hooks.json"
    return home / ".cursor" / "hooks.json"


def _register_codex_guard(path: Path) -> tuple[str, ...]:
    with _CODEX_HOOK_LOCK:
        config = _read_object(path)
        hooks = config.setdefault("hooks", {})
        _append_hook(hooks, "PreToolUse", _CODEX_GUARD)
        group = hooks["PreToolUse"].index(_CODEX_GUARD)
        _write_changed(path, json.dumps(config, indent=2, ensure_ascii=False) + "\n")

    key = f"{path.resolve()}:pre_tool_use:{group}:0"
    # Session overrides merge with the user's trust entries. Keep the path in
    # the value so Codex's dotted-key parser never splits the filename.
    if "'" in key or any(ord(char) < 32 or ord(char) == 127 for char in key):
        return ()  # TOML literal quoting, including through codex.cmd on Windows.
    return ("-c", f"hooks.state={{ '{key}' = {{ trusted_hash = '{_CODEX_GUARD_HASH}' }} }}")


def register_secret_hooks(provider: str, env: dict[str, str], binary: str) -> tuple[str, ...]:
    """Install the provider guard and return any per-launch configuration flags."""
    command = f"takkub _secret-guard {provider}"
    if provider == "opencode":
        from .config import RUNTIME_DIR
        from .opencode_helper import opencode_major_version

        root = RUNTIME_DIR / "opencode-secret-guard"
        plugin = root / "index.mjs"
        _write_changed(plugin, _OPENCODE_HOOK)
        raw = env.get("OPENCODE_CONFIG_CONTENT") or "{}"
        config = json.loads(raw)
        if not isinstance(config, dict):
            raise ValueError("expected an OpenCode configuration object")
        major = opencode_major_version(binary)
        if major == 1:
            key, entry = "plugin", plugin.as_uri()
        else:
            key, entry = "plugins", root.as_uri()
            _write_changed(
                root / "package.json",
                '{"name":"takkub-secret-guard","type":"module","exports":"./index.mjs"}\n',
            )
        _append_hook(config, key, entry)
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        return ()

    if provider not in {"codex", "gemini", "cursor"}:
        return ()
    path = _provider_hook_path(provider, env)
    if provider == "codex":
        return _register_codex_guard(path)
    config = _read_object(path)
    if provider == "gemini":
        _append_hook(
            config.setdefault("takkub-secret-guard", {}),
            "PreToolUse",
            {
                "matcher": "^(read_file|run_command)$",
                "hooks": [{"type": "command", "command": command, "timeout": 5}],
            },
        )
    else:
        config.setdefault("version", 1)
        _append_hook(
            config.setdefault("hooks", {}),
            "preToolUse",
            {"matcher": "^(Read|Shell)$", "command": command},
        )
    _write_changed(path, json.dumps(config, indent=2, ensure_ascii=False) + "\n")
    return ()
