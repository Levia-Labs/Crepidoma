"""What turns a finding into `allowed` or `accepted`: allow markers and judged words.

Usage: imported by `scrub_hidden.py`.
`scrub:allow <reason>` covers the line that carries it, and a committed line whose later form
is that same line with the marker appended. In `.scrub-allowlist`,
`file:<path> scrub:allow <reason>` covers a file's name or unreadable content and
`file:<path> literal:<text> scrub:allow <reason>` one literal in one file.
`.scrub-reviewed` is local and gitignored: one `<word> <reason>` per line.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import scrub_check
import scrub_hidden_detect as detect
import scrub_hidden_diff as diff
import scrub_hidden_paths as paths
from scrub_hidden_report import Finding

REASON = re.compile(scrub_check.ALLOW_MARKER + r"[: \t]+[\"'(]?\w{2}")
# All that may follow a line for its marked form to be the same line.
APPENDED = re.compile(r"\s*(?:#|//|/\*|<!--|--|;|\{/\*)?\s*" + REASON.pattern)
ENTRY = re.compile(
    r"^file:(?P<path>.+?)(?:\s+literal:(?P<literal>.+?))?\s*(?:#|<!--)?\s*(?=scrub:allow)"
)
REVIEWED = ".scrub-reviewed"


def entries(root: Path) -> tuple[frozenset[str], frozenset[tuple[str, str]]]:
    """Allowed files, and allowed `(path, literal)` pairs, of `.scrub-allowlist`."""
    listing = root / ".scrub-allowlist"
    files, literals = set(), set()
    if listing.exists():
        for line in listing.read_text(encoding="utf-8").splitlines():
            match = ENTRY.match(line) if REASON.search(line) else None
            if match and match["literal"]:
                literals.add((match["path"], match["literal"]))
            elif match:
                files.add(match["path"])
    return frozenset(files), frozenset(literals)


def addresses(root: Path) -> frozenset[str]:
    """E-mail addresses the repo lists as its own; empty when it keeps no list."""
    listed = scrub_check.load_allowlist(root / ".scrub-allowlist")
    return frozenset(a for a in listed if "@" in a and not a.startswith("file:"))


def allowed_spots(lines: list[diff.Line], files: frozenset[str]) -> set[tuple]:
    """`(path, number, commit, content)` of every line an allow covers."""
    marked: dict[str, list[str]] = {}
    for line in lines:
        if REASON.search(line.text):
            marked.setdefault(line.path, []).append(line.text)
    spots = set()
    for line in lines:
        bare = line.text.rstrip()
        if line.number <= 0:
            covered = line.path in files
        elif REASON.search(line.text):
            covered = True
        else:  # only history may lean on a later form: a staged line carries its own marker
            covered = bool(line.commit and bare) and any(
                text.startswith(bare) and APPENDED.match(text[len(bare) :])
                for text in marked.get(line.path, ())
            )
        if covered:
            spots.add((line.path, max(line.number, 0), line.commit, line.text))
    return spots


def split(
    found: list[Finding], lines: list[diff.Line], root: Path
) -> tuple[list[Finding], list[Finding]]:
    """The findings that stand, and the allowed ones."""
    files, literals = entries(root)
    spots = allowed_spots(lines, files)
    stand, allowed = [], []
    for finding in found:
        spot = (finding.path, finding.line, finding.commit, finding.content)
        covered = spot in spots or (finding.path, finding.text) in literals
        (allowed if covered else stand).append(finding)
    return stand, allowed


def reviewed(root: Path) -> frozenset[str]:
    """Judged words, case folded; a line without a reason judges nothing."""
    listing = root / REVIEWED
    if not listing.exists():
        return frozenset()
    rows = (line.split(None, 1) for line in listing.read_text(encoding="utf-8").splitlines())
    return frozenset(
        row[0].casefold() for row in rows if len(row) == 2 and not row[0].startswith("#")
    )


def refusal(word: str) -> str | None:
    """Why no judgement can hold for this text; None for a plain word."""
    if not word or any(char.isspace() for char in word) or word.startswith("#"):
        return "not one word"
    if detect.GUID.search(word) or detect.HEX.search(word):
        return "a GUID or hex id"
    if scrub_check.RULES["email"].search(word):
        return "an e-mail address"
    if paths.absolute_paths(word):
        return "an absolute path"
    for kind, text in detect.literals(word):
        if detect.is_identifier(kind, text):
            return f"an identifier ({kind})"
    return None


def accept(root: Path, words: list[str], reason: str) -> int:
    """Add the words to `.scrub-reviewed`; ValueError unless git ignores that file."""
    ignored = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "-q", REVIEWED], capture_output=True
    )
    if ignored.returncode != 0:
        raise ValueError(f"{REVIEWED} is not ignored by git; add it to .gitignore first")
    known = reviewed(root)
    new = [word for word in dict.fromkeys(words) if word.casefold() not in known]
    listing = root / REVIEWED
    before = listing.read_text(encoding="utf-8") if listing.exists() else ""
    if before and not before.endswith("\n"):
        before += "\n"
    text = before + "".join(f"{word} {reason}\n" for word in new)
    listing.write_text(text, encoding="utf-8", newline="\n")
    return len(new)
