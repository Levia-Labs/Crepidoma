"""List the assets nothing is seen to reach, as candidates for deletion; nothing is deleted.

Usage: asset_unused.py [--project DIR] [--under FOLDER] [--no-references ENDING|GLOB ...]
       [--report FILE]

Every asset below the ``[asset] roots`` is ``used`` (another file holds its GUID, or a ``.cs``
literal or ``#include`` names it), ``unproven why=X`` (something the reference index cannot see
may reach it) or ``unused``. Files git ignores are searched too. Only direct references count:
after deleting, run again for what those files alone held.
Exit 0 listed, 1 there was no asset to check, 2 usage.
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

import asset_common as ac
import asset_index as ai
import asset_ref as ar
import asset_shader_reach as reach
import asset_shader_scan as scan
import asset_unsearched as unsearched
import asset_unused_blind as blind
import asset_unused_models as models
import asset_unused_why as uw

FOLDERS_SHOWN = 5
FILES_SHOWN = 5
NAMED = 3  # unsearched files named on screen; the report names all


def candidates(root: Path, cfg: ac.Config, under: str) -> list[str]:
    folders = (under,) if under else cfg.roots
    found = ai.present(root, *(f":(literal){f}" for f in folders))
    return sorted(
        p
        for p in found
        if not p.endswith(".meta")
        and any(ac.under(p, r) for r in cfg.roots)
        and not ac.excluded(p, cfg.exclude)
        and (root / p).is_file()
    )


def repositories(root: Path, cfg: ac.Config) -> list[str]:
    """Repositories inside the project, which no search reads."""
    specs = [f":(literal){f}" for f in ar.search_folders(cfg)]
    found = ai.untracked(root, *specs) | ai.ignored_files(root, *specs)
    return sorted(p.rstrip("/") for p in found if p.endswith("/"))


def classify(root: Path, cfg: ac.Config, paths: list[str]) -> tuple[dict, reach.Survey, list[str]]:
    """path -> (state, why), the searches behind it and the repositories none of them read."""
    files = scan.listing(root)
    with unsearched.decoded(root, files) as unread:
        return _classify(root, cfg, paths, files, unread)


def _classify(
    root: Path, cfg: ac.Config, paths: list[str], files: list[str], unread: list[str]
) -> tuple[dict, reach.Survey, list[str]]:
    nested = repositories(root, cfg)
    index = ai.load_index(root, cfg)
    guids = {p: index.guid_of(p) for p in paths}
    shaders = scan.list_shaders(root, files, index)
    folders = {index.guid_of(d) for p in paths for d in ai.parents(p)}
    more = {g for g in (*guids.values(), *folders) if g}
    free = blind.declared(cfg.no_references)
    materials = scan.material_shaders(root)
    survey = reach.survey(root, shaders, materials, more, paths, free)
    unread = sorted({*ai.unsearched(root, scan.FOLDERS), *unread})
    survey = survey._replace(binary=[p for p in unread if not free(p)])
    facts = uw.facts(root, cfg, survey, nested)
    found = {}
    for path in paths:
        state = uw.state(root, path, guids[path], facts)
        # The shader tools also follow names: Shader.Find, UsePass, Fallback.
        if state[0] != "used" and path in survey.states:
            shader = survey.states[path]
            state = max(shader, state, key=lambda s: reach.RANK[s[0]])
        found[path] = state
    unused = [p for p, (state, _) in found.items() if state == "unused"]
    for path in models.reached(root, files, unused):
        found[path] = ("unproven", "model")
    open_ = ("unused", ""), ("unproven", "binary")
    left = {p: guids[p] for p, state in found.items() if state in open_}
    for path in blind.hits(root, unread, left):
        found[path] = ("unproven", "binary-hit")
    notes = blind.summary(cfg.no_references, unread, files)
    if nested:
        notes.append(f"warn: not searched: repository {', '.join(nested)}")
    return found, survey, notes


def _size(count: int) -> str:
    return f"{count / 1_048_576:.1f} MB" if count >= 1_048_576 else f"{count / 1024:.1f} KB"


def report(
    found: dict, sizes: dict, survey: reach.Survey, notes: list[str], where: str
) -> list[str]:
    tally = Counter(state for state, _ in found.values())
    unused = [p for p, (state, _) in found.items() if state == "unused"]
    total = _size(sum(sizes[p] for p in unused))
    lines = [
        f"{len(found)} assets under {where}: {tally['used']} used, "
        f"{tally['unproven']} unproven, {len(unused)} unused ({total})"
    ]
    whys = Counter(why for state, why in found.values() if state == "unproven")
    if whys:
        lines.append(f"unproven: {', '.join(f'{w} {n}' for w, n in whys.most_common())}")
    if note := ai.unsearched_note(survey.subs):
        lines.append(f"warn: {note}")
    lines += notes
    if survey.binary:
        named = ", ".join(survey.binary[:NAMED]) + (", ..." if len(survey.binary) > NAMED else "")
        lines.append(f"warn: {len(survey.binary)} binary files not searched: {named}")
    lines.append("direct references only, folders a script reads are not seen; nothing was deleted")
    lines.append("--report FILE lists every asset; [asset] exclude drops folders loaded by path")
    folders: dict[str, list[int]] = defaultdict(list)
    for path in unused:
        folders[str(PurePosixPath(path).parent)].append(sizes[path])
    biggest = sorted(folders.items(), key=lambda f: (-sum(f[1]), f[0]))[:FOLDERS_SHOWN]
    if biggest:
        lines.append("biggest folders of unused:")
        lines += [f"  {_size(sum(s))} in {len(s)} files  {folder}" for folder, s in biggest]
        lines.append("biggest unused files:")
        largest = sorted(unused, key=lambda p: (-sizes[p], p))[:FILES_SHOWN]
        lines += [f"  {_size(sizes[p])}  {p}" for p in largest]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List assets nothing is seen to reach.")
    ac.add_project(parser)
    parser.add_argument("--under", help="only candidates below this folder")
    parser.add_argument(
        "--no-references",
        action="append",
        metavar="ENDING|GLOB",
        help="files that hold no reference; replaces [asset] no_references",
    )
    parser.add_argument("--report", help="write every asset with its state and size here")
    args = parser.parse_args(argv)
    try:
        root = ac.project_root(args.project)
        cfg = ac.load_config()
        if args.no_references:
            given = tuple(ac.rel_path(p) for p in args.no_references)
            cfg = dataclasses.replace(cfg, no_references=given)
        under = ac.folder_arg(root, args.under, "--under") if args.under else ""
        where = under or ", ".join(cfg.roots)
        paths = candidates(root, cfg, under)
        if not paths:
            ac.say(f"no assets under {where}: nothing was checked", sys.stderr)
            return 1
        with ai.ignored_too():
            found, survey, notes = classify(root, cfg, paths)
        sizes = {p: (root / p).stat().st_size for p in paths}
        lines = report(found, sizes, survey, notes, where)
        tail = blind.tail(survey.binary)
        if args.report:
            rows = (
                f"{state}{f' why={why}' if why else ''}\t{sizes[p]}\t{p}"
                for p, (state, why) in found.items()
            )
            missed = (f"not searched: {p}" for p in survey.binary)
            every = (*lines, *missed, *rows, *tail)
            ac.write_report(args.report, "".join(f"{line}\n" for line in every))
        # The closing advice is kept whole; the list above it gives way.
        room = ac.MAX_BYTES - sum(len(line.encode()) + 1 for line in tail)
        for line in [*ac.cap(lines, ac.MAX_LINES - len(tail), room), *tail]:
            ac.say(line)
        return 0
    except (ValueError, RuntimeError, OSError) as error:
        ac.say(f"asset:unused: {error}", sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
