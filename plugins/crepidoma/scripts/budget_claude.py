"""Ask Claude Code itself for `/usage`: a local command, no model call and no cost.

The child runs without a shell, saves no session, starts in a folder of its own rather than in a
project, and carries GUARD so that nothing it starts (a hook) can ask again.
"""

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

from budget_log import log_path
from budget_tree import run as run_tree

GUARD = "CREPIDOMA_BUDGET_ASKING"
NO_SESSION = "--no-session-persistence"
ARGUMENTS = ("-p", "/usage", "--output-format", "json")


def find_claude(which: Callable = shutil.which) -> str | None:
    """`claude` from an absolute PATH folder: never from the folder the caller stands in."""
    for folder in os.get_exec_path():
        place = Path(folder)
        if place.is_absolute() and (found := which(str(place / "claude"))):
            return found
    return None


def work_folder() -> Path:
    folder = log_path().parent / "usage-cwd"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if hasattr(os, "getuid") and folder.stat().st_uid != os.getuid():
        raise OSError(f"{folder.name} belongs to another user")
    return folder


def execute(command: list[str], timeout: float, run: Callable) -> tuple[int, str, str]:
    environment = {key: value for key, value in os.environ.items() if key != "CLAUDE_PROJECT_DIR"}
    environment[GUARD] = "1"
    # Files, not pipes: a child left behind by a timed out launcher would hold a pipe open.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        done = run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            cwd=work_folder(),
            env=environment,
            timeout=timeout,
        )
        texts = []
        for stream in (out, err):
            stream.seek(0)
            texts.append(stream.read().decode("utf-8", errors="replace"))
    return done.returncode, texts[0], texts[1]


def answer(code: int, out: str, err: str) -> tuple[str | None, str]:
    lines = [line for line in out.splitlines() if line.startswith("{")]
    try:
        data = json.loads(lines[-1]) if lines else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        said = (err or out).strip().splitlines()
        first = f": {said[0][:200]}" if said else ""
        return None, f"claude gave no JSON answer (exit {code}){first}"
    result = data.get("result")
    # An older claude would send the text to the model as a prompt instead of running it.
    if data.get("num_turns"):
        return None, "claude sent /usage to the model instead of running it; update Claude Code."
    if code or data.get("is_error"):
        return None, f"claude failed (exit {code}): {str(result)[:200]}"
    if not isinstance(result, str):
        return None, "claude returned no report."
    return result, ""


def ask(
    timeout: float, run: Callable = run_tree, which: Callable = shutil.which
) -> tuple[str | None, str]:
    """The text of `/usage`, or None and the reason."""
    if os.environ.get(GUARD):
        return None, "not asking Claude Code from inside its own usage query."
    claude = find_claude(which)
    if claude is None:
        return None, "`claude` not found on PATH."
    command = [claude, *ARGUMENTS, NO_SESSION]
    try:
        code, out, err = execute(command, timeout, run)
        if code and "unknown option" in err and NO_SESSION in err:
            code, out, err = execute(command[:-1], timeout, run)
    except subprocess.TimeoutExpired:
        return None, f"claude did not answer within {timeout:.0f} s."
    except (OSError, subprocess.SubprocessError) as error:
        return None, f"claude could not run: {error}"
    return answer(code, out, err)
