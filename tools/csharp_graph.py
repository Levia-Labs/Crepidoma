"""The assembly graph of a Unity or .NET project: references, cycles, layers, forbidden edges.

Usage: csharp_graph.py [--project DIR] [--json] [--report FILE]
Reads asmdef, asmref and DLL settings in a Unity project, else csproj files. Rules are
[[csharp.graph.forbid]] tables: `from`, `to` (an assembly or a DLL), optionally `why`.
Cycles and broken rules exit 1; a rule that names no assembly exits 2; a reference that
cannot be resolved exits 3.
"""

from __future__ import annotations

import json
import re
import sys
from fnmatch import fnmatchcase
from pathlib import Path

import csharp_assemblies
import csharp_decls as decls
import csharp_msbuild
import csharp_source as cs

EXPLICIT = re.compile(r"isExplicitlyReferenced:\s*1\b")  # Unity's plugin importer


def _node(root: Path, path: Path, resolve, name: str, lost: list[str]) -> dict:
    data = cs.layout.read_asmdef(path)
    override = bool(data.get("overrideReferences"))
    refs = set(map(str, data.get("precompiledReferences") or [])) if override else set()
    for text in data.get("references") or []:
        if target := resolve(str(text)):
            refs.add(target)
        else:
            lost.append(f"{name}: {text}")
    file = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
    return {"file": file, "refs": sorted(refs), "override": override}


def unity_graph(root: Path) -> tuple[dict[str, dict], list[str]]:
    """Assembly -> {file, refs, override, asmrefs}, and the references that could not be named."""
    own, resolve, packaged = csharp_assemblies.definitions(root)
    lost: list[str] = []
    found = {name: _node(root, path, resolve, name, lost) for name, path in own.items()}
    for folder, files in [*cs.layout.assembly_files(root), *cs.layout.local_package_files(root)]:
        for file in (name for name in files if name.endswith(".asmref")):
            path = folder / file
            where = path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)
            reference = str(cs.layout.read_asmdef(path).get("reference", ""))
            name = resolve(reference)
            if name not in found and name in packaged():
                found[name] = _node(root, packaged()[name], resolve, name, lost)
            if name in found:
                found[name].setdefault("asmrefs", []).append(where)
            else:
                lost.append(f"{where}: {reference}")
    return found, lost


def dlls(root: Path) -> tuple[set[str], set[str]]:
    """(every DLL the project can see, those every asmdef references unless it overrides)."""
    tops = [root / name for name in cs.layout.UNITY_SOURCES]
    found, automatic = set(), set()
    for top in [*tops, *cs.layout.package_folders(root)]:
        for folder, files in cs.layout.walk(top):
            for name in (name for name in files if name.endswith(".dll")):
                found.add(name)
                meta = folder / f"{name}.meta"
                if not meta.is_file() or not EXPLICIT.search(cs.read(meta)):
                    automatic.add(name)
    return found, automatic


def dotnet_graph(root: Path) -> tuple[dict[str, dict], list[str]]:
    top = cs.layout.repo_top(root).resolve()
    projects: dict[Path, tuple[str, list[Path], list[str]]] = {}
    lost: list[str] = []
    for file in cs.list_files(root, ["*.csproj"]):
        path = (root / file).resolve()
        name, linked, packages, unread = csharp_msbuild.Evaluation(path, top).run()
        lost += [f"{name}: {item}" for item in unread]
        projects[path] = name, linked, packages
    found = {}
    for path, (name, linked, packages) in projects.items():
        lost += [f"{name}: {target.name}" for target in linked if target not in projects]
        refs = {projects[target][0] for target in linked if target in projects}
        if name in found:
            lost.append(f"{name}: declared by several project files")
        found[name] = {
            "file": path.relative_to(root).as_posix(),
            "refs": sorted({*refs, *packages}),
        }
    return found, lost


