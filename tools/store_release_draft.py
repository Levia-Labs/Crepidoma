"""Create a draft GitHub release from a checksummed folder through gh; never publishes.

Usage: store_release_draft.py TAG [--dir DIR] --notes FILE [--title TEXT] [--repo OWNER/NAME]
           [--gh PATH]
Runs gh only with CONFIRM=yes in the environment. DIR must pass `store:checksums verify` first;
its files and the checksum file are attached. Refused when the tag or a release for it exists.
Config [store.release]: dir, repo.
"""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from store_checksums import SUMS, parse, verify
from store_common import Parser, StoreError, emit, guarded, located, say, section

TAG = re.compile(r"(?!.*(\.\.|//))[A-Za-z0-9_][A-Za-z0-9_.+/-]{0,127}(?<![./])")
REPO = re.compile(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+")
GH_ENV = "CREPIDOMA_GH"


class GhError(RuntimeError):
    """gh failed, so nothing is known about the remote: refuse."""


def gh_call(run: Callable, gh: str, env: Mapping[str, str], *arguments: str) -> str:
    done = run(
        [gh, *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**env, "GH_PROMPT_DISABLED": "1"},
        check=False,
    )
    if done.returncode:
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        raise GhError(f"gh {arguments[0]} failed: {lines[-1] if lines else done.returncode}")
    return done.stdout


def taken(tag: str, repo: str | None, call: Callable[..., str]) -> str:
    """Why the tag cannot get a new release, or an empty string."""
    base = f"repos/{repo or '{owner}/{repo}'}"  # gh fills the braces from the current repository
    refs = call(
        "api",
        "--paginate",
        f"{base}/git/matching-refs/tags/{tag}",  # scrub:allow GitHub API route
        "--jq",
        ".[].ref",
    )
    if f"refs/tags/{tag}" in refs.splitlines():
        return f"the tag {tag} already exists"
    # The list includes drafts, which a lookup by tag can miss.
    releases = call("api", "--paginate", f"{base}/releases", "--jq", ".[].tag_name")
    return f"a release for {tag} already exists" if tag in releases.splitlines() else ""


def assets(folder: Path, sums: str) -> tuple[list[Path], list[str]]:
    """The verified files of the folder, checksum file last."""
    problems, _ = verify(folder, sums)
    if problems:
        return [], problems
    entries, _ = parse((folder / sums).read_text(encoding="utf-8-sig"))
    # gh reads "#" as the start of a label, and release assets have no folders.
    problems = [
        f"cannot be attached (folder or # in name): {name}"
        for name in entries
        if "/" in name or "#" in name
    ]
    problems += [f"empty file: {name}" for name in entries if not (folder / name).stat().st_size]
    return [folder / name for name in [*entries, sums]], problems


def main(
    argv: list[str] | None = None, *, run=subprocess.run, env: Mapping[str, str] | None = None
) -> int:
    env = os.environ if env is None else env
    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("tag", metavar="TAG")
    parser.add_argument("--dir", help="release folder ([store.release] dir)")
    parser.add_argument("--notes", required=True, help="file holding the release notes")
    parser.add_argument("--title", help="release title; the tag by default")
    parser.add_argument(
        "--repo", help="OWNER/NAME ([store.release] repo); else the current repository"
    )
    parser.add_argument("--sums", default=SUMS, help="checksum file name inside DIR")
    parser.add_argument("--gh", help="path to gh")
    parser.add_argument("--report", help="write every finding to this file")

    def body() -> int:
        args = parser.parse(argv)
        cwd = Path.cwd()
        config = section(cwd, "release")
        if not TAG.fullmatch(args.tag):
            raise StoreError("TAG may hold letters, digits and . _ + - /")
        repo = args.repo or config.get("repo")
        if repo and not REPO.fullmatch(str(repo)):
            raise StoreError("--repo or [store.release] repo must be OWNER/NAME")
        folder = located(cwd, args.dir, config.get("dir"))
        if folder is None:
            raise StoreError("--dir DIR or [store.release] dir is required")
        notes = (cwd / args.notes).resolve()
        if not notes.is_file() or not notes.read_text(encoding="utf-8", errors="replace").strip():
            raise StoreError("--notes must name a file with the release notes")
        files, problems = assets(folder, args.sums)
        if problems:
            emit(
                problems,
                f"FAIL release draft: {len(problems)} problem(s), nothing created",
                args.report,
            )
            return 1
        details = [f"tag {args.tag}, {len(files)} file(s):", *(f"  {file.name}" for file in files)]
        if env.get("CONFIRM") != "yes":
            emit(details, "not created: gh needs CONFIRM=yes", args.report)
            return 3
        gh = args.gh or env.get(GH_ENV) or shutil.which("gh", path=env.get("PATH"))
        if not gh:
            raise StoreError(f"gh not found: pass --gh, set {GH_ENV} or add it to PATH")

        def call(*arguments: str) -> str:
            return gh_call(run, gh, env, *arguments)

        command = ["release", "create", args.tag, *map(str, files), "--draft"]
        command += ["--notes-file", str(notes), "--title", args.title or args.tag]
        command += ["--repo", str(repo)] if repo else []
        try:
            reason = taken(args.tag, repo and str(repo), call)
            if reason:
                say(f"FAIL release draft: {reason}, nothing created")
                return 1
            url = call(*command).strip().splitlines()
        except GhError as error:
            say(f"FAIL release draft: {error}")
            return 1
        say(f"ok draft release, not published: {url[-1] if url else args.tag}")
        return 0

    return guarded(body)


if __name__ == "__main__":
    sys.exit(main())
