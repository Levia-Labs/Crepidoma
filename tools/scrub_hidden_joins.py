"""Paths a line builds piece by piece: join calls and `/` chains. Pure.

Usage: imported by `scrub_hidden_paths.py`.
"""

from __future__ import annotations

import re

JOINING = re.compile(
    r"(?:\b(?:os\.path|path|posixpath|ntpath)\.join|\.joinpath"
    r"|\b(?:Pure)?(?:Posix|Windows)?Path)\("
)
ARGUMENT = re.compile(r"""["']((?:\\.|[^"'\\\n])*)["']""")
SLASHED = re.compile(r"""(?:\s*/\s*["'][^"'\n]*["'])*""")
# A nested call or subscript holds its own strings, such as the name of an environment variable.
NESTED = re.compile(r"[\w.]*\([^()]*\)|(?<=[\w)\]])\[[^\[\]]*\]")
CHAIN = re.compile(r"""(?:["'][\w .:\\/-]*["']\)?\s*/\s*)+["'][\w .\\/-]+["']""")


def _closing(line: str, start: int) -> int:
    """The index past the parenthesis that closes a call opened just before `start`."""
    depth, end = 1, start
    while end < len(line) and depth:
        depth += {"(": 1, ")": -1}.get(line[end], 0)
        end += 1
    return end


def _own_arguments(inside: str) -> list[str]:
    """The string arguments of a call itself, not those of the calls nested in it."""
    while NESTED.search(inside):
        inside = NESTED.sub(" ", inside)
    return ARGUMENT.findall(inside)


def joined_paths(line: str) -> list[str]:
    """The names each join call or chain spells, put back together with slashes."""
    chains = [ARGUMENT.findall(match.group()) for match in CHAIN.finditer(line)]
    for call in JOINING.finditer(line):
        end = _closing(line, call.end())
        tail = SLASHED.match(line, end).group()
        inside = line[call.end() : end].removesuffix(")")
        chains.append(_own_arguments(inside) + ARGUMENT.findall(tail))
    joined = []
    for names in chains:
        if len(names) > 1:
            parts = [name.replace("\\\\", "/").replace("\\", "/") for name in names]
            joined.append(re.sub(r"/{2,}", "/", "/".join(parts)))
    return joined
