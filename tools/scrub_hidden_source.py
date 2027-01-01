"""Count in how many tracked text files of a repo each literal occurs. Read-only.

Usage: imported by `scrub_hidden.py`.
Uncommitted and untracked files of a repo count beside its indexed blobs.
One pass over the indexed blobs (`git cat-file --batch`) in parallel processes. `git grep -F -f`
is not used: it tries each pattern on each line, so its time grows with the number of patterns.
A literal matches on a word edge only, so a number is not found inside a longer one.
Checked-out submodules of a repo are read with it.
"""

from __future__ import annotations

import contextlib
import functools
import os
import subprocess
import threading
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from scrub_hidden_match import Matcher

CHUNK = 500

_CACHE: dict[str, object] = {}


def env_without_git() -> dict[str, str]:
    """The environment without GIT_* names, so a running hook cannot redirect to its own repo."""
    return {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


class SourceError(ValueError):
    """A repo cannot be read in full; the message holds no path."""


def blobs(repo: str, shas: list[bytes]):
    """Yield the content of each object, streamed from one `git cat-file --batch`."""
    process = subprocess.Popen(
        ["git", "-C", repo, "cat-file", "--batch"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=env_without_git(),
    )

    def feed() -> None:
        with contextlib.suppress(OSError):
            process.stdin.write(b"".join(sha + b"\n" for sha in shas))
            process.stdin.close()

    writer = threading.Thread(target=feed)
    writer.start()
    for _ in shas:
        header = process.stdout.readline().split()
        if len(header) != 3:
            process.kill()
            raise SourceError("unreadable blob")
        yield process.stdout.read(int(header[2]) + 1)[:-1]
    writer.join()
    process.stdout.close()
    if process.wait() != 0:
        raise SourceError("git cat-file failed")


def _matcher(words: tuple[bytes, ...], fold: bool) -> Matcher:
    if _CACHE.get("key") != (words, fold):
        _CACHE.update(key=(words, fold), matcher=Matcher(list(words), fold))
    return _CACHE["matcher"]


def _contents(repo: str | None, items: list, strict: bool) -> Iterable[bytes]:
    """Blobs of `repo`, or the files at the given paths when there is no repo.

    With `strict` a file that cannot be read is an error; a deleted one is not.
    """
    if repo:
        yield from blobs(repo, items)
        return
    for name in items:
        try:
            data = Path(name).read_bytes()
        except FileNotFoundError:
            continue
        except OSError:
            if strict:
                raise SourceError("unreadable file") from None
            continue
        yield data


def _scan_chunk(job: tuple[str | None, list, tuple[bytes, ...], bool, bool]) -> Counter:
    repo, items, words, fold, strict = job
    matcher = _matcher(words, fold)
    counts: Counter = Counter()
    for data in _contents(repo, items, strict):
        counts.update(matcher.file_hits(data))
    return counts


@functools.cache
def _pool(jobs: int) -> ProcessPoolExecutor:
    """One pool for the whole run: starting workers costs seconds each time."""
    return ProcessPoolExecutor(max_workers=jobs)


def _scan(
    repo: str | None,
    items: list,
    literals: set[str],
    fold: bool,
    jobs: int | None,
    strict: bool = False,
) -> dict[str, int]:
    spelled: dict[bytes, list[str]] = {}
    for text in literals:
        if text:
            key = text.encode("utf-8")
            spelled.setdefault(key.lower() if fold else key, []).append(text)
    words = tuple(sorted(spelled))
    if not words or not items:
        return {}
    starts = range(0, len(items), CHUNK)
    work = [(repo, items[i : i + CHUNK], words, fold, strict) for i in starts]
    jobs = jobs or min(os.cpu_count() or 1, 32)
    total: Counter = Counter()
    if jobs == 1 or len(work) == 1:
        for job in work:
            total.update(_scan_chunk(job))
    else:
        for counts in _pool(jobs).map(_scan_chunk, work):
            total.update(counts)
    return {text: number for word, number in total.items() for text in spelled[word]}


def tracked(
    repo: Path, ref: str | None = None, keep: Callable[[str], bool] | None = None
) -> list[tuple[str, bytes]]:
    """`(path, blob id)` of the files in the index or `ref`; ValueError outside a git repo."""
    listing = ["ls-tree", "-r", "-z", ref] if ref else ["ls-files", "-s", "-z"]
    result = subprocess.run(
        ["git", "-C", str(repo), *listing], capture_output=True, env=env_without_git()
    )
    if result.returncode != 0:
        raise SourceError("not a git repository")
    column = 2 if ref else 1
    files = []
    for entry in result.stdout.split(b"\0"):
        if not entry:
            continue
        meta, _, name = entry.partition(b"\t")
        fields = meta.split()
        path = name.decode("utf-8", "replace")
        if fields[0].startswith(b"100") and (keep is None or keep(path)):
            files.append((path, fields[column]))
    return files


def files_at_root(repo: Path) -> list[str]:
    """Tracked files of a source; ValueError unless it is a repo root that has some."""
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--is-inside-work-tree", "--show-prefix"],
        capture_output=True,
        env=env_without_git(),
    )
    if result.returncode != 0:
        raise SourceError("not a git repository")
    if result.stdout.split() != [b"true"]:
        raise SourceError("not the root of a git repository")
    entries = tracked(repo)
    if not entries:
        raise SourceError("no tracked files")
    probe = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch-check=%(objecttype)"],
        input=b"".join(sha + b"\n" for _path, sha in entries),
        capture_output=True,
        env=env_without_git(),
    )
    if probe.returncode != 0 or b" missing" in probe.stdout:
        raise SourceError("unreadable blob")
    return [path for path, _sha in entries]


