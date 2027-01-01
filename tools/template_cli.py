"""List starters, write one into a folder, compare a project with its starter.

Usage: template_cli.py list
       template_cli.py apply STARTER DIR [--set NAME=VALUE]... [--dry-run]
       template_cli.py diff DIR [--starter NAME] [--set NAME=VALUE]... [--report FILE]

Inputs come from --set, then from [template] in DIR/crepidoma.toml (written by apply).
Exit codes: 0 ok, 1 a file was skipped, differs or could not be written, 2 bad usage or input.
"""

from __future__ import annotations

import argparse
import difflib
import sys
import tomllib
from pathlib import Path

import template_starter as starters
import template_write as write

RECORD = "crepidoma.toml"


def given_values(pairs: list[str]) -> dict[str, str]:
    values = {}
    for pair in pairs:
        key, found, value = pair.partition("=")
        if not found or not key:
            raise starters.StarterError(f"--set needs NAME=VALUE, got {pair!r}")
        values[key] = value
    return values


def recorded(target: Path) -> dict[str, str]:
    """The [template] table of the project, or nothing; a linked file is not read."""
    path = target / RECORD
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8-sig")).get("template", {})
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise starters.StarterError(f"{path}: {error}") from None
    if not isinstance(table, dict) or not all(isinstance(v, str) for v in table.values()):
        raise starters.StarterError(f"{path}: [template] must hold only strings")
    return table


def prepare(name: str | None, target: Path, pairs: list[str]):
    stored = dict(recorded(target))
    stored_name = stored.pop("starter", None)
    name = name or stored_name
    if name is None:
        raise starters.StarterError(f"no [template] starter in {target / RECORD}; pass --starter")
    starter = starters.load(name)
    if stored_name not in (None, name):
        stored = {}
    values = starters.collect(starter, {**stored, **given_values(pairs)})
    return starter, values, starters.render(starter, values)


def show_list() -> int:
    for name in starters.names():
        starter = starters.load(name)
        inputs = ", ".join(
            i.name if i.default is None else f"{i.name}={i.default}" for i in starter.inputs
        )
        print(f"{name} - {starter.description}\n  inputs: {inputs}")
    return 0


def run_apply(args: argparse.Namespace) -> int:
    target = Path(args.dir)
    starter, values, outputs = prepare(args.starter, target, args.set)
    states = write.plan(target, outputs)
    groups: dict[str, list[str]] = {}
    for path, state in states.items():
        groups.setdefault(state, []).append(path)
    counts = ", ".join(f"{state} {len(paths)}" for state, paths in groups.items())
    print(f"{'plan' if args.dry_run else 'apply'} {starter.name} -> {target}: {counts}")
    for state in (write.CREATE, write.SAME):
        if state in groups:
            print(f"{state}: {', '.join(groups[state])}")
    skipped = [f"{p} ({s})" for p, s in states.items() if s not in (write.CREATE, write.SAME)]
    for line in skipped:
        print(f"skipped, left as it is: {line}")
    if not args.dry_run:
        try:
            write.apply(target, outputs, states)
        except OSError as error:
            print(f"write failed, nothing was kept: {error}", file=sys.stderr)
            return 1
        if write.CREATE in groups:
            print("next:", *starters.next_steps(starter, values), sep="\n  ")
    return 1 if skipped else 0


def patch(relative: str, wanted: bytes, path: Path) -> list[str]:
    """Unified diff that keeps line ends and a missing final newline visible."""
    raw = path.read_bytes()
    if raw == wanted:
        return []
    theirs = raw.replace(b"\r\n", b"\n")
    lines = [f"# project/{relative} has CRLF line ends"] if theirs != raw else []
    sides = [
        [part.decode("utf-8", errors="replace") for part in data.splitlines(keepends=True)]
        for data in (wanted, theirs)
    ]
    labels = f"starter/{relative}", f"project/{relative}"
    for number, line in enumerate(difflib.unified_diff(*sides, *labels, lineterm="")):
        if number < 2 or line.startswith("@@"):
            lines.append(line)
        elif line.endswith("\n"):
            lines.append(line[:-1])
        elif line.endswith("\r"):
            lines.append(line[:-1] + "\\r")
        else:
            lines += [line, "\\ No newline at end of file"]
    return lines


def run_diff(args: argparse.Namespace) -> int:
    target = Path(args.dir)
    if not target.is_dir():
        raise starters.StarterError(f"{target} is not a folder")
    report = Path(args.report) if args.report else None
    if report and (report.exists() or report.is_symlink()):
        raise starters.StarterError(f"{report} already exists")
    starter, _, outputs = prepare(args.starter, target, args.set)
    states = write.plan(target, outputs)
    names = {write.CREATE: "missing", write.DIFFERS: "changed", write.SAME: "same"}
    found = {path: names.get(state, state) for path, state in states.items()}
    totals = {kind: list(found.values()).count(kind) for kind in ("same", "changed", "missing")}
    other = len(found) - sum(totals.values())
    summary = ", ".join(f"{kind} {count}" for kind, count in totals.items())
    print(f"diff {starter.name}: {summary}" + (f", not a plain file {other}" if other else ""))
    for path, kind in found.items():
        if kind != "same":
            print(f"{kind}: {path}")
    if report:
        lines = []
        for path, kind in found.items():
            if kind in ("changed", "same"):
                lines += patch(path, outputs[path], target.resolve() / path)
        with report.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write("".join(f"{line}\n" for line in lines))
    return 0 if totals["same"] == len(found) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="template", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="starters and their inputs")
    apply = commands.add_parser("apply", help="write a starter into a folder")
    apply.add_argument("starter")
    apply.add_argument("dir")
    apply.add_argument("--dry-run", action="store_true")
    diff = commands.add_parser("diff", help="compare a project with its starter")
    diff.add_argument("dir")
    diff.add_argument("--starter")
    diff.add_argument("--report", help="new file for the unified diff")
    for command in (apply, diff):
        command.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as stop:
        return int(stop.code or 0)
    try:
        if args.command == "list":
            return show_list()
        return run_apply(args) if args.command == "apply" else run_diff(args)
    except (ValueError, OSError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
