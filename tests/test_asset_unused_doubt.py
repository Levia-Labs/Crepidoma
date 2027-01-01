"""Ways an asset is reached that the GUID index does not show: never unused then."""

import gzip
import json
import subprocess

import asset_unused
import pytest

BS, DRIVE = "\\", "C:"  # invented paths are built from pieces

YAML = "%YAML 1.1\n"


def guid(n):
    return f"{n:032x}"


def meta(n):
    return f"fileFormatVersion: 2\nguid: {guid(n)}\n"


def ref(number):
    return f"  m_Ref: {{fileID: 1, guid: {guid(number)}, type: 2}}\n"


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def git_init(folder):
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)


def run(capsys, *argv):
    code = asset_unused.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def states(project, capsys):
    code, out = run(capsys, "--report", "out.txt")
    assert code == 0, out
    rows = (project / "out.txt").read_text(encoding="utf-8").splitlines()
    split = (row.split("\t") for row in rows if "\t" in row)
    return {path.removeprefix("Assets/"): state for state, _, path in split}


@pytest.fixture(params=("", "client app/Gra é"))
def project(request, tmp_path, monkeypatch):
    git_init(tmp_path)
    root = tmp_path / request.param
    write(root, {"ProjectSettings/ProjectVersion.txt": "m_EditorVersion: 6000.0.0f1\n"})
    monkeypatch.chdir(root)
    return root


def add(root, assets):
    """path -> text or bytes, each with a .meta of its own."""
    for number, (path, content) in enumerate(assets.items(), 100 + len(list(root.rglob("*.meta")))):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        write(root, {f"{path}.meta": meta(number)})


def binary_string(text):
    raw = text.encode("utf-8")
    return b"S" + len(raw).to_bytes(4, "little") + raw


BINARY_FBX = (
    b"Kaydara FBX Binary  \x00\x1a\x00\xe8\x1c\x00\x00"
    + binary_string(f"..{BS}old{BS}from binary.png")
    + binary_string("Stone Wall\x00\x01Material")
    + bytes(range(256))
)
GLB_JSON = json.dumps({"images": [{"uri": "in%20glb.png"}]}).encode()
MODELS = {
    "Assets/M/a.obj": "mtllib wood.mtl\nusemtl Plank\n",
    "Assets/M/wood.mtl": "newmtl Plank\nmap_Kd -s 1 1 1 my bark.png\n",
    "Assets/M/text.fbx": f'RelativeFilename: "..{BS}{BS}tex{BS}{BS}from text.tga"\n'
    'Model: "Material::Oak"\n',
    "Assets/M/bin.fbx": BINARY_FBX,
    "Assets/M/c.dae": "<init_from>./tex/from%20dae.png</init_from>",
    "Assets/M/d.gltf": json.dumps({"images": [{"uri": "from%20gltf.jpg"}]}),
    "Assets/M/e.glb": b"glTF\x02\x00\x00\x00" + GLB_JSON,
    "Assets/M/f.blend": gzip.compress(b"BLENDER\x00//textures\\from blend.png\x00"),
    "Assets/M/g.ma": f'setAttr ".ftn" -type "string" "{DRIVE}/old/place/from maya.exr";\n',
}
NAMED = (
    "my bark.png",
    "from text.psd",  # Unity finds a texture by name, whatever the extension
    "from binary.png",
    "from dae.png",
    "from gltf.jpg",
    "in glb.png",
    "from blend.png",
    "from maya.exr",
    "Plank.mat",
    "Oak.mat",
    "Stone Wall.mat",
)


def test_names_inside_model_sources_count(project, capsys):
    add(project, MODELS)
    add(project, {f"Assets/T/{name}": YAML for name in NAMED})
    add(project, {"Assets/T/alone.png": "png", "Assets/T/Alone.mat": YAML})
    found = states(project, capsys)
    for name in (*(f"T/{n}" for n in NAMED), "M/wood.mtl"):
        assert found[name] == "unproven why=model", name
    assert found["T/alone.png"] == found["T/Alone.mat"] == "unused"


@pytest.mark.parametrize(
    ("model", "content"),
    [
        ("chair.max", b"\xd0\xcf\x11\xe0\x00\x00"),
        ("chair.blend", b"\x28\xb5\x2f\xfd\x00\x00"),  # Zstandard: no reader in the library
        ("chair.c4d", b"\x00\x01"),
    ],
)
def test_a_model_that_cannot_be_searched_keeps_what_unity_would_find(
    project, capsys, model, content
):
    add(project, {f"Assets/Set/Props/{model}": content})
    near = (
        "Set/Props/seat.png",
        "Set/Props/Textures/deep/leg.png",
        "Set/Textures/wood.png",
        "Textures/top.png",
        "Set/Props/Materials/paint.mat",
    )
    far = ("Other/far.png", "Set/Props/notes.txt", "Set/Props/Sub/under.png")
    add(
        project, {f"Assets/{p}": "x" if p.endswith(("png", "txt")) else YAML for p in (*near, *far)}
    )
    found = states(project, capsys)
    assert [found[p] for p in near] == ["unproven why=model"] * len(near)
    assert [found[p] for p in far] == ["unused"] * len(far)


