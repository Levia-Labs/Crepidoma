"""Move files on disk and their git index entries as one step that is all or nothing.

Usage: imported by ``asset_move``; not run on its own.

A move is a chain of paths a file goes through: source, an optional temporary name, destination.
The files are renamed first, then one ``git update-index`` call rewrites every entry at once, so
the index never holds an asset without its .meta. Any failure, Ctrl-C included, puts files and
index back; when that fails too, the repair commands are part of the error. A killed process or a
power cut is not covered: ``git status`` shows what moved.
"""

from __future__ import annotations

import shlex
import signal
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

import asset_common as ac

FOLDER_META = """fileFormatVersion: 2
guid: {guid}
folderAsset: yes
DefaultImporter:
  externalObjects: {{}}
  userData:
  assetBundleName:
  assetBundleVariant:
"""
SUBMODULE = "160000"


class Refused(Exception):
    """The move cannot be done as asked."""


class Stranded(Exception):
    """The move failed and so did putting it back; ``lines`` say where things are."""

    def __init__(self, lines: list[str]):
        super().__init__("\n".join(lines))
        self.lines = lines


class Entry(NamedTuple):
    mode: str
    sha: str
    stage: str
    path: str


def literal(paths: list[str]) -> Iterator[list[str]]:
    """The paths as literal pathspecs, in parts that each fit on one command line."""
    return ac.chunks([f":(literal){p}" for p in paths])


def entries(root: Path, paths: list[str]) -> list[Entry]:
    """The index entries at or below the paths."""
    found = []
    for specs in literal(paths):
        for row in ac.git(root, "ls-files", "-z", "--stage", "--", *specs).split("\0"):
            if row:
                info, path = row.split("\t", 1)
                found.append(Entry(*info.split(" "), path))
    return found


def check_index(root: Path, sources: list[str], destinations: list[str]) -> None:
    """Refused for what one index rewrite cannot carry over, or would overwrite."""
    held = entries(root, sources)
    if any(e.stage != "0" for e in held):
        raise Refused("the source has a merge conflict")
    if any(e.mode == SUBMODULE for e in held):
        raise Refused("the source holds a submodule: move it with git mv")
    for specs in literal(sources):
        added = ac.git(root, "diff", "--name-only", "--diff-filter=A", "--relative", "--", *specs)
        if added:
            raise Refused(f"added with git add -N only, add it first: {added.splitlines()[0]}")
    there = entries(root, destinations)
    if there:
        raise Refused(f"target is already in the git index: {there[0].path}")


def _rewrite(root: Path, remove: list[str], add: list[Entry]) -> None:
    """Drop and add index entries in one write of the index."""
    # --index-info takes paths from the repository top, not from the current folder.
    prefix = ac.git(root, "rev-parse", "--show-prefix").strip()
    none = "0" * len(add[0].sha)
    rows = [f"0 {none}\t{prefix}{p}" for p in remove]
    rows += [f"{e.mode} {e.sha}\t{prefix}{e.path}" for e in add]
    ac.git(root, "update-index", "-z", "--index-info", stdin="".join(f"{r}\0" for r in rows))


def _renamed(path: str, chains: list[list[str]]) -> str:
    for chain in chains:
        if ac.under(path, chain[0]):
            return chain[-1] + path[len(chain[0]) :]
    return path


