"""Standalone probe: which codex rollout files does a process tree have open?

Run as a script in its OWN process (`python rollout_probe.py <pid>`), never
imported by the cockpit. `psutil.Process.open_files()` freezes every thread of
the calling process for ~100 ms per target on Windows (#1118: a codex Lead
stalled the whole cockpit every 3 s), so the call may only happen here.
Prints a JSON list of paths; an empty list on any failure.
"""

from __future__ import annotations

import json
import sys


def open_rollouts(pid: int) -> list[str]:
    try:
        import psutil

        root = psutil.Process(pid)
        procs = [root, *root.children(recursive=True)]
    except Exception:
        return []
    found: set[str] = set()
    for proc in procs:
        try:
            files = proc.open_files()
        except Exception:
            continue
        for f in files:
            name = f.path.replace("\\", "/").rsplit("/", 1)[-1]
            if name.startswith("rollout-") and name.endswith(".jsonl"):
                found.add(f.path)
    return sorted(found)


if __name__ == "__main__":
    try:
        target = int(sys.argv[1])
    except (IndexError, ValueError):
        target = -1
    sys.stdout.write(json.dumps(open_rollouts(target) if target > 0 else []))
