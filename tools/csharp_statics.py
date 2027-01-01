"""Static state that survives entering Play Mode with domain reload off.

Usage: csharp_statics.py [--project DIR] [--root DIR]... [--folder F] [--type NAME]
       [--baseline FILE] [--update-baseline]
       [--reset-attribute NAME]... [--reset-method NAME]... [--report FILE]
A mutable static is covered when a reset hook assigns or clears it, or its line carries [csharp]
lifetime_marker with a reason (refused for Unity object types). The baseline only ever shrinks.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import csharp_source as cs
import ratchet
from csharp_assemblies import unshipped
from csharp_statics_parse import Reader, Static, TypeInfo

# Unity attributes that run on every entry to Play Mode; projects add their own through config.
OPTIONS = {
    "statics_skip": [],
    "reset_attributes": ["RuntimeInitializeOnLoadMethod", "InitializeOnEnterPlayMode"],
    "reset_load_types": ["SubsystemRegistration"],
    "reset_methods": [],
    "lifetime_marker": "",  # off until the project names one
    "statics_immutable": [],
    "statics_baseline": "",
}


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text)


# Engine reference types: a lifetime mark cannot excuse holding one across sessions.
UNITY_TYPES = _words(
    "Material Mesh Texture2D Texture3D Texture RenderTexture GameObject Transform Shader Sprite "
    "AudioClip ScriptableObject Camera Light Font TMP_FontAsset ComputeShader MonoBehaviour "
    "Component AudioSource Renderer MeshRenderer MeshFilter ParticleSystem Cubemap RectTransform "
    "Collider Animator Canvas Image TMP_Text"
)
UNITY_ROOTS = ("MonoBehaviour", "ScriptableObject", "Component")
# .NET and Unity types a `readonly` reference cannot carry state in.
IMMUTABLE = frozenset(
    _words(
        "bool byte sbyte short ushort int uint long ulong nint nuint float double decimal char "
        "string object Boolean Byte SByte Int16 UInt16 Int32 UInt32 Int64 UInt64 Single Double "
        "Decimal Char String Vector2 Vector3 Vector4 Vector2Int Vector3Int Color Color32 "
        "Quaternion Rect RectInt Bounds Matrix4x4 Plane Ray LayerMask ProfilerMarker TimeSpan "
        "DateTime Guid Regex CultureInfo Comparison Func Action"
    )
)
VALUE_DECL = re.compile(r"\b(?:struct|enum)\s+(\w+)")
CLASS_BASES = re.compile(r"\bclass\s+(\w+)\s*(?:<[^>{]*>)?\s*:\s*([^{;]+)")
CALL = re.compile(r"(?<![\w.])(?:(\w+)\s*\.\s*)?(\w+)\s*(?:<[^<>()]*>)?\s*\(")
WRITE = re.compile(
    r"(?<![\w.])((?:\w+\s*\??\.\s*)*?\w+(?:\s*\??\.\s*\w+)*?)"
    r"(?:\s*=(?![=>])|\s*\??\.\s*(?:Clear|Dispose|Release|Reset|Fill)\s*\()"
)
CLEARED = re.compile(r"\bClear\s*\(\s*([\w.]+)")


@dataclass
class Scan:
    types: dict[str, TypeInfo] = field(default_factory=dict)  # partial parts merged
    values: set[str] = field(default_factory=set)
    unity: set[str] = field(default_factory=lambda: set(UNITY_ROOTS))
    options: dict = field(default_factory=dict)
    files: list[str] = field(default_factory=list)


@dataclass
class Finding:
    key: str
    item: Static


def settings(config: dict, extra: dict | None = None) -> dict:
    merged = {**config}
    for key, default in OPTIONS.items():
        value = (extra or {}).get(key, config.get(key, default))
        if not isinstance(value, type(default)):
            raise cs.UsageError(f"crepidoma.toml: csharp.{key} must be {type(default).__name__}")
        merged[key] = value
    return merged


def scan(
    root: Path, extra: dict | None = None, folder: str | None = None, config: dict | None = None
) -> Scan:
    options = settings(config or cs.open_project(argparse.Namespace(project=None), root)[1], extra)
    out = Scan(options=options)
    skip, editor = options["statics_skip"], unshipped(root)
    skipped = tuple(f"{name.strip('/')}/" for name in skip)
    prefix = folder.replace("\\", "/").strip("/") + "/" if folder else ""
    bases: list[tuple[str, set[str]]] = []
    for path in cs.list_files(root, cs.specs(options, "cs")):
        if path.startswith(skipped) or editor(path):
            continue
        out.files.append(path)
        source = cs.read(root / path)
        out.values.update(VALUE_DECL.findall(source))
        for name, listed in CLASS_BASES.findall(source):
            bases.append((name, set(re.findall(r"\w+", re.sub(r"<[^>]*>", "", listed)))))
        # Reset hooks and statics both need the keyword; other files cannot hold either.
        if "static" not in source or not path.startswith(prefix):
            continue
        for info in Reader(source, path, options).read():
            held = out.types.setdefault(info.key, TypeInfo(info.key, info.name))
            held.statics += info.statics
            held.hooks += info.hooks
            for name, texts in info.methods.items():
                held.methods.setdefault(name, []).extend(texts)
    while grew := {name for name, listed in bases if listed & out.unity} - out.unity:
        out.unity |= grew
    return out


def reached(result: Scan) -> set[tuple[str, str]]:
    """(type key, static name) every hook writes, following calls into scanned static methods."""
    by_name = {info.name: info.key for info in result.types.values()}
    queue = [(key, body) for key, info in result.types.items() for body in info.hooks]
    seen: set[tuple[str, str]] = set()
    written: set[tuple[str, str]] = set()
    while queue:
        key, body = queue.pop()
        for qualifier, method in CALL.findall(body):
            target = by_name.get(qualifier) if qualifier else key
            if target and (target, method) not in seen:
                seen.add((target, method))
                queue += [(target, text) for text in result.types[target].methods.get(method, [])]
        for chain in [*WRITE.findall(body), *CLEARED.findall(body)]:
            parts = re.findall(r"\w+", chain)
            written.add((key, parts[0]))
            written.update((by_name[a], b) for a, b in pairwise(parts) if a in by_name)
    return written


def uncovered(result: Scan) -> list[Finding]:
    unity = re.compile(r"\b(?:" + "|".join(map(re.escape, {*UNITY_TYPES, *result.unity})) + r")\b")
    immutable = IMMUTABLE | result.values | set(result.options["statics_immutable"])
    written = reached(result)
    found = []
    for key, info in result.types.items():
        for item in info.statics:
            base = re.sub(r"<.*|\?$", "", item.type).rsplit(".", 1)[-1]
            if item.instance and base in immutable:
                continue
            if (item.mark and not unity.search(item.type)) or (key, item.name) in written:
                continue
            found.append(Finding(f"{key}.{item.name}", item))
    return sorted(found, key=lambda f: (f.item.path, f.item.line, f.key))


def listing(result: Scan, type_name: str) -> list[str]:
    written = reached(result)
    rows = []
    for key, info in result.types.items():
        if info.name != type_name:
            continue
        for item in info.statics:
            tail = f" lifetime: {item.mark}" if item.mark else ""
            state = "yes" if (key, item.name) in written else "no"
            rows.append(
                (item.path, item.line, f"{item.name} = {item.init[:60]} reset={state}{tail}")
            )
    return [f"{path}:{line} {text}" for path, line, text in sorted(rows)]


def run(argv: list[str] | None) -> int:
    parser = cs.project_parser("csharp:statics", __doc__)
    parser.add_argument("--folder", help="report only statics under this folder")
    parser.add_argument("--type", help="list every static of one type, covered or not")
    parser.add_argument("--baseline", help="accepted findings; [csharp] statics_baseline")
    parser.add_argument(
        "--update-baseline", action="store_true", help="create it, or drop fixed entries"
    )
    parser.add_argument(
        "--reset-attribute", action="append", help="adds to [csharp] reset_attributes"
    )
    parser.add_argument("--reset-method", action="append", help="adds to [csharp] reset_methods")
    parser.add_argument("--report", help="write every row to this file")
    args = parser.parse_args(argv)
    root, config = cs.open_project(args)
    options = settings(config)
    extra = {
        "reset_attributes": [*options["reset_attributes"], *(args.reset_attribute or [])],
        "reset_methods": [*options["reset_methods"], *(args.reset_method or [])],
    }
    # A flag is relative to where it was typed; a config entry to the file holding it.
    held = None
    if args.baseline:
        held = Path.cwd() / args.baseline
    elif options["statics_baseline"]:
        held = cs.layout.repo_top(Path.cwd()) / options["statics_baseline"]
    folder = cs.inside(root, args.folder, typed=True) + "/" if args.folder else ""
    if args.update_baseline and (args.folder or args.type or not held):
        raise cs.UsageError(
            "--update-baseline needs the whole tree and "
            "--baseline FILE or [csharp] statics_baseline"
        )
    # Hooks anywhere may reset statics under --folder, so the folder filters findings, not the scan.
    result = scan(root, extra, config=config)
    if not any(path.startswith(folder) for path in result.files):
        raise cs.UsageError(
            "statics: no C# file scanned; check --folder, --root, [csharp] roots and statics_skip"
        )
    if args.type:
        rows = listing(result, args.type)
        if args.report:
            cs.write_report(args.report, rows)
        print("\n".join(cs.bound(rows)) if rows else f"{args.type}: no type with static state")
        return 0 if rows else 1
    found = uncovered(result)
    found = [f for f in found if f.item.path.startswith(folder)]
    # An entry is "key|path": the path says whether a narrowed update may drop it.
    entries = ratchet.read_baseline(held) if held else {}
    accepted = {entry.split("|")[0] for entry in entries}
    if args.update_baseline:
        keep = {f"{f.key}|{f.item.path}" for f in found if not held.is_file() or f.key in accepted}
        if args.root:
            narrowed = tuple("" if name == "." else f"{name}/" for name in config["roots"])
            keep |= {e for e in entries if not e.partition("|")[2].startswith(narrowed)}
        try:
            target = cs.path_guard.checked(held)
        except ValueError as error:
            raise cs.UsageError(str(error)) from None
        ratchet.write_baseline(target, dict.fromkeys(keep, 1))
        print(f"baseline: {len(keep)} accepted static(s)")
        return 0
    new = [f for f in found if f.key not in accepted]
    rows = [f"{f.item.path}:{f.item.line} {f.key} ({f.item.type})" for f in new]
    if args.report:
        cs.write_report(args.report, rows)
    summary = (
        f"statics: {len(found)} without a reset, {len(new)} beyond the baseline ({len(accepted)})"
    )
    print("\n".join([*(cs.bound(rows, 19, 900) if rows else []), summary]))
    return 1 if new else 0


def main(argv: list[str] | None = None) -> int:
    return cs.run_main(run, argv)


if __name__ == "__main__":
    raise SystemExit(main())
