"""Format or check C# with the CSharpier pinned in the repository's dotnet tool manifest.

Usage: csharp_fmt.py format|check [--files "a.cs b.cs"] [--project DIR]
       [--dotnet PATH] [--report FILE]
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import csharp_source as cs
import path_guard
from csharp_layout import INTERMEDIATE, MANIFESTS
from csharp_layout import run_dotnet as dotnet

FINDING = re.compile(r"^(?:Error|Warning)\s+(?:\./)?(.+?)\s+-\s+(.+)$", re.M)
PIN = "dotnet new tool-manifest (once); dotnet tool install csharpier --version <pin>"
COUNT = re.compile(r"^(?:Formatted|Checked) (\d+) files?\b", re.M)
# Windows allows 32767 characters on a command line; the rest is left for the dotnet host.
ARGUMENTS = 24000


def pinned_major(root: Path) -> int:
    """CSharpier's major version from the nearest manifest, searched the way the .NET CLI does."""
    for folder in (root, *root.parents):
        for name in MANIFESTS:
            path = folder / name
            if not path.is_file():
                continue
            try:
                tools = json.loads(path.read_text(encoding="utf-8-sig"))["tools"]
                return int(tools["csharpier"]["version"].split(".")[0])
            except KeyError:
                continue
            except (ValueError, TypeError, AttributeError):
                raise cs.UsageError(f"{name}: unreadable tool manifest") from None
        if (folder / ".git").exists():
            break
    raise cs.NotNow(f"CSharpier is not pinned in a dotnet tool manifest. Run: {PIN}")


def holds_sources(root: Path, folder: str) -> bool:
    return bool(cs.list_files(root, cs.specs({"roots": [folder]}, "cs")))


def named_targets(root: Path, files: str) -> list[str]:
    """The .cs files and folders in --files; a folder must hold sources."""
    if not files.strip():
        raise cs.UsageError("--files is empty: name .cs files or folders, or leave it out")
    chosen = []
    for name in [files] if Path(files).exists() else files.split():
        if name.startswith("-") or not Path(name).exists():
            raise cs.UsageError(f"no such file or folder: {name}")
        try:
            path = path_guard.checked(Path(name))
        except ValueError as error:
            raise cs.UsageError(str(error)) from None
        if path.is_file():
            if path.suffix.lower() == ".cs":
                inside = path.is_relative_to(root)
                chosen.append(path.relative_to(root).as_posix() if inside else str(path))
            continue
        if not path.is_relative_to(root):
            raise cs.UsageError(f"not a folder of the project: {name}")
        folder = path.relative_to(root).as_posix()
        if not holds_sources(root, folder):
            raise cs.UsageError(f"no .cs file under {name}")
        chosen.append(folder)
    if not chosen:
        raise cs.UsageError(f"no C# file to format among: {files}")
    return chosen


def targets(root: Path, config: dict, files: str | None) -> list[str]:
    """Root-relative paths to format: what --files names, else the configured folders."""
    if files is not None:
        return named_targets(root, files)
    # Unity formats its own scripts by default, not the packages beside them.
    default = [cs.layout.UNITY_SOURCES[0]] if cs.layout.is_unity(root) else ["."]
    folders = [cs.inside(root, name) for name in config["fmt_paths"] or default]
    for folder in folders:
        if not holds_sources(root, folder):
            raise cs.UsageError(f"no C# file under {folder}; set [csharp] fmt_paths")
    return folders


def sources(root: Path, chosen: list[str]) -> list[str]:
    """The .cs files of the chosen files and folders: the formatter is handed nothing else."""
    found: dict[str, None] = {}
    for target in chosen:
        if target.lower().endswith(".cs") and (root / target).is_file():
            names = [target]
        else:
            listed = cs.list_files(root, cs.specs({"roots": [target]}, "cs"))
            # Handed a file by name, CSharpier no longer skips MSBuild's intermediates itself.
            names = [n for n in listed if INTERMEDIATE not in n.split("/")[:-1]]
        found.update(dict.fromkeys(f"./{n}" if n.startswith("-") else n for n in names))
    return list(found)


def batches(paths: list[str]) -> list[list[str]]:
    """The paths in groups that each fit on one command line."""
    groups: list[list[str]] = [[]]
    size = 0
    for path in paths:
        size += len(path) + 3
        if size > ARGUMENTS and groups[-1]:
            groups.append([])
            size = len(path) + 3
        groups[-1].append(path)
    return groups


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:fmt", __doc__, roots=False)
    parser.add_argument("mode", choices=["format", "check"])
    parser.add_argument(
        "--files", help=".cs files or folders, space-separated; default the configured folders"
    )
    parser.add_argument("--dotnet", help="the dotnet host; found when omitted")
    parser.add_argument("--report", help="write the formatter's full output to this file")
    args = parser.parse_args(argv)
    root, config = cs.open_project(args)
    paths = sources(root, targets(root, config, args.files))
    major = pinned_major(root)
    verb = [args.mode] if major >= 1 else (["--check"] if args.mode == "check" else [])
    output, code, total = "", 0, 0
    for group in batches(paths):
        result = dotnet(root, ["csharpier", *verb, *group], args.dotnet)
        text = f"{result.stdout}{result.stderr}"
        if result.returncode and "dotnet tool restore" in text:
            raise cs.NotNow("CSharpier is pinned but not restored. Run: dotnet tool restore")
        output += text
        code = code or result.returncode
        counted = COUNT.findall(text)
        total += int(counted[-1]) if counted else len(group)
    if args.report:
        cs.write_report(args.report, output.splitlines())
    if not code:
        print(f"fmt {args.mode} ok: {total} .cs file(s)")
        return 0
    lines = [line for line in output.splitlines() if line.strip()]
    found = [f"{path}: {what}" for path, what in FINDING.findall(output)]
    if found:
        rows = [*cs.bound(found, 18, 900), f"fmt {args.mode}: {len(found)} file(s) need attention"]
    else:
        rows = [*cs.bound(lines[-8:], 8, 900), f"fmt {args.mode} failed (exit {code})"]
    print("\n".join(rows))
    return 1


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
