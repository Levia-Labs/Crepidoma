"""Where things are: vendor-fixed names, the project, its source roots, assemblies and dotnet.

Usage: imported by the csharp_*.py tools; no command line of its own.
Every folder or file name assumed here is one a vendor fixes; all others are inputs or discovered.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from project_root import (
    MARKERS,
    RootError,
    config_table,
    find_root,
    git_files,
    has_marker,
    repo_top,
)

# Unity imports scripts from these two folders of a project, and nowhere else.
UNITY_SOURCES = ("Assets", "Packages")
# Unity compiles any folder of this name into the editor assemblies only.
UNITY_EDITOR = "Editor"
# Scripts no asmdef owns build into these, by folder (Unity's special folders and compile order).
FIRSTPASS = ("Plugins", "Standard Assets", "Pro Standard Assets")  # directly under Assets
UNCOMPILED = "StreamingAssets"  # directly under Assets: shipped as data, never compiled
PREDEFINED = (
    "Assembly-CSharp",
    "Assembly-CSharp-Editor",
    "Assembly-CSharp-firstpass",
    "Assembly-CSharp-Editor-firstpass",
)
# Unity names the player-build twin of a project file after it, with this suffix.
PLAYER_SUFFIX = ".Player"
# Unity's caches and MSBuild's intermediates: generated, never sources.
INTERMEDIATE = "obj"
GENERATED = ("Library", "Temp", INTERMEDIATE)
# Unity's Package Manager: where it unpacks packages, and the manifest naming local ones.
PACKAGE_CACHE = ("Library", "PackageCache")
PACKAGE_MANIFEST = ("Packages", "manifest.json")
LOCAL_PACKAGE = "file:"  # a manifest dependency read from a folder, relative to Packages
# The two places the .NET CLI looks for a tool manifest, in every folder from the current one up.
MANIFESTS = (".config/dotnet-tools.json", "dotnet-tools.json")  # scrub:allow dotnet tool manifest
# Attributes NUnit, the Unity Test Framework, xUnit and MSTest fix: a file with one holds tests.
TEST_ATTRIBUTE = re.compile(
    r"\[\s*(?:[\w.]+\.)?(?:Test|TestCase|TestCaseSource|TestFixture|UnityTest|UnitySetUp|Theory|Fact|"
    r"TestMethod|TestClass)\s*[\](,]"
)
# How an asmdef marks a test assembly (Unity Test Framework).
TEST_ASSEMBLY = {
    "defineConstraints": "UNITY_INCLUDE_TESTS",
    "optionalUnityReferences": "TestAssemblies",
    "precompiledReferences": "nunit.framework.dll",
}


class UsageError(Exception):
    """Bad arguments or configuration: exit code 2."""


class NotNow(Exception):
    """The tool cannot run here yet: exit code 3."""


def is_unity(root: Path) -> bool:
    return has_marker(root, MARKERS["unity"])


def project(cwd: Path, given: str | None = None) -> Path:
    """The Unity project, else the .NET solution folder: argument, [roots], then marker search."""
    if given:
        kind = "unity" if is_unity(cwd / given) else "dotnet"
    else:
        configured = config_table(cwd, "roots")
        top = repo_top(cwd)
        chain = [cwd.resolve(), *cwd.resolve().parents]
        above = chain[: chain.index(top) + 1] if top in chain else chain[:1]
        unity = (
            "unity" in configured
            or any(is_unity(folder) for folder in above)
            or ("dotnet" not in configured and git_files(top, MARKERS["unity"]))
        )
        kind = "unity" if unity else "dotnet"
    return find_root(kind, cwd, given)


def inside(root: Path, name: str, *, typed: bool = False) -> str:
    """A folder of the project as posix text; one typed on the command line may be cwd-relative."""
    for base in (Path.cwd(), root) if typed else (root,):
        path = (base / name).resolve()
        if path.is_dir() and path.is_relative_to(root):
            return path.relative_to(root).as_posix()
    raise UsageError(f"not a folder of the project: {name}")


def beside(name: str | None) -> Path | None:
    """The folder of an existing file in this repository, so that it picks its own project."""
    if not name or not Path(name).is_file():
        return None
    folder = Path(name).resolve().parent
    return folder if folder.is_relative_to(repo_top(Path.cwd())) else None


def walk(top: Path) -> list[tuple[Path, list[str]]]:
    """Every folder Unity imports under `top` with its file names, parents before children."""
    found = []
    for folder, dirs, files in os.walk(top):
        # Unity imports neither hidden folders nor ones ending in "~".
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.endswith("~")]
        found.append((Path(folder), files))
    return found


def assembly_files(root: Path) -> list[tuple[Path, list[str]]]:
    """The folders of the Unity source roots, as `walk` gives them."""
    return [entry for top in UNITY_SOURCES for entry in walk(root / top)]


def local_packages(root: Path) -> list[Path]:
    """The folders of `file:` packages that the manifest names."""
    wanted = read_asmdef(root.joinpath(*PACKAGE_MANIFEST)).get("dependencies")
    base = root / PACKAGE_MANIFEST[0]
    return [
        (base / value.removeprefix(LOCAL_PACKAGE)).resolve()
        for value in (wanted.values() if isinstance(wanted, dict) else ())
        if isinstance(value, str) and value.startswith(LOCAL_PACKAGE)
    ]


def local_package_files(root: Path) -> list[tuple[Path, list[str]]]:
    """The folders of local packages outside the source roots, as `walk` gives them."""
    sources = [root / top for top in UNITY_SOURCES]
    found: dict[Path, list[str]] = {}
    for package in local_packages(root):
        around = root.is_relative_to(package)  # then the project's own folders are not its
        for here, files in walk(package):
            if any(here.is_relative_to(top) for top in sources):
                continue
            if not (around and here.is_relative_to(root)):
                found[here] = files
    return list(found.items())


def package_folders(root: Path) -> list[Path]:
    """Where the sources of packages outside the source roots are: the cache and local folders."""
    return [root.joinpath(*PACKAGE_CACHE), *local_packages(root)]


def predefined(parts: tuple[str, ...]) -> str:
    """The assembly of a script no asmdef owns, from its folder; "" when Unity compiles none."""
    if parts[:1] != UNITY_SOURCES[:1] or parts[1:2] == (UNCOMPILED,):
        return ""  # packages need an asmdef
    editor = "-Editor" if UNITY_EDITOR in parts[1:] else ""
    first = "-firstpass" if parts[1:2] and parts[1] in FIRSTPASS else ""
    return f"Assembly-CSharp{editor}{first}"


def read_asmdef(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def find_dotnet(given: str | None = None) -> str:
    """The dotnet host: --dotnet, the SDK variables, PATH, then the per-user and Windows folders."""
    name = "dotnet.exe" if os.name == "nt" else "dotnet"
    if given:
        if Path(given).is_file():
            return given
        raise UsageError(f"--dotnet: no such file: {given}")
    host = os.environ.get("DOTNET_HOST_PATH")
    sdk = os.environ.get("DOTNET_ROOT")
    for candidate in (host, Path(sdk) / name if sdk else None, shutil.which("dotnet")):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    programs = os.environ.get("PROGRAMFILES")
    for base in (Path(programs) if programs else None, Path.home()):
        folder = None if base is None else base / (".dotnet" if base == Path.home() else "dotnet")
        if folder and (folder / name).is_file():
            return str(folder / name)
    raise UsageError("dotnet not found: pass --dotnet PATH, set DOTNET_ROOT, or put it on PATH")


def run_dotnet(
    root: Path, args: list[str], given: str | None = None
) -> subprocess.CompletedProcess:
    env = {**os.environ, "DOTNET_CLI_UI_LANGUAGE": "en", "DOTNET_NOLOGO": "1"}
    return subprocess.run(
        [find_dotnet(given), *args],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


__all__ = ["RootError", "config_table", "repo_top"]
