"""Edit one key of a JSON object inside its own text, leaving every other byte as it was.

Usage: from i18n_text import delete, set_value
A path is a tuple of object keys. The text must already be valid JSON with unique keys.
"""

import json
import re
from dataclasses import dataclass

SPACE = " \t\r\n"
DECODER = json.JSONDecoder()


@dataclass
class Node:
    start: int
    end: int
    members: list["Member"] | None = None


@dataclass
class Member:
    key: str
    start: int
    colon: str
    value: Node


@dataclass
class Style:
    unit: str
    newline: str
    multiline: bool
    ascii: bool


def style_of(text: str, like: str = "") -> Style:
    """How the text is written; `like` decides what a bare `{}` does not show."""
    indented = r"^([ \t]+)\S"
    found = re.search(indented, text, re.MULTILINE) or re.search(indented, like, re.MULTILINE)
    bare = text.strip() == "{}" and "\n" in like.strip()
    return Style(
        unit=found[1] if found else "  ",
        newline="\r\n" if "\r\n" in (text if "\n" in text else like) else "\n",
        multiline="\n" in text.strip() or bare,
        ascii=text.isascii() and "\\u" in text,
    )


def skip(text: str, index: int) -> int:
    while index < len(text) and text[index] in SPACE:
        index += 1
    return index


def parse(text: str, index: int) -> Node:
    if text[index] != "{":
        return Node(index, DECODER.raw_decode(text, index)[1])
    node = Node(index, index, [])
    index = skip(text, index + 1)
    while text[index] != "}":
        key, after = DECODER.raw_decode(text, index)
        start = skip(text, skip(text, after) + 1)
        value = parse(text, start)
        node.members.append(Member(key, index, text[after:start], value))
        index = skip(text, value.end)
        if text[index] == ",":
            index = skip(text, index + 1)
    node.end = index + 1
    return node


def position(node: Node, key: str) -> int | None:
    return next((i for i, member in enumerate(node.members or []) if member.key == key), None)


def line_indent(text: str, index: int) -> str:
    return re.match(r"[ \t]*", text[text.rfind("\n", 0, index) + 1 : index])[0]


def render(value: object, style: Style, lead: str, multiline: bool) -> str:
    if not multiline:
        return json.dumps(value, ensure_ascii=style.ascii)
    written = json.dumps(value, ensure_ascii=style.ascii, indent=style.unit)
    return written.replace("\n", style.newline + lead)


def insert(
    text: str, node: Node, key: str, value: object, siblings: list[str], style: Style
) -> str:
    """Add a member next to its neighbours in `siblings`, else at the end."""
    members = node.members
    name = json.dumps(key, ensure_ascii=style.ascii)
    if not members:
        if style.multiline:
            outer = line_indent(text, node.start)
            inner = outer + style.unit
            body = f"{name}: {render(value, style, inner, True)}"
            body = f"{{{style.newline}{inner}{body}{style.newline}{outer}}}"
        else:
            body = f"{{{name}: {render(value, style, '', False)}}}"
        return text[: node.start] + body + text[node.end :]
    rank = siblings.index(key) if key in siblings else len(siblings)
    earlier = [i for i, member in enumerate(members) if member.key in siblings[:rank]]
    later = [i for i, member in enumerate(members) if member.key in siblings[rank + 1 :]]
    anchor = max(earlier) if earlier else min(later) if later else len(members) - 1
    at = members[anchor or min(1, len(members) - 1)].start
    gap = text[len(text[:at].rstrip(SPACE)) : at]
    lead = line_indent(text, members[anchor].start)
    written = render(value, style, lead, style.multiline and "\n" in gap)
    added = f"{name}{members[anchor].colon}{written}"
    if later and not earlier:
        at = members[anchor].start
        return f"{text[:at]}{added},{gap}{text[at:]}"
    at = members[anchor].value.end
    return f"{text[:at]},{gap}{added}{text[at:]}"


def set_value(
    text: str,
    path: tuple[str, ...],
    value: object,
    order: list[tuple[str, ...]] | None = None,
    style: Style | None = None,
) -> str:
    """Replace the value at path, or add the key where `order` (paths) has it."""
    style = style or style_of(text)
    node = parse(text, skip(text, 0))
    for depth, key in enumerate(path):
        found = position(node, key)
        if found is None:
            for part in reversed(path[depth + 1 :]):
                value = {part: value}
            siblings = [
                p[depth] for p in order or [] if len(p) > depth and p[:depth] == path[:depth]
            ]
            return insert(text, node, key, value, list(dict.fromkeys(siblings)), style)
        member = node.members[found]
        node = member.value
        if depth < len(path) - 1 and node.members is None:
            raise ValueError(f"{'.'.join(path)}: {key} is both a text and a group")
    if node.members:
        raise ValueError(f"{'.'.join(path)}: both a text and a group")
    lead = line_indent(text, member.start)
    written = render(value, style, lead, "\n" in text[node.start : node.end])
    return text[: node.start] + written + text[node.end :]


def delete(text: str, path: tuple[str, ...]) -> str:
    """Remove the member at path, and every group that this would leave empty."""
    node = parse(text, skip(text, 0))
    chain: list[tuple[Node, int]] = []
    for key in path:
        found = position(node, key)
        if found is None:
            return text
        chain.append((node, found))
        node = node.members[found].value
    level = len(chain) - 1
    while level and len(chain[level][0].members) == 1:
        level -= 1
    node, index = chain[level]
    members = node.members
    if len(members) == 1:
        return text[: node.start] + "{}" + text[node.end :]
    if index == len(members) - 1:
        return text[: members[index - 1].value.end] + text[members[index].value.end :]
    return text[: members[index].start] + text[members[index + 1].start :]
