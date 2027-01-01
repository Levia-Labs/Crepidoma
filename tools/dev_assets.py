"""Find the assets a page loads and judge what comes back for each.

Usage: import dev_assets
"""

from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit

import dev_http

SUFFIXES = (".js", ".mjs", ".css", ".svg", ".png", ".ico", ".woff", ".woff2")
SCRIPT = ("javascript", "ecmascript")
# Content types a server must answer with; other assets (fonts) only may not be an HTML page.
TYPES = {
    ".js": SCRIPT,
    ".mjs": SCRIPT,
    ".css": ("text/css",),
    ".svg": ("image/",),
    ".png": ("image/",),
    ".ico": ("image/",),
}


class Page(HTMLParser):
    """The `src` and `href` values of a page, and the first `<base href>`."""

    def __init__(self, text: str):
        super().__init__()
        self.base, self.links = "", []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name not in ("src", "href") or not value:
                continue
            if tag != "base":
                self.links.append(value.strip())
            elif name == "href" and not self.base:
                self.base = value.strip()


def is_asset(link: str) -> bool:
    return link.partition("#")[0].partition("?")[0].lower().endswith(SUFFIXES)


def asset_urls(page_url: str, text: str, host: str) -> tuple[list[str], list[str]]:
    """(URLs on the given host, URLs elsewhere), resolved as a browser would resolve them."""
    page = Page(text)
    base = urljoin(page_url, page.base)
    found = {urljoin(base, link) for link in page.links if is_asset(link)}
    web = sorted(url for url in found if urlsplit(url).scheme in ("http", "https"))
    here = [url for url in web if urlsplit(url).hostname == host]
    return here, [url for url in web if url not in here]


def wrong_asset(url: str, reply: dev_http.Response) -> str:
    """Empty when the asset answers 200 with its own content type, not an HTML fallback."""
    if reply.status != 200:
        return f"{reply.status or reply.error}, expected 200"
    kind = reply.content_type.lower()
    wanted = TYPES.get(PurePosixPath(urlsplit(url).path).suffix.lower())
    wrong = not any(part in kind for part in wanted) if wanted else "text/html" in kind
    return f"content type {reply.content_type or 'none'}" if wrong else ""
