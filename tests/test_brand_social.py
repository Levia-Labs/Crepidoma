import subprocess

import brand_social
import brand_text
import pytest
from PIL import Image, ImageFont, features

INPUTS = {
    "--title": "Hello share image",
    "--out": "out/share.png",
    "--font": "type face.ttf",
    "--color": "#ffffff",
    "--background": "#102030",
}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    # Pillow's embedded test face, so no font file lives in the repository.
    face = ImageFont.load_default(size=10).path.getvalue()
    (tmp_path / "type face.ttf").write_bytes(face)
    return tmp_path


def flat(options):
    return [x for pair in options.items() for x in pair]


def run(*extra, title=INPUTS["--title"], out=INPUTS["--out"]):
    return brand_social.main([*flat({**INPUTS, "--title": title, "--out": out}), *extra])


def ink(path):
    with Image.open(path) as image:
        return image.convert("L").point(lambda v: 255 * (v > 128)).getbbox()


def test_default_size_and_text_inside_the_padding(repo, capsys):
    assert run() == 0
    with Image.open(repo / "out" / "share.png") as image:
        assert image.size == (1200, 630) and image.mode == "RGB"
        assert image.getpixel((0, 0)) == (16, 32, 48)
    box = ink(repo / "out" / "share.png")
    assert box and box[0] > 60 and box[2] < 1140 and box[1] > 40 and box[3] < 590
    assert "share.png 1200x630" in capsys.readouterr().out


def test_long_titles_wrap(repo):
    for number, title in enumerate(("many words " * 12, "two\nlines")):
        assert run(title=title, out=f"{number}.png") == 0
        box = ink(repo / f"{number}.png")
        assert box[0] >= 60 and box[2] <= 1200 - 60


def test_title_that_cannot_fit(repo, capsys):
    assert run(title="word " * 2000) == 1
    assert "does not fit" in capsys.readouterr().err
    assert not (repo / "out").exists()


def test_characters_the_font_lacks_are_not_drawn_as_boxes(repo, capsys):
    assert run(title="ok \u4e2d\U0001f600") == 1
    assert "U+4E2D" in capsys.readouterr().err


def test_background_image_and_jpeg_from_config(repo, monkeypatch):
    base = repo / "site one" / "assets"
    base.mkdir(parents=True)
    Image.new("RGB", (1600, 900), (90, 10, 10)).save(base / "bg.png")
    (repo / "crepidoma.toml").write_text(
        '[brand.social]\nimage = "site one/assets/bg.png"\nfont = "type face.ttf"\n'
        'color = "#fff"\nsize = "800x400"\ntitle = "From config"\nout = "web/card.jpg"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(base)
    assert brand_social.main([]) == 0
    with Image.open(repo / "web" / "card.jpg") as image:
        assert image.size == (800, 400) and image.format == "JPEG"
        assert abs(image.getpixel((2, 2))[0] - 90) < 6


@pytest.mark.parametrize("flag", list(INPUTS))
def test_missing_input(repo, capsys, flag):
    assert brand_social.main(flat({k: v for k, v in INPUTS.items() if k != flag})) == 2
    assert flag in capsys.readouterr().err


def test_small_background_image_is_not_upscaled(repo):
    Image.new("RGB", (100, 100)).save(repo / "bg.png")
    assert run("--image", "bg.png") == 1
    assert run("--image", "bg.png", "--upscale") == 0


def test_outputs_never_replace_inputs(repo):
    Image.new("RGB", (1200, 630)).save(repo / "bg.png")
    before = (repo / "bg.png").read_bytes()
    assert run("--image", "bg.png", "--force", out="bg.png") == 2
    assert (repo / "bg.png").read_bytes() == before
    assert run() == 0 and run() == 1 and run("--force") == 0


@pytest.mark.parametrize(
    "extra", [("--size", "0x10"), ("--align", "up"), ("--padding", "0.5"), ("--quality", "0")]
)
def test_bad_values(repo, extra):
    assert run(*extra) == 2


def test_a_wide_word_shrinks_before_anything_splits_it(repo):
    word = "Extraordinarily"
    font, lines, _ = brand_text.layout(word, repo / "type face.ttf", 100, (500, 400))
    assert lines == [word] and font.size < 100


def test_a_word_is_split_only_when_asked(repo, capsys):
    assert run(title="an " + "W" * 90) == 1
    error = capsys.readouterr().err
    assert "WWWW" in error and "26 px" in error and "--break-words" in error
    assert not (repo / "out").exists()
    assert run("--break-words", title="an " + "W" * 90) == 0
    box = ink(repo / "out" / "share.png")
    assert box[0] >= 60 and box[2] <= 1140


@pytest.mark.parametrize("space", ["\u00a0", "\u202f", "\u2007"])
def test_no_line_break_at_a_non_breaking_space(space):
    class Font:
        getlength = staticmethod(len)

    assert brand_text.wrap(f"aa bb{space}cc", Font(), 5) == ["aa", f"bb{space}cc"]


@pytest.mark.parametrize("space", ["\u00a0", "\u202f", "\u2007"])
def test_a_non_breaking_space_the_font_lacks_is_never_a_box(repo, capsys, monkeypatch, space):
    # Pillow's basic layout draws a box; Raqm, where installed, draws a plain space instead.
    monkeypatch.setattr(ImageFont.core, "HAVE_RAQM", False)
    assert run(title=f"10{space}km") == 1
    assert f"U+{ord(space):04X}" in capsys.readouterr().err
    assert not (repo / "out").exists()


@pytest.mark.skipif(not features.check("raqm"), reason="needs Pillow's Raqm layout")
@pytest.mark.parametrize("space", ["\u00a0", "\u202f", "\u2007"])
def test_raqm_draws_a_missing_non_breaking_space_as_a_space(repo, space):
    font = brand_text.open_font(repo / "type face.ttf", 40)
    assert brand_text.missing_glyphs(font, space) == []
    assert font.getmask(space).getbbox() is None
