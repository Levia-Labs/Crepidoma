"""Which files a model or material source names, or could find by Unity's own search.

Usage: imported by ``asset_unused``; not run on its own.

Names are read from the bytes, so text and binary files are alike. A source that cannot be read
this way keeps every texture and material that Unity's search would find from its folder: the same
folder, and a ``Textures`` or ``Materials`` folder beside or above it.
"""

from __future__ import annotations

import gzip
import html
import re
from collections.abc import Iterable, Iterator
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

# Model and material formats: Unity's own, its modelling applications' and glTF.
SEARCHABLE = frozenset((".obj", ".mtl", ".fbx", ".dae", ".gltf", ".glb", ".blend", ".ma", ".mb"))
OPAQUE = frozenset(
    (".max", ".3ds", ".c4d", ".lxo", ".lwo", ".skp", ".jas", ".usd", ".usdc", ".usdz")
)
TEXTURES = frozenset(
    (
        *(".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".psd", ".bmp", ".gif", ".exr"),
        *(".hdr", ".dds", ".iff", ".pict", ".pct", ".ktx", ".ktx2", ".astc", ".svg", ".webp"),
    )
)
MATERIAL = ".mat"
# Unity's material and texture search looks in folders of these names.
SEARCH_FOLDERS = frozenset(("textures", "materials"))
# No file name holds these, so they end a name.
BREAKS = re.compile(r'[\x00-\x1f"<>|*?:/\\]+')
EXTENSION = re.compile(r"\.[a-z0-9_]{1,8}")
LONGEST = 260  # characters of one file name
GZIP, ZSTD = b"\x1f\x8b", b"\x28\xb5\x2f\xfd"
LFS_POINTER = b"version https://git-lfs"  # scrub:allow LFS header


def _content(path: Path) -> bytes | None:
    """The bytes names can be read from, or None for a file that hides them."""
    suffix = path.suffix.lower()
    if suffix in OPAQUE:
        return None
    try:
        data = path.read_bytes()
        if data.startswith(LFS_POINTER) or data.startswith(ZSTD):
            return None
        if suffix == ".blend" and data.startswith(GZIP):
            data = gzip.decompress(data)
    except (OSError, EOFError, gzip.BadGzipFile):
        return None
    if suffix == ".blend" and not data.startswith(b"BLENDER"):
        return None
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 text
        return data.decode("utf-16", "replace").encode("utf-8")
    return data


def _runs(data: bytes, encodings: Iterable[str]) -> Iterator[str]:
    for encoding in encodings:
        for run in set(BREAKS.split(data.decode(encoding, "replace"))):
            yield run.strip().casefold()
            # glTF and COLLADA escape their paths; a file name may hold the signs for real.
            if "%" in run or "&" in run:
                yield html.unescape(unquote(run)).strip().casefold()


def _named(run: str, names: set[str], textures: set[str], materials: set[str]) -> Iterator[str]:
    """The wanted names inside one run: a name starts the run or follows a blank in it."""
    starts = [0, *(at + 1 for at, char in enumerate(run) if char in " \t")]
    for found in EXTENSION.finditer(run):
        dot, last = found.span()
        # A binary file may run on into printable bytes, so the extension may end anywhere.
        ends = range(dot + 2, last + 1)
        texture = any(run[dot:end] in TEXTURES for end in ends)
        for start in (s for s in starts if last - LONGEST <= s < dot):
            yield from (name for end in ends if (name := run[start:end]) in names)
            stem = run[start:dot]
            if texture and stem in textures:
                yield f"texture:{stem}"
            if texture and stem in materials:
                yield f"material:{stem}"
    for start in (s for s in starts if len(run) - s <= LONGEST):
        if (stem := run[start:]) in materials:
            yield f"material:{stem}"


def _searched_from(folder: str, path: PurePosixPath) -> bool:
    """Whether Unity's search from ``folder`` would find the file."""
    if str(path.parent) == folder:
        return True
    above = {str(p) for p in PurePosixPath(folder).parents} | {folder}
    parts = path.parts[:-1]
    return any(
        part.casefold() in SEARCH_FOLDERS and str(PurePosixPath(*parts[:at])) in above
        for at, part in enumerate(parts)
    )


def reached(root: Path, files: Iterable[str], candidates: list[str]) -> set[str]:
    """The candidates a model source among ``files`` names or could find."""
    models = [f for f in files if PurePosixPath(f).suffix.lower() in SEARCHABLE | OPAQUE]
    if not models or not candidates:
        return set()
    keys: dict[str, set[str]] = {}
    for path in candidates:
        pure = PurePosixPath(path)
        keys.setdefault(pure.name.casefold(), set()).add(path)
        suffix = pure.suffix.lower()
        if suffix in TEXTURES:
            keys.setdefault(f"texture:{pure.stem.casefold()}", set()).add(path)
        if suffix == MATERIAL:
            keys.setdefault(f"material:{pure.stem.casefold()}", set()).add(path)
    names = {k for k in keys if ":" not in k}
    textures = {k.partition(":")[2] for k in keys if k.startswith("texture:")}
    materials = {k.partition(":")[2] for k in keys if k.startswith("material:")}
    # An old exporter writes names in the system's code page rather than UTF-8.
    encodings = ("utf-8",) if all(k.isascii() for k in keys) else ("utf-8", "cp1252")
    found: set[str] = set()
    blind: set[str] = set()
    for model in models:
        data = _content(root / model)
        if data is None:
            blind.add(str(PurePosixPath(model).parent))
            continue
        for run in _runs(data, encodings):
            for key in _named(run, names, textures, materials):
                found |= keys.get(key, set()) - {model}  # a model often records its own name
    for path in candidates:
        pure = PurePosixPath(path)
        looked_for = pure.suffix.lower() in TEXTURES | {MATERIAL}
        if looked_for and any(_searched_from(folder, pure) for folder in blind):
            found.add(path)
    return found
