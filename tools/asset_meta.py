"""Gate Unity .meta hygiene: missing, orphan, duplicate-GUID and GUID-less metadata.

Usage: asset_meta.py [--project DIR] [--staged] [--dangling] [--report FILE] [PATH ...]

A lost .meta makes Unity mint a new GUID and empty every reference to the asset; a copied one leaves
two assets claiming one identity. Neither is a compile error. Without arguments the whole project is
judged. PATHs (a pre-commit file list) judge only those, and --staged judges the commit: there a
.meta counts only when it is in the git index (in a hook, the one being
committed). --dangling also reports references to GUIDs that no
.meta declares. A PATH or configured root that is not there, or a PATH outside the roots, is a
usage error. Submodules are not looked into: they are named, and then nothing is called clean.
Exit 0 clean, 1 findings, 2 usage.
"""

from __future__ import annotations

import argparse
import re
import sys
from contextlib import nullcontext
from pathlib import Path

import asset_common as ac
import asset_index as ai

KINDS = ("missing", "orphan", "duplicate", "guidless", "dangling")
# Unity's text formats that hold GUIDs without a YAML header.
REFERENCE_FILES = (".asmdef", ".asmref", ".uxml", ".uss", ".tss")
# Vendor constants: Unity's built-in resource GUIDs (0000000000000000d/e/f...), which have no .meta.
BUILT_IN = re.compile(r"^0{16}[def]0{15}$")
# URP writes these obsolete renderer fields itself on import, with GUIDs no package declares.
URP_MANAGED = re.compile(
    r"^\s+(probeVolume(DebugShader|FragmentationDebugShader|OffsetDebugShader|SamplingDebugShader"
    r"|BlendStatesCS)|probeSamplingDebug(Mesh|Texture)):"
)


def staged_paths(root: Path) -> list[str]:
    """Added, changed and deleted paths of the index; a rename counts as both."""
    args = ("diff", "--cached", "--name-only", "-z", "--no-renames", "--relative")
    return [p for p in ac.git(root, *args).split("\0") if p]


class Project:
    """The assets as the gate sees them: the working tree, or the index for a commit."""

    def __init__(self, root: Path, cfg: ac.Config, staged: bool):
        self.root, self.cfg, self.staged = root, cfg, staged
        specs = [f":(literal){r}" for r in cfg.roots]
        specs += [f":(literal){r}.meta" for r in cfg.roots]
        self.new: set[str] | None = None
        self.unstaged: set[str] = set()
        if staged:
            self.files = ai.cached(root, *specs)
            loose = ai.untracked(root, *specs)
            self.unstaged = loose | {d for f in loose for d in ai.parents(f)}
        else:
            # One walk of the working tree serves the assets and the GUID index.
            self.new = ai.untracked(root, *specs, *ai.meta_specs(cfg.meta_roots))
            own = {p for p in self.new if self.inside(p)}
            self.files = ai.present(root, *specs, new=own)
        self.folders = {d for f in self.files for d in ai.parents(f)}

    def inside(self, path: str) -> bool:
        return any(ac.under(path.removesuffix(".meta"), r) for r in self.cfg.roots)

    def has_meta(self, meta: str) -> bool:
        return meta in self.files or (not self.staged and (self.root / meta).exists())

    def has_asset(self, path: str) -> bool:
        if path in self.files or path in self.folders:
            return True
        # Disk too: an empty folder or an ignored, generated tree is still an asset. For a commit,
        # one git could have staged is not.
        return path not in self.unstaged and (self.root / path).exists()

    def gated(self, path: str) -> bool:
        return self.inside(path) and not ac.excluded(path.removesuffix(".meta"), self.cfg.exclude)


def check_roots(project: Project) -> None:
    """ValueError for a root that is not there: a typo must not read as a clean project."""
    cfg = project.cfg
    defaults = ac.Config().meta_roots
    # Library is downloaded and may be absent, and a default meta root need not exist.
    extra = [r for r in cfg.meta_roots if r not in defaults and not r.startswith(f"{ac.LIBRARY}/")]
    gone = staged_paths(project.root) if project.staged else []
    for folder in (*cfg.roots, *extra):
        known = (project.root / folder).is_dir()
        if not known and not any(ac.under(p, folder) for p in [*project.files, *gone]):
            raise ValueError(f"no such folder: {folder} (check [asset] roots and meta_roots)")


def expand(project: Project, paths: list[str]) -> list[str]:
    """Given paths, folders with their files; ValueError for one mistyped or outside the roots."""
    root = project.root
    found: set[str] = set()
    deleted: set[str] | None = None
    for text in paths:
        inside = ac.project_path(root, text)
        if inside == ".":
            found.update(project.files)
            continue
        outside = f"outside the checked roots: {text}"
        if inside is None and (Path(text).exists() or (root / text).exists()):
            raise ValueError(outside)
        path = inside or ac.rel_path(text)
        if path in project.folders:
            found.update(f for f in project.files if ac.under(f, path))
        else:
            if path not in project.files and not ac.exact_case(root, path):
                if deleted is None:
                    gone = set(staged_paths(root)) | ai.changed(root, only="D")
                    deleted = gone | {d for f in gone for d in ai.parents(f)}
                if path not in deleted:
                    raise ValueError(f"no such path: {text}")
            if not project.inside(path):
                raise ValueError(outside)
        found.add(path)
    return sorted(found)


