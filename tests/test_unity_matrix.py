import json
import stat
import subprocess
from pathlib import Path

import pytest
import unity_common as common
import unity_layout as layout
import unity_matrix as matrix

ONE, TWO, ABSENT = "0001.0.0f1", "0002.0.0f1", "0003.0.0f1"


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture(params=[".", "games here/client é"])
def game(tmp_path, monkeypatch, request):
    top = tmp_path / "repo"
    project = top / request.param
    put(project / "ProjectSettings" / "ProjectVersion.txt", "m_EditorVersion: 0000.0.0f0\n")
    put(project / "Assets" / "Game" / "A.cs", "class A {}\n")
    put(project / "Library" / "state", "original")
    put(project / "Local" / "package.json", "{}")
    dependencies = {"com.example.near": "file:../Local", "com.example.far": "1.0.0"}
    put(project / "Packages" / "manifest.json", json.dumps({"dependencies": dependencies}))
    subprocess.run(["git", "init", "-q"], cwd=top, check=True)
    monkeypatch.chdir(project)
    return project


def host(tmp_path):
    for version in (ONE, TWO):
        put(tmp_path / "hub" / version / "Editor" / "Unity")
    env = {
        "XDG_CACHE_HOME": str(tmp_path / "cache"),
        "UNITY_EDITOR": str(tmp_path / "hub" / ONE / "Editor" / "Unity"),
    }
    put(
        tmp_path / "repo" / "crepidoma.toml",
        f'[unity]\neditor_roots = ["{tmp_path / "hub"}"]\n'.replace("\\", "/"),
    )
    return common.Host(
        env=env, platform="linux", home=tmp_path, run=lambda args, cwd=None, timeout=None: (0, "")
    )


class Runner:
    def __init__(self, codes=()):
        self.codes, self.seen = list(codes), []

    def __call__(self, argv, host):
        copy = Path(argv[argv.index("--project") + 1])
        self.seen.append((argv, copy))
        # An editor rewrites both; only the copy may change.
        put(copy / layout.VERSION_FILE, "upgraded")
        put(copy / "Library" / "state", "imported")
        code = self.codes.pop(0) if self.codes else 0
        return code, [f"compile={'ok' if not code else 'fail'} exit={code}", "the first detail é"]


def run(capsys, tmp_path, runner, *args):
    code = matrix.main([*args], host(tmp_path), runner)
    return code, capsys.readouterr().out


def test_each_version_runs_in_its_own_copy(game, tmp_path, capsys):
    before = snapshot(game)
    runner = Runner()
    code, out = run(capsys, tmp_path, runner, "--run", "compile", "--versions", f"{ONE},{TWO}")
    assert code == 0 and "matrix=ok run=compile passed=2 failed=0 not_run=0" in out
    after = snapshot(game)
    assert {k: v for k, v in after.items() if k in before} == before
    copies = [copy for _, copy in runner.seen]
    assert len(set(copies)) == 2
    assert all(copy.is_relative_to(tmp_path / "cache") for copy in copies)
    for argv, copy in runner.seen:
        assert argv[0] == "validate" and (copy / "Assets" / "Game" / "A.cs").is_file()
        version = argv[argv.index("--unity-version") + 1]
        assert Path(argv[argv.index("--unity") + 1]).parent.parent.name == version
        assert Path(argv[argv.index("--log-dir") + 1]).is_relative_to(tmp_path / "cache")


def dependencies(copy, path):
    return json.loads((copy / path).read_text(encoding="utf-8"))["dependencies"]


def opened(copy, reference):
    """The folder or file an editor would open for a `file:` reference of the copy."""
    return (copy / "Packages" / reference.removeprefix("file:")).resolve()


def test_every_local_package_is_copied_and_the_original_never_opened(game, tmp_path, capsys):
    outside = tmp_path / "else where" / "pkg"
    put(outside / "package.json", "{}")
    put(tmp_path / "else where" / "packed.tgz", "bytes")
    put(game / "Assets" / "Inner" / "package.json", "{}")
    wanted = {
        "com.example.near": "file:../Local",
        "com.example.out": f"file:{outside.as_posix()}",
        "com.example.tar": f"file:{(tmp_path / 'else where' / 'packed.tgz').as_posix()}",
        "com.example.inner": f"file:{(game / 'Assets' / 'Inner').as_posix()}",
        "com.example.far": "1.0.0",
    }
    put(game / layout.MANIFEST, json.dumps({"dependencies": wanted}))
    lock = {name: {"version": value, "depth": 0} for name, value in wanted.items()}
    lock["com.example.gone"] = {"version": "file:../../nowhere", "depth": 0}
    put(game / layout.PACKAGES_LOCK, json.dumps({"dependencies": lock}))
    host(tmp_path)  # writes the config, which is not the run's doing
    before = snapshot(tmp_path / "else where"), snapshot(game)
    seen = []

    def editor(argv, host):
        copy = Path(argv[argv.index("--project") + 1])
        manifest = dependencies(copy, layout.MANIFEST)
        locked = dependencies(copy, layout.PACKAGES_LOCK)
        for name, value in manifest.items():
            if value.startswith("file:"):
                target = opened(copy, value)
                assert target.exists() and target.is_relative_to(copy.resolve()), name
                assert locked[name]["version"] == value
                if target.is_dir():
                    put(target / "written.meta", "by the editor")
        assert manifest["com.example.far"] == "1.0.0"
        assert "com.example.gone" not in locked
        seen.append(copy)
        return 0, ["compile=ok"]

    code, out = run(capsys, tmp_path, editor, "--run", "compile", "--versions", f"{ONE},{TWO}")
    assert code == 0 and len(set(seen)) == 2, out
    assert (snapshot(tmp_path / "else where"), snapshot(game)) == before


