"""Bump the Crepidoma submodule of several pillars to a release tag, one PR each.

Usage: bump_pillars.py TAG PILLAR... [--merge] [--submodule .crepidoma]

Per pillar, independently: refuse when dirty, off the default branch or with a dirty
submodule; fetch and fast-forward; pin via pin_pillar.pin; branch chore/crepidoma-TAG,
set stale model pins in an existing .claude/settings.json from the template; commit only
the gitlink and that file, push, open a PR with gh; with --merge squash-merge it and return
to the default branch. One receipt line per pillar. Exit 0 when every pillar is ok or
already at the tag, 1 otherwise, 2 usage.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import model_pins
import pin_pillar

sys.path.append(str(Path(__file__).resolve().parents[1] / "plugins" / "crepidoma" / "scripts"))

import program_path

NOT_FOUND = 127
Runner = Callable[[list[str], Path], tuple[int, str]]
MARKERS = ("failed", "error", "rejected", "fatal", "refusing")


class Stop(Exception):
    def __init__(self, kind: str, line: str):
        super().__init__(line)
        self.kind = kind
        self.line = line


def run_command(args: list[str], cwd: Path) -> tuple[int, str]:
    program = args[0]
    # Windows starts a bare name only as .exe, never an npm install's .cmd.
    if program == Path(program).name and not (program := program_path.find_program(program)):
        return NOT_FOUND, f"{args[0]}: not found on PATH"
    done = subprocess.run(
        [program, *args[1:]],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return done.returncode, (done.stdout + done.stderr).strip()


def decisive(output: str) -> str:
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    for line in lines:
        if any(m in line.lower() for m in MARKERS):
            return line
    return lines[-1] if lines else "no output"


def dirty_outside(porcelain: str, submodule: str) -> list[str]:
    paths = (ln.split(None, 1)[1].strip() for ln in porcelain.splitlines() if ln.strip())
    return [p for p in paths if p != submodule]


def branch_name(tag: str) -> str:
    return f"chore/crepidoma-{tag}"


def commit_message(tag: str, submodule: str) -> str:
    return f"chore(deps): bump {submodule} to {tag}"


def receipt(name: str, status: str, detail: str) -> str:
    return (
        f"{name} {status}: {detail}"
        if status in ("refused", "failed")
        else f"{name} {status} {detail}"
    )


class Bumper:
    def __init__(self, run: Runner, submodule: str = ".crepidoma"):
        self.run = run
        self.submodule = submodule

    def git(self, cwd: Path, *args: str, kind: str = "failed") -> str:
        code, out = self.run(["git", *args], cwd)
        if code:
            raise Stop(kind, decisive(out))
        return out

    def default_branch(self, pillar: Path) -> str:
        code, out = self.run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], pillar)
        return out.removeprefix("origin/") if code == 0 and out else "main"

    def check(self, pillar: Path, default: str) -> Path:
        sub = pillar / self.submodule
        if self.git(pillar, "rev-parse", "--abbrev-ref", "HEAD") != default:
            raise Stop("refused", f"not on {default}")
        extra = dirty_outside(self.git(pillar, "status", "--porcelain"), self.submodule)
        if extra:
            raise Stop("refused", f"dirty outside {self.submodule}: {extra[0]}")
        if not sub.is_dir():
            raise Stop("refused", f"submodule {self.submodule} not found")
        if self.git(sub, "status", "--porcelain"):
            raise Stop("refused", f"{self.submodule} has uncommitted changes")
        return sub

    def publish(self, pillar: Path, tag: str, default: str) -> str:
        branch, message = branch_name(tag), commit_message(tag, self.submodule)
        self.git(pillar, "checkout", "-b", branch)
        paths = [self.submodule]
        if (pillar / model_pins.SETTINGS).is_file():
            try:
                stale = model_pins.sync(pillar, model_pins.template_pins(), write=True)
            except ValueError:
                raise Stop(
                    "failed", f"{model_pins.SETTINGS.as_posix()} is not valid JSON"
                ) from None
            if stale:
                paths.append(model_pins.SETTINGS.as_posix())
        self.git(pillar, "commit", "-m", message, "--", *paths)
        self.git(pillar, "push", "-u", "origin", branch)
        code, out = self.run(
            ["gh", "pr", "create", "--base", default, "--head", branch, "--title", message,
             "--body", f"Pins the Crepidoma submodule to {tag}."],
            pillar,
        )  # fmt: skip
        if code:
            raise Stop("failed", decisive(out))
        return out.splitlines()[-1].strip()

    def merge(self, pillar: Path, url: str, default: str, tag: str) -> None:
        code, out = self.run(["gh", "pr", "merge", url, "--squash", "--delete-branch"], pillar)
        if code:
            raise Stop("failed", decisive(out))
        self.git(pillar, "checkout", default)
        self.git(pillar, "pull", "--ff-only", "origin", default)
        self.git(pillar, "submodule", "update", "--init", self.submodule)
        self.run(["git", "branch", "-D", branch_name(tag)], pillar)

    def bump(self, pillar: Path, tag: str, merge: bool) -> str:
        name = pillar.resolve().name
        try:
            default = self.default_branch(pillar)
            sub = self.check(pillar, default)
            self.git(pillar, "fetch", "origin")
            self.git(pillar, "merge", "--ff-only", f"origin/{default}")
            self.git(sub, "fetch", "--tags", "origin")
            old = self.git(sub, "rev-parse", "HEAD")
            try:
                target = self.git(sub, "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}")
            except Stop:
                raise Stop("refused", f"tag {tag} not found in {self.submodule}") from None
            if old == target:
                return f"{name} already at {tag}"
            try:
                pin_pillar.pin(pillar, tag, self.submodule)
            except pin_pillar.Refusal as exc:
                raise Stop("refused", str(exc).removeprefix("refusing: ")) from None
            url = self.publish(pillar, tag, default)
            if merge:
                self.merge(pillar, url, default, tag)
            return f"{name} ok {old[:7]} -> {tag} {url}" + (" merged" if merge else "")
        except Stop as stop:
            return receipt(name, stop.kind, stop.line)


def bump_all(
    pillars: list[Path],
    tag: str,
    merge: bool,
    run: Runner = run_command,
    submodule: str = ".crepidoma",
) -> tuple[list[str], int]:
    bumper = Bumper(run, submodule)
    lines = [bumper.bump(p, tag, merge) for p in pillars]
    bad = [ln for ln in lines if " refused: " in ln or " failed: " in ln]
    return lines, 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tag")
    parser.add_argument("pillars", nargs="+", type=Path)
    parser.add_argument("--merge", action="store_true")
    parser.add_argument("--submodule", default=".crepidoma")
    args = parser.parse_args(argv)
    if not pin_pillar.valid_tag(args.tag):
        print(f"refusing: tag {args.tag!r} does not match vX.Y.Z", file=sys.stderr)
        return 2
    lines, code = bump_all(args.pillars, args.tag, args.merge, submodule=args.submodule)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