def test_ignored_files_are_searched_as_referrers(project, capsys):
    add(project, {"Assets/Game/Ref.mat": YAML, "Assets/Game/named.txt": "x"})
    add(project, {"Assets/Game/Dead.mat": YAML})
    write(project, {".gitignore": "Local/\n"})
    held = guid(100)  # the first asset added to this project
    assert held in (project / "Assets/Game/Ref.mat.meta").read_text(encoding="utf-8")
    write(
        project,
        {
            "Assets/Local/Own.prefab": YAML + ref(100),
            "Assets/Local/Own.cs": 'class Own { string a = "named.txt"; }\n',
        },
    )
    found = states(project, capsys)
    assert found["Game/Ref.mat"] == "used" and found["Game/named.txt"] == "used"
    assert found["Game/Dead.mat"] == "unused"
    assert not any(path.startswith("Local/") for path in found), "ignored files are not candidates"
    (project / "Assets/Local/blob.asset").write_bytes(b"\0\1binary")
    assert states(project, capsys)["Game/Dead.mat"] == "unproven why=binary"
    assert "Assets/Local/blob.asset" in run(capsys)[1]


def test_a_repository_inside_the_project_is_named_and_not_trusted(project, capsys):
    add(project, {"Assets/Game/Dead.mat": YAML})
    write(project, {"Assets/Vendor/code.cs": "class A {}\n"})
    git_init(project / "Assets/Vendor")
    assert states(project, capsys)["Game/Dead.mat"] == "unproven why=nested-repo"
    assert "Assets/Vendor" in run(capsys)[1]


def test_an_include_target_of_any_extension_is_used(project, capsys):
    lines = ['#include "Lib/noise.txt"', '  #include_with_pragmas "Assets/Other/abs.inc"']
    lines += ['#include "../Other/up.cfg"', '#include "shared.cfg"']
    add(project, {"Assets/Shaders/Main.hlsl": "\n".join(lines) + "\n"})
    targets = ("Shaders/Lib/noise.txt", "Other/abs.inc", "Other/up.cfg", "Far/shared.cfg")
    add(project, {f"Assets/{p}": "x" for p in (*targets, "Far/none.cfg")})
    found = states(project, capsys)
    assert [found[p] for p in targets[:3]] == ["used"] * 3
    assert found["Far/shared.cfg"] == "unproven why=include"
    assert found["Far/none.cfg"] == "unused"


@pytest.mark.parametrize("tracked", [False, True])
def test_a_text_asset_git_calls_binary_is_still_searched(project, capsys, tracked):
    write(project, {".gitattributes": "*.asset binary\n*.cs -diff\n"})
    add(project, {"Assets/Game/Held.mat": YAML, "Assets/Game/Dead.mat": YAML})
    add(project, {"Assets/Game/named.txt": "x"})
    held = (project / "Assets/Game/Held.mat.meta").read_text(encoding="utf-8").split()[-1]
    add(project, {"Assets/Game/Holder.asset": f"{YAML}  m_Ref: {{guid: {held}}}\n"})
    add(project, {"Assets/Game/Code.cs": 'class C { string a = "named.txt"; }\n'})
    if tracked:
        subprocess.run(["git", "add", "-A"], cwd=project, check=True, capture_output=True)
    found = states(project, capsys)
    assert found["Game/Held.mat"] == "used" and found["Game/named.txt"] == "used"
    assert found["Game/Dead.mat"] == "unused"


def test_a_literal_with_part_of_the_path_counts(project, capsys):
    literals = ("Sounds/Bags/zip", "/Data/table.bin", "Art\\\\Icons\\\\star.png", "sounds/bags/low")
    code = "".join(f'string s{i} = "{text}";\n' for i, text in enumerate((*literals, "gs/tag")))
    asset_files = {"Assets/Code.cs": code}
    named = ("Sounds/Bags/zip.ogg", "Data/table.bin", "Art/Icons/star.png", "Sounds/Bags/Low.ogg")
    asset_files |= {f"Assets/World/{p}": "x" for p in (*named, "Sounds/Bags/tag.ogg")}
    add(project, asset_files)
    found = states(project, capsys)
    assert [found[f"World/{p}"] for p in named] == ["used"] * len(named)
    assert found["World/Sounds/Bags/tag.ogg"] == "unused"
