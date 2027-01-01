"""Parse cargo output into counts and failing items.

Usage: from rust_report import diagnostics, formatting_files, test_failures, test_totals
"""

import json
import re

RESULT = re.compile(r"^test result: \S+ (\d+) passed; (\d+) failed; (\d+) ignored", re.M)
FAILED = re.compile(r"^test (.+?) \.\.\. FAILED", re.M)
PANIC = re.compile(r"panicked at (?!')([^\n]+?):?$", re.M)
SUMMARY = re.compile(r"^(aborting due to|\d+ warnings? emitted)")
DIFF = re.compile(r"^Diff in (.+?)(?: at line \d+|:\d+):?$", re.M)


def messages(output: str) -> list[dict]:
    """The JSON lines of `--message-format=json`; other lines are ignored."""
    found = []
    for line in output.splitlines():
        if line.startswith("{"):
            try:
                found.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return found


def diagnostics(output: str) -> tuple[list[str], list[str], int, list[str]]:
    """Errors, warnings (deduplicated across targets), artifact count and built executables."""
    errors: dict[str, None] = {}
    warnings: dict[str, None] = {}
    artifacts, executables = 0, []
    for item in messages(output):
        if item.get("reason") == "compiler-artifact":
            artifacts += 1
            if item.get("executable"):
                executables.append(item.get("target", {}).get("name", "?"))
        if item.get("reason") != "compiler-message":
            continue
        message = item.get("message", {})
        level, text = message.get("level", ""), message.get("message", "")
        if SUMMARY.match(text) or not level.startswith(("error", "warning")):
            continue
        span = next((s for s in message.get("spans", []) if s.get("is_primary")), None)
        where = f"{span['file_name']}:{span['line_start']}: " if span else ""
        bucket = errors if level.startswith("error") else warnings
        bucket[f"{where}{level}: {text}"] = None
    return list(errors), list(warnings), artifacts, executables


def test_totals(output: str) -> tuple[int, int, int]:
    """Passed, failed and ignored, summed over every test binary."""
    rows = [tuple(map(int, row)) for row in RESULT.findall(output)]
    return tuple(map(sum, zip(*rows, strict=True))) if rows else (0, 0, 0)


def test_failures(output: str) -> list[str]:
    """Failing test names, then the places that panicked."""
    return [*FAILED.findall(output), *(f"panicked at {place}" for place in PANIC.findall(output))]


def error_lines(output: str) -> list[str]:
    """The error and location lines of human-readable cargo output."""
    return [
        line.strip()
        for line in output.splitlines()
        if line.startswith(("error", "Error")) or line.lstrip().startswith("--> ")
    ]


def formatting_files(output: str) -> list[str]:
    """Files `cargo fmt --check` would rewrite, in first-seen order."""
    return list(dict.fromkeys(DIFF.findall(output)))
