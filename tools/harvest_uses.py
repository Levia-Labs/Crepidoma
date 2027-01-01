"""Read each project folder's transcripts and join every task call to the Taskfile it ran.

Usage: imported by harvest.py.

A command runs in the directory its transcript entry records. A directory that was deleted since
counts for a checkout only when the same folder's transcripts also worked in that checkout, and
either the directory lay inside it, or the session itself was there and saw no other checkout.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import harvest_calls
import harvest_common as common
import harvest_projects as projects
from harvest_common import history

CWD = re.compile(rb'"cwd":\s*("(?:[^"\\]|\\.)*")')


def recorded_cwd(line: bytes) -> str | None:
    """The entry's cwd without parsing the line; the last one, which is the entry's own."""
    start = line.rfind(b'"cwd":')
    match = CWD.match(line, start) if start >= 0 else None
    try:
        return json.loads(match[1]) if match else None
    except ValueError:
        return None


def shell_commands(line: bytes) -> list[str]:
    try:
        entry = json.loads(line)
        blocks = entry["message"]["content"]
        return [
            block["input"]["command"]
            for block in blocks
            if block.get("type") == "tool_use" and block.get("name") in history.SHELL_TOOLS
        ]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


def read_folder(folder: Path) -> tuple[Counter, set[str]]:
    """Calls as (entry cwd, directory spec, task), and every cwd the folder's sessions had."""
    counts: Counter = Counter()
    seen: set[str] = set()
    for transcript in sorted(folder.rglob("*.jsonl")):
        first = None
        with transcript.open("rb") as handle:  # bytes: these run to gigabytes
            for line in handle:
                cwd = recorded_cwd(line)
                if cwd:
                    seen.add(cwd)
                    first = first or cwd
                if b'"command"' not in line or b"task" not in line:
                    continue
                for command in shell_commands(line):
                    if isinstance(command, str):
                        calls = harvest_calls.calls(command)
                        counts.update((cwd or first, spec, name) for spec, name in calls)
    return counts, seen


def main_checkouts(cwds: set[Path]) -> set[Path]:
    """The existing main checkouts (not worktrees) among the places a folder's sessions were."""
    found = set()
    for cwd in cwds:
        if cwd.is_dir():
            top = common.repo_of(cwd.resolve())
            if top is not None and projects.project_root(cwd) == top:
                found.add(top)
    return found


def deleted_folder(target: Path, checkouts: set[Path], was_there: bool) -> Path | None:
    """The Taskfile folder a call in a deleted directory counts for, or None without proof."""
    inside = [root for root in checkouts if target.is_relative_to(root)]
    if inside:
        root = max(inside, key=lambda p: len(p.parts))
    elif was_there and len(checkouts) == 1:
        root = next(iter(checkouts))
    else:
        return None
    # the same subfolder of the checkout, when it has a Taskfile: longest matching tail first
    for start in range(1, len(target.parts)):
        candidate = root.joinpath(*target.parts[start:])
        if projects.has_taskfile(candidate):
            return candidate
    return root


def count_uses(folders: list[tuple[Path, Path]], jobs: int | None) -> tuple[Counter, int]:
    """Calls per (Taskfile folder, task name), and how many ran in a folder nobody can tell.

    folders: (transcript folder, its cwd). One process per folder.
    """
    paths = [folder for folder, _ in folders]
    if jobs == 1 or len(paths) < 2:
        results = [read_folder(path) for path in paths]
    else:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(read_folder, paths))
    uses: Counter = Counter()
    unattributed = 0
    places: dict[tuple, Path | None] = {}
    for (_, start), (counts, seen) in zip(folders, results, strict=True):
        checkouts = main_checkouts({start, *map(Path, seen)})
        for (cwd, spec, name), number in counts.items():
            base = Path(cwd) if cwd else start
            key = (base, spec, frozenset(checkouts))
            if key not in places:
                target = harvest_calls.directory(spec, base)
                if target is None:
                    places[key] = None
                elif target.is_dir():
                    places[key] = projects.taskfile_folder(target)
                else:
                    was_there = not base.is_dir() and target.is_relative_to(base.resolve())
                    places[key] = deleted_folder(target, checkouts, was_there)
            if places[key] is None:
                unattributed += number
            else:
                uses[places[key], name] += number
    return uses, unattributed
