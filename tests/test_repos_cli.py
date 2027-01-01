import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import repos_cli
import repos_git


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch, tmp_path):
    for key, value in {
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test" + "@" + "example.com",
        "GIT_COMMITTER_EMAIL": "test" + "@" + "example.com",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("CREPIDOMA_REPOS_FILE", str(tmp_path / "cfg" / "repos.json"))


def git(cwd, *args):
    done = subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)
    return done.stdout.strip()


def commit(repo, name, text="x"):
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", "-A", "-f")
    git(repo, "commit", "-qm", name)


def origin_with_clone(tmp_path, name="Game", folder="work"):
    seed, bare = tmp_path / f"seed-{name}", tmp_path / f"{name}.git"
    git(tmp_path, "init", "-q", "-b", "main", str(seed))
    commit(seed, "one.txt")
    git(tmp_path, "clone", "-q", "--bare", str(seed), str(bare))
    git(seed, "remote", "add", "origin", str(bare))
    clone = tmp_path / folder / name
    git(tmp_path, "clone", "-q", str(bare), str(clone))
    return seed, bare, clone


def push(seed, name, text="x"):
    commit(seed, name, text)
    git(seed, "push", "-q", "origin", "main")


def write_list(tmp_path, *entries):
    path = tmp_path / "cfg" / "repos.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"repos": list(entries)}), encoding="utf-8")


def entry(clone, url=None):
    return {"path": str(clone), **({"url": str(url)} if url else {})}


def run(capsys, *argv):
    code = repos_cli.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out + captured.err


@pytest.mark.parametrize("command", ["list", "status", "clone", "pull"])
def test_empty_list_is_not_a_pass(capsys, command):
    code, out = run(capsys, command)
    assert code == 1
    assert "no repos listed" in out and "repos:scan" in out


def test_where_says_it_is_never_tracked(capsys, tmp_path):
    code, out = run(capsys, "list", "--where")
    assert code == 0
    assert str(tmp_path / "cfg" / "repos.json") in out and "never written into" in out


def test_status_counts(capsys, tmp_path):
    seed, bare, clone = origin_with_clone(tmp_path, folder="my games")
    commit(clone, "local.txt")
    (clone / "stashed.txt").write_text("s", encoding="utf-8")
    git(clone, "stash", "push", "-u", "-q")
    (clone / "new.txt").write_text("n", encoding="utf-8")
    push(seed, "two.txt")
    write_list(tmp_path, entry(clone, bare))
    code, out = run(capsys, "status", "--fetch")
    assert code == 0
    assert "main" in out and "ahead 1" in out and "behind 1" in out
    assert "uncommitted 1" in out and "stash 1" in out


def test_one_missing_repo_does_not_stop_status(capsys, tmp_path):
    _, _, clone = origin_with_clone(tmp_path)
    write_list(tmp_path, entry(tmp_path / "gone" / "Lost"), entry(clone))
    code, out = run(capsys, "status")
    assert code == 1
    assert "Lost" in out and "missing" in out and "Game" in out


def test_clone_missing_only_and_continue_after_failure(capsys, tmp_path):
    _, bare, clone = origin_with_clone(tmp_path)
    fresh = tmp_path / "other machine" / "deep" / "Game"
    broken = tmp_path / "Broken"
    write_list(
        tmp_path, entry(broken, tmp_path / "nowhere.git"), entry(fresh, bare), entry(clone, bare)
    )
    code, out = run(capsys, "clone")
    assert code == 1
    assert (fresh / "one.txt").is_file()
    assert "Broken" in out and "cloned 1, present 1, failed 1" in out
    assert not broken.exists()


def test_clone_refuses_a_folder_that_is_not_a_checkout(capsys, tmp_path):
    _, bare, _ = origin_with_clone(tmp_path)
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "keep.txt").write_text("keep", encoding="utf-8")
    write_list(tmp_path, entry(busy, bare))
    code, out = run(capsys, "clone")
    assert code == 1 and "not a git checkout" in out
    assert (busy / "keep.txt").read_text(encoding="utf-8") == "keep"


def test_pull_fast_forwards_and_skips_dirty_and_diverged(capsys, tmp_path):
    entries, clones = [], {}
    for name in ("Clean", "Dirty", "Diverged"):
        seed, bare, clone = origin_with_clone(tmp_path, name)
        push(seed, "two.txt")
        entries.append(entry(clone, bare))
        clones[name] = clone
    (clones["Dirty"] / "one.txt").write_text("edited", encoding="utf-8")
    commit(clones["Diverged"], "mine.txt")
    head = git(clones["Diverged"], "rev-parse", "HEAD")
    write_list(tmp_path, *entries)
    code, out = run(capsys, "pull")
    assert code == 1
    assert (clones["Clean"] / "two.txt").is_file()
    assert not (clones["Dirty"] / "two.txt").exists()
    assert (clones["Dirty"] / "one.txt").read_text(encoding="utf-8") == "edited"
    assert git(clones["Diverged"], "rev-parse", "HEAD") == head
    assert "Dirty: dirty" in out and "Diverged: diverged" in out
    assert "updated 1, current 0, skipped 2, failed 0" in out


