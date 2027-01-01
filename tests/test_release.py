import json
import subprocess
from pathlib import Path

import pytest
import release

TEMPLATE = (
    "repos:\n  - repo: https://github.com/Example/Crepidoma\n    rev: v0.1.0\n    hooks: []\n"
    "  - repo: https://github.com/pre-commit/pre-commit-hooks\n    rev: v6.0.0\n"
)


SETTINGS = json.dumps(
    {
        "extraKnownMarketplaces": {
            "levia-labs": {"source": {"repo": "Levia-Labs/Crepidoma", "ref": "v0.1.0"}},
            "caveman": {"source": {"repo": "x/caveman", "ref": "v4.0.1"}},
        }
    },
    indent=2,
)


def setup_repo(root: Path) -> Path:
    manifest = root / "plugins/crepidoma/.claude-plugin/plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"name": "crepidoma", "version": "0.1.0"}), encoding="utf-8")
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## v0.1.0 - 2026-10-20\n", encoding="utf-8")
    template = root / "templates/.pre-commit-config.yaml"
    template.parent.mkdir(parents=True)
    template.write_text(TEMPLATE, encoding="utf-8")
    (root / "templates/settings.json").write_text(SETTINGS, encoding="utf-8")
    # The leak check of a release needs a denylist that is not part of the repo.
    (root / ".gitignore").write_text(".scrub-denylist\n", encoding="utf-8")
    (root / ".scrub-denylist").write_text("PlughXyzzy\n", encoding="utf-8")
    return manifest


def test_bump_updates_manifest_and_changelog(tmp_path: Path):
    manifest = setup_repo(tmp_path)
    changed = release.bump(tmp_path, "0.2.0", "2026-11-01")
    assert json.loads(manifest.read_text(encoding="utf-8"))["version"] == "0.2.0"
    changelog = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert changelog.startswith("# Changelog\n\n## v0.2.0 - 2026-11-01\n")
    assert "## v0.1.0" in changelog
    assert len(changed) == 4
    settings = json.loads((tmp_path / "templates/settings.json").read_text(encoding="utf-8"))
    markets = settings["extraKnownMarketplaces"]
    assert markets["levia-labs"]["source"]["ref"] == "v0.2.0"
    assert markets["caveman"]["source"]["ref"] == "v4.0.1"
    pinned = (tmp_path / "templates/.pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "rev: v0.2.0\n" in pinned and "rev: v0.1.0" not in pinned
    assert "rev: v6.0.0\n" in pinned
    assert b"\r\n" not in manifest.read_bytes()


def test_main_rejects_non_semver():
    assert release.main(["v1"]) == 2


def test_main_dry_run_touches_nothing(tmp_path: Path, monkeypatch):
    manifest = setup_repo(tmp_path)
    monkeypatch.setattr(release, "ROOT", tmp_path)
    assert release.main(["0.3.0", "--dry-run"]) == 0
    assert json.loads(manifest.read_text(encoding="utf-8"))["version"] == "0.1.0"


def test_bump_on_empty_changelog_ends_with_one_newline(tmp_path: Path):
    setup_repo(tmp_path)
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    release.bump(tmp_path, "0.1.0", "2026-10-20")
    text = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text == "# Changelog\n\n## v0.1.0 - 2026-10-20\n"


def test_bump_turns_unreleased_into_release(tmp_path: Path):
    setup_repo(tmp_path)
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n- fix a\n\n## v0.1.0 - 2026-10-20\n\n- old\n",
        encoding="utf-8",
    )
    release.bump(tmp_path, "0.2.0", "2026-11-01")
    text = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text == (
        "# Changelog\n\n## Unreleased\n\n## v0.2.0 - 2026-11-01\n\n- fix a\n\n"
        "## v0.1.0 - 2026-10-20\n\n- old\n"
    )


def test_bump_ignores_unreleased_below_a_release(tmp_path: Path):
    setup_repo(tmp_path)
    old = "# Changelog\n\n## v0.1.0 - 2026-10-20\n\n## Unreleased\n\n- stale\n"
    (tmp_path / "CHANGELOG.md").write_text(old, encoding="utf-8")
    release.bump(tmp_path, "0.2.0", "2026-11-01")
    text = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert text == "# Changelog\n\n## v0.2.0 - 2026-11-01\n\n" + old.removeprefix("# Changelog\n\n")


def run_git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8", check=True
    )
    return done.stdout.strip()