def test_a_package_holding_the_project_is_copied_without_it(game, tmp_path, capsys):
    top = tmp_path / "repo"
    if game == top:
        pytest.skip("the project is the repository root")
    put(top / "package.json", "{}")
    put(game / layout.MANIFEST, json.dumps({"dependencies": {"com.example.root": "file:../../.."}}))
    runner = Runner()
    assert run(capsys, tmp_path, runner, "--run", "compile", "--versions", ONE)[0] == 0
    copy = runner.seen[0][1]
    package = opened(copy, dependencies(copy, layout.MANIFEST)["com.example.root"])
    assert (package / "package.json").is_file()
    assert not list(package.rglob("ProjectVersion.txt")) and not (package / ".git").exists()


@pytest.mark.parametrize(
    ("reference", "args", "said"),
    [
        ("file:../Local", ["--package-limit-mb", "0"], "over 0 MB"),
        ("file:../../no such package", [], "missing"),
    ],
)
def test_a_package_that_cannot_be_copied_is_named(game, tmp_path, capsys, reference, args, said):
    put(game / layout.MANIFEST, json.dumps({"dependencies": {"com.example.bad": reference}}))
    runner = Runner()
    code, out = run(capsys, tmp_path, runner, "--run", "compile", "--versions", ONE, *args)
    assert code == 1 and runner.seen == []
    assert f"{ONE} not run: package com.example.bad: " in out and said in out


def test_a_rerun_refreshes_the_sources_and_keeps_the_library(game, tmp_path, capsys):
    runner = Runner()
    run(capsys, tmp_path, runner, "--run", "compile", "--versions", ONE)
    (game / "Assets" / "Game" / "A.cs").unlink()
    copy = runner.seen[0][1]
    put(copy / "Library" / "kept", "yes")
    run(capsys, tmp_path, runner, "--run", "compile", "--versions", ONE)
    assert not (copy / "Assets" / "Game" / "A.cs").exists()
    assert (copy / "Library" / "kept").is_file()


def test_an_absent_editor_is_named_and_never_passes(game, tmp_path, capsys):
    runner = Runner([1, 4])
    versions = f"{ONE},{TWO},{ABSENT}"
    code, out = run(capsys, tmp_path, runner, "--run", "compile", "--versions", versions)
    assert code == 1 and "matrix=fail run=compile passed=0 failed=2 not_run=1" in out
    assert f"{ONE} fail" in out and "the first detail é" in out
    assert f"{TWO} stalled" in out and f"{ABSENT} not run: editor not installed" in out
    assert len(runner.seen) == 2
    assert run(capsys, tmp_path, runner, "--run", "compile", "--versions", ABSENT)[0] == 1


def test_a_refused_run_counts_as_not_run(game, tmp_path, capsys):
    code, out = run(capsys, tmp_path, Runner([3]), "--run", "compile", "--versions", ONE)
    assert code == 1 and f"{ONE} not run: " in out


def test_versions_come_from_config_and_must_be_given(game, tmp_path, capsys):
    assert run(capsys, tmp_path, Runner(), "--run", "compile")[0] == 2
    runner = Runner()
    config = tmp_path / "repo" / "crepidoma.toml"
    host(tmp_path)
    text = config.read_text(encoding="utf-8") + f'matrix_versions = ["{TWO}"]\n'
    ready = host(tmp_path)
    config.write_text(text, encoding="utf-8")
    assert matrix.main(["--run", "compile"], ready, runner) == 0
    assert len(runner.seen) == 1


def test_a_version_cannot_leave_the_cache(game, tmp_path, capsys):
    code, out = run(capsys, tmp_path, Runner(), "--run", "compile", "--versions", "../x")
    assert code == 2 and "unsafe name" in out


def test_the_real_runner_captures_the_receipt(game, tmp_path):
    code, lines = matrix.run_task(["validate", "--project", "nowhere"], host(tmp_path))
    assert code == 2 and "nowhere" in lines[0]


def test_read_only_files_are_writable_in_the_copy_only(game, tmp_path, capsys):
    package = tmp_path / "else where" / "pkg"
    tarball = tmp_path / "else where" / "packed.tgz"
    put(package / "package.json", "{}")
    put(tarball, "bytes")
    wanted = {
        "com.example.out": f"file:{package.as_posix()}",
        "com.example.tar": f"file:{tarball.as_posix()}",
    }
    put(game / layout.MANIFEST, json.dumps({"dependencies": wanted}))
    lock = {name: {"version": value} for name, value in wanted.items()}
    put(game / layout.PACKAGES_LOCK, json.dumps({"dependencies": lock}))
    locked = [game / layout.MANIFEST, game / layout.PACKAGES_LOCK, game / "Assets/Game/A.cs"]
    locked += [package / "package.json", tarball]
    for path in locked:
        path.chmod(stat.S_IREAD)

    def editor(argv, host):
        copy = Path(argv[argv.index("--project") + 1])
        for folder in ("Assets", "Packages", "MatrixPackages"):
            for path in (copy / folder).rglob("*"):
                assert path.stat().st_mode & stat.S_IWRITE, path
        return 0, ["compile=ok"]

    try:
        for _ in range(2):  # the second run replaces the first one's copy
            code, out = run(capsys, tmp_path, editor, "--run", "compile", "--versions", ONE)
            assert code == 0, out
        assert not [path for path in locked if path.stat().st_mode & stat.S_IWRITE]
    finally:
        for path in locked:
            path.chmod(stat.S_IREAD | stat.S_IWRITE)
