"""Shared parts of the brand tools: settings, console, value parsers and guarded writes.

Usage: imported by brand_icons, brand_social and brand_check.
"""

import contextlib
import os
import re
import secrets
import sys
from pathlib import Path

import path_guard
from project_root import CONFIG, RootError, config_table, repo_top

HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
NUMBERS = re.compile(r"[0-9]{1,5}(?:,[0-9]{1,5})*")


class BrandError(Exception):
    """A message for the user; code 2 is a usage error, code 1 a refusal."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


def console() -> None:
    """Let any character through a piped console instead of raising."""
    for stream in (sys.stdout, sys.stderr):
        if reconfigure := getattr(stream, "reconfigure", None):
            reconfigure(encoding="utf-8", errors="backslashreplace")


class Settings:
    """Command-line values first, then one table of `crepidoma.toml`."""

    def __init__(self, cwd: Path, args: object, section: str, keys: tuple[str, ...]) -> None:
        self.cwd, self.args, self.section = cwd, args, section
        names = section.split(".")
        try:
            table = config_table(cwd, names[0])
        except RootError as error:
            raise BrandError(str(error)) from error
        for name in names[1:]:
            table = table.get(name, {})
            if not isinstance(table, dict):
                raise BrandError(f"[{section}] in {CONFIG} must be a table")
        # Subtables belong to the sibling tools, which validate their own keys.
        unknown = [k for k, v in table.items() if k not in keys and not isinstance(v, dict)]
        if unknown:
            raise BrandError(f"unknown key in [{section}] of {CONFIG}: {', '.join(unknown)}")
        self.table = table

    def get(self, key: str, default: object = None) -> object:
        given = getattr(self.args, key, None)
        return self.table.get(key, default) if given is None else given

    def require(self, key: str) -> object:
        value = self.get(key)
        if value is None or value == "":
            flag = "--" + key.replace("_", "-")
            raise BrandError(f"{flag} or [{self.section}] {key} in {CONFIG} is required")
        return value

    def path(self, key: str, required: bool = True) -> Path | None:
        """A command-line path is relative to cwd, a configured one to the repository root."""
        value = self.require(key) if required else self.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise BrandError(f"[{self.section}] {key} must be a string")
        base = self.cwd if getattr(self.args, key, None) is not None else repo_top(self.cwd)
        return base / value


def parse_color(value: object, name: str = "colour") -> tuple[int, int, int]:
    if not isinstance(value, str) or not HEX_COLOR.fullmatch(value):
        raise BrandError(f"{name} must be a hex colour, #rgb or #rrggbb: {value!r}")
    digits = value[1:] if len(value) == 7 else "".join(2 * c for c in value[1:])
    return int(digits[:2], 16), int(digits[2:4], 16), int(digits[4:], 16)


def parse_sizes(value: object, name: str, most: int) -> tuple[int, ...]:
    """Pixel sides from `16,32` or a TOML list, sorted and unique; empty or `none` skips a group."""
    items = value
    if isinstance(value, str):
        if value in ("", "none"):
            return ()
        items = [int(x) for x in value.split(",")] if NUMBERS.fullmatch(value) else None
    if not isinstance(items, (list, tuple)) or not all(
        type(x) is int and 1 <= x <= most for x in items
    ):
        raise BrandError(f"{name} must be whole numbers from 1 to {most}: {value!r}")
    return tuple(sorted(set(items)))


def parse_share(value: object, name: str) -> float:
    """A share of a side kept clear, at least 0 and below 0.5."""
    try:
        number = float("nan") if isinstance(value, bool) else float(value)
    except (TypeError, ValueError):
        number = float("nan")
    if not 0 <= number < 0.5:
        raise BrandError(f"{name} must be at least 0 and below 0.5: {value!r}")
    return number


def guarded(path: Path) -> Path:
    """The path to write: inside the repository and outside protected folders."""
    try:
        path_guard.checked(path)
        # Only the parent is resolved: a link at the file name is replaced, not followed.
        return path_guard.checked(path.parent) / path.name
    except (ValueError, OSError) as error:
        raise BrandError(str(error)) from error


def write_outputs(outputs: dict[Path, bytes], inputs: list[Path], force: bool) -> None:
    """Write all files or none: never over an input, over an existing file only with force."""
    planned = {guarded(path): data for path, data in outputs.items()}
    existing = [path for path in planned if os.path.lexists(path)]
    for path in existing:
        if path.exists() and any(source.exists() and path.samefile(source) for source in inputs):
            raise BrandError(f"output {path.name} is an input file; choose another output")
        if path.is_dir():
            raise BrandError(f"output {path.name} is a folder")
    if existing and not force:
        names = ", ".join(path.name for path in existing[:8])
        raise BrandError(f"{len(existing)} outputs exist ({names}); pass --force to replace", 1)
    for path in existing:
        if not path.is_symlink() and not os.access(path, os.W_OK):
            raise BrandError(f"cannot replace {path.name}: read-only; nothing was changed", 1)
    replace_all(planned)


def beside(path: Path, suffix: str) -> Path:
    return path.parent / f".{secrets.token_hex(8)}{suffix}"


def replace_all(planned: dict[Path, bytes]) -> None:
    """Stage every file beside its target, move the old files aside, then move the new ones in."""
    staged: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    placed: list[Path] = []
    path = Path()
    try:
        for path, data in planned.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            staged[path] = beside(path, ".tmp")
            staged[path].write_bytes(data)
        # Moving every old file away first shows that each can be replaced before any is.
        for path in planned:
            if os.path.lexists(path):
                backup = beside(path, ".old")
                path.replace(backup)
                backups[path] = backup
        for path, temporary in staged.items():
            temporary.replace(path)
            placed.append(path)
    except BaseException as error:
        stuck = restore(placed, backups)
        if not isinstance(error, OSError):
            raise
        state = f"old files left as {', '.join(stuck)}" if stuck else "nothing was changed"
        reason = error.strerror or str(error)
        raise BrandError(f"cannot replace {path.name}: {reason}; {state}", 1) from error
    finally:
        for temporary in staged.values():
            with contextlib.suppress(OSError):
                temporary.unlink()
    for backup in backups.values():
        with contextlib.suppress(OSError):
            backup.unlink()


def restore(placed: list[Path], backups: dict[Path, Path]) -> list[str]:
    """Put the previous files back; returns the names of backups that could not be."""
    for path in placed:
        if path not in backups:
            with contextlib.suppress(OSError):
                path.unlink()
    stuck = []
    for path, backup in backups.items():
        try:
            backup.replace(path)
        except OSError:
            stuck.append(backup.name)
    return stuck
