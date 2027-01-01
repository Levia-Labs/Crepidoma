"""Read the cells of an .xlsx file without unpacking it, refusing hostile archives and XML.

Usage: from xlsx_read import Workbook
Guards: member count, a cap on the bytes inflated, no member or relationship path outside the
archive, and no DTD or entity declaration in any part, whatever its encoding.
"""

import posixpath
import re
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple
from xml.parsers import expat

MAX_MEMBERS = 10_000
MAX_BYTES = 64 * 1024 * 1024
MAX_COLUMN, MAX_ROW = 16_384, 1_048_576  # worksheet size fixed by the file format
REFERENCE = re.compile(r"([A-Z]{1,3})([1-9]\d{0,6})")


class Sheet(NamedTuple):
    name: str
    part: str
    state: str


def column_number(letters: str) -> int:
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - ord("A") + 1
    return number


def column_name(number: int) -> str:
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def reference(text: str) -> tuple[int, int]:
    """Column and row of a cell reference such as B3."""
    match = REFERENCE.fullmatch(text)
    column, row = (column_number(match[1]), int(match[2])) if match else (0, 0)
    if not 0 < column <= MAX_COLUMN or not 0 < row <= MAX_ROW:
        raise ValueError(f"bad cell reference {text[:20]!r}")
    return column, row


def refuse(*_: object) -> None:
    raise ValueError("refused: a DTD or entity declaration in the workbook XML")


def local(name: str) -> str:
    return name.rsplit(" ", 1)[-1]


