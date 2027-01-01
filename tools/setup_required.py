"""Check, and with --fix repair, the tools Crepidoma requires: caveman, rtk and graphify.

Usage: setup_required.py [PROJECT] [--ci] | [PROJECT] --fix [--dry-run]

PROJECT is taken as it is; without it the project is the git top folder of the current one.
One line per tool: ok, or each missing part with the command that repairs it. --ci checks the
committed settings only (no installed plugins, PATH, user or local settings or graph index).
Exit 0 ok, 1 something is missing, 2 no project, it cannot be read, or usage.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# In a checkout the shared check lives in the plugin; the packaged hook has it beside this file.
PLUGIN_SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "crepidoma" / "scripts"
if PLUGIN_SCRIPTS.is_dir():
    sys.path.append(str(PLUGIN_SCRIPTS))

import required_tools  # noqa: E402


def report(found: dict[str, list[required_tools.Problem]], caveman: list[str]) -> list[str]:
    lines = []
    for tool, problems in found.items():
        if not problems:
            named = f" ({', '.join(caveman)})" if tool == "caveman" else ""
            lines.append(f"ok       {tool}{named}")
            continue
        parts = "; ".join(f"{p.part} -> {p.repair}" for p in problems)
        lines.append(f"MISSING  {tool}: {parts}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", nargs="?", help="default: the git top folder")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--ci", action="store_true", help="check committed settings only")
    mode.add_argument("--fix", action="store_true", help="repair what the project can carry")
    parser.add_argument("--dry-run", action="store_true", help="with --fix: change nothing")
    args = parser.parse_args(argv)
    if args.dry_run and not args.fix:
        parser.error("--dry-run needs --fix")
    if args.project is None:
        root = required_tools.project_root(Path.cwd())
        if root is None:
            print("not inside a git repository; name the project folder", file=sys.stderr)
            return 2
    else:
        root = Path(args.project).resolve()
    try:
        if args.fix:
            import setup_required_fix  # the packaged check hook ships without it

            required_tools.check(root, ci=True)  # unreadable: refuse before writing anything
            for line in setup_required_fix.fix(root, dry_run=args.dry_run):
                print(line)
        found = required_tools.check(root, ci=args.ci)
        enabled = required_tools.enabled_caveman(root, args.ci)
    except (required_tools.Unreadable, OSError, ValueError) as error:
        print(f"cannot read the project: {error}", file=sys.stderr)
        return 2
    if args.ci:
        print(
            "ci: committed settings only; installed plugins, PATH, local settings, index unchecked"
        )
    for line in report(found, enabled):
        print(line)
    return 1 if any(found.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
