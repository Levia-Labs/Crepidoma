"""Fail when a branch adds names, identifiers, words of a private repo or hard-coded paths.

Usage: scrub_hidden.py [--base REF] [--source REPO ...] [--all] [--ref REV ...] [--tag NAME ...]
[--pre-push]
[--vendor NAME ...] [--denylist FILE | --no-denylist] [--report FILE] [--top N]
scrub_hidden.py --accept WORD ... --reason TEXT [--source REPO ...]
Read: every commit the pushed refs add to the base with its messages, the index, the working
tree, untracked files, file names and the names of pushed branches and tags; --all reads every
file, and the history only with --base. --tag also reads a tag's message and tagger: a tag
pushed on its own runs no hook.
Names (`.scrub-denylist` here or in the main worktree; per --source folder, repo, product,
company, application id parts, package and root namespaces) block anywhere. So do unreadable
files, submodules of a source not checked out, identifiers and hard-coded paths.
--no-denylist is for a checkout that has none by design (CI). No denylist and no --source is an
error. A pre-push hook names one ref, so every local branch and tag the remote lacks is read.
With --source so do its environment names and the words of its own code, until --accept
records a judgement in the gitignored `.scrub-reviewed`.
Review, exit 0: ordinary-word names and other literals a source holds.
A relative path that a tree being read holds is no finding. Findings of a branch or tag that is
not checked out are announced first. The repository is the working folder's, whatever GIT_DIR says.
A `.meta` file's own id blocks only when a source holds it; the repo's own package ids pass.
`scrub:allow <reason>` on a line, or a `file:<path> [literal:<text>] scrub:allow <reason>` line
of `.scrub-allowlist`, turns a finding into `allowed: N`. Sources print as source-N.
Base: origin/main. Exit 1 on findings; 2 on a usage error or anything that cannot be read.
"""

from __future__ import annotations

import argparse
import os
import sys
import tomllib
from pathlib import Path
from typing import NamedTuple

import scrub_check
import scrub_hidden_allow as allowing
import scrub_hidden_diff as diff
import scrub_hidden_names as naming
import scrub_hidden_paths as paths
import scrub_hidden_refs as pushed
import scrub_hidden_report as report
import scrub_hidden_words as words
from scrub_hidden_report import WORD_KINDS, Finding
from scrub_hidden_scan import lookup, open_sources, scan, unread_submodules

DEFAULT_BASE = "origin/main"


class Result(NamedTuple):
    blocking: list[Finding]
    allowed: list[Finding]
    review: list[Finding]
    ordinary: list[Finding]  # names that are also ordinary words
    accepted: list[Finding]
    warnings: list[str]
    notes: list[str]
    elsewhere: list[str]  # branches and tags outside the checkout that hold findings


def vendor_names(root: Path, named: list[str]) -> frozenset[str]:
    """`--vendor` values and `[scrub] vendors` of `crepidoma.toml`."""
    config = root / "crepidoma.toml"
    if config.exists():
        listed = tomllib.loads(config.read_text(encoding="utf-8")).get("scrub", {})
        named = [*named, *listed.get("vendors", [])]
    return frozenset(words.plain(str(name)) for name in named)


def known_names(
    args: argparse.Namespace, root: Path
) -> tuple[list[words.Source], list[list[Path]], naming.Names]:
    """The sources, their vendor folders, and every name that blocks."""
    sources, third, named = open_sources(args.source, vendor_names(root, args.vendor))
    listed = None if args.no_denylist else naming.checkout_denylist(root, args.denylist)
    if listed is None and not args.no_denylist and not args.source:
        raise ValueError(
            "nothing was checked: no .scrub-denylist here or in the main worktree and no --source;"
            " run: task scrub:denylist (a checkout without one by design: --no-denylist)"
        )
    named |= set(listed or [])
    return sources, third, naming.Names(named, naming.public_identity(root))