class Workbook:
    def __init__(self, path: Path, max_bytes: int = MAX_BYTES):
        self.path, self.left, self.limit = path, max_bytes, max_bytes
        try:
            with zipfile.ZipFile(path) as archive:
                members = archive.infolist()
        except zipfile.BadZipFile as error:
            raise ValueError(f"{path.name} is not an .xlsx file: {error}") from error
        # only these two inflate in bounded steps, so every read is counted before the next
        if any(m.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for m in members):
            raise ValueError("refused: only stored and deflate members are read")
        names = [member.filename for member in members]
        if len(names) > MAX_MEMBERS or len(set(names)) != len(names):
            raise ValueError(f"refused: over {MAX_MEMBERS} or duplicate archive members")
        for name in names:
            if name.startswith("/") or "\\" in name or ":" in name or ".." in name.split("/"):
                raise ValueError(f"refused: archive member path {name[:60]!r}")
        self.names = set(names)
        main = [t for kind, t in self.relations("").values() if kind.endswith("/officeDocument")]
        if not main:
            raise ValueError(f"{path.name} names no workbook part")
        self.sheets, shared = self.contents(main[0])
        self.shared = self.strings(shared) if shared else []

    def parse(self, part: str, start: Callable, end: Callable, text: Callable) -> None:
        """Stream one member through expat, counting every inflated byte."""
        if part not in self.names:
            raise ValueError(f"missing workbook part {part[:60]!r}")
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = refuse
        parser.EntityDeclHandler = refuse
        parser.StartElementHandler = lambda name, attrs: start(local(name), attrs)
        parser.EndElementHandler = lambda name: end(local(name))
        parser.CharacterDataHandler = text
        try:
            with zipfile.ZipFile(self.path) as archive, archive.open(part) as stream:
                while chunk := stream.read(65536):
                    self.left -= len(chunk)
                    if self.left < 0:
                        raise ValueError(
                            f"refused: over {self.limit} bytes inflated; raise --max-bytes"
                        )
                    parser.Parse(chunk, False)
            parser.Parse(b"", True)
        except (expat.ExpatError, zipfile.BadZipFile, zlib.error, EOFError) as error:
            raise ValueError(f"damaged workbook part {part[:60]}: {error}") from error
        except (RuntimeError, NotImplementedError) as error:
            raise ValueError(f"unsupported or encrypted part {part[:60]}: {error}") from error

    def relations(self, part: str) -> dict[str, tuple[str, str]]:
        """Id to (type, resolved member) for the internal relationships of a part."""
        folder, name = posixpath.split(part)
        found: dict[str, tuple[str, str]] = {}

        def start(tag: str, attrs: dict) -> None:
            if tag != "Relationship" or attrs.get("TargetMode") == "External":
                return
            target = attrs.get("Target", "")
            joined = target[1:] if target.startswith("/") else posixpath.join(folder, target)
            member = posixpath.normpath(joined)
            if member.startswith(("..", "/")) or ":" in member or "\\" in member:
                raise ValueError(f"refused: relationship target {target[:60]!r}")
            found[attrs.get("Id", "")] = (attrs.get("Type", ""), member)

        rels = posixpath.join(folder, "_rels", f"{name}.rels")
        self.parse(rels, start, lambda tag: None, lambda data: None)
        return found

    def contents(self, part: str) -> tuple[list[Sheet], str | None]:
        relations = self.relations(part)
        sheets: list[Sheet] = []

        def start(tag: str, attrs: dict) -> None:
            if tag != "sheet":
                return
            key = next((v for k, v in attrs.items() if " " in k and local(k) == "id"), "")
            kind, member = relations.get(key, ("", ""))
            if member not in self.names:
                raise ValueError(f"sheet {attrs.get('name', '?')[:40]!r} has no part in the file")
            cells = member if kind.endswith("/worksheet") else ""
            sheets.append(Sheet(attrs.get("name", ""), cells, attrs.get("state", "visible")))

        self.parse(part, start, lambda tag: None, lambda data: None)
        shared = [m for kind, m in relations.values() if kind.endswith("/sharedStrings")]
        return sheets, shared[0] if shared else None

    def strings(self, part: str) -> list[str]:
        found: list[str] = []
        pieces: list[str] = []
        inside = {"t": False, "rPh": False}

        def start(tag: str, attrs: dict) -> None:
            if tag in inside:
                inside[tag] = True

        def end(tag: str) -> None:
            if tag in inside:
                inside[tag] = False
            if tag == "si":
                found.append("".join(pieces))
                pieces.clear()

        def text(data: str) -> None:
            if inside["t"] and not inside["rPh"]:
                pieces.append(data)

        self.parse(part, start, end, text)
        return found

    def rows(self, sheet: Sheet) -> list[tuple[int, dict[int, str]]]:
        """Row number and {column number: shown value} for every row holding a value."""
        if not sheet.part:
            return []
        found: dict[int, dict[int, str]] = {}
        state = {"row": 0, "column": 0, "type": "n", "tag": "", "phonetic": False, "cached": False}
        value: dict[str, list[str]] = {"v": [], "f": [], "t": []}

        def start(tag: str, attrs: dict) -> None:
            if tag == "row":
                state.update(row=int(attrs.get("r", state["row"] + 1)), column=0)
            elif tag == "c":
                ref = attrs.get("r")
                column = reference(ref)[0] if ref else state["column"] + 1
                state.update(column=column, type=attrs.get("t", "n"), cached=False)
                for pieces in value.values():
                    pieces.clear()
            elif tag == "v":
                state["cached"] = True
            elif tag == "rPh":
                state["phonetic"] = True
            state["tag"] = tag

        def end(tag: str) -> None:
            state["tag"] = ""
            if tag == "rPh":
                state["phonetic"] = False
            if tag != "c":
                return
            raw = "".join(value["v"])
            if state["type"] == "inlineStr":
                shown = "".join(value["t"])
            elif raw and state["type"] == "s":
                index = int(raw)
                if not 0 <= index < len(self.shared):
                    raise ValueError(f"shared string {index} does not exist")
                shown = self.shared[index]
            elif raw and state["type"] == "b":
                shown = "TRUE" if raw == "1" else "FALSE"
            elif raw or (state["type"] == "str" and state["cached"]):
                shown = raw  # a string formula may have computed the empty string
            else:
                shown = "=" + "".join(value["f"]) if value["f"] else ""
            if shown:
                found.setdefault(state["row"], {})[state["column"]] = shown

        def text(data: str) -> None:
            if state["tag"] in value and not state["phonetic"]:
                value[state["tag"]].append(data)

        self.parse(sheet.part, start, end, text)
        return sorted(found.items())
