# /// script
# requires-python = ">=3.12"
# dependencies = ["playwright>=1.49", "pillow>=11.0"]
# ///
"""Screenshot pages at given sizes, colour schemes and routes in headless Chromium.

Usage: web_shots.py --base-url URL [--routes .,about] | --url URL...  --out DIR
       [--sizes 1280x720,390x844] [--themes light,dark] [--format png|webp] [--quality 80]
       [--wait CSS] [--selector CSS] [--full-page] [--still] [--mobile] [--scale 1]
       [--timeout 30] [--allow 404] [--blank-share 0.99] [--insecure] [--force] [--report FILE]
`[web]` in crepidoma.toml may set base_url, routes, sizes, themes and shots_dir.
Files are <route>-<W>x<H>-<theme>.<format>; existing ones are kept unless --force is given.
A page is rejected on HTTP 400 or above, a timeout, or a blank image; it writes nothing.
Exit codes: 0 all written, 1 a page rejected, 2 usage, 3 Playwright or its browser is missing.
"""

import argparse
import hashlib
import io
import math
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from web_common import emit, path_setting, setting

DEFAULT_SIZE = "1280x720"  # Playwright's documented default viewport
DEFAULT_THEME = "light"  # Playwright's documented default colour scheme
THEMES = ("light", "dark")  # the values of the CSS prefers-color-scheme media feature
BLANK_SHARE = 0.99  # default of --blank-share: more of one colour than this is blank
SETTLE_MS = 300
INSTALL = "uv run --with playwright playwright install chromium"
ROOTED = "write routes without the leading slash, and . for the root"


class ShotError(Exception):
    """A page that must not be saved."""


class Unavailable(Exception):
    """Playwright or its browser cannot run here."""


@dataclass(frozen=True)
class Job:
    url: str
    width: int
    height: int
    theme: str
    name: str


Render = Callable[[Job, argparse.Namespace], bytes]


def as_list(value: object) -> list[str]:
    parts = value.split(",") if isinstance(value, str) else value or []
    return [str(part).strip() for part in parts if str(part).strip()]


def slug(url: str) -> str:
    """A file-name stem for a URL's path and query; a long one ends in a digest."""
    parts = urlsplit(url)
    raw = f"{parts.path} {parts.query} {parts.fragment}"
    stem = re.sub(r"[^\w-]+", "-", raw).strip("-") or "root"
    if len(stem) > 80:
        stem = f"{stem[:71]}-{hashlib.sha256(url.encode()).hexdigest()[:8]}"
    return stem


def sizes_of(values: list[str]) -> list[tuple[int, int]]:
    found = []
    for value in values:
        match = re.fullmatch(r"([1-9]\d{0,4})x([1-9]\d{0,4})", value)
        if not match:
            raise ValueError(f"--sizes takes WIDTHxHEIGHT, got {value!r}")
        found.append((int(match[1]), int(match[2])))
    return found


def pages(args: argparse.Namespace) -> list[str]:
    urls = list(args.url or [])
    if not urls:
        base = setting(None, "web", "base_url") if args.base_url is None else args.base_url
        if not base:
            raise ValueError("no pages: pass --base-url URL (base_url under [web]) or --url URL")
        given = setting(args.routes, "web", "routes")
        routes = as_list(given) if given is not None else ["/"]
        if rewritten := next((r for r in routes if re.match(r"[A-Za-z]:", r)), None):
            why = f"--routes got a file path {rewritten!r} (a POSIX shell rewrote it); "
            raise ValueError(why + ROOTED)
        routes = ["" if route == "." else route.lstrip("/") for route in routes]
        urls = [f"{str(base).rstrip('/')}/{route}" for route in routes]
    if not urls:
        raise ValueError("no pages: --routes is empty")
    for url in urls:
        if not re.fullmatch(r"https?://\S+", url):
            raise ValueError(f"not an http(s) URL: {url}")
    return urls


def plan(args: argparse.Namespace) -> list[Job]:
    urls = pages(args)
    sizes = sizes_of(as_list(setting(args.sizes, "web", "sizes")) or [DEFAULT_SIZE])
    themes = as_list(setting(args.themes, "web", "themes")) or [DEFAULT_THEME]
    if wrong := [theme for theme in themes if theme not in THEMES]:
        raise ValueError(f"--themes takes light and dark, got {wrong[0]!r}")
    jobs = [
        Job(url, width, height, theme, f"{slug(url)}-{width}x{height}-{theme}.{args.format}")
        for url in urls
        for width, height in sizes
        for theme in themes
    ]
    names = [job.name.lower() for job in jobs]
    if twice := next((name for name in names if names.count(name) > 1), None):
        raise ValueError(f"two pages would write {twice}; shoot them into separate folders")
    return jobs


def parse_allow(raw: str) -> frozenset[int]:
    codes = as_list(raw)
    if not all(code.isdigit() and 400 <= int(code) <= 599 for code in codes):
        raise ValueError(f"--allow takes HTTP statuses 400-599, got {raw!r}")
    return frozenset(map(int, codes))


