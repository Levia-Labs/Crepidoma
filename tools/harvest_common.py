"""Shared pieces of the harvest tools: repo lookup, report location, tracked files, capped output.

Usage: imported by harvest.py, harvest_projects.py, harvest_dupes.py and harvest_imports.py.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "crepidoma" / "scripts"))
import history

# File names `task` looks for, in its order of preference
TASKFILES = tuple(
    f"{stem}{dist}.{ext}"
    for dist in ("", ".dist")
    for stem in ("Taskfile", "taskfile")
    for ext in ("yml", "yaml")
)
# Names Unity fixes: code under any folder named Editor is editor-only, and every asset gets a
# .meta sidecar
UNITY_EDITOR = "Editor"
UNITY_META = "meta"


def is_taskfile(text: str) -> bool:
    """A Taskfile by content: a top-level version beside tasks or includes."""
    version = re.search(r"^version:", text, re.MULTILINE)
    return bool(version and re.search(r"^(?:tasks|includes):", text, re.MULTILINE))


def utf8_output() -> None:
    """A piped console may use a code page that cannot hold a project's names."""
    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            reconfigure(encoding="utf-8", errors="replace")


def repo_of(path: Path) -> Path | None:
    """Nearest folder at or above path that holds a .git entry."""
    return next((p for p in (path, *path.parents) if (p / ".git").exists()), None)


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def tracked(root: Path) -> list[str] | None:
    """Tracked files of the repo at root, or None when git cannot list it."""
    done = git(root, "ls-files", "-z")
    return [p for p in done.stdout.split("\0") if p] if done.returncode == 0 else None


def guard(target: Path) -> Path:
    """Refuse a report path that git could pick up: reports name private projects."""
    resolved = target.resolve()
    repo = repo_of(resolved.parent)
    if repo and git(repo, "check-ignore", "-q", str(resolved)).returncode != 0:
        raise ValueError(f"{target} is inside a git repo and not gitignored")
    return resolved


def out_dir(value: str | None) -> Path:
    """The report folder: the given one, else a new temp folder."""
    if value is None:
        made = Path(tempfile.mkdtemp(prefix="harvest-")).resolve()
        guard(made / "probe.txt")
        return made
    folder = guard(Path(value) / "probe.txt").parent
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write(path: Path, lines: Sequence[str]) -> None:
    text = "".join(f"{line}\n" for line in lines)
    path.write_text(text, encoding="utf-8", errors="replace", newline="\n")


def capped(rows: list[str], footer: Sequence[str] = (), where: str = "the report") -> list[str]:
    """rows plus footer within the receipt limits; dropped rows are counted in one line."""

    def size(lines: Sequence[str]) -> int:
        return sum(len(line.encode(errors="replace")) + 1 for line in lines)

    if len(rows) + len(footer) <= history.MAX_LINES and size(rows) <= history.MAX_BYTES:
        return [*rows, *footer]
    kept: list[str] = []
    for row in rows:
        full = len(kept) + 1 + len(footer) >= history.MAX_LINES
        if full or size([*kept, row]) + 40 > history.MAX_BYTES:
            break
        kept.append(row)
    return [*kept, f"+{len(rows) - len(kept)} more in {where}", *footer]


def unique(names: Sequence[str]) -> list[str]:
    """Same names get -2, -3, ... so each project keeps its own label and report file."""
    seen: list[str] = []
    for name in names:
        label, number = name, 2
        while label.lower() in (s.lower() for s in seen):
            label, number = f"{name}-{number}", number + 1
        seen.append(label)
    return seen
