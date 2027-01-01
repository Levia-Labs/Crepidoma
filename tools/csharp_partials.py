"""Partial types whose parts are scattered or grew past a limit.

Usage: csharp_partials.py [--project DIR] [--root DIR] [--max-parts N] [--max-lines N]
       [--report FILE]
Reports parts in several folders or assemblies, a name split across namespaces, and types past
the part or line limit ([csharp] max_parts, max_part_lines; 0 is no limit). Exit 1 on any finding.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

import csharp_decls as decls
import csharp_source as cs


class Part(NamedTuple):
    path: str
    decl: decls.Decl
    assembly: str


def read_parts(root: Path, files: list[str]) -> list[Part]:
    found = []
    for path in files:
        source = cs.read(root / path)
        if "partial" in source:
            found += [(path, decl) for decl in decls.parse(source) if decl.partial]
    owners = decls.assembly_of(root, sorted({path for path, _ in found})) if found else {}
    return [Part(path, decl, owners.get(path, "")) for path, decl in found]


def grouped(parts: list[Part], key) -> dict:
    found = defaultdict(list)
    for part in parts:
        found[key(part)].append(part)
    return found


def listed(values: set[str]) -> str:
    ordered = sorted(values)
    rest = f" and {len(ordered) - 4} others" if len(ordered) > 4 else ""
    return ", ".join(ordered[:4]) + rest


def findings(parts: list[Part], max_parts: int, max_lines: int) -> list[str]:
    rows = []
    for group in grouped(parts, lambda p: (p.decl.full, p.assembly)).values():
        name, first = group[0].decl.full, group[0].path
        folders = {Path(p.path).parent.as_posix() for p in group}
        if len(folders) > 1:
            rows.append(f"{name}: parts in {len(folders)} folders: {listed(folders)}")
        if max_parts and len(group) > max_parts:
            rows.append(f"{name}: {len(group)} parts, limit {max_parts} ({first})")
        total = sum(p.decl.end - p.decl.line + 1 for p in group)
        if max_lines and total > max_lines:
            rows.append(f"{name}: {total} lines, limit {max_lines} ({first})")
    for group in grouped(parts, lambda p: p.decl.full).values():
        assemblies = {p.assembly or "(none)" for p in group}
        if len(assemblies) > 1:
            name = group[0].decl.full
            rows.append(f"{name}: parts in assemblies {listed(assemblies)} (they do not join)")
    for group in grouped(parts, lambda p: (p.decl.outer, p.decl.name, p.decl.arity)).values():
        spaces = grouped(group, lambda p: p.decl.namespace)
        # Several parts in each namespace are separate types; a lone part is likely a stray.
        if len(spaces) > 1 and min(map(len, spaces.values())) == 1:
            lone = next(items[0] for items in spaces.values() if len(items) == 1)
            names = listed({space or "(global)" for space in spaces})
            rows.append(f"{group[0].decl.name}: parts in namespaces {names} (see {lone.path})")
    return sorted(rows)


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:partials", __doc__)
    parser.add_argument("--max-parts", type=int, help="[csharp] max_parts")
    parser.add_argument("--max-lines", type=int, help="[csharp] max_part_lines, all parts together")
    parser.add_argument("--report", help="write every finding to this file")
    args = parser.parse_args(argv)
    with decls.own_git(args.project):
        root, config = cs.open_project(args)
        max_parts = config["max_parts"] if args.max_parts is None else args.max_parts
        max_lines = config["max_part_lines"] if args.max_lines is None else args.max_lines
        if max_parts < 0 or max_lines < 0:
            raise cs.UsageError("--max-parts and --max-lines must not be negative")
        files = cs.list_files(root, cs.specs(config, "cs"))
        if not files:
            raise cs.NotNow("nothing checked: no .cs file in this project")
        parts = read_parts(root, files)
    rows = findings(parts, max_parts, max_lines)
    types = len({(p.decl.full, p.assembly) for p in parts})
    summary = (
        f"csharp:partials: {len(rows)} findings; {types} partial types in {len(parts)} parts, "
        f"{len(files)} files read"
    )
    if args.report:
        cs.write_report(args.report, [summary, *rows])
    print("\n".join(cs.bound([summary, *rows])))
    return 1 if rows else 0


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    sys.exit(main())
