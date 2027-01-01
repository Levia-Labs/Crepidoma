"""csharp:inspect: reports that prove nothing fail, and the baseline only shrinks."""

from __future__ import annotations

import json
import subprocess

import csharp_inspect
import pytest

ISSUE = '<Issue TypeId="{rule}" File="src\\A.cs" Offset="0-1" Line="3" Message="Unused {n}" />'


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def xml(rules=(), solution="Game.sln", project="Game"):
    issues = "".join(ISSUE.format(rule=rule, n=n) for n, rule in enumerate(rules))
    body = f'<Project Name="{project}">{issues}</Project>' if rules else ""
    head = f"<Information><Solution>{solution}</Solution></Information>"
    return f"<Report>{head}<IssueTypes /><Issues>{body}</Issues></Report>"


def sarif(folder, rules=()):
    place = {"artifactLocation": {"uri": "src/A.cs"}, "region": {"startLine": 3}}
    run = {
        "tool": {"driver": {"name": "InspectCode"}},
        "originalUriBaseIds": {"solutionDir": {"uri": folder.as_uri() + "/"}},
        "results": [
            {"ruleId": r, "message": {"text": "x"}, "locations": [{"physicalLocation": place}]}
            for r in rules
        ],
    }
    return json.dumps({"runs": [run]})


@pytest.fixture(params=["", "apps/My Ünit"], ids=["root", "nested"])
def project(request, tmp_path, monkeypatch):
    root = tmp_path / request.param
    put(root, "Game.sln", 'Project("{0}") = "Game", "src\\Game.csproj", "{0}"\nEndProject\n')
    put(root, "src/Game.csproj", "<Project />")
    put(root, "jb", "")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, capture_output=True)
    monkeypatch.chdir(tmp_path)
    ran = {"xml": xml(), "log": "Inspecting Game.csproj\n", "code": 0}

    def execute(command, cwd):
        output = next(a for a in command if a.startswith("--output=")).removeprefix("--output=")
        if ran["xml"] is not None:
            put(cwd, output, ran["xml"])
        return subprocess.CompletedProcess(command, ran["code"], ran["log"], "")

    monkeypatch.setattr(csharp_inspect, "execute", execute)

    def run(*args):
        base = ["--project", request.param or ".", "--baseline", "inspect.baseline"]
        return csharp_inspect.main([*base, "--inspectcode", str(root / "jb"), *args])

    return root, ran, run


def test_clean_run_creates_a_baseline_and_passes(project, capsys):
    _, _, run = project

    assert run() == 2
    assert run("--update-baseline") == 0
    assert run() == 0
    assert "0 findings of 0 rules, 1 projects" in capsys.readouterr().out


def test_growth_fails_and_never_raises_the_baseline(project, capsys):
    root, ran, run = project
    put(root, "inspect.baseline", "1 UnusedField\n")
    ran["xml"] = xml(["UnusedField", "UnusedField", "NewRule"])

    assert run("--update-baseline") == 1
    out = capsys.readouterr().out
    assert "grew: UnusedField 2 > 1" in out and "grew: NewRule 1 > 0" in out
    assert "src/A.cs:3: NewRule" in out
    assert (root / "inspect.baseline").read_text(encoding="utf-8") == "1 UnusedField\n"


def test_fewer_findings_pass_and_shrink_on_request(project):
    root, ran, run = project
    put(root, "inspect.baseline", "3 UnusedField\n2 Gone\n")
    ran["xml"] = xml(["UnusedField"])

    assert run() == 0
    assert run("--update-baseline") == 0
    rows = (root / "inspect.baseline").read_text(encoding="utf-8").splitlines()
    assert rows[1:] == ["1 UnusedField"]


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ({"xml": None}, "no report"),
        ({"log": "No files to inspect were found.\n"}, "inspected none"),
        ({"xml": xml(solution="Other.sln")}, "another solution"),
        ({"xml": xml(["R"], project="Stranger")}, "another solution"),
        ({"xml": "<Report"}, "not a readable report"),
        ({"xml": '<!DOCTYPE x [<!ENTITY a "b">]><Report/>'}, "DOCTYPE"),
        ({"code": 3}, "exit 3"),
    ],
)
def test_reports_that_prove_nothing_fail(project, capsys, change, said):
    root, ran, run = project
    put(root, "inspect.baseline", "9 R\n")
    ran.update(change)

    assert run() == 1
    assert said in capsys.readouterr().out


def test_solution_without_projects_fails(project, capsys):
    root, _, run = project
    put(root, "inspect.baseline")
    put(root, "Game.sln", "")

    assert run() == 1
    assert "lists no project" in capsys.readouterr().out


def test_given_reports(project, capsys, tmp_path):
    root, _, run = project
    put(root, "inspect.baseline", "1 R\n")
    given = tmp_path / "given report.sarif"
    args = ("--input", str(given))

    assert run(*args) == 1
    given.write_text(sarif(root, ["R"]), encoding="utf-8")
    assert run(*args) == 0
    given.write_text(sarif(root), encoding="utf-8")
    assert run(*args) == 1
    given.write_text(sarif(root / "src", ["R"]), encoding="utf-8")
    assert run(*args) == 1
    assert "another folder" in capsys.readouterr().out
    given.write_text(xml(), encoding="utf-8")
    assert run(*args) == 1


def test_include_limits_what_counts(project, capsys):
    root, ran, run = project
    put(root, "inspect.baseline")
    put(root, "lib/B.cs")
    ran["xml"] = xml(["R"])

    assert run("--include", "lib") == 0
    assert run("--include", "src") == 1
    assert run("--include", "nowhere") == 2


def test_missing_tool_is_named(project, capsys, monkeypatch, tmp_path):
    root, _, _ = project
    put(root, "inspect.baseline")
    monkeypatch.setattr(csharp_inspect.shutil, "which", lambda *a, **k: None)
    monkeypatch.delenv(csharp_inspect.ENV, raising=False)
    monkeypatch.chdir(root)

    assert csharp_inspect.main(["--baseline", "inspect.baseline"]) == 2
    assert "--inspectcode" in capsys.readouterr().err
