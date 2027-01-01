"""Hard-coded paths in one line: absolute, user or program folders, project folder layouts. Pure.

Usage: imported by `scrub_hidden.py`.
Absolute paths count in every file. Folders and relative layouts count only in shipped files,
where they would become an assumption about the consumer's machine or repo.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath

from scrub_hidden_detect import vendor_domain
from scrub_hidden_joins import joined_paths

# Names their vendor fixes: Unity, git, GitHub, Claude Code, Node and Python project layout.
VENDOR_DIRS = frozenset(
    [
        "Assets",
        "Packages",
        "ProjectSettings",
        "Library",
        "PackageCache",
        "Editor",
        "UserSettings",
        "Logs",
        "Temp",
        "StreamingAssets",
        "Resources",
        "Plugins",
        ".git",
        ".github",
        ".claude",
        ".claude-plugin",
        ".vscode",
        "node_modules",
        ".venv",
    ]
)
# Trees whose whole inner layout their owner fixes; `.crepidoma` is this repo in a consumer.
VENDOR_TREES = frozenset([".git", ".github", ".claude", ".claude-plugin", ".venv", ".crepidoma"])
VENDOR_FILES = frozenset(
    [
        "ProjectVersion.txt",
        "ProjectSettings.asset",
        "EditorBuildSettings.asset",
        "manifest.json",
        "packages-lock.json",  # scrub:allow Unity names this file
        "package.json",
        "settings.json",
        "settings.local.json",
        "plugin.json",
        "marketplace.json",
        "CLAUDE.md",
        "SKILL.md",
    ]
)
# Words that make a pair of capitalised words a layout rather than two alternatives.
FOLDER_WORDS = VENDOR_DIRS | frozenset(
    re.findall(
        r"\w+", "Scripts Source Sources Src Tests Tools Builds Build Data Docs Prefabs Scenes"
    )
)
# First segment of a git ref, GitHub API route, MIME type or placeholder: not a folder.
NOT_FOLDERS = frozenset(
    [
        "origin",
        "upstream",
        "refs",
        "repos",
        "path",
        "application",
        "multipart",
        "text",
        "image",
        "audio",
        "video",
        "font",
    ]
)
# An API route, a release download, or a measure per something as Go's benchmarks print it.
NOT_A_PATH = re.compile(
    r"(?:^|/)(?:v\d+|releases/download)/"
    r"|^(?:ns|us|ms|(?:[kKMGT]i?)?[Bb]|allocs|ops|reqs?|iters?|rows)/(?:op|s|sec|min|h)$"
)
SCRATCH_ROOTS = ("srv", "tmp", "temp")
REPO_SLUG = re.compile(r'"repo":\s*"[\w.-]+/[\w.-]+"')  # a GitHub slug, not a folder
# In tests and docs a path that starts like this is visibly invented.
GENERIC = frozenset(
    [
        "a",
        "b",
        "dir",
        "src",
        "work",
        "repo",
        "demo",
        "temp",
        "tmp",
        "srv",
        "example",
        "fake",
        "path",
        "host",
        "share",
        "someone",
        "nobody",
        "wsl.localhost",
    ]
)

BEFORE = r"(?<![\w./~}>$)\\-])"
ABSOLUTE = (
    re.compile(
        r"(?<![A-Za-z0-9])[A-Za-z]:(?:\\+|/)"
        r"(?:[\w$%{<.~-]{2,}|[@#\[][\w$%{<.~\[\]@#-]+|[\w~]+[\\/])"  # a drive alone names nobody
    ),
    re.compile(BEFORE + r"/(?:[a-z]|mnt/[a-z]|cygdrive/[a-z])/[\w.@#\[\]-]{2,}"),
    re.compile(BEFORE + r"/(?:home|Users|Volumes|opt|root|srv|tmp|temp|var|etc|usr|Applications)/"),
    re.compile(
        r"(?<![\\\w])(?<!\b[A-Za-z]:)\\{2,}[A-Za-z0-9][\w.-]*\w\$?\\+"
        r"(?:\.\.\.|[A-Za-z0-9$_][\w$.-]+)"
    ),
    re.compile(
        r"(?<![\w:./~}>$)\]\\*+-])//[A-Za-z0-9][\w.-]*\w\$?/(?:\.\.\.|[A-Za-z0-9$_][\w$.-]*)"
    ),
    re.compile(r"\bfile://+(?=[\w<.~%-])"),
)
IN_LINK = re.compile(  # an HTML attribute or CSS `url(`: two slashes start a link there
    r"(?:<[A-Za-z][^<>]*\s(?:href|src|action|poster)\s*=|\burl\()\s*\\?[\"']?$", re.IGNORECASE
)
MSYS_DRIVE = re.compile(r"/(mnt/)?[a-z]/")  # Git Bash and WSL drive mounts
POSIX_ENV = "/usr/bin/env"  # scrub:allow POSIX fixes where the interpreter lookup is
FOLDERS = (
    re.compile(r"(?<![\w-])(?:AppData|ProgramData|Program Files)(?![\w-])"),  # scrub:allow detector
    re.compile(r"%(?:USERPROFILE|APPDATA|LOCALAPPDATA|PROGRAMFILES|HOMEPATH)%", re.IGNORECASE),
    re.compile(r"(?<![\w.])~[/\\][A-Za-z][\w-]*"),
)
ABSOLUTE_TAIL = re.compile(r"[^\s\"'`),;]*")
TEMPLATED = re.compile(r"[<{]|\.\.\.")  # a name that is filled in later carries no data
OTHER_MACHINE = re.compile(r"[A-Za-z]:|\\\\|//")  # a drive or a share
# Folders every machine of an OS has; in a test or a document they name nobody.
OS_ROOTS = frozenset(["home", "users", "volumes", "opt", "var", "usr", "mnt", "applications"])
QUOTED = (
    re.compile(r'"((?:\\.|[^"\\\n])*)"'),
    re.compile(r"(?<!\w)'((?:\\.|[^'\\\n])*)'(?!\w)"),
    re.compile(r"`([^`\n]*)`"),
)
BARE_SUFFIXES = frozenset({".yml", ".yaml", ".toml", ".sh", ".cfg", ".ini"})
PLACEHOLDER = re.compile(r"\{\{[^}]*\}\}|\$\{[^}]*\}|\$\w+|<[^<>]*>|\{[^{}]*\}")
# A capitalised word, or a system name in the style of Apple's `macOS` and `iOS`.
PLAIN_WORD = re.compile(r"[A-Z][a-z]+|[a-z]+OS")
TOKEN = re.compile(r"[\w.*-]*(?:/[\w.*-]*)+")
BACKSLASH = re.compile(r"(?<=[\w.-])\\+(?=[A-Z][\w-]{2,})")


def reaches_consumers(path: str) -> bool:
    """What consumers run or copy: no test, and no document outside a `templates` folder."""
    parts = PurePosixPath(path).parts
    tested = re.search(r"(?:^|/)(?:tests|Tests/Editor|Tests/Runtime)/", path)  # Unity's two too
    return not tested and (not path.endswith(".md") or "templates" in parts)


def known_paths(files: Iterable[str]) -> frozenset[str]:
    """Top folders, and every run of two or more consecutive segments, of the repo's files."""
    known: set[str] = set()
    for file in files:
        parts = file.split("/")
        known.update(parts[:1] if len(parts) > 1 else [])
        for start in range(len(parts)):
            known.update("/".join(parts[start:end]) for end in range(start + 2, len(parts) + 1))
    return frozenset(known)