def run(args: argparse.Namespace, root: Path) -> Result:
    base = args.base or (None if args.all else DEFAULT_BASE)
    stdin = sys.stdin.read() if args.pre_push else ""
    wanted = [*args.ref, *(f"refs/tags/{tag}" for tag in args.tag)]
    refs, published = pushed.carried(root, wanted, os.environ, stdin)
    if base:
        diff.require_base(root, base, refs)
    read = diff.all_lines if args.all else diff.added_lines
    lines = read(root, base, refs)
    if not lines and args.all:
        raise ValueError("no files to check")
    checked = len(lines)
    taggers: dict[str, str] = {}  # tag ref: who made it
    for ref in refs:
        message, tagger = diff.tag_lines(root, ref)
        taggers |= {ref: tagger} if tagger else {}
        lines += [] if base else message  # with a base the history reads it
    lines += [diff.Line(pushed.NAME_PATH, 1, name) for name in published]
    sources, third, names = known_names(args, root)
    known = paths.known_paths(diff.listed(root) + diff.untracked(root))
    allow = scrub_check.load_allowlist(root / ".scrub-allowlist")
    origins = pushed.Origins(root, refs, known)
    found, literals, spoken = scan(lines, root, origins.known, allow, names)
    found += [  # names only: the address in it is the author's own, warned about below
        Finding("name", "tagger", 1, name, (), ref, tagger)
        for ref, tagger in taggers.items()
        for name in names.found(tagger)
    ]
    common = naming.ordinary({f.text for f in found if f.kind == "name"})
    ordinary = [f for f in found if f.kind == "name" and f.text in common]
    found = [f for f in found if f.kind != "name" or f.text not in common]
    review: list[Finding] = []
    if sources:
        blocking, review = lookup(literals, spoken, sources, third, root, base)
        held = {f.text: set(names.found(f.text)) for f in blocking}
        plain = naming.ordinary(set().union(*held.values()))
        # A word that holds a blocking name is already reported as that name.
        found += [f for f in blocking if not held[f.text] - plain]
    found, allowed = allowing.split(found, lines, root)
    judged = allowing.reviewed(root)
    accepted = [f for f in found if f.kind in WORD_KINDS and f.text.casefold() in judged]
    found = [f for f in found if f not in accepted] + unread_submodules(sources)
    review = allowing.split(review, lines, root)[0]
    ordinary = allowing.split(ordinary, lines, root)[0]
    warnings = []
    if base and (own := allowing.addresses(root)):
        warnings = [
            f"warning: e-mail not in the allowed list: {address} ({number} commits)"
            for address, number in sorted(diff.emails(root, base, refs).items())
            if not scrub_check.allowed_email(address, own)
        ]
    if base and own:
        warnings += [
            f"warning: e-mail not in the allowed list: {address} (tagger)"
            for tagger in taggers.values()
            if not scrub_check.allowed_email(address := tagger.rpartition("<")[2].rstrip(">"), own)
        ]
    notes = [] if checked else [f"checked: nothing new since {base}"]
    if args.no_denylist:
        notes.append("no denylist (--no-denylist): its names were not checked")
    elif naming.checkout_denylist(root, args.denylist) is None:
        notes.append("no denylist: only the sources' own names were checked")
    elsewhere = origins.headline(f.commit for f in found)
    return Result(found, allowed, review, ordinary, accepted, warnings, notes, elsewhere)


def accept(args: argparse.Namespace, root: Path) -> int:
    reason = " ".join((args.reason or "").split())
    if len(reason) < 3:
        raise ValueError("--accept needs --reason TEXT")
    names = known_names(args, root)[2]
    refused = []
    for word in args.accept:
        held = set(names.found(word))
        why = "a name" if held - naming.ordinary(held) else allowing.refusal(word)
        refused += [f"refused: {word}: {why}"] if why else []
    if refused:
        say(refused)
        return 1
    say([f"accepted: {allowing.accept(root, args.accept, reason)}"])
    return 0


def say(output: list[str]) -> None:
    if output:
        encoding = sys.stdout.encoding or "utf-8"  # a Windows console cannot print every literal
        print("\n".join(output).encode(encoding, "replace").decode(encoding))


def show(result: Result, args: argparse.Namespace) -> None:
    written = None
    wordy = [f for f in result.blocking if f.kind in WORD_KINDS]
    hard = [f for f in result.blocking if f.kind not in WORD_KINDS]
    if args.report or result.review or len({f.text for f in wordy}) > args.top:
        rows = [("", result.blocking), ("allowed ", result.allowed)]
        rows += [("accepted ", result.accepted), ("review-name ", result.ordinary)]
        written = report.write_report(args.report, [*rows, ("review ", result.review)])
    output = result.elsewhere + report.summary(hard, args.top)
    output += report.word_lines(wordy, args.top)
    output += report.name_review_lines(result.ordinary, args.top)
    if result.allowed:
        output.append(f"allowed: {len(result.allowed)}")
    if result.accepted:
        output.append(f"accepted: {len(result.accepted)}")
    if result.review:
        count = len({f.text for f in result.review})
        output.append(f"review: {count} (report: {written.as_posix()})")
    elif written and not args.report:
        output.append(f"report: {written.as_posix()}")
    say(output + result.warnings + result.notes)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--base")
    parser.add_argument("--source", type=Path, nargs="+", action="extend", default=[])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--ref", action="append", default=[], help="another ref to be pushed")
    parser.add_argument("--tag", action="append", default=[], help="a tag about to be pushed")
    parser.add_argument("--pre-push", action="store_true", help="read pushed refs from stdin")
    parser.add_argument("--vendor", action="append", default=[], help="a known foreign vendor")
    listing = parser.add_mutually_exclusive_group()
    listing.add_argument("--denylist", type=Path)
    listing.add_argument("--no-denylist", action="store_true", help="CI: there is none here")
    parser.add_argument("--accept", nargs="+", action="extend", metavar="WORD", default=[])
    parser.add_argument("--reason")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--top", type=int, default=17)
    args = parser.parse_args(argv)
    try:
        pushed.own_repository(os.environ, Path.cwd())
        root = Path(diff.git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        if args.accept:
            return accept(args, root)
        result = run(args, root)
        show(result, args)
    except (ValueError, OSError) as error:
        print(f"scrub_hidden: {error}", file=sys.stderr)
        return 2
    return 1 if result.blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
