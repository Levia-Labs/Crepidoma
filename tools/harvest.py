"""Find the reusable tools of every project with Claude sessions on this machine.

Usage: harvest.py [--root TRANSCRIPTS] [--project PATH ...] [--out DIR] [--match REGEX] [--task BIN]

Transcripts come from --root, else $CLAUDE_CONFIG_DIR, else Claude Code's default folder; the
task binary from --task, else $TASK_BIN, else PATH. Writes own-<project>.txt (uses | name |
description | taskfile), shared.txt and projects.txt into the report folder; stdout is one line
per project. The reports name private projects, so a folder git could pick up is refused.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import harvest_common as common
import harvest_projects as projects
from harvest_tasks import Lister, Project, find_task, inspect, known_names, lister_for
from harvest_uses import count_uses

CREPIDOMA = Path(__file__).resolve().parents[1]
THREADS = 8


def select(args: argparse.Namespace, found: dict[Path, list[tuple[Path, Path]]]) -> list[Project]:
    """Discovered projects that pass --match, plus every --project path."""
    asked: dict[Path, list[Path]] = {}
    for value in args.project:
        path = Path(value).resolve()
        asked.setdefault(projects.project_root(path) if path.is_dir() else path, []).append(path)
    chosen = [
        Project(root, found.get(root, []), asked.get(root, [])) for root in {**found, **asked}
    ]
    with ThreadPoolExecutor(THREADS) as pool:
        types = pool.map(projects.file_types, [p.root for p in chosen])
        for project, value in zip(chosen, types, strict=True):
            project.types = value
    if args.match:
        wanted = re.compile(args.match, re.IGNORECASE)
        chosen = [
            p
            for p in chosen
            if p.asked or wanted.search(p.root.as_posix()) or wanted.search(p.types)
        ]
    chosen.sort(key=lambda p: (p.root.name.lower(), str(p.root)))
    names = common.unique([p.root.name or "root" for p in chosen])
    for project, name in zip(chosen, names, strict=True):
        project.name = name
        if not project.root.is_dir():
            project.status = "missing path"
    return chosen


def write_reports(out: Path, found: list[Project], uses: Counter) -> None:
    owners: dict[str, set[str]] = {}
    index = []
    for project in found:
        root = project.root
        line = (
            f"{project.name} | {root.as_posix()} | {project.status} | "
            f"{len(project.tasks)} own | {project.types}"
        )
        if project.subfolders:
            line += f" | subfolders: {', '.join(sorted(project.subfolders))}"
        index.append(" | ".join([line, *project.errors]))
        if project.status != "ok":
            continue
        lines = []
        for count, task in project.ranked(uses):
            desc = " ".join(task["desc"].split())[:160]
            source = task["taskfile"]
            if source.is_relative_to(root):
                source = source.relative_to(root)
            row = f"{count} | {task['name']} | {desc} | {source.as_posix()}"
            row += f" | in {task['sub']}" if task["sub"] else ""
            lines.append(row + (" | also in Crepidoma" if task["also"] else ""))
            owners.setdefault(task["name"], set()).add(project.name)
        common.write(out / f"own-{project.name}.txt", lines)
    shared = [
        f"{name} | {', '.join(sorted(who))}" for name, who in sorted(owners.items()) if len(who) > 1
    ]
    common.write(out / "shared.txt", shared)
    common.write(out / "projects.txt", index)


def receipt(
    out: Path, found: list[Project], uses: Counter, missing: int, unattributed: int
) -> list[str]:
    rows = [f"{p.name}: {p.status}" for p in found if p.status not in ("ok", "no Taskfile")]
    rows += [f"{p.name}: {error}" for p in found for error in p.errors]
    for project in sorted((p for p in found if p.status == "ok"), key=lambda p: -len(p.tasks)):
        top = " ".join(f"{t['name']}({n})" for n, t in project.ranked(uses)[:3] if n)
        rows.append(f"{project.name}: {len(project.tasks)} own" + (f"; {top}" if top else ""))
    footer = []
    bare = ", ".join(p.name for p in found if p.status == "no Taskfile")
    if bare:
        footer.append(f"no Taskfile: {bare[:200]}")
    if missing:
        footer.append(f"skipped {missing} session paths that no longer exist")
    if unattributed:
        footer.append(f"{unattributed} task calls unattributed (directory unknown or gone)")
    footer.append(f"reports: {out}")
    return common.capped(rows, footer, "projects.txt")


def main(
    argv: list[str] | None = None, *, lister: Lister | None = None, jobs: int | None = None
) -> int:
    parser = argparse.ArgumentParser(prog="harvest")
    parser.add_argument("--root", help="transcript folders; see also CLAUDE_CONFIG_DIR")
    parser.add_argument("--project", action="append", default=[], help="extra project path")
    parser.add_argument("--out", help="report folder; default a new temp folder")
    parser.add_argument("--match", help="keep projects whose path or file types match")
    parser.add_argument("--task", help="task binary; see also TASK_BIN")
    args = parser.parse_args(argv)
    common.utf8_output()
    transcripts = projects.transcripts_root(args.root)
    try:
        if args.match:
            re.compile(args.match)
        if not transcripts.is_dir() and (args.root or not args.project):
            raise ValueError(f"no transcripts at {transcripts}; pass --root or CLAUDE_CONFIG_DIR")
        if lister is None:
            binary = find_task(args.task)
            if binary is None:
                raise ValueError("task not found; pass --task or set TASK_BIN")
            lister = lister_for(binary)
        out = common.out_dir(args.out)
    except (ValueError, OSError, re.error) as error:
        print(f"harvest: {error}", file=sys.stderr)
        return 2
    sessions, gone = projects.discover(transcripts)
    found = select(args, sessions)
    folders = [*(pair for pairs in sessions.values() for pair in pairs), *gone]
    uses, unattributed = count_uses(folders, jobs)
    note: list[str] = []
    try:
        known = known_names(lister, CREPIDOMA)
    except Exception:  # still useful unmarked, but say so
        known, note = set(), ["Crepidoma task list failed: shared names are not marked"]
    used = {folder for folder, _ in uses}
    with ThreadPoolExecutor(THREADS) as pool:
        ready = [p for p in found if p.status == "ok"]
        list(pool.map(lambda p: inspect(p, lister, known, used), ready))
    write_reports(out, found, uses)
    print("\n".join([*note, *receipt(out, found, uses, len({c for _, c in gone}), unattributed)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
