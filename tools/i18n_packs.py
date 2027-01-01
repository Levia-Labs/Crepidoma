"""Check and edit translation packs by key, without reading a pack whole.

Usage: i18n_packs.py check|todo LANG|get KEY|set FILE|rm KEY... [--packs-dir DIR]
       [--pattern {locale}.json] [--base CODE] [--locales a,b] [--stub PREFIX] [--report FILE]
Every option but --report may be a key of `[i18n]` in crepidoma.toml (stub_prefix for --stub).
Packs are JSON objects, nested or flat as the base pack is; set and rm touch only the named keys.
set checks translations against the base as edited, and writes all packs or none.
Exit codes: 0 ok, 1 a finding, 2 usage or nothing to check.
"""

import argparse
import json
import sys
from pathlib import Path

import i18n_keys
from i18n_files import (
    Pack,
    Packs,
    Shape,
    UsageError,
    find_packs,
    load_packs,
    rebased,
    write_packs,
)
from i18n_text import delete, set_value, style_of
from web_common import emit, load_json, setting

COUNTED = ("missing", "extra", "placeholders")  # always in a pack's summary line
FAILING = (*COUNTED, "branches", "wrong-shape", "placeholder-text", "empty")
WARNING = ("missing-many", "branches-many")  # printed, never failing


def compared(base_code: str, loaded: dict[str, Pack], stub: str | None) -> dict[str, dict]:
    base = loaded[base_code].flat
    others = [pack.flat for code, pack in loaded.items() if code != base_code]
    fixed = i18n_keys.fixed_keys(base, others)
    out = {}
    for code, pack in loaded.items():
        kept = set(base) if code == base_code else fixed
        out[code] = i18n_keys.compare(base, pack.flat, kept, stub, code)
        out[code]["wrong-shape"] = list(pack.stray)
    return out


def check(args: argparse.Namespace, packs: Packs) -> int:
    loaded, _ = load_packs(packs)
    results = compared(packs.base, loaded, args.stub)
    failed = [code for code, found in results.items() if any(found[kind] for kind in FAILING)]
    keys = len(loaded[packs.base].flat)
    summary, detail, warnings = [], [], []
    for code, found in results.items():
        warned = [
            f"{code} warning {kind.removesuffix('-many')} {key}"
            for kind in WARNING
            for key in found[kind]
        ]
        if any(found.values()):
            shown = [*COUNTED, *(k for k in (*FAILING[3:], "same") if found[k])]
            counts = [f"{kind} {len(found[kind])}" for kind in shown]
            counts += [f"warnings {len(warned)}"] if warned else []
            summary.append(f"{code} {' '.join(counts)}")
        detail += [f"{code} {kind} {key}" for kind in FAILING for key in found[kind]]
        warnings += warned
    state = f"fail {len(failed)} of" if failed else "ok"
    head = f"{state} {len(loaded)} packs, {keys} keys, base {packs.base}"
    head += f", {len(warnings)} warnings" if warnings else ""
    emit([head, *summary, *detail, *warnings], args.report)
    return 1 if failed else 0


def todo(args: argparse.Namespace, packs: Packs) -> int:
    loaded, _ = load_packs(packs)
    base = loaded[packs.base].flat
    results = compared(packs.base, loaded, args.stub)
    if args.lang == "all":
        lines = [
            f"{code} missing {len(found['missing'])} same {len(found['same'])}"
            + (f" empty {len(found['empty'])}" if found["empty"] else "")
            for code, found in results.items()
            if code != packs.base
        ]
        emit(lines, args.report)
        return 0
    if args.lang not in loaded:
        raise UsageError(f"unknown locale {args.lang}")
    found = results[args.lang]
    kinds = ("missing", "missing-many", "same", "placeholder-text", "empty")
    wanted = {key for kind in kinds for key in found[kind]}
    if args.keys:
        wanted &= set(args.keys.split(","))
    lines = [
        f"{key}\t{one_line(i18n_keys.source(base, key))}"
        for key in i18n_keys.ordered(base)
        if key in wanted
    ]
    emit(lines or [f"{args.lang}: nothing to translate"], args.report)
    return 0


