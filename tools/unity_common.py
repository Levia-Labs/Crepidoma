"""Shared parts of the unity tools: config, project, injected process access and receipts.

Usage:
    imported by the other unity_*.py tools; it has no command line of its own.

Defaults come from the `[unity]` table of an optional `crepidoma.toml`. The project is the
--project argument, `[roots] unity`, or the one folder holding Unity's version file.
"""

from __future__ import annotations

import hashlib
import os
import re
import signal
import subprocess  # fixed argv lists, never a shell
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import path_guard
import project_root
import unity_layout as layout

TIMED_OUT = 124
NOT_FOUND = 127
MAX_LINES = 20
MAX_BYTES = 1024
MAX_WIDTH = 240
SAFE_NAME = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9_.\-]| (?=[A-Za-z0-9_]))*")


class UnityError(Exception):
    """A message for the user and the exit code that goes with it."""

    def __init__(self, message: str, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


def capture(
    args: list[str], cwd: Path | None = None, timeout: float | None = None
) -> tuple[int, str]:
    """(exit code, stdout and stderr) of a short command."""
    try:
        done = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError:
        return NOT_FOUND, f"{args[0]}: not found"
    except subprocess.TimeoutExpired:
        return TIMED_OUT, f"{args[0]}: timed out"
    return done.returncode, done.stdout + done.stderr


def launch(args: list[str], timeout: float | None) -> int:
    """Exit code of a long run that logs to its own file; the run this started dies on a timeout."""
    try:
        return subprocess.run(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=False
        ).returncode
    except subprocess.TimeoutExpired:
        return TIMED_OUT


def spawn(args: list[str]) -> subprocess.Popen:
    """Start a long run that the caller watches."""
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def kill(pid: int) -> None:
    os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))


@dataclass
class Host:
    """Everything the tools ask of the machine, so tests can stand in for it."""

    env: Mapping[str, str] = field(default_factory=lambda: os.environ)
    platform: str = sys.platform
    home: Path = field(default_factory=Path.home)
    uid: Callable[[], int] | None = field(default_factory=lambda: getattr(os, "getuid", None))
    run: Callable[..., tuple[int, str]] = capture
    launch: Callable[[list[str], float | None], int] = launch
    spawn: Callable = spawn
    kill: Callable[[int], None] = kill
    opener: Callable = open
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep


def load_config() -> dict:
    return project_root.config_table(Path.cwd(), "unity")


def find_project(argument: str | None) -> Path:
    return project_root.find_root("unity", Path.cwd(), argument, flag="--project").resolve()


def cache_root(host: Host) -> Path:
    """The per-user cache folder: XDG_CACHE_HOME, the platform's own, else ~/.cache."""
    named = host.env.get("XDG_CACHE_HOME")
    if named and Path(named).is_absolute():
        return Path(named)
    if host.platform == "win32" and (local := host.env.get("LOCALAPPDATA")):
        return Path(local)
    if host.platform == "darwin":
        return host.home / "Library" / "Caches"  # scrub:allow macOS cache folder
    return host.home / ".cache"


def private(path: Path, host: Host) -> Path:
    """A folder only this user writes: a build reads files from here and from its parents."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if host.uid and (path.is_symlink() or path.stat().st_uid != host.uid()):
        raise UnityError(f"{path.as_posix()} belongs to another user: refusing to use it")
    path.chmod(0o700)
    return path


def scratch(host: Host, project: Path) -> Path:
    """One project's cache folder: logs, results and the compile cache live here."""
    digest = hashlib.sha256(str(project).encode("utf-8")).hexdigest()[:12]
    shared = private(cache_root(host) / "crepidoma", host)
    return private(shared / f"unity-{digest}", host)


def folder(
    argument: str | None, configured: object, project: Path, fallback: Callable[[], Path]
) -> Path:
    """--x-dir (from the working directory), else the config key (from the project), else cache."""
    if argument:
        return Path(argument).resolve()
    return (project / str(configured)).resolve() if configured else fallback()


def inside_project(project: Path, given: str) -> str:
    """A file argument, relative to the working directory or the project, as a project path."""
    path = Path(given.replace("\\", "/"))
    here, there = (Path.cwd() / path).resolve(), (project / path).resolve()
    # An existing file decides; a deleted one is taken from where its folder still is.
    found = next(
        (p for p in (here, there) if p.is_file() and p.is_relative_to(project)),
        here if here.is_relative_to(project) and here.parent.is_dir() else there,
    )
    if not found.is_relative_to(project):
        raise UnityError(f"{given} is outside the project")
    return found.relative_to(project).as_posix()


