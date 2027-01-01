"""Share of given colours in PNG files, for example the magenta of a broken shader.

Usage: image_colours.py FILE|DIR ... --colour [NAME=]RRGGBB [--max [NAME=]PCT] [--min [NAME=]PCT]
       [--tolerance N] [--box x0,y0,x1,y1] [--report FILE]

A pixel has a colour when every RGB channel is within --tolerance of it; alpha is ignored. A limit
without NAME applies to every colour. `crepidoma.toml` keys, overridden by the arguments:
`[image.colours]` NAME = "RRGGBB", `[image.colour_max]` and `[image.colour_min]` NAME = percent,
`[image] colour_tolerance`. Reads 8-bit RGB or RGBA PNG. Exit 0 ok, 1 a limit broken, an
unreadable file or no PNG, 2 usage.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

import image_png
from image_common import (
    Box,
    Colour,
    ImageError,
    brief,
    clamp_box,
    number,
    parse_box,
    parse_colour,
    png_files,
    run,
    settings,
    write_report,
)


def table(config: dict, key: str) -> dict:
    value = config.get(key, {})
    if not isinstance(value, dict):
        raise ImageError(f"[image.{key}] in crepidoma.toml must be a table", 2)
    return value


def wanted_colours(given: list[str], config: dict) -> dict[str, Colour]:
    if given:
        named = [(item.rpartition("=")[0] or item, item.rpartition("=")[2]) for item in given]
    else:
        named = [(name, str(value)) for name, value in table(config, "colours").items()]
    if not named:
        raise ImageError("no colour: pass --colour RRGGBB or set [image.colours]", 2)
    return {name: parse_colour(value) for name, value in named}


def limits(given: list[str], config: dict, key: str, names: list[str], flag: str) -> dict:
    """Percent limit per colour name: config first, then the arguments over it."""
    found = dict(table(config, key))
    strict = set(found) - set(table(config, "colours"))
    if strict:
        raise ImageError(f"[image.{key}] names no colour of [image.colours]: {sorted(strict)}", 2)
    found = {name: value for name, value in found.items() if name in names}
    for item in given:
        name, _, text = item.rpartition("=")
        if name and name not in names:
            raise ImageError(f"{flag} names no colour: {name}", 2)
        try:
            value = float(text)
        except ValueError:
            raise ImageError(f"{flag} needs [NAME=]PERCENT, got {item!r}", 2) from None
        found.update(dict.fromkeys([name] if name else names, value))
    return {name: number(value, f"{flag} {name}", 100) for name, value in found.items()}


def shares(path: Path, colours: dict[str, Colour], tolerance: float, box: Box | None):
    """Size text and the percent of the box each colour covers."""
    try:
        width, height, channels, rows = image_png.decode(path.read_bytes())
    except ValueError as error:
        raise ImageError(f"{path}: {error}") from error
    x0, y0, x1, y1 = clamp_box(box or (0, 0, width, height), width, height)
    pixels: Counter[bytes] = Counter()
    for row in rows[y0:y1]:
        pixels.update(bytes(row[i : i + 3]) for i in range(x0 * channels, x1 * channels, channels))
    total = (x1 - x0) * (y1 - y0)
    found = {}
    for name, colour in colours.items():
        hits = sum(
            count
            for pixel, count in pixels.items()
            if all(abs(a - b) <= tolerance for a, b in zip(pixel, colour, strict=True))
        )
        found[name] = hits * 100.0 / total
    return f"{width}x{height}", found


def stills(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            inside = png_files(path)
            if not inside:
                raise ImageError(f"no PNG in {path}")
            found += inside
        elif path.is_file():
            found.append(path)
        else:
            raise ImageError(f"no file or folder: {path}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Share of given colours in PNG files.")
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument("--colour", action="append", default=[])
    parser.add_argument("--max", action="append", default=[], dest="high")
    parser.add_argument("--min", action="append", default=[], dest="low")
    parser.add_argument("--tolerance", type=int)
    parser.add_argument("--box")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)

    def action() -> int:
        config = settings(Path.cwd())
        colours = wanted_colours(args.colour, config)
        high = limits(args.high, config, "colour_max", list(colours), "--max")
        low = limits(args.low, config, "colour_min", list(colours), "--min")
        given = args.tolerance if args.tolerance is not None else config.get("colour_tolerance", 0)
        tolerance = number(given, "--tolerance / [image] colour_tolerance", 255)
        box = parse_box(args.box) if args.box else None
        files = stills(args.paths)
        bad: list[str] = []
        good: list[str] = []
        for path in files:
            size, found = shares(path, colours, tolerance, box)
            parts, broken = [], False
            for name, share in found.items():
                part = f"{name}={share:.2f}%"
                if name in high and share > high[name]:
                    part, broken = f"{part} over max {high[name]:g}", True
                if name in low and share < low[name]:
                    part, broken = f"{part} under min {low[name]:g}", True
                parts.append(part)
            (bad if broken else good).append(f"{path.as_posix()} {size} {' '.join(parts)}")
        summary = f"files={len(files)} failed={len(bad)}"
        write_report(args.report, [*bad, *good, summary], files)
        print("\n".join([*brief([*bad, *good]), summary]))
        return 1 if bad else 0

    return run("image:colours", action)


if __name__ == "__main__":
    sys.exit(main())
