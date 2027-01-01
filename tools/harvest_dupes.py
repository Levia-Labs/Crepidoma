"""Script files that are identical or near-identical across projects.

Usage: harvest_dupes.py PROJECT PROJECT... [--min 0.8] [--min-lines 5] [--report FILE]

Compares tracked py, sh, ts, js, mjs, editor C# and Taskfiles (the last two in any folder) by
their normalised lines, blank and comment-only lines dropped. Score: 2 * shared / (A + B) lines.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import harvest_common as common

CODE = {".py", ".sh", ".ts", ".js", ".mjs"}
YAML = {".yml", ".yaml"}
HASH_COMMENT = {".py", ".sh", *YAML}
MAX_SIZE = 512 * 1024
# A line in more files than this ("{", "import os") does not nominate a candidate pair.
COMMON_LINE = 50


@dataclass(eq=False)
class Script:
    repo: str
    path: str
    lines: Counter

    def __post_init__(self) -> None:
        self.size = self.lines.total()


def editor_assemblies(root: Path, paths: list[str]) -> set[PurePosixPath]:
    """Folders whose assembly definition builds for the editor only, whatever they are called."""
    folders = set()
    for path in paths:
        if path.endswith(".asmdef"):
            try:
                text = (root / path).read_text(encoding="utf-8-sig")
                if json.loads(text).get("includePlatforms") == [common.UNITY_EDITOR]:
                    folders.add(PurePosixPath(path).parent)
            except (OSError, ValueError, AttributeError):
                continue
    return folders


def is_candidate(path: str, editor: set[PurePosixPath]) -> bool:
    file = PurePosixPath(path)
    suffix = file.suffix.lower()
    if suffix == ".cs":
        return common.UNITY_EDITOR in file.parts or not editor.isdisjoint(file.parents)
    return suffix in YAML or (suffix in CODE and not file.name.endswith(".min.js"))


def normalise(text: str, suffix: str) -> Counter:
    mark = "#" if suffix in HASH_COMMENT else "//"
    lines = (" ".join(line.split()) for line in text.splitlines())
    return Counter(line for line in lines if line and not line.startswith(mark))


def load(label: str, root: Path, paths: list[str], min_lines: int) -> list[Script]:
    scripts = []
    editor = editor_assemblies(root, paths)
    for path in (p for p in paths if is_candidate(p, editor)):
        file = root / path
        if not file.is_file() or file.stat().st_size > MAX_SIZE:
            continue
        text = file.read_text(encoding="utf-8-sig", errors="replace")
        suffix = file.suffix.lower()
        if suffix in YAML and not common.is_taskfile(text):
            continue
        script = Script(label, path, normalise(text, suffix))
        if script.size >= min_lines:
            scripts.append(script)
    return scripts


def similarity(a: Script, b: Script) -> float:
    return 2 * (a.lines & b.lines).total() / (a.size + b.size)


def pairs(files: list[Script], threshold: float) -> list[tuple[float, Script, Script]]:
    """Cross-repo pairs scoring at least threshold, best first.

    Only files sharing a rare line (or the whole content) are compared, and only when their
    sizes allow the score, so thousands of files stay fast.
    """
    index: dict[str, list[int]] = {}
    whole: dict[frozenset, list[int]] = {}
    for number, file in enumerate(files):
        for line in file.lines:
            index.setdefault(line, []).append(number)
        whole.setdefault(frozenset(file.lines.items()), []).append(number)
    found = []
    for number, file in enumerate(files):
        candidates = set(whole[frozenset(file.lines.items())])
        for line in file.lines:
            if len(index[line]) <= COMMON_LINE:
                candidates.update(index[line])
        for other_number in candidates:
            other = files[other_number]
            if other_number <= number or other.repo == file.repo:
                continue
            if 2 * min(file.size, other.size) < threshold * (file.size + other.size):
                continue
            score = similarity(file, other)
            if score >= threshold:
                found.append((score, file, other))
    return sorted(found, key=lambda p: (-p[0], -p[1].size, p[1].path, p[2].path))


def row(score: float, a: Script, b: Script) -> str:
    # floored, so only identical content reads 1.00
    return f"{int(score * 100) / 100:.2f} {a.size}/{b.size} {a.repo}:{a.path} {b.repo}:{b.path}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harvest_dupes")
    parser.add_argument("project", nargs="*", help="two or more git repos")
    parser.add_argument("--min", type=float, default=0.8, help="lowest score to report")
    parser.add_argument("--min-lines", type=int, default=5, help="ignore smaller files")
    parser.add_argument("--report", help="write every pair here")
    args = parser.parse_args(argv)
    common.utf8_output()
    roots = list(dict.fromkeys(Path(p).resolve() for p in args.project))
    try:
        if len(roots) < 2:
            raise ValueError("give two or more projects")
        report = common.guard(Path(args.report)) if args.report else None
        files: list[Script] = []
        labels = common.unique([root.name for root in roots])
        for label, root in zip(labels, roots, strict=True):
            paths = common.tracked(root) if root.is_dir() else None
            if paths is None:
                raise ValueError(f"{root} is not a git repo")
            files += load(label, root, paths, args.min_lines)
        rows = [row(*pair) for pair in pairs(files, args.min)]
        if report:
            common.write(report, rows)
    except (ValueError, OSError) as error:
        print(f"harvest_dupes: {error}", file=sys.stderr)
        return 2
    head = f"{len(rows)} similar pairs in {len(files)} script files"
    print("\n".join([head, *common.capped(rows, where="--report FILE")]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
