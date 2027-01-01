"""Which assembly every C# file of a Unity project compiles into.

An asmdef owns every .cs under its folder except nested assembly folders; an asmref adds its folder
to the assembly it names. Scripts no asmdef owns build into the predefined Assembly-CSharp ones.
Local `file:` packages are compiled like the source roots; the package cache is read only for an
assembly that an asmref extends.

Usage: imported by csharp_csproj.py and csharp_statics.py; no command line of its own.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path, PureWindowsPath
from typing import NamedTuple

from csharp_layout import (
    PREDEFINED,
    TEST_ASSEMBLY,
    UNITY_EDITOR,
    assembly_files,
    is_unity,
    local_package_files,
    package_folders,
    predefined,
    read_asmdef,
    walk,
)

GUID = re.compile(r"^guid:\s*(\w+)", re.M)


class Assemblies(NamedTuple):
    sources: dict[str, list[str]]  # name -> its .cs files as project items
    external: set[str]  # declared outside the source roots: their projects keep their items
    unresolved: set[str]  # of those, the ones whose asmdef is nowhere to be found


def _field(path: Path, key: str) -> str:
    value = read_asmdef(path).get(key)
    return value if isinstance(value, str) else ""


def _guid(asmdef: Path) -> str:
    meta = asmdef.with_name(asmdef.name + ".meta")
    found = (
        GUID.search(meta.read_text(encoding="utf-8", errors="replace")) if meta.is_file() else None
    )
    return found.group(1) if found else ""


def _item(root: Path, path: Path) -> str:
    """A file as MSBuild items name it: relative with Windows separators on every platform."""
    inside = path.is_relative_to(root)
    return str(PureWindowsPath(path.relative_to(root))) if inside else str(path)


def _index(tops: list[tuple[Path, list[str]]]) -> tuple[dict[str, Path], dict[str, str]]:
    """The asmdefs listed: assembly name -> file, and GUID reference -> assembly name."""
    files_by_name: dict[str, Path] = {}
    by_guid: dict[str, str] = {}
    for here, files in tops:
        for file in files:
            if file.endswith(".asmdef") and (name := _field(here / file, "name")):
                files_by_name[name] = here / file
                by_guid[f"GUID:{_guid(here / file)}"] = name
    return files_by_name, by_guid


def _packages(root: Path) -> tuple[dict[str, Path], dict[str, str]]:
    return _index([entry for top in package_folders(root) for entry in walk(top)])


def _own_sources(folder: Path) -> list[Path]:
    """The .cs files under an assembly folder, less those of nested assemblies."""
    found: list[Path] = []
    nested: set[Path] = set()
    for here, files in walk(folder):
        own = here != folder and any(file.endswith((".asmdef", ".asmref")) for file in files)
        if own or here.parent in nested:
            nested.add(here)
        else:
            found += [here / file for file in files if file.endswith(".cs")]
    return found


def assemblies(root: Path) -> Assemblies:
    """Every assembly the project declares or extends, with its .cs files."""
    folders: list[tuple[Path, list[str]]] = []
    defs: dict[Path, Path] = {}
    refs: dict[Path, Path] = {}
    packaged = local_package_files(root)
    for here, files in [*assembly_files(root), *packaged]:
        for name in files:
            if name.endswith(".asmdef"):
                defs[here] = here / name
            elif name.endswith(".asmref"):
                refs[here] = here / name
        folders.append((here, [name for name in files if name.endswith(".cs")]))
    names = {folder: _field(path, "name") for folder, path in defs.items()}
    by_guid = {f"GUID:{_guid(path)}": names[folder] for folder, path in defs.items()}
    declared = set(names.values())
    # A local package's project may list files in ways of its own: its items are kept too.
    external = {names[folder] for folder, _ in packaged if folder in names} - {""}
    cached: tuple[dict[str, Path], dict[str, str]] | None = None
    for folder, path in refs.items():
        target = _field(path, "reference")
        name = by_guid.get(target, target)
        if name and name not in declared:
            cached = cached or _packages(root)  # the cache is walked only when needed
            name = cached[1].get(target, target)
            external.add(name)
        names[folder] = name
    owner: dict[Path, str | None] = {}  # None: no asmdef or asmref at or above
    found: dict[str, list[str]] = {name: [] for name in [*PREDEFINED, *names.values()] if name}
    for here, files in folders:  # os.walk is top-down: a parent is settled before its children
        owner[here] = names[here] if here in names else owner.get(here.parent)
        assembly = owner[here]
        if assembly is None:
            inside = here.is_relative_to(root)
            assembly = predefined(here.relative_to(root).parts) if inside else ""
        if assembly in found:
            found[assembly] += [_item(root, here / name) for name in files]
    unresolved = set()
    for name in external - declared:
        if cached and name in cached[0]:
            found[name] += [_item(root, path) for path in _own_sources(cached[0][name].parent)]
        else:
            unresolved.add(name)
    return Assemblies({name: sorted(files) for name, files in found.items()}, external, unresolved)


def assembly_sources(root: Path) -> dict[str, list[str]]:
    """Assembly name -> its .cs files."""
    return assemblies(root).sources


def unresolved(root: Path) -> list[str]:
    """Assemblies an asmref extends whose asmdef was not found."""
    return sorted(assemblies(root).unresolved)


def _editor_or_test(data: dict) -> bool:
    tests = any(value in (data.get(key) or []) for key, value in TEST_ASSEMBLY.items())
    return tests or data.get("includePlatforms") == [UNITY_EDITOR]


def unshipped(root: Path) -> Callable[[str], bool]:
    """Whether a root-relative .cs file stays out of player builds.

    The nearest asmdef or asmref at or above the file decides, and an `Editor` folder inside it is
    ordinary; Unity's special meaning of that folder holds only in a Unity project, where no
    asmdef owns the file.
    """
    unity = is_unity(root)
    index: list[tuple[dict[str, Path], dict[str, str]]] = []
    known: dict[Path, bool | None] = {}  # None: no asmdef or asmref at or above

    def referenced(target: str) -> bool:
        if not index:
            local = _index(assembly_files(root))
            cached = _packages(root)
            index.append(({**cached[0], **local[0]}, {**cached[1], **local[1]}))
        files, by_guid = index[0]
        file = files.get(by_guid.get(target, target))
        return file is not None and _editor_or_test(read_asmdef(file))

    def decided(folder: Path) -> bool | None:
        if folder not in known:
            if own := next(folder.glob("*.asmdef"), None):
                known[folder] = _editor_or_test(read_asmdef(own))
            elif reference := next(folder.glob("*.asmref"), None):
                known[folder] = referenced(_field(reference, "reference"))
            else:
                known[folder] = None if folder == root else decided(folder.parent)
        return known[folder]

    def skipped(path: str) -> bool:
        verdict = decided((root / path).parent)
        if verdict is None:
            return unity and UNITY_EDITOR in path.split("/")[:-1]
        return verdict

    return skipped


def definitions(root: Path):
    """The project's own asmdefs, what a reference in one of them names, and the packages'.

    The resolver answers None for a GUID no asmdef carries; the package cache is read only then,
    or when the third result, the packages' asmdefs by name, is asked for.
    """
    own, by_guid = _index([*assembly_files(root), *local_package_files(root)])
    cached: list[tuple[dict[str, Path], dict[str, str]]] = []

    def packaged() -> dict[str, Path]:
        if not cached:
            cached.append(_packages(root))
        return cached[0][0]

    def resolve(reference: str) -> str | None:
        if not reference.startswith("GUID:"):
            return reference
        if reference in by_guid:
            return by_guid[reference]
        packaged()
        return cached[0][1].get(reference)

    return own, resolve, packaged
