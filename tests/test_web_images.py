"""web_shrink and web_webp: which files are written where; pixel tests need Pillow."""

import io
import random
import struct
import subprocess
import zlib
from pathlib import Path

import pytest
import web_images
import web_shrink
import web_webp


@pytest.fixture(params=["art", "sub project/raw pictures"])
def art(request, tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / request.param
    (folder / "deep").mkdir(parents=True)
    for name in ("a.png", "deep/b.PNG"):
        (folder / name).write_bytes(b"x" * 4000)
    (folder / "note.txt").write_text("no", encoding="utf-8")
    return folder


@pytest.fixture
def fake(monkeypatch) -> None:
    """Encoders that stand in for Pillow: halve the bytes."""
    monkeypatch.setattr(web_shrink, "shrink_bytes", lambda data, *_: data[: len(data) // 2])
    monkeypatch.setattr(web_webp, "to_webp", lambda data, *_: b"webp" + data[:8])


@pytest.mark.parametrize("seed", range(40))
def test_plan_keeps_every_target_inside_the_output(seed, tmp_path):
    rng = random.Random(seed)  # noqa: S311
    parts = ["".join(rng.choice("ab .é") for _ in range(3)).strip(" .") or "x" for _ in range(3)]
    source = tmp_path.joinpath("in", *parts[:2], parts[2] + ".png")
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"x")
    [(found, target)] = web_images.plan([str(tmp_path / "in")], (".png",), tmp_path / "o", ".webp")
    assert found == source
    assert target.is_relative_to(tmp_path / "o") and target.suffix == ".webp"


def test_shrink_without_a_flag_only_reports(art, fake, capsys):
    assert web_shrink.main([str(art)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("dry run, nothing written: 2 of 2 would shrink")
    assert (art / "a.png").stat().st_size == 4000


def test_shrink_out_copies_and_keeps_originals(art, fake, tmp_path):
    assert web_shrink.main([str(art), "--out", str(tmp_path / "small")]) == 0
    assert (tmp_path / "small" / "deep" / "b.PNG").stat().st_size == 2000
    assert (art / "a.png").stat().st_size == 4000
    assert web_shrink.main([str(art), "--out", str(tmp_path / "small")]) == 2
    assert web_shrink.main([str(art), "--out", str(tmp_path / "small"), "--force"]) == 0


def test_shrink_in_place_rewrites(art, fake, capsys):
    assert web_shrink.main([str(art), "--in-place"]) == 0
    assert (art / "a.png").stat().st_size == 2000
    assert capsys.readouterr().out.startswith("ok 2 of 2 shrunk")


def test_out_may_not_overwrite_a_source(art, fake, capsys):
    assert web_shrink.main([str(art), "--out", str(art), "--force"]) == 2
    assert "--in-place" in capsys.readouterr().err
    assert (art / "a.png").stat().st_size == 4000


def test_one_bad_image_writes_nothing(art, fake, monkeypatch, tmp_path, capsys):
    def explode(data, *_):
        raise web_images.ImageError("not a readable image")

    monkeypatch.setattr(web_webp, "to_webp", explode)
    assert web_webp.main([str(art), "--out", str(tmp_path / "w")]) == 1
    assert not (tmp_path / "w").exists()
    assert "a.png" in capsys.readouterr().err


def test_webp_names_follow_the_sources(art, fake, tmp_path, capsys):
    assert web_webp.main([str(art), "--out", str(tmp_path / "w")]) == 0
    assert (tmp_path / "w" / "deep" / "b.webp").read_bytes().startswith(b"webp")
    assert capsys.readouterr().out.startswith("ok 2 of 2 converted")
    assert web_webp.main([str(art), "--out", str(tmp_path / "w")]) == 2


def test_no_images_is_an_error(tmp_path, monkeypatch, fake):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "empty").mkdir()
    for module in (web_shrink, web_webp):
        assert module.main(["empty", "--out", "o"]) == 2
        assert module.main(["missing.png", "--out", "o"]) == 2
    (tmp_path / "one.png").write_bytes(b"x")
    (tmp_path / "one.jpg").write_bytes(b"x")
    assert web_webp.main(["one.png", "one.jpg", "--out", "o"]) == 2
    assert web_webp.main(["one.png"]) == 2


def image_bytes(mode: str, size: tuple[int, int], fmt: str = "PNG", **save) -> bytes:
    image_module = pytest.importorskip("PIL.Image")
    image = image_module.effect_noise(size, 60).convert(mode)
    if mode == "RGBA":
        image.paste((0, 0, 0, 0), (0, 0, size[0] // 2, size[1]))
    out = io.BytesIO()
    image.save(out, format=fmt, **save)
    return out.getvalue()


def test_real_shrink_keeps_size_and_transparency():
    image_module = pytest.importorskip("PIL.Image")
    smaller = web_shrink.shrink_bytes(image_bytes("RGBA", (64, 64)), 16, max_error=255)
    assert smaller is not None
    with image_module.open(io.BytesIO(smaller)) as image:
        assert image.size == (64, 64)
        assert image.convert("RGBA").getpixel((0, 0))[3] == 0
    with pytest.raises(web_images.ImageError):
        web_shrink.shrink_bytes(b"nope", 16)


def test_real_webp_resizes_down_only_and_keeps_alpha():
    image_module = pytest.importorskip("PIL.Image")
    data = image_bytes("RGBA", (64, 32))
    for width, expected in ((16, (16, 8)), (900, (64, 32)), (None, (64, 32))):
        with image_module.open(io.BytesIO(web_webp.to_webp(data, width, 80))) as image:
            assert image.size == expected
            assert image.mode == "RGBA"
    with pytest.raises(web_images.ImageError):
        web_webp.to_webp(b"nope", None, 80)


def hand_png(depth: int, colour: int, width: int, row: bytes, trns: bytes = b"") -> bytes:
    """A PNG written by hand (colour type 0 grey, 2 RGB): one row repeated 64 times, stored."""

    def chunk(kind: bytes, body: bytes) -> bytes:
        checked = kind + body
        return struct.pack(">I", len(body)) + checked + struct.pack(">I", zlib.crc32(checked))

    head = struct.pack(">IIBBBBB", width, 64, depth, colour, 0, 0, 0)
    key = chunk(b"tRNS", trns) if trns else b""
    pixels = chunk(b"IDAT", zlib.compress((b"\x00" + row) * 64, 0))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + key + pixels + chunk(b"IEND", b"")


def raw_png(depth: int, colour: int) -> bytes:
    """A 64 pixel square ramp that compresses badly."""
    channels = {0: 1, 2: 3}[colour]
    return hand_png(depth, colour, 64, bytes(i % 251 for i in range(8 * channels * depth)))


def keyed_png(depth: int, samples: list[int], key: int) -> bytes:
    """A grey PNG of these samples whose tRNS chunk makes `key` the transparent one."""
    bits = "".join(format(sample, f"0{depth}b") for sample in samples)
    bits += "0" * (-len(bits) % 8)
    row = int(bits, 2).to_bytes(len(bits) // 8, "big")
    return hand_png(depth, 0, len(samples), row, struct.pack(">H", key))


def alphas(body: bytes) -> list[int]:
    """Alpha of the first row."""
    image_module = pytest.importorskip("PIL.Image")
    with image_module.open(io.BytesIO(body)) as image:
        rgba = image.convert("RGBA")
        return [rgba.getpixel((x, 0))[3] for x in range(rgba.width)]


@pytest.mark.parametrize("seed", range(40))
def test_exactly_the_keyed_grey_stays_transparent(seed):
    pytest.importorskip("PIL.Image")
    rng = random.Random(seed)  # noqa: S311
    depth = rng.choice([1, 2, 4, 8])
    key = rng.randrange(2**depth)
    samples = [rng.choice([key, rng.randrange(2**depth)]) for _ in range(64)]
    data = keyed_png(depth, samples, key)
    expected = [0 if sample == key else 255 for sample in samples]
    assert alphas(web_webp.to_webp(data, None, 80)) == expected


@pytest.mark.parametrize("depth", [2, 4, 8])
def test_shrink_keeps_a_grey_colour_key(depth):
    pytest.importorskip("PIL.Image")
    data = keyed_png(depth, [1] * 256 + [0] * 256, 1)
    smaller = web_shrink.shrink_bytes(data, 16, max_error=0)
    assert smaller is not None
    assert alphas(smaller) == [0] * 256 + [255] * 256


def test_an_rgb_colour_key_stays_transparent():
    pytest.importorskip("PIL.Image")
    row = b"\x01\x02\x03" * 32 + b"\xc8\x64\x32" * 32
    data = hand_png(8, 2, 64, row, struct.pack(">HHH", 1, 2, 3))
    expected = [0] * 32 + [255] * 32
    assert alphas(web_webp.to_webp(data, None, 80)) == expected
    assert alphas(web_shrink.shrink_bytes(data, 16, max_error=0)) == expected


def test_a_sixteen_bit_colour_key_is_refused():
    pytest.importorskip("PIL.Image")
    data = hand_png(16, 2, 4, bytes(24), struct.pack(">HHH", 0, 0, 0))
    with pytest.raises(web_images.ImageError):
        web_webp.to_webp(data, None, 80, allow_8bit=True)


def animated(fmt: str) -> bytes:
    image_module = pytest.importorskip("PIL.Image")
    first, second = (image_module.new("RGB", (8, 8), colour) for colour in ("red", "blue"))
    out = io.BytesIO()
    first.save(out, fmt, save_all=True, append_images=[second])
    return out.getvalue()


@pytest.mark.parametrize(("fmt", "name"), [("PNG", "a.png"), ("GIF", "a.gif"), ("WEBP", "a.webp")])
def test_an_animated_source_is_refused_by_name(fmt, name, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / name).write_bytes(animated(fmt))
    assert web_webp.main([name, "--out", "w"]) == 1
    message = capsys.readouterr().err
    assert name in message and "animated" in message
    assert not (tmp_path / "w").exists()


def test_shrink_keeps_every_frame_or_refuses(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.png").write_bytes(animated("PNG"))
    assert web_shrink.main(["a.png", "--out", "o"]) == 0
    assert (tmp_path / "o" / "a.png").read_bytes() == (tmp_path / "a.png").read_bytes()
    (tmp_path / "a.gif").write_bytes(animated("GIF"))
    assert web_shrink.main(["a.gif", "--out", "o2"]) == 1
    assert "a.gif" in capsys.readouterr().err


def test_a_multi_picture_jpeg_is_not_an_animation():
    pytest.importorskip("PIL.Image")
    assert web_webp.to_webp(animated("MPO"), None, 80)


@pytest.mark.parametrize("colour", [0, 2])
def test_shrink_keeps_sixteen_bit_files(colour, tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "deep.png").write_bytes(raw_png(16, colour))
    assert web_shrink.shrink_bytes(raw_png(16, colour), 16, max_error=255) is None
    assert web_shrink.main(["deep.png", "--in-place"]) == 0
    assert (tmp_path / "deep.png").read_bytes() == raw_png(16, colour)
    assert "1 kept as 16-bit" in capsys.readouterr().out


def test_webp_refuses_to_drop_sixteen_bit_depth(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "deep.png").write_bytes(raw_png(16, 0))
    assert web_webp.main(["deep.png", "--out", "w"]) == 1
    assert not (tmp_path / "w").exists()
    assert "--allow-8bit" in capsys.readouterr().err


def test_allowed_eight_bit_webp_scales_the_samples():
    image_module = pytest.importorskip("PIL.Image")
    deep = io.BytesIO()
    image_module.new("I;16", (8, 8), 0x4000).save(deep, "PNG")
    body = web_webp.to_webp(deep.getvalue(), None, 100, allow_8bit=True)
    with image_module.open(io.BytesIO(body)) as image:
        assert image.convert("L").getpixel((0, 0)) == pytest.approx(64, abs=3)


def test_shrink_never_makes_a_visible_change():
    image_module = pytest.importorskip("PIL.Image")
    ramp = image_module.linear_gradient("L").resize((128, 128))
    turned = ramp.rotate(90)
    picture = image_module.merge("RGB", (ramp, turned, ramp.rotate(180)))
    out = io.BytesIO()
    picture.save(out, "PNG", compress_level=0)
    assert web_shrink.shrink_bytes(out.getvalue(), 4) is None
    assert web_shrink.shrink_bytes(out.getvalue(), 4, max_error=255) is not None


def test_colour_profiles_survive():
    image_module = pytest.importorskip("PIL.Image")
    cms = pytest.importorskip("PIL.ImageCms")
    profile = cms.ImageCmsProfile(cms.createProfile("sRGB")).tobytes()
    flat = image_module.new("RGB", (64, 64), (200, 30, 30))
    out = io.BytesIO()
    flat.save(out, "PNG", icc_profile=profile, compress_level=0)
    for body in (
        web_webp.to_webp(out.getvalue(), None, 80),
        web_shrink.shrink_bytes(out.getvalue(), 16),
    ):
        with image_module.open(io.BytesIO(body)) as image:
            assert image.info.get("icc_profile") == profile
