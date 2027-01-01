"""What pre-commit receives from the patched hook: its stdin, arguments and exit code."""

from __future__ import annotations

import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import hook_fixup
import pytest
from hook_repo import hook_path, install, isolate, make

pytestmark = pytest.mark.slow
# Git for Windows runs the hook with its sh; `bash` on PATH there may be another system's.
SHELL = shutil.which("sh" if sys.platform == "win32" else "bash")
FAKE = b"""#!/usr/bin/env sh
here=$(dirname "$0")
printf '%s\\n' "$@" >"$here/args"
cat >"$here/stdin"
exit 7
"""


@pytest.fixture(scope="module")
def hook(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The installed hook, with pre-commit swapped for a recorder."""
    if SHELL is None:
        pytest.skip("no shell on PATH to run the hook with")
    tmp_path = tmp_path_factory.mktemp("stdin")
    with pytest.MonkeyPatch.context() as patch:
        isolate(tmp_path, patch)
        work = make(tmp_path)
        install(work)
    fake = tmp_path / "fake pre-commit"
    fake.write_bytes(FAKE)
    fake.chmod(0o755)
    path = hook_path(work)
    line = f"INSTALL_PYTHON='{fake.as_posix()}'".encode()
    text, count = re.subn(rb"INSTALL_PYTHON=[^\r\n]*", lambda _: line, path.read_bytes())
    assert count == 1
    path.write_bytes(text)
    return path


def push(hook: Path, stdin: bytes) -> tuple[int, bytes | None]:
    """Run the hook; return its exit code and what pre-commit read, None when not started."""
    seen = hook.parents[3] / "stdin"
    seen.unlink(missing_ok=True)
    done = subprocess.run(
        [SHELL, hook.as_posix(), "origin", "https://example.com/o r.git"],
        input=stdin,
        capture_output=True,
        cwd=hook.parents[2],
    )
    return done.returncode, seen.read_bytes() if seen.exists() else None


def ref_line(rng: random.Random, deleted: bool, width: int) -> bytes:
    def oid() -> str:
        return "".join(rng.choice("0123456789abcdef") for _ in range(width - 1)) + "1"

    name = "".join(rng.choice("abc-_/$'\"`;&%0") for _ in range(rng.randrange(1, 9)))
    # git writes the source as typed, so an update's may hold spaces and zeros.
    spaced = f"HEAD^{{/{name} {'0' * width} {name}}}"
    local = "(delete)" if deleted else rng.choice((f"refs/heads/{name}", spaced))
    return f"{local} {'0' * width if deleted else oid()} refs/heads/{name} {oid()}\n".encode()


@pytest.mark.parametrize("seed", range(12))
def test_only_deletion_lines_are_dropped(hook: Path, seed: int) -> None:
    rng = random.Random(seed)  # noqa: S311 - seeded test data, not cryptography
    width = rng.choice((40, 64))
    kinds = [rng.random() < 0.4 for _ in range(rng.randrange(1, 6))]
    lines = [ref_line(rng, deleted, width) for deleted in kinds]
    kept = b"".join(x for x, deleted in zip(lines, kinds, strict=True) if not deleted)
    assert push(hook, b"".join(lines)) == ((7, kept) if kept else (0, None))
    assert (hook.parents[3] / "args").exists() or not kept


@pytest.mark.parametrize("width", [40, 64])
def test_a_push_of_deletions_only_exits_0(hook: Path, width: int) -> None:
    rng = random.Random(width)  # noqa: S311 - seeded test data, not cryptography
    stdin = b"".join(ref_line(rng, True, width) for _ in range(3))
    assert push(hook, stdin) == (0, None)


def test_empty_stdin_and_arguments_are_unchanged(hook: Path) -> None:
    assert push(hook, b"") == (7, b"")
    args = (hook.parents[3] / "args").read_text(encoding="utf-8").splitlines()
    assert args[:2] == ["-mpre_commit", "hook-impl"]
    assert args[-3:] == ["--", "origin", "https://example.com/o r.git"]
    assert Path(args[args.index("--hook-dir") + 1]).name == "hooks"


ZERO = "0" * 64
OLD = "1" * 64


@pytest.mark.parametrize(
    "line",
    [
        f"HEAD^{{/bump 0 to 1}} {OLD} refs/heads/x {OLD}",
        f"HEAD^{{/set (delete) {ZERO}}} {OLD} refs/heads/x {OLD}",
        f"(delete) {'0' * 39} refs/heads/x {OLD}",
        f"(delete) {'0' * 41} refs/heads/x {OLD}",
        f"refs/heads/x {ZERO} refs/heads/x {OLD}",
        f"x (delete) {ZERO} refs/heads/x {OLD}",
        f"(delete) {ZERO} {OLD}",
        f"{ZERO}",
    ],
)
def test_only_the_line_git_writes_for_a_deletion_is_dropped(hook: Path, line: str) -> None:
    assert push(hook, f"{line}\n".encode()) == (7, f"{line}\n".encode())


BROKEN = {
    "no temporary file": ("mktemp() { return 1; }", "mktemp"),
    "temporary folder gone": ("mktemp() { echo /nonexistent/refs; }", "cat could not save"),
    "cat fails": ("cat() { command cat; return 1; }", "cat could not save"),
    "input cut off": ("cat() { head -c 90; }", "cut off"),
    "printf fails": ("printf() { return 1; }", "printf could not copy"),
    "printf writes nothing": ("printf() { :; }", "incomplete"),
    "wc fails": ("wc() { return 1; }", "wc could not count"),
}


@pytest.mark.parametrize("case", BROKEN)
@pytest.mark.parametrize("deletions_only", [False, True])
def test_any_failure_stops_the_push(hook: Path, case: str, deletions_only: bool) -> None:
    sabotage, cause = BROKEN[case]
    if deletions_only and case.startswith("printf"):
        pytest.skip("a push of deletions copies no line")
    rng = random.Random(case)  # noqa: S311 - seeded test data, not cryptography
    stdin = b"".join(ref_line(rng, deletions_only or n == 0, 64) for n in range(2))
    broken = hook.with_name("pre-push.broken")
    begin = hook_fixup.BEGIN.encode()
    broken.write_bytes(hook.read_bytes().replace(begin, sabotage.encode() + b"\n" + begin, 1))
    broken.chmod(0o755)
    seen = hook.parents[3] / "stdin"
    seen.unlink(missing_ok=True)
    done = subprocess.run(
        [SHELL, broken.as_posix(), "origin", "url"],
        input=stdin,
        capture_output=True,
        cwd=hook.parents[2],
    )
    assert done.returncode == 1 and not seen.exists()
    said = done.stderr.decode(errors="replace")
    assert "pre-push stopped: " in said and cause in said


def test_an_unterminated_deletion_is_not_taken_for_a_whole_push(hook: Path) -> None:
    assert push(hook, f"(delete) {ZERO} refs/heads/x {OLD}".encode()) == (1, None)
