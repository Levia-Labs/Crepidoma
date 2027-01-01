"""Compile check of the changed assemblies without opening the editor.

Usage:
    unity_compile.py [FILES...] [--asm NAMES] [--dependents] [--no-tests] [--against REF]
                     [--force] [--project DIR] [--cache-dir DIR] [--dotnet PATH]
                     [--report FILE]

Without FILES or --asm the assemblies of the files changed against HEAD are built, with the test
assemblies that reference them. Each is `dotnet build` on a copy of the csproj Unity wrote, its
sources re-read from disk so new files count. References follow the asmdef (a predefined
assembly: Unity's fixed rule), and `file:` packages of the manifest count as project sources.
Copies, DLLs and the record of the last success go to
`--cache-dir`, `[unity] cache_dir` or the per-user cache; the project is not
written to. A successful run is skipped until a compile input changes. Needs the .NET SDK
(`--dotnet`, the DOTNET_ROOT variable, else PATH) and csproj files from one editor session.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

import unity_asmdef
import unity_common as common
import unity_csproj
import unity_defines
import unity_layout as layout
import unity_packages
import unity_stamp

# Any static method that syncs the project files will do; the Rider package's is one.
NO_CSPROJ = (
    "no csproj: open the editor once, or batch: task unity:execute -- --method <static sync "
    "method> (Rider package: Packages.Rider.Editor.RiderScriptEditor.SyncSolution)"
)
NO_DOTNET = "dotnet not found: pass --dotnet PATH or set DOTNET_ROOT"


def dotnet_of(argument: str | None, host: common.Host) -> str:
    """--dotnet, else the SDK under DOTNET_ROOT (Microsoft's variable), else PATH."""
    if argument:
        return argument
    root = host.env.get("DOTNET_ROOT")
    named = Path(root) / ("dotnet.exe" if host.platform == "win32" else "dotnet") if root else None
    return str(named) if named and named.is_file() else "dotnet"


def sdk_of(dotnet: str, root: Path, host: common.Host) -> str:
    """The SDK version that builds here; a global.json in the project chooses it."""
    code, output = host.run([dotnet, "--version"], cwd=root)
    if code == common.NOT_FOUND:
        raise common.UnityError(NO_DOTNET)
    return output.strip()


def references_of(
    graph: unity_asmdef.Graph, name: str, text: str, done: set[str], out: Path, off: set[str]
) -> dict[str, str]:
    """DLL of every assembly Unity would reference now: this run's, else the editor's.

    The asmdef decides. A predefined assembly has none: Unity's rule, and the packages
    its csproj lists.
    """
    wanted = set(graph.depends(name))
    if name not in graph.assemblies:
        wanted |= unity_csproj.project_references(text) & set(graph.cached)
    found = {}
    for ref in sorted(wanted - off):
        last = graph.root / layout.SCRIPT_ASSEMBLIES / f"{ref}.dll"
        if ref in done:
            found[ref] = str(out / f"{ref}.dll")
        elif last.is_file() and (ref in graph.cached or graph.sources(ref)):
            found[ref] = str(last)
    return found


def build(
    graph: unity_asmdef.Graph,
    name: str,
    done: set[str],
    off: set[str],
    cache: Path,
    host: common.Host,
    dropped: list,
    dotnet: str,
) -> list[str]:
    """Error lines of one assembly."""
    root, out = graph.root, cache / "out"
    text = (root / f"{name}.csproj").read_text(encoding="utf-8-sig")
    references = references_of(graph, name, text, done, out, off)
    own = name in graph.assemblies
    # A DLL of this run replaces the editor's, and what is left out has none.
    text = unity_csproj.drop_built(
        text, lambda ref: own or ref in done or ref in off or ref not in graph.cached
    )
    sources = [str(s) for s in graph.sources(name)]
    folder = cache / name
    folder.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    text, gone = unity_csproj.fix_paths(unity_csproj.render(text, sources, references), root)
    dropped.extend(gone)
    project = folder / f"{name}.csproj"
    project.write_text(text, encoding="utf-8")
    # Never up to date against what an earlier run left in the cache.
    command = [dotnet, "build", str(project), "--no-incremental", "-nologo", "-v", "q"]
    command.append("-clp:ErrorsOnly")
    command += [f"-p:OutputPath={out}{os.sep}", "-p:GenerateAssemblyInfo=false"]
    # The copy must build the same wherever the cache is: no build files from folders above.
    command += ["-p:ImportDirectoryBuildProps=false", "-p:ImportDirectoryBuildTargets=false"]
    code, output = host.run(command, cwd=root)
    if code == common.NOT_FOUND:
        raise common.UnityError(NO_DOTNET)
    errors = unity_csproj.parse_errors(output)
    if code and not errors:
        errors = [f"{name}: dotnet build failed (exit {code})", *output.strip().splitlines()[-8:]]
    return errors


def named(graph: unity_asmdef.Graph, given: str) -> str:
    """A file argument as a project path, or absolute when a local package holds it."""
    path = Path(given.replace("\\", "/"))
    for found in ((Path.cwd() / path).resolve(), (graph.root / path).resolve()):
        if found.is_relative_to(graph.root) or not found.is_file():
            continue
        if any(found.is_relative_to(package) for package in graph.packages):
            return found.as_posix()
    return common.inside_project(graph.root, given)


def targets_of(
    args: argparse.Namespace, graph: unity_asmdef.Graph, host: common.Host
) -> tuple[set[str], set[str]]:
    """(assemblies to build, those changed themselves)."""
    asm = [common.safe_name(a) for a in re.split(r"[,; ]+", args.asm or "") if a]
    known = set(graph.assemblies) | set(unity_asmdef.PREDEFINED)
    if unknown := [a for a in asm if a not in known]:
        raise common.UnityError(f"no assembly named {', '.join(unknown)}")
    files = [named(graph, f) for f in args.files]
    if not asm and not files:
        files = common.changed_files(graph.root, host, args.against)
        files += unity_packages.changed(graph.packages, host, args.against)
    # Changed themselves, not merely reached by a change elsewhere.
    direct = graph.plan(asm, [f for f in files if not graph.reaches_all(f)], tests=False)
    names = graph.plan(asm, files, not args.no_tests, args.dependents)
    # An assembly left without sources: what referenced it has to be built instead.
    for name in [n for n in direct if not graph.sources(n)]:
        names |= graph.dependents({name})
    targets = {common.safe_name(n) for n in names if graph.sources(n)}
    return targets, direct


def compile_(args: argparse.Namespace, host: common.Host) -> int:
    config = common.load_config()
    root = common.find_project(args.project)
    cache = common.folder(
        args.cache_dir,
        config.get("cache_dir"),
        root,
        lambda: common.scratch(host, root) / "compile",
    )
    graph = unity_asmdef.scan(root)
    if loop := graph.cycle():
        message = f"compile=fail asmdef reference cycle: {' -> '.join(loop)}"
        raise common.UnityError(message, 1)
    targets, direct = targets_of(args, graph, host)
    if not targets:
        if args.files or args.asm:
            raise common.UnityError("nothing to compile for the named files or assemblies")
        print("compile=none nothing changed that the compiler reads")
        return 0
    targets |= graph.stale(targets, root / layout.SCRIPT_ASSEMBLIES)
    off = {name for name in graph.assemblies if unity_defines.excluded(graph, name)}
    left = ", ".join(sorted(targets & off))
    note = [f"not for this editor: {left}"] if left else []
    targets -= off
    if not targets:
        head = "compile=none nothing the editor compiles changed"
        common.emit([head, *note], args.report)
        return 0
    dotnet = dotnet_of(args.dotnet, host)
    key = unity_stamp.input_key(graph, sdk_of(dotnet, root, host))
    if not args.force and unity_stamp.cached(cache, key, targets):
        head = f"compile=ok cached={key[:10]} assemblies={len(targets)}"
        common.emit([head, *note], args.report)
        return 0
    # Only this run's success is recorded, and nothing an earlier run built is referenced.
    unity_stamp.forget(cache)
    for old in (cache / "out").glob("*.dll"):
        old.unlink()
    predefined = targets & set(unity_asmdef.PREDEFINED)
    deps = {n: set(graph.depends(n)) for n in targets}
    for name in predefined:
        deps[name] |= targets - predefined
    started = host.clock()
    failed, unbuilt, skipped, dropped, lines = [], [], [], [], []
    done: set[str] = set()
    for name in unity_asmdef.build_order(targets, deps):
        assembly = graph.assemblies.get(name)
        if not (root / f"{name}.csproj").is_file():
            # An asmref adds files to a package assembly Unity may write no csproj for.
            borrowed = name in graph.borrowed
            why = "not checked, no csproj of its package" if borrowed else "no csproj"
            if assembly and (assembly.test or borrowed) and name not in direct:
                skipped.append(name)
                lines.append(f"{name}: {why}" if borrowed else f"{name}: skip, {why} yet")
            else:
                unbuilt.append(name)
                lines.append(f"{name}: {why}")
            continue
        errors = build(graph, name, done, off, cache, host, dropped, dotnet)
        if errors:
            failed.append(name)
            lines += [f"{name}: FAIL", *errors]
        else:
            done.add(name)
    if unbuilt:
        # First, so that a long list never pushes it out of the receipt.
        lines.insert(0, NO_CSPROJ)
    if dropped:
        gone = ", ".join(sorted(set(dropped)))
        lines.append(f"dropped {len(dropped)} missing references ({gone})")
    nothing_built = len(unbuilt) + len(skipped) == len(targets)
    verdict = "fail" if failed else "not-run" if unbuilt or nothing_built else "ok"
    head = (
        f"compile={verdict} assemblies={len(targets)} failed={len(failed)} "
        f"skipped={len(skipped) + len(unbuilt)} time={host.clock() - started:.1f}s"
    )
    common.emit([head, *note, *lines], args.report)
    if failed:
        return 1
    if verdict == "not-run":
        return 3
    # What was skipped stays unrecorded, so the next run tries it again.
    unity_stamp.stamp(cache, key, targets - set(skipped))
    return 0


def main(argv: list[str] | None = None, host: common.Host | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="*")
    parser.add_argument("--asm", help="assembly names, comma separated")
    parser.add_argument("--dependents", action="store_true", help="every assembly referencing them")
    parser.add_argument("--no-tests", action="store_true", help="skip referencing test assemblies")
    parser.add_argument("--against", help="a branch or commit instead of HEAD")
    parser.add_argument("--force", action="store_true", help="build even when inputs are unchanged")
    parser.add_argument("--project")
    parser.add_argument("--cache-dir", help="folder for project copies, DLLs and the last result")
    parser.add_argument("--dotnet", help="the dotnet executable")
    parser.add_argument("--report", help="write every line to this file")
    args = parser.parse_args(argv)
    return common.entry(lambda: compile_(args, host or common.Host()))


if __name__ == "__main__":
    sys.exit(main())
