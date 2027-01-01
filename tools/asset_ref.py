"""Resolve a Unity GUID to its asset and list who references an asset, in the tree or at a git ref.

Usage: asset_ref.py guid GUID|ASSET [--project DIR] [--ref REF]
       asset_ref.py refs GUID|ASSET [--ref REF] [--kinds mat,prefab,...] [--report FILE]

``guid`` prints the asset path owning a GUID, or the GUID of an asset path. ``refs`` prints a count
line, then ``<references> <file>``, most first. With --ref both read that commit without a checkout.
Exit 0 ok, 1 nothing owns it, 2 usage.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import asset_common as ac
import asset_index as ai

# Extensions --kinds accepts even when the project has no such file yet. The search itself reads
# every text file, whatever its name.
KINDS = (
    *(e.removeprefix(".") for e in ai.SERIALIZED),
    *("meta", "asmdef", "asmref", "uxml", "uss", "tss", "shadersubgraph", "cs", "json"),
)


def resolve_ref(root: Path, ref: str) -> str:
    """The tree a ref names; ValueError for an option-like or unknown ref."""
    if ref.startswith("-"):
        raise ValueError(f"not a ref: {ref}")
    try:
        args = ("rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{tree}}")
        return ac.git(root, *args).strip()
    except RuntimeError:
        raise ValueError(f"unknown ref: {ref}") from None


def packaged_owner(root: Path, cfg: ac.Config, guid: str) -> list[str]:
    """Assets of downloaded packages (ignored by git) that declare the GUID."""
    found = ai.packaged_metas(root, cfg)
    return sorted(path.removesuffix(".meta") for path, own in found if own == guid)


def search_folders(cfg: ac.Config) -> tuple[str, ...]:
    """Where references are looked for: the project's own folders, not the package download."""
    folders = (f for f in cfg.meta_roots if not f.startswith(f"{ac.LIBRARY}/"))
    return tuple(dict.fromkeys((*folders, *cfg.roots, ac.SETTINGS)))


def pathspecs(root: Path, folders: tuple[str, ...], kinds: list[str] | None) -> list[str]:
    """Everything under the folders, or the files of these extensions; ValueError for a typo."""
    if kinds is None:
        return [f":(literal){f}" for f in folders]
    unknown = sorted(set(kinds) - set(KINDS))
    if unknown:
        there = {p.rpartition(".")[2] for p in ai.present(root, *folders)}
        unknown = [k for k in unknown if k not in there]
    if unknown or not all(k.isalnum() for k in kinds):
        raise ValueError(f"unknown kind: {', '.join(unknown or kinds)}")
    return [ac.below(f, f"*.{k}") for f in folders for k in kinds]


def reference_lines(
    root: Path, cfg: ac.Config, guid: str, kinds: list[str] | None, ref: str | None
) -> list[str]:
    """The count line, the blind spot warning, the referencing files, then the unsearched ones."""
    folders = search_folders(cfg)
    specs = pathspecs(root, folders, kinds)
    counts = ai.references(root, {guid}, specs, ref).get(guid, {})
    # The asset and its own .meta are not users of it.
    owners = ai.load_index(root, cfg, ref).assets_of(guid)
    skip = {*owners, *(f"{a}.meta" for a in owners)}
    rows = sorted(((p, n) for p, n in counts.items() if p not in skip), key=lambda r: (-r[1], r[0]))
    lines = [f"{len(rows)} files, {sum(n for _, n in rows)} references"]
    note = ai.unsearched_note(ai.submodules(root, folders, ref))
    if note:
        lines.append(f"warn: {note}")
    binary = ai.unsearched(root, folders, ref, kinds)
    if binary:
        lines.append(f"warn: {len(binary)} binary files not searched, e.g. {binary[0]}")
    lines += [f"{n} {p}" for p, n in rows]
    return lines + [f"not searched {p}" for p in binary]


def unfound(root: Path, cfg: ac.Config, ref: str | None, message: str) -> int:
    """Say what was not found, and where nobody looked; the exit code."""
    note = ai.unsearched_note(ai.submodules(root, search_folders(cfg), ref))
    print(f"{message}; {note}" if note else message, file=sys.stderr)
    return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asset:guid/refs", description="GUID lookups.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("guid", "refs"):
        one = sub.add_parser(name)
        one.add_argument("target", help="32 hex GUID or asset path")
        one.add_argument("--ref", help="read this commit instead of the working tree")
        ac.add_project(one)
    sub.choices["refs"].add_argument("--kinds", help="only files with these extensions")
    sub.choices["refs"].add_argument("--report", help="write every line to this file")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        root = ac.project_root(args.project)
        cfg = ac.load_config()
        ref = resolve_ref(root, args.ref) if args.ref else None
        guid = args.target.lower() if ai.GUID_RE.fullmatch(args.target.lower()) else None
        path = None
        if guid is None:
            path = ac.project_path(root, args.target) or ac.rel_path(args.target)
            path = path.removesuffix(".meta")
            guid = ai.load_index(root, cfg, ref).guid_of(path)
            if guid is None:
                return unfound(root, cfg, ref, f"no .meta GUID for {path}")
        if args.cmd == "refs":
            kinds = None
            if args.kinds is not None:
                kinds = [k for k in args.kinds.split(",") if k]
            ac.emit(reference_lines(root, cfg, guid, kinds, ref), args.report)
            return 0
        if path is not None:
            ac.say(guid)
            return 0
        owners = ai.load_index(root, cfg, ref).assets_of(guid)
        owners = owners or ([] if ref else packaged_owner(root, cfg, guid))
        if not owners:
            return unfound(root, cfg, ref, f"{guid} not found")
        ac.emit(owners)
        return 0
    except (ValueError, RuntimeError) as err:
        print(err, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
