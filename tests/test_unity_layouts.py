"""Every unity tool works wherever the project sits in the repo, spaces and accents included."""

import json
import subprocess
from pathlib import Path

import pytest
import unity_common as common
import unity_compile
import unity_editor
import unity_filter
import unity_procs
import unity_report
import unity_run

VERSION = "0000.0.0f0"
RESULTS = '<test-run result="Passed" total="1" passed="1" failed="0" duration="1"/>'


def put(root, path, text=""):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.fixture(params=[".", "client", "apps/My Gäme two"])
def layout(request, tmp_path, monkeypatch):
    """(repo top, project folder): the tools are started at the top and given no project."""
    top = tmp_path / "a repo"
    project = top / request.param
    put(project, "ProjectSettings/ProjectVersion.txt", f"m_EditorVersion: {VERSION}\n")
    put(project, "Assets/Kit/Kit.asmdef", json.dumps({"name": "Kit"}))
    put(project, "Assets/Kit/Part.cs", "public class Part {}")
    proof = {"name": "Proof", "references": ["Kit"], "includePlatforms": ["Editor"]}
    proof["defineConstraints"] = ["UNITY_INCLUDE_TESTS"]
    put(project, "Assets/Proof/Proof.asmdef", json.dumps(proof))
    put(project, "Assets/Proof/PartTests.cs", "public class PartTests {}")
    for name in ("Kit", "Proof"):
        put(project, f"{name}.csproj", "<Project>\n</Project>\n")
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    monkeypatch.chdir(top)
    return top, project.resolve()


def files(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def test_every_tool_finds_the_project_and_writes_nothing_into_it(layout, capsys):
    top, project = layout
    editor = top.parent / "unity"
    put(top.parent, "unity")

    def launch(command, timeout):
        Path(command[command.index("-logFile") + 1]).write_text("", encoding="utf-8")
        if "-testResults" in command:
            Path(command[command.index("-testResults") + 1]).write_text(RESULTS, encoding="utf-8")
        assert command[command.index("-projectPath") + 1] == str(project)
        return 0

    host = common.Host(
        env={"UNITY_EDITOR": str(editor), "XDG_CACHE_HOME": str(top.parent / "cache")},
        platform="linux",
        home=top.parent,
        launch=launch,
        run=lambda args, cwd=None, timeout=None: (0, ""),
    )
    before = files(top)
    changed = (project / "Assets/Kit/Part.cs").relative_to(top.resolve()).as_posix()
    assert unity_editor.main([], host) == 0
    assert unity_procs.main(["status"], host) == 0
    assert unity_run.main(["validate"], host) == 0
    assert unity_run.main(["test"], host) == 0
    assert unity_report.main([], host) == 0
    assert unity_compile.main([changed], host) == 0
    assert unity_filter.main(["changed", changed, "--list"], host) == 0
    assert "edit: PartTests" in capsys.readouterr().out
    assert files(top) == before


def test_two_projects_need_a_choice(tmp_path, monkeypatch, capsys):
    for name in ("one", "two"):
        put(tmp_path, f"{name}/ProjectSettings/ProjectVersion.txt")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    host = common.Host(env={}, platform="linux", run=lambda args, cwd=None: (0, ""))
    assert unity_procs.main(["status"], host) == 2
    assert "pass --project DIR" in capsys.readouterr().out
    assert unity_procs.main(["status", "--project", "two"], host) == 0
