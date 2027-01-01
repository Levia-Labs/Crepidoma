"""Write the scrub denylist: names of private or remote-less repos under a pillars directory.

Usage: denylist.py PILLARS [PILLARS ...] [--out .scrub-denylist] [--allow-shrink]
A repo whose visibility cannot be determined is treated as private.
Names below the hand-added marker survive regeneration; a file without the marker keeps every
name the scan did not produce.
A folder without a private repo, or a generated name that the new scan lacks, is refused
(exit 1): the scan may have missed repos. Lost names are listed by line number, never by text.
`--allow-shrink` writes it anyway.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

SHOWN = 17
HAND = "# --- added by hand: kept on regeneration ---"
SLUG = re.compile(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")
MARKERS = (
    "pyproject.toml",
    "requirements.txt",
    "package.json",
    "Taskfile.yml",
    "Cargo.toml",
    "go.mod",
)


def is_project(path: Path) -> bool:
    """A git repo, or a folder with a project manifest at its root or one level down."""
    if (path / ".git").exists():
        return True
    roots = [path, *(child for child in path.iterdir() if child.is_dir())]
    return any((root / marker).is_file() for root in roots for marker in MARKERS)


def parse_slug(url: str) -> str | None:
    match = SLUG.search(url.strip())
    return f"{match[1]}/{match[2]}" if match else None


def remote_slug(repo: Path) -> str | None:
    if not (repo / ".git").exists():
        return None
    result = subprocess.run(
        ["git", "-C", str(repo), "remote", "get-url", "origin"], capture_output=True, text=True
    )
    return parse_slug(result.stdout) if result.returncode == 0 else None


def is_private(slug: str) -> bool:
    result = subprocess.run(
        ["gh", "repo", "view", slug, "--json", "isPrivate", "-q", ".isPrivate"],
        capture_output=True,
        text=True,
    )
    return result.returncode != 0 or result.stdout.strip() == "true"


def collect(
    pillars: Path,
    remote: Callable[[Path], str | None] | None = None,
    probe: Callable[[str], bool] | None = None,
) -> list[str]:
    remote = remote or remote_slug
    probe = probe or is_private
    names: set[str] = set()
    for repo in sorted(path for path in pillars.iterdir() if path.is_dir() and is_project(path)):
        slug = remote(repo)
        if slug is None:
            names.add(repo.name)
        elif probe(slug):
            names.update({repo.name, slug.split("/")[1]})
    return sorted(names)


def hand_added(path: Path, generated: list[str]) -> list[str]:
    """Lines of an existing denylist that a new scan must not drop."""
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if HAND in lines:
        return lines[lines.index(HAND) + 1 :]
    names = (line.strip() for line in lines)
    return [n for n in names if n and not n.startswith("#") and n not in generated]


def generated(path: Path) -> dict[str, int]:
    """`{name: line}` an earlier scan wrote above the marker; none for a file without one."""
    if not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    above = lines[: lines.index(HAND)] if HAND in lines else []
    return {n.strip(): at for at, n in enumerate(above, 1) if n.strip() and not n.startswith("#")}


def refused(folders: list[Path], found: list[list[str]], lost: list[int]) -> str:
    """Why a scan looks like it missed repos; empty when it does not."""
    empty = [folder for folder, some in zip(folders, found, strict=True) if not some]
    if empty:
        return f"no private repo under {empty[0].as_posix()}"
    if not lost:
        return ""
    shown = ", ".join(f"line {at}" for at in lost[:SHOWN])
    hidden = len(lost) - SHOWN
    more = f" ({hidden} more not shown; open the file)" if hidden > 0 else ""
    return f"{len(lost)} names of the list were not found again: {shown}{more}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pillars", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, default=Path(".scrub-denylist"))
    parser.add_argument("--allow-shrink", action="store_true")
    args = parser.parse_args(argv)
    if missing := [folder for folder in args.pillars if not folder.is_dir()]:
        print(f"denylist: not a folder: {missing[0].as_posix()}", file=sys.stderr)
        return 2
    found = [collect(folder, remote=remote_slug, probe=is_private) for folder in args.pillars]
    names = sorted(set().union(*found))
    kept = {*names, *(line.strip() for line in hand_added(args.out, names))}
    lost = [at for name, at in generated(args.out).items() if name not in kept]
    why = "" if args.allow_shrink else refused(args.pillars, found, lost)
    if why:
        print(f"denylist: refused: {why}; --allow-shrink writes it anyway", file=sys.stderr)
        return 1
    header = "# generated by tools/denylist.py; gitignored, never commit"
    lines = [header, *names, HAND, *hand_added(args.out, names)]
    args.out.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8", newline="\n")
    print(f"{len(names)} names written to {args.out.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
