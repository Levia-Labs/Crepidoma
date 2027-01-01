"""Write a SteamPipe build script and run steamcmd on it; preview unless --upload.

Usage: store_steam_upload.py [--app ID] [--depot ID=DIR ...] [--desc TEXT]
           [--user NAME | --user-env VAR] [--upload] [--branch NAME] [--steamcmd PATH]
           [--report FILE]
Runs steamcmd only with CONFIRM=yes in the environment and after a passing store:steam:check.
No password or guard code is accepted: log in once in steamcmd itself; it reuses that login.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

from store_common import Parser, StoreError, cache_dir, emit, guarded, hide, section
from store_steam_check import Plan, add_arguments, check, load_plan

USER = re.compile(r"[A-Za-z0-9_]{1,64}")
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")
LIVE_BRANCHES = ("default", "public")  # both are names of the branch every customer gets
STEAMCMD_ENV = "CREPIDOMA_STEAMCMD"


def account(args, config: dict, env: Mapping[str, str]) -> str:
    variable = args.user_env or config.get("user_env")
    user = args.user
    if not user and variable:
        if not VARIABLE.fullmatch(str(variable)):
            raise StoreError("--user-env or [store.steam] user_env must be a variable NAME")
        user = env.get(str(variable), "")
        if not user:
            # Not named: the account name may have been typed where the variable name goes.
            raise StoreError("the variable named by --user-env or [store.steam] user_env is unset")
    if not user:
        raise StoreError("--user NAME or --user-env VAR ([store.steam] user_env) is required")
    if not USER.fullmatch(user):
        raise StoreError("the user name has characters Steam does not allow (not echoed)")
    return user


def live_branch(name: str | None) -> str:
    if not name:
        return ""
    if name.strip().lower() in LIVE_BRANCHES:
        raise StoreError("--branch cannot be the default branch; set it live by hand in Steamworks")
    if not BRANCH.fullmatch(name):
        raise StoreError("--branch may hold letters, digits, dot, dash and underscore")
    return name


def quoted(value: object) -> str:
    text = str(value)
    if '"' in text or not text.isprintable():
        raise StoreError(f"a build script cannot hold this value: {text!r}")
    return f'"{text}"'


def script(plan: Plan, output: Path, preview: bool, branch: str) -> str:
    """One app build script; a preview never carries SetLive."""
    lines = [
        '"AppBuild"',
        "{",
        f'\t"AppID" {quoted(plan.app)}',  # scrub:allow attribute, not a host
    ]
    lines += [f'\t"Desc" {quoted(plan.description)}']
    lines += [f'\t"BuildOutput" {quoted(output.as_posix())}']
    if preview:
        lines.append('\t"Preview" "1"')
    elif branch:
        lines.append(f'\t"SetLive" {quoted(branch)}')
    lines += ['\t"Depots"', "\t{"]
    for depot, folder in plan.depots:
        lines += [
            f"\t\t{quoted(depot)}",
            "\t\t{",
            f'\t\t\t"ContentRoot" {quoted(folder.as_posix())}',
        ]
        lines += ['\t\t\t"FileMapping"', "\t\t\t{", '\t\t\t\t"LocalPath" "*"']
        lines += ['\t\t\t\t"DepotPath" "."', '\t\t\t\t"recursive" "1"', "\t\t\t}", "\t\t}"]
    return "\n".join([*lines, "\t}", "}", ""])


@contextmanager
def build_script(
    plan: Plan, env: Mapping[str, str], preview: bool, branch: str
) -> Iterator[tuple[Path, str, Path]]:
    """This run's own script in a new 0700 folder, removed afterwards; logs stay in output/."""
    home = cache_dir(env) / "steam" / plan.app
    output = home / "output"
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    text = script(plan, output, preview, branch)
    with tempfile.TemporaryDirectory(prefix="script-", dir=home) as folder:
        handle, name = tempfile.mkstemp(prefix=f"app_build_{plan.app}_", suffix=".vdf", dir=folder)
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        yield Path(name), text, output


def hide_accounts(argv: list[str], env: Mapping[str, str]) -> None:
    """Mask every account name the arguments point at, before any message can quote it."""
    for index, item in enumerate(argv):
        flag, equals, value = item.partition("=")
        if flag in ("--user", "--user-env"):
            value = value if equals else "".join(argv[index + 1 : index + 2])
            hide(value if flag == "--user" else env.get(value, ""))


def find_steamcmd(given: str | None, env: Mapping[str, str], which: Callable = shutil.which) -> str:
    found = given or env.get(STEAMCMD_ENV) or which("steamcmd", path=env.get("PATH"))
    if not found or not Path(found).is_file():
        raise StoreError(
            f"steamcmd not found: pass --steamcmd, set {STEAMCMD_ENV} or add it to PATH"
        )
    return str(Path(found).resolve())


def main(
    argv: list[str] | None = None, *, run=subprocess.run, env: Mapping[str, str] | None = None
) -> int:
    env = os.environ if env is None else env
    parser = Parser(description=__doc__.splitlines()[0])
    add_arguments(parser)
    parser.add_argument("--user", help="Steam build account name")
    parser.add_argument("--user-env", help="environment variable holding the account name")
    parser.add_argument("--upload", action="store_true", help="really upload; the default previews")
    parser.add_argument("--branch", help="beta branch to set live after an upload")
    parser.add_argument("--steamcmd", help="path to steamcmd")

    def body() -> int:
        hide_accounts(sys.argv[1:] if argv is None else argv, env)
        cwd = Path.cwd()
        config = section(cwd, "steam")
        hide(env.get(str(config.get("user_env")), ""))
        args = parser.parse(argv)
        plan = load_plan(args, cwd)
        user = account(args, config, env)
        hide(user)
        branch = live_branch(args.branch)
        problems, sizes, _ = check(plan)
        if problems:
            emit(
                [*sizes, *problems],
                f"FAIL steam upload: {len(problems)} problem(s), not run",
                args.report,
            )
            return 1
        mode = "upload" if args.upload else "preview"
        live = branch if args.upload and branch else "none"
        details = [*sizes, f"plan: app {plan.app}, mode {mode}, set live: {live}"]
        if env.get("CONFIRM") != "yes":
            verdict = f"not run: no script written; steamcmd needs CONFIRM=yes ({mode})"
            emit(details, verdict, args.report)
            return 3
        with build_script(plan, env, not args.upload, branch) as (path, text, output):
            command = [find_steamcmd(args.steamcmd, env), "+login", user]
            command += ["+run_app_build", str(path), "+quit"]
            if path.read_bytes() != text.encode("utf-8"):
                emit(details, "FAIL steam upload: the script changed on disk, not run", args.report)
                return 1
            # No input: without a cached login steamcmd fails instead of asking for a password.
            done = run(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        if done.returncode:
            tail = [line for line in (done.stdout + done.stderr).splitlines() if line.strip()][-12:]
            emit(
                tail,
                f"FAIL steamcmd exited {done.returncode}; logs in {output}. "
                "Without a cached login, run steamcmd +login once by hand.",
                args.report,
            )
            return 1
        verdict = f"ok steam {mode}: app {plan.app}; manifests and logs in {output}"
        emit(details, verdict, args.report)
        return 0

    return guarded(body)


if __name__ == "__main__":
    sys.exit(main())
