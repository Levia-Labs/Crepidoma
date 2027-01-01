"""Which projects have Claude sessions here, where their Taskfiles sit, what they are made of.

Usage: imported by harvest.py and harvest_tasks.py.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from itertools import islice
from pathlib import Path

import harvest_common as common
from harvest_common import history

SCAN_FILES = 5
SCAN_LINES = 200


def transcripts_root(given: str | None) -> Path:
    """--root, else Claude Code's config folder: CLAUDE_CONFIG_DIR or its documented default."""
    if given:
        return Path(given)
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(config) / "projects" if config else history.default_dir().parent


def slug(path: str | Path) -> str:
    """The transcript folder name Claude Code gives a working directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def session_cwd(folder: Path) -> str | None:
    """The working directory the folder was made for, read from its transcripts."""
    first = None
    newest = sorted(folder.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for transcript in newest[:SCAN_FILES]:
        with transcript.open(encoding="utf-8", errors="replace") as handle:
            for line in islice(handle, SCAN_LINES):
                if '"cwd"' not in line:
                    continue
                try:
                    cwd = json.loads(line).get("cwd")
                except (ValueError, AttributeError):
                    continue
                if not isinstance(cwd, str) or not cwd:
                    continue
                if slug(cwd).lower() == folder.name.lower():
                    return cwd
                first = first or cwd
    return first


def project_root(path: Path) -> Path:
    """The main checkout holding path: worktrees map to their repo, other folders to themselves."""
    path = path.resolve()
    top = common.repo_of(path)
    if top is None:
        return path
    link = top / ".git"
    if link.is_file():
        target = link.read_text(encoding="utf-8", errors="replace").partition("gitdir:")[2]
        gitdir = (top / target.strip()).resolve()
        if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
            return gitdir.parents[2]
    return top


def has_taskfile(folder: Path) -> bool:
    return any((folder / name).is_file() for name in common.TASKFILES)


def taskfile_folder(path: Path) -> Path:
    """Where `task` run in path finds its Taskfile, a worktree's mapped onto the main checkout.

    Without one between path and its repo top, the project root stands in.
    """
    path = path.resolve()
    top = common.repo_of(path)
    root = project_root(path)
    for folder in (path, *path.parents):
        if has_taskfile(folder):
            if top and root != top and folder.is_relative_to(top):
                return root / folder.relative_to(top)
            return folder
        if folder == top:
            break
    return root


def discover(
    transcripts: Path,
) -> tuple[dict[Path, list[tuple[Path, Path]]], list[tuple[Path, Path]]]:
    """Project root to its (transcript folder, cwd) pairs, and the pairs whose cwd is gone."""
    found: dict[Path, list[tuple[Path, Path]]] = {}
    gone: list[tuple[Path, Path]] = []
    folders = sorted(transcripts.iterdir()) if transcripts.is_dir() else []
    for folder in folders:
        cwd = session_cwd(folder) if folder.is_dir() else None
        if cwd is None:
            continue
        if not Path(cwd).is_dir():
            gone.append((folder, Path(cwd)))
            continue
        found.setdefault(project_root(Path(cwd)), []).append((folder, Path(cwd).resolve()))
    return found, gone


def file_types(root: Path, top: int = 5) -> str:
    """The most common tracked file extensions, metadata sidecars left out."""
    files = common.tracked(root) if (root / ".git").exists() else None
    counts = Counter(Path(f).suffix.lstrip(".").lower() for f in files or [])
    del counts[""], counts[common.UNITY_META]
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return ", ".join(f"{ext} {n}" for ext, n in ranked) or "-"
