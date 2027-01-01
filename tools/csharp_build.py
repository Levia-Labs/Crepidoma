"""Compile the generated C# solution without the editor; errors as `path(line): code message`.

Usage: csharp_build.py [SOLUTION|CSPROJ] [--project DIR] [--dotnet PATH] [--sync]
       [--player] [--report FILE]

Stale project files are synced in copies in the user cache; --sync updates them in place.
"""

from __future__ import annotations

import re
from pathlib import Path

import csharp_csproj
import csharp_mirror
import csharp_solution
import csharp_source as cs
from csharp_layout import run_dotnet as dotnet

SUFFIXES = (".sln", ".slnx", ".csproj")
ERROR = re.compile(
    r"^\s*(?P<path>.+?)(?:\((?P<line>\d+)(?:,\d+)*\))?\s*:\s*(?:[A-Za-z]+(?: [A-Za-z]+)* )??"
    r"(?:fatal\s+)?error\s+(?P<code>\w+)\s*:\s*"
    r"(?P<message>.*?)(?:\s+\[[^\]]*proj[^\]]*\])?\s*$",
    re.M,
)
GENERATE = (
    "no solution or project file: generate them from the editor "
    "(Unity: Preferences > External Tools "
    "> Regenerate project files), or set [csharp] solution"
)


def errors(output: str, root: Path) -> list[str]:
    """MSBuild error lines, root-relative, each once, in the order they came."""
    prefix = root.as_posix().rstrip("/") + "/"
    found: dict[str, None] = {}
    for match in ERROR.finditer(output):
        path = match["path"].strip().replace("\\", "/")
        if path.lower().startswith(prefix.lower()):
            path = path[len(prefix) :]
        where = f"{path}({match['line']})" if match["line"] else path
        found[f"{where}: {match['code']} {match['message']}"] = None
    return list(found)


def checked_target(root: Path, name: str) -> str:
    here = Path.cwd() / name
    path = (here if here.is_file() else root / name).resolve()
    if name.startswith("-") or path.suffix.lower() not in SUFFIXES:
        raise cs.UsageError(f"not a solution or project file: {name}")
    if not path.is_relative_to(root) or not path.is_file():
        raise cs.UsageError(f"no such file in the repository: {name}")
    return path.relative_to(root).as_posix()


def build_targets(root: Path, config: dict, given: str | None) -> list[str]:
    """What to build: the argument, [csharp] projects or solution, else the root's one solution."""
    solution = [config["solution"]] if config["solution"] else []
    named = [given] if given else config["projects"] or solution
    if named:
        return [checked_target(root, name) for name in named]
    found = sorted(p.name for p in root.iterdir() if p.suffix.lower() in (".sln", ".slnx"))
    if not found:
        projects = sorted(p.name for p in root.glob("*.csproj"))
        if len(projects) == 1:
            return projects
        if projects:
            raise cs.UsageError(
                f"several project files and no solution, name one or set [csharp] projects: "
                f"{', '.join(projects[:8])}"
            )
        raise cs.NotNow(GENERATE)
    preferred = [
        n for s in (".sln", ".slnx") for n in found if n.lower() == f"{root.name}{s}".lower()
    ]
    if len(found) == 1 or preferred:
        return [(preferred or found)[0]]
    raise cs.UsageError(
        f"several solutions, name one or set [csharp] solution: {', '.join(found[:8])}"
    )


def named(label: str, names: list[str]) -> str:
    """One capped line: the label and the assembly names."""
    shown: list[str] = []
    for name in (" ".join(n.split())[:60] for n in names[:8]):
        if shown and len(", ".join([*shown, name])) > 150:
            break
        shown.append(name)
    more = f" and {len(names) - len(shown)} more" if len(names) > len(shown) else ""
    return f"{label}: {', '.join(shown)}{more}"


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:build", __doc__, roots=False)
    parser.add_argument(
        "target", nargs="?", help="a .sln, .slnx or .csproj; [csharp] solution or projects"
    )
    parser.add_argument(
        "--sync", action="store_true", help="update stale csproj files in place; [csharp] sync"
    )
    parser.add_argument("--dotnet", help="the dotnet host; found when omitted")
    parser.add_argument("--player", action="store_true", help="build player variants of twins")
    parser.add_argument("--report", help="write every error to this file")
    args = parser.parse_args(argv)
    root, config = cs.open_project(args)
    targets = build_targets(root, config, args.target)
    for target in targets:
        if target.lower().endswith((".sln", ".slnx")) and "proj" not in cs.read(root / target):
            raise cs.NotNow(f"{target} lists no project, so nothing would compile")
    synced: list[str] = []
    copies: dict[Path, Path] = {}
    stale: dict[Path, str] = {}
    if args.sync or config["sync"]:
        synced = csharp_csproj.sync(root)
    elif stale := csharp_csproj.outdated(root):
        copies = csharp_mirror.mirror(root, stale)
    found: dict[str, None] = {}
    failed, output = [], ""
    left: list[str] = []
    for target in targets:
        path = root / target
        if path.suffix.lower() == ".csproj":
            built = str(copies.get(path.resolve(), target))
        else:
            derived, dropped = csharp_solution.derive(root, path, args.player, copies)
            built = str(derived) if derived else target
            left += dropped
        options = ["-nologo", "-v", "q", "-clp:ErrorsOnly;NoSummary"]
        result = dotnet(root, ["build", built, *options], args.dotnet)
        text = f"{result.stdout}{result.stderr}"
        if copies:
            text = text.replace(str(csharp_mirror.work_dir(root)), str(root))
        found.update(dict.fromkeys(errors(text, root)))
        if result.returncode:
            failed.append(target)
            output += text
    if args.report:
        cs.write_report(args.report, list(found) or output.splitlines())
    said = [f"synced {len(synced)} csproj"] if synced else []
    if copies:
        said.append(f"{len(stale)} stale csproj built from synced copies")
    if left:
        more = f" and {len(left) - 3} more" if len(left) > 3 else ""
        other = "without --player" if args.player else "--player"
        said.append(f"left out {', '.join(left[:3])}{more}; {other} selects")
    note = f" ({'; '.join(said)})" if said else ""
    missing, others = csharp_csproj.unbuilt(root)
    extra = [named("not covered", others)] if others else []
    if lost := csharp_csproj.unresolved(root):
        extra.append(named("asmdef not found, items kept", lost))
    room = min(640, 800 - len("\n".join(extra).encode()))
    if not failed:
        if missing:
            raise cs.NotNow(f"not compiled, no project file for {', '.join(missing)}: {GENERATE}")
        rows = [f"build ok: {', '.join(targets)}{note}"]
    elif found:
        rows = [
            *cs.bound(list(found), 17 - len(extra), room),
            f"build failed: {len(found)} error(s){note}",
        ]
    else:
        lines = [line[:300] for line in output.splitlines() if line.strip()]
        first = next((line for line in lines if "error" in line.lower()), "")
        tail = [first] * bool(first) + [line for line in lines[-5:] if line != first]
        rows = [*cs.bound(tail, 6, room), f"build failed: {', '.join(failed)}{note}"]
    rows += extra
    print("\n".join(rows))
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
