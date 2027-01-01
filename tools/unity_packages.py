"""Reading a project's source trees and packages as the Unity Package Manager resolves them.

Usage:
    imported by unity_asmdef.py and unity_compile.py; it has no command line of its own.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path

import unity_common as common
import unity_layout as layout


def walk(top: Path):
    """os.walk without the folders Unity ignores: `~` and dot folders."""
    for folder, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.endswith("~") and not d.startswith("."))
        yield Path(folder), dirs, sorted(files)


def read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def shown(path: Path, root: Path) -> str:
    """A path for a message: from the project root when it is inside."""
    return (path.relative_to(root) if path.is_relative_to(root) else path).as_posix()


def load_json(path: Path, root: Path) -> dict:
    """A file Unity has to parse to compile: one it cannot read fails the run."""
    data = read_json(path)
    if data is None:
        raise common.UnityError(f"{shown(path, root)} is not a valid JSON object", 1)
    return data


def guid_of(path: Path) -> str:
    meta = Path(f"{path}.meta")
    if not meta.is_file():
        return ""
    match = re.search(r"^guid:\s*(\w+)", meta.read_text(encoding="utf-8", errors="replace"), re.M)
    return match[1] if match else ""


def _manifest(root: Path) -> dict:
    path = root / layout.MANIFEST
    return load_json(path, root) if path.is_file() else {}


def testables(root: Path) -> set[str]:
    """Packages whose tests the project asked Unity to compile."""
    return set(_manifest(root).get("testables") or [])


def installed(root: Path) -> set[str]:
    """Names of the packages the project has: manifest, lock file and embedded folders."""
    lock = read_json(root / layout.PACKAGES_LOCK) or {}
    folder = root / layout.PACKAGES
    inside = folder.iterdir() if folder.is_dir() else ()
    names = {entry.name for entry in inside if entry.is_dir()}
    for source in (_manifest(root), lock):
        names.update(source.get("dependencies") or {})
    return names


def local_packages(root: Path) -> dict[Path, str]:
    """Folder (or tarball) and name of each `file:` dependency of the manifest."""
    found = {}
    for name, value in (_manifest(root).get("dependencies") or {}).items():
        # An embedded package of the same name is the one Unity uses.
        if (
            not str(value).startswith(layout.LOCAL_PACKAGE)
            or (root / layout.PACKAGES / name).is_dir()
        ):
            continue
        # Unity resolves the path from the Packages folder.
        path = (root / layout.PACKAGES / str(value)[len(layout.LOCAL_PACKAGE) :]).resolve()
        if not path.exists():
            raise common.UnityError(f"{layout.MANIFEST}: local package {name} is not there", 1)
        found[path] = name
    return found


def nested_claims(top: Path, name: str, guid: str) -> dict[Path, str]:
    """Folders below `top` that an inner asmdef or asmref takes away from `name`."""
    found = {}
    for folder, _, files in walk(top):
        for file in files:
            if folder != top and file.endswith((".asmdef", ".asmref")):
                data = read_json(folder / file) or {}
                claim = str(data.get("name") or data.get("reference") or file)
                found[folder] = name if claim == f"GUID:{guid}" else claim
    return found


def cached_assemblies(root: Path) -> dict[str, Path]:
    """Name and file of every asmdef Unity unpacked into its package cache."""
    found = {}
    for folder, _, files in walk(root / layout.PACKAGE_CACHE):
        for file in files:
            if file.endswith(".asmdef") and (data := read_json(folder / file)) is not None:
                found[str(data.get("name") or Path(file).stem)] = folder / file
    return found


def ignored_inputs(folder: Path, host: common.Host) -> bool:
    """Whether git is blind to something the compiler reads here, or has no repository."""
    command = ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "-z"]
    code, output = host.run(command, cwd=folder)
    return bool(code) or any(n.endswith(layout.COMPILER_INPUTS) for n in output.split("\0"))


def changed(packages: list[Path], host: common.Host, against: str | None = None) -> list[str]:
    """Changed files of the local package folders, as absolute paths.

    A folder git cannot compare (no repository, gitignored, or a repository without that
    revision) counts whole: the input key then decides whether it is built again.
    """
    found = []
    for package in packages:
        if not package.is_dir():
            continue
        names = None
        if not ignored_inputs(package, host):
            # A revision the package's own repository lacks raises: count it whole too.
            with contextlib.suppress(common.UnityError):
                names = common.changed_files(package, host, against)
        if names is None:
            names = [
                (folder / f).relative_to(package).as_posix()
                for folder, _, files in walk(package)
                for f in files
            ]
        found += [(package / name).as_posix() for name in names]
    return found
