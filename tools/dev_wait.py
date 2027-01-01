"""Block until a log line appears or a URL answers with a status, within a limit.

Usage: dev_wait.py --file LOG (--until REGEX | --quiet SECONDS) [--timeout 120]
       dev_wait.py --url URL [--status 200] [--until REGEX] [--timeout 120]
Prints one header `<state> ...` and, for a file, its last lines, at most 20 lines and 1 KB.
Exit 0 done, 2 usage, 3 timeout.
"""

import argparse
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path

import dev_common as common
import dev_http
from dev_common import UsageError


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    source = top.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", help="log file; it may not exist yet")
    source.add_argument("--url")
    top.add_argument("--until", help="regular expression for a log line or the response body")
    top.add_argument("--quiet", type=float, help="without --until: done when it stops growing")
    top.add_argument("--status", type=int, default=200)
    top.add_argument("--timeout", type=float, default=120)
    top.add_argument("--tail", type=int, default=15)
    top.add_argument("--insecure", action="store_true", help="skip certificate checks")
    return top


def render(header: list[str], tail: list[str]) -> str:
    """The header lines and as many of the last lines as fit the receipt."""
    head = [common.clean(line)[: common.LINE_CHARS] for line in header]
    rest = [common.clean(line)[: common.LINE_CHARS] for line in tail]
    while rest and (
        len(head) + len(rest) > common.MAX_LINES
        or len("\n".join(head + rest).encode("utf-8")) >= common.MAX_BYTES
    ):
        rest.pop(0)
    return "\n".join(head + rest)


def wait_file(args, pattern, sleep, clock) -> tuple[int, str]:
    """A file that only went quiet is not a match when a pattern was asked for."""
    path, start = Path(args.file), clock()
    size, changed, text, match, state = -1, start, "", None, "timeout"
    while True:
        now = clock()
        current = path.stat().st_size if path.is_file() else 0
        if current != size:
            size, changed = current, now
            text = path.read_bytes().decode("utf-8", "replace") if current else ""
            if pattern:
                match = next((ln for ln in text.splitlines() if pattern.search(ln)), None)
        if match is not None:
            state = "matched"
        elif not pattern and size > 0 and now - changed >= args.quiet:
            state = "quiet"
        if state != "timeout" or now - start >= args.timeout:
            break
        sleep(0.2)
    lines = text.splitlines()
    header = [f"{state} {len(lines)} lines {max(size, 0)} B {int(now - start)}s"]
    header += [f"match: {match}"] if match is not None else []
    tail = lines[-args.tail :] if args.tail > 0 else []
    return (3 if state == "timeout" else 0), render(header, tail)


def wait_url(args, pattern, fetch: Callable, sleep, clock) -> tuple[int, str]:
    url = dev_http.check_url(args.url)
    start = clock()
    follow = not 300 <= args.status < 400
    while True:
        limit = min(10.0, max(1.0, args.timeout - (clock() - start)))
        reply = fetch(url, timeout=limit, insecure=args.insecure, follow=follow)
        body = reply.body.decode("utf-8", "replace")
        spent = int(clock() - start)
        if reply.status == args.status and (not pattern or pattern.search(body)):
            return 0, render([f"matched {url.partition('?')[0]} {reply.status} {spent}s"], [])
        if spent >= args.timeout:
            break
        sleep(2)
    last = reply.status or reply.error
    found = ", pattern not in body" if reply.status == args.status else ""
    found += f" ({dev_http.cut_note()})" if found and reply.truncated else ""
    return 3, render([f"timeout {url.partition('?')[0]} last {last}{found} {spent}s"], [])


def main(
    argv: list[str] | None = None,
    *,
    fetch: Callable = dev_http.fetch,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    def body() -> int:
        args = parser().parse_args(argv)
        try:
            pattern = re.compile(args.until) if args.until else None
        except re.error as error:
            raise UsageError(f"--until is not a regular expression: {error}") from error
        if args.file:
            if pattern is None and args.quiet is None:
                raise UsageError("pass --until REGEX, or --quiet SECONDS to wait for silence")
            code, out = wait_file(args, pattern, sleep, clock)
        else:
            code, out = wait_url(args, pattern, fetch, sleep, clock)
        print(out)
        return code

    return common.run_main(body)


if __name__ == "__main__":
    sys.exit(main())
