"""Strip project names and filesystem paths from text bound for the cockpit's
public issue tracker.

Every title, body and closing note that goes to the cockpit repo passes through
``scrub_public`` (called from ``issues.new_issue`` / ``issues.close_issue``), so
a user's project name, folder layout or account name never reaches GitHub. A
path inside the cockpit's own code or an installed library is cut down to its
package-relative tail, which is what a bug report needs.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path

PATH_MARK = "<path>"
PROJECT_MARK = "<project>"

# The cockpit's own names are public already.
_COCKPIT_NAMES = {"agent-takkub", "agent_takkub", "takkub"}

# Role, layout and tool words: a project or folder called one of these stays
# as it is, because replacing the word everywhere would wreck an ordinary bug
# report and the word alone identifies nobody's project.
_GENERIC_NAMES = {
    "admin", "android", "api", "app", "assets", "audit", "auth", "backend",
    "backup", "bot", "card", "cli", "client", "codex", "common", "config",
    "core", "critic", "cursor", "data", "database", "demo", "deployment",
    "design", "desktop", "dev", "devops", "docker", "docs", "example",
    "frontend", "gateway", "gemini", "infra", "internal", "ios", "lead", "lib",
    "login", "main", "mobile", "monorepo", "mysql", "nginx", "node", "opencode",
    "oracle", "playground", "plugin", "postgres", "private", "prod",
    "production", "project", "projects", "proxy", "public", "python", "react",
    "recon", "redis", "repo", "reviewer", "sample", "sandbox", "scripts", "sdk",
    "server", "service", "services", "shared", "shell", "src", "staging",
    "static", "temp", "template", "test", "tests", "tmp", "tools", "utils",
    "web", "webhook", "website", "worker", "workspace",
}  # fmt: skip

# First segment of a relative path that belongs to the cockpit itself.
_COCKPIT_ROOTS = {
    ".github", "agent_takkub", "bin", "docs", "npm", "runtime", "scripts",
    "src", "tests", "tools",
}  # fmt: skip

_URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s<>\"'`)\]]+", re.IGNORECASE)

_PATH_BODY = r"[^\s\"'`<>|*?,;()\[\]{}]*"
_ABS_PATH_RE = re.compile(
    r"(?:(?<![\w<])[A-Za-z]:[\\/]+"  # C:\x  c:/x
    r"|\\\\[\w.$-]+[\\/]+"  # \\server\share
    r"|(?<![\w<])~[\\/]+"  # ~/x
    r"|(?<![\w.:/\\<>])/(?=[\w.@~+-]+[\\/]))" + _PATH_BODY  # /home/x
)
# A tail worth keeping: the cockpit package, or a library under site-packages.
_KEEP_TAIL_RE = re.compile(
    r"(?:^|[\\/])(?:((?:src[\\/]+)?agent_takkub[\\/].+)|site-packages[\\/]+(.+))$",
    re.IGNORECASE,
)
_REL_PATH_RE = re.compile(
    r"(?<![\w<./\\~@+-])((?:\.{1,2}[\\/]+)*)([\w.@+-]+)"
    r"((?:[\\/]+[\w.@+-]+)+\.[A-Za-z][A-Za-z0-9]{0,7})((?::\d+)?)(?![\w])"
)
_STASH_RE = re.compile(r"\x00(\d+)\x00")
# What follows a project name in a path is that project's own folder layout.
_PROJECT_TAIL_RE = re.compile(re.escape(PROJECT_MARK) + r"[\\/]+(?!<path>)" + _PATH_BODY)


@functools.lru_cache(maxsize=1)
def _package_tails() -> frozenset[str]:
    """Every `a/b.py`-style tail of a file inside the cockpit package, so a
    report can still say `core/storage/json_io.py` without a leading `src/`."""
    tails: set[str] = set()
    root = Path(__file__).resolve().parent
    try:
        for f in root.rglob("*"):
            if "__pycache__" in f.parts or not f.is_file():
                continue
            parts = f.relative_to(root).parts
            for i in range(len(parts) - 1):
                tails.add("/".join(parts[i:]).casefold())
    except OSError:
        pass
    return frozenset(tails)


def _project_names() -> list[str]:
    """Project names and their folder names from projects.json, longest first."""
    try:
        from .config import load_projects

        projects = load_projects().get("projects", {})
    except Exception:
        return []
    names: set[str] = set()
    for key, entry in projects.items():
        names.add(str(key))
        paths = entry.get("paths") if isinstance(entry, dict) else None
        if isinstance(paths, dict):
            values = list(paths.values())
        elif isinstance(paths, (list, tuple)):
            values = list(paths)
        else:
            values = [paths] if paths else []
        for value in values:
            leaf = re.split(r"[\\/]+", str(value).rstrip("\\/"))[-1]
            if leaf:
                names.add(leaf)
    keep = _COCKPIT_NAMES | _GENERIC_NAMES
    return sorted(
        (n for n in names if len(n) >= 3 and n.casefold() not in keep),
        key=len,
        reverse=True,
    )


def scrub_public(text: str) -> str:
    """Return `text` with project names and filesystem paths removed. Never raises."""
    if not text:
        return text
    stash: list[str] = []

    def keep(value: str) -> str:
        stash.append(value)
        return f"\x00{len(stash) - 1}\x00"

    def abs_path(m: re.Match[str]) -> str:
        path = m.group(0)
        tail = path.rstrip(".:")
        suffix = path[len(tail) :]
        kept = _KEEP_TAIL_RE.search(tail)
        if kept:
            return keep(re.sub(r"[\\/]+", "/", kept.group(1) or kept.group(2))) + suffix
        return PATH_MARK + suffix

    def rel_path(m: re.Match[str]) -> str:
        if not m.group(1):
            if m.group(2) in _COCKPIT_ROOTS:
                return m.group(0)
            plain = re.sub(r"[\\/]+", "/", m.group(2) + m.group(3)).casefold()
            if plain in _package_tails():
                return m.group(0)
        return PATH_MARK

    text = _URL_RE.sub(lambda m: keep(m.group(0)), text)
    text = _ABS_PATH_RE.sub(abs_path, text)
    text = _REL_PATH_RE.sub(rel_path, text)
    text = _STASH_RE.sub(lambda m: stash[int(m.group(1))], text)
    for name in _project_names():
        text = re.sub(
            rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])",
            PROJECT_MARK,
            text,
            flags=re.IGNORECASE,
        )
    return _PROJECT_TAIL_RE.sub(lambda m: f"{PROJECT_MARK}/{PATH_MARK}", text)
