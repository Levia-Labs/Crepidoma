"""What one declaration of a type states about it: base list, constraints, attributes, modifiers.

Usage: imported by csharp_decls.py; no command line of its own.
A partial part that is removed takes these with it unless another part states the same.
"""

from __future__ import annotations

import re

from csharp_parse import close

CARRIED = ("public", "internal", "abstract", "sealed", "static")  # modifiers one part can give all
OPEN, SHUT = "<([{", ">)]}"


def _split(code: str, start: int, stop: int, mark: str) -> list[tuple[int, int]]:
    """The spans between `start` and `stop` that `mark` separates outside any bracket."""
    found, depth, first = [], 0, start
    for at in range(start, stop):
        char = code[at]
        depth += (char in OPEN) - (char in SHUT)
        if char == mark and depth == 0:
            found.append((first, at))
            first = at + 1
    return [*found, (first, stop)]


def _squeezed(source: str, span: tuple[int, int]) -> str:
    return re.sub(r"\s+", "", source[slice(*span)])


def clauses(
    source: str, code: str, first: int, at: int, name_end: int, opened: int
) -> tuple[str, ...]:
    """`[X]`, `base X`, `where T:X` and modifiers, spaces removed so that parts compare.

    `code` is the masked `source`: brackets are counted there, the text is taken from the source.
    """
    found = [word for word in code[at:name_end].split() if word in CARRIED]
    start = first
    while (start := code.find("[", start, at)) >= 0:
        stop = close(code, start)
        spans = _split(code, start + 1, stop - 1, ",")
        found += [f"[{_squeezed(source, span)}]" for span in spans if _squeezed(source, span)]
        start = stop
    cuts = [match.span() for match in re.compile(r"\bwhere\b").finditer(code, name_end, opened)]
    head_end = cuts[0][0] if cuts else opened
    parts = _split(code, name_end, head_end, ":")
    if len(parts) > 1:
        listed = _split(code, parts[1][0], parts[-1][1], ",")
        found += [f"base {_squeezed(source, span)}" for span in listed]
    for number, (_, begin) in enumerate(cuts):
        end = cuts[number + 1][0] if number + 1 < len(cuts) else opened
        sides = _split(code, begin, end, ":")
        if len(sides) > 1:
            owner = _squeezed(source, sides[0])
            listed = _split(code, sides[1][0], end, ",")
            found += [f"where {owner}:{_squeezed(source, span)}".rstrip(";") for span in listed]
    return tuple(found)
