"""Check one starter input for the place it is written to.

Usage: from template_inputs import KINDS, check

Every accepted value is safe inside a double-quoted JSON, TOML, YAML or C# string and inside
HTML or Markdown text, so rendering never needs to escape.
"""

from __future__ import annotations

import re
import unicodedata

CSHARP_KEYWORDS = frozenset(
    """abstract as base bool break byte case catch char checked class const continue decimal
    default delegate do double else enum event explicit extern false finally fixed float for
    foreach goto if implicit in int interface internal is lock long namespace new null object
    operator out override params private protected public readonly ref return sbyte sealed short
    sizeof stackalloc static string struct switch this throw true try typeof uint ulong unchecked
    unsafe ushort using virtual void volatile while""".split()  # noqa: SIM905
)
# Device names Windows refuses as file names; a namespace becomes part of .asmdef file names.
WINDOWS_DEVICES = frozenset(
    ["con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))]
)
TITLE_PUNCTUATION = frozenset(" .,'-_()")


def _matches(pattern: str, limit: int = 214):
    return lambda value: len(value) <= limit and re.fullmatch(pattern, value, re.ASCII) is not None


def _title(value: str) -> bool:
    return (
        0 < len(value) <= 60
        and value[0].isalnum()
        and value == value.strip()
        and all(char.isalnum() or char in TITLE_PUNCTUATION for char in value)
    )


def _npm(value: str) -> bool:
    part = r"[a-z0-9~][a-z0-9._~-]*"
    return _matches(rf"(@{part}/)?{part}")(value) and value not in ("node_modules", "favicon.ico")


def _namespace(value: str) -> bool:
    """Refuses only what cannot work; scripts use global:: names, so type names are free."""
    for part in value.split("."):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part):
            raise ValueError(f"{part!r} is not a C# identifier")
        if part in CSHARP_KEYWORDS:
            raise ValueError(f"{part!r} is a C# keyword, which cannot be a plain name")
        if part.lower() in WINDOWS_DEVICES:
            raise ValueError(f"{part!r} is a Windows device name, which no file can carry")
    return len(value) <= 100


# Unprivileged ports only: a starter never asks for root.
def _port(value: str) -> bool:
    return _matches(r"[1-9][0-9]{3,4}")(value) and 1024 <= int(value) <= 65535


KINDS = {
    "title": (
        _title,
        "1-60 letters, digits, spaces or . , ' - _ ( ), starting with one of the two",
    ),
    "slug": (_matches(r"[a-z][a-z0-9-]*", 60), "lower-case letters, digits and hyphens"),
    "npm-name": (_npm, "a lower-case npm package name"),
    "package-id": (
        _matches(r"[a-z]{2,}(\.[a-z0-9][a-z0-9_-]*){2,}"),
        "a reverse-domain package id: lower case, at least three parts",
    ),
    "namespace": (_namespace, "a C# namespace: identifiers joined by dots, no keywords"),
    "port": (_port, "a port from 1024 to 65535"),
    "unity-editor": (_matches(r"\d{4}\.\d+\.\d+[abfp]\d+"), "a full editor version, YYYY.N.NfN"),
    "unity-minor": (_matches(r"\d{4}\.\d+"), "a Unity release, YYYY.N"),
}


def check(kind: str, value: str) -> str:
    """Return the value in NFC form; ValueError says what this kind needs."""
    if kind not in KINDS:
        raise ValueError(f"unknown input kind {kind!r}")
    accepts, hint = KINDS[kind]
    clean = unicodedata.normalize("NFC", value)
    if not accepts(clean):
        raise ValueError(f"needs {hint}")
    return clean
