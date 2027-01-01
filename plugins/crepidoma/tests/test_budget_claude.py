import json
import subprocess
from pathlib import Path

import budget
import budget_claude
import budget_source
import hooks_budget
import pytest
from budget_samples import envelope, runner, which


@pytest.fixture(autouse=True)
def unguarded(monkeypatch):
    monkeypatch.delenv(budget_claude.GUARD, raising=False)


def ask(**more):
    options = {"run": runner(), "which": which(), **more}
    return budget_claude.ask(10, **options)


def test_ask_runs_claude_without_shell_session_or_project(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "somewhere")
    calls = []
    text, reason = ask(run=runner(calls=calls))
    assert reason == "" and text.startswith("You are currently")
    ((command, options),) = calls
    assert command[1:] == ["-p", "/usage", "--output-format", "json", "--no-session-persistence"]
    assert Path(command[0]).is_absolute()
    assert not options.get("shell")
    assert options["timeout"] == 10
    assert options["stdin"] == subprocess.DEVNULL
    assert options["env"][budget_claude.GUARD] == "1"
    assert "CLAUDE_PROJECT_DIR" not in options["env"]
    assert Path(options["cwd"]) == budget_claude.work_folder()


def test_ask_inside_its_own_query_never_starts_claude(monkeypatch):
    monkeypatch.setenv(budget_claude.GUARD, "1")
    text, reason = ask(run=lambda *a, **k: pytest.fail("looped"))
    assert text is None and "inside" in reason


def test_missing_claude_is_said(monkeypatch):
    text, reason = ask(which=which(""), run=lambda *a, **k: pytest.fail("ran"))
    assert text is None and "not found" in reason


def test_search_skips_relative_folders(monkeypatch, tmp_path):
    monkeypatch.setattr(budget_claude.os, "get_exec_path", lambda: ["", ".", "bin", str(tmp_path)])
    assert budget_claude.find_claude(which()) == str(tmp_path / "claude")


def test_old_claude_without_the_flag_is_retried_without_it():
    calls = []

    def run(command, **options):
        bad = "--no-session-persistence" in command
        stderr = "error: unknown option '--no-session-persistence'" if bad else ""
        return runner(code=1 if bad else 0, stderr=stderr, calls=calls)(command, **options)

    assert ask(run=run)[1] == ""
    assert len(calls) == 2


@pytest.mark.parametrize(
    ("stdout", "code", "part"),
    [
        ("not json", 0, "no JSON"),
        ("", 1, "exit 1"),
        (envelope(is_error=True, result="Please run /login"), 0, "Please run /login"),
        (envelope(num_turns=1), 0, "model"),
        (json.dumps({"num_turns": 0}), 0, "no report"),
    ],
)
def test_failed_answers_carry_a_reason(stdout, code, part):
    text, reason = ask(run=runner(stdout, code))
    assert text is None and part in reason


def test_timeout_is_a_reason():
    def run(command, **options):
        raise subprocess.TimeoutExpired(command, options["timeout"])

    text, reason = ask(run=run)
    assert text is None and "10 s" in reason


def test_endpoint_failure_falls_back_to_claude(monkeypatch):
    monkeypatch.setattr(budget_source, "endpoint", lambda timeout: (None, "429: limited"))
    monkeypatch.setattr(budget_claude, "ask", lambda timeout: (budget_claude_text(), ""))
    payload, reason = budget_source.fetch()
    assert reason == ""
    rows = budget.readings(payload)
    assert [row["window"] for row in rows] == ["five_hour", "seven_day", "seven_day_fable"]
    assert {row["source"] for row in rows} == {"claude"}
    assert rows[2]["label"] == "Weekly Fable"
    assert budget.WINDOW_MINUTES.get("seven_day_fable") == 7 * 24 * 60


def budget_claude_text():
    return json.loads(envelope())["result"]


def test_endpoint_success_never_asks_claude(monkeypatch):
    answer = {"five_hour": {"utilization": 1.0}}
    monkeypatch.setattr(budget_source, "endpoint", lambda timeout: (answer, ""))
    monkeypatch.setattr(budget_claude, "ask", lambda timeout: pytest.fail("asked"))
    rows = budget.readings(budget_source.fetch()[0])
    assert rows[0]["source"] == "endpoint"


def test_both_failing_gives_both_reasons(monkeypatch):
    monkeypatch.setattr(budget_source, "endpoint", lambda timeout: (None, "429: limited"))
    monkeypatch.setattr(budget_claude, "ask", lambda timeout: (None, "claude not found"))
    payload, reason = budget_source.fetch()
    assert payload is None and "429" in reason and "not found" in reason


def test_both_attempts_fit_the_hook_limit(monkeypatch):
    clock = {"now": 0.0}
    given = []

    def endpoint(timeout):
        clock["now"] += timeout
        return None, "slow"

    def claude(timeout):
        given.append(timeout)
        return None, "slow"

    monkeypatch.setattr(budget_source.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(budget_source, "endpoint", endpoint)
    monkeypatch.setattr(budget_claude, "ask", claude)
    budget_source.fetch()
    assert clock["now"] + given[0] < hooks_budget.BUDGET_TIMEOUT
