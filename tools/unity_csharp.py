"""The test fixtures a C# source declares, read without a compiler.

Usage:
    imported by unity_filter.py; it has no command line of its own.

Names are the ones NUnit gives: dotted namespaces, `+` between nested classes.
"""

from __future__ import annotations

import re

# Comments and literals, longest opening first, so that no brace or keyword inside one counts.
NOISE = re.compile(
    r'//[^\n]*|/\*.*?\*/|"{3,}.*?"{3,}|(?:\$@|@\$|@)"(?:[^"]|"")*"'
    r'|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])+\'|^[ \t]*#[^\n]*',
    re.S | re.M,
)
# NUnit's and the Unity Test Framework's attributes, alone or in a list.
ATTRIBUTE = (
    r"(?<=[\[,])\s*(?:Test|UnityTest|TestCase|TestCaseSource|TestFixture|Theory)\b(?=\s*[\](,])"
)
TOKEN = re.compile(
    r"\bnamespace\s+(?P<space>[\w.]+)(?P<scoped>\s*;)?"
    r"|\bclass\s+(?!where\b)(?P<name>\w+)(?P<generic>\s*<)?"
    rf"|(?P<attribute>{ATTRIBUTE})"
    r"|(?P<open>\{)|(?P<close>\})|(?P<end>;)"
)


def clean(text: str) -> str:
    return NOISE.sub(lambda m: "" if m[0].startswith(("/", "#", " ", "\t")) else '""', text)


def has_tests(text: str) -> bool:
    return re.search(ATTRIBUTE, clean(text)) is not None


def declared(text: str) -> list[dict]:
    """Every class with its full name, visibility and whether it carries a test attribute."""
    source = clean(text)
    classes: list[dict] = []
    stack: list[tuple[str, str] | dict | None] = []
    scoped = ""
    upcoming: tuple[str, str] | dict | None = None
    marked = False
    boundary = 0

    def enclosing() -> dict | None:
        return next((item for item in reversed(stack) if isinstance(item, dict)), None)

    for match in TOKEN.finditer(source):
        if match["space"]:
            if match["scoped"]:
                scoped, boundary = match["space"] + ".", match.end()
            else:
                upcoming = ("space", match["space"])
        elif match["name"]:
            header = source[boundary : match.start()]
            spaces = "".join(f"{item[1]}." for item in stack if isinstance(item, tuple))
            outers = "".join(f"{item['name']}+" for item in stack if isinstance(item, dict))
            upcoming = {
                "name": match["name"],
                "full": f"{scoped}{spaces}{outers}{match['name']}",
                "public": re.search(r"\bpublic\b", header) is not None,
                "concrete": not match["generic"]
                and re.search(r"\b(?:abstract|static)\b", header) is None,
                "tests": False,
            }
            classes.append(upcoming)
        elif match["attribute"]:
            marked = True
        else:
            if match["open"] and isinstance(upcoming, dict):
                upcoming["tests"] = marked
                stack.append(upcoming)
            else:
                # An attribute that ends in a member belongs to the class around the member.
                if marked and (owner := enclosing()):
                    owner["tests"] = True
                if match["open"]:
                    stack.append(upcoming)
                elif match["close"] and stack:
                    stack.pop()
            upcoming, marked, boundary = None, False, match.end()
    return classes


def fixtures(text: str, pattern: str) -> list[str]:
    """Concrete classes matching the pattern: the public ones and any that carry tests."""
    return [
        item["full"]
        for item in declared(text)
        if item["concrete"]
        and (item["public"] or item["tests"])
        and re.fullmatch(pattern, item["name"])
    ]
