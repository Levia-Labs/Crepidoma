"""Where a C# symbol is declared, used, tested and documented, in one short answer.

Usage: csharp_where.py NAME[,NAME|Type.Member] [--project DIR] [--root DIR]...
       [--refs N] [--report FILE]
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import csharp_source as cs

NAME = re.compile(r"@?[^\W\d]\w*(?:\.@?[^\W\d]\w*)?")
Hits = list[tuple[str, int, str]]


def code_hits(root: Path, hits: Hits) -> tuple[Hits, dict]:
    """The C# hits, with each file's masked lines, member-level lines and source lines."""
    sources: dict[str, tuple[list[str], set[int], list[str]]] = {}
    kept = []
    for path, number, _ in hits:
        if not path.endswith(".cs"):
            continue
        if path not in sources:
            source = cs.read(root / path)
            masked = cs.mask(source).split("\n")
            sources[path] = (
                masked,
                cs.member_lines(masked),
                source.split("\n"),
                cs.parameter_lines(masked),
            )
        kept.append((path, number, sources[path][2][number - 1]))
    return kept, sources


def uses(masked: str, word: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", masked) is not None


def in_code(hits: Hits, sources: dict, word: str) -> Hits:
    """The hits where `word` is left after comments and literals are masked."""
    return [h for h in hits if h[0] in sources and uses(sources[h[0]][0][h[1] - 1], word)]


def declared(hits: Hits, sources: dict, name: str) -> list[tuple[str, int, str, str]]:
    """(path, line, text, kind) of each code hit that declares `name`."""
    found = []
    for path, number, text in in_code(hits, sources, name):
        masked, level, _, parameters = sources[path]
        primary = "member" if name in parameters.get(number - 1, ()) else None
        if kind := cs.declaration(masked[number - 1], name, number - 1 in level) or primary:
            found.append((path, number, text.strip(), kind))
    return found


def test_files(sources: dict, markers: list[str]) -> set[str]:
    """Files holding a test attribute, plus whatever [csharp] test_markers names."""
    return {
        path
        for path, (masked, *_) in sources.items()
        if any(marker in f"/{path}" for marker in markers)
        or cs.layout.TEST_ATTRIBUTE.search("\n".join(masked))
    }


def limited(rows: list[str], limit: int) -> list[str]:
    extra = len(rows) - limit
    return rows[:limit] + ([f"  ... {extra} more"] if extra > 0 else [])


def blocks(name: str, hits: Hits, sources: dict, suite: set[str]) -> tuple[list, bool]:
    """The four (title, rows) answers for one name, and whether it is declared anywhere."""
    owner, _, member = name.rpartition(".")
    code = in_code(hits, sources, member)
    spans: dict[str, list] = {}

    def inside(path: str, number: int) -> bool:
        if path not in spans:
            spans[path] = cs.type_spans(sources[path][0])
        return cs.enclosing(spans[path], number - 1, member) == owner

    found = [
        (kind != "type", path in suite, path, number, text)
        for path, number, text, kind in declared(hits, sources, member)
        if not owner or inside(path, number)
    ]
    named = {(path, number) for *_, path, number, _ in found}
    plain = [hit for hit in code if hit[0] not in suite and hit[:2] not in named]
    per_file = Counter(path for path, _, _ in plain)
    tests = sorted({path for path, _, _ in code if path in suite})
    docs = [f"  {p}:{n}" for p, n, t in hits if p.endswith(".md") and uses(t, member)]
    return [
        (f"declared ({len(found)})", [f"  {p}:{n}  {t[:90]}" for *_, p, n, t in sorted(found)]),
        (
            f"referenced {len(plain)} in {len(per_file)} file(s)",
            [f"  {count:4d}  {path}" for path, count in per_file.most_common()],
        ),
        (f"tests ({len(tests)})", [f"  {path}" for path in tests]),
        (f"docs ({len(docs)})", docs),
    ], bool(found)


def render(answers: list[tuple[str, list]], refs: int | None, full: bool) -> list[str]:
    """Rows within budget: each section gets its share, the names split the twenty lines."""
    share = max(1, len(answers))
    limits = [max(1, n // share) for n in (6, refs or 6, 3, 2)]
    if refs:
        limits[1] = refs
    rows: list[str] = []
    for name, sections in answers:
        if share > 1:
            rows.append(f"== {name}")
        for limit, (title, found) in zip(limits, sections, strict=True):
            if not found and title.startswith("declared"):
                title = "declared: none found (a local, a string key, or outside the roots)"
            rows.append(title)
            rows.extend(found if full else limited(found, limit))
    return rows


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:where", __doc__)
    parser.add_argument("names", help="NAME, a comma list, or Type.Member")
    parser.add_argument("--refs", type=int, help="referencing files shown per name")
    parser.add_argument("--report", help="write every row to this file")
    args = parser.parse_args(argv)
    names = [part.strip() for part in args.names.split(",")]
    if not all(NAME.fullmatch(name) for name in names):
        raise cs.UsageError(f"not a C# name: {args.names!r}")
    root, config = cs.open_project(args)
    words = sorted({part.lstrip("@") for name in names for part in name.split(".")})
    # Documents count from anywhere in the repository; one search when it is the project root.
    top = cs.layout.repo_top(Path.cwd())
    code = cs.specs(config, "cs")
    hits = cs.grep(root, words, [*code, "*.md"] if top == root else code)
    found, sources = code_hits(root, hits)
    suite = test_files(sources, config["test_markers"])
    if top == root:
        docs = [hit for hit in hits if hit[0].endswith(".md")]
    else:
        docs = cs.grep(top, words, ["*.md"])
    answers, known = [], True
    for name in names:
        sections, is_declared = blocks(name.replace("@", ""), [*found, *docs], sources, suite)
        answers.append((name, sections))
        known = known and is_declared
    rows = render(answers, args.refs, full=False)
    if args.report:
        cs.write_report(args.report, render(answers, None, full=True))
    # An explicit --refs asks for more than the default receipt holds.
    print("\n".join(rows if args.refs else cs.bound(rows, 20, 1024)))
    return 0 if known else 1


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
