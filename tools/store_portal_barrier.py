"""The second barrier of read and fill: what the signed-in browser may send, and where.

Usage: from store_portal_barrier import check_blocked, install, verdict

Navigations and requests that change data go only to configured hosts; while filling, never to
a path or query holding a refused word. A blocked request stops the run. Redirects are seen
after the browser has followed them, and WebSocket traffic is not watched.
"""

from urllib.parse import unquote_plus, urlsplit

from store_portal_config import Stop
from store_portal_words import refused_word


def _decoded(text: str) -> str:
    for _ in range(3):  # an address encoded more than once is still read
        text = unquote_plus(text)
    return text


def verdict(
    method: str,
    url: str,
    navigation: bool,
    hosts: tuple[str, ...],
    writing: bool,
    extra: tuple[str, ...] = (),
) -> str:
    """Why this request is not allowed, else ""; the reason never repeats the address."""
    changes = method.upper() not in ("GET", "HEAD")
    if not (changes or navigation):
        return ""
    what = f"a {method.upper()} request" if changes else "a navigation"
    try:
        parts = urlsplit(url)
    except ValueError:
        return f"blocked {what} to an address that cannot be read"
    if parts.scheme == "about":
        return ""
    if parts.scheme != "https" or parts.netloc.lower() not in hosts:
        return f"blocked {what} to a host that is not configured"
    searched = (_decoded(parts.path), _decoded(parts.query))
    word = refused_word(*searched, extra=extra) if writing else None
    return f"blocked {what} whose path or query reads as {word!r}" if word else ""


def _top(request) -> bool:
    """Whether the request loads a page, not a frame within one."""
    if not request.is_navigation_request():
        return False
    try:
        return request.frame.parent_frame is None
    except Exception:  # a new window has no frame before its first navigation
        return True


def install(page, hosts: tuple[str, ...], writing: bool, extra: tuple[str, ...] = ()) -> None:
    """Route every request of the page's context through verdict; reasons collect on page."""
    blocked: list[str] = []
    page.portal_blocked = blocked

    def reason(request) -> str:
        return verdict(request.method, request.url, _top(request), hosts, writing, extra)

    def route_one(route) -> None:
        why = reason(route.request)
        if why:
            blocked.append(why)
            route.abort()
        else:
            route.fallback()

    def followed(request) -> None:
        if request.redirected_from and (why := reason(request)):
            blocked.append(f"{why}, reached by a redirect and already sent")

    page.context.route("**/*", route_one)
    page.context.on("request", followed)


def check_blocked(page) -> None:
    blocked = getattr(page, "portal_blocked", None)
    if blocked:
        raise Stop(blocked[0])
