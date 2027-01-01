"""Find git checkouts under a folder and describe them as entries of the repo list.

Usage: from repos_scan import new_entries
"""

import os
from pathlib import Path

from repos_git import GitError, git, is_checkout
from repos_list import Repo, portable, strip_credentials, url_problem


def checkouts(root: Path, depth: int) -> list[Path]:
    """Checkouts up to `depth` folders below root; none nested, no links or dot folders."""
    if is_checkout(root):
        return [root]
    if depth <= 0:
        return []
    try:
        with os.scandir(root) as entries:
            folders = sorted(
                entry.path
                for entry in entries
                if entry.is_dir(follow_symlinks=False)
                and not entry.is_junction()
                and not entry.name.startswith(".")
            )
    except OSError:
        return []
    return [found for folder in folders for found in checkouts(Path(folder), depth - 1)]


def remote_url(path: Path) -> str:
    """The URL of `origin`, else of the first remote, without credentials."""
    try:
        remotes = git(path, "remote").split()
        if not remotes:
            return ""
        name = "origin" if "origin" in remotes else remotes[0]
        url = strip_credentials(git(path, "config", "--get", f"remote.{name}.url").strip())
    except GitError:
        return ""
    return "" if url_problem(url) else url


def new_entries(root: Path, depth: int, listed: list[Repo]) -> tuple[list[dict], int]:
    """(entries to add, checkouts already listed)."""
    known = {repo.path.resolve() for repo in listed if repo.path.is_absolute()}
    added, present = [], 0
    for path in checkouts(root.resolve(), depth):
        if path.resolve() in known:
            present += 1
            continue
        url = remote_url(path)
        added.append({"path": portable(path), **({"url": url} if url else {})})
    return added, present
