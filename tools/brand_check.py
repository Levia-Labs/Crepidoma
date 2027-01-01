# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11"]
# ///
"""Check icons and share images against what a folder's HTML and web manifests name.

Usage: brand_check.py [DIR] [--site-url URL] [--max-share-kb N] [--max-icon-kb N]
       [--report FILE] [--force]
Each value but the last two may also be a key of `[brand.check]` in crepidoma.toml (`dir`, ...).
Exit 0 all named images pass, 1 findings or no image checked, 2 usage or nothing to read.
"""

import argparse
import re
import sys
from pathlib import Path

import brand_refs
from brand_common import BrandError, Settings, console, write_outputs

# X, summary card with large image: the image must be less than 5 MB.
# https://developer.x.com/en/docs/x-for-websites/cards/overview/summary-card-with-large-image
MAX_SHARE_KB = 5120
# Meta, images in link shares: the minimum image size is 200x200.
# https://developers.facebook.com/docs/sharing/webmasters/images
MIN_SHARE_SIDE = 200
# Pillow format name: the MIME types and file name endings that may describe it.
FORMATS = {
    "PNG": (("image/png",), (".png",)),
    "JPEG": (("image/jpeg",), (".jpg", ".jpeg")),
    "ICO": (("image/x-icon", "image/vnd.microsoft.icon"), (".ico",)),
    "GIF": (("image/gif",), (".gif",)),
    "WEBP": (("image/webp",), (".webp",)),
}
OPAQUE = {"apple": "an apple touch", "maskable": "a maskable", "share": "a share"}
SIZE_TEXT = re.compile(r"([0-9]{1,5})x([0-9]{1,5})")
SHOWN = 12
KEYS = ("dir", "site_url", "max_share_kb", "max_icon_kb")


def svg_faults(ref: brand_refs.Ref, path: Path) -> list[str]:
    found = []
    if b"<svg" not in path.read_bytes():
        found.append("is not an SVG")
    if ref.mime and ref.mime != "image/svg+xml":
        found.append(f"is SVG, declared {ref.mime}")
    if ref.kind == "share":
        found.append("is SVG, which share previews do not draw")
    return found


def read_image(path: Path):
    """Format, size, the sizes it holds and whether any pixel is transparent; None if unreadable."""
    from PIL import Image

    try:
        with Image.open(path) as image:
            image.load()
            kind, size = image.format, image.size
            frames = set(image.info.get("sizes", ())) if kind == "ICO" else {size}
            clear = image.has_transparency_data
            clear = clear and image.convert("RGBA").getchannel("A").getextrema()[0] < 255
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    return kind, size, frames, clear


def faults(ref: brand_refs.Ref, path: Path, limits: dict[str, int | None]) -> list[str]:
    """What is wrong with the file one reference names."""
    found = []
    limit = limits["share" if ref.kind == "share" else "icon"]
    weight = path.stat().st_size
    if ref.kind != "other" and limit and weight > limit * 1024:
        found.append(f"weighs {weight // 1024 + 1} KB, over {limit} KB")
    if path.suffix.lower() == ".svg":
        return found + svg_faults(ref, path)
    if (read := read_image(path)) is None:
        return [*found, "is not a readable image"]
    kind, size, frames, clear = read
    mimes, suffixes = FORMATS.get(kind, ((), ()))
    if path.suffix.lower() not in suffixes:
        found.append(f"holds {kind} data under the name {path.suffix or 'without an ending'}")
    if ref.mime and ref.mime not in mimes:
        found.append(f"holds {kind} data, declared {ref.mime}")
    for declared in ref.sizes:
        match = SIZE_TEXT.fullmatch(declared)
        if match and (int(match[1]), int(match[2])) not in frames:
            has = " ".join(f"{w}x{h}" for w, h in sorted(frames))
            found.append(f"is declared {declared} but holds {has}")
        elif not match and declared != "any":
            found.append(f"has a malformed declared size {declared!r}")
    if ref.kind in ("icon", "apple", "maskable") and size[0] != size[1]:
        found.append(f"is {size[0]}x{size[1]}, an icon must be square")
    if clear and ref.kind in OPAQUE:
        found.append(f"has transparent pixels, {OPAQUE[ref.kind]} image must be opaque")
    if ref.kind == "share" and min(size) < MIN_SHARE_SIDE:
        found.append(f"is {size[0]}x{size[1]}, below {MIN_SHARE_SIDE}x{MIN_SHARE_SIDE}")
    return found


