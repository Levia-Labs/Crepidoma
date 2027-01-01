"""With the guard variable set: no usage request, no credentials read, here or in a child."""

import json
import os
import subprocess
import sys
from pathlib import Path

import budget
import budget_auth
import budget_claude
import budget_source
import pytest
import usage_rate

SCRIPTS = Path(budget.__file__).parent
AGENT = {"tool_name": "Agent", "tool_input": {"subagent_type": "toolsmith", "model": "sonnet"}}
# Imported at start-up by every Python child: notes each attempt, and stops it before it leaves.
TRAP = """
import os
import sys


def note(what):
    with open(os.environ["BUDGET_TRAP"], "a", encoding="utf-8") as marker:
        marker.write(what + "\\n")


def watch(event, args):
    if event == "open" and str(args[0]).endswith(".credentials.json"):
        note("credentials")
    elif event == "urllib.Request":
        note("request")
        raise OSError("trapped")
    elif event == "subprocess.Popen":
        command = str(args[1])
        if "/usage" in command or "find-generic-password" in command:
            note("asked")
            raise OSError("trapped")


sys.addaudithook(watch)
"""


def test_every_test_starts_with_reading_switched_off():
    assert os.environ.get(budget_claude.GUARD)


@pytest.mark.parametrize(
    "command",
    [["check"], ["--json", "--ceiling", "95"], ["show"], ["all"], ["live", "--json"]],
)
def test_switched_off_reads_nothing_and_is_unknown(monkeypatch, command):
    def forbidden(*args, **options):
        pytest.fail("read the credentials or sent a request")

    monkeypatch.setattr(budget_source, "token", forbidden)
    monkeypatch.setattr(budget_auth, "file_credentials", forbidden)
    monkeypatch.setattr(budget_auth, "keychain_credentials", forbidden)
    monkeypatch.setattr(budget_source.urllib.request, "urlopen", forbidden)
    main = usage_rate.main if command[0] == "live" else budget.main
    assert main(command) == 1


def child(tmp_path, command, guarded, stdin=""):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    secret = {"claudeAiOauth": {"accessToken": "fake-token"}}
    (home / ".claude" / ".credentials.json").write_text(json.dumps(secret), encoding="utf-8")
    trap = tmp_path / "trap"
    trap.mkdir()
    (trap / "sitecustomize.py").write_text(TRAP, encoding="utf-8")
    marker = tmp_path / "attempts.txt"
    environment = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "CLAUDE_PROJECT_DIR": str(tmp_path),
        "PYTHONPATH": str(trap),
        "BUDGET_TRAP": str(marker),
    }
    if not guarded:
        del environment[budget_claude.GUARD]
    done = subprocess.run(
        [sys.executable, *command],
        input=stdin,
        env=environment,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    attempts = marker.read_text(encoding="utf-8").split() if marker.exists() else []
    return done, attempts


@pytest.mark.parametrize(
    ("command", "stdin", "code"),
    [
        ([str(SCRIPTS / "budget.py"), "check"], "", 1),
        ([str(SCRIPTS / "hooks.py"), "pre-tool-use"], json.dumps(AGENT), 0),
    ],
)
def test_child_processes_read_nothing_when_switched_off(tmp_path, command, stdin, code):
    done, attempts = child(tmp_path, command, True, stdin)
    assert attempts == []
    assert done.returncode == code, done.stderr


@pytest.mark.parametrize(
    ("command", "stdin"),
    [
        ([str(SCRIPTS / "budget.py"), "check"], ""),
        ([str(SCRIPTS / "hooks.py"), "pre-tool-use"], json.dumps(AGENT)),
    ],
)
def test_the_trap_sees_a_reading_when_switched_on(tmp_path, command, stdin):
    # Without this the test above would pass on a trap that never fires.
    _, attempts = child(tmp_path, command, False, stdin)
    assert "credentials" in attempts and "request" in attempts
