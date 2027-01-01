"""Read a SQLite database without locking or changing it: one SELECT, or the list of tables.

Usage: db_query.py query DB "SELECT ..." [--max-rows N] [--timeout S] [--wait S] [--json]
       [--report FILE]
       db_query.py tables DB [--timeout S] [--wait S] [--json] [--report FILE]

``db_open`` works on a private copy and lets SQLite's authorizer refuse all but reading.
Exit 0 ok, 1 stopped by the time limit or nothing to list, 2 usage or a refused statement,
3 the database would not hold still.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import asset_common as ac
import db_open

MAX_ROWS = 18  # the header and the count line complete 20
CELL = 40
WAIT = 5.0  # seconds a writer is waited for
UNCHECKED = "warn: could not check for a writer here; the copy may hold an unfinished write"
CHECK_EVERY = 10_000  # virtual machine steps between two looks at the clock


class Late(Exception):
    """The time limit passed."""


def _run(db: sqlite3.Connection, sql: str, seconds: float, rows: int) -> tuple[list, list, bool]:
    """(columns, at most ``rows`` rows, whether there are more) within ``seconds``."""
    deadline = time.monotonic() + seconds
    db.set_progress_handler(lambda: time.monotonic() > deadline, CHECK_EVERY)
    try:
        cursor = db.execute(sql)
        if cursor.description is None:
            raise ValueError("not a SELECT: nothing to read")
        found = cursor.fetchmany(rows + 1)
    except sqlite3.OperationalError as error:
        if time.monotonic() > deadline:
            raise Late(f"stopped after {seconds:g} s (--timeout)") from None
        raise ValueError(str(error)) from None
    finally:
        db.set_progress_handler(None, 0)
    return [c[0] for c in cursor.description], found[:rows], len(found) > rows


def _plain(value: object) -> object:
    return f"<blob {len(value)} bytes>" if isinstance(value, bytes) else value


def _cell(value: object, width: int = CELL) -> str:
    text = "NULL" if value is None else str(_plain(value))
    text = "".join(c if c.isprintable() else repr(c)[1:-1] for c in text[: width + 1])
    return text if len(text) <= width else f"{text[: width - 3]}..."


def query(db: sqlite3.Connection, args: argparse.Namespace) -> tuple[int, list[str], dict]:
    columns, rows, more = _run(db, args.sql, args.timeout, args.max_rows)
    rows = [[_plain(v) for v in row] for row in rows]
    count = f"{len(rows)} rows" + (", more rows not read (--max-rows N)" if more else "")
    table = [[_cell(v) for v in row] for row in [columns, *rows]]
    widths = [max(len(row[i]) for row in table) for i in range(len(columns))]
    lines = [" | ".join(map(str.ljust, row, widths)).rstrip() for row in table]
    return 0, [count, *lines], {"columns": columns, "rows": rows, "more": more}


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def tables(db: sqlite3.Connection, args: argparse.Namespace) -> tuple[int, list[str], dict]:
    every = 1_000_000
    listing = (
        "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY type, name"
    )
    found, code = [], 0
    for name, kind in _run(db, listing, args.timeout, every)[1]:
        entry = {"name": name, "type": kind, "rows": None, "columns": None}
        try:
            info = f"SELECT name FROM pragma_table_info({_literal(name)})"  # noqa: S608 - a quoted literal
            entry["columns"] = [row[0] for row in _run(db, info, args.timeout, every)[1]]
            if kind == "table":  # counting a view runs its query
                count = f"SELECT count(*) FROM {_quoted(name)}"  # noqa: S608 - a quoted identifier
                entry["rows"] = _run(db, count, args.timeout, 1)[1][0][0]
        except (ValueError, Late) as error:
            entry["error"], code = str(error), 1
        found.append(entry)
    lines = [f"{len(found)} tables and views" if found else "no tables: nothing to list"]
    for entry in found:
        rows = f" {entry['rows']} rows" if entry["rows"] is not None else ""
        names = ", ".join(entry["columns"] or [])
        note = f" [{entry['error']}]" if "error" in entry else ""
        line = (
            f"{entry['type']} {_cell(entry['name'])}:{rows} ({_cell(names, 90)}){_cell(note, 60)}"
        )
        lines.append(line)
    return code if found else 1, lines, {"tables": found}


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _report_target(name: str, source: Path) -> None:
    """ValueError when a report would land on the database or one of its side files."""
    target = ac.checked(Path(name))
    for suffix in ("", *db_open.ALL_SIDE):
        held = db_open.beside(source.resolve(), suffix)
        if target == held or (target.exists() and held.exists() and target.samefile(held)):
            raise ValueError("--report must not be the database or one of its side files")


def _positive(kind: type):
    def parse(text: str):
        value = kind(text)
        if not 0 < value < float("inf"):
            raise argparse.ArgumentTypeError(f"must be above 0: {text}")
        return value

    parse.__name__ = kind.__name__
    return parse


def _seconds(text: str) -> float:
    value = float(text)
    if not 0 <= value < float("inf"):
        raise argparse.ArgumentTypeError(f"must not be negative: {text}")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Read a SQLite database.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("query", "tables"):
        command = commands.add_parser(name)
        command.add_argument("database", type=Path)
        if name == "query":
            command.add_argument("sql")
            command.add_argument("--max-rows", type=_positive(int), default=MAX_ROWS)
        command.add_argument("--timeout", type=_positive(float), default=10.0)
        command.add_argument("--wait", type=_seconds, default=WAIT)
        command.add_argument("--json", action="store_true")
        command.add_argument("--report")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.report:
            _report_target(args.report, args.database)
        with db_open.read_only(args.database, args.wait) as (db, looked):
            code, lines, data = (query if args.command == "query" else tables)(db, args)
        if not looked:
            lines, data = [UNCHECKED, *lines], {**data, "writer_check": "impossible"}
        text = json.dumps(data, ensure_ascii=False)
        if args.report:
            full = [text] if args.json else lines
            ac.write_report(args.report, "".join(f"{line}\n" for line in full))
        # JSON is read by a program: it is not cut, --max-rows bounds it.
        for line in [text] if args.json else ac.cap(lines):
            ac.say(line)
        return code
    except db_open.Busy as error:
        ac.say(f"db:{args.command}: {error}", sys.stderr)
        return 3
    except Late as error:
        ac.say(f"db:{args.command}: {error}", sys.stderr)
        return 1
    except (ValueError, OSError, sqlite3.Error, sqlite3.Warning) as error:
        ac.say(f"db:{args.command}: {error}", sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
