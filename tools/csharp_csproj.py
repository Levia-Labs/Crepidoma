"""Rewrite the Compile items of generated Unity csproj files from the .cs files on disk.

Unity writes project files only while the editor runs, so after a file is added or removed they
list files that are gone and miss new ones. Which file belongs where comes from
csharp_assemblies.py.

A package may declare an assembly that an asmref here extends. Its project then keeps every item
whose file exists, and gains the files found. No sync in place drops an existing file from all
projects.

Usage: imported by csharp_build.py and csharp_mirror.py; no command line of its own.
"""

from __future__ import annotations

import html
import os
import re
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

from csharp_assemblies import assemblies, assembly_sources, unresolved
from csharp_layout import PREDEFINED, NotNow

__all__ = ["assembly_sources", "outdated", "sync", "unbuilt", "unresolved"]

COMPILE = re.compile(r"^[ \t]*<Compile Include=\"(?P<item>[^\"]*)\" />[ \t]*\r?\n", re.M)
INCLUDED = re.compile(r"<Compile Include=\"([^\"]*)\"")  # any form, one with a <Link> child too
ASSEMBLY = re.compile(r"<AssemblyName>([^<]+)</AssemblyName>")


def _key(root: Path, item: str) -> str:
    """One spelling per file, to compare items written differently."""
    plain = re.sub("%([0-9A-Fa-f]{2})", lambda code: chr(int(code[1], 16)), item)
    return os.path.normcase(os.path.normpath(root / PureWindowsPath(plain).as_posix()))


def _on_disk(root: Path, item: str) -> bool:
    """True too for a wildcard or property item, which cannot be checked."""
    return any(char in item for char in "*$") or Path(_key(root, item)).is_file()


def _items(text: str) -> list[str]:
    return [html.unescape(item) for item in INCLUDED.findall(text)]


def _completed(root: Path, text: str, files: list[str]) -> list[str]:
    """The items of a package assembly's project: all whose file exists, then the missing ones."""
    plain = [html.unescape(match["item"]) for match in COMPILE.finditer(text)]
    held = [item for item in plain if _on_disk(root, item)]
    seen = {_key(root, item) for item in [*held, *_items(COMPILE.sub("", text))]}
    return held + [file for file in files if _key(root, file) not in seen]


def unbuilt(root: Path) -> tuple[list[str], list[str]]:
    """Assemblies with scripts on disk and no project file: predefined ones, then asmdef ones."""
    held = set()
    for csproj in root.glob("*.csproj"):
        held.update(ASSEMBLY.findall(csproj.read_text(encoding="utf-8-sig", errors="replace")))
    sources = assembly_sources(root)
    missing = [name for name, files in sources.items() if files and name not in held]
    return (
        [name for name in missing if name in PREDEFINED],
        sorted(name for name in missing if name not in PREDEFINED),
    )


def _read(csproj: Path) -> str:
    with csproj.open(encoding="utf-8-sig", newline="") as handle:
        return handle.read()


def outdated(root: Path) -> dict[Path, str]:
    """Each csproj whose items differ from disk -> its text with the items of the disk."""
    projects = sorted(root.glob("*.csproj"))
    if not projects:
        return {}
    known = assemblies(root)
    changed = {}
    for csproj in projects:
        text = _read(csproj)
        name = ASSEMBLY.search(text)
        first = COMPILE.search(text)
        if not name or name.group(1) not in known.sources:
            continue
        files = known.sources[name.group(1)]
        if name.group(1) in known.external:
            files = _completed(root, text, files)
        # A project with no items yet takes a new group, unless the SDK globs its sources.
        if first is None and (not files or "Sdk=" in text or "</Project>" not in text):
            continue
        eol = "\r\n" if "\r\n" in text else "\n"
        block = "".join(
            f'    <Compile Include="{escape(item, {chr(34): "&quot;"})}" />{eol}' for item in files
        )
        fresh = COMPILE.sub("", text)
        if first is None:
            end = fresh.rindex("</Project>")
            fresh = f"{fresh[:end]}  <ItemGroup>{eol}{block}  </ItemGroup>{eol}{fresh[end:]}"
        else:
            fresh = fresh[: first.start()] + block + fresh[first.start() :]
        if fresh != text:
            changed[csproj] = fresh
    return changed


def _refuse_losses(root: Path, changed: dict[Path, str]) -> None:
    """NotNow when writing `changed` would leave a file that is still on disk in no project."""
    kept = {
        _key(root, item)
        for csproj in root.glob("*.csproj")
        for item in _items(changed.get(csproj) or _read(csproj))
    }
    for csproj in changed:
        gone = [
            item
            for item in _items(_read(csproj))
            if _key(root, item) not in kept and _on_disk(root, item)
        ]
        if gone:
            more = f" and {len(gone) - 3} more" if len(gone) > 3 else ""
            raise NotNow(
                f"sync would drop files still on disk from {csproj.name} "
                f"({', '.join(gone[:3])}{more}); nothing written: regenerate the project files"
            )


def sync(root: Path, write: bool = True) -> list[str]:
    """Names of the csproj whose items differ from disk; rewritten in place when `write` is set."""
    changed = outdated(root)
    if write:
        _refuse_losses(root, changed)
        for csproj, text in changed.items():
            csproj.write_text(text, encoding="utf-8-sig", newline="")
    return [csproj.name for csproj in changed]
