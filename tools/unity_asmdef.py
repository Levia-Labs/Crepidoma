"""Which assembly owns which source, read from asmdef and asmref files as Unity reads them.

Usage:
    imported by unity_compile.py and unity_filter.py; it has no command line of its own.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import unity_common as common
import unity_layout as layout
from unity_assembly import Assembly, assembly_of
from unity_packages import (
    cached_assemblies,
    guid_of,
    load_json,
    local_packages,
    nested_claims,
    shown,
    walk,
)

# Unity's predefined assemblies in its compile order, each with those it may use.
PREDEFINED_USES = {
    "Assembly-CSharp-firstpass": (),
    "Assembly-CSharp": ("Assembly-CSharp-firstpass",),
    "Assembly-CSharp-Editor-firstpass": ("Assembly-CSharp-firstpass",),
    "Assembly-CSharp-Editor": (
        "Assembly-CSharp-firstpass",
        "Assembly-CSharp",
        "Assembly-CSharp-Editor-firstpass",
    ),
}
PREDEFINED = tuple(PREDEFINED_USES)


def _by_guid(definitions: dict[str, Path]) -> dict[str, str]:
    return {guid: name for name, path in definitions.items() if (guid := guid_of(path))}


def build_order(names: set[str], deps: dict[str, set[str]]) -> list[str]:
    """Dependencies first; `deps` maps a name to the names it references."""
    ordered: list[str] = []
    seen: set[str] = set()

    def visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for dep in sorted(deps.get(name, ())):
            if dep in names:
                visit(dep)
        ordered.append(name)

    for name in sorted(names):
        visit(name)
    return ordered


@dataclass
class Graph:
    root: Path
    assemblies: dict[str, Assembly]
    claims: dict[Path, str]
    # Local package folders by name, and package-cache folders an asmref adds files to.
    packages: dict[Path, str] = field(default_factory=dict)
    borrowed: dict[str, Path] = field(default_factory=dict)

    @cached_property
    def cached(self) -> dict[str, Path]:
        """Name and asmdef of the assemblies in Unity's package cache."""
        return cached_assemblies(self.root)

    def references(self, name: str) -> list[str]:
        """Referenced assembly names, `GUID:` entries mapped back to names."""
        if name not in self.assemblies:
            return []
        listed = self.assemblies[name].references
        by_guid = {a.guid: a.name for a in self.assemblies.values() if a.guid}
        if any(r.startswith("GUID:") and r[5:] not in by_guid for r in listed):
            by_guid = _by_guid(self.cached) | by_guid
        out = [by_guid.get(r[5:], "") if r.startswith("GUID:") else r for r in listed]
        return [ref for ref in out if ref]

    def depends(self, name: str) -> list[str]:
        """What an assembly may use: its asmdef's references, or Unity's fixed rule."""
        if name not in PREDEFINED_USES:
            return self.references(name)
        editor = "-Editor" in name
        auto = [
            a.name
            for a in self.assemblies.values()
            if a.auto and not a.test and (editor or not a.editor_only)
        ]
        return [*PREDEFINED_USES[name], *sorted(auto)]

    def owner(self, file: str | Path) -> str | None:
        """The deepest asmdef or asmref above the file, else a predefined assembly under Assets."""
        path = self.root / file
        for folder in path.parents:
            if folder in self.claims:
                return self.claims[folder]
        parts = path.relative_to(self.root).parts if path.is_relative_to(self.root) else ()
        if not parts or parts[0] != layout.ASSETS:
            return None
        name = "Assembly-CSharp-Editor" if layout.EDITOR_FOLDER in parts else "Assembly-CSharp"
        return name + ("-firstpass" if parts[:2] in layout.FIRSTPASS else "")

    def sources(self, name: str) -> list[Path]:
        """Every .cs on disk that Unity would put in the assembly, new files included."""
        predefined = name in PREDEFINED
        assembly = self.assemblies.get(name)
        tops = [self.root / layout.ASSETS] if predefined else (assembly.folders if assembly else [])
        found: set[Path] = set()
        for top in tops:
            for folder, dirs, files in walk(top):
                dirs[:] = [d for d in dirs if self.claims.get(folder / d, name) == name]
                found.update(folder / f for f in files if f.endswith(".cs"))
        if predefined:
            found = {f for f in found if self.owner(f) == name}
        return sorted(found)

    def test_mode(self, file: str | Path) -> str | None:
        """`edit` or `play` when the file is in a place Unity runs tests from, else None."""
        name = self.owner(file)
        if name in self.assemblies:
            assembly = self.assemblies[name]
            return ("edit" if assembly.editor_only else "play") if assembly.test else None
        # Without an asmdef only the predefined editor assembly can hold tests.
        return "edit" if name and "-Editor" in name else None

    def dependents(self, names: set[str]) -> set[str]:
        seen = set(names)
        while True:
            every = [*self.assemblies, *PREDEFINED]
            more = {n for n in every if n not in seen and seen & set(self.depends(n))}
            more = {n for n in more if n in self.assemblies or self.sources(n)}
            if not more:
                return seen - names
            seen |= more

    def cycle(self) -> list[str]:
        """One loop of asmdef references, its first name repeated; Unity rejects any."""
        path: list[str] = []
        clear: set[str] = set()

        def visit(name: str) -> list[str]:
            if name in path:
                return [*path[path.index(name) :], name]
            if name in clear:
                return []
            path.append(name)
            for ref in sorted(self.references(name)):
                if ref in self.assemblies and (loop := visit(ref)):
                    return loop
            clear.add(path.pop())
            return []

        return next((loop for name in sorted(self.assemblies) if (loop := visit(name))), [])

    def reaches_all(self, file: str) -> bool:
        """Whether a change to this file can break any assembly."""
        if file in layout.COMPILER_SETTINGS or file.endswith((".dll", ".dll.meta", ".rsp")):
            return True
        # Without the asmdef its files now belong to somebody else.
        return file.endswith((".asmdef", ".asmref")) and not (self.root / file).is_file()

    def plan(
        self,
        asm: Iterable[str],
        files: Iterable[str],
        tests: bool = True,
        dependents: bool = False,
    ) -> set[str]:
        """The assemblies to compile for the named assemblies and files."""
        names = set(asm)
        for file in files:
            if self.reaches_all(file):
                names |= set(self.assemblies) | {p for p in PREDEFINED if self.sources(p)}
            elif file.endswith((".cs", ".asmdef", ".asmref")):
                names.add(self.owner(file) or "")
        names.discard("")
        if dependents:
            names |= self.dependents(names)
        elif tests:
            names |= {
                a.name
                for a in self.assemblies.values()
                if a.test and names & set(self.references(a.name))
            }
        return names

    def stale(self, names: set[str], built: Path) -> set[str]:
        """Referenced assemblies with a source newer than the editor's last DLL of them."""
        seen: set[str] = set()
        queue = list(names)
        while queue:
            for ref in self.depends(queue.pop()):
                known = ref in self.assemblies or ref in PREDEFINED_USES
                if known and ref not in seen and ref not in names:
                    seen.add(ref)
                    queue.append(ref)
        out = set()
        for name in seen:
            dll = built / f"{name}.dll"
            if dll.is_file() and any(
                s.stat().st_mtime > dll.stat().st_mtime for s in self.sources(name)
            ):
                out.add(name)
        return out


