"""Polite downloading: robots.txt, a delay per host, retries, redirects, cache and resume.

Usage: from fetch_client import Client, Options, NotNow
"""

import contextlib
import http.client
import re
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import fetch_net
import fetch_robots
from fetch_cache import Entry
from fetch_net import FetchError

AGENT = "crepidoma-fetch/1.0"
BUSY = (429, 502, 503, 504)
MOVED = (301, 302, 303, 307, 308)
REDIRECTS = 5
ROBOTS_BYTES = 512 * 1024  # RFC 9309 asks for at least 500 KiB
CHUNK = 64 * 1024
CONTENT_RANGE = re.compile(r"bytes (\d+)-(\d+)/(\d+)")


class NotNow(FetchError):
    """The server asks to come back later. Exit code 3."""


class Incomplete(FetchError):
    """The transfer broke off; the partial file may be resumed."""


@dataclass
class Options:
    cache: Path
    agent: str = AGENT
    delay: float = 1.0
    max_bytes: int = 100 * 1024 * 1024
    retries: int = 2
    max_wait: float = 120
    timeout: float = 30
    allow_private: bool = False


def retry_after(value: str | None) -> float | None:
    """Seconds from a Retry-After header: a number or an HTTP date."""
    if not value:
        return None
    if value.strip().isdigit():
        return float(value.strip())
    try:
        return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


def _target(url: str, location: str | None) -> str:
    if not location:
        raise FetchError("redirect without a location")
    with contextlib.suppress(UnicodeError):
        location = location.encode("latin-1").decode("utf-8")
    try:
        joined = urljoin(url, location)
    except ValueError as error:
        raise FetchError(f"redirect refused: {error}") from error
    problem = fetch_net.url_problem(joined)
    if problem:
        raise FetchError(f"redirect refused: {problem}")
    return fetch_net.normalize(joined)


def _span(headers: http.client.HTTPMessage, have: int) -> tuple[int, int]:
    """(bytes the file holds after this answer, bytes of the whole) of a 206 that fits."""
    match = CONTENT_RANGE.fullmatch(headers.get("Content-Range", "").strip())
    if match:
        start, end, total = map(int, match.groups())
        length = headers.get("Content-Length", "")
        fits = start == have and start <= end < total
        if fits and (not length.isdigit() or int(length) == end - start + 1):
            return end + 1, total
    raise Incomplete("server answered with another range")


