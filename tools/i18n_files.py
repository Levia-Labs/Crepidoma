"""Find translation packs in a repo, load them against the base shape and write them back.

Usage: from i18n_files import UsageError, find_packs, load_packs, rebased, write_packs
The base pack decides the structure: nested groups, or flat keys that hold dots.
"""

import codecs
import contextlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path, PurePosixPath

from i18n_keys import flatten, leaves
from i18n_plurals import split_form
from path_guard import checked
from project_root import git_files, repo_top
from web_common import load_json, path_setting, setting

# BCP 47 shaped: language, then optional script, region or numeric area.
LOCALE = r"[a-z]{2,3}(?:[-_](?:[A-Za-z]{4}|[A-Za-z]{2}|\d{3}))*"
NAMED = re.compile(r"^[A-Za-z0-9_-]+$")
MARK = "{locale}"
HINT = "pass --packs-dir DIR or set packs_dir under [i18n] in crepidoma.toml"

Path_ = tuple[str, ...]


class UsageError(ValueError):
    """Missing or contradictory input; exit code 2."""


@dataclass
class Pack:
    path: Path
    text: str
    data: dict
    bom: bool
    flat: dict = field(default_factory=dict)  # dotted key to value, keys the app can reach
    stray: dict[str, Path_] = field(default_factory=dict)  # keys written in the other shape


@dataclass
class Packs:
    base: str
    files: dict[str, Path]


@dataclass
class Shape:
    """Where the base pack keeps its keys."""

    nested: bool
    paths: dict[str, Path_]

    def path(self, key: str) -> Path_:
        if key in self.paths:
            return self.paths[key]
        # A plural form the base lacks sits beside the base's `_other`.
        form = split_form(key)
        if form and (other := self.paths.get(f"{form[0]}_other")):
            return (*other[:-1], other[-1].removesuffix("other") + form[1])
        return tuple(key.split(".")) if self.nested else (key,)


def check_pattern(pattern: str) -> str:
    parts = PurePosixPath(pattern)
    if pattern.count(MARK) != 1 or parts.is_absolute() or ".." in parts.parts or ":" in pattern:
        raise UsageError(f"--pattern is a relative path holding {MARK} once: {pattern!r}")
    return pattern


def matcher(pattern: str, named: list[str] | None = None) -> re.Pattern[str]:
    code = "|".join(map(re.escape, named)) if named else LOCALE
    head, tail = pattern.split(MARK)
    return re.compile(f"^{re.escape(head)}({code}){re.escape(tail)}$")


def pack_files(folder: Path, pattern: str, named: list[str] | None) -> dict[str, Path]:
    match = matcher(pattern, named)
    found = {}
    for path in sorted(folder.glob(pattern.replace(MARK, "*"))):
        hit = match.match(path.relative_to(folder).as_posix())
        if hit and path.is_file():
            found[hit.group(1)] = path
    return found


def keys_of(path: Path) -> set[str]:
    return set(flatten(load_json(path.read_text(encoding="utf-8-sig"))))


def share_a_key(paths: list[Path]) -> bool:
    """False for JSON that only looks like packs by name; unreadable files stay candidates."""
    try:
        keys = [keys_of(path) for path in paths]
    except (OSError, ValueError, AttributeError):
        return True
    filled = [found for found in keys if found]  # a new, empty pack says nothing either way
    return len(filled) == 1 or any(a & b for a, b in combinations(filled, 2))


def find_dir(
    top: Path,
    here: Path,
    pattern: str,
    list_files: Callable[[Path, Iterable[str]], list[str]] = git_files,
    named: list[str] | None = None,
) -> Path:
    """The one folder holding at least two packs; folders at or below `here` are preferred."""
    match = matcher(pattern, named)
    depth = len(PurePosixPath(pattern).parts)
    folders: dict[Path, list[Path]] = {}
    for name in list_files(top, [pattern.replace(MARK, "*")]):
        parts = PurePosixPath(name).parts
        if len(parts) >= depth and match.match("/".join(parts[-depth:])):
            folders.setdefault(top.joinpath(*parts[:-depth]), []).append(top / name)
    found = [folder for folder, paths in folders.items() if len(paths) > 1 and share_a_key(paths)]
    found = [folder for folder in found if folder.is_relative_to(here)] or found
    if len(found) != 1:
        names = ", ".join(folder.relative_to(top).as_posix() for folder in sorted(found)[:8])
        listed = f" ({names})" if names else ""
        raise UsageError(f"{len(found)} translation pack folders{listed}; {HINT}")
    return found[0]


