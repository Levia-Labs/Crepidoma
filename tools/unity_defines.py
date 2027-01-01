"""Which asmdefs the editor compiles now, from the asmdef and what the project defines.

Usage:
    imported by unity_compile.py; it has no command line of its own.
"""

from __future__ import annotations

import re
from pathlib import Path

import unity_asmdef
import unity_packages

CONSTANTS = re.compile(r"<DefineConstants>([^<]*)</DefineConstants>")
# Unity's platform name of the editor, and the symbols every editor compile of tests defines.
EDITOR = "Editor"
EDITOR_DEFINES = {"UNITY_EDITOR", "UNITY_INCLUDE_TESTS"}


def defines_in(csproj: Path) -> set[str]:
    """The symbols Unity wrote into one csproj; none when there is no such file."""
    if not csproj.is_file():
        return set()
    blocks = CONSTANTS.findall(csproj.read_text(encoding="utf-8-sig"))
    return {part.strip() for block in blocks for part in block.split(";") if part.strip()}


def met(constraint: str, defines: set[str]) -> bool:
    """One `defineConstraints` entry: symbols, `!` negations, joined by `||`.

    Anything else is not read here and counts as met, so the csproj decides.
    """
    terms = [term.strip() for term in constraint.split("||") if term.strip()]
    if not terms or "&&" in constraint or "(" in constraint:
        return True
    return any((term.removeprefix("!") in defines) != term.startswith("!") for term in terms)


def _project_defines(graph: unity_asmdef.Graph, name: str, data: dict) -> set[str]:
    """The assembly's own csproj, else every csproj corrected by its `versionDefines`."""
    if own := defines_in(graph.root / f"{name}.csproj"):
        return own
    found = set().union(*(defines_in(path) for path in graph.root.glob("*.csproj")))
    if not found:
        return found
    # "Unity" is the name a version define gives the editor itself.
    present = unity_packages.installed(graph.root) | {"Unity"}
    entries = data.get("versionDefines") or []
    found -= {str(entry.get("define")) for entry in entries}
    return found | {str(e.get("define")) for e in entries if e.get("name") in present}


def excluded(graph: unity_asmdef.Graph, name: str) -> bool:
    """Whether the editor leaves this asmdef out: platform, constraints or untested package."""
    assembly = graph.assemblies.get(name)
    if assembly is None:
        return False
    data = assembly.data
    include = data.get("includePlatforms") or []
    if (include and EDITOR not in include) or EDITOR in (data.get("excludePlatforms") or []):
        return True
    if assembly.test:
        home = assembly.folders[0]
        package = next((n for f, n in graph.packages.items() if home.is_relative_to(f)), None)
        if package and package not in unity_packages.testables(graph.root):
            return True
    constraints = data.get("defineConstraints") or []
    # Without any csproj nothing says what is defined: leave it to the missing-csproj report.
    if not constraints or not (defines := _project_defines(graph, name, data)):
        return False
    return not all(met(str(entry), defines | EDITOR_DEFINES) for entry in constraints)
