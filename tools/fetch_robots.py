"""robots.txt as RFC 9309 reads it: own group before `*`, `*` and `$`, longest rule wins.

Usage: from fetch_robots import parse, ALLOW_ALL, DENY_ALL
"""

from dataclasses import dataclass
from urllib.parse import unquote


@dataclass(frozen=True)
class Rules:
    rules: tuple[tuple[str, bool], ...] = ()
    crawl_delay: float = 0.0

    def allowed(self, path: str) -> bool:
        path = unquote(path)
        hits = [(len(rule), allow) for rule, allow in self.rules if matches(rule, path)]
        return max(hits)[1] if hits else True


ALLOW_ALL = Rules()
DENY_ALL = Rules((("/", False),))


def matches(pattern: str, path: str) -> bool:
    """Prefix match with `*` wildcards and a closing `$`; linear, whatever the site sends."""
    anchored = pattern.endswith("$")
    first, *rest = (pattern[:-1] if anchored else pattern).split("*")
    if not path.startswith(first):
        return False
    position = len(first)
    if not rest:
        return not anchored or position == len(path)
    *middle, last = rest
    for part in middle:
        found = path.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    if anchored:
        return len(path) - len(last) >= position and path.endswith(last)
    return path.find(last, position) >= 0


def _groups(text: str) -> list[tuple[list[str], list[tuple[str, str]]]]:
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    naming = False
    for line in text.splitlines():
        key, colon, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not colon:
            continue
        if key == "user-agent":
            if not naming:
                groups.append(([], []))
            groups[-1][0].append(value.lower())
            naming = True
        elif key in ("allow", "disallow", "crawl-delay") and groups:
            groups[-1][1].append((key, value))
            naming = False
    return groups


def parse(text: str, agent: str) -> Rules:
    token = agent.split("/", 1)[0].strip().lower()
    groups = _groups(text)
    chosen = [lines for names, lines in groups if token in names]
    if not chosen:
        chosen = [lines for names, lines in groups if "*" in names]
    rules, delay = [], 0.0
    for key, value in (line for lines in chosen for line in lines):
        if key == "crawl-delay":
            try:
                delay = max(delay, float(value))
            except ValueError:
                continue
        elif value:
            rules.append((unquote(value), key == "allow"))
    return Rules(tuple(rules), delay)
