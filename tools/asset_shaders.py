"""Inventory of every shader, Shader Graph and include, with material counts and merge candidates.

Usage: asset_shaders.py [--project DIR] [--root FOLDER ...] [--words WORD ...] [--all] [--report F]

A row holds kind, shader name, passes, includes, properties, keywords, surface, the materials using
it and its state in the words of ``asset_shader_usage``: ``used``, ``unproven`` with a reason, or
``unused`` only when nothing can reach it (``asset_shader_reach``). Submodules are named as not
searched. --words (``shader_words``) flags identifiers of interest in each row. Third-party
folders are skipped without --all. Exit 0 ok, 1 no shader found, 2 usage.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

import asset_common as ac
import asset_index as ai
import asset_shader_parse as sp
import asset_shader_report as report
import asset_shader_scan as scan
from asset_shader_reach import survey

EXAMPLES = 3


def third_party(path: str, cfg: ac.Config) -> bool:
    """A vendor folder, by path prefix or by folder name, unless marked as own content."""
    if any(ac.under(path, own) for own in cfg.own_content):
        return False
    folders = path.split("/")[:-1]
    return any(ac.under(path, t) if "/" in t else t in folders for t in cfg.third_party)


def kind_of(path: str) -> str:
    if path.endswith(".shadergraph"):
        return "Shader Graph"
    return "hand HLSL" if path.endswith(".shader") else "include"


def inventory(
    root: Path, cfg: ac.Config, roots: Sequence[str], words: Sequence[str], everything: bool
) -> list[dict]:
    """Every row, sorted by kind then path."""
    files = scan.listing(root)
    index = ai.load_index(root, cfg)
    includes = [f for f in files if f.endswith(scan.INCLUDE_SUFFIXES)]
    texts = {p: ac.read_file(root / p) for p in includes}
    include_guids = {g: p for p in includes if (g := index.guid_of(p))}
    rows = []
    for path in (f for f in files if f.endswith(scan.SHADER_SUFFIXES + scan.INCLUDE_SUFFIXES)):
        if not any(ac.under(path, r) for r in roots) or ac.excluded(path, cfg.exclude):
            continue
        if not everything and third_party(path, cfg):
            continue
        text = texts[path] if path in texts else ac.read_file(root / path)
        if kind_of(path) == "Shader Graph":
            row = sp.graph_row(path, text, include_guids, words)
        else:
            row = sp.hlsl_row(path, text, kind_of(path), texts, words)
        row["name"] = scan.shader_name(path, text) or ""
        rows.append(row)
    _count_users(root, index, files, rows)
    return sorted(rows, key=lambda r: (r["kind"], r["path"]))


def _count_users(root: Path, index: ai.GuidIndex, files: list[str], rows: list[dict]) -> None:
    # Every shader of the project is judged: a skipped one may still need a listed one.
    shaders = scan.list_shaders(root, files, index)
    found = survey(root, shaders, scan.material_shaders(root))
    included_by = Counter(i for r in rows for i in r["includes"])
    for row in rows:
        include = row["kind"] == "include"
        users = [] if include else found.materials.get(index.guid_of(row["path"]) or "", [])
        row["materials"] = len(users)
        row["examples"] = users[:EXAMPLES]
        row["code_refs"] = len(found.code.get(row["name"], []))
        row["included_by"] = included_by[row["path"]]
        # Without a name and a GUID no search can prove anything.
        state = found.states.get(row["path"], ("unproven", "no-meta"))
        row["state"], row["why"] = ("", "") if include else state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="asset:shaders", description="Shader inventory.")
    parser.add_argument("--root", nargs="+", help="folders to list (default: the asset roots)")
    parser.add_argument("--words", nargs="+", help="identifier words to flag per shader")
    parser.add_argument("--all", action="store_true", help="also list third-party folders")
    parser.add_argument("--report", help="full tables; JSON when the name ends in .json")
    ac.add_project(parser)
    args = parser.parse_args(argv)
    try:
        root = ac.project_root(args.project)
        cfg = ac.load_config()
        given = [ac.folder_arg(root, r, "--root") for r in args.root or []]
        roots = given or list(cfg.roots)
        rows = inventory(root, cfg, roots, args.words or cfg.shader_words, args.all)
        note = ai.unsearched_note(ai.submodules(root, scan.FOLDERS))
        if not any(r["kind"] != "include" for r in rows):
            ac.say("no shader under " + " ".join(roots) + (f"; {note}" if note else ""))
            return 1
        groups = report.merge_groups(rows)
        lines = report.summary(rows, groups)
        if note:
            lines.insert(1, f"warn: {note}")
        if args.report:
            if args.report.endswith(".json"):
                body = json.dumps({"shaders": rows, "groups": groups}, indent=1)
            else:
                body = report.render_md(rows, groups)
            ac.write_report(args.report, body)
            lines.append(f"report: {args.report}")
        ac.emit(lines)
    except (ValueError, RuntimeError) as err:
        print(err, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
