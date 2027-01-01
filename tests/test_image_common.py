"""Boxes, colours, safe outputs and config of the image tools."""

import random

import image_common as common
import pytest


def test_box_round_trips_random_values():
    rng = random.Random(1)  # noqa: S311 - seeded test data
    for _ in range(200):
        x0, y0 = rng.randrange(-50, 500), rng.randrange(-50, 500)
        box = (x0, y0, x0 + rng.randrange(1, 300), y0 + rng.randrange(1, 300))
        assert common.parse_box(" , ".join(map(str, box))) == box
        width, height = rng.randrange(1, 400), rng.randrange(1, 400)
        try:
            left, top, right, bottom = common.clamp_box(box, width, height)
        except common.ImageError:
            continue
        assert 0 <= left < right <= width and 0 <= top < bottom <= height


@pytest.mark.parametrize("text", ["", "1,2,3", "a,b,c,d", "5,0,5,4", "0,4,4,1"])
def test_bad_box_is_a_usage_error(text):
    with pytest.raises(common.ImageError) as error:
        common.parse_box(text)
    assert error.value.code == 2


def test_colour_forms():
    assert common.parse_colour("#FF00ff") == (255, 0, 255)
    assert common.parse_colour("010203") == (1, 2, 3)
    with pytest.raises(common.ImageError):
        common.parse_colour("red")


def test_output_never_overwrites_an_input(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / "a shot.png"
    source.write_bytes(b"x")
    with pytest.raises(common.ImageError):
        common.safe_output(common.Path("a shot.png"), [source])
    with pytest.raises(common.ImageError):
        common.safe_output(tmp_path / "notes.txt", [source])
    assert common.safe_output(tmp_path / "out.png", [source]).name == "out.png"


def test_config_is_read_from_the_repo_top(tmp_path):
    (tmp_path / "crepidoma.toml").write_text("[image]\ntolerance = 3\n", encoding="utf-8")
    nested = tmp_path / "Other Game" / "Deep"
    nested.mkdir(parents=True)
    assert common.settings(nested)["tolerance"] == 3
