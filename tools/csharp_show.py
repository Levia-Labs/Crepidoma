"""Print one C# type or member, a line range, the matches or the outline of a file, bounded.

Usage: csharp_show.py FILE|NAME [MEMBER|Type.Member|A-B] [--project DIR] [--public]
       [--find REGEX [-C N]] [--max N]
A NAME (`Type`, `Type.Member`, `Type Member`) is looked up the way csharp_where finds it.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import csharp_source as cs
import path_guard
from csharp_where import NAME, code_hits, declared

RANGE = re.compile(r"(\d+)(?:\s*[-:,]\s*(\d+))?")
CANDIDATE = re.compile(r"(?<!\w)([^\W\d]\w*)(?:<[^()]*>)?\s*(?:\(|=>|\{|=(?![=>])|;|:|,|$)")
PATHLIKE = re.compile(
    r"[/\\]|\.(?:cs|md|py|json|ya?ml|txt|toml|asmdef|asmref|csproj|slnx?|uxml|uss|shader|xml)$",
    re.I,
)
LISTED = 15
# (index of the source line a row shows, last index of its block, the row)
Row = tuple[int | None, int, str]


def locate(root: Path, config: dict, given: str) -> tuple[Path, str]:
    """The file as given, else under a configured root, else the one file ending with that path."""
    for base in (Path.cwd(), root, *(root / name for name in config["roots"])):
        if (base / given).is_file():
            path = base / given
            break
    else:
        tail = "/" + given.replace("\\", "/").lstrip("./")
        pattern = "*" + cs.literal(tail.rsplit("/", 1)[1])
        found = [p for p in cs.list_files(root, [pattern]) if f"/{p}".endswith(tail)]
        if len(found) != 1:
            listed = "\n".join(f"  {p}" for p in found[:10])
            raise cs.UsageError(f"{given}: {len(found)} files match\n{listed}".rstrip())
        path = root / found[0]
    try:
        path = path_guard.checked(path, protect_config=False)
    except ValueError as error:
        raise cs.UsageError(str(error)) from None
    shown = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.as_posix()
    return path, shown


def is_name(root: Path, config: dict, given: str) -> bool:
    bases = (Path.cwd(), root, *(root / name for name in config["roots"]))
    return bool(
        NAME.fullmatch(given)
        and not PATHLIKE.search(given)
        and not any((base / given).is_file() for base in bases)
    )


def split(text: str) -> tuple[list[str], list[str]]:
    """Source lines and their masked twins, index for index."""
    lines = text.split("\n")
    if lines and not lines[-1]:
        lines.pop()
    return lines, cs.mask(text).split("\n")[: len(lines)]


def member_spans(masked: list[str], name: str) -> list[tuple[int, int]]:
    """Zero-based inclusive ranges of every declaration of `name`, leading attributes included."""
    owner, _, member = name.replace("@", "").rpartition(".")
    types = cs.type_spans(masked) if owner else []
    parameters = cs.parameter_lines(masked)
    spans: list[tuple[int, int]] = []
    for start in cs.declarations(masked, member):
        if owner and cs.enclosing(types, start, member) != owner:
            continue
        if member in parameters.get(start, ()):
            spans.append((start, start))  # a parameter is its own line, not the list around it
            continue
        if spans and spans[-1][0] <= start <= spans[-1][1]:
            continue  # a constructor, or the second header of an `#if`, inside one already taken
        first = start
        while first and re.fullmatch(r"\s*\[.*\]\s*", masked[first - 1]):
            first -= 1
        spans.append((first, cs.extent(masked, start)))
    return spans


def find_name(root: Path, config: dict, name: str) -> list[tuple[str, int]]:
    """(path, line index) of each declaration of `Name` or `Type.Member`; types win over members."""
    owner, _, member = name.replace("@", "").rpartition(".")
    words = [word for word in (owner, member) if word]
    hits, sources = code_hits(root, cs.grep(root, words, cs.specs(config, "cs")))
    if not owner:
        every = declared(hits, sources, member)
        types = [found for found in every if found[3] == "type"]
        return [(path, number - 1) for path, number, *_ in types or every]
    owners = {path for path, *_, kind in declared(hits, sources, owner) if kind == "type"}
    return [
        (path, first)
        for path in sorted(owners)
        for first, _ in member_spans(sources[path][0], name)
    ]


def one_file(root: Path, config: dict, name: str) -> str | None:
    """The file declaring `name`; several are listed for the caller to choose from."""
    matches = find_name(root, config, name)
    files = sorted({path for path, _ in matches})
    if len(files) > 1:
        rows = [f"  {path}:{index + 1}" for path, index in sorted(matches)]
        rows = cs.repo_nav.cap(rows, LISTED)
        raise cs.UsageError("\n".join([f"{name}: {len(files)} files declare it, name one", *rows]))
    return files[0] if files else None


def outline(masked: list[str], lines: list[str], public: bool) -> list[Row]:
    level, parameters = cs.member_lines(masked), cs.parameter_lines(masked)
    rows = []
    for index, code in enumerate(masked):
        names = {match.group(1) for match in CANDIDATE.finditer(code)}
        wanted = not public or "public" in code
        declares = index in parameters or any(
            cs.declaration(code, name, index in level) for name in names
        )
        if wanted and declares:
            row = f"{index + 1:5d}  {lines[index].strip()[:100]}"
            rows.append((index, len(lines) - 1, row))
    return rows


def numbered(shown: str, lines: list[str], spans: list[tuple[int, int]]) -> list[Row]:
    rows: list[Row] = []
    for first, last in spans:
        rows.append((None, last, f"{shown}:{first + 1}-{last + 1}"))
        rows += [(i, last, f"{i + 1:>4}  {lines[i]}") for i in range(first, last + 1)]
    return rows


def matches(shown: str, lines: list[str], pattern: str, context: int) -> list[Row]:
    try:
        wanted = re.compile(pattern)
    except re.error as error:
        raise cs.UsageError(f"bad pattern: {error}") from None
    near = sorted(
        {
            i
            for at, line in enumerate(lines)
            if wanted.search(line)
            for i in range(max(0, at - context), min(len(lines), at + context + 1))
        }
    )
    if not near:
        return []
    end = len(lines) - 1
    rows: list[Row] = [(None, end, shown)]
    for previous, i in zip([near[0] - 1, *near], near, strict=False):
        rows += [(None, end, "  --")] if i != previous + 1 else []
        rows.append((i, end, f"{i + 1:>4}  {lines[i]}"))
    return rows


def fit(shown: str, rows: list[Row], limit: int, size: int, noun: str = "lines") -> list[str]:
    """The rows within `limit` rows and `size` bytes; if cut, the last one says where to go on."""
    texts = [text for *_, text in rows]
    if len(texts) <= limit and len("\n".join(texts).encode()) <= size:
        return texts
    kept: list[str] = []
    used = 0
    for _, _, text in rows:
        used += len(text.encode()) + 1
        if len(kept) >= limit - 1 or used > size - 200:
            break
        kept.append(text)
    cut = len(kept)
    # A first line over the budget is shortened, so that the pointer always moves on.
    if not any(line is not None for line, _, _ in rows[:cut]):
        at = next((i for i, row in enumerate(rows) if row[0] is not None), None)
        if at is not None:
            kept = [*texts[:at], texts[at][: size // 4] + " ..."]
            cut = at + 1
    omitted = [(line, last) for line, last, _ in rows[cut:] if line is not None]
    if not omitted:
        return kept
    spans: dict[int, int] = {}
    for line, last in omitted:
        spans.setdefault(last, line)
    where = ", ".join(f"{first + 1}-{last + 1}" for last, first in list(spans.items())[:3])
    quoted = f'"{shown}"' if " " in shown else shown
    return [*kept, f"... {len(omitted)} more {noun}; next: {quoted} {where}"]


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = cs.project_parser("csharp:show", __doc__, roots=False)
    parser.add_argument("file", help="a file, or a type or Type.Member name")
    parser.add_argument("what", nargs="?", help="a member name, Type.Member, or lines like 120-160")
    parser.add_argument("--public", action="store_true", help="outline the public surface only")
    parser.add_argument("--find", help="lines matching this regular expression")
    parser.add_argument("-C", "--context", type=int, default=2)
    parser.add_argument("--max", type=int, help="most lines printed")
    return parser.parse_args(argv)


def run(argv: list[str] | None) -> int:
    args = parse_args(argv)
    root, config = cs.open_project(args, cs.beside(args.file))
    what = args.what
    if is_name(root, config, args.file):
        name = args.file
        if what and not RANGE.fullmatch(what) and "." not in name:
            name, what = f"{name}.{what}", None
        shown = one_file(root, config, name)
        if shown is None:
            print(f"{name}: no declaration in the project")
            return 1
        path = root / shown
        what = what or (None if args.public else name)
    else:
        path, shown = locate(root, config, args.file)
    text = cs.read(path)
    lines, masked = split(text)
    limit = max(3, args.max or config["show_max"])
    size = max(4096, limit * 100) if args.max else 4096
    span = RANGE.fullmatch(what or "")
    noun = "lines"

    if args.find:
        rows = matches(shown, lines, args.find, args.context)
        missing = f"{shown}: no line matches /{args.find}/"
    elif span:
        first = max(1, int(span[1]))
        last = min(len(lines), int(span[2] or first))
        rows = numbered(shown, lines, [(first - 1, last - 1)]) if first <= last else []
        missing = f"{shown}: {len(lines)} lines, nothing at {what}"
    elif path.suffix.lower() != ".cs":
        raise cs.UsageError(
            f"{shown} is not C#: give a line range, or task repo:section -- {shown} NAME"
        )
    elif what:
        rows = numbered(shown, lines, member_spans(masked, what))
        missing = f"{what}: no declaration in {shown}"
    else:
        cap = config["max_lines"]
        head = f"{shown}: {len(lines)} lines, {cap - len(lines)} left of {cap}"
        rows = [(None, len(lines) - 1, head), *outline(masked, lines, args.public)]
        limit, noun, missing = args.max or cs.repo_nav.OUTLINE_MAX, "declarations", head
    if not rows:
        print(missing)
        return 1
    print("\n".join(fit(shown, rows, limit, size, noun)))
    return 0


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
