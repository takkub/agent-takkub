"""Render GitHub's dependency submission snapshot from the committed uv.lock."""

from __future__ import annotations

import json
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote


def snapshot(lock: dict, *, sha: str, ref: str, run_id: str) -> dict:
    packages = lock["package"]
    project = next(p for p in packages if p["source"] == {"editable": "."})
    by_name = {}
    for package in packages:
        by_name.setdefault(package["name"], []).append(package)

    def resolve(edge: dict) -> dict:
        (package,) = [
            candidate
            for candidate in by_name[edge["name"]]
            if all(candidate[key] == edge[key] for key in ("version", "source") if key in edge)
        ]
        return package

    def purl(package: dict) -> str:
        return f"pkg:pypi/{package['name']}@{quote(package['version'], safe='')}"

    resolved: dict[str, dict] = {}
    runtime = project.get("dependencies", [])
    development = [
        edge
        for section in ("optional-dependencies", "dev-dependencies")
        for group in project.get(section, {}).values()
        for edge in group
    ]
    direct = {purl(resolve(edge)) for edge in runtime + development}
    pending = [(edge, "runtime") for edge in runtime]
    pending.extend((edge, "development") for edge in development)
    while pending:
        edge, scope = pending.pop()
        package = resolve(edge)
        if package is project:
            continue
        key = purl(package)
        previous = resolved.get(key)
        if previous and previous["scope"] in (scope, "runtime"):
            continue
        children = package.get("dependencies", [])
        resolved[key] = {
            "package_url": key,
            "relationship": "direct" if key in direct else "indirect",
            "scope": scope,
            "dependencies": sorted({purl(resolve(child)) for child in children}),
        }
        pending.extend((child, scope) for child in children)

    return {
        "version": 0,
        "sha": sha,
        "ref": ref,
        "job": {"correlator": "uv-lock", "id": run_id},
        "detector": {
            "name": "uv-lock",
            "version": "1",
            "url": "https://github.com/takkub/agent-takkub/blob/main/tools/uv_dependency_snapshot.py",
        },
        "scanned": datetime.now(UTC).isoformat(timespec="seconds"),
        "manifests": {
            "uv.lock": {
                "name": "uv.lock",
                "file": {"source_location": "uv.lock"},
                "resolved": dict(sorted(resolved.items())),
            }
        },
    }


if __name__ == "__main__":
    lock_path = Path(__file__).resolve().parents[1] / "uv.lock"
    with lock_path.open("rb") as stream:
        lock = tomllib.load(stream)
    sha, ref, run_id = sys.argv[1:]
    print(json.dumps(snapshot(lock, sha=sha, ref=ref, run_id=run_id)))
