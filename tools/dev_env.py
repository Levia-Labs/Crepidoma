"""Create or complete a gitignored .env from .env.example; values are never printed.

Usage: dev_env.py init [--example FILE] [--env FILE] [--secret KEY[:hex|base64|urlsafe[:BYTES]]]
       dev_env.py check [--example FILE] [--env FILE] [--strict]
Exit 0 ok, 1 refused or incomplete, 2 usage. Config: [dev.env] example, env, secrets.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

import dev_common as common
import dev_envfile as envfile
from dev_common import UsageError
from project_root import repo_top

EXAMPLE = ".env.example"  # the usual companion of the `.env` file that Docker Compose reads


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    sub = top.add_subparsers(dest="command", required=True)
    for name in ("init", "check"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--example", help="template that names every key")
        cmd.add_argument("--env", help="local file, default .env beside the template")
        cmd.add_argument("--secret", action="append", default=[], help="KEY[:KIND[:BYTES]]")
        cmd.add_argument("--report", help="write every line here")
        if name == "check":
            cmd.add_argument("--strict", action="store_true", help="unknown keys fail too")
    return top


def paths(args, config: dict) -> tuple[Path, Path]:
    cwd, top = Path.cwd(), repo_top(Path.cwd())
    if args.example:
        example = common.given_file(args.example, cwd, "--example")
    elif config.get("example"):
        example = common.given_file(str(config["example"]), top, "[dev.env] example")
    else:
        example = common.locate_dir(cwd, (EXAMPLE,), "--example") / EXAMPLE
    if args.env:
        env = cwd / args.env
    elif config.get("env"):
        env = top / str(config["env"])
    else:
        env = example.parent / ".env"
    env = env.resolve()
    if env == example or not env.parent.is_dir():
        raise UsageError("--env must be another file than the example, in an existing folder")
    return example, env


def wanted_secrets(args, config: dict, example: str) -> dict[str, tuple[str, int]]:
    """Markers in the example, then [dev.env] secrets, then --secret; the last one wins."""
    specs = envfile.marked(example)
    for spec in [*common.words(config.get("secrets")), *args.secret]:
        parts = spec.split(":")
        defaults = [envfile.DEFAULT_KIND[0], str(envfile.DEFAULT_KIND[1])]
        if len(parts) > 3:
            raise UsageError("--secret takes KEY[:KIND[:BYTES]]")
        specs[parts[0]] = tuple([*parts[1:], *defaults[len(parts) - 1 :]])
    keys = {entry.key for entry in envfile.parse(example, "example file")}
    wanted = {}
    for key, (kind, size) in specs.items():
        if key not in keys:
            raise UsageError(f"secret {key!r} is not a key of the example file")
        found = envfile.kind_size(kind, size)
        if not found:
            raise UsageError(
                f"secret {key}: kind is {'|'.join(envfile.KINDS)}, "
                f"bytes from 1 to {envfile.MAX_SECRET}"
            )
        wanted[key] = found
    return wanted


def read(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise UsageError(f"{path.name} is not UTF-8") from error


def is_ignored(path: Path) -> bool:
    command = ["git", "-C", str(path.parent), "check-ignore", "-q", "--", path.name]
    return subprocess.run(command, capture_output=True, check=False).returncode == 0


def init(env: Path, example: str, current: str, wanted: dict) -> tuple[list[str], int]:
    if not is_ignored(env):
        return [f"env: refused, {env.name} is not in gitignore; add it first"], 1
    bom = "\ufeff" if current.startswith("\ufeff") else ""
    plan = envfile.complete(example, current.removeprefix("\ufeff"), wanted)
    lines = [f"still the example's value: {key}" for key in plan.same]
    lines += [f"not added: {key}, line {n} of {env.name} names it" for key, n in plan.held]
    failed = 1 if plan.same or plan.held else 0
    if not plan.added and not plan.generated:
        state = "not complete" if plan.held else "already complete"
        return [*lines, f"env: {env.name} {state}"], failed
    handle = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "wb") as out:
        out.write((bom + plan.text).encode("utf-8"))
    lines += [f"added: {key}" for key in plan.added if key not in plan.generated]
    lines += [f"generated: {key}" for key in plan.generated]
    summary = f"env: wrote {env.name}, {len(plan.added)} added, {len(plan.generated)} generated"
    return [*lines, summary], failed


def shown(entry: envfile.Entry) -> str:
    """A key name; a mixed-case or long one may be a stray piece of a secret, so give its line."""
    name = entry.key
    if len(name) <= 64 and name in (name.upper(), name.lower()):
        return name
    return f"unrecognised name on line {entry.start + 1}"


def check(example: str, current: str, wanted: dict, strict: bool) -> tuple[list[str], int]:
    known = {entry.key: entry for entry in envfile.parse(example, "example file")}
    have = {entry.key: entry for entry in envfile.parse(current.removeprefix("\ufeff"))}
    missing = [f"missing: {key}" for key in known if key not in have]
    blank = [f"blank secret: {k}" for k in wanted if k in have and envfile.is_blank(have[k].raw)]
    same = [
        f"still the example's value: {key}"
        for key in wanted
        if key in have
        and not envfile.is_blank(have[key].raw)
        and envfile.plain(have[key].raw) == envfile.plain(known[key].raw)
    ]
    unknown = [f"unknown: {shown(entry)}" for key, entry in have.items() if key not in known]
    failed = bool(missing or blank or same or (strict and unknown))
    summary = (
        f"env:check: {'FAIL' if failed else 'PASS'} ({len(known)} keys, {len(missing)} missing, "
        f"{len(blank) + len(same)} secrets unset, {len(unknown)} unknown)"
    )
    return [*missing, *blank, *same, *unknown, summary], int(failed)


def run(args) -> int:
    config = common.section(Path.cwd(), "dev", "env")
    example_path, env = paths(args, config)
    example = read(example_path).removeprefix("\ufeff")
    if not envfile.parse(example, "example file"):
        raise UsageError(f"{example_path.name} names no key, so there is nothing to compare")
    wanted = wanted_secrets(args, config, example)
    current = read(env) if env.is_file() else ""
    if args.command == "init":
        lines, code = init(env, example, current, wanted)
    else:
        lines, code = check(example, current, wanted, args.strict)
    common.emit(lines, args.report)
    return code


def main(argv: list[str] | None = None) -> int:
    return common.run_main(lambda: run(parser().parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
