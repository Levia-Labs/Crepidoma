"""URL checks and the one way a request leaves fetch: http or https, to an address that is allowed.

Usage: from fetch_net import url_problem, normalize, open_url
The address is checked on the very socket that is opened, so a name that resolves differently a
moment later cannot slip through. Proxies are not used: they would resolve the name themselves.
"""

import http.client
import ipaddress
import re
import socket
from urllib.parse import quote, urlsplit, urlunsplit

NAT64 = ipaddress.ip_network("64:ff9b::/96")  # RFC 6052: wraps an IPv4 address
SAFE = "/:@!$&'()*+,;=-._~%"


class FetchError(Exception):
    """This URL failed."""


def _host(netloc: str, hostname: str) -> str:
    """ASCII host to send; ValueError unless it is a name or a bracketed IPv6 address."""
    if "[" not in netloc and "]" not in netloc:
        if netloc.count(":") > 1:
            raise ValueError("an IPv6 address needs brackets")
        return hostname.encode("idna").decode("ascii")
    literal = re.fullmatch(r"\[([0-9A-Fa-f:.]+)\](:[0-9]*)?", netloc)
    if not literal:
        raise ValueError("malformed IPv6 address")
    return f"[{ipaddress.IPv6Address(literal[1]).compressed}]"


def url_problem(url: str) -> str:
    """Why this URL is not fetched, else the empty string."""
    if not url.isprintable() or " " in url or "\\" in url:
        return "url holds spaces, backslashes or control characters"
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("http", "https"):
            return "only http and https are fetched"
        if "@" in parts.netloc:
            return "url holds credentials; they are not accepted"
        if not parts.hostname or "%" in parts.hostname or parts.port == 0:
            return "url has no usable host or port"
        _host(parts.netloc, parts.hostname)
    except ValueError as error:
        return f"url cannot be read: {error}"
    return ""


def normalize(url: str) -> str:
    """ASCII form of a URL that `url_problem` accepted, without the fragment."""
    parts = urlsplit(url)
    host = _host(parts.netloc, parts.hostname)
    if parts.port is not None:
        host = f"{host}:{parts.port}"
    return urlunsplit(
        (
            parts.scheme.lower(),
            host,
            quote(parts.path or "/", safe=SAFE),
            quote(parts.query, safe=SAFE + "?"),
            "",
        )
    )


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        if ip in NAT64:
            ip = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        else:
            ip = ip.ipv4_mapped or ip.sixtofour or ip
    return ip.is_global and not ip.is_multicast


def _connector(allow_private: bool):
    def connect(address, timeout=None, source_address=None):
        host, port = address
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not allow_private and not all(is_public(entry[4][0]) for entry in found):
            raise FetchError(f"{host} is a private or local address; --allow-private allows it")
        failure = OSError(f"no address for {host}")
        for family, kind, protocol, _, target in found:
            sock = socket.socket(family, kind, protocol)
            try:
                sock.settimeout(timeout)
                sock.connect(target)
                return sock
            except OSError as error:
                sock.close()
                failure = error
        raise failure

    return connect


def open_url(
    url: str, headers: dict[str, str], allow_private: bool, timeout: float
) -> http.client.HTTPResponse:
    """One GET of a normalized URL; redirects are the caller's to check and follow."""
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    kind = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    # Always a port: without one http.client reads it out of an IPv6 address.
    port = parts.port or (443 if secure else 80)
    connection = kind(parts.hostname, port, timeout=timeout)
    connection._create_connection = _connector(allow_private)
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    connection.request("GET", path, headers={**headers, "Connection": "close"})
    return connection.getresponse()
