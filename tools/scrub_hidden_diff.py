"""The lines a branch adds: every commit, the index, the working tree and untracked files.

Usage: imported by `scrub_hidden.py`.
Number 0 is the name of an added or renamed file; number -1 is a file that cannot be read as
text. Commit and tag messages come as `commit-message.md`. Removed lines that the base does
not have count too: they are still pushed.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from scrub_hidden_match import decode

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
BINARY = re.compile(r"^Binary files .* differ$")
RAW = re.compile(r"^:\d{6} (\d{6}) [0-9a-f]+ ([0-9a-f]+) ([A-Z])\d*\t(.+)$")
OBJECT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
COMMIT_TEXT_PATH = "commit-message.md"
COMMIT, BODY_END = "\x01\x02", "\x03"
PATCH = (
    "--raw",
    "--no-abbrev",
    "-p",
    "--unified=0",
    "--no-color",
    "--no-renames",
    "--no-ext-diff",
    "--no-textconv",
    "--src-prefix=a/",
    "--dst-prefix=b/",
)


class Line(NamedTuple):
    path: str
    number: int
    text: str
    commit: str = ""


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "core.quotepath=off", *args], capture_output=True
    )
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"git {args[0]}: {message[-1] if message else 'failed'}")
    return result.stdout.decode("utf-8", "replace")


def listed(root: Path, *args: str) -> list[str]:
    return [name for name in git(root, "ls-files", "-z", *args).split("\0") if name]


def untracked(root: Path) -> list[str]:
    return listed(root, "--others", "--exclude-standard")


def unquote(name: str) -> str:
    """A path as git quotes it when it holds a quote, backslash or control character."""
    if not (len(name) > 1 and name.startswith('"') and name.endswith('"')):
        return name
    raw = name[1:-1].encode("utf-8").decode("unicode_escape")
    return raw.encode("latin-1", "replace").decode("utf-8", "replace")


def content_lines(name: str, data: bytes | None, commit: str = "") -> list[Line]:
    text = None if data is None else decode(data)
    if text is None:
        return [Line(name, -1, name, commit)]
    return [Line(name, number, line, commit) for number, line in enumerate(text.splitlines(), 1)]


def read_file(root: Path, name: str) -> bytes | None:
    try:
        return (root / name).read_bytes()
    except OSError:
        return None


def blob(root: Path, sha: str, name: str) -> bytes | None:
    """The new content of a changed file; an all-zero id means it is only in the working tree."""
    if not sha.strip("0"):
        return read_file(root, name)
    result = subprocess.run(["git", "-C", str(root), "cat-file", "blob", sha], capture_output=True)
    return result.stdout if result.returncode == 0 else None


def _header_path(raw: str, prefix: str) -> str:
    return unquote(raw[4:].rstrip("\t\r")).removeprefix(prefix)


def read_patch(
    root: Path, text: str, commit: str = "", removed: list[Line] | None = None
) -> list[Line]:
    """Names, added lines and binary files of one `git diff --raw -p --unified=0`."""
    lines: list[Line] = []
    changed: dict[str, tuple[str, str]] = {}  # path: (mode, blob id)
    path, old_path, header, number, old, in_hunk = "", "", "", 0, 0, False
    for raw in text.split("\n"):
        if raw.startswith("diff --git "):
            path, header, in_hunk = "", raw, False
        elif match := HUNK.match(raw):
            old, number, in_hunk = int(match[1]), int(match[2]), True
        elif in_hunk:
            if raw.startswith("+"):
                lines.append(Line(path, number, raw[1:].rstrip("\r"), commit))
                number += 1
            elif raw.startswith("-"):
                if removed is not None:
                    removed.append(Line(path, old, raw[1:].rstrip("\r"), commit))
                old += 1
        elif match := RAW.match(raw):
            mode, sha, status, name = match.groups()
            name = unquote(name)
            if status != "D":
                changed[name] = (mode, sha)
            if status in "ACR":
                lines.append(Line(name, 0, name, commit))
        elif raw.startswith("--- "):
            old_path = _header_path(raw, "a/")
        elif raw.startswith("+++ "):
            path = _header_path(raw, "b/")
            path = old_path if path == "/dev/null" else path  # scrub:allow git names no file so
        elif BINARY.match(raw):
            for name, (_mode, sha) in changed.items():
                if header.rstrip('"').endswith(f"b/{name}"):
                    lines += content_lines(name, blob(root, sha, name), commit)
    return lines


def _octopus(root: Path, sha: str, parents: list[str]) -> list[Line]:
    """What a merge of three or more has that none of its parents has."""
    sides = [
        read_patch(root, git(root, "diff", *PATCH, parent, sha, "--"), sha[:9])
        for parent in parents
    ]
    shared = set.intersection(*({line[:3] for line in side} for side in sides))
    return [line for line in sides[0] if line[:3] in shared]


def _message(text: str, commit: str) -> list[Line]:
    return [
        Line(COMMIT_TEXT_PATH, number, line, commit)
        for number, line in enumerate(text.rstrip().splitlines(), 1)
    ]


def tag_lines(root: Path, ref: str) -> tuple[list[Line], str]:
    """An annotated tag's message lines and its tagger; nothing for any other ref."""
    if ref == "HEAD" or git(root, "cat-file", "-t", ref).strip() != "tag":  # unborn HEAD too
        return [], ""
    head, _, message = git(root, "cat-file", "tag", ref).partition("\n\n")
    rows = [row for row in head.splitlines() if row.startswith("tagger ")]
    tagger = rows[0].removeprefix("tagger ").rsplit(" ", 2)[0] if rows else ""
    return _message(message, ref[:9] if OBJECT_ID.fullmatch(ref) else ref), tagger


