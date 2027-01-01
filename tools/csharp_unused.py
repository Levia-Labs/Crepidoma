"""Text search for uses of C# about to be deleted: no proof of none, only csharp:build is.

Usage: csharp_unused.py [FILE ...] [--project DIR] [--report FILE]
With no FILE the .cs files staged for deletion are checked against the index. Exit 1 on a possible
use; 3 when there is nothing to check, or something could not be searched or judged; 0 only says
that the text search found no use.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import csharp_decls as decls
import csharp_source as cs
import csharp_unused_assets as assets
import csharp_unused_search as search
from csharp_text import decode, display, normalise
from csharp_unused_tree import Tree

GUID = re.compile(r"^guid:\s*(\w+)", re.M)
BUILD = "task csharp:build"
FEW = 15  # more uses than this are listed per file with counts


def first(notes: list[str]) -> str:
    more = f" and {len(notes) - 8} more (--report lists all)" if len(notes) > 8 else ""
    return ", ".join(notes[:8]) + more


def named(tree: Tree, name: str) -> str:
    """A typed file as a path of the repository."""
    path = (Path.cwd() / name).resolve()
    if not path.is_relative_to(tree.root) or not path.exists():
        path = (tree.root / name).resolve()
    if path.suffix.lower() != ".cs" or not path.is_relative_to(tree.root):
        raise cs.UsageError(f"not a .cs file of the project: {name}")
    return path.relative_to(tree.top).as_posix()


def hidden(tree: Tree, path: str) -> bool:
    """Whether the file lies in a folder Unity ignores: a leading `.` or a trailing `~`."""
    if not cs.layout.is_unity(tree.root):
        return False
    parts = Path(os.path.relpath(tree.top / path, tree.root)).parts
    return any(part != ".." and (part.startswith(".") or part.endswith("~")) for part in parts)


def imported(tree: Tree, path: str) -> bool:
    """Whether Unity still compiles a file moved there; any .cs file elsewhere."""
    if not cs.layout.is_unity(tree.root):
        return True
    tops = [tree.root / name for name in cs.layout.UNITY_SOURCES]
    tops += cs.layout.local_packages(tree.root)
    return not hidden(tree, path) and any((tree.top / path).is_relative_to(top) for top in tops)


def guid(text: str | None) -> str:
    found = GUID.search(text or "")
    return found[1] if found else ""


def _declared(text: str) -> set[str]:
    found = decls.parse(normalise(text))
    return {d.full for d in found} | {f"{d.full}.{m.name}" for d in found for m in d.members}


def moved(tree: Tree, renamed: list[tuple[str, str]]) -> tuple[list[str], list[str], list[str]]:
    """(old paths that count as deleted, what a move dropped, new paths Unity no longer reads).

    A rename git detects, with the script's GUID unchanged, is a move and not a deletion.
    """
    deleted, dropped, buried = [], [], []
    new = tree.contents(
        [path for pair in renamed for path in (pair[1], f"{pair[1]}.meta") if path in tree.blobs]
    )
    for old, now in renamed:
        meta = new.get(f"{now}.meta")
        same = guid(tree.committed(f"{old}.meta")) == guid(meta and decode(meta)[0])
        out = now.endswith(".cs") and not imported(tree, now)
        if out:
            buried.append(now)
        if not same or not now.endswith(".cs") or new.get(now) is None or out:
            deleted.append(old)
            continue
        lost = _declared(tree.committed(old) or "") - _declared(decode(new[now])[0])
        dropped += [f"{name} (left out of the moved {Path(now).name})" for name in sorted(lost)]
    return deleted, dropped, buried


def removed_files(tree: Tree, files: list[str]) -> tuple[dict[str, str], list[str], list[str]]:
    """Each file that goes with its text, the notes of moved ones, and the buried new paths."""
    modules: list[str] = []
    notes: list[str] = []
    buried: list[str] = []
    if files:
        paths = [named(tree, name) for name in files]
    else:
        tree.index = True
        changes = tree.changes()
        if changes is None:
            raise cs.NotNow("not a git repository: name the files to check")
        tree.files(["cs", "meta"])  # learns what the index holds
        prefix = tree.root.relative_to(tree.top).as_posix().removeprefix(".")
        here = f"{prefix}/" if prefix else ""
        gone, renamed, modules = changes
        renamed = [pair for pair in renamed if pair[0].endswith(".cs") and pair[0].startswith(here)]
        deleted, notes, buried = moved(tree, renamed)
        paths = [p for p in gone if p.endswith(".cs") and p.startswith(here)] + deleted
        tree.missing.update(dict.fromkeys(modules, "submodule removed or moved"))
    if not paths and not notes and not modules:
        raise cs.NotNow("nothing checked: no .cs file is staged for deletion or named")
    removed = {path: tree.committed(path) for path in paths}
    if lost := [path for path, text in removed.items() if text is None]:
        raise cs.UsageError(f"no such file, on disk or in the last commit: {lost[0]}")
    return removed, notes, buried


def script_guids(tree: Tree, removed: dict[str, str], names: search.Names) -> dict[str, str]:
    found = {}
    for path in removed:
        if value := guid(tree.committed(f"{path}.meta")):
            found[value] = Path(path).stem
        elif set(Path(path).parts) & set(cs.layout.UNITY_SOURCES):
            names.judge(f"{path} (no .meta GUID, so scenes and prefabs are not searched for it)")
    return found


def staying_texts(tree: Tree, gone: set[str]) -> dict[str, str]:
    """Every C# file that stays, normalised; what cannot be read or decoded is noted."""
    sources = [path for path in tree.files(["cs"]) if path not in gone]
    texts = {}
    for path, data in tree.contents(sources).items():
        text, problem = ("", "unreadable") if data is None else decode(data)
        if problem:
            tree.missing[path] = problem
        if problem not in ("unreadable", "binary"):
            texts[path] = normalise(text)
    return texts


