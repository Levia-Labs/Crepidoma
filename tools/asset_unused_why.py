"""The state of one asset: used, unproven and why, or unused.

Usage: imported by ``asset_unused``; not run on its own.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path, PurePosixPath
from typing import NamedTuple

import asset_common as ac
import asset_index as ai
import asset_shader_reach as reach
import asset_shader_scan as scan
import asset_unused_text as text

# The build's scene list (Unity manual, Build Settings).
SCENE_LIST = f"{ac.SETTINGS}/EditorBuildSettings.asset"
SCENE = ".unity"
# Unity's special folder names whose files are read by path, not by reference.
BY_FOLDER = {
    "streamingassets": "streaming",
    "editor default resources": "editor",
    "gizmos": "editor",
    "editor": "editor",
    "plugins": "plugin",
}
# Files that take effect by being there: compiled, linked or read by name by Unity.
COMPILED = frozenset(
    [
        ".cs",
        ".asmdef",
        ".asmref",
        ".dll",
        ".so",
        ".a",
        ".aar",
        ".jar",
        ".java",
        ".kt",
        ".c",
        ".cpp",
        ".h",
        ".m",
        ".mm",
        ".swift",
        ".jslib",
        ".jspre",
        ".rsp",
        ".bundle",
    ]
)
COMPILED_NAMES = frozenset(("link.xml", "package.json"))
INCLUDES = frozenset((".hlsl", ".cginc", ".glslinc", ".compute"))
# Style sheets and UI documents name other files by path as well as by GUID.
UI_FILES = (".uss", ".uxml", ".tss")
UI_PATH = r"""(url|resource)\([^)]*\)|(src|path)="[^"]*\""""
BUNDLE = r"^[ \t]*assetBundleName:[ \t]*[^ \t\r]"


class Facts(NamedTuple):
    refs: dict[str, Counter[str]]
    code: dict[str, list[str]]
    entries: set[str]
    folders: dict[str, str]
    groups: set[str]
    bundled: set[str]
    ui_names: set[str]
    anywhere: str
    literals: set[str]
    resolved: set[str]
    written: set[str]


def _ui_name(match: str) -> str:
    """The file name inside one ``url(...)`` or ``src="..."``."""
    inner = match.partition("(")[2].rstrip(")") if "(" in match else match.partition("=")[2]
    inner = inner.strip("\"' ").partition("?")[0].partition("#")[0]
    return inner.rpartition("/")[2].casefold()


def facts(root: Path, cfg: ac.Config, survey: reach.Survey, nested: list[str]) -> Facts:
    bundled = ai.grep(root, ["-l", "-E", BUNDLE], ai.meta_specs(cfg.meta_roots))
    ui = ai.grep(root, ["-o", "-E", UI_PATH], scan.specs(*UI_FILES))
    return Facts(
        survey.refs,
        survey.code,
        survey.entries,
        survey.folders,
        scan.group_files(root),
        {row[0] for row in bundled},
        {_ui_name(match) for _, match in ui},
        "binary"
        if survey.binary
        else "submodule"
        if survey.subs
        else "nested-repo"
        if nested
        else "",
        text.literals(root),
        *text.includes(root),
    )


def _blind(path: str, guid: str | None, known: Facts) -> str:
    """Why a file nothing refers to may still be reached, or ''."""
    pure = PurePosixPath(path)
    if reach.resource_names(path):
        return "resources"
    if reach.cover(path, guid, known.entries, known.folders):
        return "addressables"
    if any(f"{p}.meta" in known.bundled for p in (*ai.parents(path), path)):
        return "bundle"
    held = (
        known.refs.get(known.folders.get(d, ""), {}).keys() - {f"{d}.meta"}
        for d in ai.parents(path)
    )
    if any(held):
        return "folder"
    for part in pure.parts[:-1]:
        if why := BY_FOLDER.get(part.casefold()):
            return why
    if not ai.needs_meta(path):
        return "plugin"
    if pure.suffix.lower() in COMPILED or pure.name.lower() in COMPILED_NAMES:
        return "compiled"
    if pure.suffix.lower() in INCLUDES:
        return "include"
    if not guid:
        return "no-meta"
    if pure.name.casefold() in known.ui_names:
        return "ui-path"
    if pure.stem in known.code or {pure.name.casefold(), pure.stem.casefold()} & known.literals:
        return "code-name"
    if any(f"/{path.casefold()}".endswith(f"/{t}") for t in known.written):
        return "include"
    return known.anywhere


def state(root: Path, path: str, guid: str | None, known: Facts) -> tuple[str, str]:
    users = set(known.refs.get(guid, {})) - {path, f"{path}.meta"} if guid else set()
    if users:
        if path.endswith(SCENE) and users == {SCENE_LIST}:
            return "unproven", "build-list"
        if users <= known.groups:
            return "unproven", "addressables"
        return "used", ""
    named = (path, PurePosixPath(path).name, *reach.resource_names(path))
    if any(name in known.code for name in named) or path.casefold() in known.resolved:
        return "used", ""
    if text.endings(path) & known.literals:
        return "used", ""
    why = _blind(path, guid, known)
    return ("unproven", why) if why else ("unused", "")
