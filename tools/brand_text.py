"""Lay a title out on a share image: wrap, shrink to fit, and refuse missing glyphs.

Usage: imported by brand_social; Pillow is imported inside the functions.
"""

import re
import unicodedata
from pathlib import Path

from brand_common import BrandError

LINE_SPACING = 1.15
VARIATION_SELECTORS = {chr(code) for code in range(0xFE00, 0xFE10)}
TITLE_MOST = 2000  # characters; far past what any share image can hold
# Non-breaking, figure and narrow non-breaking space (UAX 14, class GL): no break at these.
NO_BREAK_SPACES = "\u00a0\u2007\u202f"
BREAKS = re.compile(rf"[^\S{NO_BREAK_SPACES}]+")


def open_font(path: Path, size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(str(path), size)
    except OSError as error:
        raise BrandError(f"{path.name}: cannot read font ({error})") from error


def missing_glyphs(font, text: str) -> list[str]:
    """Characters the font draws with its fallback glyph."""
    from PIL import Image, ImageDraw

    def drawn(char: str) -> tuple[float, bytes]:
        side = int(font.size) * 3
        image = Image.new("L", (side, side))
        ImageDraw.Draw(image).text((int(font.size), int(font.size)), char, font=font, fill=255)
        return font.getlength(char), image.tobytes()

    fallback = drawn("\U0010fffe")  # a noncharacter no font maps
    return [
        char
        for char in sorted(set(text))
        # A font without a non-breaking space draws a box, so those are checked too.
        if (not char.isspace() or char in NO_BREAK_SPACES)
        and unicodedata.category(char) != "Cf"
        and char not in VARIATION_SELECTORS
        and drawn(char) == fallback
    ]


def wrap(value: str, font, width: int, split: bool = False) -> list[str]:
    """Greedy word wrap; with `split`, a word wider than the line breaks between characters."""
    lines: list[str] = []
    for paragraph in value.splitlines():
        line = ""
        for word in filter(None, BREAKS.split(paragraph)):
            joined = f"{line} {word}" if line else word
            if font.getlength(joined) <= width:
                line = joined
                continue
            if line:
                lines.append(line)
            line = word
            if split and font.getlength(word) > width:
                line = ""
                for char in word:
                    if line and font.getlength(line + char) > width:
                        lines.append(line)
                        line = ""
                    line += char
        lines.append(line)
    return lines


def layout(value: str, path: Path, largest: int, box: tuple[int, int], split: bool = False):
    """The biggest font, down to a third of the largest, whose wrapped lines fit the box.

    Words stay whole while the text shrinks; only the smallest size may split one, if asked.
    """
    smallest = max(1, largest // 3)
    size = largest
    while True:
        font = open_font(path, size)
        lines = wrap(value, font, box[0], split and size <= smallest)
        step = round(sum(font.getmetrics()) * LINE_SPACING)
        wide = next((line for line in lines if font.getlength(line) > box[0]), None)
        if wide is None and step * len(lines) <= box[1]:
            return font, lines, step
        if size <= smallest:
            if wide is not None and not split:
                raise BrandError(
                    f"the word {wide[:40]!r} is wider than the title area at {size} px, the "
                    "smallest size tried; shorten it, lower --font-size or pass --break-words",
                    1,
                )
            raise BrandError(f"title does not fit at {size} px; shorten it or lower --font-size", 1)
        size = max(smallest, size * 9 // 10)


def draw_title(
    image, title: str, path: Path, largest: int, padding: float, color, align: str, split: bool
):
    from PIL import ImageDraw

    left = round(image.width * padding)
    top = round(image.height * padding)
    box = (image.width - 2 * left, image.height - 2 * top)
    if len(title) > TITLE_MOST:
        raise BrandError(f"title does not fit: over {TITLE_MOST} characters", 1)
    if missing := missing_glyphs(open_font(path, largest), title):
        codes = ", ".join(f"U+{ord(char):04X}" for char in missing[:10])
        raise BrandError(f"{path.name} has no glyph for {codes}; use a font that covers them", 1)
    font, lines, step = layout(title, path, largest, box, split)
    draw = ImageDraw.Draw(image)
    y = top + (box[1] - step * len(lines)) // 2
    x, anchor = (image.width // 2, "ma") if align == "center" else (left, "la")
    for line in lines:
        draw.text((x, y), line, font=font, fill=(*color, 255), anchor=anchor)
        y += step
