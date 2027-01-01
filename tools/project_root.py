"""Find a project inside a repo by its vendor marker file, never by an assumed folder layout.

Usage: from project_root import RootError, config_table, find_root
Order: explicit argument, `[roots]` in `crepidoma.toml`, then tracked and untracked marker files.
"""

import os
import subprocess
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path, PurePosixPath

CONFIG = "crepidoma.toml"

# File names fixed by each vendor; the project root is the folder they are relative to.
MARKERS: dict[str, tuple[str, ...]] = {
    "unity": ("ProjectSettings/ProjectVersion.txt",),
    "node": ("package.json",),
    "go": ("go.mod",),
    "rust": ("Cargo.toml",),
    "python": ("pyproject.toml",),
    "dotnet": ("*.sln", "*.slnx"),
}

# Tried only when no marker above exists anywhere in the repo.
FALLBACKS: dict[str, tuple[str, ...]] = {"dotnet": ("*.csproj",)}


class RootError(ValueError):
    """No single project root; the message names the argument and the config key. Exit code 2."""


def env_without_git() -> dict[str, str]:
    """No inherited `GIT_*`, as a hook exports them: git reads the folder it is pointed at."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}


def repo_top(cwd: Path) -> Path:
    """Folder of the nearest `.git` entry or `crepidoma.toml` at or above cwd, else cwd."""
    start = cwd.resolve()
    for folder in (start, *start.parents):
        if (folder / ".git").exists() or (folder / CONFIG).is_file():
            return folder
    return start


def config_table(cwd: Path, name: str) -> dict[str, object]:
    """One table of the consumer's `crepidoma.toml`; empty when the file or table is missing."""
    path = repo_top(cwd) / CONFIG
    if not path.is_file():
        return {}
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8-sig")).get(name, {})
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise RootError(f"{CONFIG} is not valid UTF-8 TOML: {error}") from error
    if not isinstance(table, dict):
        raise RootError(f"[{name}] in {CONFIG} must be a table")
    return table


def git_files(top: Path, patterns: Iterable[str]) -> list[str]:
    """Tracked and unignored files matching the patterns in any folder, as repo-relative paths."""
    specs = [f":(glob)**/{pattern}" for pattern in patterns]
    command = ["git", "-C", str(top), "ls-files", "-z", "-co", "--exclude-standard", "--", *specs]
    done = subprocess.run(
        command, capture_output=True, encoding="utf-8", check=False, env=env_without_git()
    )
    return sorted({name for name in done.stdout.split("\0") if name}) if not done.returncode else []


def has_marker(folder: Path, patterns: Iterable[str]) -> bool:
    """True when the folder itself holds one of the marker files."""
    return any(next(folder.glob(pattern), None) for pattern in patterns)


def find_root(
    kind: str,
    cwd: Path,
    given: str | None = None,
    *,
    flag: str = "--project",
    list_files: Callable[[Path, Iterable[str]], list[str]] = git_files,
) -> Path:
    """Absolute root of the one project of this kind, or RootError saying how to choose it."""
    top = repo_top(cwd)
    groups = [MARKERS[kind], *([FALLBACKS[kind]] if kind in FALLBACKS else [])]
    accepted = [pattern for group in groups for pattern in group]
    configured = None if given else config_table(cwd, "roots").get(kind)
    for value, base, source in ((given, cwd, flag), (configured, top, f"[roots] {kind}")):
        if value:
            root = (base / str(value)).resolve()
            if not has_marker(root, accepted):
                raise RootError(f"{source}: no {' or '.join(accepted)} under {value}")
            return root
    hint = f"pass {flag} DIR or set {kind} under [roots] in {CONFIG}"
    for patterns in groups:
        found = search(top, cwd.resolve(), patterns, list_files)
        if len(found) > 1:
            names = ", ".join(folder.relative_to(top).as_posix() for folder in found[:8])
            raise RootError(f"{len(found)} {kind} projects ({names}); {hint}")
        if found:
            return found[0]
    raise RootError(f"no {kind} project found; {hint}")


def search(
    top: Path,
    here: Path,
    patterns: tuple[str, ...],
    list_files: Callable[[Path, Iterable[str]], list[str]],
) -> list[Path]:
    """The nearest marked folder at or above here, else every marked folder in the repo."""
    for folder in (here, *here.parents):
        if has_marker(folder, patterns):
            return [folder]
        if folder == top:
            break
    depth = len(PurePosixPath(patterns[0]).parts)  # one vendor's markers share one depth
    return sorted({(top / name).parents[depth - 1] for name in list_files(top, patterns)})
