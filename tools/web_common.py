"""Shared by the web and i18n tools: `crepidoma.toml` settings and bounded receipts.

Usage: from web_common import emit, load_json, setting, path_setting
"""

import json
import sys
from pathlib import Path

from project_root import config_table, repo_top

MAX_LINES = 20
MAX_BYTES = 1024


def unique(pairs: list[tuple[str, object]]) -> dict:
    found: dict = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"duplicate key {key!r}")
        found[key] = value
    return found


def load_json(text: str) -> object:
    """json.loads that refuses a repeated key instead of keeping the last one."""
    return json.loads(text, object_pairs_hook=unique)


def setting(given: object, table: str, key: str, cwd: Path | None = None) -> object:
    """The command-line value, else the key of the consumer's table, else None."""
    if given not in (None, [], ""):
        return given
    return config_table(cwd or Path.cwd(), table).get(key)


def path_setting(given: str | None, table: str, key: str, cwd: Path | None = None) -> Path | None:
    """An argument is relative to the working directory, a configured path to the repo root."""
    here = cwd or Path.cwd()
    if given:
        return here / given
    value = config_table(here, table).get(key)
    return repo_top(here) / str(value) if value else None


def bounded(lines: list[str], max_lines: int = MAX_LINES, max_bytes: int = MAX_BYTES) -> list[str]:
    """The leading lines that fit the limits, closed by a count of what was left out."""
    size = sum(len(line.encode()) + 1 for line in lines)
    if len(lines) <= max_lines and size <= max_bytes:
        return lines
    kept: list[str] = []
    used = 64  # room for the closing line
    for line in lines[: max_lines - 1]:
        used += len(line.encode()) + 1
        if used > max_bytes:
            break
        kept.append(line)
    return [*kept, f"... {len(lines) - len(kept)} more lines (--report FILE)"]


def emit(lines: list[str], report: str | None = None) -> None:
    """Print a bounded receipt; --report gets every line."""
    if reconfigure := getattr(sys.stdout, "reconfigure", None):
        reconfigure(encoding="utf-8")  # a Windows console code page cannot print every line
    if report:
        Path(report).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    for line in bounded(lines):
        print(line)
