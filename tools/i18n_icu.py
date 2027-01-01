"""Read the brace arguments of a message, including ICU MessageFormat branches.

Usage: from i18n_icu import blocks, brace_names
"""

import re
from collections.abc import Iterator

NAME = re.compile(r"^[\w.-]+$")
BRANCHING = {"plural", "select", "selectordinal"}  # ICU MessageFormat argument types


def brace_groups(text: str) -> Iterator[tuple[str, str]]:
    """(text before, contents) of every top-level {...} pair."""
    depth = start = done = 0
    for index, char in enumerate(text):
        if char == "{":
            start = index + 1 if not depth else start
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if not depth:
                yield text[done : start - 1], text[start:index]
                done = index + 1


def argument(inner: str) -> tuple[str, str, dict[str, str]]:
    """(name, kind, branches) of the inside of `{...}`; kind is empty unless it branches."""
    head, _, rest = inner.partition(",")
    kind, _, body = rest.partition(",")
    if kind.strip() not in BRANCHING:
        return head.strip(), "", {}
    branches = {before.split()[-1]: text for before, text in brace_groups(body) if before.split()}
    return head.strip(), kind.strip(), branches


def brace_names(text: str) -> set[str]:
    """`{name}`, `{{name}}` and ICU arguments; branch text is searched, not counted."""
    names: set[str] = set()
    for _, inner in brace_groups(text):
        if inner.startswith("{") and inner.endswith("}"):
            names.add("{{" + inner[1:-1].split(",")[0].strip() + "}}")
            continue
        name, _, branches = argument(inner)
        if not NAME.match(name):
            names |= brace_names(inner)
            continue
        names.add("{" + name + "}")
        for body in branches.values():
            names |= brace_names(body)
    return names


def blocks(text: str) -> Iterator[tuple[str, str, dict[str, str]]]:
    """Every plural and select argument, nested ones included."""
    for _, inner in brace_groups(text):
        name, kind, branches = argument(inner)
        if kind and NAME.match(name):
            yield name, kind, branches
            for body in branches.values():
                yield from blocks(body)
        else:
            yield from blocks(inner)
