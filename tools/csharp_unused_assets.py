"""Where scenes, prefabs, views and data files still point at C# that is going away.

Usage: imported by csharp_unused.py; no command line of its own.
"""

from __future__ import annotations

import re

import csharp_unused_search as search
from csharp_names import spelled
from csharp_text import normalise
from csharp_unused_tree import Tree

# Unity's text-serialized asset types: a script is named by GUID, a callback by these YAML keys.
UNITY_YAML = [
    "unity",
    "prefab",
    "asset",
    "controller",
    "overrideController",
    "anim",
    "playable",
    "mat",
    "meta",
    "signal",
    "preset",
]
# Views and data that name types and members: XAML, Razor, UXML, link.xml and configuration.
DATA = [
    *("json", "xml", "xaml", "axaml", "razor", "cshtml", "uxml", "config", "resx", "props"),
    *("targets", "csproj", "nuspec", "plist", "ruleset", "settings", "manifest"),
    *("txt", "csv", "yaml", "yml"),
]
METHOD_KEYS = ("m_MethodName", "functionName", "methodName")  # UnityEvent and AnimationEvent
ACCESSOR = re.compile(r"^[gs]et_")  # how a UnityEvent names a property it sets
OBJECT_NAME = re.compile(r"^\s*m_Name:")  # an object's name in the editor, never a type


def _words(line: str) -> set[str]:
    return set(re.findall(r"\w+", normalise(line)))


def _unity(line: str, guids: dict, names: search.Names) -> list[tuple[str, str]]:
    found = [(name, "script GUID") for guid, name in guids.items() if guid in line]
    for key in METHOD_KEYS:
        if match := re.search(rf"\b{key}:\s*(\w+)\s*$", line):
            member = ACCESSOR.sub("", match[1])
            if member in names.members or member in names.every:
                found.append((member, "Unity event"))
    if match := re.search(r"^\s*value:\s*(\w+)\s*$", line):  # a prefab override of an event
        member = ACCESSOR.sub("", match[1])
        if member in names.members or member in names.every:
            found.append((member, "prefab override"))
    if not OBJECT_NAME.match(line):  # a serialised type string may sit under any key
        found += [(name, "named in an asset") for name in sorted(_words(line) & names.types)]
    return found


def _data(path: str, line: str, names: search.Names) -> list[tuple[str, str]]:
    if path.endswith(".csproj") and "<Compile " in line:
        return []  # a generated list of the files themselves
    if path.endswith(".json"):
        line = " ".join(re.findall(r'"([^"]*)"', line))
    words = _words(line) & (names.types | names.every)
    words |= {space for space in names.namespaces if spelled(space).search(line)}
    return [(name, "in a view or data file") for name in sorted(words)]


def hits(
    tree: Tree, unity: bool, guids: dict[str, str], names: search.Names, gone: set[str]
) -> list[tuple[str, int, str, str]]:
    """(path, line, name, how) outside the files that go away; unread files go to the tree."""
    found: list[tuple[str, int, str, str]] = []
    lost: dict[str, str] = {}
    words = sorted(names.types | names.every)
    if unity and (guids or words or names.members):
        overrides = (f"value: (set_)?{member}" for member in sorted(names.members))
        needles = [*guids, *words, *(f"{key}:" for key in METHOD_KEYS), *overrides]
        rows, unread = tree.grep(needles, UNITY_YAML)
        lost.update(unread)
        found += [
            (path, number, name, how)
            for path, number, line in rows
            if path not in gone
            for name, how in _unity(line, guids, names)
        ]
    spaces = [space.replace(".", "\\.") for space in sorted(names.namespaces)]
    if words or spaces:
        rows, unread = tree.grep([*words, *spaces], DATA)
        lost.update(unread)
        found += [
            (path, number, name, how)
            for path, number, line in rows
            if path not in gone
            for name, how in _data(path, line, names)
        ]
    tree.missing.update({path: why for path, why in lost.items() if path not in gone})
    return found
