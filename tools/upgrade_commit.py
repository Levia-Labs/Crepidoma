"""Commit what `upgrade.py --commit` changed in a pillar, and nothing else.

Imported by upgrade.py; not a command. The commit names its paths, so drift and staged work
of other lanes in a shared checkout stay as they are. Git hooks run, nothing is pushed.

The release that starts the upgrade commits, not the pinned one it hands the steps to: the
pinned release may be older than this option.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import bump_pillars
import model_pins

Runner = Callable[[list[str], Path], tuple[int, str]]
# The files the upgrade may write, besides the submodule gitlink.
OWNED = (model_pins.SETTINGS.as_posix(), ".rtk/filters.toml")


def changed(git: bump_pillars.Bumper, pillar: Path, path: str) -> str:
    """Return the porcelain status of one path, empty when it matches HEAD."""
    # A dirty submodule worktree is not a moved gitlink, and Git cannot commit it here.
    return git.git(
        pillar, "status", "--porcelain", "-uall", "--ignore-submodules=dirty", "--", path
    )


def refusal(pillar: Path, submodule: str, run: Runner) -> str | None:
    """Say why the upgrade could not be committed; asked before any step writes."""
    git = bump_pillars.Bumper(run, submodule)
    if not (pillar / submodule).is_dir():
        return f"no submodule at {submodule}"
    try:
        branch = git.git(pillar, "branch", "--show-current")
        if not branch:
            return "detached HEAD, check out a branch first"
        if branch.startswith(bump_pillars.branch_name("")):
            return None  # a run whose commit failed left its files on its own branch
        for path in OWNED:
            if changed(git, pillar, path):
                return f"{path} has uncommitted changes, commit or restore them first"
    except bump_pillars.Stop as e:
        return str(e)
    return None


def sync_pins(pillar: Path, submodule: str) -> None:
    """Write pins of the pinned template that the pinned release's own code left out."""
    template = pillar / submodule / "templates" / "settings.json"
    if not template.is_file() or not (pillar / model_pins.SETTINGS).is_file():
        return
    try:
        pins = model_pins.current_pins(json.loads(template.read_text(encoding="utf-8")))
        if all(pins.values()):  # an old template may not set every pin
            model_pins.sync(pillar, pins, write=True)
    except ValueError:
        raise bump_pillars.Stop(
            "failed", f"{model_pins.SETTINGS.as_posix()} is not valid JSON"
        ) from None


def commit(pillar: Path, submodule: str, run: Runner) -> tuple[bool, str]:
    """Commit the gitlink and the OWNED files that differ from HEAD; return ok and a receipt."""
    git = bump_pillars.Bumper(run, submodule)
    try:
        sync_pins(pillar, submodule)
        states = {path: changed(git, pillar, path) for path in (submodule, *OWNED)}
        paths = [path for path, state in states.items() if state]
        if not paths:
            return True, "commit: nothing"
        code, tag = run(
            ["git", "describe", "--tags", "--exact-match", "--match", "v*.*.*"], pillar / submodule
        )
        if code:
            return False, f"commit: failed: {submodule} is not at a vX.Y.Z tag"
        branch = git.git(pillar, "branch", "--show-current")
        if branch in {git.default_branch(pillar), "main", "master"}:
            branch = bump_pillars.branch_name(tag)
            git.git(pillar, "checkout", "-q", "-b", branch)
        # `git commit -- <path>` does not know an untracked file yet.
        new = [path for path in paths if states[path].startswith("??")]
        if new:
            git.git(pillar, "add", "--", *new)
        message = bump_pillars.commit_message(tag, submodule)
        code, out = run(["git", "commit", "-m", message, "--", *paths], pillar)
        if code:
            if new:  # a staged file would make the next run's pin step refuse
                git.git(pillar, "reset", "-q", "--", *new)
            return False, f"commit: failed on {branch}: {bump_pillars.decisive(out)}"
        sha = git.git(pillar, "rev-parse", "--short", "HEAD")
    except bump_pillars.Stop as e:
        return False, f"commit: failed: {e}"
    return True, f"commit: {sha} on {branch}: {' '.join(paths)} (not pushed)"
