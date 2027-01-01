"""Shared plumbing of the docker: and dev: tools: config, discovery, bounded console output.

Usage: import dev_common
"""

import shlex
import sys
from collections.abc import Callable, Iterable
from pathlib import Path

from project_root import RootError, config_table, git_files, repo_top, search

MAX_LINES = 20
MAX_BYTES = 1024
LINE_CHARS = 200


class UsageError(ValueError):
    """A missing or invalid input; exit code 2."""


def console() -> None:
    """A piped Windows console has a narrow code page; force UTF-8 so no character can crash."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def clean(line: str) -> str:
    """One console-safe line: no control or terminal escape bytes, no lone surrogates."""
    text = "".join(c if c.isprintable() or c == "\t" else " " for c in str(line))
    return text.encode("utf-8", "replace").decode("utf-8")


def _size(lines: list[str]) -> int:
    return sum(len(line.encode("utf-8")) + 1 for line in lines)


def bounded(lines: list[str], keep: str = "head") -> list[str]:
    """At most 20 lines and 1 KB; the last line (the verdict) always survives."""
    shown = [clean(line)[:LINE_CHARS] for line in lines]
    if len(shown) <= MAX_LINES and _size(shown) <= MAX_BYTES:
        return shown
    body, last = shown[:-1], shown[-1]
    ordered = body[::-1] if keep == "tail" else body
    picked: list[str] = []
    for line in ordered:
        marker = f"... {len(body) - len(picked) - 1} more lines (--report FILE)"
        trial = [*picked, line, marker, last]
        if len(trial) > MAX_LINES or _size(trial) > MAX_BYTES:
            break
        picked.append(line)
    marker = f"... {len(body) - len(picked)} more lines (--report FILE)"
    if keep == "tail":
        return [marker, *picked[::-1], last]
    return [*picked, marker, last]


def emit(lines: list[str], report: str | None = None, *, keep: str = "head") -> None:
    """Print a bounded receipt; with a report path, write every line there."""
    if report:
        target = Path(report)
        target.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(f"{clean(line)}\n" for line in lines)
        target.write_text(text, encoding="utf-8", newline="\n")
    if lines:
        print("\n".join(bounded(lines, keep)))


def section(cwd: Path, *names: str) -> dict:
    """A nested table of `crepidoma.toml`, such as [dev.smoke]; empty when missing."""
    table: object = config_table(cwd, names[0])
    for name in names[1:]:
        table = table.get(name, {})
        if not isinstance(table, dict):
            raise UsageError(f"[{'.'.join(names)}] in crepidoma.toml must be a table")
    return table


def words(value: object) -> list[str]:
    """A command or list given as one string or as a TOML array."""
    if value is None:
        return []
    if isinstance(value, str):
        try:
            return shlex.split(value)
        except ValueError as error:
            raise UsageError(f"cannot split a quoted value: {error}") from error
    if isinstance(value, list):
        return [str(item) for item in value]
    raise UsageError("expected a string or an array in crepidoma.toml")


def locate_dir(
    cwd: Path,
    names: tuple[str, ...],
    flag: str,
    list_files: Callable[[Path, Iterable[str]], list[str]] = git_files,
) -> Path:
    """The one folder holding one of the file names: nearest at or above cwd, else in the repo."""
    top = repo_top(cwd)
    found = search(top, cwd.resolve(), names, list_files)
    if len(found) == 1:
        return found[0]
    if found:
        listed = ", ".join(folder.relative_to(top).as_posix() for folder in found[:8])
        raise UsageError(f"{names[0]} in {len(found)} folders ({listed}); pass {flag}")
    raise UsageError(f"no {' or '.join(names)} found; pass {flag}")


def given_file(value: str, base: Path, source: str) -> Path:
    path = (base / value).resolve()
    if not path.is_file():
        raise UsageError(f"{source}: no file {value}")
    return path


def run_main(body: Callable[[], int]) -> int:
    """Run a tool body with a safe console; usage problems become exit 2."""
    console()
    try:
        return body()
    except (UsageError, RootError) as error:
        print(clean(str(error)), file=sys.stderr)
        return 2
    except SystemExit as stop:
        return stop.code if isinstance(stop.code, int) else 2
    except OSError as error:
        print(clean(f"{type(error).__name__}: {error}"), file=sys.stderr)
        return 1
