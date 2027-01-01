"""Who uses a shader: its materials, what references each one, and whether anything keeps it.

Usage: asset_shader_usage.py SHADER [--project DIR] [--folder FOLDER] [--dead] [--report FILE]

SHADER is a shader name, file stem, asset path or GUID. A material is ``used`` when a text file
holds its GUID (in any form), a ``.cs`` literal names it (also by a path relative to a
``Resources`` folder) or an Addressables entry covers it. Otherwise it is ``dead`` only when
nothing can reach it: one under ``Resources``, in an asset bundle, embedded in another asset, any
binary serialized file or any submodule makes it ``unproven``. The shader itself is ``used``,
``unproven`` or ``unused`` (``asset_shader_reach``). --dead lists the dead materials only.
Exit 0 resolved, 1 no such shader, 2 usage.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import asset_common as ac
import asset_index as ai
import asset_shader_scan as scan
from asset_shader_reach import cover, doubt, needles, resource_names, survey

STATES = ("dead", "unproven", "used")


@dataclass
class Material:
    path: str
    refs: Counter[str] = field(default_factory=Counter)
    code: list[str] = field(default_factory=list)
    addressable: str = ""
    why: str = ""

    @property
    def state(self) -> str:
        if self.refs or self.code or self.addressable:
            return "used"
        return "unproven" if self.why else "dead"


def resolve(query: str, shaders: list[scan.Shader]) -> list[scan.Shader]:
    """By GUID, else exact name, asset path, file stem, then the name in any letter case."""
    q = ac.rel_path(query.strip())
    keys = (
        lambda s: s.guid == q.lower(),
        lambda s: s.name == q,
        lambda s: s.path == q,
        lambda s: PurePosixPath(s.path).stem == q,
        lambda s: s.name.lower() == q.lower(),
    )
    for key in keys:
        hit = [s for s in shaders if key(s)]
        if hit:
            return hit
    return []


def analyse(root: Path, cfg: ac.Config, query: str, folder: str):
    """(shader, materials, user counts, verdict, survey), or None when no shader matches."""
    with ThreadPoolExecutor() as pool:
        jobs = (
            pool.submit(ai.load_index, root, cfg),
            pool.submit(scan.listing, root),
            pool.submit(scan.material_shaders, root),
        )
        index, files, by_shader = (j.result() for j in jobs)
    shaders = scan.list_shaders(root, files, index)
    hits = resolve(query, shaders)
    if not hits:
        return None
    shader = hits[0]
    every = by_shader.get(shader.guid, [])
    materials = [Material(p) for p in every if ac.under(p, folder)]
    guids = {m.path: index.guid_of(m.path) for m in materials}
    found = survey(root, shaders, by_shader, filter(None, guids.values()), guids)
    code = found.code
    for m in materials:
        own = (m.path, f"{m.path}.meta")
        seen = found.refs.get(guids[m.path] or "", {})
        m.refs = Counter({p: n for p, n in seen.items() if p not in own})
        m.code = sorted({p for n in needles(m.path) for p in code.get(n, [])})
        m.addressable = cover(m.path, guids[m.path], found.entries, found.folders)
        m.why = doubt(root, m.path, found.binary, found.subs)
    users = {"materials": len(every), "variants": 0, "settings": 0, "other": 0}
    for path in found.refs.get(shader.guid, {}):
        if path in every or path.endswith(".mat") or path in (shader.path, f"{shader.path}.meta"):
            continue
        kind = "variants" if path.endswith(".shadervariants") else "other"
        users["settings" if path.startswith(f"{ac.SETTINGS}/") else kind] += 1
    named = {shader.name, *resource_names(shader.path)}
    users["code"] = len({p for n in named for p in code.get(n, [])})
    users["addressables"] = int(bool(cover(shader.path, shader.guid, found.entries, found.folders)))
    own_name = shader.name.casefold()
    users["shaders"] = sum(own_name in s.deps for s in shaders if s.path != shader.path)
    state, why = found.states[shader.path]
    return shader, materials, users, f"{state} why={why}" if why else state, found


def render(shader, materials, users, verdict, found, folder: str, dead: bool) -> list[str]:
    """Counts first, then one line per material: dead, unproven, then the least referenced."""
    states = Counter(m.state for m in materials)
    counted = f"dead={states['dead']} unproven={states['unproven']}"
    lines = [
        f"shader {shader.name} guid={shader.guid} {shader.path}",
        f"materials={len(materials)} {counted} scope={folder or '.'}",
        "shader-refs: " + " ".join(f"{k}={v}" for k, v in users.items()) + f" -> {verdict}",
    ]
    binary = found.binary
    if found.subs:
        lines.append(f"warn: {ai.unsearched_note(found.subs)}")
    if binary:
        kinds = Counter(PurePosixPath(p).suffix for p in binary)
        stems = ", ".join(PurePosixPath(p).stem for p in binary[:6])
        total = ", ".join(f"{n} {k}" for k, n in kinds.items())
        lines.append(f"warn: binary, not searched: {total} ({stems})")
    rows = [m for m in materials if m.state == "dead"] if dead else materials
    for m in sorted(rows, key=lambda m: (STATES.index(m.state), sum(m.refs.values()), m.path)):
        addr = f" addr={m.addressable}" if m.addressable else ""
        why = f" why={m.why}" if m.state == "unproven" else ""
        counts = f"refs={sum(m.refs.values())} files={len(m.refs)} code={len(m.code)}"
        lines.append(f"{m.state} {counts}{addr}{why} {m.path}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="asset:shaders:usage", description="Shader usage.")
    parser.add_argument("shader", help="shader name, file stem, asset path or GUID")
    parser.add_argument("--folder", default="", help="only materials under this folder")
    parser.add_argument("--dead", action="store_true", help="list only materials nothing can reach")
    parser.add_argument("--report", help="write every line to this file")
    ac.add_project(parser)
    args = parser.parse_args(argv)
    try:
        root = ac.project_root(args.project)
        folder = ac.folder_arg(root, args.folder, "--folder") if args.folder else ""
        result = analyse(root, ac.load_config(), args.shader, folder)
        if result is None:
            note = ai.unsearched_note(ai.submodules(root, scan.FOLDERS))
            ac.say(f"no shader matches {args.shader!r}" + (f"; {note}" if note else ""))
            return 1
        ac.emit(render(*result, folder, args.dead), args.report)
    except (ValueError, RuntimeError) as err:
        print(err, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
