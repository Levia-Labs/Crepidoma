import subprocess
from pathlib import Path

import bump_pillars
import model_pins
import pytest

URL = "https://example.invalid/pr/7"


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True
    )
    return done.stdout.strip()


@pytest.fixture(autouse=True)
def identity(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "protocol.file.allow",
        "GIT_CONFIG_VALUE_0": "always",
    }.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def upstream(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    (work / "a.txt").write_text("one", encoding="utf-8")
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "one")
    git(work, "tag", "v1.0.0")
    (work / "a.txt").write_text("two", encoding="utf-8")
    git(work, "commit", "-q", "-am", "two")
    git(work, "tag", "v1.1.0")
    remote = tmp_path / "upstream.git"
    git(tmp_path, "clone", "-q", "--bare", str(work), str(remote))
    return remote


def make_pillar(tmp_path: Path, upstream: Path, name: str) -> Path:
    root = tmp_path / name
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "submodule", "add", "-q", str(upstream), ".crepidoma")
    git(root / ".crepidoma", "checkout", "-q", "--detach", "v1.0.0")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "pin")
    git(tmp_path, "init", "-q", "--bare", "-b", "main", f"{name}.git")
    git(root, "remote", "add", "origin", str(tmp_path / f"{name}.git"))
    git(root, "push", "-q", "-u", "origin", "main")
    return root


class FakeGh:
    def __init__(self) -> None:
        self.calls: list[tuple[list[str], Path]] = []

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, str]:
        if args[0] == "gh":
            self.calls.append((args, cwd))
            return 0, URL
        return bump_pillars.run_command(args, cwd)


def test_pure_helpers() -> None:
    assert bump_pillars.dirty_outside(" M .crepidoma\n?? x.txt", ".crepidoma") == ["x.txt"]
    assert bump_pillars.branch_name("v1.2.3") == "chore/crepidoma-v1.2.3"
    assert bump_pillars.decisive("a\nhook Failed here\nb") == "hook Failed here"
    assert bump_pillars.decisive("a\nb") == "b"
    assert bump_pillars.decisive("") == "no output"


def test_happy_path(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    gh = FakeGh()
    lines, code = bump_pillars.bump_all([root], "v1.1.0", False, gh)
    assert code == 0
    assert lines[0].endswith(f"-> v1.1.0 {URL}")
    assert git(root, "rev-parse", "--abbrev-ref", "HEAD") == "chore/crepidoma-v1.1.0"
    assert git(root, "show", "--name-only", "--format=%s", "HEAD").splitlines() == [
        "chore(deps): bump .crepidoma to v1.1.0",
        "",
        ".crepidoma",
    ]
    assert git(tmp_path / "alpha.git", "branch", "--list", "chore/crepidoma-v1.1.0")
    args, cwd = gh.calls[0]
    assert args[:4] == ["gh", "pr", "create", "--base"] and "main" in args and cwd == root


def test_bump_updates_stale_model_pins(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    settings = root / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text('{ "model": "old" }\n', encoding="utf-8")
    git(root, "add", ".claude")
    git(root, "commit", "-q", "-m", "settings")
    git(root, "push", "-q")
    _, code = bump_pillars.bump_all([root], "v1.1.0", False, FakeGh())
    assert code == 0
    changed = git(root, "show", "--name-only", "--format=", "HEAD").splitlines()
    assert changed == [".claude/settings.json", ".crepidoma"]
    assert model_pins.sync(root, model_pins.template_pins(), write=False) == []


def test_already_at_tag(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    lines, code = bump_pillars.bump_all([root], "v1.0.0", False, FakeGh())
    assert (lines, code) == (["alpha already at v1.0.0"], 0)


def test_dirty_refused(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    (root / "stray.txt").write_text("x", encoding="utf-8")
    lines, code = bump_pillars.bump_all([root], "v1.1.0", False, FakeGh())
    assert code == 1 and lines[0].startswith("alpha refused: dirty outside")


def test_dirty_submodule_refused(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    (root / ".crepidoma" / "a.txt").write_text("edit", encoding="utf-8")
    lines, code = bump_pillars.bump_all([root], "v1.1.0", False, FakeGh())
    assert code == 1 and "uncommitted" in lines[0]


def test_wrong_branch_refused(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    git(root, "checkout", "-q", "-b", "side")
    lines, code = bump_pillars.bump_all([root], "v1.1.0", False, FakeGh())
    assert (lines, code) == (["alpha refused: not on main"], 1)


def test_failure_does_not_stop_next(tmp_path: Path, upstream: Path) -> None:
    bad = make_pillar(tmp_path, upstream, "alpha")
    good = make_pillar(tmp_path, upstream, "beta")
    git(bad, "checkout", "-q", "-b", "side")
    lines, code = bump_pillars.bump_all([bad, good], "v1.1.0", False, FakeGh())
    assert code == 1
    assert lines[0].startswith("alpha refused") and lines[1].startswith("beta ok")


def test_push_failure_reported(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    git(root, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    lines, code = bump_pillars.bump_all([root], "v1.1.0", False, FakeGh())
    assert code == 1 and lines[0].startswith("alpha failed: ")


def test_merge_returns_to_default(tmp_path: Path, upstream: Path) -> None:
    root = make_pillar(tmp_path, upstream, "alpha")
    gh = FakeGh()
    lines, code = bump_pillars.bump_all([root], "v1.1.0", True, gh)
    assert code == 0 and lines[0].endswith(" merged")
    assert gh.calls[1][0] == ["gh", "pr", "merge", URL, "--squash", "--delete-branch"]
    assert git(root, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert not git(root, "branch", "--list", "chore/crepidoma-v1.1.0")


def test_main_rejects_bad_tag(tmp_path: Path) -> None:
    assert bump_pillars.main(["1.0", str(tmp_path)]) == 2
