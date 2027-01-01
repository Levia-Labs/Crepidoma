# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11.0"]
# ///
"""Crop a box from an image and upscale it with nearest-neighbour, so single pixels stay visible.

Usage: image_crop.py IMAGE --box x0,y0,x1,y1 --out OUT.png [--scale 3] [--grid N]

The box is in source pixels (x1, y1 exclusive), clamped to the image. The output keeps the input's
mode, bit depth and alpha. --grid N draws a 1 px line on every source pixel multiple of N, in
--grid-colour; it makes the output 8-bit colour, so a 16-bit greyscale refuses it. Exit 0 ok,
1 unreadable image or 16-bit colour, 2 usage.
"""

import argparse
import sys
from pathlib import Path

from image_common import (
    Box,
    Colour,
    ImageError,
    check_depth,
    clamp_box,
    deep,
    parse_box,
    parse_colour,
    run,
    safe_output,
)

# Magenta: a debug-overlay colour that real art rarely holds.
GRID_COLOUR = "ff00ff"
MAX_PIXELS = 64_000_000  # upper bound of the upscaled output, to fail before memory runs out


def render(source: Path, out: Path, box: Box, scale: int, grid: int, colour: Colour) -> str:
    from PIL import Image, ImageDraw

    check_depth(source)
    with Image.open(source) as image:
        x0, y0, x1, y1 = clamp_box(box, image.width, image.height)
        size = ((x1 - x0) * scale, (y1 - y0) * scale)
        if size[0] * size[1] > MAX_PIXELS:
            raise ImageError(f"{size[0]}x{size[1]} is too large, lower --scale or the box", 2)
        if grid and deep(image):
            raise ImageError("--grid cannot be drawn on a 16-bit greyscale without losing depth", 2)
        result = image.crop((x0, y0, x1, y1)).resize(size, Image.Resampling.NEAREST)
    if grid:
        result = result.convert("RGBA" if result.has_transparency_data else "RGB")
        draw = ImageDraw.Draw(result)
        for x in range(-(-x0 // grid) * grid, x1, grid):
            draw.line([((x - x0) * scale, 0), ((x - x0) * scale, size[1] - 1)], fill=colour)
        for y in range(-(-y0 // grid) * grid, y1, grid):
            draw.line([(0, (y - y0) * scale), (size[0] - 1, (y - y0) * scale)], fill=colour)
    out.parent.mkdir(parents=True, exist_ok=True)
    result.save(out)
    return f"{size[0]}x{size[1]}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crop and upscale a box from an image.")
    parser.add_argument("image", type=Path)
    parser.add_argument("--box", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scale", type=int, default=3)
    parser.add_argument("--grid", type=int, default=0)
    parser.add_argument("--grid-colour", default=GRID_COLOUR)
    args = parser.parse_args(argv)

    def action() -> int:
        if args.scale < 1 or args.grid < 0:
            raise ImageError("--scale must be >= 1 and --grid >= 0", 2)
        box, colour = parse_box(args.box), parse_colour(args.grid_colour)
        out = safe_output(args.out, [args.image])
        size = render(args.image, out, box, args.scale, args.grid, colour)
        print(f"{args.out} {size}")
        return 0

    return run("image:crop", action)


if __name__ == "__main__":
    sys.exit(main())
