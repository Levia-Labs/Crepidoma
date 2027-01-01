"""Invented `/usage` reports and a fake `claude` runner for the budget tests."""

import json
from pathlib import Path

INTRO = "You are currently using your subscription to power your Claude Code usage"
NOTE = "Approximate · sessions on this machine only · shares overlap"
SECTION = f"""What's contributing to your usage?
{NOTE}

Last 24h · 120 requests · 2 sessions
  51%  Review the "demo" plugin
  12%  Start fresh when you switch tasks · run /clear
  Top skills: /demo-skill 3%, /other-skill 1%
  Top subagents: demo:builder 40%, demo:reviewer 7%, +2 more
  Top plugins: demo 51%, extra 2%

Last 7d · 900 requests · 1 session
  70%  Review sessions active over many hours · whole sessions in 8 or more separate hours
  Top plugins: demo 30%
  A line nobody has seen before"""

REPORT = f"""{INTRO}

Current session: 4% used · 27m of 5h · resets Jan 1, 9:50pm (UTC)
Current week (all models): 25% used · day 3 of 7 · resets Jan 6, 6am (UTC)
Current week (Fable): 0% used · resets Jan 6, 6am (UTC)

{SECTION}"""


def envelope(result: str = REPORT, **more: object) -> str:
    return json.dumps({"result": result, "is_error": False, "num_turns": 0, **more})


class Done:
    def __init__(self, returncode: int = 0) -> None:
        self.returncode = returncode


def runner(stdout: str | None = None, code: int = 0, stderr: str = "", calls: list | None = None):
    """A stand-in for subprocess.run: writes to the given files, records how it was called."""

    def run(command, **options):
        if calls is not None:
            calls.append((command, options))
        options["stdout"].write((envelope() if stdout is None else stdout).encode("utf-8"))
        options["stderr"].write(stderr.encode("utf-8"))
        return Done(code)

    return run


def which(found: str | None = None):
    """A shutil.which that finds `claude` in the first folder asked, or nowhere."""
    return lambda name: None if found == "" else str(Path(name))
