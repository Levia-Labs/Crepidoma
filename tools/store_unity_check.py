"""Preflight a Unity Asset Store package folder and its key images; submits nothing.

Usage: store_unity_check.py [--package DIR] [--image FILE=WxH ... | --no-images]
           [--max-bytes N] [--max-path N] [--forbid .EXT] [--permit .EXT]
           [--skip docs|license|samples] [--report FILE]
Config [store.unity]: package, max_bytes, max_path, forbidden, require;
[store.unity.images] "file" = "WxH" (append + for "at least").
Key image sizes have no default: list the ones the submission page asks for.
"""

import json
import re
import sys
from pathlib import Path

from project_root import MARKERS, has_marker
from store_common import Parser, StoreError, emit, guarded, located, section, size_text, walk
from store_image_size import image_size
from store_unity_rules import DOCUMENTS, WARNED, Rules, add_arguments, load_rules

SIZE = re.compile(r"([1-9][0-9]{0,5})x([1-9][0-9]{0,5})(\+?)")
LICENSE_NAMES = ("license", "licence")
NOT_DOCS = (*LICENSE_NAMES, "third-party", "third party", "changelog")
SAMPLE_FOLDERS = ("samples", "samples~", "demo", "demos")


def hidden(relative: str) -> bool:
    """Unity ignores these names (Manual: Special folder names), so they take no .meta file."""
    return any(
        part.startswith(".")
        or part.endswith("~")
        or part.lower() == "cvs"
        or part.lower().endswith(".tmp")
        for part in relative.split("/")
    )


def path_prefix(package: Path) -> str:
    """The part of the package path Unity counts: below Assets/, or below Packages/<name>/."""
    for root in package.parents:
        if has_marker(root, MARKERS["unity"]):
            parts = package.relative_to(root).parts
            if parts[0] == "Assets":  # Unity fixes the Assets and Packages folder names
                return "".join(f"{part}/" for part in parts[1:])
            if parts[0] == "Packages":
                return "".join(f"{part}/" for part in parts[2:])
    return "" if (package / "package.json").is_file() else f"{package.name}/"


def meta_problems(files: list[str], folders: list[str]) -> list[str]:
    assets = {
        item for item in [*files, *folders] if not hidden(item) and not item.endswith(".meta")
    }
    metas = {item for item in files if item.endswith(".meta") and not hidden(item)}
    problems = [f"no .meta file: {item}" for item in sorted(assets) if f"{item}.meta" not in metas]
    problems += [
        f".meta without its asset: {item}" for item in sorted(metas) if item[:-5] not in assets
    ]
    return problems


def declared_samples(package: Path, files: list[str]) -> bool:
    manifest = package / "package.json"
    if not manifest.is_file():
        return False
    try:
        samples = json.loads(manifest.read_text(encoding="utf-8-sig")).get("samples", [])
        paths = [str(item["path"]).strip("/") + "/" for item in samples]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return any(name.startswith(path) for path in paths for name in files)


def content_problems(package: Path, files: list[str], required: tuple[str, ...]) -> list[str]:
    filled = [
        name for name in files if (package / name).stat().st_size and not name.endswith(".meta")
    ]
    leaves = [(name, name.rsplit("/", 1)[-1].lower()) for name in filled]
    found = {
        "docs": any(
            leaf.endswith(DOCUMENTS) and not leaf.startswith(NOT_DOCS) for _, leaf in leaves
        ),
        "license": any(leaf.startswith(LICENSE_NAMES) for _, leaf in leaves),
        "samples": any(
            leaf.endswith(".unity") or set(name.lower().split("/")[:-1]) & set(SAMPLE_FOLDERS)
            for name, leaf in leaves
        )
        or declared_samples(package, filled),
    }
    return [f"required {item} not found" for item in required if not found[item]]


