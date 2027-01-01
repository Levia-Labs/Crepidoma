"""Which images to read and where each result goes, shared by web_shrink and web_webp.

Usage: from web_images import ImageError, plan
"""

from pathlib import Path


class ImageError(ValueError):
    """An unreadable input image; exit code 1."""


def png_depth(data: bytes) -> int | None:
    """Bits per sample from the IHDR chunk, which the PNG specification puts first."""
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR" or len(data) < 25:
        return None
    return data[24]


def alpha_for_key(image, data: bytes):
    """A grey or RGB image with a tRNS colour key, as one with an alpha channel."""
    key = image.info.get("transparency")
    if key is None or image.mode not in ("1", "L", "RGB"):
        return image
    depth = png_depth(data)
    # Pillow scales 2 and 4 bit grey samples to 8 bits but leaves the key as stored.
    if image.mode == "L" and depth in (2, 4) and key < 1 << depth:
        image.info["transparency"] = key * (255 // ((1 << depth) - 1))
    out = image.convert("RGBA")
    if image.mode != "RGB":
        out = out.convert("LA")
    out.info.pop("transparency", None)
    return out


def collect(inputs: list[str], suffixes: tuple[str, ...]) -> list[tuple[Path, Path]]:
    """(source, name relative to the input that found it); symlinks in folders are skipped."""
    found: dict[Path, Path] = {}
    for given in inputs:
        root = Path(given)
        if root.is_file():
            found[root] = Path(root.name)
        elif root.is_dir():
            for path in sorted(root.rglob("*")):
                if path.suffix.lower() in suffixes and path.is_file() and not path.is_symlink():
                    found[path] = path.relative_to(root)
        else:
            raise ValueError(f"not found: {given}")
    if not found:
        raise ValueError(f"no {' '.join(suffixes)} files in {' '.join(inputs)}")
    return list(found.items())


def plan(
    inputs: list[str], suffixes: tuple[str, ...], out: Path, suffix: str | None = None
) -> list[tuple[Path, Path]]:
    """(source, target) under out; ValueError for a shared target or a target over a source."""
    files = collect(inputs, suffixes)
    jobs = [
        (source, (out / name).with_suffix(suffix) if suffix else out / name)
        for source, name in files
    ]
    targets = [str(target.resolve()).lower() for _, target in jobs]
    if len(set(targets)) != len(targets):
        raise ValueError("two inputs would write the same output file; convert them separately")
    if set(targets) & {str(source.resolve()).lower() for source, _ in files}:
        raise ValueError("--out would overwrite a source; originals change only with --in-place")
    return jobs


def refuse_existing(jobs: list[tuple[Path, Path]], force: bool) -> None:
    taken = [target for _, target in jobs if target.exists()]
    if taken and not force:
        raise ValueError(f"{len(taken)} files exist, such as {taken[0]}; pass --force")


def write_all(results: list[tuple[Path, bytes]]) -> None:
    for target, body in results:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
