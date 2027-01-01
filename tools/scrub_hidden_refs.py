"""The refs a push carries, where each read line comes from, and which repository is read.

Usage: imported by `scrub_hidden.py`.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from pathlib import Path

from scrub_hidden_diff import git
from scrub_hidden_paths import known_paths

# What `git rev-parse --local-env-vars` lists to point git at a repository or a part of one.
REPOSITORY_VARS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_GRAFT_FILE",
    "GIT_SHALLOW_FILE",
    "GIT_PREFIX",
)


def own_repository(environ: MutableMapping[str, str], cwd: Path) -> None:
    """Drop what an outer git exported, so every git call reads the repository of `cwd`.

    An index inside that repository stays: a commit of chosen paths stages into its own.
    """
    index = environ.get("GIT_INDEX_FILE")
    for name in REPOSITORY_VARS:
        environ.pop(name, None)
    if index:
        own = Path(git(cwd, "rev-parse", "--absolute-git-dir").strip()).resolve()
        if (cwd / index).resolve().parent == own:
            environ["GIT_INDEX_FILE"] = str((cwd / index).resolve())


def _holds(root: Path, ref: str, commit: str) -> bool:
    try:
        git(root, "merge-base", "--is-ancestor", commit, ref)
    except ValueError:
        return False
    return True


NAME_PATH = "ref-name"  # what a branch or tag name is read as
REF_PREFIX = re.compile(r"^refs/(?:heads|tags|remotes)/")


class Origins:
    """Where read lines come from. A `commit` is a line's label: an id, a tag name or empty."""

    def __init__(self, root: Path, refs: Sequence[str], checked_out: frozenset[str]) -> None:
        self.root, self.refs, self.checked_out = root, refs, checked_out
        self._known: dict[str, frozenset[str]] = {}
        self._trees: dict[str, frozenset[str]] = {}

    def _tree(self, rev: str) -> frozenset[str]:
        if rev not in self._trees:
            shape = ("ls-tree", "-r", "-z", "--name-only", "--full-tree", rev)
            self._trees[rev] = known_paths(filter(None, git(self.root, *shape).split("\0")))
        return self._trees[rev]

    def known(self, commit: str) -> frozenset[str]:
        """The checkout's paths and those of the commit and of each read ref that holds it."""
        if not commit:
            return self.checked_out
        if commit not in self._known:
            trees = [commit, *(ref for ref in self.refs if _holds(self.root, ref, commit))]
            self._known[commit] = self.checked_out.union(*map(self._tree, trees))
        return self._known[commit]

    def elsewhere(self, commit: str) -> str:
        """The branch or tag that brought a line HEAD does not have; empty for the checkout."""
        if not commit:
            return ""
        tag = git(self.root, "cat-file", "-t", commit).strip() == "tag"
        if not tag and _holds(self.root, "HEAD", commit):
            return ""
        shape = ("for-each-ref", "--format=%(refname:short)")
        kinds = (
            [("tag", "--points-at")] if tag else [("branch", "--contains"), ("tag", "--contains")]
        )
        for kind, how in kinds:
            folder = "refs/heads" if kind == "branch" else "refs/tags"
            names = git(self.root, *shape, how, commit, folder).split()
            if names:
                return f"{kind} {', '.join(names[:3])}"
        return f"commit {commit}"

    def headline(self, commits: Iterable[str]) -> list[str]:
        """One line per branch or tag outside the checkout that holds findings, worst first."""
        each = Counter(commits)
        places: Counter[str] = Counter()
        for commit, number in each.items():
            if place := self.elsewhere(commit):
                places[place] += number
        return [
            f"not the checked-out branch: {place} ({number} finding{'s' if number > 1 else ''})"
            for place, number in places.most_common()
        ]


def carried(
    root: Path, explicit: Sequence[str], environ: Mapping[str, str], stdin: str
) -> tuple[list[str], list[str]]:
    """The refs to read and the names the push publishes.

    Refs: HEAD, the named ones and, for a push under a hook, what the remote may receive.
    """
    refs = pushed_refs(explicit, environ, stdin)
    names = pushed_names(root, explicit, environ, stdin)
    remote = environ.get("PRE_COMMIT_REMOTE_URL") or environ.get("PRE_COMMIT_REMOTE_NAME")
    if remote:
        there = remote_refs(root, remote)
        refs = list(dict.fromkeys([*refs, *unpushed_refs(root, there)]))
        local = git(root, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/tags")
        names += [name for name in local.splitlines() if name not in there]
    return refs, list(dict.fromkeys(REF_PREFIX.sub("", name) for name in names))


def pushed_names(
    root: Path, explicit: Sequence[str], environ: Mapping[str, str], stdin: str
) -> list[str]:
    """The checked-out branch, the named branches and tags, and what a hook is told."""
    names = git(root, "branch", "--show-current").split()
    for ref in explicit:
        names += git(root, "rev-parse", "--symbolic-full-name", ref).split()
    for row in stdin.splitlines():
        fields = row.split()
        if len(fields) == 4 and fields[1].strip("0"):
            names += [fields[0], fields[2]]
    told = (environ.get(f"PRE_COMMIT_{side}_BRANCH") for side in ("LOCAL", "REMOTE"))
    names += [name for name in told if name]
    return [name for name in names if name.startswith("refs/") or name != "HEAD"]


def pushed_refs(explicit: Sequence[str], environ: Mapping[str, str], stdin: str) -> list[str]:
    """HEAD, the named refs, and what a pre-push hook passes on.

    pre-commit passes `PRE_COMMIT_TO_REF`, for the first pushed ref only; git itself writes
    `<local ref> <local id> <remote ref> <remote id>` rows to the hook's input.
    """
    refs = ["HEAD", *explicit]
    refs += [environ["PRE_COMMIT_TO_REF"]] if environ.get("PRE_COMMIT_TO_REF") else []
    for row in stdin.splitlines():
        fields = row.split()
        if len(fields) == 4 and fields[1].strip("0"):  # all zeros: the ref is deleted
            refs.append(fields[1])
    return list(dict.fromkeys(refs))


def remote_refs(root: Path, remote: str) -> dict[str, str]:
    """`{ref: object id}` of everything the remote has."""
    listing = subprocess.run(
        ["git", "-C", str(root), "ls-remote", "--", remote],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if listing.returncode != 0:
        raise ValueError(
            "cannot list what the remote has, so not every pushed ref can be read; check them"
            " with: task scrub:hidden -- --ref REF (one --ref per pushed branch or tag)"
        )
    return dict(row.split("\t")[::-1] for row in listing.stdout.splitlines() if row)


def unpushed_refs(root: Path, listed: dict[str, str]) -> list[str]:
    """Object ids of the local branches and tags that hold something the remote does not have.

    A pre-push hook under pre-commit learns one pushed ref only, so every candidate is read.
    """
    there = set(listed.values())
    shape = "--format=%(objectname) %(objecttype)"
    found = []
    for row in git(root, "for-each-ref", shape, "refs/heads", "refs/tags").splitlines():
        sha, kind = row.split()
        if sha in there:
            continue
        # A tag carries its own message; a branch counts when a commit of it is new there.
        spec = "".join(f"{line}\n" for line in [sha, *(f"^{other}" for other in there)])
        walk = ["rev-list", "--max-count=1", "--ignore-missing", "--stdin"]
        new = (
            kind == "tag"
            or subprocess.run(
                ["git", "-C", str(root), *walk],
                input=spec,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        )
        if new:
            found.append(sha)
    return found
