"""Read a Unity editor, batch or player log and print a short report.

Usage:
    unity_log.py [LOG] [--kind editor|batch|player] [--report FILE]
                 [--project DIR] [--log-dir DIR] [--company NAME] [--product NAME]
                 [--full-paths]

Without LOG the default place is read: Unity's own editor log (the default), the newest log of
the batch runs (--kind batch), or the player log of the project's company and product
(--kind player). Errors are grouped by kind with a count and the first line. A Debug.LogError
is only told apart from other output when the log holds its stack trace.
Home folders and the user name are shown as `~` and files of the project relative to it,
unless --full-paths. UTF-8 and UTF-16 logs are read.
Exit 0 clean, 1 findings or a log that is missing, empty or cut off, 2 usage.
"""

from __future__ import annotations

import argparse
import codecs
import contextlib
import io
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import project_root
import unity_common as common
import unity_layout as layout
import unity_mask
import unity_report

# Every pattern below matches a message of Unity, the .NET runtime or the C# compiler.
# One line is counted once, under the first kind that matches it; the order is the report's.
PATTERNS = {
    # What the editor, Mono and the crash handler write when native code dies.
    "crash": r"^Crash!!!|Caught fatal signal|\bSIG(?:SEGV|ABRT|BUS|ILL|FPE)\b"
    r"|Native Crash Reporting"
    # A .NET exception named after these words is an exception, not a native crash.
    r"|(?i:unhandled exception)(?![.:]?\s*(?:\w+[.+])*\w*Exception\b)",
    "compiler": r"error CS\d{4}",
    "licence": r"(?i)no valid unity (?:editor )?licen[cs]e|\[Licensing::\w+\] Error"
    r"|\blicen[cs]e (?:is |has )?(?:expired|invalid|not valid)",
    "package": r"(?i)error occurred while resolving packages|project has invalid dependencies"
    r"|\[Package Manager\].*\b(?:error|failed|cannot)\b",
    "missing-script": r"(?i)referenced script .*is missing|associated script can not be loaded"
    r"|script attached to .* is missing",
    "shader": r"^Shader error in |shader is not supported on this GPU|Shader Unsupported:",
    "exception": r"^\s*(?:Unhandled [Ee]xception[.:]?\s*)?(?:\w+[.+])*\w*Exception(?::|$)",
    "fatal": r"Scripts have compiler errors|Aborting batchmode due to failure"
    r"|Multiple Unity instances cannot open the same project",
    # Only a code other than zero.
    "exit-code": r"(?:Exiting with code|return code)\s+-?(?:0x0*[1-9a-fA-F]|0*[1-9])",
}
KINDS = (*PATTERNS, "error")
MATCHERS = {kind: re.compile(pattern) for kind, pattern in PATTERNS.items()}
LOGGED = re.compile(r"UnityEngine\.(?:Debug|Logger)[:.]Log(?:Error|Assertion)")
# Errors of Unity's licensing client that healthy runs log as well.
BENIGN = re.compile(r"\[Licensing::Module\] Error: Access token is unavailable")
EXITED = re.compile(
    r"Exiting batchmode successfully|Aborting batchmode|Exiting without the bug reporter"
    r"|Test run completed\. Exiting|Application will terminate with return code"
)
NUMBERS = re.compile(r"0x[0-9a-fA-F]+|\d+")
SHOWN = 150
# Bytes looked at to tell UTF-16 without a byte order mark from UTF-8.
SNIFFED = 4096
# Beyond this share of characters that did not decode, the file is no text in its encoding.
UNREADABLE_SHARE = 0.2
ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U000[0-9A-Fa-f]{5}|.)")


@dataclass
class Group:
    kind: str
    text: str
    line: int
    count: int = 1


@dataclass
class Scan:
    groups: list[Group]
    lines: int
    cut: str | None
    projects: list[str]


def encoding_of(head: bytes) -> str:
    """The codec for a log starting with these bytes."""
    if head.startswith(codecs.BOM_UTF32_LE):
        return "utf-8"  # no UTF-32 reader: its nulls make it unreadable below
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    pairs = len(head) // 2
    even, odd = head[: pairs * 2 : 2].count(0), head[1 : pairs * 2 : 2].count(0)
    # UTF-16 without a mark: one byte of nearly every ASCII pair is null, the other never.
    if odd > pairs * 0.3 and even < pairs * 0.05:
        return "utf-16-le"
    if even > pairs * 0.3 and odd < pairs * 0.05:
        return "utf-16-be"
    return "utf-8-sig"


def scan(path: Path) -> Scan:
    """One pass over the log: grouped findings, and whether the log ends in the middle."""
    groups: dict[tuple[str, str], Group] = {}
    first: tuple[int, str] | None = None
    counted = batch = exited = False
    number, raw = 0, "\n"
    projects: list[str] = []
    bad = characters = 0
    previous = ""

    def add(kind: str, line: int, text: str) -> None:
        # A compiler error's numbers are its position and code; elsewhere they are run noise.
        key = (kind, text if kind == "compiler" else NUMBERS.sub("#", text))
        if key in groups:
            groups[key].count += 1
        else:
            groups[key] = Group(kind, text, line)

    with path.open("rb") as handle:
        encoding = encoding_of(handle.read(SNIFFED))
        handle.seek(0)
        text = io.TextIOWrapper(handle, encoding=encoding, errors="replace", newline="\n")
        for number, raw in enumerate(text, 1):
            characters += len(raw)
            bad += raw.count("\ufffd") + raw.count("\x00")
            line = raw.strip()
            if previous == "-projectPath":
                projects.append(line)
            previous = line
            if not line or line.startswith("(Filename:") or BENIGN.search(line):
                first, counted = None, False
                continue
            first = first or (number, line)
            batch = batch or line == "-batchmode"
            exited = exited or EXITED.search(line) is not None
            kind = next((name for name, match in MATCHERS.items() if match.search(line)), None)
            if kind:
                add(kind, number, line)
                counted = True
            elif not counted and LOGGED.search(line):
                add("error", *first)
                counted = True
    # A finished batch run ends without a newline, so only a log with no exit line can be cut.
    if bad > 4 and bad > characters * UNREADABLE_SHARE:
        raise common.UnityError(f"log=unreadable, neither UTF-8 nor UTF-16: {path}", 1)
    cut = None
    if not exited and not raw.endswith("\n"):
        cut = "the last line is unfinished"
    elif not exited and batch:
        cut = "a batch run with no exit line: still running, or stopped"
    ordered = sorted(groups.values(), key=lambda g: (KINDS.index(g.kind), -g.count, g.line))
    return Scan(ordered, number, cut, projects)


