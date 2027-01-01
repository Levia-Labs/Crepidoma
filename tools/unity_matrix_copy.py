"""Give one editor version its own copy of a project, local packages included.

Usage:
    imported by unity_matrix.py; it has no command line of its own.

An editor writes into every `file:` package it opens, so each one is copied beside the project's
copy and the copy's manifest and lock file point there. The originals are only read.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
from pathlib import Path

import unity_common as common
import unity_layout as layout
import unity_packages

# The copy's own folder for the local packages that lie outside its project folders.
LOCAL_FOLDER = "MatrixPackages"
MEGABYTE = 1024 * 1024


class PackageError(Exception):
    """A local package that cannot be brought into the copy."""


def unlock(top: Path) -> None:
    """Let a copy be written: version control leaves files read-only, and copies keep that bit."""
    for path in (top, *top.rglob("*")):
        path.chmod(path.stat().st_mode | stat.S_IWRITE)


def skipped(folder: str, names: list[str], outside: set[Path]) -> list[str]:
    """Entries a package copy leaves out: history, the project and cache, links back upwards."""
    here = Path(folder).resolve()
    found = []
    for name in names:
        path = Path(folder) / name
        real = path.resolve()
        if name == ".git" or real in outside or (path.is_dir() and here.is_relative_to(real)):
            found.append(name)
    return found


def check_size(target: Path, outside: set[Path], limit: int) -> None:
    def unreadable(error: OSError) -> None:
        raise error

    total = target.stat().st_size if target.is_file() else 0
    walked = () if target.is_file() else os.walk(target, onerror=unreadable, followlinks=True)
    for folder, dirs, files in walked:
        left_out = set(skipped(folder, [*dirs, *files], outside))
        dirs[:] = [name for name in dirs if name not in left_out]
        total += sum((Path(folder) / f).stat().st_size for f in files if f not in left_out)
        if total > limit:
            break
    if total > limit:
        raise PackageError(f"over {limit // MEGABYTE} MB")


def bring(target: Path, place: Path, outside: set[Path], limit: int) -> None:
    """Copy one package folder or tarball."""
    try:
        check_size(target, outside, limit)
        if target.is_file():
            place.parent.mkdir(parents=True)
            shutil.copy2(target, place)
        else:
            ignore = lambda folder, names: skipped(folder, names, outside)  # noqa: E731
            shutil.copytree(target, place, ignore=ignore)
        unlock(place)
    except (OSError, RecursionError) as error:
        raise PackageError(f"unreadable ({error})") from None


def localise(project: Path, copy: Path, outside: set[Path], limit: int) -> None:
    """Point every `file:` reference of the copy's manifest and lock file into the copy."""
    manifest = copy / layout.MANIFEST
    if not manifest.is_file():
        return
    data = unity_packages.load_json(manifest, copy)
    wanted = data.get("dependencies") or {}
    folders = [(project / name).resolve() for name in layout.PROJECT_FOLDERS]
    places: dict[Path, Path] = {}

    def local(name: str, value: str) -> str:
        # An embedded package of the same name is the one Unity uses.
        if (project / layout.PACKAGES / common.safe_name(name)).is_dir():
            return layout.LOCAL_PACKAGE + name
        given = value.removeprefix(layout.LOCAL_PACKAGE).removeprefix("//")
        given = given[1:] if re.match(r"/[A-Za-z]:", given) else given
        # Unity resolves the path from the Packages folder.
        target = (project / layout.PACKAGES / given).resolve()
        try:
            if not target.exists():
                raise PackageError("missing")
            if any(target.is_relative_to(folder) for folder in folders):
                place = copy / target.relative_to(project)
            else:
                if target not in places:
                    place = copy / LOCAL_FOLDER / str(len(places)) / (target.name or "root")
                    bring(target, place, outside, limit)
                    places[target] = place
                place = places[target]
        except (PackageError, OSError) as error:
            raise PackageError(f"package {name}: {error}") from None
        return (
            layout.LOCAL_PACKAGE + Path(os.path.relpath(place, copy / layout.PACKAGES)).as_posix()
        )

    for name, value in wanted.items():
        if str(value).startswith(layout.LOCAL_PACKAGE):
            wanted[name] = local(name, value)
    write(manifest, data)

    lock = copy / layout.PACKAGES_LOCK
    if not lock.is_file():
        return
    held = unity_packages.read_json(lock)
    if held is None:
        lock.unlink()  # the editor writes a new one
        return
    entries = held.get("dependencies") or {}
    for name, entry in list(entries.items()):
        value = str(entry.get("version", ""))
        if not value.startswith(layout.LOCAL_PACKAGE):
            continue
        if str(wanted.get(name, "")).startswith(layout.LOCAL_PACKAGE):
            entry["version"] = wanted[name]
            continue
        try:
            entry["version"] = local(name, value)
        except PackageError:
            del entries[name]  # left over from a package the manifest no longer has
    write(lock, held)


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def mirror(project: Path, copy: Path, cache: Path, limit: int) -> None:
    """Make the copy's source folders those of the project; everything else in it stays."""
    for name in (*layout.PROJECT_FOLDERS, LOCAL_FOLDER):
        if (copy / name).exists():
            unlock(copy / name)  # what a failed run left may still be read-only
            shutil.rmtree(copy / name)
    for name in layout.PROJECT_FOLDERS:
        if (project / name).is_dir():
            shutil.copytree(project / name, copy / name)
            unlock(copy / name)
    localise(project, copy, {project.resolve(), cache.resolve()}, limit)
