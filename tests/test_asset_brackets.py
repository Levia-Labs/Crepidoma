"""Folder names holding glob characters, in every asset tool that takes a folder."""

import subprocess

import asset_common as ac
import asset_index as ai
import asset_meta
import asset_move
import asset_ref
import asset_shader_usage
import asset_shaders
import pytest

GAME, OTHER = "Assets/[Game]", "Assets/Other"
G_MAT, G_SHADER, G_CS, G_OTHER = "a" * 32, "b" * 32, "c" * 32, "d" * 32


def git(root, *args):
    base = ["git", "-c", "user.name=t", "-c", "user.email=t"]
    done = subprocess.run([*base, *args], cwd=root, check=True, capture_output=True, text=True)
    return done.stdout


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture(params=("", "client app/Gra [1]"))
def project(request, tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    root = tmp_path / request.param
    # 2100000 is Unity's own local file id of a material.
    material = f"%YAML 1.1\n--- !u!21 &2100000\n  m_Shader: {{fileID: 1, guid: {G_SHADER}}}\n"
    files = {
        "ProjectSettings/ProjectVersion.txt": "v\n",
        f"{GAME}.meta": f"guid: {'1' * 32}\n",
        f"{GAME}/m.mat": material,
        f"{GAME}/m.mat.meta": f"guid: {G_MAT}\n",
        f"{GAME}/s.shader": 'Shader "Game/S" { }\n',
        f"{GAME}/s.shader.meta": f"guid: {G_SHADER}\n",
        f"{GAME}/c.cs": "class C { }\n",
        f"{GAME}/c.cs.meta": f"guid: {G_CS}\n",
        f"{OTHER}.meta": f"guid: {'2' * 32}\n",
        f"{OTHER}/p.prefab": f"%YAML 1.1\n m: {{fileID: 1, guid: {G_MAT}}}\n",
        f"{OTHER}/p.prefab.meta": f"guid: {G_OTHER}\n",
    }
    write(root, files)
    roots = f'["{GAME}", "{OTHER}"]'
    config = f"[asset]\nroots = {roots}\nmeta_roots = {roots}\n"
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    monkeypatch.chdir(tmp_path)
    return root


def test_the_index_sees_both_folders(project):
    cfg = ac.load_config()
    found = ai.load_index(project, cfg)
    assert found.guid_of(f"{GAME}/m.mat") == G_MAT
    assert found.guid_of(f"{OTHER}/p.prefab") == G_OTHER


@pytest.mark.parametrize("argv", [[], ["--staged"]])
def test_meta_finds_a_duplicate_inside_brackets(project, capsys, argv):
    assert asset_meta.main([]) == 0
    write(project, {f"{GAME}/d.cs": "x", f"{GAME}/d.cs.meta": f"guid: {G_CS}\n"})
    git(project, "add", "-A")
    capsys.readouterr()
    assert asset_meta.main(argv) == 1
    out = capsys.readouterr().out
    assert f"duplicate {G_CS}" in out
    assert "guidless" not in out


@pytest.mark.parametrize("argv", [[], ["--kinds", "prefab"]])
def test_refs_across_the_two_folders(project, capsys, argv):
    assert asset_ref.main(["refs", f"{GAME}/m.mat", *argv]) == 0
    assert capsys.readouterr().out.splitlines()[1] == f"1 {OTHER}/p.prefab"


def test_refs_names_a_binary_file_inside_brackets(project, capsys):
    (project / f"{GAME}/b.asset").write_bytes(b"\x00\x01")
    assert asset_ref.main(["refs", G_MAT]) == 0
    assert "warn: 1 binary files not searched" in capsys.readouterr().out


@pytest.mark.parametrize("pattern", [f"{GAME}/*.cs", f"{GAME}/c.cs"])
def test_move_takes_an_existing_folder_name_literally(project, pattern):
    write(project, {"Assets/G/g.cs": "x"})
    git(project, "add", "-A")
    assert asset_move.main(["--to", f"{GAME}/sub", pattern, "--apply"]) == 0
    assert (project / f"{GAME}/sub/c.cs.meta").is_file()
    assert (project / "Assets/G/g.cs").is_file()


def test_shader_tools_see_the_folder(project, capsys):
    assert asset_shaders.main(["--root", GAME]) == 0
    assert "unused 0" in capsys.readouterr().out
    assert asset_shader_usage.main(["Game/S", "--folder", GAME]) == 0
    assert f"used refs=1 files=1 code=0 {GAME}/m.mat" in capsys.readouterr().out
