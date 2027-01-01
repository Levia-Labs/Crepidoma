# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11.0"]
# ///
"""Labelled contact sheet of PNG folders: rows are file names, columns are folders.

Usage: image_sheet.py DIR [DIR ...] --out OUT.png [--width 1600]

Stills are matched by file name across the folders; a folder without that file shows a grey
"missing" cell. Cells take the first still's aspect ratio. Exit 0 ok, 1 no PNG in any folder or an
unreadable still, 2 usage.
"""

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

from image_common import ImageError, png_files, run, safe_output, viewable

LABEL, GAP = 14, 4
BACKGROUND, MISSING, TEXT = (24, 24, 24), (70, 70, 70), (235, 235, 235)
MIN_WIDTH = 200
MAX_PIXELS = 64_000_000  # upper bound of the sheet, to fail before memory runs out


@dataclass(frozen=True)
class Layout:
    cell_w: int
    cell_h: int
    sheet_w: int
    sheet_h: int

    def origin(self, row: int, col: int) -> tuple[int, int]:
        """Top-left of the image in a cell; the row's name sits LABEL pixels above it."""
        top = LABEL + GAP
        return GAP + col * (self.cell_w + GAP), top + row * (LABEL + self.cell_h + GAP) + LABEL


def layout(rows: int, cols: int, width: int, aspect: tuple[int, int]) -> Layout:
    cell_w = max(1, (width - GAP * (cols + 1)) // cols)
    cell_h = max(1, cell_w * aspect[1] // aspect[0])
    height = LABEL + GAP + rows * (LABEL + cell_h + GAP)
    return Layout(cell_w, cell_h, GAP * (cols + 1) + cols * cell_w, height)


def render(
    folders: list[Path], grid: list[tuple[str, list[Path | None]]], out: Path, width: int
) -> Layout:
    from PIL import Image, ImageDraw, ImageFont

    with Image.open(next(cell for _, row in grid for cell in row if cell)) as first:
        aspect = first.size
    lay = layout(len(grid), len(folders), width, aspect)
    if lay.sheet_w * lay.sheet_h > MAX_PIXELS:
        raise ImageError(f"sheet of {len(grid)} rows is too large, lower --width", 2)
    sheet = Image.new("RGB", (lay.sheet_w, lay.sheet_h), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()
    for col, folder in enumerate(folders):
        draw.text((lay.origin(0, col)[0], 2), folder.resolve().name, fill=TEXT, font=font)
    for row, (name, cells) in enumerate(grid):
        x, y = lay.origin(row, 0)
        draw.text((x, y - LABEL), Path(name).stem, fill=TEXT, font=font)
        for col, path in enumerate(cells):
            x, y = lay.origin(row, col)
            if path is None:
                draw.rectangle((x, y, x + lay.cell_w - 1, y + lay.cell_h - 1), fill=MISSING)
                draw.text((x + 4, y + 4), "missing", fill=TEXT, font=font)
                continue
            with Image.open(path) as image:
                size = (lay.cell_w, lay.cell_h)
                cell = viewable(image).resize(size, Image.Resampling.LANCZOS)
            sheet.paste(cell, (x, y), cell)  # transparent pixels show the background
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    return lay


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Labelled contact sheet of PNG folders.")
    parser.add_argument("dirs", type=Path, nargs="+", help="folders, in column order")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1600)
    args = parser.parse_args(argv)

    def action() -> int:
        if args.width < MIN_WIDTH:
            raise ImageError(f"--width must be at least {MIN_WIDTH}", 2)
        for folder in args.dirs:
            if not folder.is_dir():
                raise ImageError(f"not a folder: {folder}", 2)
        found = [{path.name: path for path in png_files(folder)} for folder in args.dirs]
        names = sorted(set().union(*found))
        if not names:
            raise ImageError("no PNG in any folder")
        out = safe_output(args.out, [path for files in found for path in files.values()])
        grid = [(name, [files.get(name) for files in found]) for name in names]
        lay = render(args.dirs, grid, out, args.width)
        missing = sum(cell is None for _, row in grid for cell in row)
        print(
            f"{args.out} {lay.sheet_w}x{lay.sheet_h} "
            f"rows={len(names)} cols={len(args.dirs)} missing={missing}"
        )
        return 0

    return run("image:sheet", action)


if __name__ == "__main__":
    sys.exit(main())
