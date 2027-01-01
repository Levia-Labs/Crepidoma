"""The rules a listed package must meet: nothing that should not ship, and something that should.

Usage: from pkg_check import findings, metadata_only, unmatched
Patterns are case-insensitive globs: "name/" matches a folder at any depth, a pattern holding
another "/" matches the whole path, anything else the file name.
"""

import re
from fnmatch import fnmatchcase

TESTS = "tests/ test/ __tests__/ test_*.py *_test.py conftest.py *.test.[cm]js *.test.[tj]s"
TESTS += " *.test.[tj]sx *.spec.[cm]js *.spec.[tj]s *.spec.[tj]sx"
CACHES = "__pycache__/ *.py[co] .pytest_cache/ .ruff_cache/ .mypy_cache/ node_modules/ .git/"
CACHES += " .venv/ .ds_store thumbs.db *.log .eslintcache *.tsbuildinfo .coverage .coverage.*"
SECRETS = "*.env .env/ .env.* .envrc .git-credentials .netrc .npmrc .yarnrc.yml .pypirc id_rsa"
SECRETS += " id_dsa id_ecdsa id_ed25519 *.ppk *.pem *.key"  # scrub:allow OpenSSH key name
SECRETS += " *.ppk *.pem *.key *.p12 *.pfx *.keystore *.jks"
SECRETS += " credentials credentials.json"
DENY = (*TESTS.split(), *CACHES.split(), *SECRETS.split())
EXAMPLES = (".env.example", ".env.sample", ".env.template")  # excused from ".env.*" only
MAX_BYTES = 1024 * 1024
NOTES = re.compile(r"(readme|license|licence|changelog|notice|copying|authors|history)"
                   r"(\.(md|rst|txt))?")  # fmt: skip
SDIST = ("pkg-info", "pyproject.toml", "setup.py", "setup.cfg", "manifest.in", ".gitignore")


def matches(name: str, pattern: str) -> bool:
    name, pattern = name.casefold(), pattern.casefold()
    parts = name.split("/")
    if pattern.endswith("/"):
        return any(fnmatchcase(part, pattern[:-1]) for part in parts[:-1])
    return fnmatchcase(name if "/" in pattern else parts[-1], pattern)


def allowed(name: str, allow) -> bool:
    """True when a given pattern excuses the entry, by its full or inner path."""
    views = {name, name.rsplit("!/", 1)[-1]}
    return any(matches(view, pattern) for view in views for pattern in allow)


def findings(
    files: list[tuple[str, int]], deny=(), allow=(), max_bytes: int = MAX_BYTES
) -> list[str]:
    """One line per file that a default or given pattern, or the size limit, refuses."""
    found = []
    for name, size in files:
        views = {name, name.rsplit("!/", 1)[-1]}  # a nested entry also by its inner path
        if allowed(name, allow):
            continue
        example = any(matches(name, pattern) for pattern in EXAMPLES)
        active = (p for p in (*DENY, *deny) if not (example and p == ".env.*"))
        pattern = next((p for p in active if any(matches(view, p) for view in views)), None)
        if pattern:
            found.append(f"{name} (matches {pattern})")
        elif size > max_bytes:
            found.append(f"{name} ({size} bytes over {max_bytes})")
    return found


def is_metadata(package: str, name: str) -> bool:
    lowered = name.casefold()
    parts = lowered.split("/")
    if package.endswith(".whl"):
        return parts[0].endswith(".dist-info")
    if len(parts) > 1:
        return any(part.endswith(".egg-info") for part in parts[:-1])
    if NOTES.fullmatch(lowered):
        return True
    return lowered == "package.json" if package.endswith(".tgz") else lowered in SDIST


def metadata_only(package: str, names: list[str]) -> bool:
    """True when a wheel, sdist or npm package carries no file besides its description."""
    if not package.endswith((".whl", ".tar.gz", ".tgz")):
        return False
    return all(is_metadata(package, name) for name in names if "!/" not in name)


def glob_regex(glob: str) -> str:
    """An npm `files` glob: "*" stays in one folder, "**" crosses them, "{a,b}" is a choice."""
    tokens = re.findall(r"\*\*/|\*\*|\*|\?|\[[^\]]+\]|\{[^{}]*\}|.", glob)
    simple = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    parts = []
    for token in tokens:
        if token in simple:
            parts.append(simple[token])
        elif len(token) > 1 and token[0] == "[":
            parts.append("[" + token[1:-1].replace("!", "^", 1).replace("\\", r"\\") + "]")
        elif len(token) > 1:
            parts.append("(?:" + "|".join(map(glob_regex, token[1:-1].split(","))) + ")")
        else:
            parts.append(re.escape(token))
    return "".join(parts)


def unmatched(entries: list[str], names: list[str]) -> list[str]:
    """Entries of package.json `files` that put nothing into the package."""
    paths = {"/".join(parts[:n]) for parts in (x.split("/") for x in names) for n in
             range(1, len(parts) + 1)}  # fmt: skip
    missing = []
    for entry in entries:
        if entry.startswith("!"):
            continue
        glob = entry.removeprefix("./").strip("/")
        wanted = re.compile(glob_regex(glob))
        if not any(wanted.fullmatch(path) for path in paths):
            missing.append(entry)
    return missing