def components(graph: dict[str, dict]) -> list[list[str]]:
    """Strongly connected sets of the project's assemblies, referenced ones first (Tarjan)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    found: list[list[str]] = []

    def edges(node: str):
        return iter(ref for ref in graph[node]["refs"] if ref in graph)

    for start in sorted(graph):
        if start in index:
            continue
        work = [(start, edges(start))]
        index[start] = low[start] = len(index)
        stack.append(start)
        while work:
            node, rest = work[-1]
            following = next(rest, None)
            if following is None:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    found.append(sorted(stack[stack.index(node) :]))
                    del stack[stack.index(node) :]
            elif following not in index:
                index[following] = low[following] = len(index)
                stack.append(following)
                work.append((following, edges(following)))
            elif following in stack:
                low[node] = min(low[node], index[following])
    return found


def cycles(graph: dict[str, dict]) -> list[list[str]]:
    found = components(graph)
    return [group for group in found if len(group) > 1 or group[0] in graph[group[0]]["refs"]]


def layers(graph: dict[str, dict]) -> list[list[str]]:
    """Layer 0 references no project assembly; each next one only earlier layers. Cycles share."""
    level: dict[str, int] = {}
    for group in components(graph):
        below = [level[ref] for name in group for ref in graph[name]["refs"] if ref in level]
        level.update(dict.fromkeys(group, max(below, default=-1) + 1))
    return [
        sorted(name for name in level if level[name] == at)
        for at in range(max(level.values(), default=-1) + 1)
    ]


def rules(config: dict) -> list[dict[str, str]]:
    table = config.get("graph", {})
    listed = table.get("forbid", []) if isinstance(table, dict) else None
    if not isinstance(table, dict) or set(table) - {"forbid"} or not isinstance(listed, list):
        raise cs.UsageError("crepidoma.toml: [csharp.graph] takes only [[csharp.graph.forbid]]")
    for rule in listed:
        keys = set(rule) if isinstance(rule, dict) else set()
        if not {"from", "to"} <= keys or keys - {"from", "to", "why"}:
            raise cs.UsageError("crepidoma.toml: a forbid rule takes from, to and optionally why")
        if not all(isinstance(value, str) and value for value in rule.values()):
            raise cs.UsageError("crepidoma.toml: forbid rule values must be non-empty text")
    return listed


def matches(name: str, pattern: str, unity: bool) -> bool:
    """A DLL answers to its file name with or without .dll; .NET names a reference without it."""
    bare = pattern.removesuffix(".dll")
    if fnmatchcase(name, pattern) or (name.endswith(".dll") and fnmatchcase(name[:-4], pattern)):
        return True
    return not unity and bare not in (pattern, "*") and fnmatchcase(name, bare)


def broken(
    root: Path, unity: bool, graph: dict[str, dict], listed: list[dict[str, str]]
) -> list[str]:
    seen, automatic = dlls(root) if unity and listed else (set(), set())
    known = {*graph, *seen, *(ref for node in graph.values() for ref in node["refs"])}
    if unity and listed:
        known |= {*csharp_assemblies.definitions(root)[2](), *cs.layout.PREDEFINED}
    rows = []
    for number, rule in enumerate(listed, 1):
        sources = [name for name in sorted(graph) if matches(name, rule["from"], unity)]
        targets = any(matches(name, rule["to"], unity) for name in known)
        for key, found in (("from", sources), ("to", targets)):
            if not found:
                raise cs.UsageError(
                    f"crepidoma.toml: forbid rule {number} (from '{rule['from']}' to "
                    f"'{rule['to']}'): '{rule[key]}' matches no assembly"
                )
        why = f" ({rule['why']})" if rule.get("why") else ""
        for name in sources:
            node = graph[name]
            implicit = set() if node.get("override", True) else automatic - set(node["refs"])
            rows += [
                f"forbidden: {name} -> {ref}{why} [{node['file']}]"
                + (" referenced because overrideReferences is off" if ref in implicit else "")
                for ref in sorted({*node["refs"], *implicit})
                if ref != name and matches(ref, rule["to"], unity)
            ]
    return rows


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:graph", __doc__, roots=False)
    parser.add_argument("--json", action="store_true", help="print the whole graph as JSON")
    parser.add_argument("--report", help="write every assembly and finding to this file")
    args = parser.parse_args(argv)
    with decls.own_git(args.project):
        root, config = cs.open_project(args)
        listed = rules(config)
        unity = cs.layout.is_unity(root)
        graph, lost = (unity_graph if unity else dotnet_graph)(root)
        violations = broken(root, unity, graph, listed) if graph else []
    if not graph:
        kind = "asmdef" if unity else "csproj"
        raise cs.NotNow(f"nothing checked: no {kind} file in this project")
    loops, order = cycles(graph), layers(graph)
    problems = [f"cycle: {' <-> '.join(loop)}" for loop in loops] + violations
    unnamed = [f"not judged: unresolved reference {item}" for item in lost]
    # A reference nobody could follow may close a cycle or be forbidden: never a pass.
    code = 1 if problems else 3 if lost else 0
    edges = sum(len(node["refs"]) for node in graph.values())
    summary = (
        f"csharp:graph: {len(graph)} assemblies, {edges} references, {len(order)} layers, "
        f"{len(loops)} cycles, {len(violations)} broken of {len(listed)} rules"
    )
    rows = [f"layer {at}: {', '.join(names)}" for at, names in enumerate(order)]
    if args.report:
        detail = [
            f"{name}: {', '.join(node['refs']) or '-'}" for name, node in sorted(graph.items())
        ]
        cs.write_report(args.report, [summary, *problems, *unnamed, *rows, *detail])
    if args.json:
        data = {
            "assemblies": graph,
            "cycles": loops,
            "layers": order,
            "violations": violations,
            "unresolved": lost,
        }
        print(json.dumps(data, sort_keys=True))
    else:
        print("\n".join(cs.bound([summary, *problems, *unnamed, *rows])))
    return code


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    sys.exit(main())
