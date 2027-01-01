"""Pillow work of the brand tools: load any source as 8-bit sRGB, fit, flatten and encode.

Usage: imported by brand_icons and brand_social; Pillow is imported inside the functions.
"""

import io
import math
from pathlib import Path

from brand_common import BrandError

# W3C Web Application Manifest, icon masks: the safe zone is a centred circle whose radius is 2/5
# of the icon's width. https://www.w3.org/TR/appmanifest/#icon-masks
SAFE_ZONE_RADIUS = 0.4


def load_rgba(path: Path):
    """The source as upright 8-bit sRGB with alpha, without its metadata."""
    from PIL import Image, ImageOps

    if path.suffix.lower() == ".svg":
        raise BrandError(f"{path.name}: SVG is not rasterised; export a PNG")
    try:
        with Image.open(path) as opened:
            opened.load()
            image = ImageOps.exif_transpose(opened)
        if image.mode.startswith("I;16"):
            result = from_grey16(image)
        elif image.mode in ("I", "F"):
            raise BrandError(f"{path.name}: {image.mode} pixel data is not supported; export a PNG")
        else:
            result = to_srgb(image)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise BrandError(f"{path.name}: cannot read image ({type(error).__name__})") from error
    result.info.clear()
    return result


def from_grey16(image):
    """16-bit grey scaled to 8 bits (a plain convert clips it); its colour key becomes alpha."""
    from PIL import Image, ImageMath

    key = image.info.get("transparency")
    wide = image.convert("I")
    grey = wide.point(lambda value: value * (1 / 256)).convert("L")
    alpha = Image.new("L", image.size, 255)
    if isinstance(key, int):
        alpha = ImageMath.lambda_eval(lambda a: a["convert"]((a["v"] != key) * 255, "L"), v=wide)
    return Image.merge("RGBA", (grey, grey, grey, alpha))


def to_srgb(image):
    from PIL import Image, ImageCms

    key = image.info.get("transparency")
    if isinstance(key, tuple) and max(key) > 255:  # 16-bit colour key over 8-bit decoded pixels
        image.info["transparency"] = tuple(value >> 8 for value in key)
    profile = image.info.get("icc_profile")
    if profile and image.mode in ("P", "PA"):
        image = image.convert("RGBA")  # the profile describes the palette entries
    if profile and image.mode in ("RGB", "RGBA", "CMYK"):
        try:
            converted = ImageCms.profileToProfile(
                image if image.mode == "CMYK" else image.convert("RGB"),
                ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                ImageCms.createProfile("sRGB"),
                outputMode="RGB",
            )
        except (ImageCms.PyCMSError, OSError):
            converted = None  # a broken profile leaves the pixels as they are
        if converted is not None:
            alpha = image.convert("RGBA").getchannel("A")
            return Image.merge("RGBA", (*converted.split(), alpha))
    return image.convert("RGBA")


def scaled(image, factor: float, upscale: bool, label: str):
    """Resize by factor, rounding down; Pillow premultiplies alpha: hidden colour stays hidden."""
    from PIL import Image

    if factor > 1 + 1e-9 and not upscale:
        need = f"{math.ceil(image.width * factor)}x{math.ceil(image.height * factor)}"
        raise BrandError(
            f"{label} needs the source at {need} or larger, it is {image.width}x{image.height}; "
            "pass --upscale or give a larger source",
            1,
        )
    size = tuple(max(1, math.floor(side * factor + 1e-6)) for side in image.size)
    return image.resize(size, Image.Resampling.LANCZOS)


def centred(image, size: tuple[int, int]):
    from PIL import Image

    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    canvas.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    return canvas


def fit(image, side: int, padding: float, upscale: bool, label: str):
    """Contain the image in a transparent square with `padding` of each side kept clear."""
    factor = side * (1 - 2 * padding) / max(image.size)
    return centred(scaled(image, factor, upscale, label), (side, side))


def visible(image):
    """The image cropped to its visible pixels."""
    box = image.getchannel("A").getbbox()
    if box is None:
        raise BrandError("the source is fully transparent")
    return image.crop(box)


def visible_radius(image) -> float:
    """Distance from the centre to the farthest visible pixel corner."""
    alpha = image.getchannel("A")
    cx, cy = image.width / 2, image.height / 2
    far = 0.0
    for y in range(image.height):
        if box := alpha.crop((0, y, image.width, y + 1)).getbbox():
            dx = max(cx - box[0], box[2] - cx)
            far = max(far, math.hypot(dx, max(abs(y - cy), abs(y + 1 - cy))))
    return far


def safe_zone(art, side: int, upscale: bool, label: str):
    """Art already cropped by `visible`, sized so every visible pixel is inside the safe zone."""
    factor = side * SAFE_ZONE_RADIUS / visible_radius(art)
    return centred(scaled(art, factor, upscale, label), (side, side))


def is_opaque(image) -> bool:
    return image.getchannel("A").getextrema()[0] == 255


def flatten(image, color: tuple[int, int, int]):
    from PIL import Image

    plate = Image.new("RGBA", image.size, (*color, 255))
    plate.alpha_composite(image)
    return plate.convert("RGB")


def encode(image, kind: str, **options: object) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=kind, **options)
    return buffer.getvalue()
