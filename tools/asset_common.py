"""Shared base of the asset tools: project root, asset config table, git calls and capped output.

Usage: imported by the ``asset_*`` tools; not run on its own.

The project root is found by ``project_root`` from Unity's own marker file, so the project may sit
in any folder of the repo. The optional ``[asset]`` table of ``crepidoma.toml`` overrides the
defaults below. Paths are '/' separated and relative to the project root.
"""

from __future__ import annotations

import argparse
import fnmatch
import glob
import os
import subprocess
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, fields
from pathlib import Path

import path_guard
from project_root import config_table, find_root

# Unity fixes these folder names, relative to the project root: the asset database (Assets),
# embedded packages (Packages), the project settings and the package download cache.
ASSETS = "Assets"
PACKAGES = "Packages"
SETTINGS = "ProjectSettings"
LIBRARY = "Library"
PACKAGE_CACHE = f"{LIBRARY}/PackageCache"
# Characters of paths per command, well under the 32767 of a Windows command line.
ARG_LIMIT = 8000
# What git exports to its hooks, and a caller may leave behind, to point git somewhere else. The
# tools name the project folder themselves, so none of these may redirect a call.
INHERITED_GIT = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_PREFIX",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
)
_hook_index: dict[str, str] = {}  # the one exception, filled by commit_index
NO_LOCKS = {"GIT_OPTIONAL_LOCKS": "0"}
MAX_LINES = 20
MAX_BYTES = 1024


@dataclass(frozen=True)
class Config:
    roots: tuple[str, ...] = (ASSETS,)
    exclude: tuple[str, ...] = ()
    meta_roots: tuple[str, ...] = (ASSETS, PACKAGES, PACKAGE_CACHE)
    third_party: tuple[str, ...] = (PACKAGES,)
    own_content: tuple[str, ...] = ()
    shader_words: tuple[str, ...] = ()
    no_references: tuple[str, ...] = ()
    mods_source: str = ""
    mods_install: str = ""
    mods_backups: str = ""
    mods_keep: tuple[str, ...] = ()
    mods_exclude: tuple[str, ...] = ("*.meta",)


def rel_path(text: str) -> str:
    """A '/' separated path without a leading ``./`` or a trailing slash."""
    text = text.replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.rstrip("/")


def under(path: str, folder: str) -> bool:
    """True when ``path`` is ``folder`` or lies below it ('' and '.' are everything)."""
    return folder in ("", ".") or path == folder or path.startswith(folder + "/")


def below(folder: str, pattern: str) -> str:
    """The pathspec of the files matching ``pattern`` at any depth below a folder.

    The folder name is taken literally: ``[Game]`` is a folder, not a character class.
    """
    return f":(glob){glob.escape(folder)}/**/{pattern}"


def excluded(path: str, patterns: tuple[str, ...]) -> bool:
    """True when a folder prefix or glob of ``patterns`` covers the path."""
    return any(under(path, p) or fnmatch.fnmatchcase(path, p) for p in patterns)


def chunks(items: list[str], limit: int = ARG_LIMIT) -> Iterator[list[str]]:
    """The items in order, in parts whose command line text stays within ``limit`` characters."""
    part: list[str] = []
    used = 0
    for item in items:
        size = len(item) + 3  # a space and two quotes
        if part and used + size > limit:
            yield part
            part, used = [], 0
        part.append(item)
        used += size
    if part:
        yield part


def _value(key: str, value: object, default: object) -> object:
    if isinstance(default, str):
        if isinstance(value, str):
            return value
        raise ValueError(f"[asset] {key} must be a string")
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(rel_path(v) for v in value)
    raise ValueError(f"[asset] {key} must be a list of strings")


def load_config(cwd: Path | None = None) -> Config:
    """The ``[asset]`` table over the defaults; ValueError for an unknown key or a wrong type."""
    table = config_table(cwd or Path.cwd(), "asset")
    defaults = {f.name: f.default for f in fields(Config)}
    unknown = sorted(set(table) - set(defaults))
    if unknown:
        raise ValueError(f"[asset] unknown key: {', '.join(unknown)}")
    return Config(**{k: _value(k, v, defaults[k]) for k, v in table.items()})


