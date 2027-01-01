"""The refs a push carries: the named ones and, under a pre-push hook, every candidate.

Usage: imported by `scrub_hidden.py`.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

from scrub_hidden_diff import git


def carried(
    root: Path, explicit: Sequence[str], environ: Mapping[str, str], stdin: str
) -> list[str]:
    """HEAD, the named refs and, for a push under a hook, what the remote may receive."""
    refs = pushed_refs(explicit, environ, stdin)
    remote = environ.get("PRE_COMMIT_REMOTE_URL") or environ.get("PRE_COMMIT_REMOTE_NAME")
    if remote:
        refs = list(dict.fromkeys([*refs, *unpushed_refs(root, remote)]))
    return refs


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


def unpushed_refs(root: Path, remote: str) -> list[str]:
    """Object ids of the local branches and tags that hold something `remote` does not have.

    A pre-push hook under pre-commit learns one pushed ref only, so every candidate is read.
    """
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
    there = {row.split("\t")[0] for row in listing.stdout.splitlines() if row}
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
