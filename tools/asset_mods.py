"""Compare and sync an installed folder with a source folder, such as a mod tree and its install.

Usage: asset_mods.py diff [--project DIR] [--source DIR] [--install DIR] [--sub PATH] [...]
       asset_mods.py sync (--all | --files REL [REL ...]) [--delete] [--apply --backups DIR]

``sync`` is a dry run without --apply. Every overwritten or deleted file is first copied to the
backup folder (--backups or ``mods_backups``, inside the repository and outside source and
install). --delete removes install files the source lacks, only below top folders the source also
has, and only with CONFIRM=yes in the environment. Kept names and paths (``mods_keep``) and
excluded files (``*.meta``) are never read or written. An entry matching nothing is warned about
and stops --delete --apply before any write, unless --keep-missing-ok names it. A link or junction
in the install folder is never written or deleted through, and what a kept folder points to stays
kept. A file where the other side has a folder is a conflict: nothing is changed. A file that
fails is named and the rest still run. A backup folder is never reused. Neither folder has a
default: pass --source and --install or set ``mods_source`` and ``mods_install`` under ``[asset]``
in crepidoma.toml (``~`` and variables expand in the install folder).
Exit 0 ok, 1 differences, conflicts or refused, 2 usage, 3 delete not confirmed.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import asset_common as ac
import path_guard
from asset_mods_sync import Sync, linked, safe_relative, unmatched


def folders(root: Path, cfg: ac.Config, args: argparse.Namespace) -> tuple[Path, Path, Path, Path]:
    """Source, install, and both unnarrowed by --sub; ValueError when unusable."""
    for entry in cfg.mods_keep:
        if safe_relative(entry, (), ()) is None:
            raise ValueError(f"[asset] mods_keep takes names or relative paths: {entry}")
    source_text = cfg.mods_source if args.source is None else args.source
    if not source_text:
        raise ValueError("no source folder: pass --source or set [asset] mods_source")
    text = cfg.mods_install if args.install is None else args.install
    if not text:
        raise ValueError("no install folder: pass --install or set [asset] mods_install")
    expanded = str(Path(os.path.expandvars(text)).expanduser())
    if "$" in expanded or "%" in expanded:
        raise ValueError(f"unset variable in install folder: {text}")
    source, base = root / source_text, (root / expanded).resolve()
    install, source_base = base, source.resolve()
    if args.sub:
        sub = safe_relative(args.sub, cfg.mods_keep, ())
        if sub is None:
            raise ValueError(f"--sub must be a plain relative folder: {args.sub}")
        if linked(base, sub):
            raise ValueError(f"--sub goes through a link in the install folder: {args.sub}")
        source, install = source / sub, base / sub
    source, install = source.resolve(), install.resolve()
    if not source.is_dir():
        raise ValueError(f"source folder not found: {source}")
    if {p.casefold() for p in install.parts} & {k.casefold() for k in cfg.mods_keep}:
        raise ValueError(f"install folder is inside a kept folder: {install}")
    if install.parent == install or install == Path.home().resolve():
        raise ValueError(f"refusing a drive or home folder as install folder: {install}")
    if install.is_relative_to(source) or source.is_relative_to(install):
        raise ValueError("source and install folders must not contain each other")
    return source, install, base, source_base


def backup_folder(
    root: Path, cfg: ac.Config, args: argparse.Namespace, sides: dict[str, Path]
) -> Path:
    """A backup folder outside both sides that no earlier run has written to."""
    folder = args.backups or cfg.mods_backups
    if args.apply and not folder:
        raise ValueError("no backup folder: pass --backups or set [asset] mods_backups")
    if args.stamp and (safe_relative(args.stamp, (), ()) != args.stamp or "/" in args.stamp):
        raise ValueError(f"--stamp must be a plain folder name: {args.stamp}")
    name = args.stamp or time.strftime("%Y%m%d-%H%M%S")
    backup = path_guard.checked(root / folder / name)
    for side, top in sides.items():
        if folder and backup.resolve().is_relative_to(top):
            raise ValueError(f"the backup folder is inside the {side} folder: {backup}")
    if not args.apply:
        return backup
    count = 1
    while backup.exists():
        if args.stamp:
            raise ValueError(f"backup folder exists, choose another --stamp: {backup}")
        count += 1
        backup = backup.with_name(f"{name}-{count}")
    return backup


def run_sync(sync: Sync, backup: Path, args: argparse.Namespace) -> int:
    state = sync.classify()
    every = state.missing + state.differs + state.conflicts + state.linked
    copies, refused, clashes = [], [], []
    for raw in every if args.all else args.files:
        rel = sync.safe(raw)
        if rel is None or not (sync.source / rel).is_file():
            refused.append(raw)
        elif sync.conflict(rel):
            clashes.append(rel)
        else:
            copies.append(rel)
    if args.delete:
        # Removing one side of a conflict as an extra would be a write too.
        clashes += [r for r in state.conflicts if r not in clashes]
    if clashes:
        head = f"nothing changed: {len(clashes)} file/folder conflict(s) to resolve by hand"
        ac.emit([head, *(f"conflict {r}" for r in clashes)])
        return 1
    deletes = state.extra if args.delete else []
    if args.apply and deletes and os.environ.get("CONFIRM") != "yes":
        print(f"{len(deletes)} file(s) would be deleted: rerun with CONFIRM=yes", file=sys.stderr)
        return 3
    copied, deleted, failed = [], [], []
    for rel in copies:
        try:
            if sync.copy(rel, backup, args.apply):
                copied.append(rel)
        except OSError as err:
            failed.append(f"{rel}: {err}")
    for rel in deletes:
        try:
            if args.apply:
                sync.delete(rel, backup)
            deleted.append(rel)
        except OSError as err:
            failed.append(f"{rel}: {err}")
    mode = "" if args.apply else "dry run, nothing changed (--apply): "
    counts = f"copied {len(copied)}, deleted {len(deleted)}, refused {len(refused)}"
    lines = [f"{mode}{counts}" + (f", failed {len(failed)}" if failed else "")]
    lines += [f"failed {f}" for f in failed]
    if args.apply and backup.is_dir():
        lines.append(f"backups: {backup}")
    lines += [f"refused {r}" for r in refused]
    lines += [f"copy {r}" for r in copied] + [f"delete {r}" for r in deleted]
    try:
        ac.emit(lines, args.report)
    except OSError as err:
        if not args.apply:
            raise
        # The files are already changed: a missing report is no failed sync.
        ac.say(f"report not written: {err}", sys.stderr)
        ac.emit(lines)
    return 1 if refused or failed else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asset:mods", description="Sync an install folder.")
    parser.add_argument("command", choices=("diff", "sync"))
    parser.add_argument("--source", help="folder to copy from")
    parser.add_argument("--install", help="folder to compare and update")
    parser.add_argument("--sub", help="sub folder of both, such as one mod")
    parser.add_argument("--backups", help="where replaced files go (for --apply)")
    ac.add_project(parser)
    parser.add_argument("--report", help="write every line to this file")
    parser.add_argument("--all", action="store_true", help="sync every missing or differing file")
    parser.add_argument("--files", nargs="+", default=[], help="sync only these")
    parser.add_argument("--delete", action="store_true", help="also remove extra install files")
    parser.add_argument("--apply", action="store_true", help="change files; default is a dry run")
    parser.add_argument(
        "--keep-missing-ok",
        nargs="+",
        default=[],
        metavar="ENTRY",
        help="mods_keep entries that may match nothing",
    )
    parser.add_argument("--stamp", default="", help="backup folder name (default: timestamp)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "sync" and not (args.all or args.files or args.delete):
        print("sync needs --all, --files REL or --delete", file=sys.stderr)
        return 2
    try:
        root = ac.project_root(args.project)
        cfg = ac.load_config()
        source, install, base, source_base = folders(root, cfg, args)
        # Checked before anything changes, so that it cannot fail the run afterwards.
        if args.report and path_guard.checked(Path(args.report)).is_relative_to(install):
            raise ValueError(f"--report is inside the install folder: {args.report}")
        sync = Sync(source, install, cfg, base, safe_relative(args.sub, (), ()) if args.sub else "")
        # Said before anything is deleted: a mistyped entry protects nothing.
        expected = {ac.rel_path(e).casefold() for e in args.keep_missing_ok}
        missing = unmatched(cfg.mods_keep, (base, source_base))
        missing = [e for e in missing if e.casefold() not in expected]
        for entry in missing:
            ac.say(f"warn: mods_keep matches nothing: {entry}", sys.stderr)
        if args.command == "sync":
            if missing and args.delete and args.apply:
                hint = "correct the entry, or pass --keep-missing-ok ENTRY if it may be absent"
                raise ValueError(f"nothing changed: {hint}")
            sides = {"source": source_base, "install": base}
            return run_sync(sync, backup_folder(root, cfg, args, sides), args)
        state = sync.classify()
        named = ("missing", "differs", "extra", "conflict", "linked")
        found = dict(zip(named, state[:5], strict=True))
        counts = (
            f"{len(state.missing)} missing, {len(state.differs)} differ, "
            f"{len(state.extra)} extra, {state.same} same"
        )
        if state.conflicts or state.linked:
            counts += f", {len(state.conflicts)} conflict, {len(state.linked)} linked"
        ac.emit([counts, *(f"{k} {r}" for k, v in found.items() for r in v)], args.report)
        return 1 if any(found.values()) else 0
    except (ValueError, RuntimeError, OSError) as err:
        print(err, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
