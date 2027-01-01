import json
import subprocess

import asset_shader_dups
import asset_shader_scan
import asset_shader_usage
import asset_shaders
import pytest

SHADER_G, USED_G, DEAD_G, PREFAB_G = "1" * 32, "2" * 32, "3" * 32, "4" * 32


# 2100000 and 4800000 are Unity's own local file ids of a material and a shader.
def material(name):
    return (
        "%YAML 1.1\n--- !u!21 &2100000\nMaterial:\n"
        f"  m_Name: {name}\n  m_Shader: {{fileID: 4800000, guid: {SHADER_G}, type: 3}}\n"
    )


LAYOUTS = ("", "client app/Gra é")  # repo root, and nested with a space


@pytest.fixture(params=LAYOUTS)
def project(request, tmp_path, monkeypatch):
    files = {
        "ProjectSettings/ProjectVersion.txt": "v\n",
        "Assets/Game/Leaf.shader": 'Shader "Game/Leaf" { SubShader { Pass {} } }\n',
        "Assets/Game/Leaf.shader.meta": f"guid: {SHADER_G}\n",
        "Assets/Game/Lost.shader": 'Shader "Game/Lost" { }\n',
        "Assets/Game/Lost.shader.meta": f"guid: {'5' * 32}\n",
        "Assets/Plugins/P.shader": 'Shader "Vendor/P" { }\n',
        "Assets/Plugins/P.shader.meta": f"guid: {'6' * 32}\n",
        "Assets/Game/used.mat": material("used"),
        "Assets/Game/used.mat.meta": f"guid: {USED_G}\n",
        "Assets/Game/dead.mat": material("dead"),
        "Assets/Game/dead.mat.meta": f"guid: {DEAD_G}\n",
        "Assets/Game/p.prefab": f"%YAML 1.1\n m: {{fileID: 2100000, guid: {USED_G}}}\n",
        "Assets/Game/p.prefab.meta": f"guid: {PREFAB_G}\n",
        "Assets/Game/Bin.unity": "\x00\x01binary",
        "Assets/Game/A.cs": 'class A { string s = "Game/Leaf"; }\n',
    }
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    root = tmp_path / request.param
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    config = '[asset]\nthird_party = ["Packages", "Plugins"]\n'
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return root


def test_inventory_summarises_and_reports(project, tmp_path, capsys):
    (project / "Assets/Game/Bin.unity").unlink()
    assert asset_shaders.main(["--report", "out/inv.json"]) == 0
    assert "unused 1 (Lost)" in capsys.readouterr().out
    rows = json.loads((tmp_path / "out/inv.json").read_text(encoding="utf-8"))["shaders"]
    by_name = {r["name"]: r for r in rows}
    assert set(by_name) == {"Game/Leaf", "Game/Lost"}
    assert by_name["Game/Leaf"]["materials"] == 2
    assert by_name["Game/Leaf"]["code_refs"] == 1
    assert asset_shaders.main(["--all", "--report", "out/inv.md"]) == 0
    assert "Vendor/P" in (tmp_path / "out/inv.md").read_text(encoding="utf-8")
    (project / "Assets/None").mkdir()
    assert asset_shaders.main(["--root", "Assets/None"]) == 1


def test_usage_marks_dead_materials_and_warns_on_binary(project, capsys):
    assert asset_shader_usage.main(["Leaf"]) == 0
    out = capsys.readouterr().out
    assert "materials=2 dead=0 unproven=1" in out
    assert "unproven refs=0 files=0 code=0 why=binary Assets/Game/dead.mat" in out
    assert "used refs=1 files=1 code=0 Assets/Game/used.mat" in out
    assert "warn: binary, not searched: 1 .unity (Bin)" in out
    assert asset_shader_usage.main([SHADER_G, "--dead"]) == 0
    assert "used.mat" not in capsys.readouterr().out
    assert asset_shader_usage.main(["Nope"]) == 1


def test_addressable_folder_entry_keeps_a_material(project, capsys):
    folder = "7" * 32
    (project / "Assets/Game.meta").write_text(f"guid: {folder}\n", encoding="utf-8")
    group = project / "Assets/Any Where/g.asset"
    group.parent.mkdir(parents=True)
    group.write_text(f"%YAML 1.1\n  m_SerializeEntries:\n  - m_GUID: {folder}\n", encoding="utf-8")
    assert asset_shader_usage.main(["Game/Leaf"]) == 0
    assert "dead=0 unproven=0" in capsys.readouterr().out