def _unpublished(root: Path, base: str, removed: list[Line]) -> list[Line]:
    """The removed lines that the base's form of their file does not hold."""
    published: dict[str, set[str]] = {}
    for line in removed:
        if line.path not in published:
            shown = subprocess.run(
                ["git", "-C", str(root), "cat-file", "blob", f"{base}:{line.path}"],
                capture_output=True,
            )
            text = decode(shown.stdout) if shown.returncode == 0 else None
            published[line.path] = set((text or "").splitlines())
    return [line for line in removed if line.text not in published[line.path]]


def history(root: Path, base: str, refs: Sequence[str] = ("HEAD",)) -> list[Line]:
    """Every commit of the refs that the base lacks, newest first, and their tag messages.

    A merge of two counts only for what its resolution changed by hand.
    """
    shape = f"--format={COMMIT}%H%n%P%n%B{BODY_END}"
    merges = "--diff-merges=remerge"
    text = git(root, "log", *PATCH, merges, shape, *refs, f"^{base}", "--")
    lines: list[Line] = []
    removed: list[Line] = []
    for chunk in text.split(COMMIT)[1:]:
        head, _, patch = chunk.partition(BODY_END)
        sha, parents, message = head.split("\n", 2)
        lines += _message(message, sha[:9])
        if len(parents.split()) > 2:
            lines += _octopus(root, sha, parents.split())
        else:
            gone = removed if len(parents.split()) < 2 else None
            lines += read_patch(root, patch, sha[:9], gone)
    for ref in refs:
        lines += tag_lines(root, ref)[0]
    mine = {sha[:9] for sha in git(root, "rev-list", "HEAD", f"^{base}").split()}
    lines.sort(key=lambda line: line.commit not in mine)  # the checkout's copy of a line counts
    return lines + _unpublished(root, base, removed)


def emails(root: Path, base: str, refs: Sequence[str]) -> dict[str, int]:
    """`{address: commits}` of the authors and committers the push carries."""
    text = git(root, "log", "--format=%ae%x09%ce", *refs, f"^{base}", "--")
    found: dict[str, int] = {}
    for row in text.splitlines():
        for address in {part.lower() for part in row.split("\t") if part}:
            found[address] = found.get(address, 0) + 1
    return found


def require_base(root: Path, base: str, refs: Sequence[str]) -> None:
    """ValueError that says what to fetch when the base or a common commit is missing."""
    shallow = git(root, "rev-parse", "--is-shallow-repository").strip() == "true"
    try:
        git(root, "rev-parse", "--verify", "--quiet", base + "^{commit}")
        if shallow:
            for ref in refs:
                git(root, "merge-base", base, ref)
    except ValueError:
        remote, _, branch = base.partition("/")
        what = f"{remote} +refs/heads/{branch}:refs/remotes/{base}" if branch else "origin " + base
        depth = "--unshallow " if shallow else ""
        raise ValueError(
            f"base {base} or its history is missing; run: git fetch {depth}{what}"
        ) from None


def new_file(root: Path, name: str) -> list[Line]:
    return [Line(name, 0, name), *content_lines(name, read_file(root, name))]


def distinct(lines: list[Line]) -> list[Line]:
    """Each text of a path once; the first, which is the most current, keeps the place."""
    seen: dict[tuple[str, int, str], Line] = {}
    for line in lines:
        seen.setdefault((line.path, min(line.number, 1), line.text), line)
    return list(seen.values())


def added_lines(root: Path, base: str, refs: Sequence[str] = ("HEAD",)) -> list[Line]:
    """What `base` does not have yet: working tree, untracked files, index and commits."""
    lines = read_patch(root, git(root, "diff", *PATCH, "--"))
    for name in untracked(root):
        lines += new_file(root, name)
    lines += read_patch(root, git(root, "diff", "--cached", *PATCH, "HEAD", "--"))
    return distinct(lines + history(root, base, refs))


def all_lines(root: Path, base: str | None = None, refs: Sequence[str] = ("HEAD",)) -> list[Line]:
    """Every tracked and untracked file; with a base also the branch history."""
    lines: list[Line] = []
    for name in listed(root) + untracked(root):
        if (root / name).is_file():
            lines += new_file(root, name)
    return distinct(lines + (history(root, base, refs) if base else []))
