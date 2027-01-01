"""Which type a masked line belongs to, and the members a primary constructor declares.

Usage: imported by csharp_source.py; no command line of its own.
"""

from __future__ import annotations

import re

from csharp_parse import close, declaration, extent, member_lines

KINDS = r"class|struct|interface|enum|record(?:\s+(?:class|struct))?"
TYPE_NAME = re.compile(rf"(?<![\w@])(?:{KINDS})\s+@?(\w+)")
PRIMARY = re.compile(
    r"(?<![\w@])(?:record(?:\s+(?:class|struct))?|class|struct)\s+@?\w+\s*"
    r"(?:<[^()<>]*(?:<[^()<>]*>[^()<>]*)*>)?\s*\("
)
PARAMETER = re.compile(r"[\w>\]\)?*]\s+@?([A-Za-z_]\w*)\s*$")
Span = tuple[int, int, str]


def _parameters(text: str, start: int, stop: int) -> list[tuple[int, str]]:
    """(offset, text before any default) of each parameter between the parentheses."""
    found, depth, at, default = [], 0, start, None
    for index in range(start, stop + 1):
        char = text[index] if index < stop else ","
        if char in "([{<":
            depth += 1
        elif char in ")]}" or (char == ">" and text[index - 1] != "="):
            depth -= 1
        elif depth == 0 and char == "=" and default is None:
            default = index
        elif depth == 0 and char == ",":
            found.append((at, text[at : index if default is None else default]))
            at, default = index + 1, None
    return found


def parameter_lines(lines: list[str]) -> dict[int, set[str]]:
    """Line index -> names that a primary constructor or positional record declares there."""
    text = "\n".join(lines)
    found: dict[int, set[str]] = {}
    for match in PRIMARY.finditer(text):
        opening = match.end() - 1
        for at, piece in _parameters(text, opening + 1, close(text, opening) - 1):
            if name := PARAMETER.search(piece):
                line = text.count("\n", 0, at + name.start(1))
                found.setdefault(line, set()).add(name[1])
    return found


def type_spans(lines: list[str]) -> list[Span]:
    """(first line, last line, name) of every type declared in the masked lines."""
    return [
        (index, extent(lines, index), match[1])
        for index, line in enumerate(lines)
        for match in TYPE_NAME.finditer(line)
        if match[1] != "where" and declaration(line, match[1]) == "type"
    ]


def enclosing(spans: list[Span], index: int, member: str) -> str | None:
    """The innermost type holding the declaration of `member` on line `index`."""
    around = [
        (first, name)
        for first, last, name in spans
        if first < index <= last or (first == index and name != member)
    ]
    return max(around)[1] if around else None


def declarations(lines: list[str], name: str) -> list[int]:
    """Indexes of the masked lines that declare `name`."""
    level, parameters = member_lines(lines), parameter_lines(lines)
    return [
        index
        for index, line in enumerate(lines)
        if declaration(line, name, index in level) or name in parameters.get(index, ())
    ]
