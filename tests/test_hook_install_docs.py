"""No doc, template or taskfile sends a user to a bare `pre-commit install`.

Such an install rewrites the pre-push hook without the step hook_fixup adds, so a SHA-256
repository cannot delete a remote branch again.
"""

import re
import subprocess
from pathlib import Path

import pytest
import template_starter as starter

ROOT = Path(__file__).resolve().parents[1]
INSTALL = re.compile(r"(?:pre-commit|LINT_PRECOMMIT\}\}) install(?![-\w])([^`\"&|;\n]*)")
# History and plans record what was run; they do not instruct.
RECORDS = ("CHANGELOG.md", "TODO.md", "docs/superpowers/")
# A README file list quotes each script's own description.
LISTED = re.compile(r"^- \[`")


def bare(line: str) -> bool:
    """True for an install that writes a pre-push hook."""
    found = INSTALL.search(line)
    if found is None or LISTED.match(line):
        return False
    options = found.group(1)
    typed = "--hook-type" in options or " -t " in options
    return not typed or "pre-push" in options


def blocks(path: str, text: str) -> list[str]:
    """A taskfile is judged task by task: an install there is fine beside the fixup."""
    if not path.endswith("Taskfile.yml"):
        return [text]
    return re.split(r"(?m)^(?=  [^\s#])", text)


def offenders(path: str, text: str) -> list[str]:
    return [
        f"{path}: {line.strip()}"
        for block in blocks(path, text)
        if "hook_fixup.py" not in block
        for line in block.splitlines()
        if bare(line)
    ]


def test_no_user_is_told_to_run_a_bare_install() -> None:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "*.md", "*.tmpl", "*.toml", "*.yml", "*.yaml", "*.json"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout
    found = []
    for path in filter(None, listed.split("\0")):
        if not path.startswith(RECORDS) and (ROOT / path).is_file():
            found += offenders(path, (ROOT / path).read_text(encoding="utf-8"))
    assert found == []


@pytest.mark.parametrize(
    ("line", "flagged"),
    [
        ("3. `pre-commit install`.", True),
        ('  "pre-commit install",', True),
        ("run `pre-commit install && pre-commit autoupdate`", True),
        ("- uvx pre-commit install --hook-type pre-commit --hook-type pre-push", True),
        ('- "{{.LINT_PRECOMMIT}} install"', True),
        ("pre-commit install --hook-type commit-msg", False),
        ("uv run pre-commit install-hooks", False),
        ("task setup:hooks", False),
    ],
)
def test_what_counts_as_a_bare_install(line: str, flagged: bool) -> None:
    assert bare(line) is flagged


@pytest.mark.parametrize("name", starter.names())
def test_starter_installs_hooks_by_task_after_the_submodule(name: str) -> None:
    loaded = starter.load(name)
    values = {i.name: "1" for i in loaded.inputs}
    steps = starter.next_steps(loaded, values)
    added = next(n for n, step in enumerate(steps) if step.startswith("git submodule update"))
    assert steps.index("task setup:hooks") > added
    assert "setup: .crepidoma/taskfiles/setup" in starter._taskfile(loaded)
    readme = (loaded.folder / loaded.files["README.md"]).read_text(encoding="utf-8")
    assert readme.index("submodule") < readme.index("`task setup:hooks`")
    assert re.search(
        r"(?m)^  hooks:$", (ROOT / "taskfiles/setup/Taskfile.yml").read_text(encoding="utf-8")
    )
