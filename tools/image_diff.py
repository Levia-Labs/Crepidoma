# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11.0"]
# ///
"""Changed area and score between two images, or between same-named PNGs of two folders.

Usage: image_diff.py A B [--tolerance N] [--max PCT] [--out DIR] [--report FILE]

A pixel changed when its largest RGBA channel difference exceeds --tolerance (`[image] tolerance`,
else 0), on the 0-255 scale. 16-bit greyscale is compared at full depth (one 16-bit step is 1/257
on that scale); 16-bit colour is refused. The score is the percent of changed pixels; box is
x0,y0,x1,y1 around them (x1, y1 exclusive, ready for image:crop). --max (`[image] max_changed`) is
the largest passing score. --out writes one mask PNG per pair, changed pixels white. Exit 0 ok,
1 over the limit, a size mismatch, an unpaired file or no pair at all, 2 usage.
"""

import argparse
import sys
from pathlib import Path

from image_common import (
    ImageError,
    brief,
    check_depth,
    deep,
    number,
    png_files,
    run,
    safe_output,
    settings,
    write_report,
)

Pair = tuple[str, Path | None, Path | None]


def pairs(a: Path, b: Path) -> list[Pair]:
    for side in (a, b):
        if not side.exists():
            raise ImageError(f"no file or folder: {side}", 2)
    if a.is_dir() != b.is_dir():
        raise ImageError("A and B must both be files or both be folders", 2)
    if not a.is_dir():
        return [(a.name, a, b)]
    left = {path.name: path for path in png_files(a)}
    right = {path.name: path for path in png_files(b)}
    if not left.keys() & right.keys():
        raise ImageError("no PNG with the same name in both folders")
    return [(name, left.get(name), right.get(name)) for name in sorted({*left, *right})]


def wide(image) -> list:
    """R, G, B and A as 32-bit integer planes on the 16-bit scale."""
    from PIL import Image

    if deep(image):
        grey = image.convert("I")
        return [grey, grey, grey, Image.new("I", image.size, 65535)]
    return [band.convert("I").point(lambda v: v * 257) for band in image.convert("RGBA").split()]


def changed_mask(first, second, tolerance: float):
    """White where any channel differs by more than the tolerance."""
    from PIL import Image, ImageChops, ImageMath

    mask = Image.new("L", first.size)
    if not (deep(first) or deep(second)):
        delta = ImageChops.difference(first.convert("RGBA"), second.convert("RGBA"))
        for band in delta.split():
            mask = ImageChops.lighter(mask, band)
        return mask.point(lambda value: 255 if value > tolerance else 0)
    limit = int(tolerance * 257)
    for x, y in zip(wide(first), wide(second), strict=True):
        over = ImageMath.lambda_eval(
            lambda v: v["convert"]((abs(v["x"] - v["y"]) > limit) * 255, "L"), x=x, y=y
        )
        mask = ImageChops.lighter(mask, over)
    return mask


def compare(a: Path, b: Path, tolerance: float, mask_out: Path | None) -> tuple[str, float | None]:
    """The receipt text of one pair and its score; no score when the sizes differ."""
    from PIL import Image

    check_depth(a)
    check_depth(b)
    with Image.open(a) as first, Image.open(b) as second:
        if first.size != second.size:
            sizes = f"{first.width}x{first.height} vs {second.width}x{second.height}"
            return f"size mismatch {sizes}", None
        mask = changed_mask(first, second, tolerance)
    score = mask.histogram()[255] * 100.0 / (mask.width * mask.height)
    box = mask.getbbox()
    if mask_out is not None:
        mask_out.parent.mkdir(parents=True, exist_ok=True)
        mask.save(mask_out)
    return f"changed={score:.2f}% box={','.join(map(str, box)) if box else '-'}", score


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Changed area and score between images.")
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    parser.add_argument("--tolerance", type=float)
    parser.add_argument("--max", type=float, dest="limit")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)

    def action() -> int:
        config = settings(Path.cwd())
        given = args.tolerance if args.tolerance is not None else config.get("tolerance", 0)
        tolerance = number(given, "--tolerance / [image] tolerance", 255)
        limit = args.limit if args.limit is not None else config.get("max_changed")
        if limit is not None:
            limit = number(limit, "--max / [image] max_changed", 100)
        todo = pairs(args.a, args.b)
        inputs = [path for _, a, b in todo for path in (a, b) if path]
        masks = {}
        if args.out:  # every output is checked before the first one is written
            masks = {name: safe_output(args.out / name, inputs) for name, a, b in todo if a and b}
        bad: list[str] = []
        good: list[str] = []
        worst, compared = 0.0, 0
        for name, a, b in todo:
            if a is None or b is None:
                bad.append(f"{name} only in {args.a if a else args.b}")
                continue
            text, score = compare(a, b, tolerance, masks.get(name))
            if score is None:
                bad.append(f"{name} {text}")
                continue
            compared += 1
            worst = max(worst, score)
            if limit is not None and score > limit:
                bad.append(f"{name} {text} over")
            else:
                good.append(f"{name} {text}")
        summary = f"max={worst:.2f}% stills={compared} failed={len(bad)}"
        if limit is not None:
            summary += f" limit={limit:g}%"
        write_report(args.report, [*bad, *good, summary], inputs)
        print("\n".join([*brief([*bad, *good]), summary]))
        return 1 if bad else 0

    return run("image:diff", action)


if __name__ == "__main__":
    sys.exit(main())
