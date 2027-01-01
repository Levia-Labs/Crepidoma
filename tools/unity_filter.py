"""Run only some tests: by fixture name, or the ones that mirror the changed files.

Usage:
    unity_filter.py only NAMES... [--mode edit|play|all] [--list]
    unity_filter.py changed [FILES...] [--against REF | --staged] [--mode edit|play|all]
                    [--ceiling N] [--list]
    every command also takes the run options of `unity_run.py test`.

NAMES are fixture classes, globs or dotted full names, separated by spaces, `|`, `,` or `;`.
Test assemblies are read from the asmdef files: an Editor-only one runs in EditMode, any other in
PlayMode. A changed `Foo.cs` maps to the fixtures of `FooTests.cs` in the test assemblies that
reference its assembly, the closest in folder path winning; a changed test file is its own
filter. `[unity.tests]` sets fixture_files, fixture_class and ceiling (above that many fixtures
the whole suite runs).

When nothing matches the changed files the verdict is `tests=none` and the exit code 1: a run
that checked nothing is not a pass.
"""

from __future__ import annotations

import argparse
import fnmatch
import glob
import re
import sys
from pathlib import Path

import unity_asmdef
import unity_common as common
import unity_csharp
import unity_layout as layout
import unity_run

# The NUnit habit of naming a fixture file after its subject; anything else is configured.
DEFAULTS = {"fixture_files": ["{stem}Tests.cs"], "fixture_class": r"\w+", "ceiling": None}


def settings(config: dict) -> dict:
    return {**DEFAULTS, **config.get("tests", {})}


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def classes(paths: list[Path], pattern: str) -> list[str]:
    names = [name for path in paths for name in unity_csharp.fixtures(read(path), pattern)]
    return list(dict.fromkeys(names))


def test_files(graph: unity_asmdef.Graph) -> dict[Path, str]:
    """Every source Unity could run a test from, with the mode it runs in."""
    found: dict[Path, str] = {}
    for top in layout.SOURCE_ROOTS:
        for folder, _, files in unity_asmdef.walk(graph.root / top):
            for file in files:
                if file.endswith(".cs") and (mode := graph.test_mode(folder / file)):
                    found[folder / file] = mode
    return found


def closeness(source: Path, test: Path) -> tuple[int, int]:
    """(shared trailing folders, shared leading folders): mirrored trees, then nearby ones."""

    def shared(one, two) -> int:
        count = 0
        for left, right in zip(one, two, strict=False):
            if left != right:
                break
            count += 1
        return count

    one, two = source.parent.parts, test.parent.parts
    return shared(one[::-1], two[::-1]), shared(one, two)


def mirrors(
    rel: str, graph: unity_asmdef.Graph, tests: dict[Path, str], mode: str, rules: dict
) -> list[Path]:
    """Test files of one mode covering one changed C# file."""
    path = graph.root / rel
    if not rel.endswith(".cs"):
        return []
    patterns = rules["fixture_files"]
    if graph.test_mode(path):
        if tests.get(path) != mode:
            return []
        named = any(fnmatch.fnmatch(path.name, p.replace("{stem}", "*")) for p in patterns)
        # A helper beside the tests holds none and would select nothing.
        return [path] if named or unity_csharp.has_tests(read(path)) else []
    # A deleted or renamed source still counts: its tests are the ones that may now fail.
    stem = glob.escape(path.stem)
    wanted = [p.replace("{stem}", stem) for p in patterns]
    found = [
        test
        for test, where in tests.items()
        if where == mode and any(fnmatch.fnmatchcase(test.name, p) for p in wanted)
    ]
    owner = graph.owner(path)
    linked = [t for t in found if owner in graph.references(graph.owner(t) or "")]
    found = linked or found
    if not found:
        return []
    source = path.relative_to(graph.root)
    scores = {t: closeness(source, t.relative_to(graph.root)) for t in found}
    return sorted(t for t in found if scores[t] == max(scores.values()))


def dotted(token: str, names: list[str]) -> list[str]:
    """Filter names for a dotted token: a namespace, a full name, or a test inside a fixture."""
    found: list[str] = []
    for name in names:
        short = name.rsplit(".", 1)[-1]
        if (
            name == token
            or name.startswith((f"{token}.", f"{token}+"))
            or token.startswith(f"{name}.")
        ):
            found.append(token)
        elif token.startswith(f"{short}."):
            found.append(name + token[len(short) :])
    return list(dict.fromkeys(found))


