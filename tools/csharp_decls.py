"""The types and members each C# file declares, with namespaces, and git for a named project.

Usage: imported by csharp_unused.py, csharp_partials.py and csharp_graph.py; no command line.
"""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path
from typing import NamedTuple

import csharp_source as cs
from csharp_clauses import clauses
from csharp_parse import close, declarators
from csharp_statics_parse import (
    MODIFIERS,
    TYPE_HEAD,
    after_type,
    attributes,
    segments,
)

DELEGATE = re.compile(r"(?:(?:public|private|protected|internal|new|unsafe)\s+)*delegate\s+")
NAMED = re.compile(r"\s*([\w.]+)\s*(=>|[(<{=;,\[])")
ACCESSIBLE = re.compile(r"\b(?:public|internal|protected)\b")
OPERATOR = re.compile(r"[^({;=]*?\boperator\b\s*(?:checked\s+)?([^\s(]+)")
REF_RETURN = re.compile(r"\s*(?:ref\s+(?:readonly\s+)?)?")
EXTENSION_BLOCK = re.compile(r"extension\s*[<(]")  # C# 14 `extension(T value) { ... }`


class Member(NamedTuple):
    name: str
    private: bool
    extension: bool
    static: bool
    method: bool
    attributed: bool
    override: bool
    at: int  # offset of the name in the file


class Decl(NamedTuple):
    namespace: str
    outer: tuple[str, ...]
    name: str
    arity: int
    kind: str
    partial: bool
    based: bool  # names a base class or interface
    line: int
    end: int
    at: int
    members: list[Member]
    hard: list[str]  # declarations whose uses do not show a name: operators, constructors...
    clauses: tuple[str, ...] = ()  # base list, constraints, attributes, modifiers

    @property
    def key(self) -> tuple[str, tuple[str, ...], str, int]:
        return self.namespace, self.outer, self.name, self.arity

    @property
    def full(self) -> str:
        """Namespace.Outer.Name, with the number of type parameters when there are any."""
        name = ".".join(part for part in (self.namespace, *self.outer, self.name) if part)
        return f"{name}`{self.arity}" if self.arity else name


@contextmanager
def own_git(explicit: object) -> Iterator[None]:
    """With a project named, git must not follow the GIT_* of the repository a hook runs in."""
    saved = {key: os.environ.pop(key) for key in list(os.environ) if explicit and _is_git(key)}
    try:
        yield
    finally:
        os.environ.update(saved)


def _is_git(key: str) -> bool:
    return key.upper().startswith("GIT_")


def _arity(code: str, at: int) -> tuple[int, int]:
    """(number of type parameters, offset past them) at `at`."""
    gap = re.compile(r"\s*").match(code, at).end()
    if code[gap : gap + 1] != "<":
        return 0, at
    stop = close(code, gap)
    return code.count(",", gap, stop) + 1, stop


def _based(head: str) -> bool:
    bare = re.split(r"\bwhere\b", head)[0]
    while "(" in bare:
        bare, dropped = re.subn(r"\([^()]*\)", "", bare)
        if not dropped:
            break
    return ":" in bare


