"""One call of a claude:batch run: build the command, run it, read what it reported.

Usage: from claude_batch_call import command, parse, run, kill_all
The default command is `claude` in print mode with JSON output; flags are those of `claude --help`.
"""

import contextlib
import json
import os
import re
import signal
import subprocess
import sys
from dataclasses import dataclass

RATE = re.compile(r"rate.?limit|too many requests|\b429\b|\b529\b|overloaded|usage limit", re.I)
RETRY_AFTER = re.compile(r"retry.{0,3}after\D{0,10}?(\d+)", re.I)
FINAL = ("error_max_budget_usd", "error_max_turns")
RUNNING: set[subprocess.Popen] = set()


@dataclass
class Outcome:
    ok: bool
    result: str = ""
    cost: float | None = None
    error: str = ""
    rate_limited: bool = False
    retry_after: int = 0
    retryable: bool = True


def command(claude: list[str], custom: list[str], model: str, budget: float | None) -> list[str]:
    """The argv of one call. A custom command gets `{model}` filled in and nothing added."""
    if custom:
        return [part.replace("{model}", model) for part in custom]
    argv = [*claude, "-p", "--output-format", "json"]
    if model:
        argv += ["--model", model]
    if budget is not None:
        argv += ["--max-budget-usd", f"{budget:g}"]
    return argv


def _report(stdout: str) -> dict | None:
    for text in (stdout.strip(), stdout.strip().rpartition("\n")[2]):
        try:
            value = json.loads(text)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def parse(code: int, stdout: str, stderr: str, cost_field: str = "total_cost_usd") -> Outcome:
    report = _report(stdout) or {}
    cost = report.get(cost_field)
    cost = float(cost) if isinstance(cost, int | float) and cost >= 0 else None
    said = report.get("result", report if report else stdout.strip())
    said = said if isinstance(said, str) else json.dumps(said, ensure_ascii=False)
    if code == 0 and stdout.strip() and not report.get("is_error"):
        return Outcome(True, said, cost)
    status = str(report.get("api_error_status") or "")
    subtype = str(report.get("subtype") or "")
    detail = " ".join(part for part in (subtype, status, said, stderr.strip()) if part)
    limited = status in ("429", "529") or bool(RATE.search(detail))
    wait = RETRY_AFTER.search(detail)
    return Outcome(
        False,
        cost=cost,
        error=f"exit {code}: {detail}"[:300],
        rate_limited=limited,
        retry_after=int(wait[1]) if wait else 0,
        retryable=subtype not in FINAL,
    )


def _kill(process: subprocess.Popen) -> None:
    """Stop a process this run started, with its children."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)


def kill_all() -> None:
    for process in list(RUNNING):
        _kill(process)


def run(argv: list[str], prompt: str, timeout: float, cost_field: str) -> Outcome:
    """The prompt goes to stdin: no length limit and no way to be read as an option."""
    try:
        process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=sys.platform != "win32",
        )
    except OSError as error:
        return Outcome(False, error=f"cannot start: {error}", retryable=False)
    RUNNING.add(process)
    try:
        out, err = process.communicate(prompt.encode("utf-8", "replace"), timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(process)
        process.communicate()
        return Outcome(False, error=f"timed out after {timeout:g} s")
    finally:
        RUNNING.discard(process)
    return parse(
        process.returncode,
        out.decode("utf-8", "replace"),
        err.decode("utf-8", "replace"),
        cost_field,
    )
