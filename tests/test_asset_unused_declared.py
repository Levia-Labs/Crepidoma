"""Kinds a project declares free of references, and the byte search that still looks into them."""

import subprocess

import asset_unused
import pytest

YAML = "%YAML 1.1\n"


def guid(n):
    return f"{n:032x}"


def write(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


def add(root, assets):
    for number, (path, content) in enumerate(assets.items(), 100 + len(list(root.rglob("*.meta")))):
        write(root, {path: content, f"{path}.meta": f"guid: {guid(number)}\n"})


@pytest.fixture(params=("", "client app/Gra é"))
def project(request, tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    root = tmp_path / request.param
    write(root, {"ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.0.0f1\n"})
    monkeypatch.chdir(root)
    return root


def run(capsys, *argv):
    code = asset_unused.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def states(root, capsys, *argv):
    code, out = run(capsys, "--report", "out.txt", *argv)
    assert code == 0, out
    rows = (root / "out.txt").read_text(encoding="utf-8").splitlines()
    split = (row.split("\t") for row in rows if row.count("\t") == 2)
    return {path.removeprefix("Assets/"): state for state, _, path in split}


BLOB = b"\0\x01\x02"


def blobs(root):
    add(root, {"Assets/G/Dead.mat": YAML})
    names = ("a.bin", "b.bin", "c.bin", "d.scatter", "e.scatter", "f.dll")
    add(root, {f"Assets/Data/{name}": BLOB for name in names})


def test_without_the_setting_the_output_ends_with_the_kinds_and_the_setting(project, capsys):
    blobs(project)
    add(project, {f"Assets/Many/long_folder_name_{i}/f{i}.cfg": "x" for i in range(30)})
    code, out = run(capsys, "--report", "out.txt")
    lines = out.rstrip().splitlines()
    assert code == 0 and len(lines) <= 20 and len(out.encode()) <= 1100
    assert lines[-2].endswith(".bin 3, .scatter 2, .dll 1")
    assert 'no_references = [".bin", ".scatter", ".dll"]' in lines[-1]
    assert "--no-references" in lines[-1]
    report = (project / "out.txt").read_text(encoding="utf-8").rstrip().splitlines()
    assert report[-2:] == lines[-2:]


def test_declared_kinds_no_longer_block_and_are_counted(project, capsys):
    blobs(project)
    found = states(project, capsys, "--no-references", ".bin")
    assert found["G/Dead.mat"] == "unproven why=binary"
    out = run(capsys, "--no-references", ".bin")[1]
    assert "declared free of references: .bin (3 files)" in out and ".scatter 2" in out
    every = ["--no-references", ".BIN", "--no-references", "Assets/Data/*.scatter"]
    every += ["--no-references", ".dll"]
    assert states(project, capsys, *every)["G/Dead.mat"] == "unused"
    out = run(capsys, *every)[1]
    assert ".BIN (3 files)" in out and "Assets/Data/*.scatter (2 files)" in out
    assert "no_references =" not in out and "warn" not in out


def test_the_config_declares_them_and_the_argument_wins(project, capsys):
    blobs(project)
    top = project
    while not (top / ".git").exists():
        top = top.parent
    write(top, {"crepidoma.toml": '[asset]\nno_references = ["Assets/Data"]\n'})
    assert states(project, capsys)["G/Dead.mat"] == "unused"
    assert "Assets/Data (6 files)" in run(capsys)[1]
    assert states(project, capsys, "--no-references", ".bin")["G/Dead.mat"] != "unused"


def test_a_pattern_that_matches_nothing_is_a_warning(project, capsys):
    blobs(project)
    code, out = run(capsys, "--no-references", ".nothing")
    assert code == 0 and "warn: no_references matches no file: .nothing" in out


def test_an_unreadable_file_is_still_searched_for_ids_and_names(project, capsys):
    held = ("by_id.mat", "by_wide_id.mat", "by_name.txt", "by_wide_stem.txt", "be_stem.txt")
    named = (*held, "dead.txt")
    add(project, {f"Assets/G/{name}": YAML if name.endswith(".mat") else "x" for name in named})
    hits = (
        BLOB
        + guid(100).encode()
        + b"\0"
        + guid(101).upper().encode("utf-16-le")
        + b"\x07by_name.txt!"
        + "\0by_wide_stem\0".encode("utf-16-le")
        + "\0be_stem\0".encode("utf-16-be")
    )
    add(project, {"Assets/Data/hits.bin": hits})
    add(project, {"Assets/Data/self.bin": BLOB + b"self.bin\0"})
    for argv in ((), ("--no-references", ".bin")):
        found = states(project, capsys, *argv)
        assert [found[f"G/{n}"] for n in held] == ["unproven why=binary-hit"] * len(held), argv
    assert found["G/dead.txt"] == found["Data/self.bin"] == "unused"


def test_declaring_a_kind_keeps_the_other_doubts(project, capsys):
    add(project, {"Assets/G/Loose.shader": 'Shader "Game/Loose" {}\n'})
    code = 'class C { void F(string n) { Shader.Find("Game/" + n); } }\n'
    add(project, {"Assets/G/Code.cs": code, "Assets/G/blob.asset": BLOB})
    found = states(project, capsys, "--no-references", ".asset")
    assert found["G/Loose.shader"] == "unproven why=shader-find"


def test_a_binary_serialized_asset_is_never_suggested(project, capsys):
    add(project, {"Assets/G/blob.asset": BLOB, "Assets/G/a.bin": BLOB})
    lines = run(capsys)[1].rstrip().splitlines()
    assert ".asset 1" in lines[-2] and '[".bin"]' in lines[-1]
