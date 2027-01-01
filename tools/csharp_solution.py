"""Derive a buildable solution when a generated one lists two projects under one name.

MSBuild refuses such a solution (MSB5004). Unity lists an assembly and its player variant under
the assembly's name, so one variant per name goes into a solution in the per-user cache folder.
A solution also goes there to list the synced copies of stale projects; the generated files stay
as they are.

Usage: imported by csharp_build.py; no command line of its own.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

from csharp_layout import PLAYER_SUFFIX, UsageError
from csharp_mirror import work_dir

SLNX = re.compile(r'(?P<head><Project\b[^<>]*?\sPath=")(?P<path>[^"]*)')
BLOCK = re.compile(
    r'^Project\("[^"]*"\)\s*=\s*"(?P<name>[^"]*)",\s*"(?P<path>[^"]*)",\s*"(?P<guid>[^"]*)"'
    r".*?^EndProject\b[^\n]*\n",
    re.M | re.S,
)


def _left_out(projects: list[re.Match[str]], player: bool) -> list[re.Match[str]]:
    """Of the projects sharing a name, all but the first of the wanted variant."""
    named: dict[str, list[re.Match[str]]] = {}
    for project in projects:
        named.setdefault(project["name"].lower(), []).append(project)
    dropped = []
    for group in named.values():
        wanted = [
            p for p in group if PureWindowsPath(p["path"]).stem.endswith(PLAYER_SUFFIX) == player
        ]
        kept = (wanted or group)[0]
        dropped += [p for p in group if p is not kept]
    return dropped


def _listed(solution: Path, path: str) -> Path:
    return (solution.parent / PureWindowsPath(path).as_posix()).resolve()


def _write(root: Path, solution: Path, text: str, variant: str = "") -> Path:
    digest = hashlib.sha256(str(solution).encode()).hexdigest()[:16]
    target = work_dir(root) / f"{solution.stem}-{digest}{variant}{solution.suffix.lower()}"
    target.write_text(text, encoding="utf-8", newline="\r\n")
    return target


def _derive_slnx(root: Path, solution: Path, text: str, copies: dict[Path, Path]) -> Path | None:
    if not any(_listed(solution, m["path"]) in copies for m in SLNX.finditer(text)):
        return None

    def rewrite(match: re.Match[str]) -> str:
        full = _listed(solution, match["path"])
        return match["head"] + escape(str(copies.get(full, full)), {'"': "&quot;"})

    return _write(root, solution, SLNX.sub(rewrite, text))


def derive(
    root: Path, solution: Path, player: bool = False, copies: dict[Path, Path] | None = None
) -> tuple[Path | None, list[str]]:
    """(derived solution, project files left out); (None, []) when the generated one will do."""
    copies = copies or {}
    text = solution.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    if solution.suffix.lower() == ".slnx":
        stems = (PureWindowsPath(m["path"]).stem for m in SLNX.finditer(text))
        if player and not any(stem.endswith(PLAYER_SUFFIX) for stem in stems):
            raise UsageError(f"--player: {solution.name} lists no player project")
        return _derive_slnx(root, solution, text, copies), []
    projects = [m for m in BLOCK.finditer(text) if m["path"].lower().endswith("proj")]
    dropped = _left_out(projects, player)
    if player and not any(
        PureWindowsPath(p["path"]).stem.endswith(PLAYER_SUFFIX) for p in projects
    ):
        raise UsageError(f"--player: {solution.name} lists no player project")
    if not dropped and not any(_listed(solution, p["path"]) in copies for p in projects):
        return None, []
    gone = {m.start() for m in dropped}

    def rewrite(match: re.Match[str]) -> str:
        if match.start() in gone:
            return ""
        if not match["path"].lower().endswith("proj"):
            return match.group(0)  # a solution folder has no file
        full = _listed(solution, match["path"])
        start, stop = (offset - match.start() for offset in match.span("path"))
        return match.group(0)[:start] + str(copies.get(full, full)) + match.group(0)[stop:]

    derived = BLOCK.sub(rewrite, text)
    guids = [m["guid"].lower() for m in dropped]
    kept = [line for line in derived.split("\n") if not any(g in line.lower() for g in guids)]
    target = _write(root, solution, "\n".join(kept), "-player" if player else "")
    return target, [PureWindowsPath(m["path"]).name for m in dropped]
