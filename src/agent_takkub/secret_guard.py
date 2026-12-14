"""Prevent common tool operations from displaying protected credentials."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path, PurePosixPath

_READ_COMMAND = re.compile(
    r"(?:^|[\s;&|\"'])(?:cat|type|get-content|gc|head|tail|grep|rg|sed|awk|"
    r"select-string|more|less|bat)(?=\s)",
    re.IGNORECASE,
)
_ENV_DUMP = re.compile(
    r"\b(?:docker\s+compose|docker-compose)\s+(?:[^;&|\r\n]*?\s)?config\b"
    r"|\bdocker\s+exec\s+[^;&|\r\n]*?\b(?:printenv|env)(?=\s|$)",
    re.IGNORECASE,
)
_TOKEN = re.compile(r""""([^"\r\n]*)"|'([^'\r\n]*)'|([^\s"'<>;&|]+)""")
DENIAL_REASON = "Use a redacted view of the credentials file."


def project_secret_paths(project: str | None) -> tuple[str, ...]:
    from .config import load_projects

    try:
        configured = load_projects().get("projects", {}).get(project, {}).get("secret_paths", ())
    except (AttributeError, OSError, ValueError):
        return ()
    if not isinstance(configured, (list, tuple)):
        return ()
    return tuple(path for path in configured if isinstance(path, str) and path)


def _protected(path: str, cwd: str | None, patterns: tuple[str, ...]) -> bool:
    path = path.replace("\\", "/")
    candidates = [path.casefold()]
    if cwd:
        try:
            candidates.append(Path(cwd, path).resolve().as_posix().casefold())
        except (OSError, ValueError, RuntimeError):
            pass
    for candidate in candidates:
        parts = PurePosixPath(candidate).parts
        leaf = parts[-1] if parts else ""
        if leaf.startswith(".env") or leaf.endswith((".pem", ".key")):
            return True
        if "/runtime/secure/" in ("/" + candidate.strip("/") + "/"):
            return True
        if fnmatch.fnmatchcase("/" + candidate.lstrip("/"), "*/deploy/targets/*/deploy.config.ps1"):
            return True
        for pattern in patterns:
            pattern = pattern.replace("\\", "/").removeprefix("./").casefold()
            if fnmatch.fnmatchcase(candidate.removeprefix("./"), pattern) or fnmatch.fnmatchcase(
                candidate, "*/" + pattern
            ):
                return True
    return False


def reads_credentials(tool: str, inputs: dict, cwd: str | None, patterns: tuple[str, ...]) -> bool:
    if tool in {"Read", "read_file", "read"} or tool.startswith("mcp__filesystem__read_"):
        path = (
            inputs.get("file_path")
            or inputs.get("filePath")
            or inputs.get("path")
            or inputs.get("Path")
        )
        return isinstance(path, str) and bool(path) and _protected(path, cwd, patterns)
    if tool not in {"Bash", "Shell", "shell", "bash", "run_command", "exec_command"}:
        return False
    command = inputs.get("command") or inputs.get("CommandLine")
    if not isinstance(command, str):
        return False
    if _ENV_DUMP.search(command):
        return True
    for match in _READ_COMMAND.finditer(command):
        for token in _TOKEN.finditer(command, match.end()):
            value = next(part for part in token.groups() if part is not None)
            if _protected(value, cwd, patterns):
                return True
    return False
