"""Merge candidates, the Markdown report and the summary lines of the shader inventory.

Usage: imported by ``asset_shaders``; pure, nothing here touches the disk.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path

import asset_common as ac

KINDS = ("hand HLSL", "Shader Graph", "include")
TOP_GROUPS = 8
# Half of the include sets in common.
JACCARD = 0.5
SHADER_COLUMNS = (
    "path",
    "name",
    "lines",
    "passes",
    "includes",
    "properties",
    "keywords",
    "queue",
    "render_type",
    "surface",
    "words",
    "materials",
    "examples",
    "state",
    "why",
)
INCLUDE_COLUMNS = ("path", "lines", "includes", "keywords", "words", "included_by")


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def merge_groups(rows: Sequence[dict]) -> list[dict]:
    """Clusters of shaders with overlapping include sets, best first.

    Includes held by more than half of the shaders say nothing and are dropped. Rows join while the
    Jaccard index of the remaining sets is at least 0.5. Score is members x includes shared by all.
    """
    sets = {
        r["path"]: frozenset([*r["includes"], *r["package_includes"]])
        for r in rows
        if r["kind"] != "include"
    }
    usage = Counter(i for s in sets.values() for i in s)
    common = {i for i, n in usage.items() if n * 2 > len(sets)}
    sets = {p: s - common for p, s in sets.items()}
    parent = {p: p for p in sets}

    def find(p: str) -> str:
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    paths = sorted(p for p, s in sets.items() if s)
    for i, a in enumerate(paths):
        for b in paths[i + 1 :]:
            if jaccard(sets[a], sets[b]) >= JACCARD:
                parent[find(b)] = find(a)
    clusters: dict[str, list[str]] = defaultdict(list)
    for p in paths:
        clusters[find(p)].append(p)
    groups = []
    for members in clusters.values():
        shared = sorted(frozenset.intersection(*(sets[m] for m in members)))
        # One package include in common is no reason to merge.
        project = any(s.startswith(f"{ac.ASSETS}/") for s in shared)
        if len(members) > 1 and (len(shared) > 1 or project):
            score = len(members) * len(shared)
            groups.append({"members": members, "shared": shared, "score": score})
    return sorted(groups, key=lambda g: (-g["score"], -len(g["members"]), g["members"][0]))


def _names(paths: Sequence[str]) -> str:
    return ", ".join(Path(p).name for p in paths)


def _cell(key: str, value: object) -> str:
    if key == "includes":
        value = [Path(p).name for p in value]
    items = value if isinstance(value, list) else [value]
    return ", ".join(str(i) for i in items).replace("|", "\\|") or "-"


def render_md(rows: Sequence[dict], groups: Sequence[dict]) -> str:
    """A table per kind, then the merge candidates."""
    out = ["# Shader inventory", ""]
    for kind in KINDS:
        part = [r for r in rows if r["kind"] == kind]
        columns = INCLUDE_COLUMNS if kind == "include" else SHADER_COLUMNS
        out += [f"## {kind} ({len(part)})", "", "| " + " | ".join(columns) + " |"]
        out.append("|" + " --- |" * len(columns))
        out += ["| " + " | ".join(_cell(c, r[c]) for c in columns) + " |" for r in part]
        out.append("")
    out += ["## Merge candidates", ""]
    for i, group in enumerate(groups, 1):
        stems = ", ".join(Path(m).stem for m in group["members"])
        shared = _names(group["shared"])
        out.append(f"{i}. {len(group['members'])} shaders sharing {shared}: {stems}")
    return "\n".join(out) + "\n"


def summary(rows: Sequence[dict], groups: Sequence[dict]) -> list[str]:
    """The stdout lines: counts, unused shaders and the top merge groups."""
    counts = Counter(r["kind"] for r in rows)
    unused = [Path(r["path"]).stem for r in rows if r["state"] == "unused"]
    unproven = sum(r["state"] == "unproven" for r in rows)
    named = f" ({', '.join(unused[:5])}{'...' if len(unused) > 5 else ''})" if unused else ""
    kinds = ", ".join(f"{k} {counts[k]}" for k in KINDS)
    lines = [f"{kinds}; unused {len(unused)}{named}; unproven {unproven}"]
    for i, group in enumerate(groups[:TOP_GROUPS], 1):
        stems = ", ".join(Path(m).stem for m in group["members"])
        size = f"{len(group['members'])}x{len(group['shared'])}"
        lines.append(f"G{i} {size}: {_names(group['shared'])} <- {stems}")
    return lines
