"""List the sheets, sizes, headers and a cell range of an .xlsx file, read-only.

Usage: xlsx_inspect.py FILE [--sheet NAME] [--range A1:D20] [--offset ROWS]
       [--report FILE] [--max-bytes N]
Without --sheet or --range: one summary per sheet. Values are the stored ones: a date is its
serial number, a formula its cached result. Nothing is shown means exit 1.
"""

import argparse
import sys
from pathlib import Path

from path_guard import checked
from xlsx_read import MAX_BYTES, MAX_COLUMN, MAX_ROW, Workbook, column_name, reference

SHOWN, WIDTH, BUDGET, HEADERS = 16, 110, 900, 12


def clean(text: str, width: int = 40) -> str:
    text = "".join(c if c.isprintable() else repr(c)[1:-1] for c in text[: width + 1])
    return text if len(text) <= width else text[: width - 1] + "~"


def summary(book: Workbook) -> tuple[str, list[str], int]:
    lines, total = [], 0
    for sheet in book.sheets:
        rows = book.rows(sheet)
        state = "" if sheet.state == "visible" else f" ({sheet.state})"
        label = f"'{clean(sheet.name)}'{state}"
        if not rows:
            lines.append(f"{label}: {'no values' if sheet.part else 'not a cell sheet'}")
            continue
        count = sum(len(row) for _, row in rows)
        total += count
        width = max(max(row) for _, row in rows)
        lines.append(f"{label}: {rows[-1][0]} rows x {width} cols, {count} values")
        number, first = rows[0]
        names = [clean(first[c], 24) for c in sorted(first)]
        extra = f" (+{len(names) - HEADERS})" if len(names) > HEADERS else ""
        lines.append(f"  header (row {number}): {' | '.join(names[:HEADERS])}{extra}")
    return f"{len(book.sheets)} sheets", lines, total


def cells(book: Workbook, name: str | None, area: str | None) -> tuple[str, list[str], int]:
    if name is None and len(book.sheets) != 1:
        raise ValueError(f"{len(book.sheets)} sheets; pass --sheet NAME")
    sheet = next((s for s in book.sheets if name in (None, s.name)), None)
    if sheet is None:
        raise ValueError(f"no sheet named {name!r}")
    first, _, last = (area or f"A1:{column_name(MAX_COLUMN)}{MAX_ROW}").upper().partition(":")
    (left, top), (right, bottom) = reference(first), reference(last or first)
    if left > right or top > bottom:
        raise ValueError("--range must run from the top left to the bottom right")
    lines, total = [], 0
    for number, row in book.rows(sheet):
        picked = [c for c in sorted(row) if left <= c <= right] if top <= number <= bottom else []
        if picked:
            total += len(picked)
            parts = [f"{column_name(c)}{number}={clean(row[c])}" for c in picked]
            lines.append(f"{number}: {' | '.join(parts)}")
    return f"'{clean(sheet.name)}' {area or 'all'}, {total} values", lines, total


def receipt(head: str, lines: list[str], offset: int) -> str:
    shown, size = [head], len(head.encode("utf-8", "replace"))
    for line in lines[offset : offset + SHOWN]:
        text = "  " + (line if len(line) <= WIDTH else line[: WIDTH - 1] + "~")
        size += len(text.encode("utf-8", "replace")) + 1
        if size > BUDGET:
            break
        shown.append(text)
    end = offset + len(shown) - 1
    if end < len(lines):
        shown.append(f"  ... {len(lines) - end} more lines (--offset {end})")
    return "\n".join(shown)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("file")
    parser.add_argument("--sheet")
    parser.add_argument("--range")
    parser.add_argument("--report")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    args = parser.parse_args(argv)
    try:
        if args.offset < 0:
            raise ValueError("--offset must be 0 or more")
        report = checked(Path(args.report)) if args.report else None
        book = Workbook(Path(args.file), args.max_bytes)
        if args.sheet is None and args.range is None:
            head, lines, total = summary(book)
        else:
            head, lines, total = cells(book, args.sheet, args.range)
    except (ValueError, OSError) as error:
        print(f"xlsx: {clean(str(error), 200)}", file=sys.stderr)
        return 2
    if report:
        text = "\n".join([head, *lines])
        report.write_text(text + "\n", encoding="utf-8", errors="replace", newline="\n")
    print(receipt(f"xlsx: {head}", lines, args.offset))
    return int(not total or args.offset >= len(lines))


if __name__ == "__main__":
    raise SystemExit(main())
