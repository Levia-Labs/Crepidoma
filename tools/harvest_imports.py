"""How tied a file is to its project, before porting it.

Usage: harvest_imports.py FILE... [--names A,B] [--report FILE]

One line per file: standalone, coupled or not analysed, then what was found: Python imports
(std / third / sibling), C# `using` namespaces, relative and package imports of ts/js, files a
shell script sources, Taskfile includes and what its tasks reach by TASKFILE_DIR, and hits=
the lines with an absolute path or --names.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from functools import cache
from pathlib import Path

import harvest_common as common

# What a per-machine path looks like on any OS; these are patterns to find, not places used
ABSOLUTE = re.compile(
    r"(?<![A-Za-z])[A-Za-z]:(?:\\|/(?!/))"  # drive letter, not a URL scheme
    r"|(?<![\w.}\]/*-])/(?:(?:home|Users|mnt|opt|srv|root|Volumes)/|[a-z]/[\w.$-]+)"  # POSIX
    r"|file:///[\w~%.]"
    r"|(?<![\w\\])\\\\(?:\\\\)?[\w.-]{2,}\\{1,2}[\w$.-]"  # UNC, raw or escaped
)
USING = re.compile(
    r"^[ \t]*(?:global[ \t]+)?using[ \t]+(?:static[ \t]+)?(?:\w+[ \t]*=[ \t]*)?"
    r"([A-Za-z_][\w.]*)[ \t]*;",
    re.MULTILINE,
)
ENGINE = {"System", "Microsoft", "Unity", "UnityEngine", "UnityEditor", "UnityEditorInternal"}
ENGINE |= {"TMPro", "NUnit"}
SHOWN_HITS = 8
SCRIPT = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"}
SHELL = {".sh", ".bash"}
YAML = {".yml", ".yaml"}
MODULE = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)(['"`])([^'"`\n]+)\1""")
# relative, root-relative, the usual tsconfig aliases and Node subpath imports
LOCAL_MODULE = (".", "/", "@/", "~/", "#")
SOURCE = re.compile(
    r"""(?:^|[;&|{(]|\bthen\b|\bdo\b)[ \t]*(?:source|\.)[ \t]+"""
    r"""((?:"[^"\n]*"|'[^'\n]*'|[^\s;&|()"'])+)""",
    re.MULTILINE,
)
TASKFILE_KEY = re.compile(r"""\btaskfile:\s*["']?([^"',}\s#]+)""")
FLOW_PATH = re.compile(r"""[\w-]+:\s*["']?((?:\.{1,2})?/[^"',}\s]*)""")

# Task's own variable for the folder of the file: what follows it is a sibling the tasks need.
REACHED = re.compile(r"""\{\{\s*\.TASKFILE_DIR\s*\}\}/([^\s"'{}]+)""")


@cache
def repo_modules(root: Path) -> frozenset[str]:
    """Names the repo's own Python files and packages can be imported by."""
    names: set[str] = set()
    for path in map(Path, common.tracked(root) or []):
        if path.suffix == ".py":
            names.add(path.parent.name if path.stem == "__init__" else path.stem)
    return frozenset(names)


def is_sibling(module: str, file: Path) -> bool:
    folder = file.resolve().parent
    if (folder / f"{module}.py").is_file() or (folder / module).is_dir():
        return True
    repo = common.repo_of(folder)
    return repo is not None and module in repo_modules(repo)


def python_imports(text: str, file: Path) -> dict[str, list[str]]:
    groups: dict[str, set[str]] = {"std": set(), "third": set(), "sibling": set()}
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level:
            groups["sibling"].add("." * node.level + (node.module or ""))
            continue
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
        else:
            continue
        for module in (name.split(".")[0] for name in modules):
            if module == "__future__":
                continue
            if module in sys.stdlib_module_names:
                groups["std"].add(module)
            else:
                groups["sibling" if is_sibling(module, file) else "third"].add(module)
    return {key: sorted(value) for key, value in groups.items()}


def without_comments(text: str, *marks: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(marks))


