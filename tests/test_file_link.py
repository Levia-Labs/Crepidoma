"""repo:link prints one bare file URI per path, in the form the running OS opens."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import file_link

C, D, BS = "C:", "D:", "\\"  # invented paths are built from pieces
WIN_BASE = f"{C}/work/repo"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("docs/a.md", f"file:///{C}/work/repo/docs/a.md"),
        (rf"{D}\Temp\a.png", f"file:///{D}/Temp/a.png"),
        (f"/{D[0].lower()}/Temp/a.png", f"file:///{D}/Temp/a.png"),
        ("two words.txt", f"file:///{C}/work/repo/two%20words.txt"),
        ("zażółć.md", f"file:///{C}/work/repo/za%C5%BC%C3%B3%C5%82%C4%87.md"),
        ("../b.md", f"file:///{C}/work/b.md"),
        (f"{BS * 2}host{BS}share{BS}a b.md", "file://host/share/a%20b.md"),
        ("50%#1?.md", f"file:///{C}/work/repo/50%25%231%3F.md"),
    ],
)
def test_windows_form(path: str, expected: str) -> None:
    assert file_link.file_link(path, system="nt", base=WIN_BASE) == expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [("/srv/a/b.png", "file:///srv/a/b.png"), ("x y.md", "file:///srv/repo/x%20y.md")],
)
def test_posix_form(path: str, expected: str) -> None:
    assert file_link.file_link(path, system="posix", base="/srv/repo") == expected


def test_wsl_form_opens_from_windows() -> None:
    uri = file_link.file_link("/srv/b c.png", system="posix", base="/srv", wsl_distro="Ubuntu")
    assert uri == "file://wsl.localhost/Ubuntu/srv/b%20c.png"


def test_existing_file_prints_only_its_uri(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "a b.md").write_text("x", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert file_link.main(["a b.md"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("file://")
    assert out.endswith("/a%20b.md\n")


def test_missing_file_is_named_and_exits_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    assert file_link.main(["absent.md"]) == 1
    assert capsys.readouterr().out.startswith("missing: file://")


def test_no_arguments_is_a_usage_error() -> None:
    assert file_link.main([]) == 2
