"""Copies of generated csproj files in the per-user cache, reading their sources from the project.

A build check must not change the repository, so stale project files are synced in copies. Every
relative input path of a copy is made absolute; output paths stay relative, so obj and bin land
beside the copies. MSBuild and NuGet take the nearest of the files they search for up the tree, so
each copy folder holds its own, forwarding to the one the project would have used.

Usage: imported by csharp_build.py and csharp_solution.py; no command line of its own.
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import sys
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

from csharp_csproj import COMPILE
from csharp_layout import NotNow

# Names MSBuild and NuGet fix; each is searched for from the project or solution folder upwards.
PROPS = "Directory.Build.props"
RESPONSES = "Directory.Build.rsp"
SEARCHED = (
    PROPS,
    "Directory.Build.targets",
    RESPONSES,
    "Directory.Packages.props",
    "Directory.Solution.props",
    "Directory.Solution.targets",
)
# After the forwarded props: nothing it says may move a copy's output back into the repository.
OUTPUTS = """  <PropertyGroup>
    <BaseIntermediateOutputPath>obj\\$(MSBuildProjectName)\\</BaseIntermediateOutputPath>
    <MSBuildProjectExtensionsPath>$(BaseIntermediateOutputPath)</MSBuildProjectExtensionsPath>
    <BaseOutputPath>bin\\$(MSBuildProjectName)\\</BaseOutputPath>
    <UseArtifactsOutput>false</UseArtifactsOutput>
    <OutDir></OutDir>
    <IntermediateOutputPath></IntermediateOutputPath>
  </PropertyGroup>
"""
ITEMS = "Compile|None|Content|EmbeddedResource|Analyzer|AdditionalFiles|ProjectReference|Reference"
FILES = "HintPath|CodeAnalysisRuleSet|AssemblyOriginatorKeyFile|ApplicationIcon|ApplicationManifest"
PATHS = re.compile(
    rf'(?P<head><(?P<tag>{ITEMS}|Import)\b[^<>]*?\s(?:Include|Update|Remove|Project)=")'
    rf'(?P<value>[^"]*)|(?P<element><(?:{FILES})>)(?P<text>[^<]*)'
    r"|(?P<call>Exists\(')(?P<argument>[^']*)"
)


def cache_dir() -> Path:
    """This user's cache folder for derived solutions and project copies, private to them."""
    named = os.environ.get("XDG_CACHE_HOME", "")
    if not Path(named).is_absolute():
        named = os.environ.get("LOCALAPPDATA", "") if os.name == "nt" else ""
        if not named and sys.platform == "darwin":
            named = str(Path.home() / "Library" / "Caches")  # scrub:allow macOS cache folder
    folder = (
        (Path(named) if named else Path.home() / ".cache")
        / "crepidoma"
        / "csharp"  # scrub:allow own cache folder
    )
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if hasattr(os, "getuid"):
        if folder.is_symlink() or folder.stat().st_uid != os.getuid():
            raise NotNow(f"{folder} belongs to another user: nothing is built from it")
        folder.chmod(0o700)
    return folder


def _literal(path: Path) -> str:
    """The path as MSBuild reads it literally: its special characters percent-coded."""
    text = str(path)
    for char in "%$@;'*?":
        text = text.replace(char, f"%{ord(char):02X}")
    return text


def _quoted(value: str) -> str:
    return escape(value, {'"': "&quot;"})


def _put(path: Path, text: str, encoding: str = "utf-8") -> None:
    """Written only when it differs, so that an unchanged copy stays up to date for MSBuild."""
    data = text.encode(encoding)
    if not path.is_file() or path.read_bytes() != data:
        path.write_bytes(data)


def _forward(root: Path, name: str) -> str:
    folders = (root, *root.parents)
    found = next((folder / name for folder in folders if (folder / name).is_file()), None)
    if name == RESPONSES:
        return f'@"{found}"\n' if found else ""
    line = f'  <Import Project="{_quoted(_literal(found))}" />\n' if found else ""
    return f"<Project>\n{line}{OUTPUTS if name == PROPS else ''}</Project>\n"


def work_dir(root: Path) -> Path:
    """The cache folder of one project, with the searched files that end MSBuild's walk up."""
    folder = cache_dir() / hashlib.sha256(str(root).encode()).hexdigest()[:16]
    folder.mkdir(mode=0o700, exist_ok=True)
    for name in SEARCHED:
        _put(folder / name, _forward(root, name))
    return folder


def relocate(text: str, folder: Path, copied: set[Path]) -> str:
    """The project text with its relative input paths made absolute from `folder`.

    A reference to a project in `copied` stays relative: its copy sits beside this one.
    """
    base = _literal(folder)
    macros = {
        "$(MSBuildProjectDirectory)": base,
        "$(ProjectDir)": base + os.sep,
        "$(MSBuildThisFileDirectory)": base + os.sep,
    }

    def one(value: str, tag: str) -> str:
        for macro, path in macros.items():
            value = value.replace(macro, path)
        windows = PureWindowsPath(value)
        if not value or value.startswith(("$(", "@(", "%(", "/", "\\")) or windows.is_absolute():
            return value
        if tag == "Reference" and windows.suffix.lower() != ".dll":
            return value  # an assembly name, not a file
        if tag == "ProjectReference" and (folder / windows.as_posix()).resolve() in copied:
            return value
        return f"{base}{os.sep}{value}"

    def rewrite(match: re.Match[str]) -> str:
        for head, name in (("head", "value"), ("element", "text"), ("call", "argument")):
            if match[head] is not None:
                value = html.unescape(match[name])
                fresh = ";".join(one(part, match["tag"] or "") for part in value.split(";"))
                if fresh != value:
                    return match[head] + _quoted(fresh)
        return match.group(0)

    return PATHS.sub(rewrite, text)


def mirror(root: Path, stale: dict[Path, str]) -> dict[Path, Path]:
    """Original project -> its copy, synced where stale; SDK projects that glob stay in place."""
    texts = {}
    for project in sorted(root.glob("*.csproj")):
        text = stale.get(project) or project.read_bytes().decode("utf-8-sig", errors="replace")
        if project in stale or "Sdk=" not in text or COMPILE.search(text):
            texts[project.resolve()] = text
    folder = work_dir(root)
    copies = {project: folder / project.name for project in texts}
    for project, text in texts.items():
        _put(copies[project], relocate(text, root, set(copies)), "utf-8-sig")
    return copies
