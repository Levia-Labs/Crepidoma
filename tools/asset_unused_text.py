"""What text files say about other files: `#include` targets and paths written in `.cs`.

Usage: imported by ``asset_unused``; not run on its own.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path, PurePosixPath

import asset_index as ai
import asset_shader_scan as scan

# The preprocessor's own directive, and Unity's variant of it.
INCLUDE = r'#[ \t]*include(_with_pragmas)?[ \t]*["<][^">]+[">]'
TARGET = re.compile(r'["<]([^">]+)')
LEADING = re.compile(r"^(?:\.{0,2}/)+")


def literals(root: Path) -> set[str]:
    """Every ``.cs`` string literal as a '/' separated path without a leading part, casefolded."""
    found = set()
    for _, line in ai.grep(root, ["-F", "-e", '"'], scan.specs(".cs")):
        # Any two neighbouring quotes count, so a stray '"' cannot shift a literal out of sight.
        for text in line.rstrip("\r").split('"')[1:-1]:
            text = LEADING.sub("", text.replace("\\\\", "/").replace("\\", "/"))
            if text:
                found.add(text.casefold())
    return found


def endings(path: str) -> set[str]:
    """The path and each ending of two or more parts, with and without the extension."""
    parts = path.casefold().split("/")
    found = {"/".join(parts[i:]) for i in range(len(parts) - 1)}
    return found | {str(PurePosixPath(p).with_suffix("")) for p in found}


def includes(root: Path) -> tuple[set[str], set[str]]:
    """(the paths ``#include`` lines resolve to, the targets as written), casefolded.

    A target is relative to the file naming it or to the project; one that resolves to neither may
    still be found through an include path, so its ending is kept as well.
    """
    resolved, written = set(), set()
    for path, line in ai.grep(root, ["-o", "-E", INCLUDE], scan.specs()):
        target = TARGET.search(line).group(1).replace("\\", "/")
        beside = posixpath.join(posixpath.dirname(path), target)
        resolved |= {posixpath.normpath(p).casefold() for p in (beside, target)}
        written.add(LEADING.sub("", posixpath.normpath(target)).casefold())
    return resolved, written
