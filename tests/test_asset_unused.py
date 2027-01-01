import io
import subprocess
import sys

import asset_unused
import pytest

LAYOUTS = ("", "client app/Gra é")
SCENES = "ProjectSettings/EditorBuildSettings.asset"


def guid(n):
    return f"{n:032x}"


def meta(n, extra=""):
    return f"fileFormatVersion: 2\nguid: {guid(n)}\n{extra}"


def ref(*numbers):
    return "".join(f"  m_Ref: {{fileID: 1, guid: {guid(n)}, type: 2}}\n" for n in numbers)


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def asset(files, path, n, text="%YAML 1.1\n", extra=""):
    files[path] = text
    files[f"{path}.meta"] = meta(n, extra)


def git_init(folder):
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)


def contents():
    files = {"ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.0.0f1\n"}
    asset(files, "Assets/Game/Used.mat", 1)
    asset(files, "Assets/Game/Holder.prefab", 2, "%YAML 1.1\n" + ref(1))
    asset(files, "Assets/Game/Old/Dead.mat", 3, "%YAML 1.1\n" + "x" * 3000)
    asset(files, "Assets/Game/Resources/Loaded.asset", 4)
    asset(files, "Assets/Game/Main.unity", 5)
    asset(files, "Assets/Game/Shipped.prefab", 6)
    asset(
        files,
        "Assets/Game/Groups/Group.asset",
        7,
        f"%YAML 1.1\n  m_SerializeEntries:\n  - m_GUID: {guid(6)}\n",
    )
    asset(files, "Assets/Game/Bundled.mat", 8, extra="assetBundleName: pack\n")
    asset(files, "Assets/Game/Lonely.cs", 9, "class Lonely {}\n")
    asset(files, "Assets/Game/ByName.txt", 10, "text")
    asset(files, "Assets/Game/Loader.cs", 11, 'class Loader { string a = "ByName.txt"; }\n')
    asset(files, "Assets/StreamingAssets/table.csv", 12, "a,b\n")
    asset(files, "Assets/Game/Atlas/Icon.png", 13, "png")
    asset(files, "Assets/Game/Sheet.spriteatlas", 14, "%YAML 1.1\n" + ref(15))
    files["Assets/Game/Atlas.meta"] = meta(15)
    asset(files, "Assets/Game/Zombie.shader", 16, 'Shader "Game/Zombie" {}\n')
    files["Assets/Game/NoMeta.bytes"] = "x"
    files[SCENES] = f"%YAML 1.1\n  m_Scenes:\n  - enabled: 1\n    guid: {guid(5)}\n"
    return files


@pytest.fixture(params=LAYOUTS)
def project(request, tmp_path, monkeypatch):
    git_init(tmp_path)
    root = tmp_path / request.param
    write(root, contents())
    monkeypatch.chdir(root)
    return root


def run(capsys, *argv):
    code = asset_unused.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def states(project, capsys, *argv):
    code, _ = run(capsys, "--report", "out.txt", *argv)
    assert code == 0
    found = {}
    for line in (project / "out.txt").read_text(encoding="utf-8").splitlines():
        if "\t" in line:
            state, _, path = line.split("\t")
            found[path.removeprefix("Assets/")] = state
    return found


def test_every_asset_gets_a_state_in_the_shared_words(project, capsys):
    found = states(project, capsys)
    assert found["Game/Used.mat"] == "used"
    assert found["Game/Old/Dead.mat"] == "unused"
    assert found["Game/Resources/Loaded.asset"] == "unproven why=resources"
    assert found["Game/Main.unity"] == "unproven why=build-list"
    assert found["Game/Shipped.prefab"] == "unproven why=addressables"
    assert found["Game/Bundled.mat"] == "unproven why=bundle"
    assert found["Game/Lonely.cs"] == "unproven why=compiled"
    assert found["Game/ByName.txt"] == "used"
    assert found["StreamingAssets/table.csv"] == "unproven why=streaming"
    assert found["Game/Atlas/Icon.png"] == "unproven why=folder"
    assert found["Game/NoMeta.bytes"] == "unproven why=no-meta"
    assert found["Game/Zombie.shader"] == "unused"
    assert not any(path.endswith(".meta") for path in found)


def test_the_summary_is_short_and_nothing_is_deleted(project, capsys):
    before = sorted(p for p in project.rglob("*") if ".git" not in p.parts)
    code, out = run(capsys)
    assert code == 0
    assert "Old" in out and "KB" in out and "nothing was deleted" in out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1100
    assert sorted(p for p in project.rglob("*") if ".git" not in p.parts) == before


def test_a_binary_file_makes_the_unreferenced_unproven(project, capsys):
    (project / "Assets/Game/Baked.asset").write_bytes(b"\0\1\2binary")
    write(project, {"Assets/Game/Baked.asset.meta": meta(20)})
    found = states(project, capsys)
    assert found["Game/Old/Dead.mat"] == "unproven why=binary"
    assert found["Game/Used.mat"] == "used"


def test_a_submodule_makes_the_unreferenced_unproven(project, capsys, tmp_path):
    link = "Assets/Game/Lib"
    entry = f"160000,{'1' * 40},{(project / link).relative_to(tmp_path).as_posix()}"
    subprocess.run(["git", "update-index", "--add", "--cacheinfo", entry], cwd=tmp_path, check=True)
    assert states(project, capsys)["Game/Old/Dead.mat"] == "unproven why=submodule"
    assert "not searched: submodule" in run(capsys)[1]


def test_under_narrows_the_candidates_not_the_search(project, capsys):
    found = states(project, capsys, "--under", "Assets/Game")
    assert found["Game/Used.mat"] == "used" and "StreamingAssets/table.csv" not in found


def test_nothing_looked_at_is_not_a_pass(project, capsys):
    (project / "Assets/Empty").mkdir()
    code, out = run(capsys, "--under", "Assets/Empty")
    assert code == 1 and "nothing was checked" in out
    assert run(capsys, "--under", "Assets/Gone")[0] == 2


def test_output_survives_a_console_that_cannot_encode(project, monkeypatch):
    write(project, {"Assets/Game/żółw/a.txt": "x", "Assets/Game/żółw/a.txt.meta": meta(30)})
    buffer = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buffer, encoding="cp1252"))
    assert asset_unused.main([]) == 0
    sys.stdout.flush()
    assert b"\\u017c" in buffer.getvalue()


def test_inherited_git_variables_do_not_redirect_it(project, capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "no-index"))
    assert states(project, capsys)["Game/Used.mat"] == "used"
