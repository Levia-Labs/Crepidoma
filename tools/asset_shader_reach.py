"""Whether anything can reach a shader or material: used, unproven or unused, and why.

Usage: imported by ``asset_shaders`` and ``asset_shader_usage``; not run on its own.

A shader is ``used`` when a material has it, a file holds its GUID, a ``.cs`` literal names it, an
Addressables entry covers it or a used shader needs it (UsePass, Fallback, Dependency). It is
``unused`` only when nothing can reach it: Resources, a bundle, binary serialized files, a
``Shader.Find`` on a built name or a submodule nobody searched make it ``unproven``.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import NamedTuple

import asset_common as ac
import asset_index as ai
import asset_shader_scan as scan

# The bundle assignment Unity writes into a .meta; a folder's applies to what is inside.
BUNDLE_RE = re.compile(r"^[ \t]*assetBundleName:[ \t]*\S", re.MULTILINE)
RANK = {"unused": 0, "unproven": 1, "used": 2}


def resource_names(path: str) -> tuple[str, ...]:
    """What ``Resources.Load`` calls the asset: the path below a Resources folder, no suffix."""
    parts = PurePosixPath(path).with_suffix("").parts
    return tuple(
        "/".join(parts[i + 1 :]) for i, p in enumerate(parts[:-1]) if p.casefold() == "resources"
    )


def needles(path: str) -> tuple[str, ...]:
    """The literals that name an asset in code: path, file name, stem and Resources paths."""
    p = PurePosixPath(path)
    return (path, p.name, p.stem, *resource_names(path))


def doubt(root: Path, path: str, binary: list[str], subs: list[str]) -> str:
    """Why an asset with no visible reference may still be reached, or ''."""
    if resource_names(path):
        return "resources"
    metas = (f"{p}.meta" for p in (*ai.parents(path), path))
    if any(BUNDLE_RE.search(ac.read_file(root / m)) for m in metas):
        return "bundle"
    if not path.endswith((".mat", ".shader", ".shadergraph")):
        return "embedded"
    if binary:
        return "binary"
    return "submodule" if subs else ""


def cover(path: str, guid: str | None, entries: set[str], folders: dict[str, str]) -> str:
    """'' when Addressables does not ship the asset, else ``entry`` or ``folder:<dir>``."""
    if guid in entries:
        return "entry"
    for folder in reversed(ai.parents(path)):
        if folders.get(folder) in entries:
            return f"folder:{folder}"
    return ""


def settle(
    deps: Mapping[str, tuple[str, frozenset[str]]], own: Mapping[str, tuple[str, str]]
) -> dict[str, tuple[str, str]]:
    """path -> (state, why) once every shader hands its state on to the shaders it needs.

    ``deps`` maps a path to its shader name and the names it needs, ``own`` to its own state.
    """
    named: dict[str, list[str]] = defaultdict(list)
    for path, (name, _) in deps.items():
        named[name.casefold()].append(path)
    states = dict(own)
    stack = [p for p in states if states[p][0] != "unused"]
    while stack:
        path = stack.pop()
        handed = ("used", "") if states[path][0] == "used" else ("unproven", "dependency")
        for other in (p for n in deps[path][1] for p in named.get(n, [])):
            if RANK[handed[0]] > RANK[states[other][0]]:
                states[other] = handed
                stack.append(other)
    return states


class Survey(NamedTuple):
    materials: dict[str, list[str]]
    refs: dict[str, Counter[str]]
    code: dict[str, list[str]]
    entries: set[str]
    folders: dict[str, str]
    binary: list[str]
    subs: list[str]
    states: dict[str, tuple[str, str]]


def survey(
    root: Path,
    shaders: list[scan.Shader],
    materials: dict[str, list[str]],
    more_guids: Iterable[str] = (),
    more_paths: Iterable[str] = (),
    free: Callable[[str], bool] = lambda _: False,
) -> Survey:
    """One pass of searches over the project for the shaders and any further assets."""
    paths = list(more_paths)
    guids = {s.guid for s in shaders} | set(more_guids)
    wanted = {n for s in shaders for n in (s.name, *resource_names(s.path))}
    wanted |= {n for p in paths for n in needles(p)}
    # Separate git processes that only read: side by side they cost little more than the slowest.
    with ThreadPoolExecutor() as pool:
        jobs = (
            pool.submit(ai.references, root, guids, scan.specs()),
            pool.submit(scan.code_scan, root, wanted),
            pool.submit(scan.addressable_entries, root),
            pool.submit(ai.unsearched, root, scan.FOLDERS),
            pool.submit(ai.submodules, root, scan.FOLDERS),
        )
        refs, (code, built), entries, binary, subs = (j.result() for j in jobs)
    binary = [p for p in binary if not free(p)]  # declared to hold no reference
    folders = scan.folder_guids(root, [*(s.path for s in shaders), *paths])
    anywhere = "binary" if binary else "shader-find" if built else "submodule" if subs else ""
    own = {}
    for s in shaders:
        elsewhere = refs.get(s.guid, {}).keys() - {s.path, f"{s.path}.meta"}
        named = any(n in code for n in (s.name, *resource_names(s.path)))
        if materials.get(s.guid) or elsewhere or named or cover(s.path, s.guid, entries, folders):
            own[s.path] = ("used", "")
            continue
        # With no binary files given, doubt() answers for this shader alone.
        why = doubt(root, s.path, [], []) or anywhere
        own[s.path] = ("unproven", why) if why else ("unused", "")
    states = settle({s.path: (s.name, s.deps) for s in shaders}, own)
    return Survey(materials, refs, code, entries, folders, binary, subs, states)
