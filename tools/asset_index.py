"""The shared GUID index over Unity .meta files, and the search for references to GUIDs.

Usage: imported by the ``asset_*`` tools; not run on its own.

Everything is one ``git ls-files`` or ``git grep`` per question, never one open() per tracked file,
so the cost stays flat on repositories with tens of thousands of assets.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path

import asset_common as ac
from asset_search import (
    also_searched,
    cached,
    changed,
    grep,
    ignored,
    ignored_files,
    ignored_too,
    is_json_text,
    present,
    submodules,
    unsearched_note,
    untracked,
)

# The listings and the grep live in asset_search; the tools reach them through here.
__all__ = [
    "GuidIndex",
    "also_searched",
    "cached",
    "changed",
    "grep",
    "ignored",
    "ignored_files",
    "ignored_too",
    "load_index",
    "present",
    "references",
    "submodules",
    "unsearched_note",
    "untracked",
]

GUID = r"[0-9a-f]{32}"
GUID_RE = re.compile(GUID)
DECLARED_RE = re.compile(rf"^guid:[ \t]*({GUID})[ \t\r]*$", re.MULTILINE)
# git grep tries fixed patterns one after another: past this many, one expression over every
# 32-hex token, filtered here, is far quicker.
FEW = 8
# Unity's own extensions of assets it serializes, as YAML under the "Force Text" setting.
SERIALIZED = (
    ".prefab",
    ".unity",
    ".asset",
    ".mat",
    ".shadergraph",
    ".shadervariants",
    ".controller",
    ".overrideController",
    ".anim",
    ".mask",
    ".playable",
    ".preset",
    ".signal",
    ".mixer",
    ".vfx",
    ".terrainlayer",
    ".spriteatlas",
    ".spriteatlasv2",
    ".physicMaterial",
    ".physicsMaterial",
    ".physicsMaterial2D",
    ".guiskin",
    ".fontsettings",
    ".flare",
    ".renderTexture",
    ".lighting",
    ".brush",
    ".cubemap",
)
# The Asset Database (Unity manual, "special folder names") imports no hidden name, "name~",
# "cvs" or ".tmp" file, and needs no .meta inside a native plugin bundle.
OPAQUE = (".bundle", ".framework", ".xcframework", ".androidlib", ".plugin")


def parse_guid(text: str) -> str | None:
    """The GUID a ``.meta`` text declares; nested ``guid:`` references are not declarations."""
    match = DECLARED_RE.search(text)
    return match.group(1) if match else None


def needs_meta(path: str) -> bool:
    """False for what Unity's importer never sees and for the inside of a native bundle."""
    return not ignored(path) and not any(p.lower().endswith(OPAQUE) for p in path.split("/")[:-1])


def folder_needs_meta(folder: str) -> bool:
    """False for ``Assets``, ``Packages`` and a package's own top folder."""
    parts = folder.split("/")
    return len(parts) > (2 if parts[0] == ac.PACKAGES else 1)


def parents(path: str) -> list[str]:
    """Every folder above a path, outermost first."""
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def meta_specs(folders: tuple[str, ...]) -> list[str]:
    """Pathspecs of every ``.meta`` below the folders, and each folder's own."""
    specs = [ac.below(f, "*.meta") for f in folders]
    return specs + [f":(literal){f}.meta" for f in folders if folder_needs_meta(f)]


class GuidIndex:
    """``.meta`` path -> GUID, searchable from the asset side and from the GUID side."""

    def __init__(self, metas: dict[str, str]):
        self.metas = metas
        self.owners: dict[str, list[str]] = defaultdict(list)
        for meta, guid in metas.items():
            self.owners[guid].append(meta)

    def guid_of(self, asset: str) -> str | None:
        return self.metas.get(f"{asset}.meta")

    def assets_of(self, guid: str) -> list[str]:
        return sorted(m.removesuffix(".meta") for m in self.owners.get(guid, []))

    def duplicates(self) -> dict[str, list[str]]:
        return {g: sorted(m) for g, m in sorted(self.owners.items()) if len(m) > 1}