def find_packs(
    folder: str | None, pattern: str | None, base: str | None, locales: str | None
) -> Packs:
    """Packs from arguments, `[i18n]` in crepidoma.toml, else from the files themselves."""
    here = Path.cwd().resolve()
    pattern = check_pattern(str(setting(pattern, "i18n", "pattern") or f"{MARK}.json"))
    listed = setting(locales, "i18n", "locales")
    named = listed.split(",") if isinstance(listed, str) else listed
    named = [str(code).strip() for code in named] if named else None
    if named and not all(NAMED.match(code) for code in named):
        raise UsageError("--locales takes letters, digits, '-' and '_' only")
    root = path_setting(folder, "i18n", "packs_dir") or find_dir(
        repo_top(here), here, pattern, named=named
    )
    if not root.is_dir():
        raise UsageError(f"not a folder: {root}; {HINT}")
    files = pack_files(root, pattern, named)
    if absent := [code for code in named or [] if code not in files]:
        raise UsageError(f"no pack file for locale {', '.join(absent)} in {root}")
    if not files:
        raise UsageError(f"no packs match {pattern} in {root}")
    chosen = setting(base, "i18n", "base") or (next(iter(files)) if len(files) == 1 else None)
    if chosen not in files:
        what = f"no pack for base {chosen}" if chosen else f"{len(files)} packs and no base locale"
        raise UsageError(f"{what}; pass --base CODE or set base under [i18n] in crepidoma.toml")
    return Packs(str(chosen), files)


def read_pack(path: Path) -> Pack:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
        data = load_json(text)
    except ValueError as error:
        raise ValueError(f"{path.name}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: a pack is a JSON object")
    return Pack(path=path, text=text, data=data, bom=raw.startswith(codecs.BOM_UTF8))


def shape_of(data: dict) -> Shape:
    """Flat only when nothing nests and a key holds a dot; a dotted key beside its group is not."""
    grouped = any(isinstance(value, dict) and value for value in data.values())
    found = [path for path, _ in leaves(data)]
    groups = {path[0] for path in found if len(path) > 1}
    paths = {
        ".".join(path): path
        for path in found
        if not (grouped and "." in path[0] and path[0].split(".")[0] in groups)
    }
    return Shape(grouped or not any("." in key for key in data), paths)


def fit(pack: Pack, shape: Shape) -> None:
    """Split the pack's leaves into those where the base would look and the strays."""
    for path, value in leaves(pack.data):
        key = ".".join(path)
        if path == shape.path(key):
            pack.flat[key] = value
        elif not (value == {} and key not in shape.paths):
            pack.stray[key] = path


def load_packs(packs: Packs) -> tuple[dict[str, Pack], Shape]:
    loaded = {code: read_pack(path) for code, path in packs.files.items()}
    shape = shape_of(loaded[packs.base].data)
    for pack in loaded.values():
        fit(pack, shape)
    if not loaded[packs.base].flat:
        raise UsageError(f"base pack {packs.base} has no keys: nothing to check")
    return loaded, shape


def rebased(loaded: dict[str, Pack], base: str, text: str) -> tuple[dict[str, Pack], Shape]:
    """The packs and shape as they would load if the base pack held `text`."""
    packs = {code: replace(pack, flat={}, stray={}) for code, pack in loaded.items()}
    packs[base] = replace(packs[base], text=text, data=json.loads(text))
    shape = shape_of(packs[base].data)
    for pack in packs.values():
        fit(pack, shape)
    return packs, shape


def write_packs(changes: list[tuple[Pack, str]]) -> None:
    """Write every pack or none: all are guarded first, a failed write restores the rest."""
    try:
        ready = [
            (checked(pack.path), (codecs.BOM_UTF8 if pack.bom else b"") + text.encode("utf-8"))
            for pack, text in changes
            if text != pack.text
        ]
    except ValueError as error:
        raise UsageError(str(error)) from error
    done: list[tuple[Path, bytes]] = []
    try:
        for path, body in ready:
            done.append((path, path.read_bytes()))
            path.write_bytes(body)
    except OSError:
        for path, old in done:
            with contextlib.suppress(OSError):
                path.write_bytes(old)
        raise
