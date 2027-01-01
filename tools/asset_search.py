"""git listings and git grep over a Unity project, minus what Unity never imports.

Usage: imported through ``asset_index``; not run on its own.

Unchanged files are searched in the object store, where a large binary behind Git LFS is only a
short pointer; changed, new and filtered text files are read from the working tree.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import asset_common as ac

_ignored: list[dict] = []  # filled by ignored_too
_copies: list[Path] = []  # filled by also_searched
BATCHES = 40  # commands naming ignored files before one pass over every file is cheaper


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
    """Tracked files whose working tree differs from the index (``only``: a --diff-filter).

    The plumbing command: ``git diff`` refreshes the index as it goes, even without optional locks.
    A file whose time alone moved is listed too, and is then read from disk.
    """
    args = ["diff-files", "--name-only", "-z", "--no-renames", "--relative"]
    args += [f"--diff-filter={only}"] if only else []
    return {p for p in ac.git(root, *args, "--", *pathspecs).split("\0") if p}


def present(root: Path, *pathspecs: str, new: set[str] | None = None) -> set[str]:
    """Working tree files: tracked (ignored or not) and new ones, minus the deleted.

    ``new`` is an ``untracked`` listing already taken for these paths.
    """
    new = untracked(root, *pathspecs) if new is None else new
    tracked = cached(root, *pathspecs) - changed(root, *pathspecs, only="D")
    return tracked | new | ignored_files(root, *pathspecs)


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


def is_json_text(path: Path) -> bool:
    """A text file that opens like a JSON object."""
    if not _is_text(path):
        return False
    with path.open("rb") as handle:
        return handle.read(64).lstrip().startswith(b"{")


def by_attribute(root: Path, paths: list[str]) -> tuple[set[str], set[str]]:
    """(text files behind a content filter, text files whose attributes make git call them binary).

    Behind a filter such as Git LFS the blob is not the content. A text file that ``binary`` or
    ``-diff`` marks is skipped by ``git grep`` unless it is told to read it as text.
    """
    if not paths:
        return set(), set()
    listed = "".join(f"{p}\0" for p in paths)
    args = ("check-attr", "-z", "--stdin", "filter", "diff")
    out = ac.git(root, *args, stdin=listed).split("\0")
    rows = zip(out[0::3], out[1::3], out[2::3], strict=False)  # the output ends in one empty field
    plain = {"filter": ("unspecified", "unset"), "diff": ("unspecified", "set")}
    marked = [(p, name) for p, name, value in rows if value not in plain[name]]
    held = sorted({p for p, _ in marked})
    with ThreadPoolExecutor(32) as pool:
        texts = pool.map(_is_text, [root / p for p in held])
        text = {p for p, is_text in zip(held, texts, strict=True) if is_text}
    odd = {p for p, name in marked if name == "diff" and p in text}
    return {p for p, name in marked if name == "filter" and p in text}, odd


@contextmanager
def ignored_too() -> Iterator[None]:
    """Within this, searches and ``present`` also read the files git ignores."""
    _ignored.append({})
    try:
        yield
    finally:
        _ignored.pop()


@contextmanager
def also_searched(folder: Path | None) -> Iterator[None]:
    """Within this, a search of the working tree also reads the decoded copies in ``folder``."""
    held = [folder] if folder else []
    _copies.extend(held)
    try:
        yield
    finally:
        del _copies[len(_copies) - len(held) :]


def ignored_files(root: Path, *pathspecs: str) -> set[str]:
    """Files git ignores, inside ``ignored_too``; a repository of its own is listed as ``dir/``."""
    if not _ignored:
        return set()
    known = _ignored[-1]
    if pathspecs not in known:
        args = ("--others", "--ignored", "--exclude-standard", "--", *pathspecs)
        known[pathspecs] = _listing(root, *args)
    return known[pathspecs]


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
        tracked = cached(root, *pathspecs)
        extra = set()
        if not index:
            new = untracked(root, *pathspecs) if new is None else new
            extra = {p for p in ignored_files(root, *pathspecs) if not p.endswith("/")}
        # A repository inside the project is listed as a folder; nothing reads into it.
        files = [p for p in (new or set()) | extra if not p.endswith("/")]
        disk, odd = by_attribute(root, [*tracked, *files])
        if not index:
            disk |= changed(root, *pathspecs)
        rows = _grep(root, ["--cached", *args], ["--", *pathspecs], stdin)
        rows = [r for r in rows if r[0] not in disk | odd]
        rows += _batched(root, args, disk - odd - set(files), stdin)
        if not index:
            rows += _batched(root, ["--untracked", *args], new - odd, stdin)
            rows += _unignored(root, args, pathspecs, extra - odd, stdin)
        # Read as text; the last of -I and -a wins.
        text = ["--cached", "-a"] if index else ["--untracked", "--no-exclude-standard", "-a"]
        rows += _batched(root, [*text, *args], odd, stdin)
        for copy in _copies:
            rows += _grep(copy, ["--no-index", *args], ["--", *pathspecs], stdin)
    return [row for row in rows if not ignored(row[0])]


def _unignored(
    root: Path, args: list[str], pathspecs: list[str], paths: set[str], stdin: str | None
) -> list[list[str]]:
    """Search ignored files: by name while few commands do it, else in one pass over all."""
    if not paths:
        return []
    every = ["--untracked", "--no-exclude-standard", *args]
    if len(list(ac.chunks(sorted(paths)))) <= BATCHES:
        return _batched(root, every, paths, stdin)
    return [row for row in _grep(root, every, ["--", *pathspecs], stdin) if row[0] in paths]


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
