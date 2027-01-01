"""git listings and git grep over a Unity project, minus what Unity never imports.

Usage: imported through ``asset_index``; not run on its own.

Unchanged files are searched in the object store, where a large binary behind Git LFS is only a
short pointer; changed, new and filtered text files are read from the working tree.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import asset_common as ac


def ignored(path: str) -> bool:
    """True for a path Unity never imports, and for the .meta of one."""
    path = path.removesuffix(".meta")
    parts = path.split("/")
    hidden = any(p.startswith(".") or p.endswith("~") or p.lower() == "cvs" for p in parts)
    return hidden or path.lower().endswith(".tmp")


def _listing(root: Path, *args: str) -> set[str]:
    out = ac.git(root, "ls-files", "-z", *args)
    return {p for p in out.split("\0") if p and not ignored(p)}


def cached(root: Path, *pathspecs: str) -> set[str]:
    """Paths in the git index."""
    return _listing(root, "--cached", "--", *pathspecs)


def untracked(root: Path, *pathspecs: str) -> set[str]:
    """New files git does not ignore; the one listing that has to walk the working tree."""
    return _listing(root, "--others", "--exclude-standard", "--", *pathspecs)


def changed(root: Path, *pathspecs: str, only: str = "") -> set[str]:
    """Tracked files whose working tree differs from the index (``only``: a --diff-filter)."""
    args = ["diff", "--name-only", "-z", "--no-renames", "--relative"]
    args += [f"--diff-filter={only}"] if only else []
    return {p for p in ac.git(root, *args, "--", *pathspecs).split("\0") if p}


def present(root: Path, *pathspecs: str, new: set[str] | None = None) -> set[str]:
    """Working tree files: tracked (ignored or not) and new ones, minus the deleted.

    ``new`` is an ``untracked`` listing already taken for these paths.
    """
    new = untracked(root, *pathspecs) if new is None else new
    return (cached(root, *pathspecs) - changed(root, *pathspecs, only="D")) | new


def submodules(root: Path, folders: tuple[str, ...], ref: str | None = None) -> list[str]:
    """Submodules at, below or above the folders: no listing or search here looks inside one."""
    args = ("ls-tree", "-r", "-z", ref) if ref else ("ls-files", "-z", "--stage")
    rows = ac.git(root, *args).split("\0")
    links = {row.partition("\t")[2] for row in rows if row.startswith("160000 ")}
    return sorted(p for p in links if any(ac.under(p, f) or ac.under(f, p) for f in folders))


def unsearched_note(paths: list[str]) -> str:
    """'' or the words every result carries when a submodule was left out."""
    return f"not searched: submodule {', '.join(paths)}" if paths else ""


def _is_text(path: Path) -> bool:
    """git's own test: no NUL byte near the start."""
    try:
        with path.open("rb") as handle:
            return b"\0" not in handle.read(8000)
    except OSError:
        return False


def filtered(root: Path, *pathspecs: str) -> set[str]:
    """Tracked text files behind a content filter such as Git LFS: the blob is not the content."""
    listed = ac.git(root, "ls-files", "-z", "--", *pathspecs)
    if not listed:
        return set()
    out = ac.git(root, "check-attr", "-z", "--stdin", "filter", stdin=listed).split("\0")
    pairs = zip(out[0::3], out[2::3], strict=False)  # the output ends in one empty field
    held = [p for p, v in pairs if v not in ("unspecified", "unset")]
    with ThreadPoolExecutor(32) as pool:
        return {
            p
            for p, text in zip(held, pool.map(_is_text, [root / p for p in held]), strict=True)
            if text
        }


def grep(
    root: Path,
    args: list[str],
    pathspecs: list[str],
    ref: str | None = None,
    index: bool = False,
    stdin: str | None = None,
    new: set[str] | None = None,
) -> list[list[str]]:
    """``git grep -z`` rows as ``[path]`` or ``[path, match]``; ``ref`` is an object name.

    ``index`` gives the staged content, else the working tree: an unchanged file equals its index
    entry, so only changed, filtered and new files are read from disk. ``new`` is an
    ``untracked`` listing already taken that covers the pathspecs.
    """
    if ref:
        rows = _grep(root, args, [ref, "--", *pathspecs], stdin)
        rows = [[row[0].removeprefix(ref + ":"), *row[1:]] for row in rows]
    else:
        disk = filtered(root, *pathspecs)
        if not index:
            disk |= changed(root, *pathspecs)
        rows = _grep(root, ["--cached", *args], ["--", *pathspecs], stdin)
        rows = [r for r in rows if r[0] not in disk]
        rows += _batched(root, args, disk, stdin)
        if not index:
            new = untracked(root, *pathspecs) if new is None else new
            rows += _batched(root, ["--untracked", *args], new, stdin)
    return [row for row in rows if not ignored(row[0])]


def _batched(root: Path, args: list[str], paths: set[str], stdin: str | None) -> list[list[str]]:
    rows = []
    for specs in ac.chunks([f":(literal){p}" for p in sorted(paths)]):
        rows += _grep(root, args, ["--", *specs], stdin)
    return rows


def _grep(root: Path, args: list[str], tail: list[str], stdin: str | None) -> list[list[str]]:
    # The user's git config must not add columns, colour or submodule recursion to the output.
    plain = ("--no-color", "--no-line-number", "--no-column", "--no-recurse-submodules")
    out = ac.git(root, "grep", "-z", "-I", *plain, *args, *tail, ok=(0, 1), stdin=stdin)
    if "-l" in args:
        return [[name] for name in out.split("\0") if name]
    return [line.split("\0") for line in out.split("\n") if "\0" in line]
