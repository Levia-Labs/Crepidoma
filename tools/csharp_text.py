"""One way to turn a source or asset file into text, and one spelling per C# identifier.

Usage: imported by the csharp_*.py tools; no command line of its own.
"""

from __future__ import annotations

import codecs
import re

MARKS = (  # UTF-32 first: its little-endian mark begins like the UTF-16 one
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)
# C# reserved words (the language specification): a name only when written with `@`.
RESERVED = set(
    [
        "abstract",
        "as",
        "base",
        "bool",
        "break",
        "byte",
        "case",
        "catch",
        "char",
        "checked",
        "class",
        "const",
        "continue",
        "decimal",
        "default",
        "delegate",
        "do",
        "double",
        "else",
        "enum",
        "event",
        "explicit",
        "extern",
        "false",
        "finally",
        "fixed",
        "float",
        "for",
        "foreach",
        "goto",
        "if",
        "implicit",
        "in",
        "int",
        "interface",
        "internal",
        "is",
        "lock",
        "long",
        "namespace",
        "new",
        "null",
        "object",
        "operator",
        "out",
        "override",
        "params",
        "private",
        "protected",
        "public",
        "readonly",
        "ref",
        "return",
        "sbyte",
        "sealed",
        "short",
        "sizeof",
        "stackalloc",
        "static",
        "string",
        "struct",
        "switch",
        "this",
        "throw",
        "true",
        "try",
        "typeof",
        "uint",
        "ulong",
        "unchecked",
        "unsafe",
        "ushort",
        "using",
        "virtual",
        "void",
        "volatile",
        "while",
    ]
)
KEPT = "\u01c2"  # a letter no source uses: stands for `@` before a reserved word
ESCAPE = re.compile(r"(?<!\\)\\(?:u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8}))")
AT = re.compile(r"(?<![\w@])@([^\W\d]\w*)")


def _wide(data: bytes) -> str:
    """The UTF-16 flavour of text without a mark, judged by where its zero bytes are."""
    sample = data[:4096]
    half = len(sample) // 2
    low, high = sample[1::2].count(0), sample[::2].count(0)
    if low > half * 0.3 and high < half * 0.05:
        return "utf-16-le"
    return "utf-16-be" if high > half * 0.3 and low < half * 0.05 else ""


def decode(data: bytes) -> tuple[str, str]:
    """(text, "") or (the best reading, why it cannot be trusted): binary or undecodable."""
    encoding = next((name for mark, name in MARKS if data.startswith(mark)), "")
    if not encoding and b"\0" in data[:4096]:
        encoding = _wide(data)
    try:
        text, problem = data.decode(encoding or "utf-8"), ""
    except UnicodeDecodeError:
        text, problem = data.decode(encoding or "utf-8", errors="replace"), "undecodable"
    if "\0" in text:
        problem = "binary"
    return text.replace("\r\n", "\n").replace("\r", "\n"), problem


def _escaped(match: re.Match[str]) -> str:
    code = int(match[1] or match[2], 16)
    char = chr(code) if code <= 0x10FFFF else ""
    return char if f"a{char}".isidentifier() else match[0]  # never a quote or a bracket


def normalise(text: str) -> str:
    """Identifiers spelled one way: unicode escapes resolved, `@` dropped unless it is needed."""
    if "\\" in text:
        text = ESCAPE.sub(_escaped, text)
    if "@" in text:
        text = AT.sub(lambda m: (KEPT if m[1] in RESERVED else "") + m[1], text)
    return text


def display(name: str) -> str:
    return name.replace(KEPT, "@")
