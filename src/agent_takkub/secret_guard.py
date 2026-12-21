"""Prevent common tool operations from displaying protected credentials."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path, PurePosixPath

_READ_COMMAND = re.compile(
    r"(?:^|[\s;&|\"'(`{])(?P<name>cat|type|get-content|gc|head|tail|grep|rg|sed|awk|"
    r"select-string|sls|more|less|bat)(?=\s)",
    re.IGNORECASE,
)
_ENV_DUMP = re.compile(
    # Global options (`docker --context x compose`) and `.exe` still match.
    r"\b(?:docker(?:\.exe)?\s+(?:[^;&|\r\n]*?\s)?compose|docker-compose(?:\.exe)?)"
    r"\s+(?:[^;&|\r\n]*?\s)?config\b"
    r"|(?P<exec>\bdocker(?:\.exe)?\s+(?:[^;&|\r\n]*?\s)?exec\s+"
    r"[^;&|\r\n]*?\b(?:printenv|env)(?=\s|$))",
    re.IGNORECASE,
)
_TOKEN = re.compile(r""""([^"\r\n]*)"|'([^'\r\n]*)'|([^\s"'<>;&|]+)""")
DENIAL_REASON = "Use a redacted view of the credentials file."
READ_COMMAND_REASON = "Blocked sub-command `{name}`: it would display a credentials file. "
# Claude Code's shell tools; the PreToolUse matcher in hook_wiring lists the same.
SHELL_TOOLS = frozenset({"Bash", "PowerShell"})
# Fixed texts only: a denial must never echo arguments, paths or values.
COMPOSE_CONFIG_REASON = (
    "Blocked sub-command `docker compose config`: it can print resolved environment "
    "variables and secrets. To validate without showing them use "
    "`docker compose config --quiet`, `--images` or `--services`."
)
DOCKER_EXEC_ENV_REASON = (
    "Blocked sub-command `docker exec ... env/printenv`: it can print the "
    "container's environment variables."
)

# Escapes and quoted strings are consumed whole so their separators don't split.
# `2>&1` and `&>` are redirections, not separators.
_SHELL_PART = re.compile(
    r"""\\.|"(?:\\.|[^"\\])*"|'[^']*'|(?P<open>["'])"""
    r"""|(?P<sep>&&|\|\||[;|\r\n]|(?<!>)&(?!>))""",
    re.DOTALL,
)
_NULL_REDIRECTS = re.compile(
    r"(?:\s+(?:[12&]?>{1,2}\s*(?:/dev/null|\$null|nul)|2>&1))+\s*$", re.IGNORECASE
)
_WORD = re.compile(r"""(?:"[^"]*"|'[^']*'|[^\s"']+)+""")
# One quoted string or one bare run: `".e"nv` is neither, so it is refused.
_PLAIN_WORD = re.compile(r""""[^"]*"|'[^']*'|[^\s"']+""")
# Expansion, globbing and redirection make the shell see other words than we do.
_SHELL_EXPANSION = re.compile(r"[$*?\[\]{}~<>()!]")
_QUOTED = re.compile(r""""(?:\\.|[^"\\])*"|'[^']*'""", re.DOTALL)
_COMPOSE_VALUE_OPTIONS = {
    "-f",
    "--file",
    "-p",
    "--project-name",
    "--profile",
    "--env-file",
    "--project-directory",
}
_SAFE_CONFIG_FLAGS = {
    "-q",
    "--quiet",
    "--images",
    "--services",
    "--profiles",
    "--volumes",
    "--networks",
}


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


def _segments(command: str) -> list[tuple[int, int]]:
    """Spans of the simple commands; empty (nothing exemptible) on an open quote."""
    spans = []
    start = 0
    for part in _SHELL_PART.finditer(command):
        if part.group("open"):
            return []
        if part.group("sep"):
            spans.append((start, part.start()))
            start = part.end()
    spans.append((start, len(command)))
    return spans


