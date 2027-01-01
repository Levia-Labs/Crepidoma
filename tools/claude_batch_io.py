"""Inputs, prompt rendering and the result file of claude:batch.

Usage: from claude_batch_io import read_inputs, render, item_id, Results
"""

import hashlib
import json
import re
import sys
from pathlib import Path

PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


class UsageError(ValueError):
    """Exit code 2."""


def read_inputs(source: str) -> list[dict[str, str]]:
    """One input per non-blank line; a `.jsonl` file holds strings or objects of named fields."""
    try:
        if source == "-":
            text = sys.stdin.buffer.read().decode("utf-8-sig")
        else:
            text = Path(source).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise UsageError(f"cannot read inputs {source}: {error}") from error
    lines = [line for line in text.split("\n") if line.strip()]
    if not source.lower().endswith(".jsonl"):
        return [{"input": line.rstrip("\r")} for line in lines]
    items = []
    for number, line in enumerate(lines, 1):
        try:
            value = json.loads(line)
        except ValueError as error:
            raise UsageError(f"{source}: entry {number} is not JSON") from error
        fields = value if isinstance(value, dict) else {"input": value}
        items.append(
            {
                key: item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
                for key, item in fields.items()
            }
        )
    return items


def render(template: str, fields: dict[str, str]) -> str:
    """Fill `{field}` in one pass; other braces stay, and a value is never expanded again."""
    if not any(name in fields for name in PLACEHOLDER.findall(template)):
        wanted = ", ".join(f"{{{name}}}" for name in fields) or "a field"
        raise UsageError(f"the template uses none of {wanted}; every call would be the same")
    return PLACEHOLDER.sub(lambda match: fields.get(match[1], match[0]), template)


def item_id(command: list[str], model: str, prompt: str) -> str:
    """Changes with the command, model or prompt, so an old result is not taken for a new one."""
    key = json.dumps([command, model, prompt], ensure_ascii=True)
    return hashlib.sha256(key.encode("ascii")).hexdigest()[:16]


class Results:
    """The JSON lines file: what is done, what it cost, and appending to it."""

    def __init__(self, path: Path):
        self.path = path
        self.done: set[str] = set()
        self.spent = 0.0
        self.reported = False
        self.highest: float | None = None
        text = ""
        if path.exists():
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as error:
                raise UsageError(f"cannot read {path}: {error}") from error
        lines = [line for line in text.split("\n") if line.strip()]
        for number, line in enumerate(lines):
            try:
                record = json.loads(line)
                key, state = record["id"], record["status"]
            except (ValueError, KeyError, TypeError) as error:
                if number == 0:
                    raise UsageError(f"{path} is not a result file; not appending") from error
                continue
            self.spent += record.get("charged") or 0
            cost = record.get("cost")
            self.reported = self.reported or cost is not None
            if cost is not None and (state == "ok" or cost > 0):
                self.highest = max(self.highest or 0.0, cost)
            if state == "ok":
                self.done.add(key)
        self._torn = bool(text) and not text.endswith("\n")

    def prove_writable(self) -> None:
        """Make the folder and open the file, so a paid result is never lost to a bad path."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8"):
                pass
        except OSError as error:
            raise UsageError(f"cannot write {self.path}: {error}") from error

    def append(self, record: dict) -> None:
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            if self._torn:
                handle.write("\n")
                self._torn = False
            # ASCII-only JSON keeps lone surrogates and any console safe.
            handle.write(json.dumps(record) + "\n")
