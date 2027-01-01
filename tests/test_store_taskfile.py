"""The store Taskfile passes CONFIRM to every tool that needs it; text only, nothing runs."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASSED = 'CONFIRM: "{{.CONFIRM}}"'


def tasks():
    text = (ROOT / "taskfiles" / "store" / "Taskfile.yml").read_text(encoding="utf-8")
    parts = re.split(r"^  ([a-z:]+):\n", text.split("\ntasks:\n", 1)[1], flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_confirmation_reaches_each_tool_that_needs_it():
    gated = []
    for name, block in tasks().items():
        tool = re.search(r"store_\w+\.py", block).group(0)
        source = (ROOT / "tools" / tool).read_text(encoding="utf-8")
        if "CONFIRM" not in source:
            assert "CONFIRM:" not in block, name
            continue
        gated.append(name)
        assert f"\n    env:\n      {PASSED}\n" in block, name
        # Unconfirmed unless the value is exactly yes: no default in the tool or the task.
        assert 'env.get("CONFIRM") != "yes"' in source, name
        assert block.count("CONFIRM:") == 1, name
        assert "--confirm" not in block + source, name
    assert sorted(gated) == ["portal:fill", "release:draft", "steam:upload"]