def _generic(name: str, spared: frozenset[str] = GENERIC) -> bool:
    return name in spared  # the whole segment: `example.acme` is a name


def visibly_fake(path: str, shipped: bool = False) -> bool:
    """Whether the fixed part of an absolute path is visibly invented.

    A drive, mount or share path passes only when it fixes no name at all. A templated path
    passes only when each name it does fix is a placeholder. A shipped file may not assume an
    OS folder either; elsewhere one of the first two names decides.
    """
    text = path.removeprefix("file:")
    if text != path:
        text = "/" + text.lstrip("/")
        text = text[1:] if re.match(r"/[A-Za-z]:", text) else text
    parts = re.split(r"[\\/]+", text)
    names = [part.lower() for part in parts if part and not part.endswith(":")]
    mount = MSYS_DRIVE.match(text)  # `/c/...`: the letter is a drive, not a name
    if mount:
        names = names[mount.group().count("/") - 1 :]
    if mount or OTHER_MACHINE.match(text):
        return TEMPLATED.search(text) is not None and all(TEMPLATED.search(n) for n in names)
    if len(names) > 1 and text.startswith("/") and names[0] in SCRATCH_ROOTS:
        names = names[1:]  # anything may lie below: what follows is judged like any path
    if TEMPLATED.search(text):
        spared = GENERIC if shipped else GENERIC | OS_ROOTS
        return all(TEMPLATED.search(name) or _generic(name, spared) for name in names)
    return not shipped and any(_generic(name) for name in names[:2])