def _ignored(tree: Tree, unity: bool) -> None:
    prefix = tree.root.relative_to(tree.top).as_posix().removeprefix(".")
    here = f"{prefix}/" if prefix else ""
    tree.ignored([f"{here}{name}/" for name in cs.layout.UNITY_SOURCES] if unity else [here])


def check(tree: Tree, files: list[str]) -> tuple[list[tuple], search.Names, int]:
    removed, notes, buried = removed_files(tree, files)
    unity = cs.layout.is_unity(tree.root)
    texts = staying_texts(tree, {*removed, *buried})
    if tree.git:
        _ignored(tree, unity)
    read = {path: normalise(text) for path, text in removed.items()}
    names = search.removed_names(read, texts, lambda path: not hidden(tree, path))
    for note in notes:
        names.judge(note)
    guids = script_guids(tree, removed, names) if unity else {}
    gone = {*removed, *buried}
    gone |= {f"{path}.meta" for path in gone}
    rows = search.occurrences(texts, names)
    found = assets.hits(tree, unity, guids, names, gone)
    return sorted(set(rows + found)), names, len(removed)


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:unused:check", __doc__, roots=False)
    parser.add_argument("files", nargs="*", help=".cs files about to be deleted; else the staged")
    parser.add_argument("--report", help="write every possible use to this file")
    args = parser.parse_args(argv)
    with decls.own_git(args.project):
        root, _ = cs.open_project(args)
        tree = Tree(root)
        uses, names, files = check(tree, args.files)

    def shown(path: str) -> str:
        return Path(os.path.relpath(tree.top / path, root)).as_posix()

    every = [f"{shown(path)}:{line}: {display(name)} {how}" for path, line, name, how in uses]
    unsearched = [f"{shown(path)} ({why})" for path, why in sorted(tree.missing.items())]
    unjudged = list(names.unjudged)
    counted = (
        f"checked {names.counts['types']} types and {names.counts['members']} members "
        f"of {files} removed files"
    )
    if uses:
        found = len({name for _, _, name, _ in uses})
        summary = f"csharp:unused: {len(uses)} possible uses of {found} names; {counted}"
    elif unjudged or unsearched:
        summary = f"csharp:unused: text search cannot decide; {counted}; run {BUILD}"
    else:
        summary = (
            f"csharp:unused: no use found by text search; {counted}; "
            f"a text search is no proof, {BUILD} is"
        )
    notes = [
        f"not judged: {first(group)}; {what}"
        for group, what in (
            (unsearched, "these were not searched"),
            (unjudged, f"only a compile decides: {BUILD}"),
        )
        if group
    ]
    if args.report:
        left = [f"not judged: {note}" for note in [*unsearched, *unjudged]]
        cs.write_report(args.report, [summary, *left, *every])
    listed = every if len(every) <= FEW else search.grouped(uses, shown)
    # The notes line may be long: it is kept whole, the list is cut to the usual budget.
    print("\n".join([summary, *notes, *(cs.bound(listed, 18) if listed else [])]))
    return 1 if uses else 3 if unjudged or unsearched else 0


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    sys.exit(main())
