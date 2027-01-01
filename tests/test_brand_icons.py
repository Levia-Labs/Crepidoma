import subprocess

import brand_icons
import pytest
from PIL import Image, ImageCms, ImageDraw

LAYOUTS = (
    ("", "art/mark.png", "public"),
    ("apps/web site", "design src/mark \u00e9.png", "static files"),
)
DEFAULTS = [
    "apple-touch-icon.png",
    "favicon-48x48.png",
    "favicon-96x96.png",
    "favicon.ico",
    "icon-192.png",
    "icon-512.png",
    "icon-maskable-192.png",
    "icon-maskable-512.png",
]
NO_PLATES = ("--maskable-sizes", "", "--apple-sizes", "")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def save(path, image, **options):
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, **options)
    return path


def square(path, side=600, colour=(200, 40, 40, 255)):
    image = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    image.paste(colour, (side // 10, side // 10, side - side // 10, side - side // 10))
    return save(path, image)


def run(*extra):
    return brand_icons.main(["--source", "art.png", "--out", "out", *extra])


@pytest.mark.parametrize("project,source,out", LAYOUTS)
def test_full_set_on_any_layout(repo, monkeypatch, capsys, project, source, out):
    base = repo / project
    square(base / source)
    monkeypatch.chdir(base)
    assert brand_icons.main(["--source", source, "--out", out, "--background", "#102030"]) == 0
    assert sorted(p.name for p in (base / out).iterdir()) == DEFAULTS
    assert len(capsys.readouterr().out) < 1024
    with Image.open(base / out / "favicon.ico") as ico:
        assert ico.info["sizes"] == {(16, 16), (32, 32), (48, 48)}
    with Image.open(base / out / "icon-512.png") as icon:
        assert icon.size == (512, 512) and icon.getpixel((0, 0))[3] == 0
    for name in ("apple-touch-icon.png", "icon-maskable-512.png"):
        with Image.open(base / out / name) as icon:
            assert icon.mode == "RGB" and icon.getpixel((0, 0)) == (16, 32, 48)


@pytest.mark.parametrize("shape", ["rectangle", "ellipse"])
def test_maskable_art_stays_in_the_safe_zone(repo, shape):
    image = Image.new("RGBA", (600, 600), (0, 0, 0, 0))
    getattr(ImageDraw.Draw(image), shape)((0, 0, 599, 599), fill=(255, 255, 255, 255))
    save(repo / "art.png", image)
    assert run("--background", "#000000") == 0
    with Image.open(repo / "out" / "icon-maskable-512.png") as icon:
        grey = icon.convert("L")
    left, _, right, _ = grey.point(lambda v: 255 * (v > 128)).getbbox()
    pixels = grey.load()
    far = max(
        (x - 255.5) ** 2 + (y - 255.5) ** 2
        for x in range(512)
        for y in range(512)
        if pixels[x, y] > 128
    )
    assert far**0.5 <= 0.4 * 512 + 1
    width = (right - left) / 512
    assert 0.53 < width < 0.58 if shape == "rectangle" else 0.77 < width < 0.81


def test_missing_background_names_the_flag_and_key(repo, capsys):
    square(repo / "art.png")
    assert run() == 2
    error = capsys.readouterr().err
    assert "--background" in error and "[brand] background" in error
    assert not (repo / "out").exists()
    assert run("--maskable-sizes", "", "--apple-sizes", "none") == 0


@pytest.mark.parametrize("missing", ["--source", "--out"])
def test_missing_input(repo, capsys, missing):
    args = {"--source": "art.png", "--out": "out"}
    del args[missing]
    assert brand_icons.main([x for pair in args.items() for x in pair]) == 2
    assert missing in capsys.readouterr().err


def test_config_keys_and_command_line_wins(repo, monkeypatch):
    square(repo / "art.png")
    (repo / "crepidoma.toml").write_text(
        '[brand]\nsource = "art.png"\nout = "web"\nbackground = "#000"\n'
        "app_sizes = [64]\nmaskable_sizes = []\napple_sizes = [120, 180]\n",
        encoding="utf-8",
    )
    (repo / "deep").mkdir()
    monkeypatch.chdir(repo / "deep")
    assert brand_icons.main(["--favicon-sizes", "24", "--ico-sizes", ""]) == 0
    assert sorted(p.name for p in (repo / "web").iterdir()) == [
        "apple-touch-icon-120x120.png",
        "apple-touch-icon-180x180.png",
        "favicon-24x24.png",
        "icon-64.png",
    ]


def test_unknown_config_key(repo, capsys):
    (repo / "crepidoma.toml").write_text('[brand]\nsourse = "a.png"\n', encoding="utf-8")
    assert run() == 2
    assert "sourse" in capsys.readouterr().err


def test_upscaling_is_refused_unless_asked(repo, capsys):
    square(repo / "art.png", side=200)
    assert run("--background", "#fff") == 1
    assert "--upscale" in capsys.readouterr().err
    assert not (repo / "out").exists()
    assert run("--background", "#fff", "--upscale") == 0


def test_existing_and_input_files_are_kept(repo, capsys):
    square(repo / "art.png")
    assert run("--background", "#fff") == 0
    assert run("--background", "#fff") == 1
    assert "--force" in capsys.readouterr().err
    assert run("--background", "#fff", "--force") == 0
    own = square(repo / "out" / "icon-512.png")
    before = own.read_bytes()
    args = ["--source", "out/icon-512.png", "--out", "out", "--background", "#fff", "--force"]
    assert brand_icons.main(args) == 2
    assert own.read_bytes() == before


def test_sixteen_bit_grey_keeps_its_levels_and_transparency(repo):
    image = Image.new("I;16", (512, 512), 32768)
    image.paste(0, (0, 0, 256, 512))
    save(repo / "art.png", image, transparency=0)
    assert run(*NO_PLATES) == 0
    with Image.open(repo / "out" / "icon-512.png") as icon:
        assert icon.getpixel((10, 10))[3] == 0
        assert icon.getpixel((500, 500)) == (128, 128, 128, 255)


def test_resizing_does_not_bleed_hidden_colour(repo):
    image = Image.new("RGBA", (1000, 1000), (0, 255, 0, 0))
    image.paste((255, 0, 0, 255), (333, 333, 667, 667))
    save(repo / "art.png", image)
    assert run(*NO_PLATES) == 0
    with Image.open(repo / "out" / "favicon-96x96.png") as icon:
        assert all(g < 8 for _, (_, g, _, a) in icon.getcolors(10000) if a > 8)


def test_palette_transparency(repo):
    palette = Image.new("P", (512, 512), 1)
    palette.putpalette([0, 0, 0, 10, 200, 30])
    palette.paste(0, (0, 0, 100, 100))
    save(repo / "art.png", palette, transparency=0)
    assert run(*NO_PLATES) == 0
    with Image.open(repo / "out" / "icon-512.png") as icon:
        assert icon.getpixel((5, 5))[3] == 0 and icon.getpixel((500, 500)) == (10, 200, 30, 255)


@pytest.mark.parametrize("name,content", [("art.svg", b"<svg/>"), ("art.png", b"not an image")])
def test_unreadable_source(repo, capsys, name, content):
    (repo / name).write_bytes(content)
    assert brand_icons.main(["--source", name, "--out", "out"]) == 2
    assert name in capsys.readouterr().err


def test_fully_transparent_source(repo):
    save(repo / "art.png", Image.new("RGBA", (600, 600), (0, 0, 0, 0)))
    assert run("--background", "#fff") == 2


@pytest.mark.parametrize("mode", ["RGB", "P"])
def test_embedded_colour_profile_is_applied(repo, mode):
    # An sRGB profile with the red and green primaries exchanged: its red is sRGB green.
    profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    red, green = profile.index(b"rXYZ"), profile.index(b"gXYZ")
    profile[red : red + 4], profile[green : green + 4] = b"gXYZ", b"rXYZ"
    image = Image.new("RGB", (512, 512), (255, 0, 0)).convert(mode)
    save(repo / "art.png", image, icc_profile=bytes(profile))
    assert run(*NO_PLATES) == 0
    with Image.open(repo / "out" / "icon-512.png") as icon:
        r, g, _, _ = icon.getpixel((256, 256))
        assert r < 60 and g > 200 and "icc_profile" not in icon.info  # scrub:allow attribute
