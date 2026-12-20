"""TaskStop never writes `finished` for an agent; an idle transcript frees its slot."""

import json
import os
import time

import hooks_pre_tool


def agent(folder, name, *, idle_seconds, transcript=True):
    """Write an unfinished agent's meta file and a transcript last touched `idle_seconds` ago."""
    folder.mkdir(parents=True, exist_ok=True)
    meta = folder / f"{name}.meta.json"
    meta.write_text(json.dumps({"agentType": "scout", "finished": False}), encoding="utf-8")
    if transcript:
        log = folder / f"{name}.jsonl"
        log.write_text("{}\n", encoding="utf-8")
        when = time.time() - idle_seconds
        os.utime(log, (when, when))
        os.utime(meta, (when, when))


def test_stopped_agent_with_an_idle_transcript_does_not_count(tmp_path):
    folder = tmp_path / "session" / "subagents"
    agent(folder, "agent-live", idle_seconds=5)
    agent(folder, "agent-stopped", idle_seconds=hooks_pre_tool.IDLE_SECONDS + 60)
    transcript = str(tmp_path / "session.jsonl")
    assert hooks_pre_tool.running_agents(transcript, time.time()) == 1


def test_starting_agent_without_a_transcript_still_counts(tmp_path):
    folder = tmp_path / "session" / "subagents"
    agent(folder, "agent-starting", idle_seconds=0, transcript=False)
    transcript = str(tmp_path / "session.jsonl")
    assert hooks_pre_tool.running_agents(transcript, time.time()) == 1


def test_idle_window_outlasts_a_long_tool_call():
    # A lane blocked on a 10-minute Bash call writes nothing meanwhile; it must keep its slot.
    assert hooks_pre_tool.IDLE_SECONDS > 600