def is_blank(data: bytes, share: float = BLANK_SHARE) -> bool:
    """One colour covers nearly every pixel: a spinner or an empty shell."""
    from PIL import Image  # pyright: ignore[reportMissingImports]

    image = Image.open(io.BytesIO(data)).convert("RGB")
    total = image.width * image.height
    colours = image.getcolors(maxcolors=total) or []
    return bool(colours) and max(count for count, _ in colours) / total >= share


def encode(data: bytes, fmt: str, quality: int) -> bytes:
    if fmt == "png":
        return data
    from PIL import Image  # pyright: ignore[reportMissingImports]

    out = io.BytesIO()
    Image.open(io.BytesIO(data)).convert("RGB").save(out, "WEBP", quality=quality, method=6)
    return out.getvalue()


def run(jobs: list[Job], out: Path, args: argparse.Namespace, render: Render) -> tuple[list, list]:
    written, failed = [], []
    for job in jobs:
        where = f"{job.url} {job.width}x{job.height} {job.theme}"
        try:
            data = render(job, args)
            if is_blank(data, args.blank_share):
                raise ShotError("blank page")
            body = encode(data, args.format, args.quality)
        except (ShotError, OSError) as error:
            failed.append(f"FAIL {where} {error}")
            continue
        (out / job.name).write_bytes(body)
        written.append(f"{(out / job.name).as_posix()} {max(1, len(body) // 1024)} KB")
    return written, failed


@contextmanager
def browser(args: argparse.Namespace) -> Iterator[Render]:  # pragma: no cover - needs a browser
    try:
        from playwright.sync_api import Error, sync_playwright  # pyright: ignore[reportMissingImports]
    except ImportError as error:
        raise Unavailable(str(error)) from error
    with sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch()
        except Error as error:
            raise Unavailable(str(error).splitlines()[0]) from error
        contexts: dict[tuple[int, int, str], object] = {}

        def render(job: Job, options: argparse.Namespace) -> bytes:
            key = (job.width, job.height, job.theme)
            if key not in contexts:
                contexts[key] = chromium.new_context(
                    viewport={"width": job.width, "height": job.height},
                    color_scheme=job.theme,
                    ignore_https_errors=options.insecure,
                    device_scale_factor=options.scale,
                    is_mobile=options.mobile,
                    has_touch=options.mobile,
                    reduced_motion="reduce" if options.still else "no-preference",
                )
            page = contexts[key].new_page()
            limit = options.timeout * 1000
            try:
                response = page.goto(job.url, wait_until="networkidle", timeout=limit)
                if response is None:
                    raise ShotError("no response")
                if response.status >= 400 and response.status not in options.allow:
                    raise ShotError(f"HTTP {response.status}")
                if options.wait:
                    page.wait_for_selector(options.wait, state="visible", timeout=limit)
                page.wait_for_timeout(SETTLE_MS)
                if options.selector:
                    return page.locator(options.selector).first.screenshot(timeout=limit)
                return page.screenshot(full_page=options.full_page)
            except Error as error:
                raise ShotError(str(error).splitlines()[0]) from error
            finally:
                page.close()

        try:
            yield render
        finally:
            chromium.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="web_shots", description=__doc__.splitlines()[0])
    for flag in ("--base-url", "--routes", "--out", "--sizes", "--themes", "--wait", "--selector"):
        parser.add_argument(flag)
    parser.add_argument("--url", action="append")
    parser.add_argument("--format", choices=["png", "webp"], default="png")
    parser.add_argument("--quality", type=int, default=80)  # Pillow's default WebP quality
    parser.add_argument("--timeout", type=int, default=30)  # Playwright's default, in seconds
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--allow", default="")
    parser.add_argument("--blank-share", type=float, default=BLANK_SHARE)
    parser.add_argument("--report")
    for flag in ("--full-page", "--still", "--mobile", "--insecure", "--force"):
        parser.add_argument(flag, action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        jobs = plan(args)
        args.allow = parse_allow(args.allow)
        if not 0 < args.blank_share <= 1:
            raise ValueError("--blank-share is above 0 and at most 1")
        if args.timeout < 1 or not 1 <= args.quality <= 100:
            raise ValueError("--timeout is at least 1 and --quality 1-100")
        if not (math.isfinite(args.scale) and args.scale > 0):
            raise ValueError("--scale is a number above 0")
        out = path_setting(args.out, "web", "shots_dir")
        if out is None:
            raise ValueError("no output folder: pass --out DIR or set shots_dir under [web]")
        taken = [job.name for job in jobs if (out / job.name).exists()]
        if taken and not args.force:
            raise ValueError(f"{len(taken)} files exist, such as {taken[0]}; pass --force")
        out.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as error:
        print(f"shots: {error}", file=sys.stderr)
        return 2
    try:
        with browser(args) as render:
            written, failed = run(jobs, out, args, render)
    except Unavailable as error:
        print(f"shots: {error}; install the browser with: {INSTALL}", file=sys.stderr)
        return 3
    head = f"fail {len(failed)} of" if failed else f"ok {len(written)} of"
    emit([f"{head} {len(jobs)} shots", *failed, *written], args.report)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
