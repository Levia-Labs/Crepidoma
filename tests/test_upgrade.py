import argparse
import json
import random
import shutil
import subprocess
from pathlib import Path

import model_pins
import pin_pillar
import pytest
import upgrade

ROOT = Path(__file__).resolve().parents[1]


class FakeRun:
    def __init__(self, replies: dict[str, tuple[int, str]] | None = None):
        self.calls: list[tuple[list[str], Path]] = []
        self.replies = replies or {}

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, str]:
        self.calls.append((args, cwd))
        for prefix, reply in self.replies.items():
            if " ".join(args).startswith(prefix):
                return reply
        return 0, ""

    def commands(self) -> list[str]:
        return [" ".join(args) for args, _ in self.calls]


def namespace(pillar: Path, **over: object) -> argparse.Namespace:
    base = {
        "pillar": str(pillar),
        "tag": None,
        "submodule": ".crepidoma",
        "no_plugin": False,
        "everywhere": False,
        "pinned": False,
        "commit": False,
    }
    return argparse.Namespace(**(base | over))


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "config"
    (home / "plugins").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    return home / "plugins"


def write_registry(plugins: Path, entries: list[dict], market: dict | None = None) -> None:
    registry = {"plugins": {"crepidoma@levia": entries}}
    (plugins / "installed_plugins.json").write_text(json.dumps(registry), encoding="utf-8")
    (plugins / "known_marketplaces.json").write_text(json.dumps(market or {}), encoding="utf-8")


def test_newest_tag_compares_numerically() -> None:
    assert upgrade.newest_tag(["v0.8.9", "v0.8.10", "v0.10.0-rc", "junk"]) == "v0.8.10"
    assert upgrade.newest_tag(["junk"]) is None


@pytest.mark.parametrize("seed", range(20))
def test_newest_tag_is_the_maximum(seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - seeded test data, not cryptography
    parts = [
        (rng.randrange(12), rng.randrange(12), rng.randrange(12))
        for _ in range(rng.randrange(1, 9))
    ]
    assert upgrade.newest_tag([f"v{a}.{b}.{c}" for a, b, c in parts]) == "v{}.{}.{}".format(
        *max(parts)
    )


def test_targets_user_and_this_pillar_only(tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    entries = [
        {"scope": "user"},
        {"scope": "project", "projectPath": str(tmp_path)},
        {"scope": "project", "projectPath": str(other)},
        {"scope": "project", "projectPath": str(tmp_path / "gone")},
    ]
    assert upgrade.targets(entries, tmp_path, everywhere=False) == [
        ("user", tmp_path),
        ("project", tmp_path),
    ]
    assert ("project", other) in upgrade.targets(entries, tmp_path, everywhere=True)
    assert len(upgrade.targets(entries, tmp_path, everywhere=True)) == 3


def test_submodule_pins_newest_tag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".crepidoma").mkdir()
    pinned: list[str] = []
    monkeypatch.setattr(pin_pillar, "pin", lambda _p, tag, _s: pinned.append(tag) or f"at {tag}")
    run = FakeRun({"git tag": (0, "v0.8.9\nv0.8.10\n")})
    ok, line = upgrade.step_submodule(tmp_path, ".crepidoma", None, run)
    assert ok and pinned == ["v0.8.10"] and line == "submodule: at v0.8.10"


def test_submodule_refusal_is_a_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".crepidoma").mkdir()

    def refuse(*_: object) -> str:
        raise pin_pillar.Refusal("refusing: dirty")

    monkeypatch.setattr(pin_pillar, "pin", refuse)
    ok, line = upgrade.step_submodule(tmp_path, ".crepidoma", "v1.0.0", FakeRun())
    assert not ok and "dirty" in line


def test_missing_submodule_is_skipped(tmp_path: Path) -> None:
    assert upgrade.step_submodule(tmp_path, ".crepidoma", None, FakeRun())[0]


