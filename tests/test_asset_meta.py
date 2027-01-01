import subprocess

import asset_meta
import pytest

G = ["a" * 32, "b" * 32, "c" * 32, "d" * 32]


def meta(guid):
    return f"fileFormatVersion: 2\nguid: {guid}\n"


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


def git(root, *args):
    base = ["git", "-c", "user.name=t", "-c", "user.email=t"]
    subprocess.run([*base, *args], cwd=root, check=True, capture_output=True)


LAYOUTS = ("", "client app/Gra é")  # repo root, and nested with a space


@pytest.fixture(params=LAYOUTS)
def project(request, tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    root = tmp_path / request.param
    write(
        root,
        {
            "ProjectSettings/ProjectVersion.txt": "v\n",
            "Assets/Game.meta": meta(G[0]),
            "Assets/Game/a.mat": "%YAML 1.1\n",
            "Assets/Game/a.mat.meta": meta(G[1]),
        },
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    monkeypatch.chdir(tmp_path)
    return root


def run(capsys, *argv):
    code = asset_meta.main(list(argv))
    return code, capsys.readouterr().out


def test_clean_project_passes(project, capsys):
    assert run(capsys)[0] == 0
    assert run(capsys, "--staged")[0] == 0


def test_full_mode_reports_every_kind(project, capsys):
    write(
        project,
        {
            "Assets/Game/new/b.png": "x",
            "Assets/Game/gone.png.meta": meta(G[2]),
            "Assets/Game/copy.mat": "x",
            "Assets/Game/copy.mat.meta": meta(G[1]),
            "Assets/Game/empty.mat": "x",
            "Assets/Game/empty.mat.meta": "fileFormatVersion: 2\n",
        },
    )
    code, out = run(capsys)
    assert code == 1
    assert "missing Assets/Game/new/b.png" in out
    assert "missing Assets/Game/new\n" in out
    assert "orphan Assets/Game/gone.png.meta" in out
    assert f"duplicate {G[1]}" in out
    assert "guidless Assets/Game/empty.mat.meta" in out


def test_staged_mode_requires_the_meta_in_the_index(project, capsys):
    write(project, {"Assets/Game/c.png": "x", "Assets/Game/c.png.meta": meta(G[2])})
    git(project, "add", "Assets/Game/c.png")
    code, out = run(capsys, "--staged")
    assert code == 1
    assert "missing Assets/Game/c.png" in out
    git(project, "add", "Assets/Game/c.png.meta")
    assert run(capsys, "--staged")[0] == 0


def test_staged_deletion_leaves_an_orphan(project, capsys):
    git(project, "rm", "-q", "Assets/Game/a.mat")
    code, out = run(capsys, "--staged")
    assert code == 1
    assert "orphan Assets/Game/a.mat.meta" in out
    assert "orphan Assets/Game.meta" not in out


def test_staged_duplicate_against_untouched_file(project, capsys):
    write(project, {"Assets/Game/d.png": "x", "Assets/Game/d.png.meta": meta(G[1])})
    git(project, "add", "-A")
    assert f"duplicate {G[1]}" in run(capsys, "--staged")[1]


def test_paths_and_exclude_limit_the_gate(project, tmp_path, capsys):
    write(project, {"Assets/Game/x.png": "x", "Assets/Vendor/y.png": "y"})
    (tmp_path / "crepidoma.toml").write_text(
        '[asset]\nexclude = ["Assets/Vendor"]\n', encoding="utf-8"
    )
    out = run(capsys, "Assets/Vendor/y.png", "Assets/Game/a.mat")[1]
    assert "Vendor" not in out
    assert "x.png" not in out
    assert "missing Assets/Game/x.png" in run(capsys, "Assets/Game")[1]


def test_dangling_is_opt_in_and_skips_builtins(project, capsys):
    builtin = "0000000000000000f000000000000000"  # Unity's built-in resources GUID
    body = f"%YAML 1.1\n a: {{guid: {G[3]}}}\n b: {{guid: {builtin}}}\n c: {{guid: {G[1]}}}\n"
    write(project, {"Assets/Game/a.mat": body})
    assert run(capsys)[0] == 0
    code, out = run(capsys, "--dangling")
    assert code == 1
    assert f"dangling Assets/Game/a.mat {G[3]} x1" in out
    assert builtin not in out
    write(project, {"Library/PackageCache/p@1/s.shader.meta": meta(G[3])})
    assert run(capsys, "--dangling")[0] == 0


def test_bad_config_is_a_usage_error(project, tmp_path, capsys):
    (tmp_path / "crepidoma.toml").write_text("[asset]\nroots = 1\n", encoding="utf-8")
    assert asset_meta.main([]) == 2


def test_several_projects_need_an_argument(project, tmp_path, capsys):
    write(tmp_path / "other one", {"ProjectSettings/ProjectVersion.txt": "v\n"})
    write(tmp_path / "third", {"ProjectSettings/ProjectVersion.txt": "v\n"})
    if project != tmp_path:
        assert asset_meta.main([]) == 2
        assert "--project" in capsys.readouterr().err
    assert asset_meta.main(["--project", str(project)]) == 0


def test_no_project_is_a_usage_error(tmp_path, monkeypatch, capsys):
    git(tmp_path, "init", "-q")
    monkeypatch.chdir(tmp_path)
    assert asset_meta.main([]) == 2
    assert "--project" in capsys.readouterr().err


@pytest.mark.parametrize("path", ["Assets/Gmae", "assets/Game", "nowhere.png"])
def test_a_mistyped_path_is_a_usage_error(project, capsys, path):
    assert asset_meta.main([path]) == 2
    assert path in capsys.readouterr().err


def test_a_deleted_path_is_not_mistyped(project):
    write(project, {"Assets/Game/keep.png": "k", "Assets/Game/keep.png.meta": meta(G[2])})
    git(project, "add", "-A")
    git(project, "rm", "-q", "Assets/Game/a.mat", "Assets/Game/a.mat.meta")
    assert asset_meta.main(["Assets/Game/a.mat"]) == 0


@pytest.mark.parametrize("path", ["Docs/a.md", "ProjectSettings", "Docs", "OUTSIDE"])
def test_a_path_outside_the_checked_roots_is_an_error(project, tmp_path_factory, capsys, path):
    write(project, {"Docs/a.md": "d"})
    if path == "OUTSIDE":
        other = tmp_path_factory.mktemp("elsewhere") / "other.txt"
        other.write_text("o", encoding="utf-8")
        path = str(other)
    assert asset_meta.main(["Assets/Game/a.mat", path]) == 2
    captured = capsys.readouterr()
    assert "outside the checked roots" in captured.err and "clean" not in captured.out


@pytest.mark.parametrize("body", ['roots = ["Asets"]', 'meta_roots = ["Assets", "Pakages"]'])
def test_a_mistyped_root_is_a_usage_error(project, tmp_path, capsys, body):
    (tmp_path / "crepidoma.toml").write_text(f"[asset]\n{body}\n", encoding="utf-8")
    assert asset_meta.main([]) == 2
    assert "no such folder" in capsys.readouterr().err


def test_staged_reports_a_meta_whose_asset_is_not_staged(project, capsys):
    write(project, {"Assets/Game/e.png": "x", "Assets/Game/e.png.meta": meta(G[2])})
    write(project, {"Assets/Game/sub/f.png": "x", "Assets/Game/sub.meta": meta(G[3])})
    git(project, "add", "Assets/Game/e.png.meta", "Assets/Game/sub.meta")
    code, out = run(capsys, "--staged")
    assert code == 1
    assert "orphan Assets/Game/e.png.meta" in out
    assert "orphan Assets/Game/sub.meta" in out
    git(project, "add", "-A")
    assert "orphan" not in run(capsys, "--staged")[1]


def test_staged_accepts_the_meta_of_an_empty_or_ignored_asset(project, tmp_path):
    (tmp_path / ".gitignore").write_text("*.gen\n", encoding="utf-8")
    (project / "Assets/Game/empty").mkdir()
    write(project, {"Assets/Game/empty.meta": meta(G[2]), "Assets/Game/x.gen": "g"})
    write(project, {"Assets/Game/x.gen.meta": meta(G[3])})
    git(project, "add", "-A")
    assert asset_meta.main(["--staged"]) == 0


def test_dangling_reads_asmdef_references(project, capsys):
    write(project, {"Assets/Game/a.asmdef": f'{{"references": ["GUID:{G[3]}"]}}\n'})
    write(project, {"Assets/Game/a.asmdef.meta": meta(G[2])})
    assert f"dangling Assets/Game/a.asmdef {G[3]} x1" in run(capsys, "--dangling")[1]