def pending(repo: Path) -> list[str]:
    """Modified and untracked files that exist: what the next commit of a source may add."""
    result = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z", "-m", "-o", "--exclude-standard"],
        capture_output=True,
        env=env_without_git(),
    )
    if result.returncode != 0:
        raise SourceError("cannot list uncommitted files")
    names = {name.decode("utf-8", "replace") for name in result.stdout.split(b"\0") if name}
    return sorted(name for name in names if (repo / name).is_file())


def submodules(repo: Path, prefix: str = "") -> tuple[list[tuple[str, Path]], list[str]]:
    """`(path prefix, folder)` of every checked-out submodule, and the paths of the others."""
    listed = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-s", "-z"],
        capture_output=True,
        env=env_without_git(),
    )
    if listed.returncode != 0:
        raise SourceError("not a git repository")
    found: list[tuple[str, Path]] = []
    missing: list[str] = []
    for entry in listed.stdout.split(b"\0"):
        if not entry.startswith(b"160000 "):
            continue
        name = entry.partition(b"\t")[2].decode("utf-8", "replace")
        folder = repo / name
        if not (folder / ".git").exists():
            missing.append(prefix + name)
            continue
        found.append((f"{prefix}{name}/", folder))
        deeper, gone = submodules(folder, f"{prefix}{name}/")
        found += deeper
        missing += gone
    return found, missing


def files_with_submodules(repo: Path) -> tuple[list[str], list[str]]:
    """Tracked and pending files of a source and its submodules; the submodules not checked out."""
    files = {*files_at_root(repo), *pending(repo)}
    found, missing = submodules(repo)
    for prefix, folder in found:
        files |= {prefix + name for name, _sha in tracked(folder)}
        files |= {prefix + name for name in pending(folder)}
    return sorted(files), missing


def count(
    repo: Path,
    literals: set[str],
    ref: str | None = None,
    keep: Callable[[str], bool] | None = None,
    fold: bool = False,
    jobs: int | None = None,
) -> dict[str, int]:
    """`{literal: number of text files that hold it}` for the literals that occur.

    Without a `ref` uncommitted files and checked-out submodules count too.
    """
    found: Counter = Counter()
    for prefix, folder in [("", repo), *(submodules(repo)[0] if ref is None else [])]:
        inside = None if keep is None else lambda name, prefix=prefix: keep(prefix + name)
        shas = [sha for _path, sha in tracked(folder, ref, inside)]
        found.update(_scan(str(folder), shas, literals, fold, jobs))
        if ref is None:
            dirty = [str(folder / n) for n in pending(folder) if inside is None or inside(n)]
            found.update(_scan(None, dirty, literals, fold, jobs, strict=True))
    return dict(found)


def present(
    files: list[Path],
    literals: set[str],
    fold: bool = False,
    jobs: int | None = None,
    least: int = 1,
) -> set[str]:
    """The literals that occur in at least `least` of these files, tracked or not."""
    found = _scan(None, [str(file) for file in files], literals, fold, jobs)
    return {text for text, number in found.items() if number >= least}