@contextmanager
def _signals(handler) -> Iterator[None]:
    """Route Ctrl-C and termination to ``handler`` for a while; only the main thread may."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    names = ("SIGINT", "SIGTERM", "SIGBREAK")
    numbers = [getattr(signal, n) for n in names if hasattr(signal, n)]
    before = {n: signal.signal(n, handler) for n in numbers}
    try:
        yield
    finally:
        for number, old in before.items():
            signal.signal(number, old)


def _interrupt(_number: int, _frame: object) -> None:
    raise KeyboardInterrupt


def _position(root: Path, chain: list[str]) -> str:
    return next((p for p in reversed(chain) if ac.exact_case(root, p)), chain[0])


def _undo_index(root: Path, prefix: str, old: list[Entry], new: list[str]) -> list[str]:
    """Put the old entries back; the commands that do it when that fails."""
    try:
        if entries(root, new):
            _rewrite(root, new, old)
        return []
    except BaseException:  # whatever happens here must end in the repair commands
        drop = [f"  git update-index --force-remove -- {shlex.quote(p)}" for p in new]
        keep = (f"{e.mode},{e.sha},{prefix}{e.path}" for e in old)
        return drop + [f"  git update-index --add --cacheinfo {shlex.quote(k)}" for k in keep]


def _undo_files(root: Path, chains: list[list[str]]) -> tuple[list[str], list[str]]:
    """Rename everything back; (where what is left is, the commands that move it)."""
    where, commands = [], []
    for chain in reversed(chains):
        try:
            for target, source in pairwise(reversed(chain)):
                if ac.exact_case(root, source) is False and ac.exact_case(root, target):
                    (root / target).rename(root / source)
        except BaseException:  # the other files are still put back
            now = _position(root, chain)
            where.append(f"on disk: {now} (was {chain[0]})")
            commands.append(f"  mv -- {shlex.quote(now)} {shlex.quote(chain[0])}")
    return where, commands


def _roll_back(
    root: Path,
    prefix: str,
    chains: list[list[str]],
    old: list[Entry],
    new: list[str],
    made: list[str],
    fresh: set[str],
) -> list[str]:
    """Undo a move that stopped half way; the lines to print when something stays moved."""
    index = _undo_index(root, prefix, old, new)
    where, files = _undo_files(root, chains)
    for folder in reversed(made):
        with suppress(OSError):
            (root / f"{folder}.meta").unlink(missing_ok=True)
            if folder in fresh:
                (root / folder).rmdir()
    if not index and not files:
        return []
    if files:
        left = (f for f in reversed(made) if f in fresh and (root / f).exists())
        files += [f"  rmdir -- {shlex.quote(f)}" for f in left]
    if index:
        where.append(f"git index: still names the new paths of {len(old)} file(s)")
    else:
        where.append("git index: names the old paths")
    head = f"run in a POSIX shell (Git Bash on Windows) from {shlex.quote(str(root))}:"
    return [*where, head, *files, *index]


def apply(root: Path, chains: list[list[str]], folders: list[str]) -> None:
    """Make the new folders with their .meta, move every chain and rewrite the index once."""
    old = entries(root, [c[0] for c in chains])
    metas = [f"{f}.meta" for f in folders]
    moved = [e._replace(path=_renamed(e.path, chains)) for e in old]
    new = [*(e.path for e in moved), *metas]
    # Asked now: the repair commands must not depend on git answering later.
    prefix = ac.git(root, "rev-parse", "--show-prefix").strip()
    fresh = {f for f in folders if not (root / f).is_dir()}
    made: list[str] = []
    with _signals(_interrupt):
        try:
            for folder in folders:
                made.append(folder)
                (root / folder).mkdir(parents=True, exist_ok=True)
                text = FOLDER_META.format(guid=uuid.uuid4().hex)
                (root / f"{folder}.meta").write_text(text, encoding="utf-8", newline="\n")
            for chain in chains:
                for source, target in pairwise(chain):
                    (root / source).rename(root / target)
            shas = []
            for part in ac.chunks(metas):
                shas += ac.git(root, "hash-object", "-w", "--", *part).split()
            moved += [
                Entry("100644", s, "0", m)  # scrub:allow git file mode
                for s, m in zip(shas, metas, strict=True)
            ]
            _rewrite(root, [e.path for e in old], moved)
        except BaseException as err:
            with _signals(signal.SIG_IGN):
                try:
                    left = _roll_back(root, prefix, chains, old, new, made, fresh)
                except BaseException as stopped:  # never to be reported as nothing moved
                    left = [f"the rollback stopped ({stopped}): check git status in {root}"]
            if left:
                cause = str(err) or type(err).__name__
                head = f"the move failed ({cause}) and could not be undone"
                raise Stranded([head, *left]) from err
            raise
