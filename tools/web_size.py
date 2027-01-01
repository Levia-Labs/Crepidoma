"""Size gate for a build folder: total file bytes against a megabyte ceiling.

Usage: web_size.py [--build-dir DIR] [--max-mb N] [--top 8] [--json] [--report FILE]
DIR and the ceiling may be `build_dir` and `max_mb` of `[web]` in crepidoma.toml.
Units are decimal (1 MB = 1,000,000 bytes); symlinks count as links and are never followed.
Exit codes: 0 within the ceiling, 1 over it, 2 usage or nothing to measure.
"""

import argparse
import json
import math
import os
import sys
from pathlib import Path

from web_common import emit, path_setting, setting

MB = 1_000_000
KB = 1_000


def file_sizes(root: Path) -> dict[str, int]:
    """Bytes of every file and symlink below root, by relative path."""
    sizes: dict[str, int] = {}
    for current, folders, files in os.walk(root):
        links = [name for name in folders if (Path(current) / name).is_symlink()]
        for name in [*files, *links]:
            path = Path(current) / name
            sizes[path.relative_to(root).as_posix()] = path.lstat().st_size
    return sizes


def entry_sizes(files: dict[str, int]) -> dict[str, int]:
    """Bytes per top-level entry; folders are summed and named with a trailing `/`."""
    sizes: dict[str, int] = {}
    for name, size in files.items():
        head, slash, _ = name.partition("/")
        sizes[head + slash] = sizes.get(head + slash, 0) + size
    return sizes


def rank(sizes: dict[str, int], top: int) -> list[tuple[str, int]]:
    """The `top` largest entries, biggest first, ties broken by name."""
    return sorted(sizes.items(), key=lambda item: (-item[1], item[0]))[:top]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="web_size", description=__doc__.splitlines()[0])
    parser.add_argument("--build-dir")
    parser.add_argument("--max-mb", type=float)
    parser.add_argument("--top", type=int, default=8)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--report")
    args = parser.parse_args(argv)
    try:
        root = path_setting(args.build_dir, "web", "build_dir")
        limit = setting(args.max_mb, "web", "max_mb")
        if root is None:
            raise ValueError("no folder: pass --build-dir DIR or set build_dir under [web]")
        if limit is None:
            raise ValueError("no ceiling: pass --max-mb N or set max_mb under [web]")
        limit = float(limit)
        if not (math.isfinite(limit) and limit > 0) or args.top < 0:
            raise ValueError("--max-mb is a positive number and --top is not negative")
        if not root.is_dir():
            raise ValueError(f"not a folder: {root}")
        files = file_sizes(root)
        if not files:
            raise ValueError(f"no files in {root}: nothing was measured")
    except ValueError as error:
        print(f"size: {error}", file=sys.stderr)
        return 2
    total = sum(files.values())
    ranked = rank(entry_sizes(files), args.top)
    over = total > limit * MB
    if args.json:
        payload = {"total": total, "max": int(limit * MB), "files": len(files), "over": over}
        print(json.dumps(payload | {"top": dict(ranked)}))
    else:
        head = f"{'over' if over else 'ok'} {total / MB:.2f} / {limit:g} MB, {len(files)} files"
        emit([head, *(f"{name} {round(size / KB)} KB" for name, size in ranked)], args.report)
    return 1 if over else 0


if __name__ == "__main__":
    raise SystemExit(main())
