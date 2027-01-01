"""Check the routes of a running stack: status, content type, text and page assets.

Usage: dev_smoke.py --base URL --route "/path [status=200] [type=json] [text=OK] [assets=true]"
       [--route ...] [--wait SECONDS] [--insecure] [--report FILE]
Only GET requests. Exit 0 all passed, 1 a check failed, 2 usage or no routes.
Config: table `[dev.smoke]`: base, and its `routes` tables: path, status, type, text, assets.
"""

import argparse
import re
import shlex
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import dev_assets
import dev_common as common
import dev_http
from dev_common import UsageError

KEYS = ("path", "status", "type", "text", "assets")
TRUE = ("true", "yes", "on", "1")
FALSE = ("false", "no", "off", "0")


@dataclass
class Route:
    path: str
    status: int = 200
    type: str = ""
    text: str = ""
    assets: bool = False


def flag(value: object, name: str) -> bool:
    text = str(value).strip().lower()
    if text not in TRUE + FALSE:
        raise UsageError(f"{name} takes {'/'.join(TRUE)} or {'/'.join(FALSE)}, not {value!r}")
    return text in TRUE


def route_from(values: dict) -> Route:
    unknown = sorted(set(values) - set(KEYS))
    if unknown:
        raise UsageError(f"unknown route key {unknown[0]!r}; use {', '.join(KEYS)}")
    path = str(values.get("path", ""))
    if not path.startswith("/") or path.startswith("//") or any(c.isspace() for c in path):
        raise UsageError(f"a route path starts with one / and has no spaces: {path!r}")
    try:
        status = int(values.get("status", 200))
    except (TypeError, ValueError) as error:
        raise UsageError(f"route {path}: status must be a number") from error
    assets = flag(values.get("assets", False), f"route {path}: assets")
    kind, text = str(values.get("type", "")), str(values.get("text", ""))
    return Route(path, status, kind, text, assets)


def parse_route(spec: str) -> Route:
    """`/path key=value ...`, quoted like a shell command."""
    parts = common.words(spec)
    if not parts:
        raise UsageError("--route is empty")
    path = parts[0]
    if re.match(r"[A-Za-z]:", path):  # Git Bash turns a leading / into a drive path
        raise UsageError(
            "the shell rewrote the route path; drop its leading / or set MSYS_NO_PATHCONV=1"
        )
    if not path.startswith("/") and "://" not in path:
        path = f"/{path}"
    values = {"path": path}
    for part in parts[1:]:
        key, sep, value = part.partition("=")
        if not sep or key == "path":
            raise UsageError(f"--route: expected key=value, got {shlex.quote(part)}")
        values[key] = value
    return route_from(values)


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    top.add_argument("--base", help="URL of the running stack")
    top.add_argument("--route", action="append", default=[], help="repeatable; replaces config")
    top.add_argument("--wait", type=float, default=0, help="seconds for the first route")
    top.add_argument("--timeout", type=float, default=10, help="seconds per request")
    top.add_argument("--insecure", action="store_true", help="skip certificate checks")
    top.add_argument("--report", help="write every line here")
    return top


def problem(route: Route, reply: dev_http.Response) -> str:
    if reply.status != route.status:
        why = f" ({reply.error})" if reply.status and reply.error else ""
        return f"{reply.status or reply.error}, expected {route.status}{why}"
    if route.type and route.type.lower() not in reply.content_type.lower():
        return f"content type {reply.content_type or 'none'}, expected {route.type}"
    if route.text and route.text not in reply.body.decode("utf-8", "replace"):
        cut = f" ({dev_http.cut_note()})" if reply.truncated else ""
        return f"text not found: {route.text}{cut}"
    return ""


