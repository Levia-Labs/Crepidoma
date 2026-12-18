"""The green-tree record: the Stop gate skips a tree that already passed.

The fingerprint is the tree git would write for the working tree, untracked files that are not
ignored included. It is computed with a temporary index inside the state dir, so the real index
is never touched; the state dir is the git dir (ignored by git) or a directory outside the
project, so recording a fingerprint cannot change the next one.
"""

import contextlib
import os
import shutil
import subprocess

from hooks_common import ROOT, STATE

GREEN = STATE / "green-tree"
INDEX_NAME = "green-tree.index"
GIT_TIMEOUT = 120


def git(root, env: dict, *args: str) -> str | None:
    """Stdout of a git command, None when git is missing, fails or times out."""
    executable = shutil.which("git")
    if executable is None:
        return None
    try:
        result = subprocess.run(
            [executable, *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            check=False,
            timeout=GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def tree_fingerprint() -> str | None:
    """Hash of the working tree, or None outside git or when git cannot compute it."""
    index = STATE / INDEX_NAME
    env = {**os.environ, "GIT_INDEX_FILE": str(index)}
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        index.unlink(missing_ok=True)
        if git(ROOT, env, "rev-parse", "--is-inside-work-tree") != "true":
            return None
        git(ROOT, env, "read-tree", "HEAD")  # warms the stat cache; a repo without commits has none
        if git(ROOT, env, "add", "-A") is None:
            return None
        return git(ROOT, env, "write-tree") or None
    except OSError:
        return None
    finally:
        with contextlib.suppress(OSError):
            index.unlink(missing_ok=True)


def is_green(fingerprint: str | None) -> bool:
    if not fingerprint:
        return False
    try:
        return GREEN.read_text(encoding="utf-8").strip() == fingerprint
    except OSError:
        return False


def record(fingerprint: str | None) -> None:
    if not fingerprint:
        return
    with contextlib.suppress(OSError):
        GREEN.parent.mkdir(parents=True, exist_ok=True)
        GREEN.write_text(fingerprint, encoding="utf-8")


def record_current() -> int:
    """`hooks.py green`: the full validate passed, so this tree is green."""
    record(tree_fingerprint())
    return 0
