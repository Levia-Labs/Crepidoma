"""go build for named targets with version data as input."""

import subprocess
from pathlib import Path

import go_build
import pytest


def make_module(top: Path, where: str) -> Path:
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    root = top / where
    root.mkdir(parents=True, exist_ok=True)
    (root / "go.mod").write_text("module example.com/game\n", encoding="utf-8")
    return root


class Fake:
    def __init__(self, listed: str = "example.com/game/cmd/tool/v2 main\n", build: int = 0):
        self.listed, self.build, self.calls = listed, build, []

    def __call__(self, command, **options):
        self.calls.append((command, options["env"]))
        if command[1] == "list":
            return subprocess.CompletedProcess(command, 0, self.listed, "")
        if not self.build:
            Path(command[command.index("-o") + 1]).write_text("bin", encoding="utf-8")
        return subprocess.CompletedProcess(command, self.build, "", "main.go:3: broken\n")


def run(monkeypatch, cwd: Path, argv: list[str], fake: Fake) -> int:
    monkeypatch.chdir(cwd)
    return go_build.main([*argv, "--go", "go"], run=fake)


@pytest.mark.parametrize("where", [".", "src/My Tool"])
def test_builds_every_named_target(tmp_path, monkeypatch, capsys, where):
    root = make_module(tmp_path / "a repo", where)
    out = tmp_path / "a repo" / "out dir"
    argv = ["--out", str(out), "--target", "linux/arm64", "--target", "windows/amd64"]
    argv += ["--version", "1.2.3", "--version-var", "main.version", "--set", "main.note=a b"]
    fake = Fake()
    assert run(monkeypatch, root, argv, fake) == 0
    names = sorted(path.name for path in out.iterdir())
    assert names == ["tool-1.2.3-linux-arm64", "tool-1.2.3-windows-amd64.exe"]
    command, env = fake.calls[1]
    assert (env["GOOS"], env["GOARCH"], env["CGO_ENABLED"]) == ("linux", "arm64", "0")
    flags = command[command.index("-ldflags") + 1]
    assert flags == "-X main.version=1.2.3 -X 'main.note=a b'"
    assert "built 2 of 2" in capsys.readouterr().out


def test_targets_and_out_come_from_the_config(tmp_path, monkeypatch):
    make_module(tmp_path, ".")
    config = '[go]\ntargets = ["linux/amd64"]\nout = "dist"\nname = "agent"\n'
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    assert run(monkeypatch, tmp_path, [], Fake()) == 0
    assert (tmp_path / "dist" / "agent-linux-amd64").is_file()


BASE = ["--out", "dist", "--target", "linux/amd64"]


@pytest.mark.parametrize(
    "argv",
    [
        ["--out", "dist"],
        ["--target", "linux/amd64"],
        ["--out", "dist", "--target", "linux"],
        ["--out", "../elsewhere", "--target", "linux/amd64"],
        [*BASE, "--set", "main.v=a'\"b"],
        [*BASE, "--set", "main.v=a\nb"],
        [*BASE, "--set", "novalue"],
        [*BASE, "--version", "../1"],
        [*BASE, "--name", "a/b"],
        [*BASE, "--package=-toolexec=x"],
        [*BASE, "--version-var", "main.version"],
    ],
)
def test_unusable_input_builds_nothing(tmp_path, monkeypatch, argv):
    make_module(tmp_path / "repo", ".")
    fake = Fake()
    assert run(monkeypatch, tmp_path / "repo", argv, fake) == 2
    assert not fake.calls


@pytest.mark.parametrize("listed", ["", "example.com/game/lib lib\n", "a main\nb main\n"])
def test_only_one_main_package_is_built(tmp_path, monkeypatch, listed):
    make_module(tmp_path, ".")
    fake = Fake(listed)
    assert run(monkeypatch, tmp_path, BASE, fake) == 2
    assert len(fake.calls) == 1


def test_a_failed_build_is_reported(tmp_path, monkeypatch, capsys):
    make_module(tmp_path, ".")
    assert run(monkeypatch, tmp_path, BASE, Fake(build=1)) == 1
    printed = capsys.readouterr().out
    assert "built 0 of 1" in printed and "main.go:3: broken" in printed


@pytest.mark.parametrize("value", ["", "plain", "two words", "it's", 'say "hi"', "ü ☃", "a=b"])
def test_ldflag_values_split_back_unchanged(value):
    flag = go_build.ldflag("main.v", value)
    assert flag.startswith("-X ")
    field = flag[3:]
    if field[0] in "'\"":
        assert field[-1] == field[0] and field[0] not in field[1:-1]
        field = field[1:-1]
    else:
        assert not any(c.isspace() or c in "'\"" for c in field[:1]) and " " not in field
    assert field == f"main.v={value}"
