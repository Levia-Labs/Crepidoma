"""The record of the last successful compile, and the digest that keeps it valid.

Usage:
    imported by unity_compile.py; it has no command line of its own.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import unity_asmdef
import unity_layout as layout
from unity_packages import read_json, walk

STAMP = "compile.json"


def input_key(graph: unity_asmdef.Graph, sdk: str) -> str:
    """Digest of the dotnet version and of everything the compiler reads for the project."""
    root = graph.root
    # Unity writes one <assembly>.csproj each at the project root.
    files = [root / name for name in layout.COMPILER_SETTINGS] + sorted(root.glob("*.csproj"))
    files += sorted((root / layout.SCRIPT_ASSEMBLIES).glob("*.dll"))
    tops = [root / name for name in layout.SOURCE_ROOTS]
    for top in [*tops, *graph.packages, *graph.borrowed.values()]:
        # A package tarball is one file.
        files += [top] if top.is_file() else []
        for folder, _, names in walk(top):
            files += [folder / name for name in names if name.endswith(layout.COMPILER_INPUTS)]
    digest = hashlib.sha256(sdk.encode("utf-8") + b"\0")
    for path in files:
        if path.is_file():
            name = path.relative_to(root) if path.is_relative_to(root) else path
            digest.update(name.as_posix().encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def cached(cache: Path, key: str, targets: set[str]) -> bool:
    data = read_json(cache / STAMP) or {}
    return data.get("key") == key and targets <= set(data.get("targets", []))


def stamp(cache: Path, key: str, targets: set[str]) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    record = json.dumps({"key": key, "targets": sorted(targets)})
    (cache / STAMP).write_text(record, encoding="utf-8")


def forget(cache: Path) -> None:
    (cache / STAMP).unlink(missing_ok=True)
