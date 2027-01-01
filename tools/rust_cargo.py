"""Run cargo over one workspace and print counts and failing items only.

Usage: rust_cargo.py {check,clippy,test,fmt,fmt-check,build} [--workspace DIR] [--cargo PATH]
       [--release] [--report FILE] [--deny-warnings | --allow-warnings] [-- CARGO ARGS]
The workspace is `--workspace`, else `[roots] rust` in crepidoma.toml, else the one found.
A run that compiled, tested or formatted nothing fails.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import rust_report
from path_guard import checked
from project_root import RootError, config_table, find_root, git_files, has_marker, repo_top

COMMANDS = ("check", "clippy", "test", "fmt", "fmt-check", "build")
SHOWN, WIDTH, BUDGET = 12, 160, 900


def workspace(cwd: Path, given: str | None) -> Path:
    """The workspace root: members of one `[workspace]` do not count as separate projects."""
    # a root the user named or configured is used or refused, never replaced
    chosen = given or config_table(cwd, "roots").get("rust")
    try:
        return find_root("rust", cwd, given, flag="--workspace")
    except RootError:
        top = repo_top(cwd)
        folders = sorted({(top / name).parent for name in git_files(top, ["Cargo.toml"])})
        outer = [f for f in folders if not any(other in f.parents for other in folders)]
        if not chosen and len(outer) == 1 and has_marker(outer[0], ["Cargo.toml"]):
            manifest = (outer[0] / "Cargo.toml").read_text(encoding="utf-8-sig")
            if "workspace" in tomllib.loads(manifest):
                return outer[0]
        raise


def cargo_command(cargo: str, args: argparse.Namespace, extra: list[str]) -> list[str]:
    if args.command.startswith("fmt"):
        check = ["--check"] if args.command == "fmt-check" else []
        return [cargo, "fmt", "--all", *check, *extra]
    command = [cargo, args.command, "--workspace"]
    if args.command in ("check", "clippy"):
        command.append("--all-targets")
    command.append("--no-fail-fast" if args.command == "test" else "--message-format=json")
    if args.release:
        command.append("--release")
    return [*command, *extra]


def judge_build(args, code: int, out: str, err: str) -> tuple[str, list[str], bool]:
    errors, warnings, artifacts, executables = rust_report.diagnostics(out)
    strict = args.deny_warnings or (args.command == "clippy" and not args.allow_warnings)
    items = [*errors, *warnings]
    if code and not errors:
        items = rust_report.error_lines(err) or err.strip().splitlines()[-5:] or items
    counts = f"{plural(len(errors), 'error')}, {plural(len(warnings), 'warning')}"
    head = f"{counts}, {plural(artifacts, 'target')}"
    if args.command == "build" and executables:
        head += f"; executables: {', '.join(sorted(set(executables)))}"
    if not code and not artifacts:
        head += " (nothing was compiled)"
    failed = bool(code or errors or not artifacts or (strict and warnings))
    return head, items, failed


def judge_test(code: int, out: str, err: str) -> tuple[str, list[str], bool]:
    passed, failures, ignored = rust_report.test_totals(out)
    items = rust_report.test_failures(out)
    if code and not items:
        items = rust_report.error_lines(err + out) or err.strip().splitlines()[-5:]
    head = f"{passed} passed, {failures} failed, {ignored} ignored"
    if not passed + failures:
        head += " (no tests ran)"
    return head, items, bool(code or failures or not passed + failures)


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def run_fmt(args, root: Path, command: list[str], invoke) -> tuple[str, list[str], bool]:
    probe = command if args.command == "fmt-check" else [*command[:3], "--check", *command[3:]]
    first = invoke(probe)
    files = []
    for name in rust_report.formatting_files(first.stdout):
        path = Path(name)
        files.append(path.relative_to(root).as_posix() if path.is_relative_to(root) else name)
    items = files or rust_report.error_lines(first.stderr)
    sources = len([n for n in git_files(root, ["*.rs"]) if not n.startswith("target/")])
    if not sources:
        return "no .rs file in the workspace, nothing was checked", items, True
    if first.returncode and not files:
        return "cargo fmt failed", items or first.stderr.strip().splitlines()[-5:], True
    if args.command == "fmt" and files:
        done = invoke(command)
        if done.returncode:
            return "cargo fmt failed", done.stderr.strip().splitlines()[-5:], True
        return f"rewrote {plural(len(files), 'file')}", items, True
    if files:
        verb = "needs" if len(files) == 1 else "need"
        return f"{plural(len(files), 'file')} {verb} formatting", items, True
    return f"ok, {plural(sources, '.rs file')}", [], bool(first.returncode)


def receipt(head: str, items: list[str]) -> str:
    """The head and as many items as fit the output budget."""
    lines, size = [head], len(head.encode())
    for item in items[:SHOWN]:
        line = "  " + (item if len(item) <= WIDTH else item[: WIDTH - 1] + "~")
        size += len(line.encode("utf-8", "replace")) + 1
        if size > BUDGET:
            break
        lines.append(line)
    if len(items) > len(lines) - 1:
        lines.append(f"  ... {len(items) - len(lines) + 1} more (--report FILE)")
    return "\n".join(lines)


def parse(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    cut = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("--workspace")
    parser.add_argument("--cargo")
    parser.add_argument("--report")
    parser.add_argument("--release", action="store_true")
    parser.add_argument("--deny-warnings", action="store_true")
    parser.add_argument("--allow-warnings", action="store_true")
    return parser.parse_args(argv[:cut]), argv[cut + 1 :]


def main(argv: list[str] | None = None, run=subprocess.run) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    args, extra = parse(sys.argv[1:] if argv is None else argv)
    cargo = args.cargo or os.environ.get("CARGO") or shutil.which("cargo")
    if not cargo:  # rustup's documented default folder
        home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo")
        cargo = shutil.which("cargo", path=str(home / "bin"))
    try:
        if not cargo:
            raise RootError("cargo not found; pass --cargo PATH or set CARGO")
        root = workspace(Path.cwd(), args.workspace)
        report = checked(Path(args.report)) if args.report else None

        def invoke(command: list[str]) -> subprocess.CompletedProcess:
            options = {"capture_output": True, "encoding": "utf-8", "errors": "replace"}
            return run(command, cwd=root, check=False, **options)

        command = cargo_command(cargo, args, extra)
        if args.command.startswith("fmt"):
            head, items, failed = run_fmt(args, root, command, invoke)
        else:
            done = invoke(command)
            judged = (done.returncode, done.stdout, done.stderr)
            test = args.command == "test"
            head, items, failed = judge_test(*judged) if test else judge_build(args, *judged)
    except (ValueError, OSError) as error:
        print(f"rust: {error}", file=sys.stderr)
        return 2
    if report:
        report.write_text("\n".join([head, *items]) + "\n", encoding="utf-8", newline="\n")
    print(receipt(f"{args.command}: {head}", items))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
