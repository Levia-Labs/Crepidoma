# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11"]
# ///
"""Write a favicon set, favicon.ico, app icons and maskable icons from one source image.

Usage: brand_icons.py [--source PNG] [--out DIR] [--background #rrggbb] [--padding 0]
       [--ico-sizes 16,32,48] [--favicon-sizes 48,96] [--apple-sizes 180] [--app-sizes 192,512]
       [--maskable-sizes 192,512] [--upscale] [--force]
Each value but the last two may also be a key of `[brand]` in crepidoma.toml; `none` skips a group.
Exit 0 written, 1 refused (an output exists, the source is too small), 2 usage.
"""

import argparse
import sys
from pathlib import Path

import brand_image
from brand_common import (
    BrandError,
    Settings,
    console,
    parse_color,
    parse_share,
    parse_sizes,
    write_outputs,
)

DEFAULTS = {
    # Microsoft, app icon construction: .ico sizes Windows asks for first.
    # https://learn.microsoft.com/windows/apps/design/style/iconography/app-icon-construction
    "ico_sizes": (16, 32, 48),
    # Google Search, favicon guidance: a square whose side is a multiple of 48.
    # https://developers.google.com/search/docs/appearance/favicon-in-search
    "favicon_sizes": (48, 96),
    # Apple, Configuring Web Applications: apple-touch-icon of 180x180 for current iPhones.
    # https://developer.apple.com/library/archive/documentation/AppleApplications/Reference/SafariWebContent/ConfiguringWebApplications/ConfiguringWebApplications.html
    "apple_sizes": (180,),
    # web.dev, web app manifest: Chromium asks for 192 and 512 to offer installation.
    # https://web.dev/articles/add-manifest
    "app_sizes": (192, 512),
    # The same two sizes with `"purpose": "maskable"`. https://web.dev/articles/maskable-icon
    "maskable_sizes": (192, 512),
}
ICO_MOST = 256  # the .ico directory stores a side in one byte, 0 meaning 256
SIDE_MOST = 4096
KEYS = ("source", "out", "background", "padding", *DEFAULTS)


def render(source, sizes: dict, padding: float, background, upscale: bool) -> dict[str, bytes]:
    """Every output as bytes, so a refusal leaves nothing written."""
    outputs: dict[str, bytes] = {}

    def png(image) -> bytes:
        return brand_image.encode(image, "PNG", optimize=True)

    def plate(canvas):
        if brand_image.is_opaque(canvas):
            return canvas.convert("RGB")
        if background is None:
            raise BrandError(
                "--background or [brand] background in crepidoma.toml is required: "
                "apple and maskable icons must be opaque"
            )
        return brand_image.flatten(canvas, background)

    def icon(side: int, name: str):
        return brand_image.fit(source, side, padding, upscale, name)

    if sides := sizes["ico_sizes"]:
        frames = [icon(side, "favicon.ico") for side in sides]
        outputs["favicon.ico"] = brand_image.encode(
            frames[-1], "ICO", sizes=[(s, s) for s in sides], append_images=frames[:-1]
        )
    for side in sizes["favicon_sizes"]:
        name = f"favicon-{side}x{side}.png"
        outputs[name] = png(icon(side, name))
    apple = sizes["apple_sizes"]
    for side in apple:
        suffix = f"-{side}x{side}" if len(apple) > 1 else ""
        name = f"apple-touch-icon{suffix}.png"
        outputs[name] = png(plate(icon(side, name)))
    for side in sizes["app_sizes"]:
        name = f"icon-{side}.png"
        outputs[name] = png(icon(side, name))
    if sizes["maskable_sizes"]:
        art = brand_image.visible(source)
        for side in sizes["maskable_sizes"]:
            name = f"icon-maskable-{side}.png"
            outputs[name] = png(plate(brand_image.safe_zone(art, side, upscale, name)))
    if not outputs:
        raise BrandError("every size list is empty; nothing to write")
    return outputs


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Write web icons from one source image.")
    parser.add_argument("--source", help="source image, PNG or another raster format")
    parser.add_argument("--out", help="output folder")
    parser.add_argument("--background", help="colour behind apple and maskable icons")
    parser.add_argument("--padding", help="share of each side kept clear (default 0)")
    for key, sides in DEFAULTS.items():
        default = ",".join(map(str, sides))
        parser.add_argument("--" + key.replace("_", "-"), help=f"default {default}; none skips")
    parser.add_argument("--upscale", action="store_true", help="allow enlarging a small source")
    parser.add_argument("--force", action="store_true", help="replace existing outputs")
    return parser


def run(args: argparse.Namespace) -> str:
    settings = Settings(Path.cwd(), args, "brand", KEYS)
    source_path = settings.path("source")
    out = settings.path("out")
    sizes = {
        key: parse_sizes(
            settings.get(key, list(default)), key, ICO_MOST if key == "ico_sizes" else SIDE_MOST
        )
        for key, default in DEFAULTS.items()
    }
    given = settings.get("background")
    background = None if given is None else parse_color(given, "background")
    padding = parse_share(settings.get("padding", 0), "padding")
    if not source_path.is_file():
        raise BrandError(f"source is not a file: {source_path.name}")
    source = brand_image.load_rgba(source_path)
    outputs = render(source, sizes, padding, background, args.upscale)
    write_outputs({out / name: data for name, data in outputs.items()}, [source_path], args.force)
    return f"brand:icons wrote {len(outputs)} files to {out.name}: {', '.join(outputs)}"


def main(argv: list[str] | None = None) -> int:
    console()
    args = build_parser().parse_args(argv)
    try:
        print(run(args))
    except (BrandError, OSError) as error:
        print(f"brand:icons: {error}", file=sys.stderr)
        return getattr(error, "code", 1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
