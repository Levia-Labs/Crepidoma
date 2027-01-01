"""Names that block wherever they stand: the denylist's and each source's own.

Usage: imported by `scrub_hidden.py`.
A name matches inside any text once both are lower-cased and `-`, `_`, `.` and spaces are
dropped. A name under five characters matches whole word parts only. A name of one dictionary
word or of a vendor namespace is for review; every other name blocks.
"""

from __future__ import annotations

import json
import re
import subprocess
import tomllib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

import denylist
import scrub_hidden_source as source
import scrub_hidden_words as words
from scrub_hidden_match import decode

DENYLIST = ".scrub-denylist"
SHORT = 5
DROPPED = re.compile(r"[-_.\s]+")
HUMP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
SPLIT = re.compile(r"[\W_]+")
# Root namespaces Unity and Microsoft own; code that extends them is not named after them.
VENDOR_NAMESPACES = frozenset({"unity", "unityengine", "unityeditor", "system", "microsoft"})
# A programmer's word the dictionary lacks and a public plugin: a folder so named names nothing.
PLAIN_NAMES = frozenset({"backend", "superpowers"})
SETTING = re.compile(
    r"^\s*(?:companyName|productName|m_ProjectGenerationRootNamespace):[ \t]*(\S.*?)\s*$",
    re.MULTILINE,
)
APP_ID = re.compile(
    r"^\s+\w+:[ \t]*((?:com|org|net|io|app|dev|pl|co|eu|gg|de|uk)(?:\.[\w-]+){2,})\s*$",
    re.MULTILINE,
)
NAMESPACE = re.compile("^\ufeff?[ \t]*namespace[ \t]+([A-Za-z_]\\w*)", re.MULTILINE)
# What the required tools call their output. Two lower-case words with one space, outside any
# path or file name, are read as prose; every other spelling is matched as usual.
TOOL_TERMS = ("graph index",)


def squash(text: str) -> str:
    return DROPPED.sub("", text.casefold())


def prose(terms: Iterable[str]) -> re.Pattern[str]:
    """The terms as running text; the first letter may be a sentence's capital."""
    either = "|".join(f"[{t[0].upper()}{t[0]}]{re.escape(t[1:])}" for t in terms)
    return re.compile(rf"(?<![\w./\\-])(?:{either})(?![\w/\\-]|\.\w)")


PROSE = prose(TOOL_TERMS)


def split_parts(text: str) -> list[str]:
    """Words of a text, split at separators and at camelCase humps."""
    return [part.casefold() for part in SPLIT.split(HUMP.sub(" ", text)) if part]


class Names:
    """Which of the names one line holds."""

    def __init__(self, names: Iterable[str], exempt: frozenset[str] = frozenset()) -> None:
        self.long: dict[str, str] = {}
        self.short: dict[str, tuple[str, int]] = {}
        self.own = exempt  # the repo's public owner and name, squashed
        for name in sorted(names):
            key = squash(name)
            if len(key) < 2 or key in exempt:
                continue
            if len(key) >= SHORT:
                self.long.setdefault(key, name)
            else:
                self.short.setdefault(key, (name, len(split_parts(name))))

    def found(self, line: str, prose_text: bool = True) -> list[str]:
        if prose_text:
            line = PROSE.sub("|", line)
        squashed = squash(line)
        hits = [name for key, name in self.long.items() if key in squashed]
        candidates = [(k, name, width) for k, (name, width) in self.short.items() if k in squashed]
        if candidates:
            parts = split_parts(line)
            whole = {token.casefold() for token in SPLIT.split(line)}
            for key, name, width in candidates:
                windows = (
                    "".join(parts[i : i + size])
                    for size in range(1, width + 1)
                    for i in range(len(parts))
                )
                if key in whole or key in windows:
                    hits.append(name)
        return hits


