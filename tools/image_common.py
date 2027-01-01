"""Shared pieces of the image tools: boxes, colours, input sets, safe outputs and config.

Usage: from image_common import ImageError, parse_box, safe_output, settings
"""

import re
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

from image_png import SIGNATURE
from project_root import RootError, config_table

Box = tuple[int, int, int, int]
Colour = tuple[int, int, int]
COLOUR_RE = re.compile(r"#?([0-9A-Fa-f]{6})")


class ImageError(Exception):
    """A message for the user and the exit code: 1 failure, 2 usage."""

    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


def parse_box(text: str) -> Box:
    """`x0,y0,x1,y1` in source pixels, x1 and y1 exclusive."""
    try:
        x0, y0, x1, y1 = (int(part) for part in text.split(","))
    except ValueError:
        raise ImageError(f"--box needs four integers x0,y0,x1,y1, got {text!r}", 2) from None
    if x1 <= x0 or y1 <= y0:
        raise ImageError("--box needs x1 > x0 and y1 > y0", 2)
    return x0, y0, x1, y1


def clamp_box(box: Box, width: int, height: int) -> Box:
    x0, x1 = (max(0, min(x, width)) for x in (box[0], box[2]))
    y0, y1 = (max(0, min(y, height)) for y in (box[1], box[3]))
    if x1 <= x0 or y1 <= y0:
        raise ImageError(f"--box is outside the {width}x{height} image", 2)
    return x0, y0, x1, y1


def parse_colour(text: str) -> Colour:
    match = COLOUR_RE.fullmatch(text.strip())
    if not match:
        raise ImageError(f"colour must be six hex digits RRGGBB, got {text!r}", 2)
    value = int(match[1], 16)
    return value >> 16, value >> 8 & 255, value & 255


def png_files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".png")


def check_depth(path: Path) -> None:
    """Pillow reads a 16-bit colour PNG as 8-bit, so comparing or cropping it would lose data."""
    with path.open("rb") as handle:
        head = handle.read(26)  # signature, then IHDR up to the bit depth and colour type
    if len(head) == 26 and head.startswith(SIGNATURE) and head[24] == 16 and head[25]:
        raise ImageError(f"{path}: 16-bit colour PNG is not supported, it would be read as 8-bit")


def deep(image) -> bool:
    """True for a greyscale image with more than 8 bits (Pillow modes I and I;16)."""
    return image.mode.startswith("I")


def viewable(image):
    """8-bit RGBA for display; 16-bit values are scaled down, not clipped."""
    if deep(image):
        image = image.convert("I").point(lambda value: value * (1 / 257) + 0.5).convert("L")
    return image.convert("RGBA")


def utf8_console() -> None:
    """A piped Windows console encodes as cp1252 and cannot print every file name."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def safe_output(out: Path, inputs: Iterable[Path]) -> Path:
    """The resolved output path: a .png that is none of the inputs."""
    resolved = out.resolve()
    if resolved.suffix.lower() != ".png":
        raise ImageError(f"output must be a .png file: {out}", 2)
    for item in inputs:
        same = resolved == item.resolve()
        if same or (resolved.exists() and item.exists() and resolved.samefile(item)):
            raise ImageError(f"output would overwrite an input: {out}", 2)
    return resolved


def settings(cwd: Path) -> dict[str, object]:
    """The `[image]` table of `crepidoma.toml`."""
    try:
        return config_table(cwd, "image")
    except RootError as error:
        raise ImageError(str(error), 2) from error


def number(value: object, name: str, high: float = float("inf")) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= high:
        limit = "" if high == float("inf") else f" to {high:g}"
        raise ImageError(f"{name} must be a number from 0{limit}", 2)
    return value


def write_report(path: Path | None, lines: list[str], inputs: Iterable[Path]) -> None:
    if path is None:
        return
    if any(path.resolve() == item.resolve() for item in inputs):
        raise ImageError(f"--report would overwrite an input: {path}", 2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def brief(lines: list[str], limit: int = 18, size: int = 800) -> list[str]:
    """The first lines that fit the receipt, then how many are left."""
    kept: list[str] = []
    for line in lines[:limit]:
        size -= len(line) + 1
        if size < 0:
            break
        kept.append(line)
    if len(kept) < len(lines):
        kept.append(f"... {len(lines) - len(kept)} more, use --report FILE")
    return kept


def run(name: str, action: Callable[[], int]) -> int:
    """Turn errors into one line on stderr and an exit code."""
    utf8_console()
    try:
        return action()
    except ImageError as error:
        print(f"{name}: {error}", file=sys.stderr)
        return error.code
    except OSError as error:  # unreadable or unsupported image, unwritable output
        print(f"{name}: {error}", file=sys.stderr)
        return 1
