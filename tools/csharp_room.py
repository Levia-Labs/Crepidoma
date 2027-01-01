"""Lines left under the file cap, and the partial file to split next.

Usage: csharp_room.py [FILE...] [--project DIR] [--root DIR]... [--cap N] [--warn N] [--report FILE]
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import csharp_source as cs
from csharp_show import locate

MEMBER = re.compile(r"(?<!\w)(\w+)(?:<[^()]*>)?\s*\(")
REGION = re.compile(r"^\s*#region\s+(\w+)")
WORD = re.compile(r"[A-Z][a-z0-9]+")
TOO_COMMON = {
    "Get",
    "Set",
    "Is",
    "Has",
    "Try",
    "On",
    "Can",
    "Should",
    "To",
    "Create",
    "Test",
    "A",
    "The",
}


def aspect_of(lines: list[str]) -> str:
    """The first word most member names share, else the largest #region, else Part."""
    words: Counter = Counter()
    for line in cs.mask("\n".join(lines)).splitlines():
        for name in MEMBER.findall(line):
            found = WORD.match(name)
            if (
                found
                and found.group(0) not in TOO_COMMON
                and cs.declaration(line, name) == "member"
            ):
                words[found.group(0)] += 1
    common = [word for word, count in words.most_common() if count >= 2]
    if common:
        return common[0]
    regions: Counter = Counter()
    current = None
    for line in lines:
        opened = REGION.match(line)
        if opened:
            current = opened.group(1)
        elif current:
            regions[current] += 1
    return regions.most_common(1)[0][0] if regions else "Part"


def row(root: Path, path: str, size: int, cap: int, warn: int) -> str:
    left = cap - size
    text = f"{path}: {size} lines, " + (
        f"{left} left of {cap}" if left >= 0 else f"{-left} over {cap}"
    )
    if left <= warn:
        stem = Path(path).stem.split(".")[0]  # an aspect file splits further beside its base
        text += f"; split next, e.g. {stem}.{aspect_of(cs.read(root / path).splitlines())}.cs"
    return text


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:room", __doc__)
    parser.add_argument("files", nargs="*", help="files to measure; none lists those near the cap")
    parser.add_argument("--cap", type=int, help="line cap; [csharp] max_lines")
    parser.add_argument(
        "--warn", type=int, help="also list files this close to it; [csharp] room_warn"
    )
    parser.add_argument("--report", help="write every row to this file")
    args = parser.parse_args(argv)
    root, config = cs.open_project(args, cs.beside(args.files[0] if args.files else None))
    cap = config["max_lines"] if args.cap is None else args.cap
    warn = config["room_warn"] if args.warn is None else args.warn
    if args.files:
        paths = [locate(root, config, name) for name in args.files]
        sizes = [(shown, len(cs.read(path).splitlines())) for path, shown in paths]
    else:
        counts = cs.line_counts(root, cs.specs(config, "cs"))
        if not counts:
            where = ", ".join(config["roots"])
            raise cs.UsageError(f"no C# file under {where}; check --root and [csharp] roots")
        near = [(path, size) for path, size in counts.items() if size >= cap - warn]
        sizes = sorted(near, key=lambda item: (-item[1], item[0]))
    keep = len(sizes) if args.report else 19
    rows = [row(root, path, size, cap, warn) for path, size in sizes[:keep]]
    if args.report:
        cs.write_report(args.report, rows)
    summary = [] if args.files else [f"{len(sizes)} file(s) within {warn} of the {cap}-line cap"]
    rows = cs.bound(rows, 19, 960) if rows else []
    print("\n".join([*rows, *summary]))
    return 1 if any(size > cap for _, size in sizes) else 0


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
