"""Which files of an install folder a sync may touch, and how it writes them.

Usage: imported by ``asset_mods``; not run on its own.

A kept entry is a name, matching anywhere, or a relative path from the top of the two folders.
A link or junction in the install folder is never written or deleted through, and what a kept
link points to stays kept.
"""

from __future__ import annotations

import filecmp
import fnmatch
import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import NamedTuple

import asset_common as ac
import asset_index as ai


def is_kept(parts: list[str] | tuple[str, ...], keep: tuple[str, ...]) -> bool:
    """A kept name anywhere in ``parts``, or a kept path they start with, in any letter case."""
    lower = [p.casefold() for p in parts]
    for entry in keep:
        wanted = entry.casefold().split("/")
        if wanted[0] in lower if len(wanted) == 1 else lower[: len(wanted)] == wanted:
            return True
    return False


def safe_relative(
    rel: str, keep: tuple[str, ...], exclude: tuple[str, ...], sub: str = ""
) -> str | None:
    """A normalised relative path a sync may touch, or None; ``sub`` is where ``rel`` starts."""
    text = rel.replace("\\", "/")
    parts = text.split("/")
    # Windows drops trailing dots and blanks, so "name." would reach the folder "name".
    if any(not p or p[-1] in ". " or ":" in p for p in parts):
        return None
    if is_kept([*(sub.split("/") if sub else []), *parts], keep):
        return None
    if any(fnmatch.fnmatch(parts[-1].lower(), pattern.lower()) for pattern in exclude):
        return None
    return text


def unmatched(keep: tuple[str, ...], bases: tuple[Path, ...]) -> list[str]:
    """The kept entries that no file or folder below any of the bases matches."""
    left = {k.casefold(): k for k in keep}
    for base in bases if left else ():
        for top, dirs, names in os.walk(base):
            for name in (*dirs, *names):
                rel = Path(top, name).relative_to(base).as_posix().casefold()
                # A name matches at any depth, a path only from the top.
                left.pop(rel, None)
                if "/" not in name:
                    found = left.get(name.casefold())
                    if found is not None and "/" not in found:
                        del left[name.casefold()]
    return list(left.values())


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def linked(base: Path, rel: str) -> bool:
    """True when a part of ``rel`` below ``base`` is a symlink or a junction."""
    for part in rel.split("/"):
        base = base / part
        if is_link(base):
            return True
    return False


def kept_targets(install: Path, keep: tuple[str, ...]) -> list[Path]:
    """Where kept paths and kept links lead: those places are kept too."""
    found = [(install / k).resolve() for k in keep if "/" in k and (install / k).exists()]
    for top, dirs, _ in os.walk(install):
        paths = [Path(top, d) for d in dirs]
        links = (p for p in paths if is_link(p))
        found += [p.resolve() for p in links if is_kept(p.relative_to(install).parts, keep)]
        dirs[:] = [p.name for p in paths if not is_link(p)]
    return found


class State(NamedTuple):
    missing: list[str]
    differs: list[str]
    extra: list[str]
    conflicts: list[str]
    linked: list[str]
    same: int


class Sync:
    """One source and install pair under the configured safety rules."""

    def __init__(self, source: Path, install: Path, cfg: ac.Config, base: Path, sub: str = ""):
        self.source, self.install, self.cfg, self.sub = source, install, cfg, sub
        self.kept = kept_targets(base, cfg.mods_keep)

    def plain(self, rel: str) -> str | None:
        return safe_relative(rel, self.cfg.mods_keep, self.cfg.mods_exclude, self.sub)

    def safe(self, rel: str) -> str | None:
        """``rel`` normalised when the install copy may be written or deleted, else None."""
        rel = self.plain(rel)
        if rel is None or linked(self.install, rel):
            return None
        # The file system's own spelling: a short name must not reach a kept folder.
        real = (self.install / rel).resolve()
        if not real.is_relative_to(self.install):
            return None
        if self.plain(real.relative_to(self.install).as_posix()) is None:
            return None
        return None if any(real.is_relative_to(k) for k in self.kept) else rel

    def conflict(self, rel: str) -> bool:
        """A folder where the file goes, or a file where one of its folders goes."""
        if (self.install / rel).is_dir():
            return True
        return any((self.install / p).is_file() for p in ai.parents(rel))

    def files(self, folder: Path) -> list[str]:
        """Files below ``folder``; links in the install folder are not followed."""
        found = []
        for top, dirs, names in os.walk(folder):
            if folder == self.install:
                dirs[:] = [d for d in dirs if not is_link(Path(top, d))]
            paths = (Path(top, n) for n in names)
            found += [p.relative_to(folder).as_posix() for p in paths if p.is_file()]
        return sorted(rel for rel in found if self.plain(rel))

    def classify(self) -> State:
        state = State([], [], [], [], [], 0)
        same = 0
        for rel in self.files(self.source):
            target = self.install / rel
            if self.safe(rel) is None:
                state.linked.append(rel)
            elif self.conflict(rel):
                state.conflicts.append(rel)
            elif not target.is_file():
                state.missing.append(rel)
            elif not same_file(self.source / rel, target):
                state.differs.append(rel)
            else:
                same += 1
        # Extras only below a top folder the source also has: logs and the like are not ours.
        state.extra.extend(
            rel
            for rel in self.files(self.install)
            if "/" in rel
            and self.safe(rel)
            and (self.source / rel.split("/")[0]).is_dir()
            and not (self.source / rel).is_file()
        )
        return state._replace(same=same)

    def copy(self, rel: str, backup: Path, apply: bool) -> bool:
        """Copy one source file over its install copy; False when they are already equal."""
        source, target = self.source / rel, self.install / rel
        if target.is_file() and same_file(source, target):
            return False
        if apply:
            if target.is_file():
                _write(target, backup / rel)
            _write(source, target)
        return True

    def delete(self, rel: str, backup: Path) -> None:
        target = self.install / rel
        _write(target, backup / rel)
        target.chmod(stat.S_IMODE(target.stat().st_mode) | stat.S_IWRITE)
        target.unlink()


def same_file(source: Path, target: Path) -> bool:
    """False also for a file that cannot be read: copying it then fails by name."""
    try:
        return filecmp.cmp(source, target, shallow=False)
    except OSError:
        return False


def _write(source: Path, target: Path) -> None:
    """Put the content and time of ``source`` at ``target``, writable, in one step or not at all."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".sync-", dir=target.parent)
    os.close(handle)
    part = Path(name)
    try:
        shutil.copyfile(source, part)
        info = source.stat()
        os.utime(part, ns=(info.st_atime_ns, info.st_mtime_ns))
        part.chmod(stat.S_IMODE(info.st_mode) | stat.S_IWRITE)
        old = stat.S_IMODE(target.stat().st_mode) if target.is_file() else None
        if old is not None:
            target.chmod(old | stat.S_IWRITE)  # Windows does not replace a read-only file
        try:
            part.replace(target)
        except OSError:
            if old is not None:
                target.chmod(old)
            raise
    finally:
        if part.exists():
            part.chmod(stat.S_IREAD | stat.S_IWRITE)
            part.unlink()
