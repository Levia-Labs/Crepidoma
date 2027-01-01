import os
import subprocess

import pytest

from conftest import TEST_GIT_ENV, git_vars


def test_only_the_test_git_config_reaches_a_test():
    assert {name: os.environ[name] for name in git_vars(os.environ)} == TEST_GIT_ENV


def test_local_file_remotes_work_whatever_the_global_config():
    allowed = subprocess.run(
        ["git", "config", "protocol.file.allow"], capture_output=True, text=True, check=True
    )
    assert allowed.stdout.strip() == "always"


def test_git_vars_matches_any_case():
    assert git_vars({"GIT_DIR": "x", "git_index_file": "y", "PATH": "z"}) == [
        "GIT_DIR",
        "git_index_file",
    ]


def test_throwaway_repo_stays_in_tmp_path(tmp_path, monkeypatch):
    outer = tmp_path / "outer"
    inner = tmp_path / "inner"
    for repo in (outer, inner):
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
    # What a hook would export; the autouse fixture runs before this, so restore it by hand
    # and prove a child git honours it, which is why the fixture must strip it.
    monkeypatch.setenv("GIT_DIR", str(outer / ".git"))
    done = subprocess.run(
        ["git", "rev-parse", "--git-dir"], cwd=inner, capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == str(outer / ".git")


@pytest.fixture(scope="module")
def under_a_hook():
    """What a push exports, set before the function fixtures isolate a test."""
    with pytest.MonkeyPatch.context() as outer:
        outer.setenv("GIT_INDEX_FILE", "outer-index")
        outer.setenv("PRE_COMMIT_TO_REF", "0123abc")
        yield


def test_undo_in_a_test_brings_no_hook_variable_back(under_a_hook, monkeypatch):
    monkeypatch.undo()
    assert "GIT_INDEX_FILE" not in os.environ
    assert "PRE_COMMIT_TO_REF" not in os.environ
