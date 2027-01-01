"""Words only a private source's own code knows, and which other literals are worth a look.

Usage: imported by `scrub_hidden.py`.
A word is distinctive when it is CamelCase, snake_case, kebab-case or a comment marker, a
source's own code holds it, and the base, the Python standard library, every vendor folder of
the sources and any unrelated source do not.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sysconfig
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import denylist
import scrub_hidden_source as source
from scrub_hidden_match import on_edge

COMPOUND = re.compile(
    r"(?<![A-Za-z0-9-])(?<![A-Za-z0-9]_)_*("
    r"[A-Za-z][A-Za-z0-9]*(?:[_-][A-Za-z0-9]+)+"
    r"|(?=[A-Za-z0-9]*(?:[a-z][A-Z]|[A-Z]{2}[a-z]))[A-Za-z][A-Za-z0-9]*)(?![A-Za-z0-9-])"
)
FIELD = re.compile(r"[a-z]_(?=[A-Z])")  # the Unity field prefixes `m_`, `s_`, `k_`
MARKER = re.compile(r"(?:(?://|#|/\*|<!--)\s*|[\"'])([A-Za-z][a-z0-9]{3,}):(?=[\s\"']|$)")
# In an ast-grep rule file the value of `kind:` is a tree-sitter grammar name.
GRAMMAR = re.compile(r"\bkind:\s*([a-z]+(?:_[a-z]+)+)\b")
RULE_KEYS = re.compile(r"^(?:rule|utils):", re.MULTILINE), re.compile(r"^language:", re.MULTILINE)
REGEX = re.compile(
    r"\\[bdswBDSW.()\[\]{}$^*+?|]|\(\?|\[\^|\.\*|\.\+|^\^|\)\$|\\$|\[[A-Za-z0-9]-[A-Za-z0-9]"
)
CODE_SUFFIXES = frozenset(
    [
        ".asmdef",
        ".bat",
        ".c",
        ".cfg",
        ".cjs",
        ".compute",
        ".cpp",
        ".cs",
        ".css",
        ".go",
        ".gradle",
        ".h",
        ".hlsl",
        ".html",
        ".ini",
        ".java",
        ".js",
        ".json",
        ".jsx",
        ".kt",
        ".mjs",
        ".php",
        ".ps1",
        ".py",
        ".rb",
        ".rs",
        ".sh",
        ".shader",
        ".sql",
        ".swift",
        ".toml",
        ".ts",
        ".tsx",
        ".uss",
        ".uxml",
        ".yaml",
        ".yml",
    ]
)
# Folder names the package managers fix.
INSTALLED = frozenset({"node_modules", "site-packages"})
# Package scopes their vendors document: Unity, Google, Microsoft, NuGet.
VENDORS = frozenset({"unity", "unity3d", "google", "microsoft", "nuget"})
# A name that this many standard library files use is a dictionary word, not a coined one.
ORDINARY_FILES = 5
PROJECT_MARKERS = frozenset(
    {"ProjectVersion.txt", "package.json", "pyproject.toml", "requirements.txt"}
)
COMPANY = re.compile(r"^\s*companyName:[ \t]*(\S.*?)\s*$", re.MULTILINE)
# The vendor part of a reverse-domain name: an application identifier or a manifest's name.
BUNDLE = re.compile(r"^\s+\w+:[ \t]*com\.([\w-]+)\.[\w.-]+\s*$", re.MULTILINE)
PACKAGE_NAME = re.compile(r'"name"\s*:\s*"[a-z]+\.([\w-]+)\.[\w.-]+"')


def words(line: str) -> set[str]:
    """Compound words and comment markers of one line, field names also without prefix."""
    found = {m[1].rstrip("_") for m in COMPOUND.finditer(line)}
    found |= {w[2:] for w in found if FIELD.match(w) and COMPOUND.fullmatch(w[2:])}
    return {w for w in found if len(w) >= 5} | {m[1] for m in MARKER.finditer(line)}


def grammar_names(root: Path, path: str, text: str) -> set[str]:
    """The `kind:` values of a line of an ast-grep rule file; of any other file, none."""
    if not path.endswith((".yml", ".yaml")) or not GRAMMAR.search(text):
        return set()
    try:
        whole = (root / path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return set(GRAMMAR.findall(text)) if all(key.search(whole) for key in RULE_KEYS) else set()


def reviewable(text: str) -> bool:
    """False for regex fragments and for strings that are mostly punctuation."""
    return len(re.findall(r"[^\W_]", text)) >= 3 and not REGEX.search(text)


def plain(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def is_other_vendor(manifest: Path, own: set[str]) -> bool:
    """A reverse-domain package name whose vendor and author are none of ours."""
    try:
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        labels = str(data["name"]).split(".")
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if len(labels) < 3 or not own - {""}:  # unknown counts as our own
        return False
    author = data.get("author")
    author = author.get("name", "") if isinstance(author, dict) else author or ""
    return not {plain(labels[1]), plain(str(author))} & (own - {""})


def is_known_foreign(manifest: Path, own: set[str], vendors: frozenset[str]) -> bool:
    """An embedded package is foreign only when its vendor part is a known other vendor."""
    try:
        labels = str(json.loads(manifest.read_text(encoding="utf-8-sig"))["name"]).split(".")
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return len(labels) >= 3 and plain(labels[1]) in (VENDORS | vendors) - own


class Source:
    """One private repo: who owns it, what is its own code and what a vendor put there."""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.files, self.missing = source.files_with_submodules(repo)
        origin = denylist.remote_slug(repo)
        self.owner = plain(origin.split("/")[0]) if origin else ""
        self.roots = {""}
        for file in self.files:
            path = PurePosixPath(file)
            if path.name in PROJECT_MARKERS and not INSTALLED & set(path.parts):
                up = 2 if path.name == "ProjectVersion.txt" else 1
                self.roots.add(path.parents[up - 1].as_posix().removeprefix("."))

    def companies(self) -> set[str]:
        """Owner, company and the vendor part of the application identifier and root manifest."""
        names = {self.owner}
        for file in self.files:
            settings = file.endswith("ProjectSettings/ProjectSettings.asset")
            if not settings and file != "package.json":  # deeper ones may be a vendor's
                continue
            try:
                text = (self.repo / file).read_text(encoding="utf-8-sig", errors="replace")
            except FileNotFoundError:
                continue
            if settings:
                names.update(plain(name) for name in COMPANY.findall(text) + BUNDLE.findall(text))
            else:
                names.update(plain(name) for name in PACKAGE_NAME.findall(text))
        return names - {""}

    def third_party(self, own: set[str], vendors: frozenset[str] = frozenset()) -> list[Path]:
        """Folders another vendor filled: installed packages and known foreign embedded ones."""
        found: set[Path] = set()
        for root in sorted(self.roots):
            base = self.repo / root
            found.add(base / "node_modules")
            found.update(base.glob("*/Lib/site-packages"))  # scrub:allow CPython venv layout
            found.update(base.glob("*/lib/*/site-packages"))  # scrub:allow CPython venv layout
            cached = base.glob("Library/PackageCache/*/package.json")
            found.update(m.parent for m in cached if is_other_vendor(m, own))
            embedded = base.glob("Packages/*/package.json")
            found.update(m.parent for m in embedded if is_known_foreign(m, own, vendors))
        for file in self.files:
            path = PurePosixPath(file)
            if path.name == "package.json" and is_known_foreign(self.repo / file, own, vendors):
                found.add(self.repo / path.parent)
        return sorted(folder for folder in found if folder.is_dir() and folder != self.repo)

    def code_filter(self, third: list[Path]) -> Callable[[str], bool]:
        prefixes = tuple(f.relative_to(self.repo).as_posix() + "/" for f in third)

        def keep(file: str) -> bool:
            path = PurePosixPath(file)
            return (
                path.suffix.lower() in CODE_SUFFIXES
                and not INSTALLED & set(path.parts)
                and not file.startswith(prefixes)
            )

        return keep


def _about_the_project(name: str) -> bool:
    """Package manager and tool state in a vendor folder: it repeats the project's own names.

    Dot entries (npm, pnpm, Yarn, Vite and other caches), PEP 610 `direct_url.json` and the
    finders of editable installs. pnpm keeps real packages in `.pnpm`.
    """
    hidden = name.startswith(".") and name != ".pnpm"
    return hidden or name == "direct_url.json" or name.startswith("__editable__")


def _linked(path: Path) -> bool:
    """A link or junction: a workspace package or an editable install points back to a source."""
    return path.is_symlink() or path.is_junction()


def code_files(folders: list[Path], skip: frozenset[str] = frozenset()) -> list[Path]:
    found = []
    for folder in folders:
        for root, names, files in os.walk(folder):
            names[:] = [
                name
                for name in names
                if name not in skip
                and not _about_the_project(name)
                and not _linked(Path(root, name))
            ]
            found += [
                Path(root) / name
                for name in files
                if Path(name).suffix.lower() in CODE_SUFFIXES
                and not _about_the_project(name)
                and not Path(root, name).is_symlink()
            ]
    return found


def tool_folders() -> list[Path]:
    """Documentation the installed git and npm ship: their words are vendor words."""
    found = []
    if shutil.which("git"):
        shown = subprocess.run(["git", "--html-path"], capture_output=True, text=True)
        found += [Path(shown.stdout.strip())] if shown.stdout.strip() else []
    if npm := shutil.which("npm"):
        here = Path(npm).resolve()
        places = [here.parent, here.parent.parent / "lib"]
        found += [place / "node_modules" / "npm" for place in places]  # scrub:allow npm's layout
        found += [folder for folder in here.parents if folder.name == "npm"]
    return [folder for folder in found if folder.is_dir()]


def _stdlib_files() -> list[Path]:
    stdlib = Path(sysconfig.get_paths()["stdlib"])
    return code_files([stdlib], INSTALLED | {"__pycache__"})


def dictionary_words(candidates: set[str]) -> set[str]:
    """The candidates common enough in the standard library to be ordinary English words."""
    return source.present(_stdlib_files(), candidates, fold=True, least=ORDINARY_FILES)


def vendor_words(third: list[Path], candidates: set[str]) -> set[str]:
    """The candidates that the standard library, a vendor folder, git or npm also uses."""
    known = source.present(_stdlib_files(), candidates, fold=True)
    rest = code_files([*third, *tool_folders()])
    return known | source.present(rest, candidates - known, fold=True)


def words_of_source(opened: Source, third: list[Path], candidates: set[str]) -> dict[str, int]:
    """`{word: files}` for the candidates in one source's own code or file names."""
    found = source.count(opened.repo, candidates, keep=opened.code_filter(third), fold=True)
    names = "\n".join(opened.files).lower().encode("utf-8")
    for word in candidates - found.keys():
        if on_edge(names, word.lower().encode("utf-8")):
            found[word] = 1
    return found


def distinctive(
    counts: list[dict[str, int]], vendor: set[str], candidates: set[str]
) -> dict[str, tuple[int, ...]]:
    """`{word: files per source}` for the candidates only the sources' own work explains.

    Case does not matter. A word that several private sources share still blocks.
    """
    held = set().union(*counts) & candidates - vendor
    return {word: tuple(found.get(word, 0) for found in counts) for word in held}