def add_project(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project", help="Unity project folder (default: found by its marker)")


def project_root(given: str | None = None) -> Path:
    """The one Unity project: ``--project``, ``[roots] unity``, or discovery."""
    return find_root("unity", Path.cwd(), given, list_files=_marker_files)


def _marker_files(top: Path, patterns: Iterable[str]) -> list[str]:
    """``project_root.git_files`` through ``git``, so that discovery reads this repository."""
    specs = [f":(glob)**/{pattern}" for pattern in patterns]
    try:
        out = git(top, "ls-files", "-z", "-co", "--exclude-standard", "--", *specs)
    except RuntimeError:
        return []
    return sorted({name for name in out.split("\0") if name})


def project_path(root: Path, text: str) -> str | None:
    """A file argument as a project-relative path: as typed from here, else from the project root.

    None for a path outside the project, such as another folder's file in a hook's file list.
    """
    rel = rel_path(text)
    here = Path(os.path.normpath(Path.cwd().resolve() / rel))
    inside = here.is_relative_to(root)
    if inside and here.exists():
        return here.relative_to(root).as_posix()
    there = Path(os.path.normpath(root / rel))
    if there.exists() and there.is_relative_to(root):
        return there.relative_to(root).as_posix()
    return here.relative_to(root).as_posix() if inside else None


def exact_case(root: Path, rel: str) -> bool:
    """Whether the path exists with exactly this letter case, also on a case-blind file system."""
    current = root
    for part in rel.split("/"):
        if not current.is_dir() or part not in (p.name for p in current.iterdir()):
            return False
        current = current / part
    return True


def folder_arg(root: Path, text: str, flag: str) -> str:
    """A folder argument as a project-relative path; ValueError for one that is not there."""
    rel = project_path(root, text)
    if rel == ".":
        return ""
    if rel is None or not (root / rel).is_dir() or not exact_case(root, rel):
        raise ValueError(f"{flag}: no such folder: {text}")
    return rel


def git_env() -> dict[str, str]:
    """The environment of every git call of these tools: no lock taken just to save time.

    GIT_OPTIONAL_LOCKS=0 keeps a read from refreshing an index another program is using.
    """
    env = {k: v for k, v in os.environ.items() if k.upper() not in INHERITED_GIT}
    return env | NO_LOCKS | _hook_index


@contextmanager
def commit_index(root: Path) -> Iterator[None]:
    """Inside, git reads the index a commit hook is about to commit.

    ``git commit -- paths`` builds that index apart and names it in GIT_INDEX_FILE. It is kept only
    when it lies in the git folder of this very repository; another repository's is ignored.
    """
    index = os.environ.get("GIT_INDEX_FILE")
    if index:
        own = Path(git(root, "rev-parse", "--absolute-git-dir").strip()).resolve()
        # A relative name counts from the top of the work tree, where git runs its hooks.
        found = (Path(git(root, "rev-parse", "--show-toplevel").strip()) / index).resolve()
        if found.parent == own:
            _hook_index["GIT_INDEX_FILE"] = str(found)
    try:
        yield
    finally:
        _hook_index.clear()


def checked(path: Path) -> Path:
    """``path_guard.checked``, whose own git call must not be redirected either."""
    swapped = (*INHERITED_GIT, *NO_LOCKS)
    held = {n: os.environ.pop(n) for n in list(os.environ) if n.upper() in swapped}
    os.environ.update(NO_LOCKS)
    try:
        return path_guard.checked(path)
    finally:
        for name in NO_LOCKS:
            os.environ.pop(name, None)
        os.environ.update(held)


def git(root: Path, *args: str, ok: tuple[int, ...] = (0,), stdin: str | None = None) -> str:
    """Output of one git command; RuntimeError on an exit code outside ``ok``."""
    done = subprocess.run(
        ["git", *args],
        cwd=root,
        env=git_env(),
        input=None if stdin is None else stdin.encode("utf-8"),
        capture_output=True,
        check=False,
    )
    if done.returncode not in ok:
        raise RuntimeError(
            done.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} failed"
        )
    return done.stdout.decode("utf-8", "replace")


def read_file(path: Path) -> str:
    """A file as text; bad bytes are replaced and a missing file reads as empty."""
    try:
        data = path.read_bytes()
    except (FileNotFoundError, IsADirectoryError):
        return ""
    wide = data.startswith((b"\xff\xfe", b"\xfe\xff"))  # a UTF-16 byte order mark
    text = data.decode("utf-16" if wide else "utf-8", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def cap(lines: list[str], max_lines: int = MAX_LINES, max_bytes: int = MAX_BYTES) -> list[str]:
    """The leading lines that fit both limits, the last one saying how many were left out."""
    if len(lines) <= max_lines and len("\n".join(lines).encode("utf-8")) <= max_bytes:
        return lines
    shown: list[str] = []
    used = 0
    for line in lines[: max_lines - 1]:
        size = len(line.encode("utf-8")) + 1
        if used + size > max_bytes - 64:
            break
        shown.append(line)
        used += size
    return [*shown, f"... {len(lines) - len(shown)} more lines (--report FILE)"]


def write_report(name: str, text: str) -> Path:
    """Write ``text`` to a file inside the repository; ValueError for a path outside it."""
    target = checked(Path(name))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def say(text: str, stream=None) -> None:
    """Print a line; a character the console cannot encode is escaped, never an error."""
    stream = stream or sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding, "replace"), file=stream)


def emit(lines: list[str], report: str | None = None) -> None:
    """Print the capped lines; with ``report`` also write every line there."""
    if report:
        write_report(report, "".join(f"{line}\n" for line in lines))
    for line in cap(lines):
        say(line)
