"""The `asset-meta` pre-commit hook gates the commit through the `asset:meta` task."""

import re
import subprocess
from pathlib import Path

import asset_meta

ROOT = Path(__file__).resolve().parents[1]


def hook() -> dict[str, str]:
    text = (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
    block = re.search(r"^- id: asset-meta\n((?:  .*\n)+)", text, re.MULTILINE)
    assert block, "no asset-meta hook"
    return dict(line.strip().split(": ", 1) for line in block[1].splitlines())


def test_the_hook_judges_the_commit_whatever_files_it_holds():
    # A deleted asset or a lone `.meta` must be judged too, so no file filter may skip the run.
    assert [hook()[key] for key in ("always_run", "pass_filenames")] == ["true", "false"]


def test_the_hook_runs_a_task_the_asset_namespace_has():
    tasks = (ROOT / "taskfiles" / "asset" / "Taskfile.yml").read_text(encoding="utf-8")
    assert hook()["entry"] == "task asset:meta -- --staged" and "\n  meta:\n" in tasks


def test_its_arguments_fail_a_commit_that_adds_an_asset_without_meta(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("ProjectSettings/ProjectVersion.txt", "Assets/a.png"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    monkeypatch.chdir(tmp_path)
    assert asset_meta.main(hook()["entry"].split(" -- ")[1].split()) == 1
