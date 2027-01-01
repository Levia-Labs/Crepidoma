"""One asmdef as Unity reads it.

Usage:
    imported by unity_asmdef.py; it has no command line of its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import unity_layout as layout
from unity_packages import guid_of

# What makes an asmdef a test assembly, in the Unity Test Framework's own words.
TEST_CONSTRAINT = "UNITY_INCLUDE_TESTS"
TEST_MARKS = {
    "TestAssemblies",
    "nunit.framework.dll",
    "UnityEngine.TestRunner",
    "UnityEditor.TestRunner",
}


@dataclass
class Assembly:
    name: str
    references: list[str]
    guid: str
    test: bool
    editor_only: bool
    folders: list[Path] = field(default_factory=list)
    auto: bool = True
    data: dict = field(default_factory=dict)


def assembly_of(data: dict, path: Path) -> Assembly:
    listed = [
        str(item)
        for key in ("references", "optionalUnityReferences", "precompiledReferences")
        for item in data.get(key) or []
    ]
    references = list(data.get("references") or [])
    if "TestAssemblies" in (data.get("optionalUnityReferences") or []):
        references += [r for r in layout.TEST_RUNNERS if r not in references]
    return Assembly(
        data.get("name") or path.stem,
        references,
        guid_of(path),
        TEST_CONSTRAINT in (data.get("defineConstraints") or []) or bool(TEST_MARKS & set(listed)),
        data.get("includePlatforms") == ["Editor"],
        [path.parent],
        data.get("autoReferenced") is not False,
        data,
    )
