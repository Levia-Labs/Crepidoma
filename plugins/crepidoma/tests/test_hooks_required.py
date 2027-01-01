import json
import subprocess
import sys
import time
from pathlib import Path

import hooks_required
import pytest
import required_tools

PLUGIN = Path(__file__).resolve().parents[1]


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "game client"
    (project / ".claude").mkdir(parents=True)
    (project / ".git").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(required_tools, "on_path", lambda _: True)
    return project


def opt_in(root: Path) -> None:
    data = {"enabledPlugins": {"crepidoma@levia-labs": True}}
    (root / ".claude" / "settings.json").write_text(json.dumps(data), encoding="utf-8")


def test_one_line_names_the_missing_parts_and_the_repair(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    opt_in(root)
    started = time.perf_counter()
    assert hooks_required.main() == 0
    assert time.perf_counter() - started < 0.2
    (line,) = capsys.readouterr().out.splitlines()
    for word in ("caveman", "rtk", "graphify", "task setup:required:fix"):
        assert word in line


def test_silent_when_complete(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opt_in(root)
    monkeypatch.setattr(required_tools, "check", lambda *_, **__: {"rtk": []})
    assert hooks_required.main() == 0
    assert capsys.readouterr().out == ""


def test_silent_without_opt_in(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert hooks_required.main() == 0
    assert capsys.readouterr().out == ""


def test_fails_open(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opt_in(root)

    def boom(*_: object, **__: object) -> dict:
        raise RuntimeError("x")

    monkeypatch.setattr(required_tools, "check", boom)
    assert hooks_required.main() == 0
    assert capsys.readouterr().out == ""


def test_a_subfolder_belongs_to_the_git_top_folder(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opt_in(root)
    (root / "Taskfile.yml").write_text("includes:\n  graph: ./g\n", encoding="utf-8")
    (root / "src").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root / "src"))
    assert hooks_required.main() == 0
    out = capsys.readouterr().out
    assert "crepidoma:" in out and "include" not in out


def test_silent_outside_a_repository(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    opt_in(root)
    (root / ".git").rmdir()
    assert hooks_required.main() == 0
    assert capsys.readouterr().out == ""


def test_loads_no_heavy_module_when_git_is_not_needed(root: Path) -> None:
    opt_in(root)
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import hooks_required; "
        "hooks_required.main(); "
        "print(sorted({'shutil', 'subprocess', 'hashlib', 'typing'} & set(sys.modules)))"
    )
    done = subprocess.run(
        [sys.executable, "-S", "-c", code, str(PLUGIN / "scripts")],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.splitlines()[-1] == "[]"


def test_wired_as_a_session_start_hook_with_a_timeout() -> None:
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    entries = [h for g in hooks["hooks"]["SessionStart"] for h in g["hooks"]]
    (entry,) = [h for h in entries if "hooks_required.py" in h["command"]]
    assert entry["timeout"] <= 10