def one_line(value: object) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text.replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")


def get(args: argparse.Namespace, packs: Packs) -> int:
    codes = args.langs.split(",") if args.langs else list(packs.files)
    if unknown := [code for code in codes if code not in packs.files]:
        raise UsageError(f"unknown locale {', '.join(unknown)}")
    loaded, _ = load_packs(packs)
    lines = [
        f"{code}\t{one_line(loaded[code].flat[args.key])}"
        if args.key in loaded[code].flat
        else f"{code}\t<missing>"
        for code in codes
    ]
    emit(lines, args.report)
    return 0 if any(args.key in loaded[code].flat for code in codes) else 1


def edited(pack: Pack, base: Pack, shape: Shape, values: dict) -> str:
    """The pack's text with the values set; a stray spelling of a set key goes away."""
    text = pack.text
    order = [shape.path(key) for key in i18n_keys.ordered(base.flat)]
    style = style_of(pack.text, like=base.text)
    for key, value in values.items():
        if key in pack.stray:
            text = delete(text, pack.stray[key])
        text = set_value(text, shape.path(key), value, order, style)
    return text


def set_values(args: argparse.Namespace, packs: Packs) -> int:
    try:
        payload = load_json(Path(args.file).read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise UsageError(f"{args.file}: {error}") from error
    if not isinstance(payload, dict) or not all(isinstance(v, dict) for v in payload.values()):
        raise UsageError('FILE holds {"locale": {"dotted.key": value}}')
    if not any(payload.values()):
        raise UsageError(f"{args.file} holds no values")
    loaded, shape = load_packs(packs)
    after, changes = loaded, {}
    if packs.base in payload:
        base = loaded[packs.base]
        changes[packs.base] = edited(base, base, shape, payload[packs.base])
        after, shape = rebased(loaded, packs.base, changes[packs.base])
    base = after[packs.base]
    bad = []
    for code, values in payload.items():
        if code not in loaded:
            bad.append(f"{code}\tunknown locale")
        elif code != packs.base:
            bad += [f"{code}\t{k}" for k in values if not i18n_keys.accepts(base.flat, k, code)]
    if bad:
        emit(bad, args.report)
        return 1
    for code, values in payload.items():
        if code != packs.base:
            changes[code] = edited(after[code], base, shape, values)
    write_packs([(loaded[code], changes[code]) for code in payload])
    emit([f"{code}: {len(values)} set" for code, values in payload.items()], args.report)
    return 0


def remove(args: argparse.Namespace, packs: Packs) -> int:
    loaded, _ = load_packs(packs)
    changes, total = [], 0
    for pack in loaded.values():
        text = pack.text
        for path, _value in i18n_keys.leaves(pack.data):
            if any(i18n_keys.under(".".join(path), name) for name in args.keys):
                text = delete(text, path)
                total += 1
        changes.append((pack, text))
    write_packs(changes)
    print(f"removed {total}")
    return 0 if total else 1


COMMANDS = {"check": check, "todo": todo, "get": get, "set": set_values, "rm": remove}


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    for flag in ("--packs-dir", "--pattern", "--base", "--locales", "--stub", "--report"):
        common.add_argument(flag)
    parser = argparse.ArgumentParser(prog="i18n_packs", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    parsers = {name: sub.add_parser(name, parents=[common]) for name in COMMANDS}
    parsers["todo"].add_argument("lang", help="a locale, or all for counts")
    parsers["todo"].add_argument("--keys", help="comma list")
    parsers["get"].add_argument("key")
    parsers["get"].add_argument("--langs", help="comma list")
    parsers["set"].add_argument("file", help="JSON file {locale: {dotted.key: value}}")
    parsers["rm"].add_argument("keys", nargs="+")
    return parser


def main(argv: list[str] | None = None) -> int:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure:
        reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        stub = setting(args.stub, "i18n", "stub_prefix")
        args.stub = str(stub) if stub else None
        packs = find_packs(args.packs_dir, args.pattern, args.base, args.locales)
        return COMMANDS[args.command](args, packs)
    except UsageError as error:
        print(f"i18n: {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as error:
        print(f"i18n: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
