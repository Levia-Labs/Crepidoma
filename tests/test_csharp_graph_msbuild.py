"""csharp:graph over MSBuild files beyond the csproj: props, targets, imports and properties."""

from __future__ import annotations

import json

import csharp_graph
import pytest

BS = "\\"  # invented paths are built from pieces


def put(root, rel, text=""):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def project(body=""):
    return f"<Project>{body}</Project>"


def refs(include):
    return f'<ItemGroup><ProjectReference Include="{include}" /></ItemGroup>'


A, B = "..\\A\\A.csproj", "..\\B\\B.csproj"


@pytest.fixture
def tree(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    put(tmp_path, "Game.sln", 'Project = "Core.csproj"')
    put(tmp_path, "src/A/A.csproj", project())
    put(tmp_path, "src/B/B.csproj", project())

    def run(core="", **files):
        put(tmp_path, "src/Core/Core.csproj", project(core))
        for rel, text in files.items():
            put(tmp_path, rel.replace("__", "/").replace("_dot_", "."), text)
        code = csharp_graph.main(["--json"])
        out = capsys.readouterr().out
        return code, json.loads(out)["assemblies"]["Core"]["refs"] if out else [], out

    return run


@pytest.mark.parametrize(
    ("core", "files"),
    [
        (refs(f"{A};{B}"), {}),
        ("", {"src__Core__Directory_dot_Build_dot_props": project(refs(f"{A};{B}"))}),
        ("", {"src__Core__Directory_dot_Build_dot_targets": project(refs(f"{A};{B}"))}),
        ('<Import Project="..\\x.props" />', {"src__x_dot_props": project(refs(f"{A};{B}"))}),
        (
            "<PropertyGroup><Lib>..\\A</Lib></PropertyGroup>" + refs(f"$(Lib)\\A.csproj;{B}"),
            {},
        ),
        (
            '<Import Project="$(MSBuildThisFileDirectory)..\\x.props" />' + refs("$(Both)"),
            {"src__x_dot_props": project(f"<PropertyGroup><Both>{A};{B}</Both></PropertyGroup>")},
        ),
    ],
    ids=["split", "props", "targets", "import", "property", "property-from-import"],
)
def test_references_from_everywhere(tree, core, files):
    code, found, _ = tree(core, **files)

    assert (code, found) == (0, ["A", "B"])


@pytest.mark.parametrize(
    "core",
    [
        refs("$(Unknown)\\A.csproj"),
        '<Import Project="$(Unknown)\\x.props" />',
        '<Import Project="..\\missing.props" />',
        refs(f"..{BS}Nowhere{BS}N.csproj"),
        refs("@(Projects)"),
        '<ItemGroup><ProjectReference Remove="..\\A\\A.csproj" /></ItemGroup>',
    ],
    ids=["property", "import-property", "import-missing", "project-missing", "item", "remove"],
)
def test_unresolved_fails_with_or_without_rules(tree, core):
    code, _, out = tree(core)

    assert code == 3, out
    assert json.loads(out)["unresolved"]


def test_sdk_imports_are_no_gap(tree):
    body = '<Import Project="$(MSBuildToolsPath)\\Microsoft.CSharp.targets" />' + refs(A)

    assert tree(body)[:2] == (0, ["A"])
