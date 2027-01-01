"""WCAG contrast of colour token pairs read from a CSS file.

Usage: web_contrast.py --pair FG:BG[:MIN]... [--css FILE] [--theme NAME=SELECTOR[,SELECTOR]]...
       [--min 4.5] [--report FILE]
FG and BG are custom property names (with or without --) or literal colours. A theme overlays the
blocks of its selectors in order; a block in @media is `@media (...) SELECTOR`; @layer is ignored.
Without --theme the one theme is `:root`. `[web]` in crepidoma.toml may set css, pairs
(["fg:bg"]) and a [web.themes] table (name = [selectors]).
Exit codes: 0 every pair reaches its minimum, 1 a pair does not, 2 usage or nothing to check.
"""

import argparse
import re
import sys

from web_color import format_ratio, pair_ratio, parse_color
from web_common import emit, path_setting, setting

AA = 4.5  # WCAG 2.x level AA for normal text
TOKEN = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|/\*.*?\*/|[{};()]", re.DOTALL)


def parse_blocks(css: str) -> dict[str, dict[str, str]]:
    """Custom properties per selector; later declarations win."""
    blocks: dict[str, dict[str, str]] = {}
    stack: list[str] = []
    text, done, depth = "", 0, 0

    def declare() -> None:
        name, colon, value = text.strip().partition(":")
        if not colon or not name.startswith("--") or not stack:
            return
        outer = [part for part in stack[:-1] if not part.startswith("@layer")]
        for selector in stack[-1].split(","):
            key = " ".join([*outer, " ".join(selector.split())])
            blocks.setdefault(key, {})[name[2:].strip()] = value.strip()

    for match in TOKEN.finditer(css):
        text += css[done : match.start()]
        done, found = match.end(), match[0]
        if found.startswith("/*"):
            continue
        if found in "()":
            depth = max(0, depth + (1 if found == "(" else -1))
        if found == "{":
            stack.append(" ".join(text.split()))
            text, depth = "", 0
        elif found == "}" or (found == ";" and not depth):
            declare()
            text, depth = "", 0
            if found == "}" and stack:
                stack.pop()
        else:
            text += found
    return blocks


def resolve(value: str, tokens: dict[str, str], seen: tuple[str, ...] = ()) -> str:
    """Expand var() references, fallbacks included; ValueError on a missing or circular one."""
    value = value.removesuffix("!important").strip()
    out, done = "", 0
    while (start := value.find("var(", done)) >= 0:
        end, depth = start + 4, 1
        while end < len(value) and depth:
            depth += {"(": 1, ")": -1}.get(value[end], 0)
            end += 1
        if depth:
            raise ValueError(f"unbalanced var() in {value!r}")
        name, comma, fallback = value[start + 4 : end - 1].partition(",")
        key = name.strip().removeprefix("--")
        if key in seen:
            raise ValueError(f"--{key} refers to itself")
        if key in tokens:
            found = resolve(tokens[key], tokens, (*seen, key))
        elif comma:
            found = resolve(fallback, tokens, seen)
        else:
            raise ValueError(f"--{key} is not defined")
        out += value[done:start] + found
        done = end
    return out + value[done:]


def colour_of(name: str, tokens: dict[str, str]) -> str:
    key = name.removeprefix("--")
    if key in tokens:
        return resolve(tokens[key], tokens, (key,))
    try:
        parse_color(name)
    except ValueError:
        raise ValueError(f"--{key} is not defined") from None
    return name


def parse_pair(text: str, minimum: float) -> tuple[str, str, float]:
    parts = [part.strip() for part in str(text).split(":")]
    if len(parts) not in (2, 3) or not all(parts):
        raise ValueError(f"--pair takes FG:BG or FG:BG:MIN, got {text!r}")
    wanted = float(parts[2]) if len(parts) == 3 else minimum
    if not 1 <= wanted <= 21:
        raise ValueError(f"a minimum ratio is between 1 and 21, got {wanted:g}")
    return parts[0], parts[1], wanted


def theme_table(given: list[str]) -> dict[str, list[str]]:
    if given:
        entries = [entry.partition("=") for entry in given]
        if not all(name and selectors for name, _, selectors in entries):
            raise ValueError("--theme takes NAME=SELECTOR[,SELECTOR]")
        return {name: selectors.split(",") for name, _, selectors in entries}
    table = setting(None, "web", "themes") or {"root": [":root"]}
    if not isinstance(table, dict):
        raise ValueError("themes under [web] is a table of name = [selectors]")
    return {name: [value] if isinstance(value, str) else value for name, value in table.items()}


def theme_tokens(themes: dict, css_file: str | None, used: bool) -> dict[str, dict[str, str]]:
    """Merged tokens per theme; without a CSS file one empty theme, for literal pairs."""
    path = path_setting(css_file, "web", "css")
    if path is None:
        if used:
            raise ValueError("--theme needs --css FILE (css under [web])")
        return {"literal": {}}
    blocks = parse_blocks(path.read_text(encoding="utf-8-sig"))
    out = {}
    for name, selectors in themes.items():
        merged: dict[str, str] = {}
        for selector in (" ".join(str(item).split()) for item in selectors):
            if selector not in blocks:
                raise ValueError(f"theme {name}: no custom properties under {selector!r} in {path}")
            merged |= blocks[selector]
        out[name] = merged
    return out


def grade(theme: str, tokens: dict, pair: tuple[str, str, float]) -> tuple[bool, str]:
    fg, bg, wanted = pair
    label = f"{theme} {fg.removeprefix('--')} on {bg.removeprefix('--')}"
    try:
        ratio = pair_ratio(colour_of(fg, tokens), colour_of(bg, tokens))
    except ValueError as error:
        return False, f"{label} fail: {error}"
    good = ratio + 1e-9 >= wanted
    return good, f"{label} {format_ratio(ratio)} {'pass' if good else f'below {wanted:g}'}"


def join_pairs(argv: list[str]) -> list[str]:
    """`--pair --ink:page` as one word: argparse would read the token name as an option."""
    out: list[str] = []
    for word in argv:
        if out and out[-1] == "--pair":
            out[-1] = f"--pair={word}"
        else:
            out.append(word)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="web_contrast", description=__doc__.splitlines()[0])
    parser.add_argument("--css")
    parser.add_argument("--pair", action="append", default=[])
    parser.add_argument("--theme", action="append", default=[])
    parser.add_argument("--min", type=float, default=AA)
    parser.add_argument("--report")
    args = parser.parse_args(join_pairs(sys.argv[1:] if argv is None else argv))
    try:
        listed = args.pair or setting(None, "web", "pairs") or []
        pairs = [parse_pair(entry, args.min) for entry in listed]
        if not pairs:
            raise ValueError("no pairs: pass --pair FG:BG or set pairs under [web]")
        themes = theme_tokens(theme_table(args.theme), args.css, bool(args.theme))
    except (OSError, ValueError) as error:
        print(f"contrast: {error}", file=sys.stderr)
        return 2
    rows = [grade(name, tokens, pair) for name, tokens in themes.items() for pair in pairs]
    bad = sum(not good for good, _ in rows)
    head = f"fail {bad} of {len(rows)} pairs" if bad else f"ok {len(rows)} pairs"
    emit([head, *(line for _, line in sorted(rows, key=lambda row: row[0]))], args.report)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
