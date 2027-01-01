"""Shared pieces of the store tools: safe output, usage errors, config, folder walk, private cache.

Usage: from store_common import Parser, StoreError, emit, guarded, section, walk
"""

import argparse
import os
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from project_root import CONFIG, RootError, config_table, repo_top

LINES = 20
BYTES = 1024
_hidden: set[str] = set()


def hide(value: str) -> None:
    """Mask this value, in any letter case, in all output until the running tool ends."""
    if value:
        _hidden.add(value)


def masked(text: str) -> str:
    for value in sorted(_hidden, key=len, reverse=True):
        text = re.sub(re.escape(value), "***", text, flags=re.IGNORECASE)
    return text


class StoreError(ValueError):
    """A missing or malformed input. Exit code 2."""


class Parser(argparse.ArgumentParser):
    """Argparse that never echoes an unknown argument: it may be a password typed by mistake."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message):
        if message.startswith("unrecognized"):
            message = "unknown argument(s)"
        if "ignored explicit argument" in message:
            message = message.split(" ignored")[0] + " takes no value"
        raise StoreError(f"{message}; see --help")

    def parse(self, argv):
        known, unknown = self.parse_known_args(argv)
        if unknown:
            raise StoreError(
                f"{len(unknown)} unknown argument(s), not echoed; see --help. "
                "Passwords and guard codes are never accepted."
            )
        return known


def say(text: str, stream=None) -> None:
    """Print one line on any console: what its encoding lacks is shown as an escape."""
    stream = stream or sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    text = masked(text).encode(encoding, "backslashreplace").decode(encoding, "replace")
    print(text, file=stream)


def emit(details: list[str], verdict: str, report: str | None = None) -> None:
    """At most 20 lines or 1 KB of details, then the verdict; --report gets every line."""
    if report:
        text = masked("\n".join([*details, verdict]) + "\n")
        Path(report).write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")
    used = len(verdict)
    for shown, line in enumerate(details):
        used += len(line) + 1
        if shown >= LINES - 2 or used > BYTES - 60:
            say(f"... {len(details) - shown} more line(s); see --report FILE")
            break
        say(line)
    say(verdict)


def guarded(body: Callable[[], int]) -> int:
    """Run a tool body; input errors exit 2 and file errors exit 1, each as one line."""
    try:
        return body()
    except (StoreError, RootError) as error:
        say(f"error: {error}", sys.stderr)
        return 2
    except OSError as error:
        say(f"error: {error}", sys.stderr)
        return 1
    finally:
        _hidden.clear()


def section(cwd: Path, name: str) -> dict:
    """The [store.<name>] table of crepidoma.toml; empty when absent."""
    table = config_table(cwd, "store").get(name, {})
    if not isinstance(table, dict):
        raise StoreError(f"[store.{name}] in {CONFIG} must be a table")
    return table


def located(cwd: Path, given: str | None, configured: object) -> Path | None:
    """An argument is relative to the working folder, a config value to the repo top."""
    if given:
        return (cwd / given).resolve()
    if configured:
        return (repo_top(cwd) / str(configured)).resolve()
    return None


def walk(folder: Path) -> tuple[list[str], list[str], list[str]]:
    """Every file, folder and link below folder as sorted posix paths; links are not followed."""
    files: list[str] = []
    folders: list[str] = []
    links: list[str] = []

    def visit(current: Path, prefix: str) -> None:
        with os.scandir(current) as entries:
            for entry in entries:
                path = Path(entry.path)
                name = prefix + entry.name
                if path.is_symlink() or path.is_junction():
                    links.append(name)
                elif entry.is_dir():
                    folders.append(name)
                    visit(path, name + "/")
                else:
                    files.append(name)

    visit(folder, "")
    return sorted(files), sorted(folders), sorted(links)


def size_text(count: int) -> str:
    """Bytes as a short decimal size."""
    for unit, scale in (("GB", 10**9), ("MB", 10**6), ("kB", 10**3)):
        if count >= scale:
            return f"{count / scale:.1f} {unit}"
    return f"{count} B"


def cache_dir(env: Mapping[str, str]) -> Path:
    """A per-user folder for generated build files, mode 0700, never a shared temp folder."""
    base = env.get("XDG_CACHE_HOME") or (env.get("LOCALAPPDATA") if os.name == "nt" else None)
    if base and not Path(base).is_absolute():
        base = None  # XDG ignores a relative value; files would land in the working folder
    if not base and sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Caches")  # scrub:allow macOS cache folder
    folder = (
        Path(base or Path.home() / ".cache") / "crepidoma" / "store"  # scrub:allow own cache folder
    )
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        if folder.is_symlink() or folder.stat().st_uid != os.getuid():
            raise StoreError(f"cache folder {folder} is a link or belongs to another user")
        folder.chmod(0o700)
    return folder
