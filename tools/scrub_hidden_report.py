"""Findings of `scrub_hidden`: their ranking, their short listing and the full report.

Usage: imported by `scrub_hidden.py`.
Names, paths and identifiers list one line per literal; words a source shares list compactly,
one line per distinct word with its count and first place.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import NamedTuple

import scrub_hidden_detect as detect

SHOWN = 60
WORD_KINDS = ("word", "env")  # the only findings a judgement in `.scrub-reviewed` settles
ACCEPT = 'task scrub:hidden -- --accept WORD... --reason "TEXT"'


class Finding(NamedTuple):
    kind: str
    path: str
    line: int
    text: str
    sources: tuple[int, ...] = ()  # files holding the literal, per source
    commit: str = ""
    content: str = ""  # the whole line: an allow is tied to it


def rank(finding: Finding) -> tuple:
    """Names, paths and unreadable files first, then identifiers, then the rarest in sources."""
    order = ("name", "token", "path", "unreadable", *detect.ID_KINDS, *WORD_KINDS)
    kind = order.index(finding.kind) if finding.kind in order else len(order)
    return (sum(finding.sources), kind, finding.path, finding.line, finding.text)


def where(finding: Finding) -> str:
    place = f"{finding.path}:{finding.line}"
    return place + (f"@{finding.commit}" if finding.commit else "")


def render(finding: Finding, repeats: int = 0, width: int | None = SHOWN) -> str:
    text = finding.text if width is None else finding.text[:width]
    hits = " ".join(f"source-{i}={n}" for i, n in enumerate(finding.sources, 1) if n)
    more = f"(+{repeats} more)" if repeats else ""
    return " ".join(part for part in (finding.kind, where(finding), text, hits, more) if part)


def _groups(findings: list[Finding]) -> list[list[Finding]]:
    """The findings of one kind and literal together, best-ranked group first."""
    groups: dict[tuple[str, str], list[Finding]] = {}
    for finding in sorted(findings, key=rank):
        groups.setdefault((finding.kind, finding.text), []).append(finding)
    return list(groups.values())


def _hidden(findings: list[Finding], groups: list, top: int) -> str:
    """How many findings have no line of their own, and how to see them; empty for none."""
    hidden = len(findings) - min(len(groups), top)
    return f" ({hidden} not shown; --report FILE for all)" if hidden else ""


def summary(findings: list[Finding], top: int) -> list[str]:
    """One line per distinct literal, then a count line; nothing for no findings."""
    if not findings:
        return []
    groups = _groups(findings)
    shown = [render(group[0], len(group) - 1) for group in groups[:top]]
    total = f"findings: {len(findings)} in {len(groups)} literals"
    return [*shown, total + _hidden(findings, groups, top)]


def compact(group: list[Finding], kind: str) -> str:
    return f"{kind} {group[0].text[:SHOWN]} x{len(group)} {where(group[0])}"


def word_lines(findings: list[Finding], top: int) -> list[str]:
    if not findings:
        return []
    groups = _groups(findings)
    shown = [compact(group, group[0].kind) for group in groups[:top]]
    total = f"words: {len(groups)} unjudged" + _hidden(findings, groups, top)
    return [*shown, f"{total}; accept: {ACCEPT}"]


def name_review_lines(findings: list[Finding], top: int) -> list[str]:
    groups = _groups(findings)
    shown = [compact(group, "review-name") for group in groups[:top]]
    left = _hidden(findings, groups, top)
    return [*shown, f"review-name:{left}"] if left else shown


def write_report(path: Path | None, rows: list[tuple[str, list[Finding]]]) -> Path:
    """All findings under their prefix; a temporary file when no path was given."""
    if path is None:
        handle, name = tempfile.mkstemp(prefix="scrub-review-", suffix=".txt")
        os.close(handle)
        path = Path(name)
    text = "".join(
        f"{prefix}{render(finding, width=None)}\n"
        for prefix, findings in rows
        for finding in sorted(findings, key=rank)
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path
