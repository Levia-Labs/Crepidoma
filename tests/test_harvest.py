import io
import subprocess
import sys
from pathlib import Path

import harvest
import harvest_common
import harvest_projects

sys.path.insert(0, str(Path(__file__).parent))
from test_harvest_fakes import fake_list, own, repo, run, session


def test_discover_merges_folders_worktrees_and_skips_missing(tmp_path):
    main = repo(tmp_path, "Game")
    (main / "sub").mkdir()
    tree = tmp_path / "tree"
    tree.mkdir()
    gitdir = main / ".git" / "worktrees" / "tree"
    (tree / ".git").write_text(f"gitdir: {gitdir.as_posix()}\n", encoding="utf-8")
    for cwd in (main, main / "sub", tree, tmp_path / "gone"):
        session(tmp_path / "t", cwd, "task x")

    found, gone = harvest_projects.discover(tmp_path / "t")

    assert list(found) == [main.resolve()]
    assert len(found[main.resolve()]) == 3
    assert [cwd for _, cwd in gone] == [tmp_path / "gone"]


def test_harvest_writes_own_tasks_with_use_counts(tmp_path, capsys):
    one = repo(tmp_path, "Game", ("build", "Taskfile.yml"), ("pack", "Taskfile.yml"))
    two = repo(tmp_path, "site", ("build", "Taskfile.yml"))
    session(tmp_path / "t", one, "task pack", "task pack && task build")
    session(tmp_path / "t", two, "task build")

    code, output, out = run(tmp_path, capsys)

    assert code == 0
    assert own(out) == [
        "2 | pack | does pack | Taskfile.yml",
        "1 | build | does build | Taskfile.yml",
    ]
    assert (out / "shared.txt").read_text(encoding="utf-8") == "build | Game, site\n"
    assert "Game: 2 own; pack(2) build(1)" in output.out
    assert output.out.rstrip().endswith(f"reports: {out}")


def test_broken_and_taskless_projects_are_reported(tmp_path, capsys):
    broken = repo(tmp_path, "broken")
    plain = repo(tmp_path, "plain", taskfile=None)

    code, output, out = run(tmp_path, capsys, "--project", str(broken), "--project", str(plain))

    assert code == 0
    assert "broken: listing failed: yaml: line 3" in output.out
    assert "no Taskfile: plain" in output.out
    assert "plain" in (out / "projects.txt").read_text(encoding="utf-8")


def test_match_filters_discovered_projects_by_path_or_file_type(tmp_path, capsys):
    one = repo(tmp_path, "Game")
    two = repo(tmp_path, "site")
    session(tmp_path / "t", one)
    session(tmp_path / "t", two)

    _, output, out = run(tmp_path, capsys, "--match", "game$")

    assert (out / "own-Game.txt").is_file()
    assert not (out / "own-site.txt").exists()
    assert "site" not in output.out


def test_same_folder_name_gets_its_own_report(tmp_path, capsys):
    first = repo(tmp_path / "a", "Game", ("one", "Taskfile.yml"))
    second = repo(tmp_path / "b", "Game", ("two", "Taskfile.yml"))

    _, _, out = run(tmp_path, capsys, "--project", str(first), "--project", str(second))

    assert (out / "own-Game.txt").is_file()
    assert (out / "own-Game-2.txt").is_file()


def test_receipt_is_capped(tmp_path, capsys):
    argv = []
    for index in range(40):
        root = repo(tmp_path, f"project-{index:02d}", ("a-long-task-name", "Taskfile.yml"))
        argv += ["--project", str(root)]

    _, output, _ = run(tmp_path, capsys, *argv)

    assert len(output.out.splitlines()) <= 20
    assert len(output.out.encode()) <= 1024 + len(str(tmp_path)) + 20
    assert "more in projects.txt" in output.out


def test_out_inside_a_repo_is_refused_unless_ignored(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    (tmp_path / "r" / ".gitignore").write_text("kept/\n", encoding="utf-8")
    (tmp_path / "t").mkdir()
    argv = ["--root", str(tmp_path / "t"), "--out"]

    assert harvest.main([*argv, str(tmp_path / "r" / "open")], lister=fake_list) == 2
    assert "gitignored" in capsys.readouterr().err
    assert not (tmp_path / "r" / "open").exists()
    assert harvest.main([*argv, str(tmp_path / "r" / "kept")], lister=fake_list) == 0


def test_default_out_is_a_new_directory(tmp_path):
    first = harvest_common.out_dir(None)
    second = harvest_common.out_dir(None)

    assert first.is_dir() and first != second
    first.rmdir()
    second.rmdir()


def test_file_types_skip_unity_meta_files(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("a.cs", "b.cs", "a.cs.meta", "b.cs.meta", "c.meta", "t.py"):
        (tmp_path / name).write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)

    assert harvest_projects.file_types(tmp_path) == "cs 2, py 1"


def test_a_missing_transcript_root_is_a_usage_error(tmp_path, capsys):
    code = harvest.main(["--root", str(tmp_path / "typo")], lister=fake_list)

    assert code == 2
    assert "--root" in capsys.readouterr().err


def test_transcripts_follow_the_claude_config_dir(tmp_path, capsys, monkeypatch):
    one = repo(tmp_path, "Game", ("build", "Taskfile.yml"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "config"))
    session(tmp_path / "config" / "projects", one, "task build")

    assert harvest.main(["--out", str(tmp_path / "out")], lister=fake_list, jobs=1) == 0
    assert own(tmp_path / "out") == ["1 | build | does build | Taskfile.yml"]

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "nowhere"))
    capsys.readouterr()
    assert harvest.main([], lister=fake_list) == 2
    assert "CLAUDE_CONFIG_DIR" in capsys.readouterr().err


def test_a_missing_task_binary_names_the_argument_and_variable(tmp_path, capsys):
    (tmp_path / "t").mkdir()

    code = harvest.main(["--root", str(tmp_path / "t"), "--task", str(tmp_path / "no-task")])

    error = capsys.readouterr().err
    assert code == 2
    assert "--task" in error and "TASK_BIN" in error


def test_output_survives_a_console_that_cannot_encode_it(tmp_path, monkeypatch):
    plain = repo(tmp_path, "a\u2192b", taskfile=None)
    (tmp_path / "t").mkdir()
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    argv = ["--root", str(tmp_path / "t"), "--out", str(tmp_path / "out"), "--project", str(plain)]

    assert harvest.main(argv, lister=fake_list, jobs=1) == 0
    stream.flush()
    assert "a\u2192b".encode() in stream.buffer.getvalue()


def test_the_task_binary_can_come_from_the_environment(tmp_path, capsys, monkeypatch):
    (tmp_path / "t").mkdir()
    monkeypatch.setenv("TASK_BIN", str(tmp_path / "no-task"))

    assert harvest.main(["--root", str(tmp_path / "t")]) == 2
    assert "TASK_BIN" in capsys.readouterr().err