class Smoke:
    def __init__(self, base: str, args, fetch: Callable):
        self.base, self.args, self.fetch = base, args, fetch
        self.passed: list[str] = []
        self.failed: list[str] = []
        self.skipped: list[str] = []

    def get(self, url: str, status: int) -> dev_http.Response:
        follow = not 300 <= status < 400
        options = {"timeout": self.args.timeout, "insecure": self.args.insecure}
        try:
            return self.fetch(url, follow=follow, **options)
        except UsageError as error:  # a page may link to a URL that cannot be requested
            return dev_http.Response(0, error=str(error))

    def add(self, name: str, wrong: str) -> None:
        if wrong:
            self.failed.append(f"FAIL {name}: {wrong}")
        else:
            self.passed.append(f"ok   {name}")

    def route(self, route: Route) -> None:
        url = self.base + route.path
        reply = self.get(url, route.status)
        self.add(route.path, problem(route, reply))
        if not route.assets or reply.status != route.status:
            return
        if reply.truncated:
            self.add(f"{route.path} assets", f"page {dev_http.cut_note()}; later assets not seen")
        self.assets(route, reply.url or url, reply.body.decode("utf-8", "replace"))

    def assets(self, route: Route, page: str, text: str) -> None:
        """Assets resolve against the final URL; other hosts are listed, never requested."""
        host = urlsplit(self.base).hostname or ""
        links, elsewhere = dev_assets.asset_urls(page, text, host)
        self.skipped += [f"skip {link}: other host, not checked" for link in elsewhere]
        if not links:
            other = f" ({len(elsewhere)} on other hosts)" if elsewhere else ""
            wrong = "no asset on the given host" if elsewhere else "no asset referenced in the page"
            self.add(f"{route.path} assets", wrong + other)
        for link in links:
            name = f"asset {urlsplit(link).path}"
            self.add(name, dev_assets.wrong_asset(link, self.get(link, 200)))

    def receipt(self) -> list[str]:
        total = len(self.passed) + len(self.failed)
        skipped = len(self.skipped)
        note = f", {skipped} on other hosts not checked" if skipped else ""
        if self.failed:
            verdict = f"FAIL ({len(self.failed)} of {total} failed{note})"
        else:
            verdict = f"PASS ({total} checks{note})"
        return [*self.failed, *self.skipped, *self.passed, f"smoke: {verdict}"]


def wait_ready(smoke: Smoke, route: Route, sleep, clock) -> str:
    """Empty once the route answers as expected, else what it last answered."""
    deadline = clock() + smoke.args.wait
    while True:
        wrong = problem(route, smoke.get(smoke.base + route.path, route.status))
        if not wrong or clock() >= deadline:
            return wrong
        sleep(2)


def configured_routes(config: dict) -> list[Route]:
    entries = config.get("routes", [])
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise UsageError(
            "[[dev.smoke.routes]] must be a list of tables, each with a path"  # scrub:allow TOML
        )
    return [route_from(entry) for entry in entries]


def run(args, fetch: Callable, sleep, clock) -> int:
    config = common.section(Path.cwd(), "dev", "smoke")
    base = args.base or config.get("base")
    if not base:
        raise UsageError("pass --base URL or set [dev.smoke] base")
    base = dev_http.check_url(str(base), "--base").rstrip("/")
    routes = [parse_route(spec) for spec in args.route]
    routes = routes or configured_routes(config)
    if not routes:
        raise UsageError("no routes, so nothing would be checked: pass --route or set [dev.smoke]")
    smoke = Smoke(base, args, fetch)
    if args.wait > 0:
        wrong = wait_ready(smoke, routes[0], sleep, clock)
        if wrong:
            last = f"smoke: FAIL, {routes[0].path} not ready after {args.wait:.0f}s ({wrong})"
            common.emit([last], args.report)
            return 1
    for route in routes:
        smoke.route(route)
    common.emit(smoke.receipt(), args.report)
    return 1 if smoke.failed else 0


def main(
    argv: list[str] | None = None,
    *,
    fetch: Callable = dev_http.fetch,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    return common.run_main(lambda: run(parser().parse_args(argv), fetch, sleep, clock))


if __name__ == "__main__":
    sys.exit(main())
