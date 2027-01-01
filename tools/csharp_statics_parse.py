"""Read C# text into the types it declares: their static members, static methods and reset hooks.

Usage: imported by csharp_statics.py; no command line of its own.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

import csharp_source as cs
from csharp_parse import close, split_names

TOKENS = re.compile(r"=>|==|!=|<=|>=|=|[{}()\[\];]")
TYPE_HEAD = re.compile(
    r"(?:(?:public|private|protected|internal|new|unsafe|sealed|abstract|static|partial|readonly|ref)\s+)*"
    r"(?P<kind>namespace|class|struct|interface|record(?:\s+(?:class|struct))?|enum)\s+(?P<name>[\w.]+)"
)
MODIFIERS = re.compile(
    r"(?:(?:public|private|protected|internal|new|unsafe|volatile|required|readonly|static|const|extern|"
    r"virtual|override|abstract|sealed|async|partial|event)\b\s*)*"
)
COLLECTION = re.compile(
    r"\b(?:List|Dictionary|HashSet|Queue|Stack|SortedList|SortedDictionary|LinkedList|SortedSet|"
    r"ConcurrentQueue|ConcurrentDictionary|ConcurrentBag)<|\[[,\s]*\]"
)
LOAD_TYPED = "RuntimeInitializeOnLoadMethod"  # Unity attribute whose argument says when it runs


@dataclass
class Static:
    name: str
    path: str
    line: int
    type: str
    instance: bool  # a `readonly` reference made with `new`: state only if the type is mutable
    mark: str = ""  # reason after the lifetime marker
    init: str = "default"


@dataclass
class TypeInfo:
    key: str  # Namespace.Outer+Inner
    name: str
    statics: list[Static] = field(default_factory=list)
    methods: dict[str, list[str]] = field(default_factory=dict)
    hooks: list[str] = field(default_factory=list)


def segments(code: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """The members between two offsets: each ends at its `;` or the brace closing its body."""
    depth, statement, first = 0, False, start
    for token in TOKENS.finditer(code, start, end):
        text = token.group(0)
        if text in "{([":
            depth += 1
        elif text in "})]":
            depth -= 1
            if depth or text != "}" or statement:
                continue
            if code[token.end() : end].lstrip().startswith("="):
                continue
            yield first, token.end()
            first = token.end()
        elif depth == 0 and text in ("=", "=>"):
            statement = True
        elif depth == 0 and text == ";":
            yield first, token.end()
            first, statement = token.end(), False


def attributes(code: str, at: int, end: int) -> tuple[list[str], int]:
    """Leading `[...]` groups of a member and where its declaration starts."""
    found = []
    while True:
        while at < end and code[at].isspace():
            at += 1
        if at >= end or code[at] != "[":
            return found, at
        stop = close(code, at)
        found.append(code[at + 1 : stop - 1])
        at = stop


def is_hook(attrs: list[str], name: str, options: dict) -> bool:
    if name in options["reset_methods"]:
        return True
    load_types = options["reset_load_types"]
    for text in attrs:
        for wanted in options["reset_attributes"]:
            if not re.search(rf"(?<!\w){re.escape(wanted)}(?:Attribute)?(?!\w)", text):
                continue
            if wanted != LOAD_TYPED or not load_types or any(t in text for t in load_types):
                return True
    return False


def after_type(code: str, at: int) -> int:
    """Offset just past the type at `at`; tuples, generics, arrays and pointers included."""
    if code[at : at + 1] == "(":
        at = close(code, at)
    else:
        at = re.compile(r"[\w.:]*").match(code, at).end()
        gap = re.compile(r"\s*").match(code, at).end()
        if code[gap : gap + 1] == "<":
            at = close(code, gap)
    return re.compile(r"(?:\s*\[[,\s]*\]|\s*[?*])*(?:\.\w+)*").match(code, at).end()


class Reader:
    """One file. `mask` keeps offsets, so a position in the code is the same one in the source."""

    def __init__(self, source: str, path: str, options: dict) -> None:
        self.source, self.path, self.options = source, path, options
        self.raw = source.split("\n")
        self.code = cs.mask(source)
        self.types: list[TypeInfo] = []

    def read(self) -> list[TypeInfo]:
        self.body(0, len(self.code), "", [])
        return self.types

    def body(self, start: int, end: int, namespace: str, outer: list[TypeInfo]) -> None:
        for first, last in segments(self.code, start, end):
            attrs, at = attributes(self.code, first, last)
            head = TYPE_HEAD.match(self.code, at, last)
            if not head:
                if outer:
                    self.member(at, last, attrs, outer[-1])
                continue
            brace = self.code.find("{", head.end(), last)
            kind, name = head["kind"], head["name"]
            if kind == "namespace":
                if brace < 0:
                    namespace = name  # file-scoped: holds for the rest of the file
                else:
                    self.body(brace + 1, last - 1, f"{namespace}.{name}".strip("."), outer)
                continue
            if brace < 0 or kind == "enum":
                continue
            nested = f"{outer[-1].key}+{name}" if outer else f"{namespace}.{name}".strip(".")
            info = TypeInfo(nested, name)
            self.types.append(info)
            self.body(brace + 1, last - 1, namespace, [*outer, info])

    def line_of(self, at: int) -> int:
        return self.source.count("\n", 0, at) + 1

    def mark(self, line: int, last_line: int) -> str:
        """The lifetime reason on the member's own lines or the comment just above it."""
        marker = self.options["lifetime_marker"]
        above = self.raw[line - 2].strip() if line > 1 else ""
        for text in [*self.raw[line - 1 : last_line], above if above.startswith("//") else ""]:
            if marker and marker in text:
                return text.split(marker, 1)[1].strip() or "marked"
        return ""

    def member(self, at: int, end: int, attrs: list[str], owner: TypeInfo) -> None:
        mods = MODIFIERS.match(self.code, at, end)
        words = mods.group(0).split()
        if "static" not in words or "const" in words:
            return
        start = mods.end()
        stop = after_type(self.code, start)
        kind = " ".join(self.code[start:stop].split())
        named = re.compile(r"\s*([\w.]+)\s*(=>|[(<{=;,])").match(self.code, stop, end)
        if not kind or not named or named[1] == "operator" or kind in ("implicit", "explicit"):
            return
        name, tail = named[1].rsplit(".", 1)[-1], named[2]
        if tail in ("(", "<"):
            text = self.code[named.start(2) : end]
            owner.methods.setdefault(name, []).append(text)
            if is_hook(attrs, name, self.options):
                owner.hooks.append(text)
            return
        readonly, names, value = "readonly" in words, [name], named.start(2)
        if tail == "=>":
            return
        if tail == "{":
            value = close(self.code, named.start(2))
            accessors = self.code[named.start(2) : value]
            if not re.search(r"\b(?:get|set|init)\s*;", accessors):
                return  # explicit accessors: the state lives in a field that is read on its own
            readonly = not re.search(r"\bset\s*;", accessors)
        rest = self.code[value:end]
        assigned = re.match(r"\s*=(?![=>])\s*", rest)
        instance = False
        if "event" not in words and readonly and not COLLECTION.search(kind):
            instance = bool(assigned and re.match(r"new\b", rest[assigned.end() :]))
            if not instance:
                return
        init = "default"
        if assigned:
            init = " ".join(self.source[value + assigned.end() : end].split()).rstrip(";").strip()
        if tail != "{":
            names += split_names(rest)
        line = self.line_of(at)
        mark = self.mark(line, self.line_of(end - 1))
        owner.statics += [Static(n, self.path, line, kind, instance, mark, init) for n in names]
