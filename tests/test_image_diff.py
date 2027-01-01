"""Changed area and score between two images or two folders."""

import image_diff
import pytest


@pytest.fixture
def pair(tmp_path, monkeypatch):
    image = pytest.importorskip("PIL.Image")
    monkeypatch.chdir(tmp_path)
    for folder in ("base", "new shots"):
        (tmp_path / folder).mkdir()
        image.new("RGB", (10, 10), (50, 50, 50)).save(tmp_path / folder / "a.png")
    changed = image.new("RGB", (10, 10), (50, 50, 50))
    changed.paste((50, 50, 60), (2, 3, 4, 8))
    changed.save(tmp_path / "new shots" / "a.png")
    return tmp_path


def test_score_and_box_are_reported(pair, capsys):
    assert image_diff.main(["base", "new shots"]) == 0
    out = capsys.readouterr().out
    assert "a.png changed=10.00% box=2,3,4,8" in out and "max=10.00% stills=1" in out


def test_tolerance_and_limit(pair, capsys):
    assert image_diff.main(["base", "new shots", "--max", "5"]) == 1
    assert image_diff.main(["base", "new shots", "--max", "10"]) == 0
    assert image_diff.main(["base/a.png", "new shots/a.png", "--tolerance", "10"]) == 0
    assert "changed=0.00% box=-" in capsys.readouterr().out


def test_limit_from_config(pair):
    (pair / "crepidoma.toml").write_text("[image]\nmax_changed = 1\n", encoding="utf-8")
    assert image_diff.main(["base", "new shots"]) == 1
    assert image_diff.main(["base", "new shots", "--max", "50"]) == 0


def test_mask_is_written_and_never_over_an_input(pair):
    from PIL import Image

    assert image_diff.main(["base", "new shots", "--out", "masks"]) == 0
    with Image.open(pair / "masks" / "a.png") as mask:
        assert mask.getpixel((2, 3)) == 255 and mask.getpixel((0, 0)) == 0
    before = (pair / "base" / "a.png").read_bytes()
    assert image_diff.main(["base", "new shots", "--out", "base"]) == 2
    assert (pair / "base" / "a.png").read_bytes() == before


def test_size_mismatch_and_unpaired_fail(pair, capsys):
    from PIL import Image

    Image.new("RGB", (4, 4)).save(pair / "base" / "only.png")
    assert image_diff.main(["base", "new shots"]) == 1
    assert "only.png only in base" in capsys.readouterr().out
    Image.new("RGB", (4, 4)).save(pair / "new shots" / "only.png")
    Image.new("RGB", (5, 4)).save(pair / "base" / "only.png")
    assert image_diff.main(["base", "new shots"]) == 1
    assert "size mismatch 5x4 vs 4x4" in capsys.readouterr().out


def test_empty_or_wrong_inputs(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert image_diff.main(["a", "b"]) == 1
    assert image_diff.main(["a", "gone"]) == 2
    assert "no PNG" in capsys.readouterr().err
