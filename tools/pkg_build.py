"""Build a wheel and sdist or an npm tarball, list them and refuse files that should not ship.

Usage: pkg_build.py {python,npm} [--project DIR] [--out DIR] | check ARCHIVE...
       [--deny GLOB]... [--allow GLOB]... [--max-bytes N] [--report FILE]
       [--uv PATH] [--offline] [--npm PATH] [--ignore-scripts]
Keys in `[pkg]` of crepidoma.toml: deny, allow, max_bytes. Nothing is published; packages reach
`--out` only when every file in them may ship.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pkg_archive
import pkg_check
from path_guard import checked
from project_root import config_table, find_root

SHOWN, WIDTH, BUDGET = 16, 110, 900


def rules(args: argparse.Namespace) -> dict:
    table = config_table(Path.cwd(), "pkg")
    limit = args.max_bytes or table.get("max_bytes", pkg_check.MAX_BYTES)
    patterns = {}
    for key, given in (("deny", args.deny), ("allow", args.allow)):
        configured = table.get(key, [])
        if not isinstance(configured, list):
            raise ValueError(f"{key} under [pkg] must be a list of globs")
        patterns[key] = [*map(str, configured), *given]
    if not isinstance(limit, int) or limit < 1:
        raise ValueError("--max-bytes / max_bytes must be a positive number of bytes")
    return {**patterns, "max_bytes": limit}


def build(args, out: Path, run) -> tuple[list[Path], list[str]]:
    """Build into `out`; return the packages, or the reason there are none."""
    root = find_root("python" if args.kind == "python" else "node", Path.cwd(), args.project)
    if args.kind == "python":
        tool = args.uv or os.environ.get("UV") or shutil.which("uv")
        command = [tool, "build", "--out-dir", str(out), *["--offline"] * args.offline]
        expected = ("*.whl", "*.tar.gz")
    else:
        tool = args.npm or os.environ.get("NPM") or shutil.which("npm")
        command = [tool, "pack", "--pack-destination", str(out)]
        command += ["--ignore-scripts"] * args.ignore_scripts
        expected = ("*.tgz",)
    if not tool:
        name = "uv" if args.kind == "python" else "npm"
        raise ValueError(f"{name} not found; pass --{name} PATH or set {name.upper()}")
    options = {"capture_output": True, "encoding": "utf-8", "errors": "replace", "check": False}
    done = run(command, cwd=root, **options)
    packages = [path for pattern in expected for path in sorted(out.glob(pattern))]
    if done.returncode or len(packages) != len(expected):
        tail = (done.stderr or done.stdout).strip().splitlines()[-6:]
        return [], [f"expected {' and '.join(expected)}", *tail]
    return packages, []


def listed_files(package: Path) -> list[str]:
    """The `files` entries of a packed package.json."""
    if not package.name.endswith(".tgz"):
        return []
    raw = pkg_archive.read_file(package, "package/package.json")  # scrub:allow npm tarball layout
    manifest = json.loads(raw.decode("utf-8-sig")) if raw else {}
    entries = manifest.get("files") if isinstance(manifest, dict) else None
    return [str(entry) for entry in entries] if isinstance(entries, list) else []


def inspect(packages: list[Path], limits: dict) -> tuple[str, list[str], list[str], bool]:
    """Head, refused files and package problems, listing, and whether the check failed."""
    refused, problems, listing, total, empty = [], [], [], 0, not packages
    for package in packages:
        files, closed = pkg_archive.members(package)
        names = [name for name, _ in files]
        total += len(files)
        empty = empty or not files
        size = sum(size for _, size in files)
        listing.append(f"{package.name}: {len(files)} files, {size} bytes")
        listing += [f"  {name} ({size})" for name, size in files]
        found = pkg_check.findings(files, **limits)
        found += [
            f"{name} (cannot be opened: {why})"
            for name, why in closed
            if not pkg_check.allowed(name, limits["allow"])
        ]
        refused += [f"{package.name}: {line}" for line in found]
        if pkg_check.metadata_only(package.name, names):
            problems.append(f"{package.name}: only metadata, no package content")
        problems += [
            f"{package.name}: files entry {entry!r} matches no packaged file"
            for entry in pkg_check.unmatched(listed_files(package), names)
        ]
    head = f"{len(packages)} packages, {total} files, {len(refused)} should not ship"
    if problems:
        head += f", {len(problems)} package problems"
    if empty:
        head += " (an empty package checks nothing)"
    return head, [*problems, *refused], listing, bool(refused or problems or empty)


def receipt(head: str, lines: list[str]) -> str:
    shown, size = [head], len(head.encode("utf-8", "replace"))
    for line in lines[:SHOWN]:
        text = "".join(c if c.isprintable() else "?" for c in line)
        text = "  " + (text if len(text) <= WIDTH else "~" + text[-WIDTH:])
        size += len(text.encode("utf-8", "replace")) + 1
        if size > BUDGET:
            break
        shown.append(text)
    if len(lines) >= len(shown):
        shown.append(f"  ... {len(lines) - len(shown) + 1} more (--report FILE)")
    return "\n".join(shown)


def main(argv: list[str] | None = None, run=subprocess.run) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("kind", choices=("python", "npm", "check"))
    parser.add_argument("archives", nargs="*")
    for flag in ("--project", "--out", "--report", "--uv", "--npm"):
        parser.add_argument(flag)
    parser.add_argument("--deny", action="append", default=[])
    parser.add_argument("--allow", action="append", default=[])
    parser.add_argument("--max-bytes", type=int)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--ignore-scripts", action="store_true")
    args = parser.parse_args(argv)
    try:
        limits = rules(args)
        if (args.kind == "check") != bool(args.archives):
            raise ValueError("`check` takes archives; `python` and `npm` take none")
        out = checked(Path(args.out)) if args.out else None
        report = checked(Path(args.report)) if args.report else None
        with tempfile.TemporaryDirectory(prefix="crepidoma-pkg-") as scratch:
            if args.kind == "check":
                packages, errors = [Path(name) for name in args.archives], []
            else:
                packages, errors = build(args, Path(scratch), run)
            if errors:
                head, refused, listing, failed = "build failed", errors, [], True
            else:
                head, refused, listing, failed = inspect(packages, limits)
            if out and args.kind != "check" and not failed:
                out.mkdir(parents=True, exist_ok=True)
                for package in packages:
                    shutil.copy2(package, out / package.name)
    except (ValueError, OSError) as error:
        print(f"pkg: {error}", file=sys.stderr)
        return 2
    if report:
        text = "\n".join([head, *refused, *listing])
        report.write_text(text + "\n", encoding="utf-8", errors="replace", newline="\n")
    print(receipt(f"pkg: {head}", [*refused, *listing]))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
