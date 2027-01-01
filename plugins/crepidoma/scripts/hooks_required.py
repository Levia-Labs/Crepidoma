"""SessionStart hook: one line naming what the required tools lack, nothing when all is fine.

Only in a git repository whose committed settings, at its top folder, enable crepidoma. Fails
open: any error prints nothing and exits 0. Reads files; git runs at most once, only when HEAD
moved after the graph index, and gets a tenth of a second.
"""

from __future__ import annotations

import os
from pathlib import Path

import required_tools

GIT_SECONDS = 0.1


def line() -> str | None:
    start = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    root = required_tools.project_root(start)
    if root is None:
        return None
    # The opt-in hooks_common.opted_in reads, here from the top folder and without its imports.
    settings = required_tools.read_settings(root / required_tools.SETTINGS)
    plugins = required_tools.table(settings, "enabledPlugins")
    if not any(k.startswith("crepidoma@") and on is True for k, on in plugins.items()):
        return None
    found = required_tools.check(root, timeout=GIT_SECONDS)
    missing = [
        f"{tool} ({', '.join(p.part for p in problems)})"
        for tool, problems in found.items()
        if problems
    ]
    if not missing:
        return None
    text = f"crepidoma: required tools incomplete: {'; '.join(missing)}. "
    return text + f"Repair: {required_tools.FIX}"


def main() -> int:
    try:
        text = line()
        if text:
            print(" ".join(text.split()))
    except Exception:  # a session start is never blocked by this check
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
