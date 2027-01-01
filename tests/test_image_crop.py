"""Crop and upscale a box of an image."""

import image_crop
import pytest


@pytest.fixture
def shot(tmp_path, monkeypatch):
    image = pytest.importorskip("PIL.Image")
    monkeypatch.chdir(tmp_path)
    picture = image.new("RGB", (8, 6), (10, 20, 30))
    picture.putpixel((2, 1), (200, 0, 0))
    path = tmp_path / "Game Shots" / "été.png"
    path.parent.mkdir()
    picture.save(path)
    return path


def test_crop_upscales_with_hard_pixels(shot, tmp_path, capsys):
    from PIL import Image

    argv = [str(shot), "--box", "2,1,4,3", "--scale", "4", "--out", "out/c.png"]
    assert image_crop.main(argv) == 0
    assert capsys.readouterr().out.strip().endswith("c.png 8x8")
    with Image.open(tmp_path / "out" / "c.png") as got:
        assert got.getpixel((3, 3)) == (200, 0, 0) and got.getpixel((4, 0)) == (10, 20, 30)


def test_grid_lines_follow_source_pixels(shot, tmp_path):
    from PIL import Image

    argv = [str(shot), "--box", "0,0,4,4", "--scale", "3", "--grid", "2", "--out", "g.png"]
    assert image_crop.main([*argv, "--grid-colour", "00ff00"]) == 0
    with Image.open(tmp_path / "g.png") as got:
        assert got.getpixel((6, 1)) == (0, 255, 0) and got.getpixel((1, 1)) == (10, 20, 30)


def test_input_is_never_overwritten(shot):
    before = shot.read_bytes()
    assert image_crop.main([str(shot), "--box", "0,0,2,2", "--out", str(shot)]) == 2
    assert shot.read_bytes() == before


@pytest.mark.parametrize(
    ("box", "scale", "code"), [("90,90,99,99", "2", 2), ("0,0,2,2", "0", 2), ("1,2", "2", 2)]
)
def test_bad_arguments(shot, box, scale, code):
    assert image_crop.main([str(shot), "--box", box, "--scale", scale, "--out", "x.png"]) == code


def test_unreadable_input_is_a_failure(shot, tmp_path):
    (tmp_path / "bad.png").write_bytes(b"nope")
    assert image_crop.main(["bad.png", "--box", "0,0,2,2", "--out", "x.png"]) == 1
