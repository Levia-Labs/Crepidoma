"""Local `file:` packages: found in the manifest, compiled and watched like the project."""

import json
import os
import random
from pathlib import Path

import pytest
import unity_common as common
import unity_compile as compile_
import unity_packages as packages


def put(root, path, text=""):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def manifest(root, **dependencies):
    put(root, "Packages/manifest.json", json.dumps({"dependencies": dependencies}))


# (project folder, package folder), both below tmp_path
LAYOUTS = [(".", "outer lib/pkg"), ("repo dir/client", "repo dir/shared/pkg"), ("g", "g/Local/pkg")]


@pytest.fixture(params=LAYOUTS)
def game(request, tmp_path, monkeypatch):
    project, package = request.param
    root, shared = (tmp_path / project).resolve(), (tmp_path / package).resolve()
    put(root, "ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 0000.0.0f0\n")
    # Unity resolves a `file:` path from the Packages folder.
    relative = Path(os.path.relpath(shared, root / "Packages")).as_posix()
    manifest(root, **{"com.example.pkg": f"file:{relative}"})
    put(shared, "Runtime/Pkg.asmdef", json.dumps({"name": "Pkg"}))
    put(shared, "Runtime/X.cs")
    put(root, "Pkg.csproj", "<Project>\n</Project>\n")
    monkeypatch.chdir(root)
    return root, shared


class Fake:
    def __init__(self, shared, changed=("Runtime/X.cs",), repository=True):
        self.shared, self.changed, self.repository = shared, changed, repository
        self.built = []
        env = {"XDG_CACHE_HOME": str(shared.parent / "cache")}
        self.host = common.Host(env=env, run=self.run)

    def run(self, args, cwd=None):
        if args[1] == "build":
            self.built.append(Path(args[2]).read_text(encoding="utf-8"))
            return 0, ""
        at = Path(cwd).resolve()
        if args[0] == "git" and at == self.shared and not self.repository:
            return 128, "fatal: not a git repository"
        if "diff" not in args or not self.shared.is_relative_to(at):
            return 0, ""
        found = ((self.shared / c).relative_to(at).as_posix() for c in self.changed)
        return 0, "".join(f"{p}\0" for p in found)


def test_a_changed_package_source_is_compiled(game):
    _, shared = game
    fake = Fake(shared)
    assert compile_.main([], fake.host) == 0
    assert str(shared / "Runtime" / "X.cs") in fake.built[0]
    assert compile_.main([], fake.host) == 0 and len(fake.built) == 1
    put(shared, "Runtime/New.cs")
    assert compile_.main([], fake.host) == 0 and len(fake.built) == 2
    assert str(shared / "Runtime" / "New.cs") in fake.built[1]


def test_a_package_file_can_be_named(game):
    _, shared = game
    fake = Fake(shared, changed=())
    assert compile_.main([str(shared / "Runtime" / "X.cs")], fake.host) == 0 and fake.built


def test_a_package_outside_any_repository_counts_as_changed(game):
    _, shared = game
    fake = Fake(shared, changed=(), repository=False)
    assert compile_.main([], fake.host) == 0 and len(fake.built) == 1


def test_a_missing_package_folder_fails_the_run(game, capsys):
    root, shared = game
    manifest(root, **{"com.example.gone": "file:../nowhere"})
    assert compile_.main([], Fake(shared).host) == 1
    out = capsys.readouterr().out
    assert "Packages/manifest.json" in out and "com.example.gone" in out


def test_a_broken_manifest_fails_the_run(game, capsys):
    root, shared = game
    put(root, "Packages/manifest.json", "{")
    assert compile_.main([], Fake(shared).host) == 1
    assert "Packages/manifest.json" in capsys.readouterr().out


def test_only_file_dependencies_are_local(tmp_path):
    rng = random.Random(7)  # noqa: S311
    for round_ in range(30):
        root = tmp_path / str(round_)
        dependencies, expected = {}, set()
        for index in range(rng.randrange(6)):
            name = f"com.example.p{index}"
            if rng.random() < 0.5:
                dependencies[name] = rng.choice(["0.0.0", "https://example.com/p.git"])
                continue
            folder = f"local {index}" if rng.random() < 0.5 else f"local{index}"
            (root / folder).mkdir(parents=True)
            dependencies[name] = f"file:../{folder}"
            expected.add((root / folder).resolve())
        manifest(root, **dependencies)
        assert set(packages.local_packages(root.resolve())) == expected


def test_an_embedded_package_wins_over_the_manifest(tmp_path):
    (tmp_path / "Packages" / "com.example.pkg").mkdir(parents=True)
    manifest(tmp_path, **{"com.example.pkg": "file:../nowhere"})
    assert packages.local_packages(tmp_path.resolve()) == {}


def git(repository, *args):
    quiet = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    quiet += ["-c", f"core.hooksPath={repository / 'no hooks'}"]
    code, output = common.capture(["git", *quiet, *args], cwd=repository)
    assert code == 0, output


# (project folder, package folder) below one repository: inside the project and beside it
@pytest.mark.parametrize("layout", [(".", "Local/pkg"), ("client", "shared pkg")])
def test_a_gitignored_package_is_compiled_when_it_changed(tmp_path, monkeypatch, layout):
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)
    repository = tmp_path.resolve()
    root, shared = (repository / layout[0]).resolve(), repository / layout[1]
    put(root, "ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 0000.0.0f0\n")
    relative = Path(os.path.relpath(shared, root / "Packages")).as_posix()
    manifest(root, **{"com.example.pkg": f"file:{relative}"})
    put(shared, "Pkg.asmdef", json.dumps({"name": "Pkg"}))
    put(shared, "X.cs")
    put(root, "Pkg.csproj", "<Project>\n</Project>\n")
    put(repository, ".gitignore", f"{layout[1]}/\n*.csproj\ncache/\n")
    git(repository, "init", "-q")
    tracked = [f"{layout[0]}/ProjectSettings", f"{layout[0]}/Packages", ".gitignore"]
    git(repository, "add", "--", *tracked)
    git(repository, "commit", "-qm", "start")
    built = []

    def run(args, cwd=None):
        if args[0] == "git":
            return common.capture(args, cwd=cwd)
        built.extend(args[1:2] if args[1] == "build" else [])
        return 0, ""

    host = common.Host(env={"XDG_CACHE_HOME": str(repository / "cache")}, run=run)
    monkeypatch.chdir(root)
    assert compile_.main([], host) == 0 and len(built) == 1
    assert compile_.main([], host) == 0 and len(built) == 1
    put(shared, "X.cs", "class X {}")
    assert compile_.main([], host) == 0 and len(built) == 2
