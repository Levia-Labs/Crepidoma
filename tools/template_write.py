"""Plan and write starter files into one folder: never overwrite, never follow a link.

Usage: from template_write import apply, plan

A file is created, already the same, or left alone (other content, a link, something else in
the way). Writing is all or nothing: a failure removes what this call created, nothing else.
"""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path, PurePosixPath

CREATE, SAME, DIFFERS, LINK, BLOCKED = "create", "same", "differs", "link", "blocked"


def parts_of(relative: str) -> tuple[str, ...]:
    """The parts of a relative posix path that cannot leave its folder."""
    parts = tuple(relative.split("/"))
    if any(
        part in ("", ".", "..") or part.lower() == ".git" or "\\" in part or ":" in part
        for part in parts
    ):
        raise ValueError(f"unsafe starter path {relative!r}")
    return PurePosixPath(*parts).parts


def same_text(first: bytes, second: bytes) -> bool:
    return first.replace(b"\r\n", b"\n") == second.replace(b"\r\n", b"\n")


def state(root: Path, relative: str, data: bytes) -> str:
    path = root
    parts = parts_of(relative)
    for number, part in enumerate(parts, 1):
        path = path / part
        if path.is_symlink() or path.is_junction():
            return LINK
        if not path.exists():
            return CREATE
        if number < len(parts) and not path.is_dir():
            return BLOCKED
    if not path.is_file():
        return BLOCKED
    try:
        return SAME if same_text(path.read_bytes(), data) else DIFFERS
    except OSError:
        return BLOCKED


def plan(root: Path, outputs: dict[str, bytes]) -> dict[str, str]:
    """Destination to state; the folder itself may be reached through a link."""
    if root.exists() and not root.is_dir():
        raise ValueError(f"{root} is not a folder")
    base = root.resolve()
    if not Path(base.anchor).exists():
        raise ValueError(f"{root}: the drive or share {base.anchor} does not exist")
    return {relative: state(base, relative, data) for relative, data in outputs.items()}


def put(path: Path, data: bytes, created: list[Path]) -> None:
    # "x" creates exclusively: it refuses an existing file and a link, even a dangling one.
    with path.open("xb") as handle:
        created.append(path)
        handle.write(data)


def _missing(folder: Path) -> list[Path]:
    found = []
    while not folder.exists():
        if folder.parent == folder:
            raise OSError(f"{folder} does not exist")
        found.append(folder)
        folder = folder.parent
    return found[::-1]


def apply(root: Path, outputs: dict[str, bytes], states: dict[str, str]) -> None:
    """Write the entries planned as CREATE; on any failure remove them again and re-raise."""
    base = root.resolve()
    files: list[Path] = []
    folders: list[Path] = []
    try:
        for relative, found in states.items():
            if found != CREATE:
                continue
            path = base.joinpath(*parts_of(relative))
            for folder in _missing(path.parent):
                folder.mkdir()
                folders.append(folder)
            if not path.parent.resolve().is_relative_to(base):
                raise OSError(f"{relative} now leads outside the folder")
            put(path, outputs[relative], files)
    except BaseException:
        _undo(files, folders)
        raise


def _undo(files: list[Path], folders: list[Path]) -> None:
    """Remove only what this call created; carry on past anything that cannot be removed."""
    for path in reversed(files):
        with suppress(OSError):
            path.unlink()
    for folder in reversed(folders):
        with suppress(OSError):
            folder.rmdir()
