"""Git work on one listed repo: status, clone, fast-forward pull. Nothing here deletes or rewrites.

Usage: from repos_git import status, clone, pull
"""

import os
import re
import secrets
import subprocess
from dataclasses import dataclass
from pathlib import Path

from repos_list import Repo

TIMEOUT = 600
CLONING = "crepidoma-clone"
DROPPED_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR")
FETCH = ("fetch", "--quiet", "--no-prune", "--no-prune-tags", "--no-recurse-submodules")


class GitError(RuntimeError):
    pass


@dataclass
class Status:
    branch: str = ""
    upstream: str = ""
    ahead: int | None = None
    behind: int | None = None
    uncommitted: int = 0
    stashes: int = 0


def git(cwd: Path | None, *args: str) -> str:
    env = {key: value for key, value in os.environ.items() if key not in DROPPED_ENV}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", SSH_ASKPASS_REQUIRE="never")
    command = ["git", "--no-optional-locks", "-c", "protocol.ext.allow=never", *args]
    try:
        done = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise GitError(f"git {args[0]}: {type(error).__name__}") from error
    if done.returncode:
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        fatal = [line for line in lines if line.startswith(("fatal:", "error:"))]
        message = (fatal or lines or [f"git {args[0]} exit {done.returncode}"])[0]
        raise GitError(re.sub(r"//[^/\s']*@", "//", message)[:200])
    return done.stdout


def is_checkout(path: Path) -> bool:
    """A `.git` entry of its own: git would otherwise answer for a parent repository."""
    return (path / ".git").exists()


def parse_status(text: str) -> Status:
    result = Status()
    for line in text.splitlines():
        if line.startswith("# branch.head "):
            result.branch = line.removeprefix("# branch.head ")
        elif line.startswith("# branch.upstream "):
            result.upstream = line.removeprefix("# branch.upstream ")
        elif line.startswith("# branch.ab "):
            ahead, behind = line.removeprefix("# branch.ab ").split()
            result.ahead, result.behind = int(ahead[1:]), int(behind[1:])
        elif line and not line.startswith("#"):
            result.uncommitted += 1
    return result


def status(path: Path, fetch: bool = False) -> Status:
    if not is_checkout(path):
        raise GitError("not a git checkout" if path.exists() else "missing")
    if fetch:
        git(path, *FETCH, "--all")
    result = parse_status(
        git(path, "status", "--porcelain=v2", "--branch", "--untracked-files=normal")
    )
    result.stashes = len(git(path, "stash", "list", "--format=%H").splitlines())
    return result


def _draft_prefix(path: Path) -> str:
    return f".{path.name[:40]}.{CLONING}-"


def leftovers(path: Path) -> list[Path]:
    """Temporary folders of clones of this path that never finished."""
    if not path.parent.is_dir():
        return []
    prefix = _draft_prefix(path)
    return sorted(found for found in path.parent.iterdir() if found.name.startswith(prefix))


def clone(repo: Repo) -> tuple[str, str]:
    """(`cloned` | `present`, detail); raises GitError.

    The clone is made beside its place and renamed when whole, so a broken one is never a repo.
    """
    path = repo.path
    left = "".join(f"; unfinished clone, delete it yourself: {old}" for old in leftovers(path))
    if is_checkout(path):
        return "present", left.removeprefix("; ")
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise GitError(f"{path} exists and is not a git checkout{left}")
    if not repo.url:
        raise GitError(f"no url in the list{left}")
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.parent / (_draft_prefix(path) + secrets.token_hex(4))
    try:
        git(None, "clone", "--quiet", "--", repo.url, str(draft))
        if path.exists():
            path.rmdir()  # empty, checked above; Windows cannot rename onto a folder
        draft.rename(path)
    except (GitError, OSError) as error:
        stays = f"; unfinished clone, delete it yourself: {draft}" if draft.exists() else ""
        raise GitError(f"{error}{stays}{left}") from error
    return "cloned", f"{path}{left}"


def _blocked(found: Status) -> str:
    if found.branch == "(detached)":
        return "detached HEAD"
    if not found.upstream:
        return "no upstream"
    if found.uncommitted:
        return f"dirty ({found.uncommitted} uncommitted)"
    return ""


def pull(path: Path) -> tuple[str, str]:
    """(`updated` | `current` | `skipped`, detail); fast-forward only."""
    reason = _blocked(status(path))
    if reason:
        return "skipped", reason
    git(path, *FETCH)
    found = status(path)
    reason = _blocked(found)
    if reason:
        return "skipped", reason
    if found.behind is None:
        return "skipped", "upstream is gone"
    if found.behind and found.ahead:
        return "skipped", f"diverged (ahead {found.ahead}, behind {found.behind})"
    if not found.behind:
        return "current", f"ahead {found.ahead}" if found.ahead else ""
    git(
        path,
        "merge",
        "--quiet",
        "--ff-only",
        "--no-autostash",
        "--no-overwrite-ignore",
        "@{upstream}",
    )
    return "updated", f"{found.behind} commit(s)"