def resolve(tokens: list[str], known: dict[str, list[str]]) -> tuple[dict, list[str]]:
    """({mode: filter names}, tokens that match nothing)."""
    chosen: dict[str, list[str]] = {mode: [] for mode in known}
    unmatched = []
    for token in tokens:
        glob_like = "*" in token or "?" in token
        hits = {
            mode: [
                name
                for name in names
                if name == token
                or fnmatch.fnmatchcase(name.rsplit(".", 1)[-1], token)
                or (glob_like and fnmatch.fnmatchcase(name, token))
            ]
            for mode, names in known.items()
        }
        if "." in token and not glob_like:
            hits = {mode: dotted(token, names) for mode, names in known.items()}
        if not any(hits.values()):
            unmatched.append(token)
        for mode, names in hits.items():
            chosen[mode] += [n for n in names if n not in chosen[mode]]
    return chosen, unmatched


def parser() -> argparse.ArgumentParser:
    out = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = out.add_subparsers(dest="command", required=True)
    for command in ("only", "changed"):
        sub = commands.add_parser(command)
        sub.add_argument("names", nargs="*" if command == "changed" else "+")
        sub.add_argument("--mode", choices=("edit", "play", "all"), default="all")
        sub.add_argument("--list", action="store_true", help="print the fixtures, run nothing")
        unity_run.add_run_options(sub)
        if command == "changed":
            sub.add_argument("--ceiling", type=int, help="past N fixtures run the whole suite")
            source = sub.add_mutually_exclusive_group()
            source.add_argument("--against", help="a branch or commit instead of the working tree")
            source.add_argument("--staged", action="store_true")
    return out


def select(args: argparse.Namespace, project: Path, rules: dict, host: common.Host):
    """({mode: names}, one line saying why nothing is selected or "")."""
    modes = ("edit", "play") if args.mode == "all" else (args.mode,)
    pattern = rules["fixture_class"]
    graph = unity_asmdef.scan(project)
    tests = test_files(graph)
    if args.command == "only":
        known = {m: classes([p for p, w in tests.items() if w == m], pattern) for m in modes}
        tokens = [t.strip() for arg in args.names for t in re.split(r"[|,;]", arg) if t.strip()]
        chosen, unmatched = resolve(tokens, known)
        if unmatched:
            raise common.UnityError(f"no test fixture matches: {', '.join(unmatched)}", 1)
        return chosen, ""
    files = [common.inside_project(project, name) for name in args.names]
    files = files or common.changed_files(project, host, args.against, args.staged)
    files = [f for f in files if f.endswith(".cs")]
    chosen = {}
    for mode in modes:
        paths = [p for f in files for p in mirrors(f, graph, tests, mode, rules)]
        chosen[mode] = classes(list(dict.fromkeys(paths)), pattern)
    if not files:
        return chosen, "tests=none no C# changed"
    if not any(chosen.values()):
        return chosen, f"tests=none {len(files)} changed file(s), no mirror test"
    return chosen, ""


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    args = parser().parse_args(argv)
    args.extra = []
    host = host or common.Host()

    def body() -> int:
        config = common.load_config()
        project = common.find_project(args.project)
        rules = settings(config)
        if not args.list:
            # From here on the results of an older run are not this run's.
            unity_run.record_run(args, host, [])
        chosen, nothing = select(args, project, rules, host)
        if nothing:
            print(nothing)
            return 1
        runs = {mode: names for mode, names in chosen.items() if names}
        filters: dict[str, str | None] = {m: ";".join(n) for m, n in runs.items()}
        flag = getattr(args, "ceiling", None)
        ceiling = rules["ceiling"] if flag is None else flag
        if args.command == "changed" and ceiling and sum(map(len, runs.values())) > ceiling:
            print(f"more than {ceiling} fixtures affected: running the whole suite")
            filters = dict.fromkeys(filters)
        if args.list:
            lines = [f"{mode}: {value or '(all)'}" for mode, value in filters.items()]
            common.emit(lines, args.report)
            return 0
        unity_run.record_run(args, host, list(filters))
        ctx = unity_run.context(args, host)
        return max(unity_run.run_tests(ctx, mode, value) for mode, value in filters.items())

    return common.entry(body)


if __name__ == "__main__":
    sys.exit(main())
