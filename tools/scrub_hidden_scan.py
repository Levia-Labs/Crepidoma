"""What the lines of a branch hold, and what the sources say about it.

Usage: imported by `scrub_hidden.py`.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath

import scrub_check
import scrub_hidden_detect as detect
import scrub_hidden_diff as diff
import scrub_hidden_names as naming
import scrub_hidden_paths as paths
import scrub_hidden_source as source
import scrub_hidden_starter as starting
import scrub_hidden_words as words
from scrub_hidden_report import Finding

# Generated dependency listings: their sizes and hashes are the registry's.
LOCKFILE = re.compile(
    r"(?:\.lock|(?:^|/)package-lock\.json|(?:^|/)packages-lock\.json)$"  # scrub:allow lockfiles
)  # scrub:allow Unity and npm name their lockfiles
# literal: (kind, path, line, commit, text of the line)
Places = dict[str, list[tuple[str, str, int, str, str]]]
OWN_ID = "meta-guid"  # the id of one of this tree's own assets: blocks only when a source holds it
META_ID = re.compile(r"guid: [0-9a-f]{32}\s*$")


def own_meta_id(root: Path, path: str, number: int, content: str) -> bool:
    """Unity's `guid:` line of a `.meta` file whose asset stands beside it."""
    if number <= 0 or not path.endswith(".meta") or not META_ID.match(content):
        return False
    return (root / path.removesuffix(".meta")).exists()


def scan(
    lines: list[diff.Line],
    root: Path,
    known_at: Callable[[str], frozenset[str]],
    allow: frozenset[str],
    names: naming.Names,
) -> tuple[list[Finding], Places, Places]:
    """Findings that need no lookup, then the literals and the words to look up."""
    found: list[Finding] = []
    literals: Places = {}
    spoken: Places = {}
    grammar: set[str] = set()
    astgrep_rulebooks: set[str] = set()
    checked_out = known_at("")
    starters = starting.Starters(root)
    for path, number, content, commit in lines:
        line = max(number, 0)
        text = path.replace("/", " ") if number <= 0 else content
        found += [
            Finding("name", path, line, name, (), commit, content)
            for name in names.found(text, prose_text=number > 0)
        ]
        if number < 0:
            found.append(Finding("unreadable", path, 0, path, (), commit, content))
            continue
        if number > 0:
            found += [  # every added line, so also one a later commit removes; never shown whole
                Finding("token", path, number, f"{match[0][:8]}...", (), commit, content)
                for match in scrub_check.RULES["token"].finditer(content)
            ]
            hits = paths.findings(text, path, checked_out)
            if hits and commit:  # a path of the tree being read is not private
                hits = paths.findings(text, path, known_at(commit))
            hits = [hit for hit in hits if not starters.names(path, hit)]
            found += [Finding("path", path, number, hit, (), commit, content) for hit in hits]
        locked = LOCKFILE.search(path) is not None
        for kind, literal in detect.literals(text, PurePosixPath(path).suffix):
            if locked and kind == "number":
                continue
            if kind == "guid" and own_meta_id(root, path, number, content):
                literals.setdefault(literal, []).append((OWN_ID, path, number, commit, content))
            elif detect.is_identifier(kind, literal, allow, names.own):
                found.append(Finding(kind, path, number, literal, (), commit, content))
            else:
                literals.setdefault(literal, []).append((kind, path, number, commit, content))
        if kinds := words.grammar_names(root, path, text):
            grammar |= kinds
            astgrep_rulebooks.add(path)
        for word in () if locked else words.words(text):
            spoken.setdefault(word, []).append(("word", path, number, commit, content))
    for word in grammar & spoken.keys():
        spoken[word] = [place for place in spoken[word] if place[1] not in astgrep_rulebooks]
    return found, literals, {word: places for word, places in spoken.items() if places}


def placed(places: Places, literal: str, kind: str, hits: tuple[int, ...]) -> list[Finding]:
    return [
        Finding(kind or k, path, line, literal, hits, commit, content)
        for k, path, line, commit, content in places[literal]
    ]


@contextlib.contextmanager
def blamed(name: str) -> Iterator[None]:
    """Any failure inside names only `name`: another message could print a private path."""
    try:
        yield
    except Exception as error:
        own = isinstance(error, source.SourceError)
        raise ValueError(f"{name}: {error if own else type(error).__name__}") from None


def open_sources(
    repos: list[Path], vendors: frozenset[str]
) -> tuple[list[words.Source], list[list[Path]], set[str]]:
    """Each source, its vendor folders, and the names all of them go by."""
    opened, own = [], set()
    for index, repo in enumerate(repos, 1):
        with blamed(f"source-{index}"):
            opened.append(words.Source(repo))
            own |= opened[-1].companies()
    third, names = [], set()
    for index, one in enumerate(opened, 1):
        with blamed(f"source-{index}"):
            third.append(one.third_party(own, vendors))
            names |= naming.source_names(one, third[-1])
    return opened, third, names


def unread_submodules(sources: list[words.Source]) -> list[Finding]:
    """One finding per submodule of a source that is not checked out, so nothing read it."""
    return [
        Finding("unreadable", f"source-{index}/{name}", 0, f"submodule not checked out: {name}")
        for index, opened in enumerate(sources, 1)
        for name in opened.missing
    ]


def lookup(
    literals: Places,
    spoken: Places,
    sources: list[words.Source],
    third: list[list[Path]],
    root: Path,
    base: str | None,
) -> tuple[list[Finding], list[Finding]]:
    """Blocking findings that need the sources, and the literals to review."""
    counts = []
    for index, opened in enumerate(sources, 1):
        with blamed(f"source-{index}"):
            counts.append(source.count(opened.repo, set(literals)))
    held = {literal for tally in counts for literal in tally}
    candidates = set(spoken)
    if base:
        held -= set(source.count(root, held, ref=base))
        candidates -= set(source.count(root, candidates, ref=base, fold=True))
    words_of_source = []
    for index, (opened, folders) in enumerate(zip(sources, third, strict=True), 1):
        with blamed(f"source-{index}"):
            words_of_source.append(words.words_of_source(opened, folders, candidates))
    hits = {text: tuple(c.get(text, 0) for c in counts) for text in held}
    copied = {text for text in held if any(place[0] == OWN_ID for place in literals[text])}
    envs = {text for text in held if any(place[0] == "env" for place in literals[text])}
    with blamed("vendor scan of the sources"):
        asked = envs | (set().union(*words_of_source) & candidates)
        folders = [folder for filled in third for folder in filled]
        vendor = words.vendor_words(folders, asked) if asked else set()
    envs -= vendor
    distinct = words.distinctive(words_of_source, vendor, candidates)
    blocking = [f for name in envs for f in placed(literals, name, "env", hits[name])]
    blocking += [f for text in copied for f in placed(literals, text, "guid", hits[text])]
    for word in distinct.keys() - envs:
        blocking += placed(spoken, word, "word", distinct[word])
    review = [
        finding
        for text in held - envs - distinct.keys() - copied
        if words.reviewable(text) and not words.words(text) & distinct.keys()
        for finding in placed(literals, text, "", hits[text])
    ]
    return blocking, review
