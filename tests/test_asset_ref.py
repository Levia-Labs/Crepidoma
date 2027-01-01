import subprocess

import asset_ref
import pytest

G1, G2 = "a" * 32, "b" * 32


def git(root, *args):
    base = ["git", "-c", "user.name=t", "-c", "user.email=t"]
    subprocess.run([*base, *args], cwd=root, check=True, capture_output=True)


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


LAYOUTS = ("", "client app/Gra é")  # repo root, and nested with a space


@pytest.fixture(params=LAYOUTS)
def project(request, tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    root = tmp_path / request.param
    write(
        root,
        {
            "ProjectSettings/ProjectVersion.txt": "v\n",
            "Assets/t.png": "x",
            "Assets/t.png.meta": f"guid: {G1}\n",
            "Assets/m.mat": f"%YAML 1.1\n t: {{guid: {G1}}}\n u: {{guid: {G1}}}\n",
            "Assets/m.mat.meta": f"guid: {G2}\n",
        },
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    monkeypatch.chdir(tmp_path)
    return root


def run(capsys, *argv):
    code = asset_ref.main(list(argv))
    return code, capsys.readouterr().out


def test_guid_resolves_both_directions(project, capsys):
    assert run(capsys, "guid", G1) == (0, "Assets/t.png\n")
    assert run(capsys, "guid", "Assets\\t.png") == (0, G1 + "\n")
    assert run(capsys, "guid", "f" * 32)[0] == 1


def test_refs_lists_users_with_counts(project, capsys):
    code, out = run(capsys, "refs", "Assets/t.png")
    assert code == 0
    assert out.splitlines() == ["1 files, 2 references", "2 Assets/m.mat"]
    assert run(capsys, "refs", G1, "--kinds", "prefab")[1].startswith("0 files")


def test_both_read_another_ref(project, capsys):
    git(project, "rm", "-q", "Assets/m.mat", "Assets/m.mat.meta", "Assets/t.png.meta")
    git(project, "commit", "-qm", "gone")
    assert run(capsys, "guid", G1)[0] == 1
    assert run(capsys, "guid", G1, "--ref", "HEAD~1")[1] == "Assets/t.png\n"
    assert "Assets/m.mat" in run(capsys, "refs", G1, "--ref", "HEAD~1")[1]


@pytest.mark.parametrize("ref", ["--output=x", "-O", "no-such-branch"])
def test_unsafe_or_unknown_ref_is_a_usage_error(project, capsys, ref):
    assert asset_ref.main(["refs", G1, f"--ref={ref}"]) == 2


def test_unknown_kind_is_a_usage_error(project):
    assert asset_ref.main(["refs", G1, "--kinds", "exe"]) == 2


FORMS = {
    "Assets/a.asmdef": '{"references": ["GUID:@"]}\n',
    "Assets/u.uxml": (
        '<Style src="project://database/t.uss?fileID=1&amp;'  # scrub:allow Unity URI scheme
        'guid=@&amp;type=3" />\n'
    ),
    "Assets/u.uss": (
        'a { b: url("project://database/t.png?fileID=1&'  # scrub:allow Unity URI scheme
        'guid=@"); }\n'
    ),
    "Assets/g.shadergraph": '{"m_Serialized": "{\\"guid\\":\\"@\\"}"}\n',
    "Assets/t.terrainlayer": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/s.spriteatlas": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/m.mixer": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/v.vfx": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/c.controller": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/p.playable": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/p.preset": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/a.anim": "%YAML 1.1\n t: {guid: @}\n",
    "Assets/m.fbx.meta": "externalObjects:\n  t: {guid: @}\n",
    "Assets/x.made-up": "ref=@\n",
}


def test_refs_finds_every_form_in_every_text_file(project, capsys):
    write(project, {name: body.replace("@", G1) for name, body in FORMS.items()})
    git(project, "add", "-A")
    assert asset_ref.main(["refs", G1, "--report", str(project / "r.txt")]) == 0
    report = (project / "r.txt").read_text(encoding="utf-8")
    assert [name for name in FORMS if name not in report] == []
    assert "Assets/t.png.meta" not in report
    capsys.readouterr()
    assert run(capsys, "refs", G1, "--kinds", "asmdef")[1].splitlines()[1] == "1 Assets/a.asmdef"


def test_binary_serialized_assets_are_counted_and_named(project):
    for name in ("Assets/a.terrainlayer", "Assets/b.asset"):
        (project / name).write_bytes(b"\x00\x01binary")
    assert asset_ref.main(["refs", G1, "--report", str(project / "r.txt")]) == 0
    report = (project / "r.txt").read_text(encoding="utf-8")
    assert "warn: 2 binary files not searched" in report
    assert "not searched Assets/a.terrainlayer" in report
    assert "not searched Assets/b.asset" in report
