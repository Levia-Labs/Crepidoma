"""Work on many repos at once: list, status, clone the missing ones, fast-forward pull, scan.

Usage: repos_cli.py list|status|clone|pull [--file F] [--only NAME] [--report F]
       repos_cli.py scan DIR [--apply] [--depth N] [--file F]
Exit: 0 ok, 1 a repo failed, was skipped or nothing is listed, 2 usage, 3 scan preview only.
"""

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import repos_git
import repos_list
import repos_scan

SHOWN = 18
Row = tuple[str, str, str]  # state, name, detail


def emit(rows: list[str], summary: str, report: str | None) -> None:
    for line in rows[:SHOWN]:
        print(line)
    if len(rows) > SHOWN:
        print(f"... {len(rows) - SHOWN} more (--report FILE)")
    if report:
        text = "".join(f"{line}\n" for line in [*rows, summary])
        Path(report).write_text(text, encoding="utf-8", errors="backslashreplace", newline="\n")
    print(summary)


def _status(repo: repos_list.Repo, fetch: bool) -> Row:
    found = repos_git.status(repo.path, fetch)
    sync = (
        f"ahead {found.ahead} behind {found.behind}" if found.ahead is not None else "no upstream"
    )
    detail = f"{found.branch}  {sync}  uncommitted {found.uncommitted}  stash {found.stashes}"
    noted = found.ahead or found.behind or found.uncommitted or found.stashes
    return ("changed" if noted else "clean"), repo.name, detail


def _work(command: str, repo: repos_list.Repo, fetch: bool) -> Row:
    """One repo; every failure becomes its own row so the others still run."""
    try:
        if repo.problem:
            return "failed", repo.name, repo.problem
        if command == "status":
            return _status(repo, fetch)
        if command == "clone":
            state, detail = repos_git.clone(repo)
        else:
            state, detail = repos_git.pull(repo.path)
        return state, repo.name, detail
    except (repos_git.GitError, OSError) as error:
        return "failed", repo.name, str(error)


STATES = {
    "status": ("changed", "clean", "failed"),
    "clone": ("cloned", "present", "failed"),
    "pull": ("updated", "current", "skipped", "failed"),
}
ORDER = ("failed", "skipped", "changed", "updated", "cloned", "clean", "current", "present")


def run_each(args: argparse.Namespace, repos: list[repos_list.Repo]) -> int:
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        rows = list(pool.map(lambda repo: _work(args.command, repo, args.fetch), repos))
    rows.sort(key=lambda row: ORDER.index(row[0]))
    lines = [f"{name}: {detail or state}  [{state}]" for state, name, detail in rows]
    counts = ", ".join(
        f"{state} {sum(row[0] == state for row in rows)}" for state in STATES[args.command]
    )
    emit(lines, f"repos:{args.command}: {len(rows)} repos - {counts}", args.report)
    return int(any(row[0] in ("failed", "skipped") for row in rows))


def show_list(args: argparse.Namespace, repos: list[repos_list.Repo], source: Path) -> int:
    lines = []
    for repo in repos:
        state = "present" if repos_git.is_checkout(repo.path) else "missing"
        state = f"invalid: {repo.problem}" if repo.problem else state
        url = repos_list.strip_credentials(repo.url) or "-"
        lines.append(f"{repo.name}  [{state}]  {repo.path}  {url}")
    emit(lines, f"repos:list: {len(repos)} repos from {source}", args.report)
    return int(any(repo.problem for repo in repos))


def scan(args: argparse.Namespace, source: Path) -> int:
    root = Path(args.directory).expanduser()
    if not root.is_dir():
        print(f"repos:scan: not a folder: {root}", file=sys.stderr)
        return 2
    added, present = repos_scan.new_entries(root, args.depth, repos_list.load(source))
    if not added:
        if present:
            print(f"repos:scan: nothing to add, {present} already listed in {source}")
            return 0
        print(f"repos:scan: no git checkout within {args.depth} folders of {root}")
        return 1
    repos_list.check_writable(source)
    lines = [f"{item['path']}  {item.get('url', '(no remote)')}" for item in added]
    if not args.apply:
        summary = (
            f"repos:scan: would add {len(added)} to {source} ({present} already listed); "
            "nothing written, add --apply"
        )
        emit(lines, summary, args.report)
        return 3
    repos_list.save(source, added)
    emit(lines, f"repos:scan: added {len(added)} to {source}", args.report)
    return 0


def parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--file", help=f"repo list; else {repos_list.ENV}, else the per-user file")
    shared.add_argument("--report", help="write every line to a file outside any repository")
    result = argparse.ArgumentParser(prog="repos", description="Work on many repos at once.")
    commands = result.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", parents=[shared])
    listing.add_argument("--where", action="store_true", help="print where the list lives")
    for name in STATES:
        command = commands.add_parser(name, parents=[shared])
        command.add_argument("--only", action="append", help="repo name or path; repeatable")
        command.add_argument("--jobs", type=int, default=4, help="repos worked on at once")
        command.add_argument("--fetch", action="store_true", help="status: fetch first")
    scanning = commands.add_parser("scan", parents=[shared])
    scanning.add_argument("directory")
    scanning.add_argument("--apply", action="store_true", help="write what the preview showed")
    scanning.add_argument("--depth", type=int, default=4, help="folder levels searched")
    return result


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser().parse_args(argv)
    source = repos_list.list_path(args.file)
    try:
        if args.report:
            repos_list.check_writable(Path(args.report).expanduser())
        if args.command == "scan":
            return scan(args, source)
        if args.command == "list" and args.where:
            print(f"repos:list: {source}\n{repos_list.NEVER}")
            return 0
        repos = repos_list.load(source)
        if not repos:
            print(f"repos:{args.command}: no repos listed in {source}; run task repos:scan -- DIR")
            return 1
        if args.command == "list":
            return show_list(args, repos, source)
        if args.only:
            wanted = set(args.only)
            unknown = wanted - {repo.name for repo in repos} - {str(repo.path) for repo in repos}
            if unknown:
                print(f"repos: not in the list: {', '.join(sorted(unknown))}", file=sys.stderr)
                return 2
            repos = [repo for repo in repos if {repo.name, str(repo.path)} & wanted]
        return run_each(args, repos)
    except repos_list.ListError as error:
        print(f"repos: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
