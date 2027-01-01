"""What one csproj references, props, targets and imports included; what cannot be read is said.

Usage: imported by csharp_graph.py; no command line of its own.
Not MSBuild: conditions are not evaluated (every reference counts) and only `$(Name)` of a
property set in these files is expanded. Anything else is reported as unresolved.
"""

from __future__ import annotations

import re
from pathlib import Path, PureWindowsPath

import csharp_decls as decls
import csharp_source as cs

# Imports the SDK itself ships; none of them adds a project reference.
VENDOR = tuple(
    f"$({name})"
    for name in (
        "MSBuildToolsPath",
        "MSBuildBinPath",
        "MSBuildExtensionsPath",
        "MSBuildExtensionsPath32",
        "VSToolsPath",
    )
)
AUTOMATIC = ("Directory.Build.props", "Directory.Build.targets")  # MSBuild imports the nearest
ITEMS = ("ProjectReference", "PackageReference", "Reference")
PROPERTY = re.compile(r"\$\((\w+)\)")
LEFT = re.compile(r"[$@%]\(")


def _tag(element) -> str:
    return element.tag.rsplit("}", 1)[-1]


class Evaluation:
    def __init__(self, project: Path, top: Path) -> None:
        self.project, self.top = project, top
        self.lost: list[str] = []
        self.values = {
            "MSBuildProjectDirectory": str(project.parent),
            "MSBuildProjectName": project.stem,
        }
        self.unclear: set[str] = set()  # properties that conditions give different values
        self.items: list[tuple[str, str, str, Path]] = []  # tag, attribute, value, file
        self.seen: set[Path] = set()

    def expand(self, text: str, file: Path) -> str | None:
        here = {"MSBuildThisFileDirectory": f"{file.parent}/"}
        known = {**self.values, **here}

        def value(match: re.Match[str]) -> str:
            return match[0] if match[1] in self.unclear else known.get(match[1], match[0])

        for _ in range(8):  # a property may be made of others
            text, changed = PROPERTY.subn(value, text)
            if not changed:
                break
        return None if LEFT.search(text) else text

    def _define(self, element, file: Path, conditional: bool) -> None:
        name, value = _tag(element), (element.text or "").strip()
        value = self.expand(value, file) if value else value
        if value is None or (conditional and self.values.get(name, value) != value):
            self.unclear.add(name)
        else:
            self.values[name] = value

    def _import(self, element, file: Path) -> None:
        wanted = element.get("Project", "")
        if element.get("Sdk") or wanted.startswith(VENDOR):
            return
        path = self.expand(wanted, file)
        if path is None:
            self.lost.append(f"import {wanted}")
            return
        relative = PureWindowsPath(path).as_posix()
        if "*" in relative:
            found = sorted(file.parent.glob(relative)) if not Path(relative).is_absolute() else []
        else:
            found = [file.parent / relative] if (file.parent / relative).is_file() else []
        if not found and not element.get("Condition"):
            self.lost.append(f"import {wanted}")
        for target in found:
            self.read(target.resolve())

    def _walk(self, parent, file: Path, conditional: bool) -> None:
        for element in parent:
            tag, guarded = _tag(element), conditional or bool(element.get("Condition"))
            if tag == "PropertyGroup":
                for child in element:
                    self._define(child, file, guarded or bool(child.get("Condition")))
            elif tag == "Import":
                self._import(element, file)
            elif tag in ITEMS:
                for attribute in ("Include", "Remove", "Exclude"):
                    if value := element.get(attribute):
                        self.items.append((tag, attribute, value, file))
            else:
                self._walk(element, file, guarded)

    def read(self, file: Path) -> None:
        if file in self.seen:
            return
        self.seen.add(file)
        try:
            tree = decls.xml_root(cs.read(file))
        except (ValueError, OSError) as error:
            self.lost.append(f"{file.name}: not readable XML ({error})")
            return
        self._walk(tree, file, False)

    def _nearest(self, name: str) -> Path | None:
        for folder in (self.project.parent, *self.project.parent.parents):
            if (folder / name).is_file():
                return folder / name
            if folder == self.top:
                break
        return None

    def run(self) -> tuple[str, list[Path], list[str], list[str]]:
        """(assembly name, referenced project files, other references, what stayed unresolved)."""
        props, targets = (self._nearest(name) for name in AUTOMATIC)
        for file in (props, self.project, targets):
            if file:
                self.read(file)
        linked: list[Path] = []
        others: list[str] = []
        for tag, attribute, raw, file in self.items:
            value = self.expand(raw, file)
            if tag == "ProjectReference" and attribute != "Include":
                self.lost.append(f"ProjectReference {attribute} is not evaluated: {raw}")
            elif value is None:
                self.lost.append(f"{tag} {raw}")
            elif attribute == "Include":
                for part in filter(None, (piece.strip() for piece in value.split(";"))):
                    if tag == "ProjectReference":
                        linked += self._projects(part)
                    else:
                        others.append(part.split(",")[0])
        name = self.values.get("AssemblyName") or self.project.stem
        if "AssemblyName" in self.unclear:
            self.lost.append("AssemblyName")
        return name, linked, others, self.lost

    def _projects(self, written: str) -> list[Path]:
        """Item paths are relative to the project, whichever file names them."""
        relative = PureWindowsPath(written).as_posix()
        if "*" not in relative:
            return [(self.project.parent / relative).resolve()]
        if Path(relative).is_absolute():
            self.lost.append(f"ProjectReference {written}")
            return []
        return [path.resolve() for path in sorted(self.project.parent.glob(relative))]
