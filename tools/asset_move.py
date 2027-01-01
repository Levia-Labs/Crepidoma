"""Move or rename Unity assets together with their .meta files through git; a dry run by default.

Usage: asset_move.py --to FOLDER PATTERN [PATTERN ...] [--project DIR] [--apply]
       asset_move.py --rename OLD NEW [--project DIR] [--apply]

Every path and glob is relative to the Unity project root.

A move without its .meta gives the asset a new GUID and breaks every reference to it. ``--to`` moves
the files matching the globs (``.meta`` matches are skipped, each follows its asset) and writes the
.meta of every new folder. ``--rename`` renames a file or folder, a change of letter case included.
Any refusal changes nothing, and an asset never moves without its .meta (``asset_move_apply``).
Exit 0 ok, 1 refused or failed, 2 usage.
"""

from __future__ import annotations

import argparse
import glob
import posixpath
import sys
import uuid
from pathlib import Path

import asset_common as ac
import asset_index as ai
import path_guard
from asset_move_apply import Refused, Stranded, apply, check_index, literal

ASSET_ROOTS = (ac.ASSETS, ac.PACKAGES)


def asset_path(root: Path, text: str) -> str:
    """A normalised root-relative path inside ``Assets`` or ``Packages``; ValueError otherwise."""
    rel = posixpath.normpath(ac.rel_path(text))
    if rel.split("/")[0] not in ASSET_ROOTS:
        raise ValueError(f"{text} is outside {' and '.join(ASSET_ROOTS)}")
    path_guard.checked(root / rel)
    return rel


def spelled(root: Path, rel: str) -> str:
    """``rel`` in the letter case of the folders that exist: a second spelling of one folder
    breaks a checkout on a case-blind file system."""
    current, parts = root, []
    for part in rel.split("/"):
        names = sorted(p.name for p in current.iterdir()) if current.is_dir() else []
        if part not in names:
            part = next((n for n in names if n.casefold() == part.casefold()), part)
        parts.append(part)
        current = current / part
    return "/".join(parts)


def taken(folder: Path) -> set[str]:
    return {p.name.casefold() for p in folder.iterdir()} if folder.is_dir() else set()


def require_tracked(root: Path, paths: list[str]) -> None:
    files: set[str] = set()
    for specs in literal(paths):
        # The raw listing: a folder may hold nothing but names Unity ignores.
        files.update(ac.git(root, "ls-files", "-z", "--", *specs).split("\0"))
    known = files | {d for f in files for d in ai.parents(f)}
    missing = [p for p in paths if p not in known]
    if missing:
        raise Refused(f"not tracked by git: {', '.join(missing[:3])}")


def literal_parts(root: Path, pattern: str) -> str:
    """The glob with every leading part that names an existing entry taken literally."""
    parts, current = pattern.split("/"), root
    for number, part in enumerate(parts):
        if not (current / part).exists():
            break
        parts[number], current = glob.escape(part), current / part
    return "/".join(parts)


def matches(root: Path, patterns: list[str]) -> list[str]:
    found: dict[str, None] = {}
    for pattern in map(ac.rel_path, patterns):
        if ".." in pattern.split("/") or Path(pattern).anchor:
            raise ValueError(f"pattern must be relative to the project: {pattern}")
        for path in sorted(root.glob(literal_parts(root, pattern))):
            rel = path.relative_to(root).as_posix()
            if path.suffix != ".meta" and path.is_file() and not ai.ignored(rel):
                found[asset_path(root, rel)] = None
    return list(found)


def plan_move(root: Path, patterns: list[str], target: str) -> list[tuple[str, str]]:
    """(source, destination) pairs of the assets and their .meta files."""
    sources = matches(root, patterns)
    if not sources:
        raise Refused("no file matches")
    if (root / target).is_file():
        raise Refused(f"target is a file: {target}")
    moves = []
    for source in sources:
        destination = f"{target}/{posixpath.basename(source)}"
        moves.append((source, destination))
        if (root / f"{source}.meta").is_file():
            moves.append((f"{source}.meta", f"{destination}.meta"))
    names = [posixpath.basename(d).casefold() for _, d in moves]
    existing = taken(root / target)
    clashes = [d for _, d in moves if names.count(posixpath.basename(d).casefold()) > 1]
    clashes += [d for _, d in moves if posixpath.basename(d).casefold() in existing]
    if clashes:
        raise Refused(f"target exists or is named twice: {', '.join(sorted(set(clashes))[:3])}")
    require_tracked(root, [s for s, _ in moves])
    return moves


