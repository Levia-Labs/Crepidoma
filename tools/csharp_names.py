"""Shapes of C# text where a name hides: calls without it, `#if` branches, `this`, namespaces.

Usage: imported by csharp_unused_search.py and csharp_unused_assets.py; no command line.
"""

from __future__ import annotations

import re

import csharp_source as cs

# Methods the language calls without their name being written: query syntax, await, foreach,
# deconstruction, using and collection initializers (C# language specification).
PATTERN = set(
    [
        "Select",
        "SelectMany",
        "Where",
        "Join",
        "GroupJoin",
        "GroupBy",
        "OrderBy",
        "OrderByDescending",
        "ThenBy",
        "ThenByDescending",
        "Cast",
        "GetAwaiter",
        "GetEnumerator",
        "GetAsyncEnumerator",
        "Deconstruct",
        "Dispose",
        "DisposeAsync",
        "Add",
    ]
)
# For a part of a type that stays: also the protocol members, the entry point and the overrides.
UNSEEN = PATTERN | set(
    [
        "MoveNext",
        "MoveNextAsync",
        "Current",
        "GetResult",
        "IsCompleted",
        "OnCompleted",
        "GetPinnableReference",
        "Main",
        "Equals",
        "GetHashCode",
        "ToString",
    ]
)
THIS_PARAMETER = re.compile(r"\bthis\s+(?!(?:is|as|switch)\b)(?=[\w(])")
NOT_A_METHOD = {"if", "while", "switch", "for", "foreach", "lock", "using", "catch", "when"}
DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(if|elif|else|endif)\b[^\n]*", re.M)
MOST_BRANCHES = 64


def _opening(code: str, at: int) -> int:
    """Offset of the `(` that holds `at`, -1 when a statement or an index holds it."""
    depth = 0
    for index in range(at - 1, -1, -1):
        char = code[index]
        if char in ")]":
            depth += 1
        elif char in "([" and depth:
            depth -= 1
        elif char in "([":
            return index if char == "(" else -1
        elif char in ";{}" and not depth:
            return -1
    return -1


def _named_before(code: str, opening: int) -> str:
    head = code[:opening].rstrip()
    depth = 0
    while head.endswith(">") or depth:  # the type parameters of a generic method
        depth += head.endswith(">") - head.endswith("<")
        head = head[:-1].rstrip()
    found = re.search(r"\w+$", head)
    return found[0] if found and found[0] not in NOT_A_METHOD else ""


def extension_names(code: str) -> set[str]:
    """Methods with a `this` parameter, found without reading their return type."""
    openings = (_opening(code, match.start()) for match in THIS_PARAMETER.finditer(code))
    return {name for at in openings if at >= 0 and (name := _named_before(code, at))}


def variants(text: str) -> list[str] | None:
    """The text, and for each `#if` branch a copy that keeps it; None when there are too many."""
    if "#" not in text:
        return [text]
    groups: list[tuple[dict[int, int], list[list[int]]]] = []  # (branches around, spans)
    stack: list[int] = []
    for match in DIRECTIVE.finditer(text):
        if match[1] == "if":
            around = {group: len(groups[group][1]) - 1 for group in stack}
            stack.append(len(groups))
            groups.append((around, [[match.end(), len(text)]]))
        elif stack:
            spans = groups[stack[-1]][1]
            spans[-1][1] = match.start()
            if match[1] == "endif":
                stack.pop()
            else:
                spans.append([match.end(), len(text)])
    if sum(len(spans) for _, spans in groups) > MOST_BRANCHES:
        return None
    found = [text]
    for number, (around, spans) in enumerate(groups):
        for branch in range(len(spans)):
            chosen = {**around, number: branch}
            chars = list(text)
            for other, (_, others) in enumerate(groups):
                for index, (start, stop) in enumerate(others):
                    if index != chosen.get(other, 0):
                        chars[start:stop] = re.sub(r"[^\n]", " ", text[start:stop])
            found.append("".join(chars))
    return found


def spelled(namespace: str) -> re.Pattern[str]:
    """The namespace as code writes it: spaces around dots and `global::` allowed."""
    dotted = r"\s*\.\s*".join(map(re.escape, namespace.split(".")))
    return re.compile(rf"(?<![\w.])(?:global\s*::\s*)?{dotted}(?!\w)")


def _declares(text: str, namespace: str) -> bool:
    dotted = r"\s*\.\s*".join(map(re.escape, namespace.split(".")))
    wanted = re.compile(rf"^[ \t]*namespace\s+{dotted}(?!\w)", re.M)
    return bool(wanted.search(text)) and bool(wanted.search(cs.mask(text)))


def gone_namespaces(removed: set[str], staying: dict[str, str]) -> set[str]:
    """The removed namespaces and their parents that no staying file declares."""
    parts = [space.split(".") for space in removed]
    wanted = {".".join(names[: end + 1]) for names in parts for end in range(len(names))}
    return {s for s in wanted if not any(_declares(text, s) for text in staying.values())}
