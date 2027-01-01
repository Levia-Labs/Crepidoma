"""Packages are built, listed and refused when they carry files that should not ship."""

import io
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pkg_build
import pkg_check
import pytest


def wheel(path: Path, files: dict[str, int]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, size in files.items():
            archive.writestr(name, b"x" * size)
    return path


def tarball(path: Path, files: dict[str, int], top: str = "package/") -> Path:
    with tarfile.open(path, "w:gz") as archive:
        for name, size in files.items():
            info = tarfile.TarInfo(top + name)
            info.size = size
            archive.addfile(info, io.BytesIO(b"x" * size))
    return path


GOOD = {"game/__init__.py": 5, "game/core.py": 10, ".env.example": 1}
BAD = [
    "tests/helper.py",
    "game/__pycache__/core.pyc",
    "game/test_core.py",
    ".env",
    "deploy/.ENV.local",
    "keys/server.PEM",
    ".npmrc",
    "src/__tests__/a.js",
    "src/a.spec.ts",
    "node_modules/x/index.js",
]


@pytest.mark.parametrize("name", BAD)
def test_default_patterns_refuse(name):
    assert pkg_check.findings([(name, 1)])


def test_clean_files_pass_and_limits_apply():
    assert not pkg_check.findings([(name, size) for name, size in GOOD.items()])
    assert pkg_check.findings([("big.bin", 2_000_000)])
    assert not pkg_check.findings([("big.bin", 2_000_000)], max_bytes=3_000_000)
    assert pkg_check.findings([("a.map", 1)], deny=["*.map"])
    assert not pkg_check.findings([("tests/x.py", 1)], allow=["tests/*"])


@pytest.mark.parametrize("depth", range(6))
@pytest.mark.parametrize("name", ["__pycache__/m.pyc", ".env", "id_rsa", "ünï ☃/.pytest_cache/v"])
def test_a_denied_file_is_found_at_any_depth(depth, name):
    assert pkg_check.findings([("d/" * depth + name, 1)])


def test_check_lists_and_strips_the_top_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    tarball(tmp_path / "test-1.0.tar.gz", {"core.py": 3, "pyproject.toml": 2}, "test-1.0/")
    assert pkg_build.main(["check", "test-1.0.tar.gz"]) == 0
    printed = capsys.readouterr().out
    assert "2 files, 0 should not ship" in printed and "core.py" in printed


def test_check_fails_and_names_the_files(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    wheel(tmp_path / "g.whl", {**GOOD, "game/.env": 1, "game/big": 40})
    assert pkg_build.main(["check", "g.whl", "--max-bytes", "30"]) == 1
    printed = capsys.readouterr().out
    assert "game/.env" in printed and "game/big" in printed and "2 should not ship" in printed


def test_config_patterns_add_to_the_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "crepidoma.toml").write_text('[pkg]\ndeny = ["*.map"]\n', encoding="utf-8")
    wheel(tmp_path / "g.whl", {"a.map": 1})
    assert pkg_build.main(["check", "g.whl"]) == 1
    assert pkg_build.main(["check", "g.whl", "--allow", "*.map"]) == 0


@pytest.mark.parametrize("content", [None, b"not an archive"])
def test_unreadable_archives_are_usage_errors(tmp_path, monkeypatch, content):
    monkeypatch.chdir(tmp_path)
    if content:
        (tmp_path / "g.whl").write_bytes(content)
    assert pkg_build.main(["check", "g.whl"]) == 2


def test_an_empty_archive_is_not_a_pass(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    wheel(tmp_path / "g.whl", {})
    assert pkg_build.main(["check", "g.whl"]) == 1


def make_project(top: Path, where: str, marker: str) -> Path:
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    root = top / where
    root.mkdir(parents=True, exist_ok=True)
    (root / marker).write_text("{}", encoding="utf-8")
    return root


class Builder:
    def __init__(self, extra: str | None = None, code: int = 0, make: bool = True):
        self.extra, self.code, self.make, self.calls = extra, code, make, []

    def __call__(self, command, **options):
        self.calls.append((command, str(options["cwd"])))
        files = {"a.py": 1, **({self.extra: 1} if self.extra else {})}
        if self.make and "build" in command:
            out = Path(command[command.index("--out-dir") + 1])
            wheel(out / "g-1-py3-none-any.whl", files)
            tarball(out / "g-1.tar.gz", files, "g-1/")
        elif self.make:
            out = Path(command[command.index("--pack-destination") + 1])
            tarball(out / "g-1.tgz", files)
        return subprocess.CompletedProcess(command, self.code, "", "npm error broke\n")


@pytest.mark.parametrize("where", [".", "libs/My Lib"])
@pytest.mark.parametrize(
    "kind,marker,tool,count",
    [("python", "pyproject.toml", "--uv", 2), ("npm", "package.json", "--npm", 1)],
)
def test_builds_and_keeps_only_clean_packages(
    tmp_path, monkeypatch, where, kind, marker, tool, count
):
    root = make_project(tmp_path / "a repo", where, marker)
    monkeypatch.chdir(tmp_path / "a repo")
    argv = [kind, tool, "tool", "--out", "dist out"]
    build = Builder()
    assert pkg_build.main(argv, run=build) == 0
    assert build.calls[0][1] == str(root.resolve())
    assert "publish" not in build.calls[0][0]
    assert len(list((tmp_path / "a repo" / "dist out").iterdir())) == count
    assert pkg_build.main([kind, tool, "tool", "--out", "kept"], run=Builder(".env")) == 1
    assert not (tmp_path / "a repo" / "kept").exists()


@pytest.mark.parametrize("builder", [Builder(code=1), Builder(make=False)])
def test_a_build_that_produced_nothing_fails(tmp_path, monkeypatch, capsys, builder):
    make_project(tmp_path, ".", "package.json")
    monkeypatch.chdir(tmp_path)
    assert pkg_build.main(["npm", "--npm", "npm"], run=builder) == 1
    assert "broke" in capsys.readouterr().out


def test_output_is_bounded_and_the_report_is_full(tmp_path, monkeypatch, capsys):
    make_project(tmp_path, ".", "package.json")
    monkeypatch.chdir(tmp_path)
    wheel(tmp_path / "g.whl", {f"tests/{'n' * 100}{i}.py": 1 for i in range(50)})
    assert pkg_build.main(["check", "g.whl", "--report", "all.txt"]) == 1
    printed = capsys.readouterr().out
    assert len(printed.splitlines()) <= 20 and len(printed.encode()) <= 1024
    assert "49.py" in (tmp_path / "all.txt").read_text(encoding="utf-8")
