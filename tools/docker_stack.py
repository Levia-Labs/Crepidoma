"""Start, stop and inspect a compose stack with bounded receipts; volumes are never removed.

Usage: docker_stack.py up|down|ps|health|logs [SERVICE ...] [--file F] [--report FILE]
Exit 0 ok, 1 not ready or nothing there, 2 usage. Config: [docker] files, project_name,
one_shot, timeout, settle.
"""

import argparse
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path

import dev_common as common
import docker_cli
import docker_health as health
from dev_common import UsageError

MAX_TAIL = 10000
UP_WAIT = 180.0
SETTLE = 10.0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    sub = top.add_subparsers(dest="command", required=True)
    for name in ("up", "down", "ps", "health", "logs"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--file", action="append", default=[], help="compose file, repeatable")
        cmd.add_argument("--project-name")
        cmd.add_argument("--docker", help="docker executable")
        cmd.add_argument("--compose", help="standalone compose executable")
        cmd.add_argument("--report", help="write every line here")
        if name != "down":
            cmd.add_argument("services", nargs="*")
        if name in ("up", "health"):
            cmd.add_argument("--one-shot", action="append", default=[], help="may exit 0")
            cmd.add_argument("--log-lines", type=int, default=5, help="per service not ready")
            cmd.add_argument("--settle", type=float, help="seconds ready without restart (10)")
        if name == "up":
            cmd.add_argument("--build", action="store_true")
            cmd.add_argument("--timeout", type=float, help="seconds to become ready (180)")
            cmd.add_argument("--up-timeout", type=float, default=900, help="seconds for up")
        if name == "health":
            cmd.add_argument("--wait", type=float, default=90, help="seconds while starting")
        if name == "logs":
            cmd.add_argument("--tail", type=int, default=50, help="lines per service")
            cmd.add_argument("--since", help="such as 10m, passed to compose")
    return top


def open_stack(args, config: dict, run: docker_cli.Run, which: Callable) -> health.Stack:
    options, folder = docker_cli.compose_target(Path.cwd(), args.file, args.project_name, config)
    command = docker_cli.compose_command(args.docker, args.compose, run, which)
    docker = command[0] if len(command) == 2 else args.docker or which("docker")
    return health.Stack([*command, *options], docker, folder, run)


def listing(stack: health.Stack, services: list[str]) -> tuple[list[str], int]:
    found = health.rows(stack, services)
    if not found:
        return ["ps: no containers"], 1
    return [*map(health.describe, found), f"ps: {len(found)} containers"], 0


def down(stack: health.Stack) -> tuple[list[str], int]:
    before = len(health.rows(stack, []))
    done = stack.call("down", timeout=600)
    if done.code:
        return [*done.tail(), "down: FAIL"], 1
    left = health.rows(stack, [])
    if left:
        return [*map(health.describe, left), f"down: FAIL, {len(left)} containers left"], 1
    what = f"{before} containers removed" if before else "nothing was running"
    return [f"down: {what}, volumes kept"], 0


def logs(stack: health.Stack, args, services: list[str]) -> tuple[list[str], int]:
    if not 0 < args.tail <= MAX_TAIL:
        raise UsageError(f"--tail must be from 1 to {MAX_TAIL}")
    since = [f"--since={args.since}"] if args.since else []
    done = stack.call("logs", *since, "--no-color", "--tail", str(args.tail), *services)
    if done.code:
        return [*done.tail(), "logs: FAIL"], 1
    found = f"{done.out}{done.err}".splitlines()
    if not found:
        return ["logs: no log lines"], 1
    return [*found, f"logs: {len(found)} lines"], 0


def seconds(given: float | None, config: dict, key: str, default: float) -> float:
    value = config.get(key, default) if given is None else given
    if not isinstance(value, int | float):
        raise UsageError(f"[docker] {key} must be a number of seconds")
    return float(value)


def readiness(
    stack: health.Stack, args, config: dict, services: list[str], sleep, clock
) -> tuple[list[str], int]:
    """`up` starts first; both `up` and `health` then judge every service."""
    one_shot = {
        docker_cli.service_name(s) for s in [*args.one_shot, *common.words(config.get("one_shot"))]
    }
    lines: list[str] = []
    failed = 0
    up = args.command == "up"
    wait = seconds(args.timeout, config, "timeout", UP_WAIT) if up else args.wait
    settle = seconds(args.settle, config, "settle", SETTLE)  # validated before anything starts
    if args.command == "up":
        build = ["--build"] if args.build else []
        done = stack.call("up", "-d", *build, *services, timeout=args.up_timeout)
        if done.code:
            lines, failed = [*done.tail(), "up: compose up failed"], 1
            wait = settle = 0.0
    found, bad = health.check(
        stack,
        services,
        one_shot=one_shot,
        wait=wait,
        settle=settle,
        log_lines=args.log_lines,
        sleep=sleep,
        clock=clock,
    )
    return [*lines, *found], failed or bad


def run_command(args, run, which, sleep, clock) -> int:
    config = common.section(Path.cwd(), "docker")
    services = [docker_cli.service_name(s) for s in getattr(args, "services", [])]
    stack = open_stack(args, config, run, which)
    try:
        if args.command == "ps":
            lines, code = listing(stack, services)
        elif args.command == "down":
            lines, code = down(stack)
        elif args.command == "logs":
            lines, code = logs(stack, args, services)
        else:
            lines, code = readiness(stack, args, config, services, sleep, clock)
    except health.StackError as error:
        lines, code = [*str(error).splitlines(), f"{args.command}: FAIL, nothing checked"], 1
    common.emit(lines, args.report, keep="tail" if args.command == "logs" else "head")
    return code


def main(
    argv: list[str] | None = None,
    *,
    run: docker_cli.Run = docker_cli.execute,
    which: Callable = shutil.which,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    return common.run_main(lambda: run_command(parser().parse_args(argv), run, which, sleep, clock))


if __name__ == "__main__":
    sys.exit(main())
