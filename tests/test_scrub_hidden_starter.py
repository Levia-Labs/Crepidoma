"""A starter may name its own files; any other path it holds is still a finding."""

import subprocess
from pathlib import Path

import pytest
import scrub_hidden
import scrub_hidden_detect as detect

TARGETS = '[files]\n"Tests/Runtime/Hello.cs" = "Hello.cs.tmpl"\n"web/src/main.ts" = "m.tmpl"\n'
FOLDER = "templates/starters/demo"


def repo(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8", newline="\n")
    return root


def scan(tmp_path: Path, monkeypatch, line: str, where: str = FOLDER) -> int:
    files = {
        f"{FOLDER}/starter.toml": TARGETS,
        f"{FOLDER}/Hello.cs.tmpl": "x\n",
        f"{FOLDER}/assets/Logo.png.tmpl": "x\n",
        f"{where}/notes.tmpl": f'x = "{line}"\n',
    }
    monkeypatch.chdir(repo(tmp_path / "own", files))
    return scrub_hidden.main(["--all", "--no-denylist"])


@pytest.mark.parametrize(
    "line",
    [
        "Tests/Runtime/Hello.cs",  # a declared target
        "Tests/Runtime/",  # a folder of one
        "./src/main.ts",  # named from the folder the front end is served from
        "assets/Logo.png",  # a file of the starter without its ending
        "assets/Logo.png.tmpl",
    ],
)
def test_a_starter_may_name_its_own_files(line: str, tmp_path: Path, monkeypatch):
    assert scan(tmp_path, monkeypatch, line) == 0


@pytest.mark.parametrize(
    "line",
    ["Tests/Runtime/Other.cs", "Secretco/Game/Hello.cs", "web/src/Secretco/main.ts"],
)
def test_an_unknown_path_in_a_starter_is_found(line: str, tmp_path: Path, monkeypatch, capsys):
    assert scan(tmp_path, monkeypatch, line) == 1
    assert f"path {FOLDER}/notes.tmpl:1 {line}" in capsys.readouterr().out


def test_another_folder_gets_no_starter_s_files(tmp_path: Path, monkeypatch):
    assert scan(tmp_path, monkeypatch, "Tests/Runtime/Hello.cs", "templates/other") == 1


@pytest.mark.parametrize(
    "host",
    ["developer.apple.com", "learn.microsoft.com", "web.dev", "challenges.cloudflare.com"],
)
def test_vendor_documentation_hosts_pass_and_their_look_alikes_do_not(host: str):
    assert not detect.is_identifier("host", host)
    assert detect.is_identifier("host", host.replace(".", "-") + ".secretco.io")
    assert detect.is_identifier("host", "secretco" + host)
