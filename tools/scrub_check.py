"""Fail when files carry local paths, emails, tokens or denylisted names.

Usage: scrub_check.py [--denylist FILE] [--allowlist FILE] [--strict] PATH...
Prints `path:line: rule` per hit; exit 1 on any hit, 0 when clean.
Also serves the commit-msg hook and drafted PR text: any text file works.
`--strict` exits 2 when a PATH is not a file.
A line containing `scrub:allow` is skipped. Undecodable files are skipped.
`.scrub-allowlist` (one address per line) lists emails a repo publishes on purpose.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

RULES: dict[str, re.Pattern[str]] = {
    "windows-user-path": re.compile(r"\b[A-Za-z]:[\\/]+Users[\\/]+\w", re.IGNORECASE),
    "local-projects-path": re.compile(r"\b[A-Za-z]:[\\/]+Projects\b", re.IGNORECASE),
    "posix-home-path": re.compile(r"(?<![\w.~])/(?:home|Users)/\w"),
    "email": re.compile(r"\b[\w.%+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b"),
    "token": re.compile(
        r"sk-ant-[\w-]{20,}|gh[pousr]_\w{30,}|github_pat_\w{30,}|AKIA[0-9A-Z]{16}"
        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
        r"|xox[abprs]-[\w-]{10,}|AIza[\w-]{35}|npm_[A-Za-z0-9]{36}|glpat-[\w-]{20,}"
        r"|pypi-AgEI[\w-]{20,}|sk-proj-[\w-]{20,}|sk_live_[A-Za-z0-9]{20,}"
    ),
}
ALLOWED_EMAILS = {"noreply@anthropic.com", "git@github.com"}
ALLOWED_EMAIL_SUFFIXES = ("@users.noreply.github.com", "@example.com")
ALLOW_MARKER = "scrub:allow"


def allowed_email(address: str, extra: frozenset[str] = frozenset()) -> bool:
    address = address.lower()
    return address in ALLOWED_EMAILS or address in extra or address.endswith(ALLOWED_EMAIL_SUFFIXES)


def load_allowlist(path: Path | None) -> frozenset[str]:
    """Exact addresses a pillar publishes on purpose, one per line, `#` comments."""
    if path is None or not path.is_file():
        return frozenset()
    lines = [line.strip().lower() for line in path.read_text(encoding="utf-8").splitlines()]
    return frozenset(line for line in lines if line and not line.startswith("#"))


def load_denylist(path: Path | None) -> re.Pattern[str] | None:
    if path is None or not path.is_file():
        return None
    words = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    words = [word for word in words if word and not word.startswith("#")]
    if not words:
        return None
    return re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + r")\b", re.IGNORECASE)


def scan_text(
    text: str, deny: re.Pattern[str] | None, allow: frozenset[str] = frozenset()
) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), 1):
        if ALLOW_MARKER in line:
            continue
        for rule, pattern in RULES.items():
            matches = [m.group() for m in pattern.finditer(line)]
            if rule == "email":
                matches = [m for m in matches if not allowed_email(m, allow)]
            if matches:
                hits.append((number, rule))
        if deny is not None and deny.search(line):
            hits.append((number, "denylisted-name"))
    return hits


def scan_file(
    path: Path, deny: re.Pattern[str] | None, allow: frozenset[str] = frozenset()
) -> list[tuple[int, str]]:
    try:
        text = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return []
    return scan_text(text, deny, allow)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--denylist", type=Path, default=Path(".scrub-denylist"))
    parser.add_argument("--allowlist", type=Path, default=Path(".scrub-allowlist"))
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args(argv)
    deny = load_denylist(args.denylist)
    allow = load_allowlist(args.allowlist)
    found = 0
    for path in args.paths:
        if not path.is_file():
            if args.strict:
                print(f"{path.as_posix()}: not a file")
                return 2
            continue
        for number, rule in scan_file(path, deny, allow):
            print(f"{path.as_posix()}:{number}: {rule}")
            found += 1
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
