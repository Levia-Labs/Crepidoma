"""The paths a file of a starter may name: the starter's own files.

Usage: imported by `scrub_hidden_scan.py`.
A starter is a folder that holds `starter.toml`. Its files, with or without the `.tmpl` ending,
and the targets its `[files]` table declares are what its templates refer to, so a relative path
among them is no finding. The match is exact: an unknown file in a known folder still is one.
"""

from __future__ import annotations

import tomllib
from pathlib import Path, PurePosixPath

import scrub_hidden_paths as paths

MANIFEST = "starter.toml"


class Starters:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._names: dict[PurePosixPath, frozenset[str]] = {}

    def _read(self, folder: PurePosixPath) -> frozenset[str]:
        text = (self.root / folder / MANIFEST).read_text(encoding="utf-8")
        declared = tomllib.loads(text).get("files", {})
        there = (self.root / folder).rglob("*")
        files = [one.relative_to(self.root / folder).as_posix() for one in there if one.is_file()]
        names = [*declared, *files, *(name.removesuffix(".tmpl") for name in files)]
        return paths.known_paths(names) | frozenset(names)

    def _of(self, path: str) -> frozenset[str]:
        """The names of the nearest starter above the file; empty outside a starter."""
        for folder in PurePosixPath(path).parents:
            if folder.name and (self.root / folder / MANIFEST).is_file():
                if folder not in self._names:
                    self._names[folder] = self._read(folder)
                return self._names[folder]
        return frozenset()

    def names(self, path: str, hit: str) -> bool:
        """Whether the path found in `path` names a file or folder of that file's own starter."""
        parts = [part for part in hit.split("/") if part not in ("", ".", "..")]
        return "/".join(parts) in self._of(path)
