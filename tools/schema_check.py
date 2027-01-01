"""Check JSON and TOML config files against a JSON Schema subset.

Usage: schema_check.py [--schema SCHEMA FILE_OR_GLOB...] [--report FILE]
Without --schema: `checks` under `[schema]` in crepidoma.toml, a list of tables
{schema = "PATH", files = ["GLOB", ...]} relative to the repo root.
Checking no file is a failure; so is a pattern that matches none.
"""

import argparse
import json
import sys
import tomllib
from pathlib import Path

from path_guard import checked
from project_root import config_table, repo_top
from schema_rules import SchemaError, check_schema, validate

SHOWN, WIDTH = 12, 90


def unique(pairs: list[tuple[str, object]]) -> dict:
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("duplicate key in an object")
    return found


def no_constant(name: str) -> None:
    raise ValueError(f"{name} is not JSON")


def load(path: Path) -> object:
    """The parsed file; ValueError when it is broken, SchemaError for another format."""
    kind = path.suffix.lower()
    if kind not in (".json", ".toml"):
        raise SchemaError(f"{path.name}: only .json and .toml files can be checked")
    text = path.read_text(encoding="utf-8-sig")
    try:
        if kind == ".toml":
            return tomllib.loads(text)
        return json.loads(text, object_pairs_hook=unique, parse_constant=no_constant)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def expand(base: Path, pattern: str) -> list[Path]:
    direct = base / pattern
    if direct.is_file():
        return [direct]
    if Path(pattern).anchor or ".." in Path(pattern).parts or not any(c in pattern for c in "*?["):
        return []
    return sorted(path for path in base.glob(pattern) if path.is_file())


def plan(args: argparse.Namespace, cwd: Path) -> list[tuple[Path, Path, list[str]]]:
    """(base folder, schema, patterns) from the arguments, else from `[schema]`."""
    if args.schema:
        if not args.files:
            raise SchemaError("name the files to check after --schema")
        return [(cwd, cwd / args.schema, args.files)]
    rows = config_table(cwd, "schema").get("checks")
    if args.files or not rows:
        raise SchemaError("pass --schema SCHEMA FILE... or set checks under [schema]")
    top = repo_top(cwd)
    found = []
    for row in rows if isinstance(rows, list) else [None]:
        schema = row.get("schema") if isinstance(row, dict) else None
        files = row.get("files") if isinstance(row, dict) else None
        if not isinstance(schema, str) or not isinstance(files, list) or not files:
            raise SchemaError("each check under [schema] needs schema and a list of files")
        found.append((top, top / schema, [str(name) for name in files]))
    return found


def run_checks(checks: list[tuple[Path, Path, list[str]]]) -> tuple[int, list[str]]:
    """Number of files checked and every problem."""
    count, problems = 0, []
    for base, schema_path, patterns in checks:
        try:
            schema = load(schema_path)
            check_schema(schema)
        except (ValueError, RecursionError) as error:
            raise SchemaError(f"schema {schema_path.name}: {error}") from error
        for pattern in patterns:
            paths = expand(base, pattern)
            if not paths:
                problems.append(f"{pattern} matches no file")
            for path in paths:
                name = path.relative_to(base).as_posix() if path.is_relative_to(base) else str(path)
                count += 1
                try:
                    value = load(path)
                except SchemaError:
                    raise
                except ValueError as error:
                    problems.append(f"{name}: unreadable: {error}")
                    continue
                try:
                    problems += [f"{name}: {line}" for line in validate(value, schema)]
                except RecursionError:
                    problems.append(f"{name}: nested too deeply")
    return count, problems


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("files", nargs="*")
    parser.add_argument("--schema")
    parser.add_argument("--report")
    args = parser.parse_args(argv)
    try:
        report = checked(Path(args.report)) if args.report else None
        count, problems = run_checks(plan(args, Path.cwd()))
    except (ValueError, OSError) as error:
        print(f"schema: {error}", file=sys.stderr)
        return 2
    files = "file" if count == 1 else "files"
    head = f"schema: {count} {files} checked, {len(problems)} problems"
    if report:
        text = "\n".join([head, *problems])
        report.write_text(text + "\n", encoding="utf-8", errors="replace", newline="\n")
    print(head)
    for line in problems[:SHOWN]:
        line = "".join(c if c.isprintable() else "?" for c in line)
        print(f"  {line if len(line) <= WIDTH else line[: WIDTH - 1] + '~'}")
    if len(problems) > SHOWN:
        print(f"  ... {len(problems) - SHOWN} more (--report FILE)")
    return int(bool(problems) or not count)


if __name__ == "__main__":
    raise SystemExit(main())
