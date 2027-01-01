"""Write and verify SHA-256 files for a release folder; missing, extra or changed files fail.

Usage: store_checksums.py write|verify DIR [--name SHA256SUMS.txt] [--report FILE]
The file is `sha256sum` compatible: digest, two spaces, path relative to DIR.
"""

import hashlib
import re
import sys
from pathlib import Path

from store_common import Parser, StoreError, emit, guarded, walk

SUMS = "SHA256SUMS.txt"
LINE = re.compile(r"^([0-9a-fA-F]{64}) [ *](.+)$")


def safe_name(name: str) -> bool:
    """True for a relative posix path that stays inside its folder and fits on one line."""
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts) or re.match(r"[A-Za-z]:", name):
        return False
    return not any(char in "\\\r\n\0" or "\ud800" <= char <= "\udfff" for char in name)


def parse(text: str) -> tuple[dict[str, str], list[str]]:
    """Entries of a checksum file and what is wrong with it."""
    entries: dict[str, str] = {}
    problems = []
    for number, line in enumerate(text.split("\n"), 1):
        line = line.removesuffix("\r")
        if not line:
            continue
        match = LINE.match(line)
        if not match or not safe_name(match.group(2)):
            problems.append(f"line {number}: not a checksum of a file inside the folder")
        elif match.group(2) in entries:
            problems.append(f"line {number}: {match.group(2)} is listed twice")
        else:
            entries[match.group(2)] = match.group(1).lower()
    return entries, problems


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def content(folder: Path, name: str) -> tuple[list[str], list[str]]:
    """Files the checksum file must cover, and what cannot be covered."""
    if not folder.is_dir():
        raise StoreError(f"{folder} is not a folder; pass the release folder as DIR")
    if name != Path(name).name or not safe_name(name):
        raise StoreError("--name must be a plain file name")
    files, _, links = walk(folder)
    problems = [f"link, not followed: {link}" for link in links]
    problems += [f"name cannot be listed: {file!r}" for file in files if not safe_name(file)]
    sums = folder / name

    def is_sums(file: str) -> bool:
        """The sums file itself, however the file system spells it: same file, not same name."""
        if file == name:
            return True
        alike = file.casefold() == name.casefold() and sums.is_file()
        return alike and sums.samefile(folder / file)

    return [file for file in files if safe_name(file) and not is_sums(file)], problems


def write(folder: Path, name: str = SUMS) -> tuple[list[str], int]:
    """Write the checksum file unless something is wrong; returns problems and file count."""
    files, problems = content(folder, name)
    if not files:
        problems.append("the folder holds no file to checksum")
    if not problems:
        text = "".join(f"{digest(folder / file)}  {file}\n" for file in files)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    return problems, len(files)


def verify(folder: Path, name: str = SUMS) -> tuple[list[str], int]:
    """Compare the folder with its checksum file; returns problems and listed count."""
    files, problems = content(folder, name)
    sums = folder / name
    if not sums.is_file():
        return [*problems, f"{name} is missing; run write first"], 0
    entries, bad = parse(sums.read_text(encoding="utf-8-sig", errors="replace"))
    problems += bad
    if not entries:
        problems.append(f"{name} lists no file")
    present = set(files)
    problems += [f"missing: {file}" for file in entries if file not in present]
    problems += [f"extra: {file}" for file in files if file not in entries]
    problems += [
        f"changed: {file}"
        for file, expected in entries.items()
        if file in present and digest(folder / file) != expected
    ]
    return problems, len(entries)


def main(argv: list[str] | None = None) -> int:
    parser = Parser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("write", "verify"))
    parser.add_argument("folder", metavar="DIR")
    parser.add_argument("--name", default=SUMS, help="checksum file name inside DIR")
    parser.add_argument("--report", help="write every finding to this file")

    def body() -> int:
        args = parser.parse(argv)
        action = write if args.command == "write" else verify
        problems, count = action(Path(args.folder).resolve(), args.name)
        done = "written" if args.command == "write" else "verified"
        verdict = (
            f"FAIL checksums: {len(problems)} problem(s), {count} file(s)"
            if problems
            else f"ok checksums {done}: {count} file(s), {args.name}"
        )
        emit(problems, verdict, args.report)
        return 1 if problems else 0

    return guarded(body)


if __name__ == "__main__":
    sys.exit(main())
