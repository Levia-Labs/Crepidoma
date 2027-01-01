"""Judge compose services: which exist, which are ready, and why the others are not.

Usage: import docker_health
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from docker_cli import Result, Run

POLL = 3.0
QUERY_LIMIT = 60.0


@dataclass
class Stack:
    """One compose project: the argv prefixes, its folder and the injected runner."""

    compose: list[str]
    docker: str | None
    cwd: Path
    run: Run

    def call(self, *args: str, timeout: float | None = QUERY_LIMIT) -> Result:
        return self.run([*self.compose, *args], cwd=self.cwd, timeout=timeout)


class StackError(RuntimeError):
    """A docker query failed, so nothing was checked."""


def parse_ps(text: str) -> list[dict]:
    """Rows from `compose ps --format json`: JSON lines, or one array in older releases."""
    text = text.strip()
    if not text:
        return []
    try:
        if text.startswith("["):
            return json.loads(text)
        return [json.loads(line) for line in text.splitlines() if line.startswith("{")]
    except ValueError as error:
        raise StackError(f"compose ps printed invalid JSON: {error}") from error


def query(stack: Stack, *args: str) -> str:
    done = stack.call(*args)
    if done.code:
        raise StackError("\n".join([f"compose {args[0]} failed", *done.tail(5)]))
    return done.out


def rows(stack: Stack, services: list[str]) -> list[dict]:
    return parse_ps(query(stack, "ps", "-a", "--format", "json", *services))


def defined(stack: Stack, services: list[str]) -> list[str]:
    return services or query(stack, "config", "--services").split()


def verdict(row: dict, one_shot: set[str]) -> tuple[str, str]:
    """("ok" | "wait" | "bad", note) for one container."""
    state, health = row.get("State", ""), row.get("Health", "")
    if row.get("Service") in one_shot:
        if state == "exited" and row.get("ExitCode") == 0:
            return "ok", "completed"
        if state in ("running", "created"):
            return "wait", "one-shot still running"
        return "bad", f"one-shot failed, exit {row.get('ExitCode', '?')}"
    if health == "starting":
        return "wait", "health check still starting"
    if state in ("created", "restarting"):
        return "wait", state
    if state != "running":
        return "bad", f"{state or 'unknown state'}, exit {row.get('ExitCode', '?')}"
    return ("bad", "unhealthy") if health == "unhealthy" else ("ok", "")


def ports(row: dict) -> str:
    published = {
        f"{p['PublishedPort']}->{p.get('TargetPort')}/{p.get('Protocol', 'tcp')}"
        for p in row.get("Publishers") or []
        if p.get("PublishedPort")
    }
    return ",".join(sorted(published))


def describe(row: dict) -> str:
    name = row.get("Service") or row.get("Name", "?")
    line = f"{name} state={row.get('State', '?')} health={row.get('Health') or 'n/a'}"
    published = ports(row)
    return f"{line} ports={published}" if published else line


def probe_output(inspect_json: str, count: int = 3) -> list[str]:
    """Last health probe outputs from `docker inspect` JSON, newest last."""
    try:
        log = json.loads(inspect_json)[0]["State"]["Health"]["Log"]
        return [str(e["Output"]).strip()[:200] for e in log[-count:] if e.get("Output")]
    except (ValueError, KeyError, IndexError, TypeError):
        return []


def diagnose(stack: Stack, row: dict, lines: int) -> list[str]:
    name = row.get("Service", "?")
    found: list[str] = []
    if stack.docker and row.get("ID"):
        seen = stack.run([stack.docker, "inspect", row["ID"]], cwd=stack.cwd, timeout=QUERY_LIMIT)
        found += [f"  probe: {text}" for text in probe_output(seen.out)]
    if lines > 0:
        logs = stack.call("logs", "--no-color", "--tail", str(lines), name)
        found += [f"  log: {text[:200]}" for text in logs.out.splitlines()[-lines:]]
    return found


def judge(current: list[dict], expected: list[str], one_shot: set[str]) -> list[tuple]:
    """(state, note, line, row) per container, and one per expected service that has none."""
    current = [
        r
        for r in current
        if "com.docker.compose.oneoff=True" not in str(r.get("Labels"))  # scrub:allow Docker label
    ]
    found = [(*verdict(row, one_shot), describe(row), row) for row in current]
    present = {row.get("Service") for row in current}
    found += [("bad", "", f"{n}: no container", None) for n in expected if n not in present]
    return found


def container(row: dict | None) -> str:
    return str((row or {}).get("ID") or "")


def lives(stack: Stack, found: list[tuple]) -> dict[str, tuple]:
    """Restart count and start time per container; any difference means it restarted."""
    ids = [container(item[3]) for item in found]
    problem = "cannot read restart counts with docker inspect; pass --docker PATH"
    if not stack.docker or not all(ids):
        raise StackError(problem)
    done = stack.run([stack.docker, "inspect", *ids], cwd=stack.cwd, timeout=QUERY_LIMIT)
    try:
        data = json.loads(done.out) if done.code == 0 else None
        pairs = zip(ids, data, strict=True)
        return {i: (d.get("RestartCount"), d["State"]["StartedAt"]) for i, d in pairs}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise StackError(problem) from error


def watch(
    stack: Stack,
    services: list[str],
    one_shot: set[str],
    wait: float,
    settle: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> list[tuple]:
    """Poll until every container stays ready, unrestarted, for `settle` seconds.

    At least two looks must agree, so a crash loop that happens to be up never passes.
    """
    expected = defined(stack, services)
    deadline = clock() + wait
    previous: dict[str, tuple] | None = None
    since = 0.0
    moved: set[str] = set()
    while True:
        found = judge(rows(stack, services), expected, one_shot)
        states = {item[0] for item in found}
        now = clock()
        if states != {"ok"}:
            previous = None
            if "wait" not in states or now >= deadline:
                return found
        else:
            current = lives(stack, found)
            if current != previous:
                moved |= {i for i in current if previous and previous.get(i) != current[i]}
                previous, since = current, now
            elif now - since >= settle:
                return found
            if now >= deadline + settle + POLL:
                break
        sleep(POLL)
    note = "restarted during the check" if moved else "not ready for long enough"
    return [
        ("bad", note, line, row) if not moved or container(row) in moved else (state, n, line, row)
        for state, n, line, row in found
    ]


def check(
    stack: Stack,
    services: list[str],
    *,
    one_shot: set[str],
    wait: float,
    settle: float,
    log_lines: int,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> tuple[list[str], int]:
    """One line per container with diagnosis of those not ready, then the verdict."""
    found = watch(stack, services, one_shot, wait, settle, sleep, clock)
    if not found:
        return ["health: FAIL, no compose services found"], 1
    out: list[str] = []
    bad = 0
    for state, note, line, row in found:
        out.append(f"{line} ({note})" if note else line)
        if state == "ok":
            continue
        bad += 1
        if row:
            out += diagnose(stack, row, log_lines)
    summary = f"health: {'FAIL' if bad else 'PASS'} ({len(found)} checked, {bad} not ready)"
    return [*out, summary], 1 if bad else 0