def taskfile_includes(text: str) -> list[str]:
    """Paths under `includes:`, in the short, mapping and flow forms."""
    found: list[str] = []
    inside, depth = False, None
    for line in without_comments(text, "#").splitlines():
        bare = line.strip()
        if not bare:
            continue
        indent = len(line) - len(line.lstrip())
        if indent == 0:
            inside, depth = bare.startswith("includes:"), None
            if inside:
                found += FLOW_PATH.findall(bare.removeprefix("includes:"))
        elif inside:
            depth = depth or indent
            if key := TASKFILE_KEY.search(bare):
                found.append(key[1])
            elif indent == depth:
                value = bare.partition(":")[2].split(" #")[0].strip().strip("\"'")
                if value and not value.startswith(("{", "&", "*")):
                    found.append(value)
    return found


def analyse(text: str, file: Path) -> tuple[list[str], bool] | None:
    """(what the file depends on, whether that ties it to its project); None: type not read."""
    kind = file.suffix.lower()
    coupled = False
    if kind == ".py":
        groups = python_imports(text, file)
        coupled = bool(groups["sibling"])
    elif kind == ".cs":
        used = list(dict.fromkeys(USING.findall(text)))
        coupled = any(name.split(".")[0] not in ENGINE for name in used)
        groups = {"using": used}
    elif kind in SCRIPT:
        code = without_comments(text, "//", "*")
        modules = list(dict.fromkeys(match[2] for match in MODULE.finditer(code)))
        local = [m for m in modules if m.startswith(LOCAL_MODULE)]
        groups = {"relative": local, "packages": [m for m in modules if m not in local]}
        coupled = bool(local)
    elif kind in SHELL:
        code = without_comments(text, "#")
        groups = {"sources": [path.strip("\"'") for path in SOURCE.findall(code)]}
        coupled = bool(groups["sources"])
    elif kind in YAML and common.is_taskfile(text):
        reached = dict.fromkeys(REACHED.findall(without_comments(text, "#")))
        groups = {"includes": taskfile_includes(text), "reaches": list(reached)}
        coupled = any(groups.values())
    else:
        return None
    return [f"{key}={','.join(value)}" for key, value in groups.items() if value], coupled


def describe(file: Path, names: list[str]) -> tuple[str, bool]:
    """The report line for one file, and whether it could be read at all."""
    try:
        text = file.read_text(encoding="utf-8-sig")
        analysis = analyse(text, file)
    except SyntaxError as error:
        return f"unknown {file} syntax error line {error.lineno}", False
    except (OSError, ValueError) as error:
        return f"unknown {file} {type(error).__name__}", False
    parts, coupled = analysis or ([], False)
    hits = [
        str(number)
        for number, line in enumerate(text.splitlines(), 1)
        if ABSOLUTE.search(line) or any(name in line.casefold() for name in names)
    ]
    if hits:
        extra = f"+{len(hits) - SHOWN_HITS}" if len(hits) > SHOWN_HITS else ""
        parts.append(f"hits={','.join(hits[:SHOWN_HITS])}{extra}")
    verdict = "coupled" if coupled or hits else "standalone"
    if analysis is None:
        verdict = "not analysed"
    return " ".join([verdict, str(file), *parts]), True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harvest_imports")
    parser.add_argument("file", nargs="+")
    parser.add_argument("--names", default="", help="comma-separated project names to look for")
    parser.add_argument("--report", help="write every line here")
    args = parser.parse_args(argv)
    common.utf8_output()
    names = [name.strip().casefold() for name in args.names.split(",") if name.strip()]
    try:
        report = common.guard(Path(args.report)) if args.report else None
        results = [describe(Path(file), names) for file in args.file]
        if report:
            common.write(report, [line for line, _ in results])
    except (ValueError, OSError) as error:
        print(f"harvest_imports: {error}", file=sys.stderr)
        return 2
    print("\n".join(common.capped([line for line, _ in results], where="--report FILE")))
    return 0 if all(ok for _, ok in results) else 1


if __name__ == "__main__":
    sys.exit(main())
