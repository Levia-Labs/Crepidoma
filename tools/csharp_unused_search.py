"""Which C# names go away with the removed files, and every place a staying file writes one.

Usage: imported by csharp_unused.py; no command line of its own.
A whole-word occurrence is a possible use unless that very token is the name another declaration
gives itself. Nothing is dropped by the line it is on, and nothing by who else shares the name.
Texts come in normalised: one spelling per identifier.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

import csharp_decls as decls
import csharp_names as shapes
import csharp_source as cs
from csharp_parse import TOKENS, close
from csharp_text import display

WORD = re.compile(r"\w+")
FILE_WIDE = re.compile(r"^\s*(?:\[\s*(?:assembly|module)\s*:|global\s+using\b)", re.M)
USING = re.compile(r"\busing\b[^;\n]*$")


@dataclass
class Names:
    every: set[str] = field(default_factory=set)  # any occurrence
    bracket: set[str] = field(default_factory=set)  # short attribute names: inside [...]
    quoted: dict[str, set[str]] = field(default_factory=dict)  # member -> owners: as a string
    members: set[str] = field(default_factory=set)  # what a Unity event may call
    types: set[str] = field(default_factory=set)
    namespaces: set[str] = field(default_factory=set)  # declared by no staying file any more
    unjudged: dict[str, None] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=lambda: {"types": 0, "members": 0})

    def judge(self, note: str) -> None:
        self.unjudged[display(note)] = None


def _remaining(texts: dict[str, str], wanted: set[str]) -> tuple[set, set, dict]:
    """Keys of the partial types that stay, those with a base list, and what their parts state."""
    parts, based, stated = set(), set(), defaultdict(set)
    for text in texts.values():
        if "partial" in text and wanted & set(WORD.findall(text)):
            for decl in decls.parse(text):
                if decl.partial:
                    parts.add(decl.key)
                    stated[decl.key].update(decl.clauses)
                    if decl.based:
                        based.add(decl.key)
    return parts, based, stated


def _removed_type(names: Names, decl: decls.Decl) -> None:
    names.every.add(decl.name)
    names.types.add(decl.name)
    short = decl.name.removesuffix("Attribute")
    if short and short != decl.name:
        names.bracket.add(short)
        names.types.add(short)
    for entry in decl.hard:
        if entry.startswith(("declaration at", "extension block")):  # it may reach anything
            names.judge(f"{decl.full}.{entry}")
    for member in decl.members:
        names.members.add(member.name)
        if member.method and member.name in shapes.PATTERN:
            names.judge(f"{decl.full}.{member.name}")
        if member.extension:
            names.every.add(member.name)
        else:
            names.quoted.setdefault(member.name, set()).add(decl.name)


def _removed_part(names: Names, decl: decls.Decl, based: bool, stated: set[str]) -> None:
    """The type stays: everything this part declares goes, and any name of it may be in use."""
    for clause in decl.clauses:
        if clause not in stated:
            names.judge(f"{decl.full}: {clause}")
    for entry in decl.hard:
        names.judge(f"{decl.full}.{entry}")
    for member in decl.members:
        names.every.add(member.name)
        names.members.add(member.name)
        # A base or interface, the language or a framework may call these without naming them.
        framework = based and not member.static and (member.method or not member.private)
        attributed = member.attributed and member.method
        if framework or attributed or member.override or member.name in shapes.UNSEEN:
            names.judge(f"{decl.full}.{member.name}")


def _declarations(names: Names, path: str, text: str) -> list[decls.Decl]:
    """What a removed file declares, in any `#if` branch."""
    found = decls.parse(text)
    names.counts["types"] += len(found)
    names.counts["members"] += sum(len(decl.members) for decl in found)
    if not found:
        names.judge(f"{path} (declares no type)")
    if FILE_WIDE.search(cs.mask(text)):
        names.judge(f"{path} (assembly attributes or global using)")
    branches = shapes.variants(text)
    if branches is None:
        names.judge(f"{path} (too many conditional branches to read each)")
        branches = [text]
    for branch in branches:
        for name in shapes.extension_names(cs.mask(branch)):
            names.every.add(name)
            if name in shapes.PATTERN:
                names.judge(f"{path}: {name}")
    return [*found, *(decl for branch in branches[1:] for decl in decls.parse(branch))]


def removed_names(
    removed: dict[str, str], texts: dict[str, str], compiled: Callable[[str], bool]
) -> Names:
    names = Names()
    staying = {path: text for path, text in texts.items() if compiled(path)}
    old = [decl for path, text in removed.items() for decl in _declarations(names, path, text)]
    parts, based, stated = _remaining(staying, {decl.name for decl in old if decl.partial})
    for decl in old:
        if decl.partial and decl.key in parts:
            _removed_part(names, decl, decl.based or decl.key in based, stated[decl.key])
        else:
            _removed_type(names, decl)
    spaces = {decl.namespace for decl in old if decl.namespace}
    names.namespaces = shapes.gone_namespaces(spaces, staying)
    return names


def _inside_brackets(code: str) -> list[tuple[int, int]]:
    return [(match.start(), close(code, match.start())) for match in re.finditer(r"\[", code)]


def _namespace_uses(text: str, code: str, names: Names) -> list[tuple[int, str, str]]:
    found = []
    longest = sorted(names.namespaces, key=len, reverse=True)
    either = "|".join(shapes.spelled(space).pattern for space in longest)
    for match in re.finditer(either, code):
        written = re.sub(r"\s+|global\s*::", "", match[0])
        before = code[code.rfind("\n", 0, match.start()) + 1 : match.start()]
        # A bare word is a namespace only before a dot or after `using`.
        if "." in written or code[match.end() :].lstrip().startswith(".") or USING.search(before):
            line = text.count("\n", 0, match.start()) + 1
            found.append((line, written, "namespace in code"))
    return found


def _in_file(text: str, names: Names, wanted: set[str]) -> list[tuple[int, str, str]]:
    matches = [match for match in WORD.finditer(text) if match[0] in wanted]
    spaced = any(space.split(".")[0] in text for space in names.namespaces)
    if not matches and not spaced:
        return []
    code = cs.mask(text)
    found = _namespace_uses(text, code, names) if spaced else []
    if not matches:
        return found
    _, declared = decls.read(text)
    spans = [(m.start(), m.end(), m[0]) for m in TOKENS.finditer(text)]
    brackets = _inside_brackets(code) if names.bracket else []
    for match in matches:
        word, at = match[0], match.start()
        if at in declared:
            continue
        token = next((t for start, end, t in spans if start <= at < end), "")
        string = token[:1] in ('"', "$", "@") and len(token) > 1
        blanked = "in a string" if string else "in a comment"
        how = "in code" if code[at] != " " else blanked
        every = word in names.every
        short = word in names.bracket and how == "in code" and any(a < at < b for a, b in brackets)
        quoted = False
        if string and word in names.quoted:
            owners = "|".join(map(re.escape, names.quoted[word]))
            full = rf"(?:[\w.+]*(?<!\w)(?:{owners})[.+:])?{word}"
            quoted = re.fullmatch(full, token.lstrip("$@").strip('"')) is not None
        if every or short or quoted:
            found.append((text.count("\n", 0, at) + 1, word, how))
    return found


def occurrences(texts: dict[str, str], names: Names) -> list[tuple[str, int, str, str]]:
    """(path, line, name, how) for every possible use in the staying files."""
    wanted = names.every | names.bracket | set(names.quoted)
    return [
        (path, line, name, how)
        for path, text in texts.items()
        for line, name, how in _in_file(text, names, wanted)
    ]


def grouped(rows: list[tuple[str, int, str, str]], shown) -> list[str]:
    """One line per file: each name and how often the file writes it, busiest files first."""
    files: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for path, _, name, _ in rows:
        files[path][display(name)] += 1
    ordered = sorted(files.items(), key=lambda item: (-sum(item[1].values()), item[0]))
    return [
        f"{shown(path)}: "
        + ", ".join(f"{name} x{n}" for name, n in sorted(found.items(), key=lambda x: (-x[1], x)))
        for path, found in ordered
    ]
