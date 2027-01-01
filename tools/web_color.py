"""CSS colour parsing and WCAG 2.x contrast ratios.

Usage: from web_color import pair_ratio, parse_color, format_ratio
Reads #hex, rgb(), hsl(), a bare `H S% L%` triplet, oklch(), white, black and transparent.
"""

import math
import re

Rgb = tuple[float, float, float]
NAMED = {"white": ((1.0, 1.0, 1.0), 1.0), "black": ((0.0, 0.0, 0.0), 1.0)}
NAMED["transparent"] = ((0.0, 0.0, 0.0), 0.0)
NUMBER = r"([+-]?(?:\d+(?:\.\d+)?|\.\d+))(%|deg)?"

# Oklab to linear sRGB, the published constants of the colour space (CSS Color 4).
OKLAB_TO_LMS = ((0.3963377774, 0.2158037573), (-0.1055613458, -0.0638541728))
OKLAB_TO_LMS += ((-0.0894841775, -1.2914855480),)
LMS_TO_RGB = (
    (4.0767416621, -3.3077115913, 0.2309699292),
    (-1.2684380046, 2.6097574011, -0.3413193965),
    (-0.0041960863, -0.7034186147, 1.7076147010),
)


def clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def hsl(h: float, s: float, light: float) -> Rgb:
    """Hue in degrees, saturation and lightness in 0..1, to sRGB in 0..1."""

    def channel(n: int) -> float:
        k = (n + h / 30) % 12
        return light - s * min(light, 1 - light) * max(-1.0, min(k - 3, 9 - k, 1.0))

    return channel(0), channel(8), channel(4)


def oklch(light: float, chroma: float, hue: float) -> Rgb:
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    lms = [(light + x * a + y * b) ** 3 for x, y in OKLAB_TO_LMS]

    def gamma(c: float) -> float:
        c = clamp(c)
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

    red, green, blue = (
        gamma(sum(w * v for w, v in zip(row, lms, strict=True))) for row in LMS_TO_RGB
    )
    return red, green, blue


def parse_function(text: str) -> tuple[Rgb, float] | None:
    call = re.fullmatch(r"(rgb|rgba|hsl|hsla|oklch)\((.*)\)", text)
    name, body = (call[1], call[2]) if call else ("hsl", text)
    words = [word for word in re.split(r"[\s,/]+", body.strip()) if word]
    parts = [re.fullmatch(NUMBER, word) for word in words]
    if len(parts) not in (3, 4) or not all(parts):
        return None
    values = [(float(part[1]), part[2]) for part in parts]
    if not call and not (values[1][1] == values[2][1] == "%"):
        return None

    def scaled(index: int, whole: float) -> float:
        number, unit = values[index]
        return number / 100 if unit == "%" else number / whole

    alpha = scaled(3, 1) if len(values) == 4 else 1.0
    if not 0 <= alpha <= 1:
        return None
    if name.startswith("rgb"):
        red, green, blue = (clamp(scaled(index, 255)) for index in range(3))
        return (red, green, blue), alpha
    if name == "oklch":
        chroma = values[1][0] * (0.004 if values[1][1] == "%" else 1)  # CSS: 100% chroma is 0.4
        return oklch(clamp(scaled(0, 1)), max(0.0, chroma), values[2][0]), alpha
    return hsl(values[0][0], clamp(scaled(1, 100)), clamp(scaled(2, 100))), alpha


def parse_color(text: str) -> tuple[Rgb, float]:
    """(sRGB in 0..1, alpha in 0..1); ValueError when the spelling is not recognised."""
    value = text.strip().lower()
    if value in NAMED:
        return NAMED[value]
    if re.fullmatch(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", value):
        digits = value[1:]
        if len(digits) < 6:
            digits = "".join(char * 2 for char in digits)
        red, green, blue, *alpha = (
            int(digits[i : i + 2], 16) / 255 for i in range(0, len(digits), 2)
        )
        return (red, green, blue), alpha[0] if alpha else 1.0
    if found := parse_function(value):
        return found
    raise ValueError(f"unrecognised colour {text!r}")


def luminance(rgb: Rgb) -> float:
    """WCAG relative luminance."""
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def pair_ratio(fg: str, bg: str) -> float:
    """Contrast of two colour strings; fg alpha is composited over bg, which must be opaque."""
    front, alpha = parse_color(fg)
    back, back_alpha = parse_color(bg)
    if back_alpha != 1.0:
        raise ValueError(f"background colour must be opaque: {bg!r}")
    mixed = tuple(f * alpha + b * (1 - alpha) for f, b in zip(front, back, strict=True))
    first, second = luminance(mixed), luminance(back)
    return (max(first, second) + 0.05) / (min(first, second) + 0.05)


def format_ratio(ratio: float) -> str:
    """Floored to 2 decimals: 4.499 must not read as 4.50."""
    return f"{math.floor(ratio * 100 + 1e-6) / 100:.2f}"
