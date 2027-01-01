# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11"]
# ///
"""Write a share image: a title over a background colour or picture, at one exact size.

Usage: brand_social.py [--title TEXT] [--out PNG|JPG] [--font TTF|OTF] [--color #rrggbb]
       [--background #rrggbb] [--image PICTURE] [--size 1200x630] [--font-size PX]
       [--padding 0.08] [--align center|left] [--quality 88] [--break-words] [--upscale] [--force]
Each value but the last two may also be a key of `[brand.social]` in crepidoma.toml.
Exit 0 written, 1 refused (output exists, title does not fit, glyph or pixels missing), 2 usage.
"""

import argparse
import re
import sys
from pathlib import Path

import brand_image
import brand_text
from brand_common import BrandError, Settings, console, parse_color, parse_share, write_outputs

# Meta, images in link shares: 1200x630 is the recommended Open Graph image size.
# https://developers.facebook.com/docs/sharing/webmasters/images
DEFAULT_SIZE = "1200x630"
SIZE_TEXT = re.compile(r"([0-9]{1,4})x([0-9]{1,4})")
SIDE_MOST = 8192
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}
KEYS = (
    "title",
    "out",
    "font",
    "color",
    "background",
    "image",
    "size",
    "font_size",
    "padding",
    "align",
    "quality",
    "break_words",
)


def parse_size(value: object) -> tuple[int, int]:
    match = SIZE_TEXT.fullmatch(value) if isinstance(value, str) else None
    size = (int(match[1]), int(match[2])) if match else (0, 0)
    if not all(16 <= side <= SIDE_MOST for side in size):
        raise BrandError(f"size must be <width>x<height>, each 16 to {SIDE_MOST}: {value!r}")
    return size


def whole(value: object, name: str, most: int) -> int:
    text = "" if isinstance(value, bool) else str(value)
    if not re.fullmatch(r"[0-9]{1,4}", text) or not 1 <= int(text) <= most:
        raise BrandError(f"{name} must be a whole number from 1 to {most}: {value!r}")
    return int(text)


def backdrop(size, color, picture: Path | None, upscale: bool):
    """The plate: a colour, or a picture scaled and cropped to cover the canvas."""
    from PIL import Image

    plate = Image.new("RGBA", size, (*(color or (0, 0, 0)), 255))
    if picture is None:
        return plate
    source = brand_image.load_rgba(picture)
    factor = max(size[0] / source.width, size[1] / source.height)
    cover = brand_image.scaled(source, factor, upscale, "the background picture")
    left, top = (cover.width - size[0]) // 2, (cover.height - size[1]) // 2
    cover = cover.crop((left, top, left + size[0], top + size[1]))
    if color is None and not brand_image.is_opaque(cover):
        raise BrandError("--background is required: the background picture has transparency")
    plate.alpha_composite(cover)
    return plate


def run(args: argparse.Namespace) -> str:
    settings = Settings(Path.cwd(), args, "brand.social", KEYS)
    title = settings.require("title")
    if not isinstance(title, str) or not title.strip():
        raise BrandError("title must be text")
    out = settings.path("out")
    font = settings.path("font")
    color = parse_color(settings.require("color"), "color")
    picture = settings.path("image", required=False)
    given = settings.get("background")
    if given is None and picture is None:
        raise BrandError(
            "--background (or --image) or [brand.social] background in crepidoma.toml is required"
        )
    background = None if given is None else parse_color(given, "background")
    size = parse_size(settings.get("size", DEFAULT_SIZE))
    padding = parse_share(settings.get("padding", 0.08), "padding")
    align = settings.get("align", "center")
    if align not in ("center", "left"):
        raise BrandError(f"align must be center or left: {align!r}")
    split = settings.get("break_words", False)
    if not isinstance(split, bool):
        raise BrandError(f"break_words must be true or false: {split!r}")
    kind = FORMATS.get(out.suffix.lower())
    if not kind:
        raise BrandError(f"out must end in .png, .jpg or .jpeg: {out.name}")
    largest = whole(settings.get("font_size", max(8, size[1] // 8)), "font_size", size[1])
    quality = whole(settings.get("quality", 88), "quality", 100)
    for path in (font, picture):
        if path is not None and not path.is_file():
            raise BrandError(f"not a file: {path.name}")
    plate = backdrop(size, background, picture, args.upscale)
    brand_text.draw_title(plate, title, font, largest, padding, color, align, split)
    options = {"quality": quality} if kind == "JPEG" else {}
    data = brand_image.encode(plate.convert("RGB"), kind, optimize=True, **options)
    write_outputs({out: data}, [p for p in (font, picture) if p], args.force)
    return f"brand:social wrote {out.name} {size[0]}x{size[1]} {len(data) // 1024 + 1} KB"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Write a share image from a title and background.")
    for key in KEYS:
        if key != "break_words":
            parser.add_argument("--" + key.replace("_", "-"))
    parser.add_argument(
        "--break-words",
        action="store_true",
        default=None,
        help="split a word that is too wide at the smallest size",
    )
    parser.add_argument("--upscale", action="store_true", help="allow enlarging a small picture")
    parser.add_argument("--force", action="store_true", help="replace an existing output")
    return parser


def main(argv: list[str] | None = None) -> int:
    console()
    args = build_parser().parse_args(argv)
    try:
        print(run(args))
    except (BrandError, OSError) as error:
        print(f"brand:social: {error}", file=sys.stderr)
        return getattr(error, "code", 1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