def load_index(
    root: Path,
    cfg: ac.Config,
    ref: str | None = None,
    index: bool = False,
    new: set[str] | None = None,
) -> GuidIndex:
    """The index of every ``.meta`` under the configured meta roots.

    ``new`` is an ``untracked`` listing already taken that covers the meta roots.
    """
    if new is not None:
        new = {p for p in new if p.endswith(".meta") and _below(p, cfg.meta_roots)}
    args = ["-o", "-E", rf"^guid:[ \t]*{GUID}"]
    rows = grep(root, args, meta_specs(cfg.meta_roots), ref, index, new=new)
    return GuidIndex({path: match[-32:] for path, match in rows if path.endswith(".meta")})


def _below(meta: str, folders: tuple[str, ...]) -> bool:
    return any(ac.under(meta.removesuffix(".meta"), f) for f in folders)


def packaged_metas(root: Path, cfg: ac.Config) -> Iterator[tuple[str, str]]:
    """(path, guid) of the downloaded packages under ``Library``, which git ignores."""
    for folder in (f for f in cfg.meta_roots if f.startswith(f"{ac.LIBRARY}/")):
        for meta in (root / folder).rglob("*.meta"):
            path = meta.relative_to(root).as_posix()
            if not ignored(path) and (guid := parse_guid(ac.read_file(meta))):
                yield path, guid


def packaged_guids(root: Path, cfg: ac.Config) -> set[str]:
    return {guid for _, guid in packaged_metas(root, cfg)}


def references(
    root: Path,
    guids: set[str] | None,
    pathspecs: list[str],
    ref: str | None = None,
    index: bool = False,
) -> dict[str, Counter[str]]:
    """guid -> {file: count} over every text file of the pathspecs.

    Given GUIDs are found as bare text, whatever form surrounds them. ``guids`` None means every
    GUID written as a reference: ``guid: x`` (YAML), ``GUID:x`` (asmdef), ``guid=x`` (UXML, USS).
    """
    if guids is not None and not guids:
        return {}
    if guids is None:
        rows = grep(root, ["-o", "-E", f"(guid: |GUID:|guid=){GUID}"], pathspecs, ref, index)
    elif len(guids) > FEW:
        # Not preceded by a letter or digit: a long hex blob yields its head only.
        rows = grep(root, ["-o", "-E", f"(^|[^0-9A-Za-z]){GUID}"], pathspecs, ref, index)
        rows = [row for row in rows if row[1][-32:] in guids]
    else:
        patterns = "".join(f"{g}\n" for g in sorted(guids))
        rows = grep(root, ["-o", "-F", "-f", "-"], pathspecs, ref, index, patterns)
    found: dict[str, Counter[str]] = defaultdict(Counter)
    for path, match in rows:
        found[match[-32:]][path] += 1
    return found


def unsearched(
    root: Path,
    folders: tuple[str, ...],
    ref: str | None = None,
    kinds: list[str] | None = None,
) -> list[str]:
    """Serialized assets that are not text: a reference inside one cannot be seen.

    Unity writes most as YAML and a few settings as JSON; the search reads both. At a ref only
    the YAML header is recognised.
    """
    suffixes = tuple(e for e in SERIALIZED if e != ".shadergraph")
    if kinds is not None:
        suffixes = tuple(e for e in suffixes if e[1:] in kinds)
    if not suffixes:
        return []
    specs = [ac.below(f, f"*{e}") for f in folders for e in suffixes]
    # Listing by folder and filtering here: git matches dozens of globs far slower.
    whole = [f":(literal){f}" for f in folders]
    if ref:
        out = ac.git(root, "ls-tree", "-r", "-z", "--name-only", ref)
        names = {n for n in out.split("\0") if n and not ignored(n)}
    else:
        names = present(root, *whole)
    yaml = {row[0] for row in grep(root, ["-l", "-e", "^%YAML"], specs, ref)}
    found = sorted(
        n for n in names - yaml if n.endswith(suffixes) and any(ac.under(n, f) for f in folders)
    )
    return found if ref else [n for n in found if not is_json_text(root / n)]
