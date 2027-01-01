"""Referrers git treats as binary are never silent, and reading never touches a git index."""

import os
import subprocess
from pathlib import Path

import asset_meta
import asset_mods
import asset_ref
import asset_shader_dups
import asset_shader_usage
import asset_shaders
import asset_unused
import pytest

YAML = "%YAML 1.1\n"


def guid(n):
    return f"{n:032x}"


def git(root, *args):
    base = ["git", "-c", "user.name=t", "-c", "user.email=t"]
    subprocess.run([*base, *args], cwd=root, check=True, capture_output=True)


def add(root, assets):
    for number, (path, content) in enumerate(assets.items(), 100 + len(list(root.rglob("*.meta")))):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        meta = f"fileFormatVersion: 2\nguid: {guid(number)}\n"
        (root / f"{path}.meta").write_text(meta, encoding="utf-8", newline="\n")


@pytest.fixture(params=("", "client app/Gra é"))
def project(request, tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    root = tmp_path / request.param
    (root / "ProjectSettings").mkdir(parents=True)
    version = root / "ProjectSettings/ProjectVersion.txt"
    version.write_text("m_EditorVersion: 6000.0.0f1\n", encoding="utf-8")
    monkeypatch.chdir(root)
    return root


def run(capsys, *argv):
    code = asset_unused.main(list(argv))
    out = capsys.readouterr()
    return code, out.out + out.err


def states(root, capsys):
    code, out = run(capsys, "--report", "out.txt")
    assert code == 0, out
    rows = (root / "out.txt").read_text(encoding="utf-8").splitlines()
    split = (row.split("\t") for row in rows if row.count("\t") == 2)
    return {path.removeprefix("Assets/"): state for state, _, path in split}


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-be-bom"])
@pytest.mark.parametrize("tracked", [False, True])
def test_utf_16_text_is_searched(project, capsys, encoding, tracked):
    def encoded(text):
        if encoding == "utf-16":
            return text.encode(encoding)
        return b"\xfe\xff" + text.encode("utf-16-be")

    add(project, {"Assets/G/Held.mat": YAML, "Assets/G/named.txt": "x", "Assets/G/part.bin": "x"})
    add(project, {"Assets/G/inc.cfg": "x", "Assets/G/Dead.mat": YAML})
    code = 'class C { string a = "named.txt"; string b = "G/part"; }\n'
    add(
        project,
        {
            "Assets/G/Holder.asset": encoded(f"{YAML}  m_Ref: {{guid: {guid(100)}}}\n"),
            "Assets/G/Code.cs": encoded(code),
            "Assets/G/Lib.hlsl": encoded('#include "inc.cfg"\n'),
        },
    )
    if tracked:
        git(project, "add", "-A")
    found = states(project, capsys)
    assert [found[f"G/{n}"] for n in ("Held.mat", "named.txt", "part.bin", "inc.cfg")] == [
        "used"
    ] * 4
    assert found["G/Dead.mat"] == "unused"
    assert "not searched" not in run(capsys)[1]


@pytest.mark.parametrize(
    "content",
    [
        b"MZ\x90\x00\x03\x00",
        'class C { string a = "x"; }'.encode("utf-16-le"),  # no byte order mark
        b"version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 1\n",
    ],
)
def test_a_referrer_that_cannot_be_read_is_counted_and_named(project, capsys, content):
    add(project, {"Assets/G/Dead.mat": YAML})
    add(project, {"Assets/G/lib.dll": content, "Assets/G/blob.bytes": content})
    found = states(project, capsys)
    assert found["G/Dead.mat"] == "unproven why=binary"
    out = run(capsys)[1]
    assert "2 " in out and "not searched" in out and "Assets/G/blob.bytes" in out
    report = (project / "out.txt").read_text(encoding="utf-8")
    assert "not searched: Assets/G/lib.dll" in report
    assert "not searched: Assets/G/blob.bytes" in report


def test_media_never_holds_a_reference(project, capsys):
    add(project, {"Assets/G/Dead.mat": YAML})
    media = ("a.PNG", "b.ogg", "c.mp4", "d.ttf", "e.psd", "f.wav", "g.fbx")
    add(project, {f"Assets/M/{name}": b"\x00\x01\x02" for name in media})
    assert states(project, capsys)["G/Dead.mat"] == "unused"


READERS = (
    (asset_unused, []),
    (asset_ref, ["refs", guid(100)]),
    (asset_ref, ["guid", guid(100)]),
    (asset_meta, []),
    (asset_meta, ["--dangling"]),
    (asset_shaders, []),
    (asset_shader_usage, ["Game/One"]),
    (asset_shader_dups, []),
    (asset_mods, ["diff", "--source", "Assets/G", "--install", "Installed"]),
)


def test_reading_runs_git_without_locks_and_leaves_the_index(project, monkeypatch, capsys):
    add(project, {"Assets/G/Held.mat": YAML, "Assets/G/One.shader": 'Shader "Game/One" {}\n'})
    (project / "Installed").mkdir()
    git(project, "add", "-A")
    git(project, "commit", "-qm", "fixture")
    # Stale stat information is what makes git want to write the index back.
    for path in project.rglob("*.mat"):
        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    top = subprocess.run(
        ["git", "rev-parse", "--absolute-git-dir"],
        cwd=project,
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    index = Path(top.stdout.strip()) / "index"
    before = (index.read_bytes(), index.stat().st_mtime_ns)
    monkeypatch.delenv("GIT_OPTIONAL_LOCKS", raising=False)
    locks = []
    real = subprocess.run

    def watched(args, *rest, **kwargs):
        if args[0] == "git":
            env = kwargs.get("env")
            locks.append((args, (os.environ if env is None else env).get("GIT_OPTIONAL_LOCKS")))
        return real(args, *rest, **kwargs)

    monkeypatch.setattr(subprocess, "run", watched)
    for tool, argv in READERS:
        assert tool.main(argv) in (0, 1), (tool.__name__, capsys.readouterr())
    assert len(locks) > 20
    assert [args for args, value in locks if value != "0"] == []
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before