def _safe_compose_config(segment: str, cwd: str | None, patterns: tuple[str, ...]) -> bool:
    """Strict allowlist: every word must be known, anything else is unsafe."""
    if "$(" in segment or "`" in segment:
        return False
    # Comments and escaped quotes make shells split words differently from _WORD.
    if "#" in segment or re.search(r"""\\["']""", segment):
        return False
    segment = _NULL_REDIRECTS.sub("", segment)
    if _SHELL_EXPANSION.search(segment):
        return False
    words = _WORD.findall(segment)
    if not all(_PLAIN_WORD.fullmatch(word) for word in words):
        return False
    if words[:1] == ["rtk"]:
        words = words[1:]
    if words[:1] in (["docker-compose"], ["docker-compose.exe"]):
        words = words[1:]
    elif words[:1] in (["docker"], ["docker.exe"]) and words[1:2] == ["compose"]:
        words = words[2:]
    else:
        return False
    rest = iter(words)
    for word in rest:
        if word == "config":
            break
        option, has_value, value = word.partition("=")
        if option not in _COMPOSE_VALUE_OPTIONS:
            return False
        if not has_value:
            value = next(rest, "")
        # A secret file passed as a compose file can surface in parse errors.
        if option in {"-f", "--file"}:
            path = value.strip("\"'")
            # stdin compose content is unchecked and `--images` would print it.
            device = path.replace("\\", "/").casefold().startswith(("/dev/", "/proc/"))
            if path == "-" or device or _protected(path, cwd, patterns):
                return False
    else:
        return False
    flags = set(rest)
    return bool(flags & _SAFE_CONFIG_FLAGS) and flags <= _SAFE_CONFIG_FLAGS | {"--no-interpolate"}


def _only_mentioned(command: str, spans: list[tuple[int, int]], match: re.Match) -> bool:
    """The match is literal text handed to `takkub ...` or `git commit` (a
    report or a commit message), which neither runs it nor prints a file."""
    for start, end in spans:
        if not start <= match.end() <= end:
            continue
        segment = command[start:end]
        words = _WORD.findall(segment)
        if words[:1] == ["rtk"]:
            words = words[1:]
        if words[:1] != ["takkub"] and words[:2] != ["git", "commit"]:
            return False
        for quoted in _QUOTED.finditer(segment):
            if start + quoted.start() <= match.start() and match.end() <= start + quoted.end():
                text = quoted.group()
                return text[0] == "'" or not re.search(r"[$`]", text)
        return False
    return False


def _env_dump_reason(command: str, cwd: str | None, patterns: tuple[str, ...]) -> str | None:
    spans = _segments(command)
    for match in _ENV_DUMP.finditer(command):
        if _only_mentioned(command, spans, match):
            continue
        if match.group("exec"):
            return DOCKER_EXEC_ENV_REASON
        if not any(
            start <= match.start()
            and match.end() <= end
            and _safe_compose_config(command[start:end], cwd, patterns)
            for start, end in spans
        ):
            return COMPOSE_CONFIG_REASON
    return None


def reads_credentials(tool: str, inputs: dict, cwd: str | None, patterns: tuple[str, ...]) -> bool:
    return explain_credential_read(tool, inputs, cwd, patterns) is not None


def explain_credential_read(
    tool: str, inputs: dict, cwd: str | None, patterns: tuple[str, ...]
) -> str | None:
    """Why this tool call would display credentials, or None to allow it."""
    if tool == "Read":
        path = inputs.get("file_path")
        if isinstance(path, str) and path and _protected(path, cwd, patterns):
            return DENIAL_REASON
        return None
    if tool not in SHELL_TOOLS:
        return None
    command = inputs.get("command")
    if not isinstance(command, str):
        return None
    reason = _env_dump_reason(command, cwd, patterns)
    if reason:
        return reason
    spans = _segments(command)
    for match in _READ_COMMAND.finditer(command):
        if _only_mentioned(command, spans, match):
            continue
        # Only this simple command's own arguments are what it would print.
        end = next((e for s, e in spans if s <= match.end() <= e), len(command))
        for token in _TOKEN.finditer(command, match.end(), end):
            value = next(part for part in token.groups() if part is not None)
            if _protected(value, cwd, patterns):
                name = match.group("name").lower()
                return READ_COMMAND_REASON.format(name=name) + DENIAL_REASON
    return None
