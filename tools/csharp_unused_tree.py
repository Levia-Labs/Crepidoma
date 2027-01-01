"""The repository as csharp:unused:check reads it: the index for staged deletions, else the disk.

Usage: imported by csharp_unused.py and csharp_unused_assets.py; no command line of its own.
Paths are relative to the top of the repository, submodules and nested repositories included;
local packages outside it keep their absolute path and are read from disk.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import csharp_decls as decls
import csharp_source as cs
from csharp_text import decode

# The first line of a pointer that stands in for a large file.
LFS = "version https://git-lfs"  # scrub:allow LFS header
CHUNK = 200  # names per git call, to stay under the command line limit


class Tree:
    def __init__(self, root: Path) -> None:
        self.root, self.index = root, False
        top = self._git("", "rev-parse", "--show-toplevel", at=root)
        self.git = top is not None
        self.top = Path(top.decode("utf-8").strip()).resolve() if top else root
        self.missing: dict[str, str] = {}  # path -> why it is not searched
        self.repos = ["", *self._nested("")] if self.git else []
        self.blobs: dict[str, tuple[str, str]] = {}  # path -> (repository, object) in the index

    def _git(
        self, repo: str, *args: str, data: bytes | None = None, at: Path | None = None
    ) -> bytes | None:
        folder = at or self.top / repo
        with decls.own_git(repo):  # a hook's index is the outer repository's, not a submodule's
            done = subprocess.run(
                ["git", "-C", str(folder), *args], input=data, capture_output=True, check=False
            )
        # grep answers 1 for "nothing matched"; anything above is "cannot".
        return done.stdout if done.returncode in (0, 1) else None

    def _fields(self, repo: str, *args: str) -> list[str]:
        out = self._git(repo, *args) or b""
        return [part for part in out.decode("utf-8", errors="replace").split("\0") if part]

    def _nested(self, repo: str) -> list[str]:
        """Folders, each ending in "/", of the repositories inside this one."""
        rows = self._fields(repo, "ls-files", "-z", "-s", "-o", "--exclude-standard")
        links = {row.split("\t", 1)[1] for row in rows if row.startswith("160000 ")}
        for link in links:
            if not (self.top / repo / link / ".git").exists():
                self.missing[repo + link] = "submodule not checked out"
        folders = {f"{link}/" for link in links}
        folders |= {row for row in rows if row.endswith("/") and "\t" not in row}
        found = []
        for folder in sorted(folders):
            inner = repo + folder
            if (self.top / inner / ".git").exists():
                found += [inner, *self._nested(inner)]
        return found

    def split(self, path: str) -> tuple[str, str]:
        """(repository that holds the path, path inside it)."""
        repo = max((r for r in self.repos if path.startswith(r)), key=len, default="")
        return repo, path[len(repo) :]

    def _outside(self, suffixes: list[str]) -> list[str]:
        if not cs.layout.is_unity(self.root):
            return []
        wanted = tuple(f".{suffix}" for suffix in suffixes)
        return [
            (folder / name).as_posix()
            for folder, names in cs.layout.local_package_files(self.root)
            if not folder.is_relative_to(self.top)
            for name in names
            if name.endswith(wanted)
        ]

    def files(self, suffixes: list[str]) -> list[str]:
        patterns = [f"*.{suffix}" for suffix in suffixes]
        if not self.git:
            return [*cs.list_files(self.top, patterns), *self._outside(suffixes)]
        found = []
        if not self.index:  # the repositories are known: list_files would look for them again
            ask = ("ls-files", "-z", "-c", "-o", "--exclude-standard", "--", *patterns)
            for repo in self.repos:
                names = dict.fromkeys(repo + name for name in self._fields(repo, *ask))
                found += [name for name in names if (self.top / name).is_file()]
                for row in self._fields(repo, "ls-files", "-z", "-t", "--", *patterns):
                    path = repo + row[2:]
                    if row.startswith("S ") and not (self.top / path).is_file():
                        self.missing[path] = "outside the sparse checkout"
            return [*found, *self._outside(suffixes)]
        for repo in self.repos:
            for row in self._fields(repo, "ls-files", "-z", "-s", "--", *patterns):
                (mode, sha, _), path = row.split("\t", 1)[0].split(), row.split("\t", 1)[1]
                if mode != "160000":
                    self.blobs[repo + path] = repo, sha
                    found.append(repo + path)
        return [*found, *self._outside(suffixes)]

    def _objects(self, repo: str, names: list[str]) -> list[bytes | None]:
        """The content of each object git knows by one of these names, through one process."""
        asked = "".join(f"{name}\n" for name in names).encode("utf-8")
        out = self._git(repo, "cat-file", "--batch", data=asked) or b""
        found, at = [], 0
        for _ in names:
            end = out.find(b"\n", at)
            head = out[at:end].split()
            if end < 0 or len(head) != 3 or not head[2].isdigit():
                found.append(None)
                at = end + 1
                continue
            size = int(head[2])
            found.append(out[end + 1 : end + 1 + size])
            at = end + size + 2
        return found

    def contents(self, paths: list[str]) -> dict[str, bytes | None]:
        """Each file as it will be committed, else as it is on disk; None when unreadable."""
        found: dict[str, bytes | None] = {}
        indexed: dict[str, list[str]] = {}
        for path in paths:
            if path in self.blobs:
                indexed.setdefault(self.blobs[path][0], []).append(path)
                continue
            try:
                found[path] = (self.top / path).read_bytes()
            except OSError:
                found[path] = None
        for repo, names in indexed.items():
            shas = [self.blobs[name][1] for name in names]
            found.update(zip(names, self._objects(repo, shas), strict=True))
        return found

    def committed(self, path: str) -> str | None:
        """The file on disk in named mode, else as last committed."""
        here = self.top / path
        if not self.index and here.is_file():
            data = here.read_bytes()
        else:
            repo, rel = self.split(path)
            data = self._objects(repo, [f"HEAD:{rel}"])[0] if self.git else None
        if data is None:
            return None
        text, problem = decode(data)
        if problem:
            self.missing[path] = problem
        return text

    def ignored(self, folders: list[str]) -> None:
        """Notes the C# git ignores under these folders: compiled here, and never searched."""
        for repo in self.repos:
            inside = [f[len(repo) :] for f in folders if f.startswith(repo)]
            specs = [f"{cs.literal(folder)}*.cs" for folder in inside]
            if specs:
                ask = ("ls-files", "-z", "-o", "-i", "--exclude-standard", "--", *specs)
                for name in self._fields(repo, *ask):
                    if not set(Path(name).parts) & set(cs.layout.GENERATED):
                        self.missing[repo + name] = "ignored by git"

    def changes(self) -> tuple[list[str], list[tuple[str, str]], list[str]] | None:
        """(deleted, renamed, submodules) as staged, by git's own rename detection."""
        if not self.git:
            return None
        gone: list[str] = []
        renamed: list[tuple[str, str]] = []
        modules: list[str] = []
        ask = ("diff", "--cached", "--raw", "-z", "-M", "--no-abbrev", "--ignore-submodules=none")
        for repo in self.repos:
            fields = self._fields(repo, *ask, "--diff-filter=DMRT")
            while fields:
                old, new, _, _, status = fields.pop(0).lstrip(":").split()
                path = repo + fields.pop(0)
                target = repo + fields.pop(0) if status.startswith("R") else path
                if "160000" in (old, new):
                    modules.append(path)
                elif status.startswith("R"):
                    renamed.append((path, target))
                elif status[0] in "DT":
                    gone.append(path)
        return gone, renamed, modules

    def _searched(self, suffixes: list[str], needle: str) -> tuple[list[tuple], set[str]]:
        """git grep's matching lines, and every file it read as text."""
        where = ["--cached"] if self.index else []
        patterns = ["--", *(f"*.{suffix}" for suffix in suffixes)]
        rows: list[tuple[str, int, str]] = []
        read: set[str] = set()
        for repo in self.repos:
            listed = self._git(repo, "grep", *where, "-I", "-z", "-l", "-e", "", *patterns)
            hit = self._git(repo, "grep", *where, "-I", "-z", "-n", "-E", "-e", needle, *patterns)
            if listed is None or hit is None:
                continue
            read |= {repo + name.decode("utf-8", "replace") for name in listed.split(b"\0") if name}
            for row in hit.decode("utf-8", errors="replace").split("\n"):
                parts = row.split("\0", 2)
                if len(parts) == 3:
                    rows.append((repo + parts[0], int(parts[1]), parts[2]))
        return rows, read

    def grep(self, needles: list[str], suffixes: list[str]) -> tuple[list[tuple], dict[str, str]]:
        """Lines holding a needle or a large-file pointer, and the files that cannot be read.

        The needles are plain words and colons, searched as one alternation: git tries many
        `-e` needles one after another, which is far slower.
        """
        files = self.files(suffixes)
        rows: list[tuple[str, int, str]] = []
        read: set[str] = set()
        for at in range(0, len(needles), CHUNK):
            chunk = "|".join([LFS, *needles[at : at + CHUNK]])
            found, read = self._searched(suffixes, chunk)
            rows += found
        lost = {path: "large-file pointer" for path, _, line in rows if line.startswith(LFS)}
        either = re.compile("|".join([LFS, *needles]))
        for path, data in self.contents([name for name in files if name not in read]).items():
            if data is None:
                lost[path] = "unreadable"
                continue
            text, problem = decode(data)
            if text.startswith(LFS):
                lost[path] = "large-file pointer"
                continue
            if problem:
                lost[path] = problem
            if problem != "binary":
                lines = enumerate(text.split("\n"), 1)
                rows += [(path, number, line) for number, line in lines if either.search(line)]
        return sorted(set(rows)), lost