def absolute_paths(line: str) -> list[str]:
    if line.startswith("#!"):  # an interpreter line has to be absolute
        return []
    found = []
    for pattern in ABSOLUTE:
        for match in pattern.finditer(line):
            tail = ABSOLUTE_TAIL.match(line, match.end())
            text = line[match.start() : tail.end()]
            # A link written without its scheme is no share.
            link = text.startswith("//") and (
                vendor_domain(text[2:].split("/")[0]) or IN_LINK.search(line[: match.start()])
            )
            if not text.startswith(POSIX_ENV) and not link:
                found.append(text)
    return found


def _word_pair(token: str) -> bool:
    """`Windows/Linux`, `macOS/Linux`: two plain words, neither a usual folder."""
    parts = token.split("/")
    return len(parts) == 2 and all(
        PLAIN_WORD.fullmatch(part) and part not in FOLDER_WORDS for part in parts
    )


def _candidates(line: str, suffix: str) -> list[tuple[str, bool]]:
    """`(token, is prose)`: words of quoted strings, of unquoted config, and joined segments."""
    code = line.replace('"""', " ")  # a docstring's own quotes do not make it a literal
    texts = [match[1] for pattern in QUOTED for match in pattern.finditer(code)]
    if suffix in BARE_SUFFIXES:
        texts.append(re.sub(r"[\"'`]", " ", line.strip().removeprefix("- ")))
    found = []
    for text in texts:
        words = PLACEHOLDER.sub("*", BACKSLASH.sub("/", text)).split()
        trimmed = [w.lstrip("([,;:=").rstrip("()[],;:.=").split("=")[-1] for w in words]
        found += [(word, len(words) > 1) for word in trimmed]
    return found + [(joined, False) for joined in joined_paths(line)]


def _alternatives(parts: list[str]) -> bool:
    """.NET member names joined by a slash: `Parse/TryParse`, `Convert.ToInt32/ToDouble`."""
    member = parts[0].rpartition(".")[2]
    conversions = "." in parts[0] and member.startswith("To")
    return parts[1:] == ["Try" + parts[0]] or (
        conversions and all(p[:2] == "To" for p in parts[1:])
    )


def _unknown(token: str, only_mid_sentence: bool, known: frozenset[str]) -> bool:
    if not TOKEN.fullmatch(token) or token.startswith("-") or NOT_A_PATH.search(token):
        return False
    parts = [part for part in token.split("/") if part not in ("", ".", "..") and "*" not in part]
    if len(parts) < 2 or parts[0] in NOT_FOLDERS:
        return False
    if not all(re.search("[A-Za-z]", part) for part in parts):
        return False
    if all(len(part) == 1 for part in parts) or all(part.isupper() for part in parts):
        return False  # `n/a`, `s/a/b/`, `OWNER/NAME`
    if _alternatives(parts):
        return False
    own = parts[0].startswith(".") and parts[0] in known
    if parts[0] in VENDOR_TREES or own:
        return False
    evidence = (
        token.endswith("/")
        or PurePosixPath(parts[-1]).suffix != ""
        or parts[0].startswith(".")
        or any(part[:1].isupper() for part in parts)
    )
    if only_mid_sentence and not evidence:
        return False
    vendor = all(part in VENDOR_DIRS for part in parts[:-1]) and (
        parts[-1] in VENDOR_DIRS or parts[-1] in VENDOR_FILES
    )
    existing = PurePosixPath(parts[-1]).suffix and "/".join(parts[:-1]) in known
    return not vendor and not existing and "/".join(parts) not in known


def findings(line: str, path: str, known: frozenset[str]) -> list[str]:
    """Hard-coded paths of one line of the file at repo-relative `path`."""
    shipped = reaches_consumers(path)
    spelled = [*absolute_paths(line)]
    for joined in joined_paths(line):  # a root that only the joined pieces show
        spelled += [text for text in absolute_paths(joined) if text not in line]
    found = [text for text in spelled if not visibly_fake(text, shipped)]
    if shipped:
        found += [m.group() for pattern in FOLDERS for m in pattern.finditer(line)]
        suffix = PurePosixPath(path).suffix
        joined = set(joined_paths(line))  # a join call spells a path, whatever its words
        found += [
            token
            for token, prose in _candidates(REPO_SLUG.sub("", line), suffix)
            if _unknown(token, prose, known) and (token in joined or not _word_pair(token))
        ]
    return list(dict.fromkeys(found))
