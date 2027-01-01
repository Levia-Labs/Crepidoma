"""Add one missing key to JSON text without reformatting the rest (stdlib only).

`json.dumps` of the whole document would rewrite every hand-formatted line of a settings file.
"""

from __future__ import annotations

import json
import re

DECODER = json.JSONDecoder()


def skip(text: str, pos: int) -> int:
    while pos < len(text) and text[pos] in " \t\r\n":
        pos += 1
    return pos


def members(text: str, start: int) -> tuple[dict[str, tuple[int, int, int]], int]:
    """For the object at text[start]: key to (key, value, end) offsets, and the closing brace."""
    found = {}
    pos = skip(text, start + 1)
    while text[pos] != "}":
        key_at = pos
        key, pos = DECODER.raw_decode(text, pos)
        value_at = skip(text, skip(text, pos) + 1)  # past the colon
        end = DECODER.raw_decode(text, value_at)[1]
        found[key] = (key_at, value_at, end)
        pos = skip(text, end)
        if text[pos] == ",":
            pos = skip(text, pos + 1)
    return found, pos


def indent_of(text: str, pos: int) -> str:
    line = text[text.rfind("\n", 0, pos) + 1 : pos]
    return line[: len(line) - len(line.lstrip())]


def insert(text: str, start: int, key: str, value: object) -> str:
    """Append a member to the object that opens at text[start], in the style around it."""
    found, close = members(text, start)
    newline = "\r\n" if "\r\n" in text else "\n"
    first = re.search(r"\n([ \t]+)\S", text)
    unit = first.group(1) if first else "  "

    def member(indent: str) -> str:
        body = json.dumps(value, indent=unit, ensure_ascii=False)
        return f"{json.dumps(key)}: " + body.replace("\n", newline + indent)

    if not found:
        outer = indent_of(text, start)
        inner = outer + unit
        return (
            f"{text[:start]}{{{newline}{inner}{member(inner)}{newline}{outer}}}{text[close + 1 :]}"
        )
    key_at, _, end = list(found.values())[-1]
    indent = indent_of(text, key_at)
    alone = text[text.rfind("\n", 0, key_at) + 1 : key_at] == indent and "\n" in text[:key_at]
    if alone:
        added = f",{newline}{indent}{member(indent)}"
    else:
        added = f", {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)}"
    return text[:end] + added + text[end:]


def add(text: str, path: list[str], value: object) -> str:
    """Add the key at `path`, creating missing parent objects; ValueError if it cannot be added."""
    start = skip(text, 0)
    for depth, key in enumerate(path):
        if text[start : start + 1] != "{":
            raise ValueError(f"{'.'.join(path[:depth]) or 'document'} is not an object")
        found, _ = members(text, start)
        if key not in found:
            for parent in reversed(path[depth + 1 :]):
                value = {parent: value}
            return insert(text, start, key, value)
        start = found[key][1]
    raise ValueError(f"{'.'.join(path)} already exists")