def _borrow(graph: Graph, ref: str) -> str | None:
    """Take up the package-cache assembly an asmref adds files to, under its name."""
    name = _by_guid(graph.cached).get(ref[5:]) if ref.startswith("GUID:") else ref
    if name not in graph.cached:
        return None
    if name not in graph.assemblies:
        path = graph.cached[name]
        assembly = assembly_of(load_json(path, graph.root), path)
        graph.assemblies[name] = assembly
        graph.borrowed[name] = path.parent
        graph.claims.update(nested_claims(path.parent, name, assembly.guid))
        graph.claims[path.parent] = name
    return name


def scan(root: Path) -> Graph:
    root = root.resolve()
    assemblies: dict[str, Assembly] = {}
    definitions: dict[str, Path] = {}
    claims: dict[Path, str] = {}
    refs: list[tuple[Path, str]] = []
    packages = local_packages(root)
    tops = [root / top for top in layout.SOURCE_ROOTS]
    tops += [p for p in packages if not any(p.is_relative_to(t) for t in tops)]
    for top in tops:
        for folder, _, files in walk(top):
            for file in files:
                path = folder / file
                if file.endswith(".asmref"):
                    ref = str(load_json(path, root).get("reference", ""))
                    refs.append((folder, ref))
                if file.endswith(".asmdef"):
                    assembly = assembly_of(load_json(path, root), path)
                    other = definitions.setdefault(assembly.name, path)
                    if other != path:
                        both = f"{shown(other.parent, root)} and {shown(folder, root)}"
                        message = f"two assemblies are named {assembly.name}: {both}"
                        raise common.UnityError(message, 1)
                    assemblies[assembly.name] = assembly
                    claims[folder] = assembly.name
    graph = Graph(root, assemblies, claims, packages)
    by_guid = {a.guid: a.name for a in assemblies.values() if a.guid}
    for folder, ref in refs:
        name = by_guid.get(ref[5:]) if ref.startswith("GUID:") else ref
        if name not in assemblies:
            name = _borrow(graph, ref)
        if name:
            assemblies[name].folders.append(folder)
            claims[folder] = name
    return graph