def limit_of(settings: Settings, key: str, default: int | None) -> int | None:
    value = settings.get(key, default)
    if value is None:
        return None
    text = "" if isinstance(value, bool) else str(value)
    if not re.fullmatch(r"[0-9]{1,7}", text) or not int(text):
        raise BrandError(f"{key} must be a positive whole number: {value!r}")
    return int(text)


def printable(text: str) -> str:
    """Text taken from a page or manifest, without control characters."""
    return "".join(char if char.isprintable() else "?" for char in text)


def inspect(root: Path, site_url: str | None, limits) -> tuple[list[str], int, list[str]]:
    """Findings, number of files checked, and the URLs that point elsewhere."""
    refs, findings, documents = brand_refs.collect(root, site_url)
    if not documents and not findings:
        raise BrandError(f"no HTML page or web manifest under {root.name}; nothing to check")
    checked: set[Path] = set()
    skipped: list[str] = []
    for ref in refs:
        page = ref.page.relative_to(root).as_posix()
        where, path = brand_refs.local_path(ref.url, ref.page.parent, root, site_url)
        if where == "remote":
            skipped.append(ref.url[:80])
        elif where == "outside":
            findings.append(f"{page}: {ref.url} points outside the folder")
        elif not path.is_file():
            findings.append(f"{page}: {ref.url} is missing")
        else:
            checked.add(path)
            name = path.relative_to(root).as_posix()
            findings += [f"{name}: {fault} ({page})" for fault in faults(ref, path, limits)]
    return list(dict.fromkeys(findings)), len(checked), sorted(set(skipped))


def run(args: argparse.Namespace) -> int:
    settings = Settings(Path.cwd(), args, "brand.check", KEYS)
    if not settings.get("dir"):
        raise BrandError("DIR or [brand.check] dir in crepidoma.toml is required")
    root = settings.path("dir").resolve()
    if not root.is_dir():
        raise BrandError(f"not a folder: {root.name}")
    site_url = settings.get("site_url")
    if site_url is not None and not str(site_url).startswith(("https://", "http://")):
        raise BrandError(f"site_url must start with https:// or http://: {site_url!r}")
    limits = {
        "share": limit_of(settings, "max_share_kb", MAX_SHARE_KB),
        "icon": limit_of(settings, "max_icon_kb", None),
    }
    findings, checked, skipped = inspect(root, site_url, limits)
    if args.report:
        lines = [*findings, *(f"skipped: {url}" for url in skipped)]
        text = "".join(f"{line}\n" for line in lines) or "no findings\n"
        write_outputs({Path.cwd() / args.report: text.encode()}, [], args.force)
    for line in findings[:SHOWN]:
        print(printable(line))
    if len(findings) > SHOWN:
        print(f"+{len(findings) - SHOWN} more; --report FILE lists all")
    for url in skipped[:3]:
        print(printable(f"skipped, not in the folder: {url} (set --site-url for your own address)"))
    if not checked:
        print("no image was checked")
    print(f"brand:check: {checked} files checked, {len(findings)} findings, {len(skipped)} skipped")
    return 1 if findings or not checked else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check icons and share images of a site folder.")
    parser.add_argument("dir", nargs="?", help="folder with the HTML and manifest, e.g. a build")
    parser.add_argument("--site-url", help="address the folder is served at, to map full URLs")
    parser.add_argument("--max-share-kb", help=f"share image weight limit (default {MAX_SHARE_KB})")
    parser.add_argument("--max-icon-kb", help="icon weight limit (default none)")
    parser.add_argument("--report", help="write every finding to this file")
    parser.add_argument("--force", action="store_true", help="replace an existing report")
    return parser


def main(argv: list[str] | None = None) -> int:
    console()
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (BrandError, OSError) as error:
        print(f"brand:check: {error}", file=sys.stderr)
        return getattr(error, "code", 1)


if __name__ == "__main__":
    sys.exit(main())