class _Reader:
    def __init__(self, source: str) -> None:
        self.source, self.code = source, cs.mask(source)
        self.found: list[Decl] = []
        self.tokens: set[int] = set()  # offsets of names that are being declared

    def line(self, at: int) -> int:
        return self.code.count("\n", 0, at) + 1

    def add(self, namespace: str, outer: list[Decl], kind: str, name: str, **rest) -> Decl:
        parents = tuple(item.name for item in outer)
        decl = Decl(namespace, parents, name, kind=kind, members=[], hard=[], **rest)
        self.found.append(decl)
        self.tokens.add(decl.at)
        return decl

    def body(self, start: int, end: int, namespace: str, outer: list[Decl]) -> None:
        code = self.code
        for first, last in segments(code, start, end):
            attrs, at = attributes(code, first, last)
            head = TYPE_HEAD.match(code, at, last)
            if not head:
                if found := DELEGATE.match(code, at, last):
                    self.delegate(found, last, namespace, outer)
                elif outer:
                    self.member(at, last, outer[-1], bool(attrs))
                continue
            kind, name = head["kind"].split()[0], head["name"]
            brace = code.find("{", head.end(), last)
            if kind == "namespace":
                if brace < 0:
                    namespace = name  # file-scoped: holds for the rest of the file
                else:
                    self.body(brace + 1, last - 1, f"{namespace}.{name}".strip("."), outer)
                continue
            if head["kind"].endswith("struct") and kind == "record":
                kind = "struct"
            arity, _ = _arity(code, head.end())
            opened = brace if brace >= 0 else last
            decl = self.add(
                namespace,
                outer,
                kind,
                name,
                arity=arity,
                partial="partial" in code[at : head.start("kind")].split(),
                based=kind != "enum" and _based(code[head.end() : opened]),
                line=self.line(at),
                end=self.line(last - 1),
                at=head.start("name"),
                clauses=clauses(self.source, code, first, at, head.end(), opened),
            )
            if head["kind"].startswith("record"):
                self.positional(decl, at, opened)
            if brace < 0:
                continue
            if kind == "enum":
                self.values(decl, brace + 1, last - 1)
            else:
                self.body(brace + 1, last - 1, namespace, [*outer, decl])

    def delegate(self, found: re.Match[str], last: int, namespace: str, outer: list[Decl]) -> None:
        named = NAMED.match(self.code, after_type(self.code, found.end()), last)
        if not named:
            return
        self.add(
            namespace,
            outer,
            "delegate",
            named[1],
            arity=_arity(self.code, named.end(1))[0],
            partial=False,
            based=False,
            line=self.line(found.start()),
            end=self.line(last - 1),
            at=named.start(1),
        )

    def put(self, owner: Decl, name: str, at: int, **flags: bool) -> None:
        kinds = dict.fromkeys(Member._fields[1:-1], False) | flags
        owner.members.append(Member(name, at=at, **kinds))
        self.tokens.add(at)

    def positional(self, decl: Decl, start: int, stop: int) -> None:
        head = self.code[start:stop]
        for name in sorted(set().union(*cs.parameter_lines(head.split("\n")).values())):
            if found := re.search(rf"[\w>\]\)?*]\s+(@?{name})(?=\s*[,)=])", head):
                self.put(decl, name, start + found.start(1))

    def values(self, decl: Decl, start: int, stop: int) -> None:
        body = re.sub(r"\[[^\]]*\]|\([^()]*\)", lambda m: " " * len(m[0]), self.code[start:stop])
        at = 0
        for part in body.split(","):
            if found := re.match(r"\s*@?(\w+)", part):
                self.put(decl, found[1], start + at + found.start(1), static=True)
            at += len(part) + 1

    def unread(self, owner: Decl, at: int) -> None:
        owner.hard.append(f"declaration at line {self.line(at)}")

    def member(self, at: int, end: int, owner: Decl, attributed: bool) -> None:
        code = self.code
        if code[at:end].strip() in ("", ";"):
            return
        if found := OPERATOR.match(code, at, end):
            owner.hard.append(f"operator {found[1]}")
            return
        if EXTENSION_BLOCK.match(code, at, end):
            owner.hard.append("extension block")
            return
        mods = MODIFIERS.match(code, at, end)
        words = mods[0].split()
        start = REF_RETURN.match(code, mods.end()).end()
        if found := re.compile(rf"(~?)\s*({owner.name})\s*\(").match(code, start, end):
            owner.hard.append("~finalizer" if found[1] else ".ctor")
            self.tokens.add(found.start(2))
            return
        named = NAMED.match(code, after_type(code, start), end)
        if not named:
            self.unread(owner, at)
            return
        name, tail = named[1], named[2]
        if name == "this":
            owner.hard.append("this[]")
            return
        if "." in name:  # an explicit interface implementation: called through the interface
            owner.hard.append(name)
            return
        method = tail in ("(", "<")
        opening = code.find("(", named.end(1), end) if method else -1
        if tail == "<" and code[close(code, named.start(2)) :].lstrip().startswith("."):
            owner.hard.append(f"{name}<>.implementation")  # `IThing<T>.Do`: the name is a use
            return
        if tail == "[" or (method and opening < 0):
            self.unread(owner, at)
            return
        flags = {
            "private": owner.kind != "interface" and not ACCESSIBLE.search(mods[0]),
            "extension": method
            and bool(re.search(r"\bthis\b", code[opening : close(code, opening)])),
            "static": "static" in words or "const" in words,
            "method": method,
            "attributed": attributed,
            "override": "override" in words,
        }
        self.put(owner, name, named.start(1), **flags)
        if not method:
            for other, offset in declarators(code[named.end(1) : end]):
                self.put(owner, other, named.end(1) + offset, **flags)


@cache  # one run asks about the same file more than once
def read(source: str) -> tuple[list[Decl], set[int]]:
    """Every type the file declares, nested ones too, and the offsets of all declared names."""
    reader = _Reader(source)
    reader.body(0, len(reader.code), "", [])
    return reader.found, reader.tokens


def parse(source: str) -> list[Decl]:
    return read(source)[0]


def xml_root(text: str) -> ElementTree.Element:
    """The parsed document; ValueError for bad XML and for a DTD, which no file read here needs."""
    if "<!DOCTYPE" in text:
        raise ValueError("a DOCTYPE is not accepted")  # no entities to expand
    try:
        return ElementTree.fromstring(text)  # noqa: S314 - no DTD reaches it
    except ElementTree.ParseError as error:
        raise ValueError(str(error)) from None


def assembly_of(root: Path, files: list[str]) -> dict[str, str]:
    """File -> assembly: by asmdef in a Unity project, else the nearest folder with a csproj."""
    if cs.layout.is_unity(root):
        from csharp_assemblies import assembly_sources

        found = assembly_sources(root)
        return {item.replace("\\", "/"): name for name, items in found.items() for item in items}
    known: dict[Path, str] = {}

    def owner(folder: Path) -> str:
        if folder not in known:
            own = sorted(folder.glob("*.csproj"))
            top = folder == root or folder == folder.parent
            known[folder] = own[0].stem if own else "" if top else owner(folder.parent)
        return known[folder]

    return {path: owner((root / path).parent) for path in files}
