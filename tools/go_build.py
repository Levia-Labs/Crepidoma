"""Build one Go main package for named targets, with version data passed in.

Usage: go_build.py --out DIR --target OS/ARCH... [--package PKG] [--name NAME] [--version V]
       [--version-var PKG.VAR] [--set PKG.VAR=VALUE]... [--cgo] [--project DIR] [--go PATH]
Keys in `[go]` of crepidoma.toml: targets, out, package, name, version_var.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from path_guard import checked
from project_root import config_table, find_root, repo_top

TARGET = re.compile(r"[a-z0-9]+/[a-z0-9]+")
WORD = re.compile(r"[0-9A-Za-z_][\w.+-]*")
VARIABLE = re.compile(r"[\w./-]+\.[A-Za-z_]\w*")


def ldflag(name: str, value: str) -> str:
    """One `-X` entry, quoted the way the go command splits `-ldflags`."""
    if not VARIABLE.fullmatch(name) or not (value.isprintable() or not value):
        raise ValueError(f"--set needs PKG.VAR=VALUE on one line, got name {name!r}")
    field = f"{name}={value}"
    if not re.search(r"[\s'\"]", field):
        return f"-X {field}"
    quote = next((q for q in "'\"" if q not in field), None)
    if not quote:
        raise ValueError(f"the value of {name} holds both quote characters")
    return f"-X {quote}{field}{quote}"


def settings(args: argparse.Namespace, cwd: Path) -> dict:
    """Validated inputs: arguments first, then `[go]`."""
    table = config_table(cwd, "go")
    targets = args.target or table.get("targets")
    if not targets or not isinstance(targets, list):
        raise ValueError("pass --target OS/ARCH or list targets under [go]")
    if not all(TARGET.fullmatch(str(t)) for t in targets):
        raise ValueError("each --target must read OS/ARCH")
    if args.out:
        out = cwd / args.out
    elif table.get("out"):
        out = repo_top(cwd) / str(table["out"])
    else:
        raise ValueError("pass --out DIR or set out under [go]")
    package = args.package or str(table.get("package", "."))
    name = args.name or str(table.get("name", ""))
    if package.startswith("-"):
        raise ValueError("--package must be a package path")
    if any(value and not WORD.fullmatch(value) for value in (name, args.version)):
        raise ValueError("--name and --version may hold letters, digits and . _ + - only")
    pairs = [item.partition("=") for item in args.set or []]
    if not all(mark for _, mark, _ in pairs):
        raise ValueError("--set needs PKG.VAR=VALUE")
    flags = [ldflag(key, value) for key, _, value in pairs]
    variable = args.version_var or table.get("version_var")
    if args.version_var and not args.version:
        raise ValueError("--version-var needs --version")
    if variable and args.version:
        flags.insert(0, ldflag(str(variable), args.version))
    return {
        "targets": [str(t) for t in targets],
        "out": checked(out),
        "package": package,
        "name": name,
        "flags": " ".join(flags),
    }


def main(argv: list[str] | None = None, run=subprocess.run) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    for flag in ("--out", "--package", "--name", "--version", "--version-var"):
        parser.add_argument(flag)
    for flag in ("--project", "--go"):
        parser.add_argument(flag)
    parser.add_argument("--target", action="append")
    parser.add_argument("--set", action="append")
    parser.add_argument("--cgo", action="store_true")
    args = parser.parse_args(argv)
    go = args.go or os.environ.get("GO") or shutil.which("go")
    options = {"capture_output": True, "encoding": "utf-8", "errors": "replace", "check": False}
    try:
        if not go:
            raise ValueError("go not found; pass --go PATH or set GO")
        cwd = Path.cwd()
        plan = settings(args, cwd)
        options["cwd"] = find_root("go", cwd, args.project)
        environments = {}
        for target in plan["targets"]:
            system, arch = target.split("/")
            cgo = {} if args.cgo else {"CGO_ENABLED": "0"}
            environments[target] = {**os.environ, "GOOS": system, "GOARCH": arch, **cgo}
        listing = [go, "list", "-f", "{{.ImportPath}} {{.Name}}", plan["package"]]
        listed = run(listing, env=environments[plan["targets"][0]], **options)
        found = [line.split() for line in listed.stdout.splitlines() if line.strip()]
        if listed.returncode or len(found) != 1 or found[0][-1] != "main":
            detail = " ".join(listed.stderr.split())[:200]
            raise ValueError(f"--package {plan['package']} is not one main package {detail}")
        parts = found[0][0].split("/")
        if len(parts) > 1 and re.fullmatch(r"v\d+", parts[-1]):
            parts.pop()
        name = plan["name"] or parts[-1]
        plan["out"].mkdir(parents=True, exist_ok=True)
        built, errors = [], []
        for target, env in environments.items():
            system, arch = target.split("/")
            suffix = ".exe" if system == "windows" else ""
            stem = "-".join(filter(None, [name, args.version, system, arch]))
            path = plan["out"] / f"{stem}{suffix}"
            command = [go, "build", "-trimpath", "-ldflags", plan["flags"], "-o", str(path)]
            done = run([*command, plan["package"]], env=env, **options)
            if done.returncode or not path.is_file() or not path.stat().st_size:
                lines = done.stderr.strip().splitlines()[:3] or ["no output file"]
                errors += [f"{target}: {line}" for line in lines]
            else:
                built.append(f"{path.name} ({path.stat().st_size} bytes)")
    except (ValueError, OSError) as error:
        print(f"go:build: {error}", file=sys.stderr)
        return 2
    print(f"build: built {len(built)} of {len(environments)} into {plan['out'].name}/")
    for line in [*errors, *built][:12]:
        print(f"  {line[:90]}")
    return int(len(built) != len(environments))


if __name__ == "__main__":
    raise SystemExit(main())