def test_pull_never_overwrites_an_ignored_file(capsys, tmp_path):
    seed, bare, clone = origin_with_clone(tmp_path)
    (clone / ".git" / "info" / "exclude").write_text("local.cfg\n", encoding="utf-8")
    (clone / "local.cfg").write_text("mine", encoding="utf-8")
    push(seed, "local.cfg", "theirs")
    write_list(tmp_path, entry(clone, bare))
    code, out = run(capsys, "pull")
    assert code == 1 and "failed 1" in out
    assert (clone / "local.cfg").read_text(encoding="utf-8") == "mine"


def test_unknown_only_is_usage_error(capsys, tmp_path):
    write_list(tmp_path, entry(tmp_path / "Game"))
    code, out = run(capsys, "status", "--only", "Nothing")
    assert code == 2 and "Nothing" in out


def test_scan_previews_then_writes(capsys, tmp_path):
    origin_with_clone(tmp_path, folder="code/nested dir")
    git(tmp_path, "init", "-q", str(tmp_path / "code" / "Solo"))
    listing = tmp_path / "cfg" / "repos.json"
    code, out = run(capsys, "scan", str(tmp_path / "code"))
    assert code == 3 and "would add 2" in out and "--apply" in out
    assert not listing.exists()
    code, out = run(capsys, "scan", str(tmp_path / "code"), "--apply")
    assert code == 0 and "added 2" in out
    saved = json.loads(listing.read_text(encoding="utf-8"))["repos"]
    assert sorted(bool(item.get("url")) for item in saved) == [False, True]
    code, out = run(capsys, "scan", str(tmp_path / "code"), "--apply")
    assert code == 0 and "2 already listed" in out


def test_scan_of_nothing_is_not_a_pass(capsys, tmp_path):
    (tmp_path / "empty").mkdir()
    assert run(capsys, "scan", str(tmp_path / "empty"))[0] == 1
    assert run(capsys, "scan", str(tmp_path / "absent"))[0] == 2


def test_scan_refuses_to_write_the_list_into_a_repository(capsys, tmp_path):
    _, _, clone = origin_with_clone(tmp_path)
    target = clone / "repos.json"
    code, out = run(capsys, "scan", str(clone), "--apply", "--file", str(target))
    assert code == 2 and "never written into" in out
    assert not target.exists()


def test_report_holds_every_line(capsys, tmp_path):
    write_list(tmp_path, *[entry(tmp_path / f"r{i}") for i in range(30)])
    report = tmp_path / "report.txt"
    code, out = run(capsys, "status", "--report", str(report))
    assert code == 1 and len(out.splitlines()) <= 20
    assert "r29" in report.read_text(encoding="utf-8")


def test_output_survives_a_narrow_console(monkeypatch, tmp_path):
    write_list(tmp_path, entry(tmp_path / "gra-\u0105-\u6e38\u620f"))
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1250"))
    assert repos_cli.main(["list"]) == 0
    sys.stdout.flush()
    assert b"gra-" in raw.getvalue()


def test_aborted_clone_leaves_no_false_checkout_and_is_named(capsys, tmp_path, monkeypatch):
    _, bare, _ = origin_with_clone(tmp_path)
    fresh = tmp_path / "other machine" / "Game"
    write_list(tmp_path, entry(fresh, bare))
    real = repos_git.git

    def killed(cwd, *args):
        if args[0] == "clone":
            Path(args[-1], ".git").mkdir(parents=True)
            raise repos_git.GitError("git clone: TimeoutExpired")
        return real(cwd, *args)

    monkeypatch.setattr(repos_git, "git", killed)
    code, out = run(capsys, "clone")
    assert code == 1 and not fresh.exists()
    (leftover,) = fresh.parent.iterdir()
    assert leftover.name in out
    monkeypatch.setattr(repos_git, "git", real)
    code, out = run(capsys, "clone")
    assert code == 0 and "cloned 1, present 0" in out and leftover.name in out
    assert (fresh / "one.txt").is_file() and leftover.is_dir()


def test_clone_into_an_empty_folder(capsys, tmp_path):
    _, bare, _ = origin_with_clone(tmp_path)
    fresh = tmp_path / "Empty"
    fresh.mkdir()
    write_list(tmp_path, entry(fresh, bare))
    assert run(capsys, "clone")[0] == 0
    assert (fresh / "one.txt").is_file()


@pytest.mark.parametrize("command", ["list", "pull", "scan"])
def test_report_is_never_written_into_a_repository(capsys, tmp_path, command):
    seed, bare, clone = origin_with_clone(tmp_path)
    push(seed, "two.txt")
    write_list(tmp_path, entry(clone, bare))
    report = clone / "report.txt"
    extra = [str(tmp_path / "work")] if command == "scan" else []
    code, out = run(capsys, command, *extra, "--report", str(report))
    assert code == 2 and "never written into" in out
    assert not report.exists() and not (clone / "two.txt").exists()