def findings(project: Project, scope: list[str] | None) -> dict[str, list[str]]:
    """Every finding over ``scope``, or over the whole project when it is None."""
    changed = sorted(project.files) if scope is None else scope
    changed = [p for p in changed if project.gated(p)]
    files = {p for p in changed if not p.endswith(".meta") and project.has_asset(p)}
    metas = {p for p in changed if p.endswith(".meta") and project.has_meta(p)}
    folders = {d for p in changed for d in ai.parents(p) if project.gated(d)}
    folders = {d for d in folders if ai.folder_needs_meta(d)}

    missing = [
        p
        for p in files | folders
        if ai.needs_meta(p) and project.has_asset(p) and not project.has_meta(f"{p}.meta")
    ]
    # A deleted asset, or a folder emptied by the change, whose .meta stayed behind.
    gone = {p for p in changed if not p.endswith(".meta")} | folders
    stale = {f"{p}.meta" for p in gone if project.has_meta(f"{p}.meta")}
    orphan = [
        m
        for m in metas | stale
        if ai.needs_meta(m.removesuffix(".meta")) and not project.has_asset(m.removesuffix(".meta"))
    ]
    present = metas | {f"{p}.meta" for p in files | folders}
    present = {m for m in present if project.has_meta(m) and ai.needs_meta(m.removesuffix(".meta"))}

    wide = ac.Config(meta_roots=tuple(dict.fromkeys(project.cfg.meta_roots + project.cfg.roots)))
    index = ai.load_index(project.root, wide, index=project.staged, new=project.new)
    duplicate = [
        f"{guid} {', '.join(owners)}"
        for guid, owners in index.duplicates().items()
        if present.intersection(owners)
    ]
    return {
        "missing": sorted(missing),
        "orphan": sorted(orphan),
        "duplicate": duplicate,
        "guidless": sorted(m for m in present if m not in index.metas),
        "dangling": [],
    }


def dangling(project: Project, scope: list[str] | None) -> list[str]:
    """``file guid xN`` for every reference to a GUID nothing declares."""
    root, cfg = project.root, project.cfg
    specs = [f":(literal){r}" for r in cfg.roots]
    used = ai.references(root, None, specs, index=project.staged)
    # Text assets are recognised by content; Unity's JSON and UI formats carry no header.
    yaml = {r[0] for r in ai.grep(root, ["-l", "-e", "^%YAML"], specs, index=project.staged)}
    index = ai.load_index(root, cfg, index=project.staged, new=project.new)
    known = set(index.owners) | ai.packaged_guids(root, cfg)
    wanted = None if scope is None else set(scope)
    found: list[tuple[str, str, int]] = []
    for guid, counts in used.items():
        if guid in known or BUILT_IN.match(guid):
            continue
        for path, count in counts.items():
            text = path in yaml or path.endswith(REFERENCE_FILES)
            if text and project.gated(path) and (wanted is None or path in wanted):
                found.append((path, guid, count))
    managed = managed_guids(root, {path for path, _, _ in found})
    return [f"{p} {g} x{n}" for p, g, n in sorted(found) if (p, g) not in managed]


def managed_guids(root: Path, paths: set[str]) -> set[tuple[str, str]]:
    """(file, guid) pairs held only by fields the render pipeline rewrites on its own."""
    found = set()
    for path in paths:
        text = ac.read_file(root / path)
        if "probeVolumeResources:" not in text:
            continue
        lines = text.splitlines()
        own = {g for x in lines if not URP_MANAGED.match(x) for g in ai.GUID_RE.findall(x)}
        found.update((path, g) for g in set(ai.GUID_RE.findall(text)) - own)
    return found


def report_lines(found: dict[str, list[str]], where: str, note: str = "") -> list[str]:
    """``note`` names what was left out, and then nothing is called clean."""
    total = sum(len(v) for v in found.values())
    if not total:
        return [f"no finding in {where}, but {note}" if note else f"meta clean: {where}"]
    counts = ", ".join(f"{k} {len(found[k])}" for k in KINDS if found[k])
    head = f"{total} metadata finding(s) in {where}: {counts}"
    body = [f"{k} {entry}" for k in KINDS for entry in found[k]]
    return [head, *([note] if note else []), *body]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="asset:meta", description="Gate Unity .meta files.")
    parser.add_argument("paths", nargs="*", help="judge only these (default: every asset)")
    parser.add_argument("--staged", action="store_true", help="judge what is staged for commit")
    parser.add_argument("--dangling", action="store_true", help="also report dead references")
    parser.add_argument("--report", help="write every line to this file")
    ac.add_project(parser)
    args = parser.parse_args(argv)
    try:
        root = ac.project_root(args.project)
        with ac.commit_index(root) if args.staged else nullcontext():
            cfg = ac.load_config()
            project = Project(root, cfg, args.staged)
            check_roots(project)
            scope = None
            if args.staged:
                scope = staged_paths(root)
            elif args.paths:
                scope = expand(project, args.paths)
            found = findings(project, scope)
            if args.dangling:
                found["dangling"] = dangling(project, scope)
            where = "every asset" if scope is None else f"{len(scope)} path(s)"
            note = ai.unsearched_note(ai.submodules(root, cfg.roots + cfg.meta_roots))
            ac.emit(report_lines(found, where, note), args.report)
    except (ValueError, RuntimeError) as err:
        print(err, file=sys.stderr)
        return 2
    return 1 if any(found.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
