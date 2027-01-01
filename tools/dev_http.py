"""One HTTP GET for the dev: tools: checked URL, bounded body, certificates on by default.

Usage: import dev_http
"""

import http.client
import ipaddress
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import quote, urlsplit, urlunsplit

from dev_common import UsageError

MAX_BODY = 20 * 1024 * 1024
SAFE = "/%:@!$&'()*+,;=-._~"  # characters RFC 3986 allows unencoded in a path


@dataclass
class Response:
    """Status 0 means no answer; `error` then says why."""

    status: int
    content_type: str = ""
    body: bytes = b""
    error: str = ""
    url: str = ""  # where the answer came from, after redirects
    truncated: bool = False  # the body goes on past MAX_BODY, which is all that was read


def cut_note() -> str:
    return f"body cut at {MAX_BODY} bytes, the tool's limit"


def check_url(url: str, source: str = "--url") -> str:
    """An http(s) URL with a host and no credentials, safe to request and to print."""
    problem = f"{source}: need an http:// or https:// URL with a host and no user:password"
    if any(c.isspace() or not c.isprintable() for c in url):
        raise UsageError(problem)
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError as error:
        raise UsageError(problem) from error
    if parts.scheme not in ("http", "https") or not host or "@" in parts.netloc:
        raise UsageError(problem)
    return url


def is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def encode_url(url: str) -> str:
    """ASCII form of a URL: IDNA host, percent-encoded path and query, no fragment."""
    parts = urlsplit(url)
    netloc = parts.netloc
    if not netloc.isascii():
        port = f":{parts.port}" if parts.port else ""
        netloc = (parts.hostname or "").encode("idna").decode("ascii") + port
    path = quote(parts.path, safe=SAFE)
    query = quote(parts.query, safe=f"{SAFE}?")
    return urlunsplit((parts.scheme, netloc, path, query, ""))


class Redirects(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only when asked to, and only on the host that was given."""

    def __init__(self, follow: bool):
        self.follow, self.refused = follow, ""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.follow:
            return None
        target = urlsplit(newurl).hostname
        if target != urlsplit(req.full_url).hostname:
            self.refused = f"redirect to another host ({target}) not followed"
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def answered(stream, headers, status: int, url: str, note: str = "") -> Response:
    """Read the body; one that ends before its Content-Length is no answer."""
    body = stream.read(MAX_BODY + 1)
    left = getattr(stream, "length", None)  # bytes of Content-Length not yet read
    if left and len(body) <= MAX_BODY:
        size = f"{len(body)} of {len(body) + left} bytes"
        return Response(0, error=f"{status} with a short body: {size}", url=url)
    kind = headers.get("Content-Type", "")
    return Response(status, kind, body[:MAX_BODY], note, url, len(body) > MAX_BODY)


def fetch(url: str, *, timeout: float = 10, insecure: bool = False, follow: bool = True):
    """GET the URL; never raises for an HTTP or connection failure."""
    context = ssl.create_default_context()
    if insecure:  # only on the caller's --insecure flag
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    redirects = Redirects(follow)
    handlers: list = [urllib.request.HTTPSHandler(context=context), redirects]
    if is_loopback(urlsplit(check_url(url)).hostname or ""):
        handlers.append(urllib.request.ProxyHandler({}))  # a proxy cannot reach this machine
    opener = urllib.request.build_opener(*handlers)
    try:
        try:
            with opener.open(encode_url(url), timeout=timeout) as reply:
                return answered(reply, reply.headers, reply.status, reply.geturl())
        except urllib.error.HTTPError as error:
            with error:
                where, note = error.geturl(), redirects.refused
                return answered(error.fp, error.headers, error.code, where, note)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as error:
        return Response(0, error=str(getattr(error, "reason", error)) or type(error).__name__)
