import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASKS = (
    "meta",
    "guid",
    "refs",
    "move",
    "shaders",
    "shaders:usage",
    "shaders:dups",
    "unused",
    "mods:diff",
    "mods:sync",
)


def test_asset_namespace_lists_every_task_and_is_registered(tmp_path):
    taskfile = f"version: '3'\nincludes:\n  asset: {ROOT.as_posix()}/taskfiles/asset\n"
    (tmp_path / "Taskfile.yml").write_text(taskfile, encoding="utf-8")
    result = subprocess.run(["task", "--list-all"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr[-400:]
    for name in TASKS:
        assert f"asset:{name}:" in result.stdout, name
    for registry in ("Taskfile.yml", "templates/Taskfile.includes.yml"):
        assert "taskfiles/asset" in (ROOT / registry).read_text(encoding="utf-8"), registry
