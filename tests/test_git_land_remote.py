"""A remote branch `git:land` could not delete is named, with the command to repeat it."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("land", ROOT / "taskfiles/git/land.py")
land = importlib.util.module_from_spec(spec)
spec.loader.exec_module(land)

CRASH = (
    "An unexpected error has occurred: CalledProcessError: command: ('git', 'diff')\n"
    "return code: 128\nstderr:\n    fatal: Invalid revision range a..0000\n"
    "error: failed to push some refs to 'origin'\n"
)


def merge(branch: str, push: str, capsys) -> tuple[int, list[str]]:
    """Land a mergeable PR with no checks whose remote deletion fails with `push`."""
    pr = {"number": 7, "headRefName": branch, "headRefOid": "a" * 64, "mergeable": "MERGEABLE"}

    def run(args: list[str]) -> tuple[int, str]:
        if args[:2] == ["git", "push"]:
            return 1, push
        if args[:3] == ["gh", "pr", "view"]:
            return 0, json.dumps(pr | {"state": "MERGED"})
        if args[:2] == ["git", "ls-remote"]:
            return 0, f"{'a' * 64}\trefs/heads/{branch}\n"
        return 0, "[]" if args[:3] == ["gh", "pr", "checks"] else ""

    code = land.main(["7"], run=run, sleep=lambda _: None)
    return code, capsys.readouterr().out.splitlines()


@pytest.mark.parametrize(
    ("output", "reason"),
    [
        (CRASH, "fatal: Invalid revision range a..0000"),
        (
            "remote: error: GH006: Protected branch update failed\n ! [remote rejected] feat/x\n",
            "remote: error: GH006: Protected branch update failed",
        ),
        ("\nconnection reset\n", "connection reset"),
        ("", "git push failed without output"),
    ],
)
def test_failed_deletion_gives_reason_command_and_exit_code(capsys, output, reason):
    code, out = merge("feat/x", output, capsys)
    assert code == 3
    assert "merge: squashed" in out
    assert out[-3:] == [
        f"remote: NOT deleted feat/x: {reason}",
        "repeat: git push origin --delete feat/x",
        "land: merged, but the remote branch is still there",
    ]


def test_the_command_to_repeat_quotes_the_branch_name(capsys):
    _, out = merge("feat/x;rm$(id)", "fatal: no\n", capsys)
    assert "repeat: git push origin --delete 'feat/x;rm$(id)'" in out
