"""The file-reading half of the shader tools: shaders, materials, code literals, Addressables.

Usage: imported by the ``asset_shader*`` tools; not run on its own.

Searches over all materials or scripts are single ``git grep`` calls through ``asset_index``.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import asset_common as ac
import asset_index as ai
import asset_shader_parse as sp

# The extensions and serialized field names here are Unity's own.
FOLDERS = (ac.ASSETS, ac.PACKAGES, ac.SETTINGS)
SHADER_SUFFIXES = (".shader", ".shadergraph")
INCLUDE_SUFFIXES = (".hlsl", ".cginc")
SHADER_LINE_RE = re.compile(r'^\s*Shader\s+"([^"]+)"', re.MULTILINE)
GRAPH_PATH_RE = re.compile(r'"m_Path":\s*"([^"]*)"')
MAT_SHADER = r"m_Shader:[ \t]*\{[^}]*guid: [0-9a-f]{32}"
# A serialized Material document: class id 21 in Unity's class ID reference.
MATERIAL_DOC = "^--- !u!21 "
# Shader.Find with anything but one plain literal may reach any shader by a name built at run time.
BUILT_FIND_RE = re.compile(r'\bShader\.Find\b(?!\s*\(\s*"[^"\\]*"\s*\))')
# Addressables group assets list entries under this field, wherever they are saved.
GROUP_FIELD = "m_SerializeEntries:"


@dataclass(frozen=True)
class Shader:
    path: str
    name: str
    guid: str
    deps: frozenset[str] = frozenset()


def specs(*suffixes: str) -> list[str]:
    """Pathspecs of the project folders, or of the files with these suffixes in them."""
    if not suffixes:
        return [f":(literal){folder}" for folder in FOLDERS]
    return [f":(glob){folder}/**/*{s}" for folder in FOLDERS for s in suffixes]


def listing(root: Path) -> list[str]:
    return sorted(ai.present(root, *FOLDERS))


def shader_name(path: str, text: str) -> str | None:
    """The name ``Shader.Find`` uses, or None when the file declares none."""
    if path.endswith(".shadergraph"):
        match = GRAPH_PATH_RE.search(text)
        return f"{match.group(1)}/{Path(path).stem}" if match and match.group(1) else None
    match = SHADER_LINE_RE.search(text)
    return match.group(1) if match else None


def list_shaders(root: Path, files: list[str], index: ai.GuidIndex) -> list[Shader]:
    """Every shader asset with both a name and a GUID."""
    found = []
    for path in (f for f in files if f.endswith(SHADER_SUFFIXES)):
        guid = index.guid_of(path)
        text = ac.read_file(root / path)
        name = shader_name(path, text)
        if guid and name:
            deps = sp.dependencies(text) if path.endswith(".shader") else frozenset()
            found.append(Shader(path, name, guid, deps))
    return found


def material_shaders(root: Path) -> dict[str, list[str]]:
    """shader guid -> sorted files holding a material with it: ``.mat`` or an embedding asset."""
    either = ["-o", "-E", "-e", MAT_SHADER, "-e", MATERIAL_DOC]
    rows = ai.grep(root, either, specs(*ai.SERIALIZED))
    docs = {path for path, match in rows if match.startswith("---")}
    found: dict[str, set[str]] = defaultdict(set)
    for path, match in rows:
        if not match.startswith("---") and (path.endswith(".mat") or path in docs):
            found[match[-32:]].add(path)
    return {guid: sorted(paths) for guid, paths in found.items()}


def code_scan(root: Path, needles: set[str]) -> tuple[dict[str, list[str]], bool]:
    """(needle -> the ``.cs`` files holding it as a whole literal, whether a name is built)."""
    wanted = {n for n in needles if n and "\n" not in n}
    # Every line with a quote, cut here: thousands of patterns are far too slow for git grep. Any
    # two neighbouring quotes count, so a stray '"' cannot shift a literal out of sight.
    found: dict[str, set[str]] = defaultdict(set)
    built = False
    for path, line in ai.grep(root, ["-F", "-e", '"', "-e", "Shader.Find"], specs(".cs")):
        built = built or bool(BUILT_FIND_RE.search(line))
        for needle in wanted.intersection(line.rstrip("\r").split('"')[1:-1]):
            found[needle].add(path)
    return {needle: sorted(paths) for needle, paths in found.items()}, built


def literal_hits(root: Path, needles: set[str]) -> dict[str, list[str]]:
    """needle -> the ``.cs`` files holding it as a whole string literal."""
    return code_scan(root, needles)[0]


def group_files(root: Path) -> set[str]:
    """The Addressables group assets."""
    return {row[0] for row in ai.grep(root, ["-l", "-F", "-e", GROUP_FIELD], specs(".asset"))}


def addressable_entries(root: Path) -> set[str]:
    """Every GUID an Addressables group names as an entry."""
    groups = group_files(root)
    if not groups:
        return set()
    entry = r"m_GUID:[ \t]*[0-9a-f]{32}"
    rows = ai.grep(root, ["-o", "-E", entry], specs(".asset"))
    return {match[-32:] for path, match in rows if path in groups}


def folder_guids(root: Path, paths: list[str]) -> dict[str, str]:
    """folder -> GUID for every folder above the paths, from the folder's own ``.meta``."""
    found = {}
    for folder in {d for p in paths for d in ai.parents(p)}:
        guid = ai.parse_guid(ac.read_file(root / f"{folder}.meta"))
        if guid:
            found[folder] = guid
    return found