def make_clone(tmp_path: Path) -> Path:
    bare = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "-b", "main", str(bare)], check=True, capture_output=True
    )
    work = tmp_path / "work"
    work.mkdir()
    run_git(work, "init", "-b", "main")
    for key, value in (("user.name", "t"), ("user.email", "t@example.com")):
        run_git(work, "config", key, value)
    setup_repo(work)
    run_git(work, "add", ".")
    run_git(work, "commit", "-m", "init")
    run_git(work, "remote", "add", "origin", str(bare))
    run_git(work, "push", "origin", "main")
    return work


def attempt(work: Path, monkeypatch, capsys, version: str = "0.3.0"):
    monkeypatch.setattr(release, "ROOT", work)
    head = run_git(work, "rev-parse", "HEAD")
    code = release.main([version])
    assert run_git(work, "rev-parse", "HEAD") == head or code == 0
    return code, capsys.readouterr().err


def test_release_happy_path(tmp_path: Path, monkeypatch, capsys):
    work = make_clone(tmp_path)
    code, err = attempt(work, monkeypatch, capsys)
    assert code == 0 and err == ""
    assert run_git(work, "tag", "--list", "v0.3.0") == "v0.3.0"
    assert run_git(work, "log", "-1", "--format=%s") == "chore(release): v0.3.0"


def test_refuses_off_main(tmp_path: Path, monkeypatch, capsys):
    work = make_clone(tmp_path)
    run_git(work, "checkout", "-b", "feature")
    code, err = attempt(work, monkeypatch, capsys)
    assert code == 1 and err.count(chr(10)) == 1 and "feature" in err
    assert run_git(work, "tag", "--list") == ""


def test_refuses_dirty_tree(tmp_path: Path, monkeypatch, capsys):
    work = make_clone(tmp_path)
    (work / "CHANGELOG.md").write_text("edited", encoding="utf-8")
    code, err = attempt(work, monkeypatch, capsys)
    assert code == 1 and err.count(chr(10)) == 1 and "tracked changes" in err


def test_refuses_when_main_differs_from_origin(tmp_path: Path, monkeypatch, capsys):
    work = make_clone(tmp_path)
    run_git(work, "commit", "--allow-empty", "-m", "local only")
    code, err = attempt(work, monkeypatch, capsys)
    assert code == 1 and err.count(chr(10)) == 1 and "origin" in err


def test_refuses_existing_local_tag(tmp_path: Path, monkeypatch, capsys):
    work = make_clone(tmp_path)
    run_git(work, "tag", "v0.3.0")
    code, err = attempt(work, monkeypatch, capsys)
    assert code == 1 and err.count(chr(10)) == 1 and "already exists" in err


def test_refuses_existing_remote_tag(tmp_path: Path, monkeypatch, capsys):
    work = make_clone(tmp_path)
    run_git(work, "tag", "v0.3.0")
    run_git(work, "push", "origin", "v0.3.0")
    run_git(work, "tag", "-d", "v0.3.0")
    code, err = attempt(work, monkeypatch, capsys)
    assert code == 1 and err.count(chr(10)) == 1 and "already exists" in err


def test_refuses_version_not_greater_than_latest_tag(tmp_path: Path, monkeypatch, capsys):
    work = make_clone(tmp_path)
    run_git(work, "tag", "v0.10.0")
    code, err = attempt(work, monkeypatch, capsys, "0.9.0")
    assert code == 1 and err.count(chr(10)) == 1 and "not greater" in err


def test_bump_pins_marketplace_in_reformatted_settings(tmp_path: Path):
    setup_repo(tmp_path)
    compact = json.dumps(json.loads(SETTINGS))
    (tmp_path / "templates/settings.json").write_text(compact, encoding="utf-8")
    release.bump(tmp_path, "0.2.0", "2026-11-01")
    data = json.loads((tmp_path / "templates/settings.json").read_text(encoding="utf-8"))
    assert data["extraKnownMarketplaces"]["levia-labs"]["source"]["ref"] == "v0.2.0"


def test_bump_fails_when_marketplace_key_missing(tmp_path: Path):
    setup_repo(tmp_path)
    (tmp_path / "templates/settings.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        release.bump(tmp_path, "0.2.0", "2026-11-01")


def test_a_release_that_would_leak_is_not_handed_over(tmp_path: Path, monkeypatch, capfd):
    work = make_clone(tmp_path)
    (work / ".scrub-denylist").write_text("v0.3.0\n", encoding="utf-8")  # what the release adds
    monkeypatch.setattr(release, "ROOT", work)
    assert release.main(["0.3.0"]) == 1
    captured = capfd.readouterr()
    assert "do not push" in captured.err and "git push" not in captured.out
    assert "findings: " in captured.out
