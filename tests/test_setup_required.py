import json
import os
import shutil
import subprocess
from pathlib import Path

import hooks_stop
import pytest
import required_tools
import setup_required

ROOT = Path(__file__).resolve().parents[1]
ENTRY = {"source": {"source": "github", "repo": "JuliusBrussee/caveman", "ref": "v1.0.0"}}
HOOK = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"command": "rtk hook claude"}]}]}}
LAYOUTS = ["", "apps/game client"]


def good_settings() -> dict:
    return {
        "extraKnownMarketplaces": {"caveman": ENTRY},
        "enabledPlugins": {"caveman@caveman": True},
    }


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Both programs on PATH and rtk's hook in the user settings; returns that settings file."""
    monkeypatch.setattr(required_tools, "on_path", lambda _: True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    user = tmp_path / "config" / "settings.json"
    put(user, json.dumps(HOOK))
    registry = {"version": 2, "plugins": {"caveman@caveman": [{"scope": "user"}]}}
    put(tmp_path / "config" / "plugins" / "installed_plugins.json", json.dumps(registry))
    return user


@pytest.fixture(params=LAYOUTS)
def project(request: pytest.FixtureRequest, tmp_path: Path, machine: Path) -> Path:
    root = tmp_path / "repo" / request.param
    put(root / ".claude" / "settings.json", json.dumps(good_settings(), indent=2))
    put(root / ".rtk" / "filters.toml", "schema_version = 1\n")
    put(root / "Taskfile.yml", 'version: "3"\nincludes:\n  graph: .crepidoma/taskfiles/graph\n')
    put(root / "graphify-out" / "graph.json", "{}")
    return root


def parts(root: Path, tool: str, **kwargs: object) -> str:
    return "; ".join(p.part for p in required_tools.check(root, **kwargs)[tool])


def repairs(root: Path, tool: str) -> str:
    return "; ".join(p.repair for p in required_tools.check(root)[tool])


def test_complete_project_passes(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert setup_required.main([str(project)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [ln.split()[:2] for ln in lines] == [
        ["ok", "caveman"],
        ["ok", "rtk"],
        ["ok", "graphify"],
    ]


def test_caveman_missing_keys(project: Path) -> None:
    put(project / ".claude" / "settings.json", "{}")
    assert "no caveman plugin enabled" in parts(project, "caveman")
    assert required_tools.FIX in repairs(project, "caveman")


@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
def test_caveman_switched_off_names_the_line(project: Path, name: str) -> None:
    data = good_settings() | {"enabledPlugins": {"caveman@caveman": name != "settings.json"}}
    put(project / ".claude" / "settings.json", json.dumps(data))
    if name == "settings.local.json":
        put(project / ".claude" / name, '{\n"enabledPlugins": {\n"caveman@caveman": false}}\n')
        assert f".claude/{name}:3" in parts(project, "caveman")
    else:
        assert f".claude/{name}:1" in parts(project, "caveman")


def test_rtk_parts(project: Path, machine: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    machine.write_text("{}", encoding="utf-8")
    put(project / ".rtk" / "filters.toml", "[broken\n")
    monkeypatch.setattr(required_tools, "on_path", lambda _: False)
    found = parts(project, "rtk")
    assert "not on PATH" in found and "does not parse" in found and "hook" in found
    assert "cargo install" in repairs(project, "rtk") and "rtk init -g" in repairs(project, "rtk")


def test_rtk_hook_in_project_settings_counts(project: Path, machine: Path) -> None:
    machine.unlink()
    assert "hook" in parts(project, "rtk")
    put(project / ".claude" / "settings.local.json", json.dumps(HOOK))
    assert parts(project, "rtk") == ""


def test_graphify_include_and_index(project: Path) -> None:
    put(
        project / "Taskfile.yml",
        "vars:\n  graph: x\nincludes:\n  git:\n    vars:\n      graph: 1\n",
    )
    shutil.rmtree(project / "graphify-out")
    found = parts(project, "graphify")
    assert "include" in found and "no graph index" in found
    assert "taskfiles/graph" in repairs(project, "graphify")


def test_index_age_follows_the_last_code_commit(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git(project, "init", "-q")
    put(project / "app.py", "x = 1\n")
    git(project, "add", "app.py")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-06-01T00:00:00Z")
    git(project, "commit", "-qm", "code")
    old, new = 1_700_000_000, 1_900_000_000
    index = project / "graphify-out" / "graph.json"
    os.utime(index, (old, old))
    assert "older than" in parts(project, "graphify")
    # An update with unchanged topology rewrites only the manifest.
    put(project / "graphify-out" / "manifest.json", "{}")
    os.utime(project / "graphify-out" / "manifest.json", (new, new))
    assert parts(project, "graphify") == ""


def test_docs_commit_keeps_the_index_fresh(project: Path) -> None:
    git(project, "init", "-q")
    put(project / "notes.md", "x\n")
    git(project, "add", "notes.md")
    git(project, "commit", "-qm", "docs")
    os.utime(project / "graphify-out" / "graph.json", (1, 1))
    assert parts(project, "graphify") == ""


def test_ci_checks_committed_files_only(
    project: Path,
    machine: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    machine.unlink()
    monkeypatch.setattr(required_tools, "on_path", lambda _: False)
    shutil.rmtree(project / "graphify-out")
    put(project / ".claude" / "settings.local.json", "not json")
    assert setup_required.main([str(project), "--ci"]) == 0
    assert "committed settings only" in capsys.readouterr().out


def test_missing_output_and_exit_code(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".rtk" / "filters.toml").unlink()
    assert setup_required.main([str(project)]) == 1
    (line,) = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("MISSING")]
    assert "rtk" in line and "task setup:required:fix" in line


def test_unreadable_project_exits_2(project: Path, tmp_path: Path) -> None:
    assert setup_required.main([str(tmp_path / "gone")]) == 2
    put(project / ".claude" / "settings.json", "{ nope")
    assert setup_required.main([str(project)]) == 2


def test_dry_run_needs_fix(project: Path) -> None:
    with pytest.raises(SystemExit) as stop:
        setup_required.main([str(project), "--dry-run"])
    assert stop.value.code == 2


def test_constants_match_the_template_and_the_stop_hook() -> None:
    template = json.loads((ROOT / "templates" / "settings.json").read_text(encoding="utf-8"))
    assert template["extraKnownMarketplaces"][required_tools.MARKETPLACE]["source"]["ref"]
    assert template["enabledPlugins"][required_tools.PLUGIN] is True
    assert required_tools.GRAPH_COMMAND == hooks_stop.GRAPH_COMMAND


def test_crepidoma_passes_its_own_committed_checks() -> None:
    assert not any(required_tools.check(ROOT, ci=True).values())


def test_tasks_and_enforcement_are_wired() -> None:
    tasks = (ROOT / "taskfiles" / "setup" / "Taskfile.yml").read_text(encoding="utf-8")
    assert "\n  required:\n" in tasks and "\n  required:fix:\n" in tasks
    assert "chk graphify graphify 1" in tasks and "chk rtk rtk 1" in tasks
    for name in (".pre-commit-hooks.yaml", "templates/.pre-commit-config.yaml"):
        assert "id: crepidoma-required" in (ROOT / name).read_text(encoding="utf-8")
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "crepidoma-required" in project and "required_tools.py" in project
