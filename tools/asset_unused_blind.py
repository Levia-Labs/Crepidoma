"""Referrers no search reads: what a project declares about them, and what their bytes still show.

Usage: imported by ``asset_unused``; not run on its own.

``no_references`` names endings (``.bin``) or globs and folders of files that hold no reference to
an asset. Declared or not, each unread file is searched as bytes for asset GUIDs written as text
and for asset names, in ASCII or UTF-8 and in UTF-16.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath

import asset_common as ac
import asset_index as ai

CHUNK = 1 << 23  # bytes read at a time; even, so that UTF-16 stays aligned
OVERLAP = 1024  # carried into the next chunk: longer than any name or GUID in UTF-16
KINDS_SHOWN = 8
SUGGESTED = 6
NO_ENDING = "(no ending)"
ID_RE = re.compile(r"(?=([0-9a-f]{32}))")


def _covers(pattern: str, path: str) -> bool:
    if pattern.startswith(".") and not set(pattern) & set("/*?["):
        return path.lower().endswith(pattern.lower())
    return ac.excluded(path, (pattern,))


def declared(patterns: tuple[str, ...]) -> Callable[[str], bool]:
    """Whether a file is declared free of references."""
    return lambda path: any(_covers(p, path) for p in patterns)


def summary(patterns: tuple[str, ...], unread: list[str], files: list[str]) -> list[str]:
    """What the result rests on: each declared pattern and the unread files it set aside."""
    if not patterns:
        return []
    counts = ", ".join(f"{p} ({sum(_covers(p, f) for f in unread)} files)" for p in patterns)
    lines = [f"declared free of references: {counts}"]
    if idle := [p for p in patterns if not any(_covers(p, f) for f in files)]:
        lines.append(f"warn: no_references matches no file: {', '.join(idle)}")
    return lines


def tail(blocking: list[str]) -> list[str]:
    """The unread kinds, largest first, and the setting for those that hold no reference."""
    if not blocking:
        return []
    counts = Counter(PurePosixPath(p).suffix.lower() or NO_ENDING for p in blocking)
    ranked = sorted(counts.items(), key=lambda c: (-c[1], c[0]))
    shown = ", ".join(f"{kind} {count}" for kind, count in ranked[:KINDS_SHOWN])
    more = f", +{len(ranked) - KINDS_SHOWN} more" if len(ranked) > KINDS_SHOWN else ""
    # A binary serialized asset does hold references: it is never offered.
    endings = [k for k, _ in ranked if k != NO_ENDING and k not in ai.SERIALIZED][:SUGGESTED]
    if endings:
        value = json.dumps(endings, ensure_ascii=False)
        advice = (
            f"if they hold no references: [asset] no_references = {value}"
            f" or --no-references {endings[0]}"
        )
    else:
        advice = "Force Text serialization makes binary serialized assets readable"
    return [f"unreadable by kind: {shown}{more}", advice]


def _trie(words: set[str]) -> str:
    """One expression matching the longest of the words that starts at a position."""
    tree: dict = {}
    for word in words:
        node = tree
        for char in word:
            node = node.setdefault(char, {})
        node[""] = {}

    def build(node: dict) -> str:
        # A run without a branch is written in a loop: only branches nest.
        plain = ""
        while len(node) == 1 and "" not in node:
            ((char, node),) = node.items()
            plain += re.escape(char)
        branches = [re.escape(c) + build(n) for c, n in sorted(node.items()) if c]
        if not branches:
            return plain
        body = f"(?:{'|'.join(branches)})"
        return f"{plain}{body}?" if "" in node else f"{plain}{body}"

    return build(tree)


def _finder(words: set[str], before: str) -> re.Pattern | None:
    if not words:
        return None
    first = "".join(sorted(re.escape(c) for c in {w[0] for w in words}))
    return re.compile(f"{before}(?=[{first}])(?=({_trie(words)}))")


def _texts(path: Path) -> Iterator[str]:
    """The bytes read as UTF-8 and as UTF-16 at either alignment, in lower case."""
    with path.open("rb") as handle:
        carried = b""
        while block := handle.read(CHUNK):
            data = carried + block
            yield data.decode("utf-8", "replace").lower()
            yield data.decode("utf-16-le", "replace").lower()
            yield data[1:].decode("utf-16-le", "replace").lower()
            carried = data[-OVERLAP:]


def _alone(text: str, at: int) -> bool:
    return not 0 <= at < len(text) or not text[at].isalnum()


def hits(root: Path, files: list[str], guids: dict[str, str | None]) -> set[str]:
    """The assets (path -> GUID) whose GUID or name stands in the bytes of another of the files.

    A file name counts wherever it stands; a name without its ending only between other signs.
    """
    ids: dict[str, set[str]] = defaultdict(set)
    names: dict[str, set[str]] = defaultdict(set)
    stems: dict[str, set[str]] = defaultdict(set)
    for path, guid in guids.items():
        if guid:
            ids[guid].add(path)
        names[PurePosixPath(path).name.lower()].add(path)
        stems[PurePosixPath(path).stem.lower()].add(path)
    if not files or not guids:
        return set()
    find_name = _finder(set(names), "")
    find_stem = _finder(set(stems), r"(?<![^\W_])")
    found: set[str] = set()
    for file in files:
        own: set[str] = set()
        try:
            for text in _texts(root / file):
                for match in ID_RE.finditer(text):
                    own |= ids.get(match.group(1), set())
                for match in find_name.finditer(text):
                    longest = match.group(1)
                    for end in range(1, len(longest) + 1):
                        own |= names.get(longest[:end], set())
                for match in find_stem.finditer(text):
                    longest, start = match.group(1), match.start(1)
                    for end in range(1, len(longest) + 1):
                        if longest[:end] in stems and _alone(text, start + end):
                            own |= stems[longest[:end]]
        except OSError:
            continue
        found |= own - {file}  # a file often records its own name
    return found
