import json
import subprocess
import sys
from pathlib import Path

import harvest
import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_harvest_fakes import checkout, listing, own, repo, run, session


def test_local_tasks_sharing_a_crepidoma_name_are_kept_and_marked(tmp_path, capsys, monkeypatch):
    base = repo(tmp_path, "base", ("lint", "Taskfile.yml"), ("git:land", "Taskfile.yml"))
    monkeypatch.setattr(harvest, "CREPIDOMA", base)
    one = repo(
        tmp_path,
        "Game",
        ("lint", "Taskfile.yml"),
        ("build", "Taskfile.yml"),
        ("git:land", "deps/base/taskfiles/git/Taskfile.yml"),
        ("pinned", ".crepidoma/Taskfile.yml"),
    )
    checkout(one / "deps" / "base")

    _, _, out = run(tmp_path, capsys, "--project", str(one))

    # a folder merely named .crepidoma is not a checkout; the manifest decides
    assert own(out) == [
        "0 | build | does build | Taskfile.yml",
        "0 | lint | does lint | Taskfile.yml | also in Crepidoma",
        "0 | pinned | does pinned | .crepidoma/Taskfile.yml",
    ]


def test_subfolder_taskfiles_are_listed_and_named(tmp_path, capsys):
    one = repo(tmp_path, "Game", ("build", "Taskfile.yml"))
    web = listing(one / "apps" / "web", ("serve", "Taskfile.yml"))
    api = listing(one / "api", ("migrate", "Taskfile.yml"))
    (web / "src").mkdir()
    session(tmp_path / "t", web / "src", "task serve")
    session(tmp_path / "t", one, "cd apps/web && task serve")

    _, _, out = run(tmp_path, capsys, "--project", str(api))

    assert own(out) == [
        "2 | serve | does serve | apps/web/Taskfile.yml | in apps/web",
        "0 | build | does build | Taskfile.yml",
        "0 | migrate | does migrate | api/Taskfile.yml | in api",
    ]
    assert "api, apps/web" in (out / "projects.txt").read_text(encoding="utf-8")


def test_tracked_taskfiles_are_found_without_any_session(tmp_path, capsys):
    root = tmp_path / "Game"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    listing(root, ("web:serve", "web/Taskfile.yml"))
    listing(root / "web", ("never", "Taskfile.yml"))
    listing(root / "deep" / "er", ("seed", "Taskfile.yml"))

    _, _, out = run(tmp_path, capsys, "--project", str(root))

    # web/Taskfile.yml is already covered by the root's include, so it is not listed again
    assert own(out) == [
        "0 | seed | does seed | deep/er/Taskfile.yml | in deep/er",
        "0 | web:serve | does web:serve | web/Taskfile.yml",
    ]


def test_a_task_included_by_the_root_is_listed_once(tmp_path, capsys):
    one = repo(tmp_path, "Game", ("web:serve", "web/Taskfile.yml"))
    listing(one / "web", ("serve", "Taskfile.yml"))
    for folder, name in ((one, "web:serve"), (one / "web", "serve")):
        data = json.loads((folder / "listing.json").read_text(encoding="utf-8"))
        data["tasks"][0]["location"]["line"] = 3
        (folder / "listing.json").write_text(json.dumps(data), encoding="utf-8")
        session(tmp_path / "t", folder, f"task {name}")

    _, _, out = run(tmp_path, capsys)

    assert own(out) == ["2 | web:serve | does web:serve | web/Taskfile.yml"]


def test_calls_into_another_directory_count_there_or_nowhere(tmp_path, capsys):
    one = repo(tmp_path, "Game", ("build", "Taskfile.yml"))
    two = repo(tmp_path, "site", ("build", "Taskfile.yml"))
    session(
        tmp_path / "t",
        one,
        f"cd {two.as_posix()} && task build",
        "task -d ../site build",
        "task --dir=../gone build",
        "cd $ELSEWHERE && task build",
    )
    session(tmp_path / "t", two)

    _, output, out = run(tmp_path, capsys)

    assert own(out, "site") == ["2 | build | does build | Taskfile.yml"]
    assert own(out) == ["0 | build | does build | Taskfile.yml"]
    assert "2 task calls unattributed" in output.out


@pytest.mark.parametrize(
    "name",
    [
        f"{stem}{dist}.{ext}"
        for stem in ("Taskfile", "taskfile")
        for dist in ("", ".dist")
        for ext in ("yml", "yaml")
    ],
)
def test_every_taskfile_name_task_accepts(tmp_path, capsys, name):
    one = repo(tmp_path, "Game", ("build", name), taskfile=name)

    _, _, out = run(tmp_path, capsys, "--project", str(one))

    assert own(out) == [f"0 | build | does build | {name}"]


@pytest.mark.parametrize(
    ("name", "nested"), [("Game", "."), ("my repo", "clients/desktop app \u00e9")]
)
def test_any_layout_counts_the_same(tmp_path, capsys, name, nested):
    root = repo(tmp_path, name, taskfile=None)
    folder = listing(root / nested, ("build", "Taskfile.yml"))
    session(tmp_path / "t", folder, "task build")

    _, _, out = run(tmp_path, capsys)

    source = (folder / "Taskfile.yml").relative_to(root).as_posix()
    suffix = "" if nested == "." else f" | in {nested}"
    assert own(out, name) == [f"1 | build | does build | {source}{suffix}"]


def test_a_checkout_has_a_taskfile_but_no_own_tasks(tmp_path, capsys):
    base = repo(tmp_path, "base", ("lint", "Taskfile.yml"))
    checkout(base)

    _, output, out = run(tmp_path, capsys, "--project", str(base))

    assert "base: 0 own" in output.out
    assert "no Taskfile" not in output.out
    assert own(out, "base") == []
