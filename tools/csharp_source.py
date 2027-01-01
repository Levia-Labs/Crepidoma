"""Shared C# reading for the csharp tools: config, search, declarations and member extents.

Usage: imported by the csharp_*.py tools; no command line of its own.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from itertools import takewhile
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "crepidoma" / "scripts"
if _SCRIPTS.is_dir() and str(_SCRIPTS) not in sys.path:
    sys.path.append(str(_SCRIPTS))

import csharp_layout as layout  # noqa: E402
import csharp_text  # noqa: E402
import hooks_line_cap  # noqa: E402
import path_guard  # noqa: E402
import repo_nav  # noqa: E402
from csharp_layout import NotNow, RootError, UsageError, beside, inside  # noqa: E402, F401
from csharp_members import (  # noqa: E402, F401
    declarations,
    enclosing,
    parameter_lines,
    type_spans,
)
from csharp_parse import declaration, extent, mask, member_lines  # noqa: E402, F401

DEFAULTS = {
    "roots": [],
    "test_markers": [],
    "max_lines": hooks_line_cap.MAX_LINES,  # the cap the plugin hooks enforce
    "room_warn": 0,
    "show_max": repo_nav.SECTION_MAX,
    "fmt_paths": [],
    "solution": "",
    "projects": [],
    "sync": False,
    "max_parts": 0,  # csharp:partials limits; 0 is none
    "max_part_lines": 0,
    "inspect_baseline": "",
    "inspect_include": [],
}
# Git reads these in a pathspec as more than themselves. A class of one keeps each literal; a
# backslash escape would not, as Git for Windows takes it for a separator.
_SPECIAL = re.compile(r"[\[*?\\]")
_TOKEN = re.compile(r"\[(\\\\|[\[*?])\]|(\*)|(.)", re.S)


def load_config(cwd: Path) -> dict:
    """DEFAULTS overlaid with the [csharp] table of crepidoma.toml; unknown keys are kept."""
    try:
        table = layout.config_table(cwd, "csharp")
    except RootError as error:
        raise UsageError(str(error)) from None
    for key, value in table.items():
        if key in DEFAULTS and not isinstance(value, type(DEFAULTS[key])):
            raise UsageError(f"crepidoma.toml: csharp.{key} must be {type(DEFAULTS[key]).__name__}")
        if isinstance(value, list) and not all(isinstance(item, str) for item in value):
            raise UsageError(f"crepidoma.toml: csharp.{key} must hold strings")
    return {**DEFAULTS, **table}


def project_parser(prog: str, doc: str, *, roots: bool = True) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=doc.splitlines()[0])
    parser.add_argument("--project", help="project folder; [roots] unity or dotnet, else found")
    if roots:
        parser.add_argument("--root", action="append", help="source folder; [csharp] roots")
    return parser


def open_project(args: argparse.Namespace, cwd: Path | None = None) -> tuple[Path, dict]:
    """The project root and its settings, source roots resolved."""
    cwd = cwd or Path.cwd()
    root = layout.project(cwd, args.project)
    config = load_config(cwd)
    typed = getattr(args, "root", None)
    named = typed or config["roots"]
    found = named
    if not named and layout.is_unity(root):
        found = [name for name in layout.UNITY_SOURCES if (root / name).is_dir()]
    roots = [inside(root, name, typed=bool(typed)) for name in found]
    if named:
        _require_sources(root, roots)
    return root, {**config, "roots": roots or ["."]}


def _require_sources(root: Path, roots: list[str]) -> None:
    """A root that was asked for and holds no source would pass every check unseen."""
    patterns = specs({"roots": roots}, "cs")
    files = list_files(root, patterns)
    for name, pattern in zip(roots, patterns, strict=True):
        if not any(map(_matcher([pattern]), files)):
            raise UsageError(f"no .cs file under source root {name}; see --root, [csharp] roots")


def literal(name: str) -> str:
    """The name as a git pathspec that matches only itself."""
    return _SPECIAL.sub(lambda hit: r"[\\]" if hit[0] == "\\" else f"[{hit[0]}]", name)


def specs(config: dict, suffix: str) -> list[str]:
    """Git pathspecs for `suffix` files under the source roots; "." means the whole project."""
    return [
        f"*.{suffix}" if name == "." else f"{literal(name)}/*.{suffix}" for name in config["roots"]
    ]


def _git(root: Path, *args: str) -> str | None:
    result = repo_nav.run(["git", "-C", str(root), *args])
    # grep and friends answer 1 for "nothing matched"; anything above is "cannot".
    return result.stdout if result.returncode in (0, 1) else None


def _parts(pattern: str) -> list[str | None]:
    """The characters a pathspec of ours stands for, None for each wildcard."""
    tokens = _TOKEN.findall(pattern)
    return [None if star else (escaped or plain)[-1] for escaped, star, plain in tokens]


def _matcher(patterns: list[str]):
    """Whether a relative path matches a pathspec; `*` crosses folders, as git's does."""
    wanted = [
        re.compile("".join(".*" if c is None else re.escape(c) for c in _parts(p)) + r"\Z", re.S)
        for p in patterns
    ]
    return lambda path: any(p.match(path) for p in wanted)


