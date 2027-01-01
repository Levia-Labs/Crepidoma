"""16-bit, palette, alpha and 1-bit images keep their meaning in diff, crop and sheet."""

import struct
import zlib

import image_crop
import image_diff
import image_sheet
import pytest

Image = pytest.importorskip("PIL.Image")


def grey16(path, values, size=(8, 8)):
    image = Image.new("I;16", size)
    image.putdata(values if isinstance(values, list) else [values] * (size[0] * size[1]))
    image.save(path)
    return path


@pytest.fixture(autouse=True)
def here(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_diff_sees_one_step_of_a_16_bit_image(here, capsys):
    grey16(here / "a.png", 40000)
    grey16(here / "b.png", 40001)  # scrub:allow one 16-bit step
    assert image_diff.main(["a.png", "b.png", "--max", "0"]) == 1
    assert "changed=100.00%" in capsys.readouterr().out
    assert image_diff.main(["a.png", "b.png", "--tolerance", "1", "--max", "0"]) == 0


def test_diff_compares_16_bit_with_8_bit_on_one_scale(here, capsys):
    grey16(here / "a.png", 100 * 257)
    Image.new("L", (8, 8), 100).save(here / "b.png")
    assert image_diff.main(["a.png", "b.png", "--max", "0"]) == 0
    Image.new("L", (8, 8), 101).save(here / "b.png")
    assert image_diff.main(["a.png", "b.png", "--max", "0"]) == 1


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "1"])
def test_diff_of_alpha_palette_and_bilevel(here, mode):
    first = Image.new("RGBA", (4, 4), (255, 255, 255, 255))
    second = first.copy()
    changed = {"RGBA": (255, 255, 255, 0), "LA": (255, 255, 255, 0)}.get(mode, (0, 0, 0, 255))
    second.putpixel((1, 2), changed)
    first.convert(mode).save(here / "a.png")
    second.convert(mode).save(here / "b.png")
    assert image_diff.main(["a.png", "a.png", "--max", "0"]) == 0
    assert image_diff.main(["a.png", "b.png", "--max", "0"]) == 1


def deep_colour(path):
    head = struct.pack(">IIBBBBB", 1, 1, 16, 2, 0, 0, 0)
    out = b"\x89PNG\r\n\x1a\n"
    for tag, data in ((b"IHDR", head), (b"IDAT", zlib.compress(bytes(7))), (b"IEND", b"")):
        out += struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    path.write_bytes(out)


def test_16_bit_colour_is_refused_not_silently_reduced(here, capsys):
    deep_colour(here / "a.png")
    assert image_diff.main(["a.png", "a.png"]) == 1
    assert image_crop.main(["a.png", "--box", "0,0,1,1", "--out", "c.png"]) == 1
    assert capsys.readouterr().err.count("16-bit colour") == 2


def test_crop_keeps_16_bit_values(here):
    grey16(here / "a.png", [1000 + i for i in range(64)])
    assert image_crop.main(["a.png", "--box", "1,0,3,1", "--scale", "2", "--out", "c.png"]) == 0
    with Image.open(here / "c.png") as got:
        assert got.mode.startswith("I")
        assert [got.getpixel((x, 0)) for x in range(4)] == [1001, 1001, 1002, 1002]
    argv = ["a.png", "--box", "0,0,4,4", "--grid", "2", "--out", "g.png"]
    assert image_crop.main(argv) == 2


@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "RGB", "RGBA"])
def test_crop_keeps_the_mode_and_pixels(here, mode):
    source = Image.new("RGBA", (4, 4), (255, 255, 255, 255))
    source.putpixel((1, 1), (0, 0, 0, 0))
    source.convert(mode).save(here / "a.png")
    assert image_crop.main(["a.png", "--box", "0,0,3,3", "--scale", "2", "--out", "c.png"]) == 0
    with Image.open(here / "a.png") as before, Image.open(here / "c.png") as got:
        assert got.mode == before.mode
        want = before.convert("RGBA").getpixel((1, 1))
        assert got.convert("RGBA").getpixel((2, 2)) == want
    assert image_crop.main(["a.png", "--box", "0,0,3,3", "--grid", "2", "--out", "g.png"]) == 0


def test_sheet_scales_16_bit_and_composites_alpha(here):
    (here / "shots").mkdir()
    grey16(here / "shots" / "a.png", 128 * 257, (32, 18))
    Image.new("RGBA", (32, 18), (255, 0, 0, 0)).save(here / "shots" / "b.png")
    assert image_sheet.main(["shots", "--out", "s.png", "--width", "200"]) == 0
    lay = image_sheet.layout(2, 1, 200, (32, 18))
    with Image.open(here / "s.png") as got:
        x, y = lay.origin(0, 0)
        assert got.getpixel((x + 20, y + 20)) == (128, 128, 128)
        x, y = lay.origin(1, 0)
        assert got.getpixel((x + 20, y + 20)) == image_sheet.BACKGROUND