def denylisted(path: Path) -> list[str]:
    """Entries of a denylist; none when there is no file."""
    if not path.exists():
        return []
    lines = (line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def main_worktree(root: Path) -> Path | None:
    """The main checkout of a linked worktree; None when git names no `.git` folder."""
    shown = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    common = (root / shown.stdout.strip()).resolve()
    return common.parent if shown.returncode == 0 and common.name == ".git" else None


def checkout_denylist(root: Path, given: Path | None) -> list[str] | None:
    """Entries of the given file, else of this checkout's or the main worktree's; None: no file.

    ValueError for a given file that is missing or for any file that holds no name.
    """
    path = given
    if path is None:
        main = main_worktree(root)
        places = [folder / DENYLIST for folder in (root, main) if folder]
        path = next((place for place in places if place.exists()), None)
        if path is None:
            return None
    if entries := denylisted(path):
        return entries
    raise ValueError(f"denylist missing or without a name: {path.name}")


def public_identity(root: Path) -> frozenset[str]:
    """Owner and name of this repo's own origin: public by definition."""
    slug = denylist.remote_slug(root)
    return frozenset(squash(part) for part in slug.split("/")) if slug else frozenset()


def _read(repo: Path, file: str) -> str:
    try:
        data = (repo / file).read_bytes()
    except FileNotFoundError:
        return ""
    except OSError:
        raise source.SourceError("unreadable file") from None
    return decode(data) or ""


def _id_parts(identifier: str) -> list[str]:
    """The parts of a reverse-domain identifier after its top-level domain."""
    return identifier.split(".")[1:]


def _manifest_names(text: str, toml: bool) -> list[str]:
    try:
        data = tomllib.loads(text) if toml else json.loads(text.lstrip("\ufeff"))
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []
    if toml:
        data = data.get("project") if isinstance(data.get("project"), dict) else {}
    build = data.get("build") if isinstance(data.get("build"), dict) else {}
    found = []
    for value in (data.get("name"), data.get("productName"), data.get("appId"), build.get("appId")):
        if not isinstance(value, str) or not value:
            continue
        if value.startswith("@"):
            found += value[1:].split("/")
        elif value.count(".") >= 2 and " " not in value:
            found += _id_parts(value)
        else:
            found.append(value)
    return found


def source_names(opened: words.Source, third: list[Path]) -> set[str]:
    """Folder, repo, owner, product, company, application id parts and root namespaces."""
    found = {opened.repo.resolve().name}
    slug = denylist.remote_slug(opened.repo)
    found.update(slug.split("/") if slug else [])
    keep = opened.code_filter(third)
    for file in opened.files:
        path = PurePosixPath(file)
        if file.endswith("ProjectSettings/ProjectSettings.asset"):
            text = _read(opened.repo, file)
            found.update(value.strip("\"'") for value in SETTING.findall(text))
            for identifier in APP_ID.findall(text):
                found.update(_id_parts(identifier))
        if not keep(file):
            continue
        parent = path.parent.as_posix().removeprefix(".")
        if path.name in ("package.json", "pyproject.toml") and parent in opened.roots:
            found.update(_manifest_names(_read(opened.repo, file), path.suffix == ".toml"))
        elif path.suffix.lower() == ".asmdef":
            try:
                data = json.loads(_read(opened.repo, file).lstrip("\ufeff") or "{}")
            except ValueError:
                data = {}
            if space := str(data.get("rootNamespace") or ""):
                found.add(space.split(".")[0])
        elif path.suffix.lower() == ".cs":
            found.update(NAMESPACE.findall(_read(opened.repo, file)))
    return {name.strip() for name in found if name.strip()}


def ordinary(found: set[str]) -> set[str]:
    """The names that may go to review: a vendor namespace, or one single dictionary word.

    Vendor and dependency folders never decide this: they may hold metadata about the source.
    """
    vendor = {name for name in found if squash(name) in VENDOR_NAMESPACES}
    single = {name.casefold(): name for name in found - vendor if len(split_parts(name)) == 1}
    plain = {name for name in found if name.casefold() in PLAIN_NAMES}
    return vendor | plain | {single[key] for key in words.dictionary_words(set(single))}
