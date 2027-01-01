"""Invented projects, transcripts and task listings shared by the harvest tests."""

import json

import harvest
import harvest_projects


def listing(folder, *tasks, taskfile="Taskfile.yml"):
    """A folder whose fake `task --list-all` answers with (name, taskfile) pairs."""
    folder.mkdir(parents=True, exist_ok=True)
    if taskfile:
        (folder / taskfile).write_text("version: '3'\n", encoding="utf-8")
    rows = [
        {"name": t, "desc": f"does {t}", "aliases": [], "location": {"taskfile": str(folder / f)}}
        for t, f in tasks
    ]
    (folder / "listing.json").write_text(json.dumps({"tasks": rows}), encoding="utf-8")
    return folder


def repo(base, name, *tasks, taskfile="Taskfile.yml"):
    (base / name / ".git").mkdir(parents=True)
    return listing(base / name, *tasks, taskfile=taskfile)


def checkout(folder):
    """Make folder a Crepidoma checkout: the plugin manifest is what marks one."""
    manifest = folder / "plugins" / "crepidoma" / ".claude-plugin" / "plugin.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text('{"name": "crepidoma"}', encoding="utf-8")


def session(transcripts, cwd, *commands, folder=None, name="a"):
    target = transcripts / (folder or harvest_projects.slug(cwd))
    target.mkdir(parents=True, exist_ok=True)
    rows = [{"type": "user", "cwd": str(cwd)}]
    for command in commands:
        # (where, command): the session had moved to `where` when it ran the command
        where, command = command if isinstance(command, tuple) else (cwd, command)
        block = {"type": "tool_use", "name": "Bash", "input": {"command": command}}
        rows.append({"cwd": str(where), "message": {"content": [block]}})
    text = "".join(json.dumps(row) + "\n" for row in rows)
    (target / f"{name}.jsonl").write_text(text, encoding="utf-8")


def fake_list(root):
    if root.name == "broken":
        raise RuntimeError("yaml: line 3: bad indent")
    found = root / "listing.json"
    return found.read_text(encoding="utf-8") if found.is_file() else '{"tasks": []}'


def run(tmp_path, capsys, *argv):
    out = tmp_path / "out"
    (tmp_path / "t").mkdir(exist_ok=True)
    code = harvest.main(
        ["--root", str(tmp_path / "t"), "--out", str(out), *argv], lister=fake_list, jobs=1
    )
    return code, capsys.readouterr(), out


def own(out, name="Game"):
    return (out / f"own-{name}.txt").read_text(encoding="utf-8").splitlines()
