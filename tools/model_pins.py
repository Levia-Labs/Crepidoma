"""Check or set the model pins of pillars' .claude/settings.json from the template.

Usage: model_pins.py PILLAR... [--fix]

Pins: top-level `model` and `effortLevel`, and `env.CLAUDE_CODE_SUBAGENT_MODEL`, read
from `templates/settings.json`. Edits text in place, so formatting and other keys stay.
A pillar already on a Fable model keeps it: the main thread may run Opus or Fable.
One line per pillar. Exit 0 when every pillar matches (or was fixed), 1 on stale pins,
2 when a pillar has no readable settings file.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SETTINGS = Path(".claude") / "settings.json"
TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "settings.json"
TOP_LEVEL = ("effortLevel", "model")  # each is inserted first, so `model` ends up on top
FABLE = re.compile(r"fable|claude-fable-[\w.-]+")
SUBAGENT = "CLAUDE_CODE_SUBAGENT_MODEL"


def template_pins() -> dict[str, str]:
    return current_pins(json.loads(TEMPLATE.read_text(encoding="utf-8")))


def current_pins(data: dict) -> dict[str, str]:
    env = data.get("env") or {}
    return {key: data.get(key, "") for key in TOP_LEVEL} | {SUBAGENT: env.get(SUBAGENT, "")}


def member(text: str, start: int, key: str) -> tuple[int, int] | None:
    """Span of the value of `key` in the object whose `{` is at `start`."""
    decoder = json.JSONDecoder()
    blank = re.compile(r"[\s,:]*")
    pos = blank.match(text, start + 1).end()
    while text[pos] != "}":
        name, pos = decoder.raw_decode(text, pos)
        pos = blank.match(text, pos).end()
        _, end = decoder.raw_decode(text, pos)
        if name == key:
            return pos, end
        pos = blank.match(text, end).end()
    return None


def put(text: str, start: int, key: str, value: str) -> str:
    """Replace or insert (as first member) `key` with the raw JSON `value`."""
    span = member(text, start, key)
    if span:
        return text[: span[0]] + value + text[span[1] :]
    gap = re.compile(r"\s*").match(text, start + 1).group()
    empty = text[start + 1 + len(gap)] == "}"
    lead = "" if empty else gap
    comma = "" if empty else ","
    return f'{text[: start + 1]}{lead}"{key}": {value}{comma}{text[start + 1 :]}'


def apply(text: str, pins: dict[str, str]) -> str:
    root = text.index("{")
    if member(text, root, "env") is None:
        text = put(text, root, "env", "{}")
    env = member(text, root, "env")[0]
    text = put(text, env, SUBAGENT, json.dumps(pins[SUBAGENT]))
    for key in TOP_LEVEL:
        text = put(text, root, key, json.dumps(pins[key]))
    return text


def sync(pillar: Path, pins: dict[str, str], write: bool) -> list[str]:
    """Return one `key old -> new` entry per stale pin; write the fix when asked."""
    path = pillar / SETTINGS
    # Bytes, not text mode: newline translation would rewrite every line.
    text = path.read_bytes().decode("utf-8")
    have = current_pins(json.loads(text))
    if FABLE.fullmatch(have["model"]):
        pins = pins | {"model": have["model"]}
    stale = [
        f"{key} {have[key] or 'unset'} -> {pins[key]}" for key in pins if have[key] != pins[key]
    ]
    if stale and write:
        path.write_bytes(apply(text, pins).encode("utf-8"))
    return stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check or set pillars' model pins.")
    parser.add_argument("pillars", nargs="+", type=Path)
    parser.add_argument("--fix", action="store_true", help="write the template's pins")
    args = parser.parse_args(argv)
    pins, code = template_pins(), 0
    for pillar in args.pillars:
        name = pillar.resolve().name
        try:
            stale = sync(pillar, pins, args.fix)
        except (OSError, ValueError) as exc:
            print(f"{name} error: {SETTINGS.as_posix()}: {type(exc).__name__}", file=sys.stderr)
            code = 2
            continue
        state = "ok" if not stale else ("fixed " if args.fix else "stale ") + "; ".join(stale)
        print(f"{name} {state}")
        if stale and not args.fix:
            code = max(code, 1)
    return code


if __name__ == "__main__":
    sys.exit(main())
