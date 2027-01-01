# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11.0"]
# ///
"""Cut PNG size by reducing the palette; pixel dimensions stay.

Usage: web_shrink.py FILE|DIR... [--out DIR | --in-place] [--colors 256] [--max-error 5]
       [--force] [--report FILE]
Without --out or --in-place nothing is written and the savings are only reported.
A result is used only when it is strictly smaller and looks the same: --max-error caps the
root-mean-square difference (of 255) of the worst 32px tile. Kept as they are: 16-bit and
animated PNGs, and files whose gamma, orientation or grey profile a rewrite would lose.
Exit codes: 0 ok, 1 an unreadable image (nothing is written), 2 usage or no PNG files.
"""

import argparse
import io
import sys
from pathlib import Path

from path_guard import checked
from web_common import emit
from web_images import (
    ImageError,
    alpha_for_key,
    collect,
    plan,
    png_depth,
    refuse_existing,
    write_all,
)

COLORS = 256  # the most entries a PNG palette holds
MAX_ERROR = 5.0  # default of --max-error
TILE = 32
SRGB_GAMMA = 0.45455  # the gAMA value the PNG specification gives for sRGB
ORIENTATION = 0x0112  # the EXIF tag number


def quantize(image, colors: int):
    """Palette image of at most `colors` entries; fully transparent pixels stay that way."""
    from PIL import Image  # pyright: ignore[reportMissingImports]

    if image.mode not in ("RGBA", "LA", "PA") and "transparency" not in image.info:
        return image.convert("RGB").quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    rgba = image.convert("RGBA")
    clear = rgba.getchannel("A").point(lambda a: 255 if a == 0 else 0)
    if clear.getbbox() is None:
        return rgba.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
    # Entry 0 is reserved for full transparency: quantise the rest, then shift the indices.
    rgba.paste((0, 0, 0, 0), mask=clear)
    rest = rgba.quantize(colors=colors - 1, method=Image.Quantize.FASTOCTREE)
    palette = (rest.getpalette("RGBA") or [])[: (colors - 1) * 4]
    indices = bytes(
        0 if hidden else value + 1
        for hidden, value in zip(clear.tobytes(), rest.tobytes(), strict=True)
    )
    out = Image.frombytes("P", rgba.size, indices)
    out.putpalette([0, 0, 0, 0, *palette], rawmode="RGBA")
    return out


def difference(before, after) -> float:
    """Worst tile RMS between two images as seen: colour over black, and the alpha channel."""
    from PIL import Image, ImageChops, ImageStat  # pyright: ignore[reportMissingImports]

    def seen(image) -> list:
        rgba = image.convert("RGBA")
        flat = Image.alpha_composite(Image.new("RGBA", rgba.size, (0, 0, 0, 255)), rgba)
        return [flat.convert("RGB"), rgba.getchannel("A")]

    worst = 0.0
    for first, second in zip(seen(before), seen(after), strict=True):
        delta = ImageChops.difference(first, second)
        for top in range(0, delta.height, TILE):
            for left in range(0, delta.width, TILE):
                box = (left, top, min(left + TILE, delta.width), min(top + TILE, delta.height))
                worst = max(worst, *ImageStat.Stat(delta.crop(box)).rms)
    return worst


def keeps_its_look(image) -> bool:
    """False when saving a palette copy would drop something that changes the rendering."""
    if image.info.get("icc_profile"):
        return image.mode in ("RGB", "RGBA", "P")  # a grey profile does not fit a colour palette
    gamma = image.info.get("gamma")
    if gamma and "srgb" not in image.info and abs(gamma - SRGB_GAMMA) > 0.001:
        return False
    return image.getexif().get(ORIENTATION, 1) == 1


def shrink_bytes(data: bytes, colors: int, max_error: float = MAX_ERROR) -> bytes | None:
    """PNG bytes strictly smaller and visibly the same, or None to keep the file."""
    if png_depth(data) == 16:
        return None
    from PIL import Image  # pyright: ignore[reportMissingImports]

    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG":
                raise ImageError("not a PNG")
            if getattr(image, "n_frames", 1) > 1:
                return None
            image.load()
            if not keeps_its_look(image):
                return None
            seen = alpha_for_key(image, data)
            result = quantize(seen, colors)
            if difference(seen, result) > max_error:
                return None
            profile = image.info.get("icc_profile")
    except OSError as error:
        raise ImageError("not a readable image") from error
    out = io.BytesIO()
    result.save(out, format="PNG", optimize=True, icc_profile=profile)
    smaller = out.getvalue()
    return smaller if len(smaller) < len(data) else None


def process(jobs: list[tuple[Path, Path]], colors: int, max_error: float) -> list[tuple]:
    """(source, target, old, new) for every job; all are read before anything is written."""
    results, bad = [], []
    for source, target in jobs:
        try:
            old = source.read_bytes()
            results.append((source, target, old, shrink_bytes(old, colors, max_error) or old))
        except (OSError, ImageError) as error:
            bad.append(f"{source.as_posix()}: {error}")
    if bad:
        raise ImageError(f"{len(bad)} unreadable, nothing written: {'; '.join(bad[:5])}")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="web_shrink", description=__doc__.splitlines()[0])
    parser.add_argument("inputs", nargs="+")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--out")
    where.add_argument("--in-place", action="store_true")
    parser.add_argument("--colors", type=int, default=COLORS)
    parser.add_argument("--max-error", type=float, default=MAX_ERROR)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--report")
    args = parser.parse_args(argv)
    try:
        if not 2 <= args.colors <= COLORS:
            raise ValueError(f"--colors is 2-{COLORS}")
        if not args.max_error >= 0:
            raise ValueError("--max-error is not negative")
        if args.out:
            jobs = plan(args.inputs, (".png",), Path(args.out))
            refuse_existing(jobs, args.force)
        else:
            jobs = [(path, path) for path, _ in collect(args.inputs, (".png",))]
            if args.in_place:
                for path, _ in jobs:
                    checked(path)
        results = process(jobs, args.colors, args.max_error)
        changed = [row for row in results if len(row[3]) < len(row[2])]
        if args.out:
            write_all([(target, new) for _, target, _, new in results])
        elif args.in_place:
            write_all([(target, new) for _, target, _, new in changed])
    except ImageError as error:
        print(f"shrink: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"shrink: {error}", file=sys.stderr)
        return 2
    saved = sum(len(old) - len(new) for _, _, old, new in changed)
    deep = sum(png_depth(old) == 16 for _, _, old, _ in results)
    count = f"{len(changed)} of {len(results)}"
    if args.out or args.in_place:
        head = f"ok {count} shrunk, {saved // 1024} KB saved"
    else:
        head = f"dry run, nothing written: {count} would shrink by {saved // 1024} KB"
        head += "; pass --out DIR or --in-place"
    if deep:
        head += f", {deep} kept as 16-bit"
    lines = [
        f"{source.as_posix()} {len(old) // 1024} -> {len(new) // 1024} KB"
        for source, _, old, new in changed
    ]
    emit([head, *lines], args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
