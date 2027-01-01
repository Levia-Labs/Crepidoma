# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11.0"]
# ///
"""Convert PNG and JPEG images to WebP copies, optionally scaled down.

Usage: web_webp.py FILE|DIR... --out DIR [--width N] [--quality 80] [--allow-8bit] [--force]
       [--report FILE]
Each output keeps the source's name and folder, with the .webp extension; sources are not touched.
--width caps the width and never upscales. Existing outputs are kept unless --force is given.
Colour profiles and transparency are kept. Animated sources are refused.
A 16-bit source is refused without --allow-8bit, as WebP holds 8 bits.
Exit codes: 0 ok, 1 an unreadable or refused image (nothing is written), 2 usage or no images.
"""

import argparse
import io
import sys
from pathlib import Path

from web_common import emit
from web_images import (
    ImageError,
    alpha_for_key,
    plan,
    png_depth,
    refuse_existing,
    write_all,
)

SUFFIXES = (".png", ".jpg", ".jpeg")


def to_srgb(image, profile: bytes):
    """Grey or CMYK pixels and their profile, as sRGB that needs no profile."""
    from PIL import ImageCms  # pyright: ignore[reportMissingImports]

    alpha = image.getchannel("A") if "A" in image.getbands() else None
    colour = image.convert("L") if image.mode == "LA" else image
    out = ImageCms.profileToProfile(
        colour,
        ImageCms.ImageCmsProfile(io.BytesIO(profile)),
        ImageCms.createProfile("sRGB"),
        outputMode="RGB",
    )
    if alpha:
        out.putalpha(alpha)
    return out


def to_webp(data: bytes, max_width: int | None, quality: int, allow_8bit: bool = False) -> bytes:
    if png_depth(data) == 16 and not allow_8bit:
        raise ImageError("16-bit, and WebP holds 8 bits; pass --allow-8bit to accept the loss")
    from PIL import Image, ImageOps  # pyright: ignore[reportMissingImports]

    try:
        with Image.open(io.BytesIO(data)) as opened:
            # MPO is a still camera JPEG with extra pictures, not an animation.
            if getattr(opened, "n_frames", 1) > 1 and opened.format != "MPO":
                raise ImageError("animated, and only one frame would be kept")
            profile = opened.info.get("icc_profile")
            image = ImageOps.exif_transpose(opened)
            image.load()
    except OSError as error:
        raise ImageError("not a readable image") from error
    if png_depth(data) == 16 and "transparency" in image.info:
        raise ImageError("16-bit with a transparent colour; convert it by hand")
    if image.mode.startswith("I"):  # 16-bit grey: scale, as a plain convert would clip to white
        image = image.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    image = alpha_for_key(image, data)
    if profile and image.mode not in ("RGB", "RGBA", "P"):
        image, profile = to_srgb(image, profile), None
    if image.mode not in ("RGB", "RGBA"):
        alpha = "A" in image.getbands() or "transparency" in image.info
        image = image.convert("RGBA" if alpha else "RGB")
    if max_width and image.width > max_width:
        height = max(1, round(image.height * max_width / image.width))
        image = image.resize((max_width, height), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    image.save(out, "WEBP", quality=quality, method=6, icc_profile=profile or b"")
    return out.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="web_webp", description=__doc__.splitlines()[0])
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--out")
    parser.add_argument("--width", type=int)
    parser.add_argument("--quality", type=int, default=80)  # Pillow's default WebP quality
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--allow-8bit", action="store_true")
    parser.add_argument("--report")
    args = parser.parse_args(argv)
    try:
        if not args.out:
            raise ValueError("no output folder: pass --out DIR")
        if (args.width is not None and args.width < 1) or not 1 <= args.quality <= 100:
            raise ValueError("--width is at least 1 and --quality 1-100")
        jobs = plan(args.inputs, SUFFIXES, Path(args.out), ".webp")
        refuse_existing(jobs, args.force)
        results, lines, bad = [], [], []
        for source, target in jobs:
            try:
                old = source.read_bytes()
                new = to_webp(old, args.width, args.quality, args.allow_8bit)
            except (OSError, ImageError) as error:
                bad.append(f"{source.as_posix()}: {error}")
                continue
            results.append((target, new))
            lines.append(f"{target.as_posix()} {len(old) // 1024} -> {len(new) // 1024} KB")
        if bad:
            raise ImageError(f"{len(bad)} refused, nothing written: {'; '.join(bad[:5])}")
        write_all(results)
    except ImageError as error:
        print(f"webp: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"webp: {error}", file=sys.stderr)
        return 2
    emit([f"ok {len(results)} of {len(jobs)} converted", *lines], args.report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