def plan_rename(root: Path, old: str, new: str) -> list[list[str]]:
    """The asset and its .meta; a change of letter case alone goes through a temporary name."""
    if not ac.exact_case(root, old) or "/" not in old:
        raise Refused(f"source does not exist with this letter case: {old}")
    if not (root / f"{old}.meta").is_file():
        raise Refused(f"source .meta is missing: {old}")
    if new.casefold().startswith(old.casefold() + "/") or "/" not in new:
        raise Refused(f"target is inside the source or not below an asset folder: {new}")
    parent = posixpath.dirname(new)
    if not ac.exact_case(root, parent) or not (root / parent).is_dir():
        raise Refused(f"target folder does not exist with this letter case: {parent}")
    name = posixpath.basename(new).casefold()
    occupied = taken(root / parent)
    if posixpath.dirname(old) == parent and posixpath.basename(old) != posixpath.basename(new):
        occupied -= {
            posixpath.basename(old).casefold(),
            f"{posixpath.basename(old).casefold()}.meta",
        }
    if {name, f"{name}.meta"} & occupied:
        raise Refused(f"target exists: {new}")
    require_tracked(root, [old, f"{old}.meta"])
    check_index(root, [old, f"{old}.meta"], [new, f"{new}.meta"])
    chains = [[old, new], [f"{old}.meta", f"{new}.meta"]]
    if old.casefold() == new.casefold():
        suffix = f".rename-{uuid.uuid4().hex[:8]}"
        chains = [[source, source + suffix, target] for source, target in chains]
    return chains


def new_folders(root: Path, target: str) -> list[str]:
    """Folders on the way to the target that still need a .meta, outermost first."""
    chain = [*ai.parents(target), target]
    return [f for f in chain if ai.folder_needs_meta(f) and not (root / f"{f}.meta").exists()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="asset:move", description="Move assets with .meta.")
    parser.add_argument("patterns", nargs="+", help="globs for --to, one path for --rename")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--to", help="target folder")
    mode.add_argument("--rename", action="store_true", help="rename OLD to NEW")
    parser.add_argument("--apply", action="store_true", help="move; default is a dry run")
    ac.add_project(parser)
    args = parser.parse_args(argv)
    try:
        root = ac.project_root(args.project)
        folders: list[str] = []
        if args.rename:
            if len(args.patterns) != 2:
                raise ValueError("--rename takes OLD and NEW")
            old, new = (asset_path(root, p) for p in args.patterns)
            moves = plan_rename(root, old, new)
            lines = [f"rename {old} -> {new} (+.meta)"]
        else:
            target = spelled(root, asset_path(root, args.to))
            moves = plan_move(root, args.patterns, target)
            folders = new_folders(root, target)
            sources, ends = [s for s, _ in moves], [d for _, d in moves]
            check_index(root, sources, [*ends, *(f"{f}.meta" for f in folders)])
            metas = sum(s.endswith(".meta") for s, _ in moves)
            lines = [f"move {len(moves) - metas} asset(s), {metas} .meta -> {target}"]
            lines += [f"new folder {f} (+.meta)" for f in folders]
            lines += [f"{s} -> {d}" for s, d in moves if not s.endswith(".meta")]
            moves = [list(m) for m in moves]
        if args.apply:
            apply(root, moves, folders)
        else:
            lines.insert(1, "dry run, nothing changed (--apply)")
    except Stranded as err:
        for line in err.lines:
            ac.say(line, sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted: nothing moved", file=sys.stderr)
        return 1
    except (Refused, RuntimeError, OSError) as err:
        print(f"nothing moved: {err}", file=sys.stderr)
        return 1
    except ValueError as err:
        print(err, file=sys.stderr)
        return 2
    ac.emit(lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())