def package_problems(package: Path, rules: Rules) -> tuple[list[str], list[str], str]:
    """Problems, warnings and a one-line size summary."""
    if not package.is_dir():
        raise StoreError(f"{package} is not a folder; pass --package DIR")
    files, folders, links = walk(package)
    shipped = [name for name in files if not any(part.startswith(".") for part in name.split("/"))]
    problems = [f"link, not checked: {link}" for link in links]
    if not shipped:
        problems.append("the package folder holds no file")
    total = sum((package / name).stat().st_size for name in shipped)
    if total > rules.max_bytes:
        problems.append(f"size {total} B is over {rules.max_bytes} B")
    problems += [f"forbidden type: {n}" for n in shipped if n.lower().endswith(rules.forbidden)]
    warnings = [
        f"warning, not recommended: {name}"
        for name in shipped
        if name.lower().endswith(tuple(w for w in WARNED if w not in rules.forbidden))
        and not (name.lower().endswith(".zip") and "source" in name.rsplit("/", 1)[-1].lower())
    ]
    prefix = path_prefix(package)
    problems += [
        f"path of {len(prefix + item)} characters, limit under {rules.max_path}: {item}"
        for item in [*folders, *files]
        if not hidden(item) and not item.endswith(".meta") and len(prefix + item) >= rules.max_path
    ]
    problems += meta_problems(files, folders)
    problems += content_problems(package, shipped, rules.required)
    return problems, warnings, f"package {package.name}: {len(shipped)} file(s), {size_text(total)}"


def image_problems(images: list[tuple[Path, str]]) -> list[str]:
    problems = []
    for path, wanted in images:
        match = SIZE.fullmatch(wanted)
        if not match:
            raise StoreError(f"image size of {path.name} must be WxH or WxH+")
        width, height = int(match.group(1)), int(match.group(2))
        if not path.is_file():
            problems.append(f"image missing: {path.name}")
            continue
        try:
            found = image_size(path)
        except ValueError as error:
            problems.append(f"image {path.name}: {error}")
            continue
        fits = (
            found[0] >= width and found[1] >= height if match.group(3) else found == (width, height)
        )
        if not fits:
            problems.append(f"image {path.name} is {found[0]}x{found[1]}, wanted {wanted}")
    return problems


def listed_images(args, config: dict, cwd: Path) -> list[tuple[Path, str]]:
    if args.image:
        pairs = [item.rpartition("=") for item in args.image]
        if not all(file and size for file, _, size in pairs):
            raise StoreError("--image takes FILE=WxH")
        return [(located(cwd, file, None), size) for file, _, size in pairs]
    table = config.get("images") or {}
    if not isinstance(table, dict):
        raise StoreError('[store.unity.images] must be a table of "file" = "WxH"')
    return [(located(cwd, None, file), str(size)) for file, size in table.items()]


def main(argv: list[str] | None = None) -> int:
    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", help="folder that gets submitted ([store.unity] package)")
    parser.add_argument(
        "--image", action="append", metavar="FILE=WxH", help="key image and its size"
    )
    parser.add_argument(
        "--no-images", action="store_true", help="say that key images are not checked"
    )
    parser.add_argument("--report", help="write every finding to this file")
    add_arguments(parser)

    def body() -> int:
        args = parser.parse(argv)
        cwd = Path.cwd()
        config = section(cwd, "unity")
        package = located(cwd, args.package, config.get("package"))
        if package is None:
            raise StoreError("--package DIR or [store.unity] package is required")
        images = [] if args.no_images else listed_images(args, config, cwd)
        if not images and not args.no_images:
            raise StoreError(
                "--image FILE=WxH or [store.unity.images] is required (or --no-images)"
            )
        problems, warnings, summary = package_problems(package, load_rules(args, config))
        problems += image_problems(images)
        checked = f"{len(images)} image(s)" if images else "key images NOT checked"
        verdict = (
            f"FAIL unity check: {len(problems)} problem(s), {checked}"
            if problems
            else f"ok unity check: {checked}, {len(warnings)} warning(s)"
        )
        emit([summary, *problems, *warnings], verdict, args.report)
        return 1 if problems else 0

    return guarded(body)


if __name__ == "__main__":
    sys.exit(main())