def _walk(root: Path, patterns: list[str]) -> list[str]:
    matches = _matcher(patterns)
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in layout.GENERATED]
        for name in files:
            rel = (Path(folder) / name).relative_to(root).as_posix()
            if matches(rel):
                found.append(rel)
    return sorted(found)


def _nested(root: Path, patterns: list[str]) -> list[str]:
    """Matching files of submodules and nested repositories: git lists none of them here."""
    listed = _git(root, "ls-files", "-z", "-s", "-o", "--exclude-standard")
    if listed is None:
        return []
    # Mode 160000 is git's entry for another repository; an untracked one ends in "/".
    rows = listed.split("\0")
    folders = {row.split("\t", 1)[1] for row in rows if row.startswith("160000 ")}
    folders |= {row.rstrip("/") for row in rows if row.endswith("/")}
    matches, found = _matcher(patterns), []
    prefixes = ["".join(takewhile(lambda c: c is not None, _parts(p))) for p in patterns]
    for folder in sorted(folders):
        inside = f"{folder}/"
        wanted = any(inside.startswith(p) or p.startswith(inside) for p in prefixes)
        # Without a `.git` of its own (not checked out) git would list this repository again.
        if wanted and (root / folder / ".git").exists():
            names = (inside + name for name in list_files(root / folder, ["*"]))
            found += [name for name in names if matches(name)]
    return found


def list_files(root: Path, patterns: list[str]) -> list[str]:
    """Tracked and new, unignored files matching the pathspecs, nested repositories included."""
    out = _git(root, "ls-files", "-z", "-co", "--exclude-standard", "--", *patterns)
    if out is None:
        return _walk(root, patterns)
    own = {name for name in out.split("\0") if name and (root / name).is_file()}
    return sorted(own.union(_nested(root, patterns)))


def read(path: Path) -> str:
    return csharp_text.decode(path.read_bytes())[0]


def _searched(root: Path, patterns: list[str], *args: str) -> tuple[str, list[str]] | None:
    """`git grep` over tracked files, and the new unignored files it does not see.

    Both run at once: `git grep --untracked` does the same work far slower on a large tree.
    """
    with ThreadPoolExecutor(1) as pool:
        listing = pool.submit(
            _git, root, "ls-files", "-z", "-o", "--exclude-standard", "--", *patterns
        )
        out = _git(root, "grep", "-I", "-z", *args, "--", *patterns)
        new = listing.result()
    if out is None or new is None:
        return None
    unseen = [name for name in new.split("\0") if name and (root / name).is_file()]
    return out, unseen + _nested(root, patterns)


def grep(root: Path, names: list[str], patterns: list[str]) -> list[tuple[str, int, str]]:
    """(path, line, text) for every whole-word hit of any name."""
    wanted = [part for name in names for part in ("-e", name)]
    word = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)")
    return _matching(root, patterns, word, "-w", "-F", *wanted)


def grep_any(root: Path, texts: list[str], patterns: list[str]) -> list[tuple[str, int, str]]:
    """Lines holding any of the texts, each plain words and colons, anywhere in the line.

    git tries many `-e` needles one after another; one alternation stays fast with hundreds.
    """
    either = "|".join(texts)
    return _matching(root, patterns, re.compile(either), "-E", "-e", either)


def _matching(
    root: Path, patterns: list[str], word: re.Pattern[str], *args: str
) -> list[tuple[str, int, str]]:
    found = _searched(root, patterns, "-n", *args)
    rows, rest = [], None
    if found is not None:
        parts = (row.split("\0", 2) for row in found[0].split("\n") if row)
        rows = [(row[0], int(row[1]), row[2]) for row in parts if len(row) == 3]
        rest = found[1]
    rows += [
        (path, number, line)
        for path in (_walk(root, patterns) if rest is None else rest)
        for number, line in enumerate(read(root / path).splitlines(), 1)
        if word.search(line)
    ]
    return sorted(set(rows))


def line_counts(root: Path, patterns: list[str]) -> dict[str, int]:
    found = _searched(root, patterns, "-c", "-e", "")
    counts, rest = {}, None
    if found is not None:
        parts = (row.split("\0") for row in found[0].split("\n") if row)
        counts = {row[0]: int(row[1]) for row in parts if len(row) == 2}
        rest = found[1]
    for path in _walk(root, patterns) if rest is None else rest:
        counts[path] = len(read(root / path).splitlines())
    return counts


def bound(rows: list[str], lines: int = 20, size: int = 1024) -> list[str]:
    """Rows cut to the line and byte budget, the last row saying how many were dropped."""
    rows = repo_nav.cap(rows, lines)
    if len("\n".join(rows).encode()) <= size:
        return rows
    kept: list[str] = []
    used = 0
    for row in rows:
        used += len(row.encode()) + 1
        if used > size - 40:
            break
        kept.append(row)
    return [*kept, f"... {len(rows) - len(kept)} more"]


def write_report(target: str, rows: list[str]) -> None:
    try:
        path = path_guard.checked(Path(target))
    except ValueError as error:
        raise UsageError(str(error)) from None
    path.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")


def run_main(body, argv: list[str] | None) -> int:
    """Shared entry: UTF-8 streams; UsageError and NotNow become one line and exit 2 or 3."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return body(argv)
    except (UsageError, RootError) as error:
        print(error, file=sys.stderr)
        return 2
    except NotNow as reason:
        print(reason, file=sys.stderr)
        return 3
