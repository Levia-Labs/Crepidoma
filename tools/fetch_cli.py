"""Download pages or files politely: one with `get`, a list with `many`.

Usage: fetch_cli.py get URL -o FILE | fetch_cli.py many [URL ...] [--list F] --dir DIR
       [--delay S] [--max-bytes N] [--retries N] [--max-wait S] [--user-agent A] [--cache DIR]
       [--allow-private] [--report F]
Exit: 0 all saved, 1 a URL failed or was refused, 2 usage, 3 only "come back later" failures.
"""

import argparse
import hashlib
import http.client
import shutil
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

import fetch_cache
import fetch_net
from fetch_client import AGENT, Client, NotNow, Options

SHOWN = 18


def file_name(url: str) -> str:
    """A file name for a URL: hash first, so never hidden, reserved or shared by two URLs."""
    try:
        path = unquote(urlsplit(url).path)
    except ValueError:
        path = ""  # `download` reports the URL; the name is never used
    tail = path.replace("\\", "/").rstrip("/").rpartition("/")[2]
    clean = "".join(char if char.isalnum() or char in "._-" else "_" for char in tail)
    clean = clean.strip("._") or "index"
    digest = hashlib.sha256(url.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    stem, dot, suffix = clean.rpartition(".")
    if dot and len(suffix) <= 8:
        clean = f"{stem[:20]}.{suffix}"
    return f"{digest}-{clean[:28]}"


def _store(body: Path, target: Path) -> int:
    """Copy into place in one step, so a broken copy never looks like a download."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as handle:
        draft = Path(handle.name)
    shutil.copyfile(body, draft)
    draft.replace(target)
    return target.stat().st_size


def download(client: Client, url: str, target: Path) -> tuple[str, str]:
    """(`ok` | `failed` | `later`, receipt line)."""
    try:
        problem = fetch_net.url_problem(url)
        if problem:
            return "failed", f"{url!r}: {problem}"
        state, body = client.fetch(url)
        size = _store(body, target)
    except NotNow as error:
        return "later", f"{url}: {error}"
    except (fetch_net.FetchError, OSError, ValueError, http.client.HTTPException) as error:
        return "failed", f"{url}: {error}"
    return "ok", f"{url} -> {target} ({size} bytes, {state})"


def parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    shared.add_argument("--max-bytes", type=int, default=Options.max_bytes)
    shared.add_argument("--retries", type=int, default=2)
    shared.add_argument("--max-wait", type=float, default=120, help="longest wait in s")
    shared.add_argument("--timeout", type=float, default=30)
    shared.add_argument("--user-agent", default=AGENT)
    shared.add_argument("--cache", help=f"cache folder; else {fetch_cache.ENV}, else per user")
    shared.add_argument("--allow-private", action="store_true", help="private and local hosts")
    shared.add_argument("--report", help="write every line to this file")
    result = argparse.ArgumentParser(prog="fetch", description="Download politely.")
    commands = result.add_subparsers(dest="command", required=True)
    one = commands.add_parser("get", parents=[shared])
    one.add_argument("url")
    one.add_argument("-o", "--output", required=True, help="file to write")
    many = commands.add_parser("many", parents=[shared])
    many.add_argument("urls", nargs="*")
    many.add_argument("--list", help="file with one URL per line, # starts a comment line")
    many.add_argument("--dir", required=True, help="folder to write into")
    return result


def wanted(args: argparse.Namespace) -> list[tuple[str, Path]]:
    """(URL, target) pairs; ValueError on usage errors."""
    if args.command == "get":
        problem = fetch_net.url_problem(args.url)
        if problem:
            raise ValueError(problem)
        return [(args.url, Path(args.output))]
    urls = list(args.urls)
    if args.list:
        lines = Path(args.list).read_text(encoding="utf-8-sig").split("\n")
        urls += [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    if not urls:
        raise ValueError("no URLs; give them as arguments or with --list")
    return [(url, Path(args.dir) / file_name(url)) for url in dict.fromkeys(urls)]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser().parse_args(argv)
    try:
        jobs = wanted(args)
        cache = fetch_cache.prepare(fetch_cache.cache_dir(args.cache))
    except (ValueError, OSError) as error:
        print(f"fetch: {error}", file=sys.stderr)
        return 2
    names = [name for name in Options.__dataclass_fields__ if name in args and name != "cache"]
    options = Options(cache, args.user_agent, **{name: getattr(args, name) for name in names})
    client = Client(options)
    rows = [download(client, url, target) for url, target in jobs]
    rows.sort(key=lambda row: row[0] == "ok")
    for _, line in rows[:SHOWN]:
        print(line)
    if len(rows) > SHOWN:
        print(f"... {len(rows) - SHOWN} more (--report FILE)")
    counts = {state: sum(row[0] == state for row in rows) for state in ("ok", "failed", "later")}
    if args.report:
        Path(args.report).write_text(
            "".join(f"{line}\n" for _, line in rows), encoding="utf-8", errors="backslashreplace"
        )
    print(
        f"fetch:{args.command}: ok {counts['ok']}, failed {counts['failed']}, "
        f"later {counts['later']}"
    )
    if counts["failed"]:
        return 1
    return 3 if counts["later"] else 0


if __name__ == "__main__":
    sys.exit(main())
