"""List a project's own tasks from every Taskfile it has, and join their use counts.

Usage: imported by harvest.py.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import harvest_common as common
import harvest_projects as projects
import project_root

TIMEOUT = 60
# Crepidoma's plugin manifest: a folder holding it is a Crepidoma checkout, whatever its name
MANIFEST = Path("plugins") / "crepidoma" / ".claude-plugin" / "plugin.json"
Lister = Callable[[Path], str]


@dataclass
class Project:
    root: Path
    sessions: list[tuple[Path, Path]]
    asked: list[Path] = field(default_factory=list)
    name: str = ""
    types: str = "-"
    status: str = "ok"
    tasks: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    subfolders: list[str] = field(default_factory=list)

    def ranked(self, uses: Counter) -> list[tuple[int, dict]]:
        """(uses, task), most used first."""
        rows = [(sum(uses[key] for key in task["keys"]), task) for task in self.tasks]
        return sorted(rows, key=lambda row: (-row[0], row[1]["name"], row[1]["sub"]))


def lister_for(binary: str) -> Lister:
    """`task --list-all --json` in a folder, without running any task's status check."""

    def list_tasks(folder: Path) -> str:
        try:
            done = subprocess.run(
                [binary, "--list-all", "--json", "--no-status"],
                cwd=folder,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"timed out after {TIMEOUT}s") from None
        if done.returncode != 0:
            raise RuntimeError(done.stderr.strip() or f"exit {done.returncode}")
        return done.stdout

    return list_tasks


def find_task(given: str | None) -> str | None:
    """The task binary: the argument, then $TASK_BIN, then PATH."""
    return shutil.which(given or os.environ.get("TASK_BIN") or "task")


@cache
def is_checkout(folder: Path) -> bool:
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        return manifest.get("name") == "crepidoma"
    except (OSError, ValueError, AttributeError):
        return False


def shipped(path: Path) -> bool:
    """True for anything inside a Crepidoma checkout: Crepidoma already has those tasks."""
    return any(is_checkout(folder) for folder in path.parents)


def known_names(lister: Lister, checkout: Path) -> set[str]:
    """Every task name and alias Crepidoma itself has."""
    tasks = json.loads(lister(checkout)).get("tasks") or []
    return {name for t in tasks for name in (t["name"], *(t.get("aliases") or []))}


def folders_to_list(project: Project, used: set[Path]) -> list[tuple[Path, bool]]:
    """(folder, visited): every Taskfile folder of the project, root first.

    visited: a session ran there, a call went there or --project named it.
    """
    root = project.root
    visited = {projects.taskfile_folder(p) for p in (root, *project.asked)}
    visited |= {projects.taskfile_folder(cwd) for _, cwd in project.sessions}
    visited |= {f for f in used if f.is_relative_to(root) and projects.project_root(f) == root}
    tracked: set[Path] = set()
    if (root / ".git").exists():
        files = project_root.git_files(root, common.TASKFILES)
        tracked = {(root / name).parent for name in files}
    wanted = [
        f
        for f in visited | tracked
        if f.is_relative_to(root) and projects.has_taskfile(f) and not shipped(f / "Taskfile.yml")
    ]
    return [(f, f in visited) for f in sorted(wanted, key=lambda f: (len(f.parts), str(f)))]


def inspect(project: Project, lister: Lister, known: set[str], used: set[Path]) -> None:
    """Fill in the project's own tasks; a failed listing is recorded, never raised."""
    folders = folders_to_list(project, used)
    if not folders:
        # a Crepidoma checkout has Taskfiles, just none of its own
        if not shipped(project.root / "Taskfile.yml"):
            project.status = "no Taskfile"
        return
    merged: dict[tuple, dict] = {}
    covered: set[Path] = set()
    listed = 0
    for folder, visited in folders:
        # a Taskfile an earlier listing already included would only repeat itself
        if not visited and any((folder / name) in covered for name in common.TASKFILES):
            continue
        sub = "" if folder == project.root else folder.relative_to(project.root).as_posix()
        try:
            tasks = json.loads(lister(folder)).get("tasks") or []
        except Exception as error:  # one broken Taskfile must not stop the harvest
            reason = (str(error).strip().splitlines() or [type(error).__name__])[0]
            project.errors.append(f"listing failed{f' in {sub}' if sub else ''}: {reason[:80]}")
            continue
        listed += 1
        new: list[tuple[tuple, dict]] = []
        for task in tasks:
            location = task.get("location") or {}
            taskfile = Path(location.get("taskfile") or "")
            covered.add(taskfile)
            if task["name"] == "default" or shipped(taskfile):
                continue
            names = (task["name"], *(task.get("aliases") or []))
            key = (taskfile, location.get("line") or task["name"])
            uses = {(folder, name) for name in names}
            if key in merged:  # an earlier folder listed this definition already
                merged[key]["keys"] |= uses
                continue
            entry = {
                "name": task["name"],
                "desc": task.get("desc") or "",
                "taskfile": taskfile,
                "sub": sub,
                "keys": uses,
                "also": not known.isdisjoint(names),
            }
            new.append((key, entry))
        for key, entry in new:
            merged.setdefault(key, entry)
            project.tasks.append(entry)
        if sub:
            project.subfolders.append(sub)
    if not listed:
        project.status = project.errors.pop(0)
