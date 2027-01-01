import json
import sys
from pathlib import Path

import harvest_projects

sys.path.insert(0, str(Path(__file__).parent))
from test_harvest_fakes import listing, own, repo, run, session

WORKTREE = Path("scratch") / "wt"  # never created: a worktree that was deleted


def game(tmp_path, *names):
    return repo(tmp_path, "Game", *((name, "Taskfile.yml") for name in names))


def test_each_command_runs_in_the_directory_its_entry_records(tmp_path, capsys):
    one = game(tmp_path, "build")
    web = listing(one / "web", ("serve", "Taskfile.yml"))
    two = repo(tmp_path, "site", ("build", "Taskfile.yml"))
    session(tmp_path / "t", one, (web, "task serve"), (two, "task build"), "task build")
    session(tmp_path / "t", two)

    _, _, out = run(tmp_path, capsys)

    assert own(out) == [
        "1 | build | does build | Taskfile.yml",
        "1 | serve | does serve | web/Taskfile.yml | in web",
    ]
    assert own(out, "site") == ["1 | build | does build | Taskfile.yml"]


def test_an_entry_without_a_directory_uses_the_sessions_first(tmp_path, capsys):
    one = game(tmp_path, "build")
    web = listing(one / "web", ("serve", "Taskfile.yml"))
    block = {"type": "tool_use", "name": "Bash", "input": {"command": "task serve"}}
    rows = [{"cwd": str(web)}, {"message": {"content": [block]}}]
    folder = tmp_path / "t" / harvest_projects.slug(one)
    folder.mkdir(parents=True)
    text = "".join(json.dumps(row) + "\n" for row in rows)
    (folder / "b.jsonl").write_text(text, encoding="utf-8")
    session(tmp_path / "t", one)

    _, _, out = run(tmp_path, capsys, "--project", str(web))

    assert "1 | serve | does serve | web/Taskfile.yml | in web" in own(out)


def test_a_deleted_worktree_inside_the_checkout_counts_for_it(tmp_path, capsys):
    one = game(tmp_path, "build")
    listing(one / "apps" / "web", ("serve", "Taskfile.yml"))
    gone = one / WORKTREE
    session(
        tmp_path / "t",
        one,
        (gone, "task build"),
        f"cd {gone.as_posix()} && task build",
        (gone / "apps" / "web", "task serve"),
    )

    _, output, out = run(tmp_path, capsys, "--project", str(one / "apps" / "web"))

    assert own(out) == [
        "2 | build | does build | Taskfile.yml",
        "1 | serve | does serve | apps/web/Taskfile.yml | in apps/web",
    ]
    assert "unattributed" not in output.out


def test_a_deleted_directory_stays_unattributed_without_proof(tmp_path, capsys):
    one = game(tmp_path, "build")
    # its folder never visited the main checkout
    session(tmp_path / "t", one / WORKTREE, "task build")
    session(tmp_path / "t", one)

    _, output, out = run(tmp_path, capsys)

    assert own(out) == ["0 | build | does build | Taskfile.yml"]
    assert "1 task calls unattributed" in output.out


def test_a_deleted_sibling_worktree_counts_when_its_session_visited_the_checkout(tmp_path, capsys):
    one = game(tmp_path, "build")
    gone = tmp_path / "Game-branch"
    session(tmp_path / "t", gone, "task build", (one, "ls"))

    _, _, out = run(tmp_path, capsys, "--project", str(one))

    assert own(out) == ["1 | build | does build | Taskfile.yml"]


def test_a_deleted_directory_outside_the_checkout_is_not_guessed(tmp_path, capsys):
    one = game(tmp_path, "build")
    two = repo(tmp_path, "site")
    session(tmp_path / "t", one, "cd ../elsewhere && task build")
    session(tmp_path / "t", two, (tmp_path / "other-gone", "task build"), (one, "ls"))

    _, output, out = run(tmp_path, capsys)

    # the second folder visited two checkouts, so its deleted directory belongs to neither
    assert own(out) == ["0 | build | does build | Taskfile.yml"]
    assert "2 task calls unattributed" in output.out