def editor_version(project: Path) -> str:
    path = project / layout.VERSION_FILE
    if not path.is_file():
        raise UnityError(f"no Unity project here: {path.as_posix()} is missing")
    match = re.search(r"^m_EditorVersion:\s*(\S+)", path.read_text(encoding="utf-8-sig"), re.M)
    if not match:
        raise UnityError(f"no m_EditorVersion in {path.as_posix()}")
    return safe_name(match.group(1))


def safe_name(name: str) -> str:
    """A name that may become one path segment: an assembly or an editor version."""
    if not SAFE_NAME.fullmatch(name) or ".." in name:
        raise UnityError(f"unsafe name: {name!r}")
    return name


def folder_name(name: str) -> str:
    """A company or product name as the folder of Unity's player log, never outside its parent."""
    if not name.strip(" .") or ".." in name or "/" in name or "\\" in name:
        raise UnityError(f"unsafe name: {name!r}")
    # What no Windows file name may hold; Unity puts `_` there.
    return re.sub(r'[<>:"|?*\x00-\x1f]', "_", name)


def safe_ref(ref: str) -> str:
    """A git revision that cannot be read as an option."""
    if not ref or ref.startswith("-"):
        raise UnityError(f"unsafe git revision: {ref!r}")
    return ref


def unborn(project: Path, host: Host) -> bool:
    """Whether the repository has no commit yet; git answers 1 to exactly that."""
    code, _ = host.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=project)
    return code == 1


def changed_files(
    project: Path, host: Host, against: str | None = None, staged: bool = False
) -> list[str]:
    """Paths changed in the project, relative to it: the working tree, the index or a revision.

    A rename counts under both names. In a repository without commits every file is changed.
    """
    # Without rename detection a moved file shows as the old path gone and the new one added.
    diff = ["git", "diff", "--name-only", "--no-renames", "--relative", "-z"]
    untracked = ["git", "ls-files", "--others", "--exclude-standard", "-z"]
    if staged:
        commands = [[*diff, "--cached"]]
    elif against:
        commands = [[*diff, safe_ref(against), "--"], untracked]
    elif unborn(project, host):
        commands = [["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]]
    else:
        commands = [[*diff, "HEAD", "--"], untracked]
    found: set[str] = set()
    for command in commands:
        code, output = host.run(command, cwd=project)
        if code:
            raise UnityError(f"git failed: {output.strip()[:200]}")
        found.update(part for part in output.split("\0") if part)
    return sorted(found)


def seconds(flag: int | None, config: dict, key: str) -> int | None:
    """A duration: the argument, else `[unity] <key>`, else None. There is no built-in value."""
    value = config.get(key) if flag is None else flag
    if value is None:
        return None
    if not isinstance(value, int) or value < 0:
        raise UnityError(f"[unity] {key} and its argument take a whole number of seconds")
    return value


def bounded(lines: list[str], max_lines: int = MAX_LINES, max_bytes: int = MAX_BYTES) -> list[str]:
    """The first lines that fit the receipt, and a count of the rest."""
    shown: list[str] = []
    used = 0
    for index, line in enumerate(lines):
        line = line[:MAX_WIDTH]
        size = len(line.encode("utf-8")) + 1
        last = index == len(lines) - 1
        full = len(shown) >= (max_lines if last else max_lines - 1)
        if full or used + size + (0 if last else 48) > max_bytes:
            shown.append(f"+{len(lines) - index} more lines (--report FILE)")
            break
        shown.append(line)
        used += size
    return shown


def emit(lines: list[str], report: str | None = None) -> None:
    """Print the bounded receipt; with `report`, write every line to that file inside the repo."""
    if report:
        try:
            target = path_guard.checked(Path(report))
        except ValueError as error:
            raise UnityError(str(error)) from None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    for line in bounded(lines):
        print(line)


def entry(body: Callable[[], int]) -> int:
    """Run a command body, turning a usage or finding error into one line and its exit code."""
    # A piped Windows console is cp1252: a test name or message must never crash the receipt.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return body()
    except UnityError as error:
        print(error)
        return error.code
    except project_root.RootError as error:
        print(error)
        return 2