def test_dups_groups_materials_equal_but_for_name(project, capsys):
    assert asset_shader_dups.main([]) == 1
    out = capsys.readouterr().out
    assert "dup-groups=1 removable=1" in out
    assert "Assets/Game/dead.mat" in out
    (project / "Assets/None").mkdir()
    assert asset_shader_dups.main(["--folder", "Assets/None"]) == 0


def test_fingerprint_ignores_name_and_line_endings_only():
    body = material("a")
    other = material("b").replace("\n", "\r\n")
    assert asset_shader_dups.fingerprint(body) == asset_shader_dups.fingerprint(other)
    assert asset_shader_dups.fingerprint(body) != asset_shader_dups.fingerprint(body + "x: 1\n")


def test_any_project_setting_keeps_a_shader(project, capsys):
    settings = project / "ProjectSettings/Any.asset"
    settings.write_text(
        f"%YAML 1.1\n  - {{fileID: 4800000, guid: {'5' * 32}, type: 3}}\n", encoding="utf-8"
    )
    assert asset_shaders.main([]) == 0
    assert "unused 0" in capsys.readouterr().out


def add(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def usage(capsys, *argv):
    assert asset_shader_usage.main(["Game/Leaf", *argv]) == 0
    return capsys.readouterr().out


def test_dead_only_when_nothing_can_reach_it(project, capsys):
    (project / "Assets/Game/Bin.unity").unlink()
    assert "dead refs=0 files=0 code=0 Assets/Game/dead.mat" in usage(capsys)
    add(project, {"Assets/x.asmdef": f'["GUID:{DEAD_G}"]\n'})
    assert "used refs=1 files=1 code=0 Assets/Game/dead.mat" in usage(capsys)


@pytest.mark.parametrize("literal", ["Mats/Glow", "Glow"])
def test_resources_paths_are_relative_to_any_resources_folder(project, capsys, literal):
    (project / "Assets/Game/Bin.unity").unlink()
    glow = "Assets/Deep/Resources/Mats/Glow.mat"
    add(project, {glow: material("Glow"), f"{glow}.meta": f"guid: {'8' * 32}\n"})
    assert f"why=resources {glow}" in usage(capsys)
    assert "Glow" not in usage(capsys, "--dead")
    add(project, {"Assets/B.cs": f'Resources.Load<Material>("{literal}");\n'})
    assert f"used refs=0 files=0 code=1 {glow}" in usage(capsys)


def test_a_bundled_material_is_unproven(project, capsys):
    (project / "Assets/Game/Bin.unity").unlink()
    add(project, {"Assets/Game.meta": f"guid: {'9' * 32}\n  assetBundleName: extra\n"})
    assert "why=bundle Assets/Game/dead.mat" in usage(capsys)


def test_materials_embedded_in_other_assets_count(project, capsys, tmp_path):
    (project / "Assets/Game/Bin.unity").unlink()
    body = material("inside").replace("%YAML 1.1\n", "%YAML 1.1\n--- !u!1 &1\nGameObject:\n")
    add(project, {"Assets/Game/m.asset": body, "Assets/Game/m.asset.meta": f"guid: {'8' * 32}\n"})
    not_one = f"%YAML 1.1\n--- !u!114 &1\n  m_Shader: {{fileID: 1, guid: {SHADER_G}}}\n"
    add(project, {"Assets/Game/script.asset": not_one})
    out = usage(capsys)
    assert "materials=3 dead=1 unproven=1" in out
    assert "why=embedded Assets/Game/m.asset" in out
    assert asset_shaders.main(["--report", str(tmp_path / "i.json")]) == 0
    rows = json.loads((tmp_path / "i.json").read_text(encoding="utf-8"))["shaders"]
    assert {r["name"]: r["materials"] for r in rows}["Game/Leaf"] == 3


@pytest.mark.parametrize(
    ("tool", "argv"),
    [
        (asset_shader_usage, ["Leaf", "--folder", "Assets/Gmae"]),
        (asset_shader_dups, ["--folder", "Assets/Gmae"]),
        (asset_shaders, ["--root", "Assets/Gmae"]),
    ],
)
def test_a_mistyped_folder_is_a_usage_error(project, capsys, tool, argv):
    assert tool.main(argv) == 2
    assert "Assets/Gmae" in capsys.readouterr().err


def test_a_quote_character_before_a_literal_does_not_hide_it(project):
    add(project, {"Assets/B.cs": """char q = '"'; var m = Find("Leaf" + "x");\n"""})
    found = asset_shader_scan.literal_hits(project, {"Leaf", "Game/Leaf", "absent"})
    assert found == {"Leaf": ["Assets/B.cs"], "Game/Leaf": ["Assets/Game/A.cs"]}