def test_models_write_template_pins(tmp_path: Path) -> None:
    settings = tmp_path / model_pins.SETTINGS
    settings.parent.mkdir()
    settings.write_text('{\n  "model": "claude-opus-0-1"\n}\n', encoding="utf-8")
    ok, stale = upgrade.step_models(tmp_path)
    assert ok and stale
    assert (
        model_pins.current_pins(json.loads(settings.read_text(encoding="utf-8")))
        == model_pins.template_pins()
    )


def test_dirty_marketplace_clone_is_not_pulled(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    known = {"levia": {"source": {"source": "directory", "path": str(tmp_path)}}}
    run = FakeRun({"git status": (0, " M x")})
    ok, line = upgrade.step_marketplace("levia", known, run, tmp_path)
    assert not ok and "dirty" in line
    assert not any(c.startswith("git pull") for c in run.commands())
    assert "claude plugin marketplace update levia" in run.commands()


def test_upgrade_updates_each_scope_without_yes(tmp_path: Path, config: Path) -> None:
    write_registry(config, [{"scope": "user"}, {"scope": "project", "projectPath": str(tmp_path)}])
    run = FakeRun()
    assert upgrade.upgrade(namespace(tmp_path), run) == 0
    updates = [c for c in run.commands() if c.startswith("claude plugin update")]
    assert updates == [
        "claude plugin update crepidoma@levia --scope user",
        "claude plugin update crepidoma@levia --scope project",
    ]
    assert not any("--yes" in c or " -y" in c for c in run.commands())


def test_failed_plugin_update_fails_the_run(tmp_path: Path, config: Path) -> None:
    write_registry(config, [{"scope": "user"}])
    run = FakeRun({"claude plugin update": (1, "error: declared command needs --yes")})
    assert upgrade.upgrade(namespace(tmp_path), run) == 1


def test_missing_plugin_fails_the_run(tmp_path: Path, config: Path) -> None:
    assert upgrade.upgrade(namespace(tmp_path), FakeRun()) == 1


def test_no_plugin_skips_claude(tmp_path: Path, config: Path) -> None:
    run = FakeRun()
    assert upgrade.upgrade(namespace(tmp_path, no_plugin=True), run) == 0
    assert not any(c.startswith("claude") for c in run.commands())


def test_main_rejects_bad_tag() -> None:
    assert upgrade.main(["--tag", "1.0"]) == 2


def test_commit_line_names_only_moved_paths(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".crepidoma").mkdir()
    upgrade.upgrade(namespace(tmp_path, no_plugin=True, tag="v1.0.0"), FakeRun())
    assert "commit: nothing" in capsys.readouterr().out


def test_empty_submodule_folder_is_initialised_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".crepidoma").mkdir()
    monkeypatch.setattr(pin_pillar, "pin", lambda _p, tag, _s: f"at {tag}")
    run = FakeRun()
    ok, _ = upgrade.step_submodule(tmp_path, ".crepidoma", "v1.0.0", run)
    assert ok
    assert run.calls[0] == (
        ["git", "submodule", "update", "--init", "--", ".crepidoma"],
        tmp_path,
    )


def test_failed_init_never_runs_git_inside_the_empty_folder(tmp_path: Path) -> None:
    (tmp_path / ".crepidoma").mkdir()
    run = FakeRun({"git submodule": (1, "fatal: no url found")})
    ok, line = upgrade.step_submodule(tmp_path, ".crepidoma", "v1.0.0", run)
    assert not ok and "init failed" in line
    assert len(run.calls) == 1