def yaml_string(value: str) -> str:
    """A setting as Unity's YAML writes it: bare, single-quoted or double-quoted with escapes."""
    quoted = len(value) > 1 and value[0] == value[-1]
    if quoted and value[0] == "'":
        return value[1:-1].replace("''", "'")
    if not (quoted and value[0] == '"'):
        return value

    def unescaped(match: re.Match) -> str:
        code = match[1]
        return chr(int(code[1:], 16)) if len(code) > 1 else code

    text = ESCAPE.sub(unescaped, value[1:-1])
    # A character beyond 16 bits may come as two escapes.
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def player_names(args: argparse.Namespace) -> tuple[str, str]:
    given = [args.company, args.product]
    if not all(given):
        settings = common.find_project(args.project) / layout.PLAYER_SETTINGS
        text = settings.read_text(encoding="utf-8-sig", errors="replace")
        for index, key in enumerate(("companyName", "productName")):
            found = re.search(rf"^\s*{key}:[ \t]*(.*?)\s*$", text, re.M)
            given[index] = given[index] or (yaml_string(found[1]) if found else "")
    # Both become folder names below the user's log folder.
    return common.folder_name(given[0]), common.folder_name(given[1])


def default_log(args: argparse.Namespace, host: common.Host) -> Path | None:
    if args.kind == "batch":
        project = common.find_project(args.project)
        config = common.load_config()
        folder = unity_report.log_folder(args.log_dir, config, project, host)
        found = list(folder.glob("*.log"))
        return max(found, key=lambda p: p.stat().st_mtime) if found else None
    parts = layout.PLAYER_LOG if args.kind == "player" else layout.EDITOR_LOG
    system = host.platform if host.platform in parts else "linux"
    base = host.home
    if system == "win32" and args.kind == "editor":
        base = Path(
            host.env.get("LOCALAPPDATA")
            or host.home / "AppData" / "Local"  # scrub:allow Unity layout
        )
    names = player_names(args) if args.kind == "player" else ("", "")
    return base.joinpath(*(p.format(company=names[0], product=names[1]) for p in parts[system]))


def lines_of(path: Path, found: Scan, mask: Callable[[str], str]) -> list[str]:
    counts = {kind: sum(g.count for g in found.groups if g.kind == kind) for kind in KINDS}
    totals = " ".join(f"{kind}={count}" for kind, count in counts.items() if count)
    if not found.lines:
        return [f"log=empty path={mask(str(path))}"]
    verdict = "fail" if found.groups else "cut-off" if found.cut else "ok"
    head = f"log={verdict} lines={found.lines} {totals}".rstrip()
    out = [head, f"path={mask(str(path))}"]
    if found.cut:
        out.append(f"cut off: {found.cut}")
    # Masked before it is cut, so a cut never leaves half a name.
    out += [f"{g.kind} x{g.count} L{g.line}: {mask(g.text)[:SHOWN]}" for g in found.groups]
    return out


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log", nargs="?", help="the log file; default: the place for --kind")
    parser.add_argument("--kind", choices=("editor", "batch", "player"), default="editor")
    parser.add_argument("--project")
    parser.add_argument("--log-dir", help="--kind batch: the folder of the batch logs")
    parser.add_argument("--company", help="--kind player: instead of the project's setting")
    parser.add_argument("--product", help="--kind player: instead of the project's setting")
    parser.add_argument("--report", help="write every line to this file")
    parser.add_argument("--full-paths", action="store_true", help="mask nothing")
    args = parser.parse_args(argv)
    host = host or common.Host()
    return common.entry(lambda: read(args, host))


def masked(args: argparse.Namespace, host: common.Host, projects: list[str]) -> Callable:
    if args.full_paths:
        return str
    return unity_mask.masker(host.home, host.env, projects)


def read(args: argparse.Namespace, host: common.Host) -> int:
    projects = []
    # Without a project a log is still read; only its paths are not made relative to one.
    with contextlib.suppress(common.UnityError, project_root.RootError, OSError):
        projects.append(str(common.find_project(args.project)))
    mask = masked(args, host, projects)
    try:
        path = Path(args.log) if args.log else default_log(args, host)
        if path is None or not path.is_file():
            shown = mask(str(path)) if path else "no batch log yet"
            common.emit([f"log=missing path={shown}"], args.report)
            return 1
        found = scan(path)
        mask = masked(args, host, [*projects, *found.projects])
        common.emit(lines_of(path, found, mask), args.report)
        return 1 if found.groups or found.cut or not found.lines else 0
    except (common.UnityError, project_root.RootError, OSError) as error:
        code = getattr(error, "code", 1 if isinstance(error, OSError) else 2)
        raise common.UnityError(mask(str(error)), code) from None


if __name__ == "__main__":
    sys.exit(main())
