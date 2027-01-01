import json
import subprocess
from pathlib import Path

import asset_shader_parse as sp
import asset_shader_usage
import asset_shaders
import pytest

BASE_G, TOP_G = "1" * 32, "2" * 32
LAYOUTS = ("", "client app/Gra é")  # repo root, and nested with a space


def add(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def shader(path, name, guid, body=""):
    return {path: f'Shader "{name}" {{\n{body}\n}}\n', f"{path}.meta": f"guid: {guid}\n"}


@pytest.fixture(params=LAYOUTS)
def project(request, tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    root = tmp_path / request.param
    add(root, {"ProjectSettings/ProjectVersion.txt": "v\n"})
    add(root, shader("Assets/Game/Base.shader", "Game/Base", BASE_G))
    monkeypatch.chdir(tmp_path)
    return root


def row(capsys, tmp_path, name="Game/Base"):
    assert asset_shaders.main(["--report", str(tmp_path / "i.json")]) == 0
    capsys.readouterr()
    rows = json.loads((tmp_path / "i.json").read_text(encoding="utf-8"))["shaders"]
    return next(r for r in rows if r["name"] == name)


def top(body):
    return shader("Assets/Game/Top.shader", "Game/Top", TOP_G, body)


def test_a_shader_nothing_reaches_is_unused(project, tmp_path, capsys):
    assert row(capsys, tmp_path)["state"] == "unused"
    assert asset_shader_usage.main(["Game/Base"]) == 0
    assert "-> unused" in capsys.readouterr().out


@pytest.mark.parametrize(
    "body",
    [
        'SubShader { UsePass "Game/Base/FORWARD" }',
        'SubShader { usepass "game/base/Shadow" }',
        'Fallback "Game/Base"',
        'FallBack "Game/Base"',
        'Dependency "BaseMapShader" = "Game/Base"',
    ],
)
def test_a_shader_another_one_needs_is_used_with_it(project, tmp_path, capsys, body):
    add(project, top(body))
    assert row(capsys, tmp_path)["state"] == "unused"  # its only user is unused too
    add(project, {"Assets/Game/A.cs": 'var s = Shader.Find("Game/Top");\n'})
    assert row(capsys, tmp_path)["state"] == "used"
    assert asset_shader_usage.main(["Game/Base"]) == 0
    out = capsys.readouterr().out
    assert "shaders=1" in out and "-> used" in out


def test_a_commented_dependency_and_a_custom_editor_do_not_count(project, tmp_path, capsys):
    add(project, top('// Fallback "Game/Base"\nCustomEditor "Game/Base"'))
    add(project, {"Assets/Game/A.cs": 'var s = Shader.Find("Game/Top");\n'})
    assert row(capsys, tmp_path)["state"] == "unused"


@pytest.mark.parametrize(
    ("files", "why"),
    [
        (shader("Assets/Resources/Base.shader", "Game/Base", BASE_G), "resources"),
        ({"Assets/Game.meta": "guid: " + "9" * 32 + "\n  assetBundleName: x\n"}, "bundle"),
        ({"Assets/Game/Bin.unity": "\x00\x01"}, "binary"),
        ({"Assets/Game/B.cs": "var s = Shader.Find(name);\n"}, "shader-find"),
        ({"Assets/Game/B.cs": 'var s = Shader.Find("Game/" + name);\n'}, "shader-find"),
        ({"Assets/Game/B.cs": "var all = names.Select(Shader.Find);\n"}, "shader-find"),
    ],
)
def test_unproven_when_something_may_reach_it(project, tmp_path, capsys, files, why):
    if why == "resources":
        (project / "Assets/Game/Base.shader").unlink()
        (project / "Assets/Game/Base.shader.meta").unlink()
    add(project, files)
    found = row(capsys, tmp_path)
    assert (found["state"], found["why"]) == ("unproven", why)
    assert asset_shader_usage.main(["Game/Base"]) == 0
    assert f"-> unproven why={why}" in capsys.readouterr().out
    assert asset_shaders.main([]) == 0
    assert "unused 0; unproven 1" in capsys.readouterr().out


@pytest.mark.parametrize(
    "files",
    [
        {"Assets/Game/x.prefab": f"%YAML 1.1\n s: {{fileID: 4800000, guid: {BASE_G}}}\n"},
        {"Assets/Any/g.asset": f"%YAML 1.1\n m_SerializeEntries:\n - m_GUID: {BASE_G}\n"},
        {
            "Assets/Any/g.asset": f"%YAML 1.1\n m_SerializeEntries:\n - m_GUID: {'7' * 32}\n",
            "Assets/Game.meta": f"guid: {'7' * 32}\n",
        },
    ],
)
def test_references_and_addressables_make_it_used(project, tmp_path, capsys, files):
    add(project, files)
    assert row(capsys, tmp_path)["state"] == "used"
    assert asset_shader_usage.main(["Game/Base"]) == 0
    assert "-> used" in capsys.readouterr().out


def test_dependencies_are_read_from_shaderlab_only():
    text = 'Fallback Off\n/* UsePass "A/B/C" */\nUsePass "X/Y/PASS"\nFallback "Z"\n'
    assert sp.dependencies(text) == {"x/y", "z"}


def submodule(project, path):
    (project / path).mkdir(parents=True, exist_ok=True)
    top = Path.cwd()  # the repository: --cacheinfo takes paths from there
    entry = f"160000,{'a' * 40},{(project / path).relative_to(top).as_posix()}"
    subprocess.run(["git", "update-index", "--add", "--cacheinfo", entry], cwd=top, check=True)


@pytest.mark.parametrize("path", ["Assets/Ext", "Packages/ext", "ProjectSettings/ext"])
def test_a_submodule_is_named_and_nothing_is_unused(project, tmp_path, capsys, path):
    add(project, {"Assets/Game/m.mat": f"%YAML\n--- !u!21 &1\n m_Shader: {{guid: {BASE_G}}}\n"})
    add(project, {"Assets/Game/m.mat.meta": f"guid: {'8' * 32}\n"})
    add(project, shader("Assets/Game/Top.shader", "Game/Top", TOP_G))
    submodule(project, path)
    assert row(capsys, tmp_path, "Game/Top")["why"] == "submodule"
    assert asset_shaders.main([]) == 0
    out = capsys.readouterr().out
    assert "unused 0" in out and f"not searched: submodule {path}" in out
    assert asset_shader_usage.main(["Game/Base", "--dead"]) == 0
    out = capsys.readouterr().out
    assert "dead=0 unproven=1" in out and path in out
    assert asset_shader_usage.main(["Game/Top"]) == 0
    assert "-> unproven why=submodule" in capsys.readouterr().out
    assert asset_shader_usage.main(["Nope"]) == 1
    assert path in capsys.readouterr().out


def test_a_submodule_outside_the_searched_folders_changes_nothing(project, tmp_path, capsys):
    submodule(project, "tooling")
    assert row(capsys, tmp_path)["state"] == "unused"
