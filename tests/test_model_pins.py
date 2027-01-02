import json
from pathlib import Path

import model_pins
import pytest

PINS = {
    "model": "claude-opus-9-9",
    "effortLevel": "high",
    "CLAUDE_CODE_SUBAGENT_MODEL": "sonnet",
}


def pinned(text: str) -> dict:
    return json.loads(model_pins.apply(text, PINS))


def test_every_plain_template_setting_is_a_pin_or_a_named_exception() -> None:
    """A model setting added to the template must not be left out of the sync."""
    template = json.loads(model_pins.TEMPLATE.read_text(encoding="utf-8"))
    plain = {key for key, value in template.items() if not isinstance(value, dict)}
    models = {key for key in template["env"] if "MODEL" in key or "EFFORT" in key}
    assert plain - {"$schema", "subagentPromptCacheTtl"} == set(model_pins.TOP_LEVEL)
    assert models == {model_pins.SUBAGENT}


def test_missing_model_and_effort_are_both_written(tmp_path: Path) -> None:
    settings = tmp_path / model_pins.SETTINGS
    settings.parent.mkdir()
    settings.write_text('{"env": {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"}}', encoding="utf-8")
    assert len(model_pins.sync(tmp_path, PINS, write=True)) == 2
    assert model_pins.current_pins(json.loads(settings.read_text(encoding="utf-8"))) == PINS


def test_template_supplies_every_pin() -> None:
    pins = model_pins.template_pins()
    assert set(pins) == set(PINS)
    assert all(pins.values())


@pytest.mark.parametrize(
    "text",
    [
        '{\n  "model": "old",\n  "env": {\n    "CLAUDE_CODE_SUBAGENT_MODEL": "claude-sonnet-1"\n'
        "  }\n}\n",
        '{\n\t"env": {\n\t\t"CLAUDE_CODE_SUBAGENT_MODEL": "x",\n'
        '\t\t"A": "1"\n\t},\n\t"model": "old"\n}\n',
        '{\n  "env": {\n    "A": "1"\n  }\n}\n',
        '{\n  "enabledPlugins": {\n    "p@m": true\n  }\n}\n',
        '{ "env": {}, "enabledPlugins": { "p@m": true } }\n',
        "{}\n",
    ],
)
def test_apply_sets_pins_and_keeps_the_rest(text: str) -> None:
    before, after = json.loads(text), pinned(text)
    assert after.pop("model") == PINS["model"]
    assert after.pop("effortLevel") == "high"
    assert after["env"].pop("CLAUDE_CODE_SUBAGENT_MODEL") == "sonnet"
    before.pop("model", None)
    before.setdefault("env", {}).pop("CLAUDE_CODE_SUBAGENT_MODEL", None)
    assert after == before
    once = model_pins.apply(text, PINS)
    assert model_pins.apply(once, PINS) == once


def test_apply_changes_only_the_pinned_lines() -> None:
    text = (
        '{\n  "model": "old",\n  "effortLevel": "high",\n'
        '  "env": { "CLAUDE_CODE_SUBAGENT_MODEL": "y" },\n'
        '  "x": [1,  2]\n}\n'
    )
    assert model_pins.apply(text, PINS) == text.replace("old", PINS["model"]).replace(
        '"y"', '"sonnet"'
    )


def test_nested_model_key_is_not_the_pin() -> None:
    after = pinned('{\n  "hooks": { "model": "haiku" },\n  "model": "old"\n}\n')
    assert after["hooks"]["model"] == "haiku"
    assert after["model"] == PINS["model"]


def test_sync_reports_then_writes_and_keeps_line_endings(tmp_path: Path) -> None:
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b'{\r\n  "model": "old"\r\n}\r\n')
    assert model_pins.sync(tmp_path, PINS, write=False)
    assert b"old" in settings.read_bytes()
    assert model_pins.sync(tmp_path, PINS, write=True)
    raw = settings.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
    assert model_pins.sync(tmp_path, PINS, write=True) == []


def test_fable_main_model_is_kept(tmp_path: Path) -> None:
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text('{ "model": "claude-fable-5-2" }\n', encoding="utf-8")
    model_pins.sync(tmp_path, PINS, write=True)
    data = json.loads(settings.read_text(encoding="utf-8"))
    assert data["model"] == "claude-fable-5-2"
    assert data["effortLevel"] == "high"
    assert model_pins.sync(tmp_path, PINS, write=False) == []


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert model_pins.main([str(tmp_path)]) == 2
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text('{ "model": "old" }\n', encoding="utf-8")
    assert model_pins.main([str(tmp_path)]) == 1
    assert "model old" in capsys.readouterr().out
    assert model_pins.main([str(tmp_path), "--fix"]) == 0
    assert model_pins.main([str(tmp_path)]) == 0
