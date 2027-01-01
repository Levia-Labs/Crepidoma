"""Repo-wide pytest setup: isolate every test from the git that launched pytest and stop any
test from starting a detached process."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

# Tests clone and fetch throwaway repos over local paths. A user config with
# `protocol.file.allow never` (a common hardening) failed every such test, so the suite
# allows the file transport for itself, through env so no config file is touched.
TEST_GIT_ENV = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "protocol.file.allow",
    "GIT_CONFIG_VALUE_0": "always",
}


def git_vars(environ: dict[str, str] | os._Environ[str]) -> list[str]:
    """Names of the GIT_* variables a git hook exports to its children."""
    return [name for name in environ if name.upper().startswith("GIT_")]


@pytest.fixture(autouse=True)
def _isolate_from_outer_git() -> Iterator[None]:
    # A pre-push hook run from a linked worktree exports GIT_INDEX_FILE and GIT_DIR as absolute
    # paths, so tests that build throwaway repos in tmp_path committed, tagged and set config in
    # the real repository instead (branch moved, user.name=t, core.hooksPath=.hooks).
    # pre-commit adds PRE_COMMIT_*, which changes what a tool under test reads.
    # An own MonkeyPatch: a test's `monkeypatch.undo()` must not bring any of them back.
    with pytest.MonkeyPatch.context() as own:
        pushed = [name for name in os.environ if name.upper().startswith("PRE_COMMIT_")]
        for name in git_vars(os.environ) + pushed:
            own.delenv(name, raising=False)
        for name, value in TEST_GIT_ENV.items():
            own.setenv(name, value)
        yield


@pytest.fixture(autouse=True)
def _isolate_user_state(monkeypatch: pytest.MonkeyPatch, tmp_path_factory) -> None:
    """`budget.py show` logs every run: a test's fake reading once landed in the real log."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("state")))
    # No test, nor a child it starts, reads the credentials, the usage endpoint or `claude`.
    monkeypatch.setenv("CREPIDOMA_BUDGET_ASKING", "1")


@pytest.fixture(autouse=True)
def spawned(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Records what the stop hook would start in the background instead of starting it."""
    # Lives here, not in plugins/crepidoma/tests/conftest.py: that directory is on pythonpath,
    # so a second conftest module shadowed this one and broke `from conftest import git_vars`.
    import hooks_green
    import hooks_stop

    # Stop fingerprints the real working tree and records it under the real git dir otherwise.
    monkeypatch.setattr(hooks_green, "tree_fingerprint", lambda: None)
    started: list[tuple[str, ...]] = []
    monkeypatch.setattr(hooks_stop, "spawn", lambda *command: started.append(command) or True)
    return started
