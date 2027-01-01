"""Labelled contact sheet of capture folders."""

import image_sheet
import pytest


def test_layout_keeps_cells_inside_the_sheet():
    for rows in (1, 3, 9):
        for cols in (1, 2, 5):
            lay = image_sheet.layout(rows, cols, 900, (9, 16))
            x, y = lay.origin(rows - 1, cols - 1)
            assert x + lay.cell_w <= lay.sheet_w and y + lay.cell_h <= lay.sheet_h


def test_sheet_of_two_folders_marks_missing_cells(tmp_path, monkeypatch, capsys):
    image = pytest.importorskip("PIL.Image")
    monkeypatch.chdir(tmp_path)
    for folder, names in (("before", ["a.png", "b.png"]), ("Art Pass/after", ["a.png"])):
        (tmp_path / folder).mkdir(parents=True)
        for name in names:
            image.new("RGB", (32, 18), (200, 100, 0)).save(tmp_path / folder / name)
    assert image_sheet.main(["before", "Art Pass/after", "--out", "s.png", "--width", "400"]) == 0
    assert "rows=2 cols=2 missing=1" in capsys.readouterr().out
    with image.open(tmp_path / "s.png") as got:
        assert got.width == 400


def test_errors(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "empty").mkdir()
    assert image_sheet.main(["empty", "--out", "s.png"]) == 1
    assert image_sheet.main(["gone", "--out", "s.png"]) == 2
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "a.png").write_bytes(b"x")
    assert image_sheet.main(["full", "--out", "full/a.png"]) == 2
    assert image_sheet.main(["full", "--out", "s.png", "--width", "10"]) == 2
    assert (tmp_path / "full" / "a.png").read_bytes() == b"x"
