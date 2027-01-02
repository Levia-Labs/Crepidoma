"""How the upgrade tools start programs: npm-style shims, and a claude that is not there."""

import argparse
import json
import os
from pathlib import Path

import bump_pillars
import pytest
import upgrade

WINDOWS = pytest.mark.skipif(os.name != "nt", reason=".cmd shims exist only on Windows")


class FakeRun:
    """Every command succeeds, except that any `claude` call gets the given reply."""

    def __init__(self, claude: tuple[int, str] = (0, "")):
        self.claude, self.calls = claude, []

    def __call__(self, args: list[str], cwd: Path) -> tuple[int, str]:
        self.calls.append(args)
        return self.claude if args[0] == "claude" else (0, "")


def namespace(pillar: Path) -> argparse.Namespace:
    return argparse.Namespace(
        pillar=str(pillar),
        tag=None,
        submodule=".crepidoma",
        no_plugin=False,
        everywhere=False,
        pinned=False,
        commit=False,
    )


def write_registry(plugins: Path, entries: list[dict]) -> None:
    registry = {"plugins": {"crepidoma@levia": entries}}
    (plugins / "installed_plugins.json").write_text(json.dumps(registry), encoding="utf-8")


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "config"
    (home / "plugins").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    return home / "plugins"


def shim(folder: Path, name: str) -> Path:
    """Write a fake npm-style install of `name`; return the file its calls are logged to."""
    folder.mkdir(parents=True)
    (folder / name).write_text("#!/bin/sh\nexit 9\n", encoding="utf-8")
    script = '@echo off\necho %*>>"%~dp0calls.txt"\n'
    (folder / f"{name}.cmd").write_text(script, encoding="utf-8", newline="\r\n")
    return folder / "calls.txt"


@WINDOWS
def test_claude_cmd_shim_runs_both_plugin_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = shim(tmp_path / "npm global bin", "claude")
    monkeypatch.setenv("PATH", str(log.parent))
    market_ok, line = upgrade.step_marketplace("levia", {}, bump_pillars.run_command, tmp_path)
    plugin_ok, lines = upgrade.step_plugin(
        "crepidoma@levia", [("user", tmp_path)], bump_pillars.run_command
    )
    assert market_ok and plugin_ok and not lines, (line, lines)
    assert log.read_text(encoding="utf-8").splitlines() == [
        "plugin marketplace update levia",
        "plugin update crepidoma@levia --scope user",
    ]


@WINDOWS
@pytest.mark.parametrize("name", ["npm", "graphify"])
def test_any_bare_name_shim_is_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    log = shim(tmp_path / "some tools", name)
    monkeypatch.setenv("PATH", str(log.parent))
    assert bump_pillars.run_command([name, "update", "."], tmp_path) == (0, "")
    assert log.read_text(encoding="utf-8").strip() == "update ."


def test_program_in_the_current_folder_is_never_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = shim(tmp_path / "project", "claude")
    (log.parent / "claude").chmod(0o755)
    monkeypatch.chdir(log.parent)
    monkeypatch.setenv("PATH", os.pathsep.join(["", "."]))
    code, out = bump_pillars.run_command(["claude", "plugin"], log.parent)
    assert (code, out) == (bump_pillars.NOT_FOUND, "claude: not found on PATH")
    assert not log.exists()


def test_missing_claude_prints_the_commands_to_run_by_hand(
    tmp_path: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_registry(config, [{"scope": "user"}, {"scope": "project", "projectPath": str(tmp_path)}])
    run = FakeRun((bump_pillars.NOT_FOUND, "claude: not found on PATH"))
    assert upgrade.upgrade(namespace(tmp_path), run) == 1
    out = capsys.readouterr().out
    assert "claude not found on PATH; run by hand:" in out
    assert "  claude plugin marketplace update levia\n" in out
    assert "  claude plugin update crepidoma@levia --scope user" in out
    project = f"  claude plugin update crepidoma@levia --scope project  (in {tmp_path.resolve()})"
    assert project in out
    assert "already current" not in out and "plugin: not updated" in out
    assert "commit: " in out


@pytest.mark.parametrize("key", ["crepidoma@a&calc", "crepidoma@a b", "crepidoma@%PATH%", "x"])
def test_unsafe_plugin_id_never_reaches_a_command(
    tmp_path: Path, config: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setattr(upgrade, "installs", lambda _: (key, [{"scope": "user"}]))
    run = FakeRun()
    assert upgrade.upgrade(namespace(tmp_path), run) == 1
    assert not any(command[0] == "claude" for command in run.calls)