def test_rest_of_the_run_is_handed_to_the_pinned_release(
    tmp_path: Path, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = tmp_path / ".crepidoma" / "tools" / "upgrade.py"
    tool.parent.mkdir(parents=True)
    tool.write_text("", encoding="utf-8")
    monkeypatch.setattr(pin_pillar, "pin", lambda _p, tag, _s: f"at {tag}")
    run = FakeRun()
    args = namespace(tmp_path, tag="v1.0.0", everywhere=True)
    assert upgrade.upgrade(args, run) == 0
    handed, cwd = run.calls[-1]
    assert handed[1:] == [
        str(tool), str(tmp_path), "--submodule", ".crepidoma", "--pinned", "--everywhere"
    ]  # fmt: skip
    assert cwd == tmp_path
    assert not any(c.startswith("claude") for c in run.commands())


def test_pinned_run_skips_the_submodule_step(tmp_path: Path, config: Path) -> None:
    (tmp_path / ".crepidoma" / "tools").mkdir(parents=True)
    (tmp_path / ".crepidoma" / "tools" / "upgrade.py").write_text("", encoding="utf-8")
    run = FakeRun()
    assert upgrade.upgrade(namespace(tmp_path, pinned=True, no_plugin=True), run) == 0
    required, status = run.commands()
    assert "setup_required.py" in required and required.endswith("--fix")
    assert status == "git status --porcelain -- .crepidoma"


def test_required_step_reports_and_names_changed_files(tmp_path: Path) -> None:
    def fake(args: list[str], cwd: Path) -> tuple[int, str]:
        (cwd / ".rtk").mkdir()
        (cwd / ".rtk" / "filters.toml").write_text("x = 1\n", encoding="utf-8")
        return 1, "MISSING  rtk: not on PATH -> install"

    ok, lines, changed = upgrade.step_required(tmp_path, fake)
    assert not ok and lines == ["required: MISSING  rtk: not on PATH -> install"]
    assert changed == [".rtk/filters.toml"]


def test_git_hooks_are_installed_when_the_pillar_uses_pre_commit(tmp_path: Path) -> None:
    run = FakeRun()
    assert upgrade.step_hooks(tmp_path, run) == (True, "hooks: no pre-commit config, skipped")
    (tmp_path / ".pre-commit-config.yaml").write_text("repos: []\n", encoding="utf-8")
    assert upgrade.step_hooks(tmp_path, run) == (True, "hooks: installed")
    assert run.commands()[1].startswith("uvx pre-commit install --hook-type pre-commit")
    assert "hook_fixup.py --root" in run.commands()[2]
    own = FakeRun({"git config": (0, ".githooks")})
    assert upgrade.step_hooks(tmp_path, own) == (True, "hooks: core.hooksPath .githooks, skipped")
    assert len(own.calls) == 1
    failing = FakeRun({"uvx": (1, "error: core.hooksPath is set")})
    assert upgrade.step_hooks(tmp_path, failing)[0] is False


def test_fresh_clone_is_upgraded_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    for i, (key, value) in enumerate(
        {"protocol.file.allow": "always", "user.name": "t", "user.email": "t@example.com"}.items()
    ):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{i}", key)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{i}", value)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "3")

    def git(cwd: Path, *args: str) -> str:
        done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
        return done.stdout.strip()

    release, pillar, clone = tmp_path / "release", tmp_path / "pillar", tmp_path / "clone"
    for folder in ("tools", "templates", "plugins/crepidoma/scripts"):
        shutil.copytree(ROOT / folder, release / folder)
    shutil.copy(ROOT / ".gitignore", release)  # the tools leave __pycache__ behind
    git(release, "init", "-q")
    for tag in ("v1.0.0", "v1.1.0"):
        (release / "VERSION").write_text(tag, encoding="utf-8")
        git(release, "add", "-A")
        git(release, "commit", "-qm", tag)
        git(release, "tag", tag)
    (pillar / ".claude").mkdir(parents=True)
    (pillar / ".claude" / "settings.json").write_text('{"model": "old"}\n', encoding="utf-8")
    git(pillar, "init", "-q")
    git(pillar, "submodule", "add", "-q", str(release), ".crepidoma")
    git(pillar / ".crepidoma", "checkout", "-q", "v1.0.0")
    git(pillar, "add", "-A")
    git(pillar, "commit", "-qm", "pillar")
    git(tmp_path, "clone", "-q", str(pillar), str(clone))

    # The bare pillar has no Taskfile, so the required step reports it and the run exits 1.
    assert upgrade.main([str(clone), "--no-plugin"]) == 1
    assert git(clone / ".crepidoma", "describe", "--tags") == "v1.1.0"
    out = capfd.readouterr().out
    assert "commit: .crepidoma .claude/settings.json .rtk/filters.toml" in out
    assert "required: MISSING  graphify: " in out and "failed" not in out
    assert upgrade.main([str(clone), "--no-plugin"]) == 1