class Client:
    def __init__(self, options: Options):
        self.options = options
        self.robots: dict[str, fetch_robots.Rules] = {}
        self.ready_at: dict[str, float] = {}

    def _backoff(self, attempt: int) -> float:
        return min(max(self.options.delay, 1.0) * 2**attempt, self.options.max_wait)

    def _get(self, url: str, headers: dict, delay: float) -> http.client.HTTPResponse:
        """One request after the host's delay; busy answers and dropped connections retry."""
        host = urlsplit(url).netloc
        headers = {"User-Agent": self.options.agent, "Accept-Encoding": "identity", **headers}
        for attempt in range(self.options.retries + 1):
            pause = self.ready_at.get(host, 0) - time.monotonic()
            if pause > 0:
                time.sleep(pause)
            last = attempt == self.options.retries
            try:
                response = fetch_net.open_url(
                    url, headers, self.options.allow_private, self.options.timeout
                )
            except (OSError, http.client.HTTPException) as error:
                if last:
                    raise FetchError(f"{type(error).__name__}: {error}") from error
                time.sleep(self._backoff(attempt))
                continue
            finally:
                self.ready_at[host] = time.monotonic() + delay
            if response.status not in BUSY:
                return response
            response.close()
            wait = retry_after(response.headers.get("Retry-After"))
            wait = self._backoff(attempt) if wait is None else wait
            if last or wait > self.options.max_wait:
                raise NotNow(f"HTTP {response.status}, retry after {wait:.0f} s")
            time.sleep(wait)
        raise AssertionError("unreachable")

    def rules(self, url: str) -> fetch_robots.Rules:
        """The robots rules of the URL's origin, read once per run."""
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self.robots:
            found = self.robots[origin] = self._read_rules(origin + "/robots.txt")
            # The robots request was a request: Crawl-delay counts from it.
            extra = max(0.0, found.crawl_delay - self.options.delay)
            self.ready_at[parts.netloc] = self.ready_at.get(parts.netloc, 0) + extra
        return self.robots[origin]

    def _read_rules(self, url: str) -> fetch_robots.Rules:
        for _ in range(REDIRECTS + 1):
            response = self._get(url, {}, self.options.delay)
            with response:
                if response.status in MOVED:
                    url = _target(url, response.headers.get("Location"))
                    continue
                if 200 <= response.status < 300:
                    return self._parse_rules(response)
                # No file means no rules; a refusal or a broken server means no access.
                if 400 <= response.status < 500 and response.status not in (401, 403):
                    return fetch_robots.ALLOW_ALL
                return fetch_robots.DENY_ALL
        return fetch_robots.ALLOW_ALL

    def _parse_rules(self, response: http.client.HTTPResponse) -> fetch_robots.Rules:
        """Rules of a 2xx answer; a broken or cut off one allows nothing on its host."""
        try:
            body = response.read(ROBOTS_BYTES)
        except (OSError, ValueError, http.client.HTTPException):
            return fetch_robots.DENY_ALL
        length = response.headers.get("Content-Length", "")
        if length.isdecimal() and len(body) < min(int(length), ROBOTS_BYTES):
            return fetch_robots.DENY_ALL
        return fetch_robots.parse(body.decode("utf-8-sig", "replace"), self.options.agent)

    def _save(self, response: http.client.HTTPResponse, entry: Entry, asked: bool) -> str:
        """Stream a 200 or 206 body into the partial file; whole, it becomes the cached body."""
        limit = self.options.max_bytes
        length = response.headers.get("Content-Length", "")
        if response.status == 206:
            if not asked:
                raise FetchError("server sent a part although the whole was asked for")
            have = entry.part.stat().st_size
            try:
                end, total = _span(response.headers, have)
            except Incomplete:
                entry.drop_part()
                raise
        else:
            if response.headers.get("Content-Encoding", "identity") != "identity":
                raise FetchError("server sent compressed content although asked not to")
            entry.drop_part()
            entry.start_part(
                response.headers.get("ETag", ""), response.headers.get("Last-Modified", "")
            )
            have = 0
            end = total = int(length) if length.isdecimal() else None
        size = have
        if (total or 0) <= limit:
            try:
                with entry.part.open("ab") as handle:
                    while size <= limit and (chunk := response.read(CHUNK)):
                        handle.write(chunk)
                        size += len(chunk)
            except (OSError, ValueError, http.client.HTTPException) as error:
                raise Incomplete(f"transfer broke off: {type(error).__name__}") from error
        if max(size, total or 0) > limit:
            entry.drop_part()
            raise FetchError(f"larger than --max-bytes {limit}")
        if end is not None and size > end:
            entry.drop_part()
            raise Incomplete("server sent more than it announced")
        if total is not None and size < total:
            raise Incomplete(f"got {size} of {total} bytes; run again to resume")
        entry.finish()
        return "resumed" if have else "fetched"

    def _hop(self, url: str) -> tuple[str, str, Path | None]:
        """(state, next URL or this one, cached body) for one URL."""
        rules = self.rules(url)
        parts = urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        if not rules.allowed(path):
            raise FetchError("robots.txt disallows it or could not be served")
        if rules.crawl_delay > self.options.max_wait:
            raise NotNow(f"robots.txt asks {rules.crawl_delay:g} s between requests")
        entry = Entry(self.options.cache, url)
        delay = max(self.options.delay, rules.crawl_delay)
        for attempt in range(self.options.retries + 1):
            conditions = entry.conditions()
            response = self._get(url, conditions, delay)
            with response:
                if response.status in MOVED:
                    return "moved", _target(url, response.headers.get("Location")), None
                if response.status == 304 and entry.body.is_file():
                    if entry.body.stat().st_size > self.options.max_bytes:
                        raise FetchError(f"larger than --max-bytes {self.options.max_bytes}")
                    return "not modified", url, entry.body
                if response.status == 416:
                    entry.drop_part()
                    continue
                if response.status not in (200, 206):
                    raise FetchError(f"HTTP {response.status}")
                try:
                    state = self._save(response, entry, "Range" in conditions)
                    return state, url, entry.body
                except Incomplete:
                    if attempt == self.options.retries:
                        raise
        raise FetchError("range not satisfiable")

    def fetch(self, url: str) -> tuple[str, Path]:
        """(`fetched` | `resumed` | `not modified`, path of the cached body); FetchError."""
        url = fetch_net.normalize(url)
        for _ in range(REDIRECTS + 1):
            state, url, body = self._hop(url)
            if body:
                return state, body
        raise FetchError(f"more than {REDIRECTS} redirects")
