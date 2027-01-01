"""Read the images a folder's HTML pages and web manifests name.

Usage: imported by brand_check. `collect(root)` gives references and read problems;
`local_path` maps one URL to a file inside the folder.
"""

import json
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit

SKIPPED_FOLDERS = {"node_modules"}
LINK_KINDS = {
    "icon": "icon",
    "apple-touch-icon": "apple",
    "apple-touch-icon-precomposed": "apple",
    "mask-icon": "other",
}


@dataclass(frozen=True)
class Ref:
    page: Path  # the file that names the image
    url: str
    kind: str  # icon, apple, maskable, share, other
    sizes: tuple[str, ...] = ()
    mime: str = ""


class Head(HTMLParser):
    """Icon and manifest links plus the share image metadata of one page."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, dict[str, str]]] = []
        self.meta: list[tuple[str, str]] = []
        self.base = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "base" and not self.base:
            self.base = values.get("href", "").strip()
        if tag == "link" and values.get("href"):
            for rel in values.get("rel", "").lower().split():
                self.links.append((rel, values))
        if tag == "meta" and values.get("content"):
            name = values.get("property") or values.get("name") or ""
            self.meta.append((name.lower(), values["content"].strip()))


def share_images(meta: list[tuple[str, str]]) -> list[dict]:
    """Open Graph images with the properties that follow each one, then the Twitter images."""
    images: list[dict] = []
    for name, value in meta:
        if name in ("og:image", "og:image:url"):
            repeated = name == "og:image:url" and images and images[-1]["urls"][0] == value
            if not repeated:
                images.append({"urls": [value]})
        elif name == "og:image:secure_url":
            if images:
                images[-1]["urls"].append(value)
            else:
                images.append({"urls": [value]})
        elif name.startswith("og:image:") and images:
            images[-1][name.removeprefix("og:image:")] = value
    return images + [{"urls": [value]} for name, value in meta if name == "twitter:image"]


def rebased(url: str, base: str, page: Path, root: Path, site_url: str | None) -> str:
    """The URL as a browser resolves it under the page's `<base href>`, by the URL rules."""
    if not base:
        return url
    folder = page.parent.relative_to(root).as_posix()
    try:
        served = urlsplit(site_url or "").path.rstrip("/")
        page_url = f"{served}/{'' if folder == '.' else quote(folder) + '/'}"
        resolved = urljoin(page_url, base)
        parts = urlsplit(resolved)
        if parts.netloc:  # urljoin keeps an absolute base as written, dot segments included
            path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
            resolved = urljoin(resolved, path)
        return urljoin(resolved, url)
    except ValueError:
        return url


def page_refs(page: Path, root: Path, site_url: str | None) -> tuple[list[Ref], list[str]]:
    """References of one HTML page and the manifest URLs it links."""
    head = Head()
    head.feed(page.read_text(encoding="utf-8-sig", errors="replace"))

    def full(url: str) -> str:
        return rebased(url, head.base, page, root, site_url)

    refs, manifests = [], []
    for rel, values in head.links:
        if rel == "manifest":
            manifests.append(full(values["href"]))
        elif rel in LINK_KINDS:
            sizes = tuple(values.get("sizes", "").lower().split())
            mime = values.get("type", "").lower()
            refs.append(Ref(page, full(values["href"]), LINK_KINDS[rel], sizes, mime))
    for image in share_images(head.meta):
        width, height = image.get("width"), image.get("height")
        sizes = (f"{width}x{height}",) if width and height else ()
        mime = image.get("type", "").lower()
        refs += [Ref(page, full(url), "share", sizes, mime) for url in image["urls"]]
    return refs, manifests


def entries(value: object) -> list[dict]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def manifest_refs(path: Path, data: object) -> list[Ref]:
    """Icons, shortcut icons and screenshots of a parsed web manifest."""
    if not isinstance(data, dict):
        return []
    images = [(x, "icon") for x in entries(data.get("icons"))]
    for shortcut in entries(data.get("shortcuts")):
        images += [(x, "icon") for x in entries(shortcut.get("icons"))]
    images += [(x, "other") for x in entries(data.get("screenshots"))]
    refs = []
    for entry, kind in images:
        if not isinstance(entry.get("src"), str):
            continue
        if kind == "icon" and "maskable" in str(entry.get("purpose", "")).split():
            kind = "maskable"
        sizes = tuple(str(entry.get("sizes", "")).lower().split())
        refs.append(Ref(path, entry["src"], kind, sizes, str(entry.get("type", "")).lower()))
    return refs


def local_path(url: str, folder: Path, root: Path, site_url: str | None):
    """("local", path), ("outside", None) or ("remote", None) for one URL named in `folder`."""
    text = url.strip()
    if site_url:
        site = site_url.rstrip("/")
        base = urlsplit(site).path
        if text.startswith(site + "/"):
            text = text[len(site) :]
        elif base and text.startswith(base + "/"):
            text = text[len(base) :]
    try:
        parts = urlsplit(text)
    except ValueError:
        return "remote", None
    if parts.scheme or parts.netloc:
        return "remote", None
    name = unquote(parts.path)
    start = root if name.startswith(("/", "\\")) else folder
    try:
        path = (start / name.lstrip("/\\")).resolve()
    except (OSError, ValueError):
        return "outside", None
    inside = path == root or root in path.parents
    return ("local", path) if inside else ("outside", None)


def files(root: Path, *patterns: str) -> list[Path]:
    found = set()
    for pattern in patterns:
        for path in root.rglob(pattern):
            parts = path.relative_to(root).parts[:-1]
            hidden = any(p.startswith(".") or p in SKIPPED_FOLDERS for p in parts)
            if not hidden and path.is_file():
                found.add(path)
    return sorted(found)


def collect(root: Path, site_url: str | None) -> tuple[list[Ref], list[str], int]:
    """Every reference, the problems met while reading, and how many documents were read."""
    refs: list[Ref] = []
    problems: list[str] = []
    linked: set[Path] = set()
    pages = files(root, "*.html", "*.htm")
    for page in pages:
        found, manifests = page_refs(page, root, site_url)
        refs += found
        for url in manifests:
            kind, path = local_path(url, page.parent, root, site_url)
            if kind == "local" and path.is_file():
                linked.add(path)
            elif kind != "remote":
                what = "missing" if path else "outside the folder"
                problems.append(f"{page.relative_to(root).as_posix()}: manifest {url} is {what}")
    named = set(files(root, "*.webmanifest", "manifest.json"))
    read = 0
    for path in sorted(linked | named):
        label = path.relative_to(root).as_posix()
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError, RecursionError) as error:
            problems.append(f"{label}: manifest is not valid JSON ({type(error).__name__})")
            continue
        # Build tools also write a manifest.json that is not a web manifest.
        stray = path.name == "manifest.json" and path not in linked
        if stray and not (isinstance(data, dict) and "icons" in data):
            continue
        read += 1
        refs += manifest_refs(path, data)
    return refs, problems, len(pages) + read
