"""Materials that are the same material: .mat files identical but for their name.

Usage: asset_shader_dups.py [--project DIR] [--folder FOLDER] [--report FILE]

Each file is normalised (``m_Name`` dropped, anchors and local ``{fileID: n}`` blanked, line ends
stripped) and hashed. A reference carrying a GUID keeps its fileID, which names the sub-asset.
Groups print largest first. Exit 0 no duplicate, 1 duplicates, 2 usage.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections import defaultdict

import asset_common as ac
import asset_index as ai
import asset_shader_scan as scan

NAME_RE = re.compile(r"^[ \t]*m_Name:.*\n?", re.MULTILINE)
ANCHOR_RE = re.compile(r"^(--- !u!\d+) &\d+", re.MULTILINE)
LOCAL_REF_RE = re.compile(r"\{fileID: -?\d+\}")


def fingerprint(text: str) -> str:
    """A stable hash of the material without what differs between copies."""
    text = NAME_RE.sub("", text.replace("\r\n", "\n"))
    text = LOCAL_REF_RE.sub("{fileID: _}", ANCHOR_RE.sub(r"\1 &_", text))
    body = "\n".join(line.rstrip() for line in text.split("\n")).strip()
    return hashlib.blake2b(body.encode("utf-8"), digest_size=16).hexdigest()


def group_duplicates(bodies: dict[str, str]) -> list[list[str]]:
    """Groups of two or more paths with one fingerprint, largest first."""
    groups: dict[str, list[str]] = defaultdict(list)
    for path, text in bodies.items():
        groups[fingerprint(text)].append(path)
    found = [sorted(paths) for paths in groups.values() if len(paths) > 1]
    return sorted(found, key=lambda g: (-len(g), g[0]))


def render(groups: list[list[str]], total: int, folder: str) -> list[str]:
    extra = sum(len(g) - 1 for g in groups)
    head = f"materials={total} dup-groups={len(groups)} removable={extra} scope={folder or '.'}"
    return [head] + [
        line for g in groups for line in [f"group size={len(g)}", *(f"  {p}" for p in g)]
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="asset:shaders:dups", description="Duplicate materials.")
    parser.add_argument("--folder", default="", help="only materials under this folder")
    parser.add_argument("--report", help="write every line to this file")
    ac.add_project(parser)
    args = parser.parse_args(argv)
    try:
        root = ac.project_root(args.project)
        folder = ac.folder_arg(root, args.folder, "--folder") if args.folder else ""
        bodies = {
            p: ac.read_file(root / p)
            for p in scan.listing(root)
            if p.endswith(".mat") and ac.under(p, folder)
        }
        groups = group_duplicates(bodies)
        lines = render(groups, len(bodies), folder)
        note = ai.unsearched_note(ai.submodules(root, scan.FOLDERS))
        if note:
            lines.insert(1, f"warn: {note}")
        ac.emit(lines, args.report)
    except (ValueError, RuntimeError) as err:
        print(err, file=sys.stderr)
        return 2
    return 1 if groups else 0


if __name__ == "__main__":
    sys.exit(main())
