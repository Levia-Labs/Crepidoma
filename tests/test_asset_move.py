import io
import os
import shlex
import subprocess
import sys

import asset_common as ac
import asset_move
import pytest


def git(root, *args):
    base = ["git", "-c", "user.name=t", "-c", "user.email=t"]
    done = subprocess.run([*base, *args], cwd=root, check=True, capture_output=True, text=True)
    return done.stdout


LAYOUTS = ("", "client app/Gra é")  # repo root, and nested with a space


@pytest.fixture(params=LAYOUTS)
def project(request, tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    root = tmp_path / request.param
    marker = root / "ProjectSettings/ProjectVersion.txt"
    marker.parent.mkdir(parents=True)
    marker.write_text("v", encoding="utf-8")
    for name in ("Assets/A/x.cs", "Assets/A/y.cs", "Assets/B/x.cs"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
        path.with_name(path.name + ".meta").write_text(f"guid: {'a' * 32}\n", encoding="utf-8")
    for folder in ("A", "B"):
        (root / f"Assets/{folder}.meta").write_text(f"guid: {'b' * 32}\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    monkeypatch.chdir(tmp_path)
    return root


def status(root):
    return git(root, "status", "--porcelain", "--untracked-files=all")


def test_move_is_a_dry_run_until_applied(project, capsys):
    assert asset_move.main(["--to", "Assets/C/D", "Assets/A/*.cs*"]) == 0
    assert "dry run" in capsys.readouterr().out
    assert status(project) == ""
    assert asset_move.main(["--to", "Assets/C/D", "Assets/A/*.cs", "--apply"]) == 0
    assert (project / "Assets/C/D/x.cs.meta").is_file()
    assert (project / "Assets/C.meta").is_file()
    assert (project / "Assets/C/D.meta").is_file()
    assert not (project / "Assets.meta").exists()
    assert "Assets/C.meta" in git(project, "ls-files")


@pytest.mark.parametrize(
    "argv",
    [
        ["--to", "Assets/B", "Assets/A/x.cs"],
        ["--to", "Assets/C", "Assets/A/x.cs", "Assets/B/x.cs"],
        ["--to", "../out", "Assets/A/x.cs"],
        ["--to", "Docs", "Assets/A/x.cs"],
        ["--to", "Assets/C", "Assets/none/*"],
        ["--rename", "Assets/A", "Assets/B"],
        ["--rename", "Assets/A", "Assets/A/inner"],
        ["--rename", "Assets/A/x.cs", "Assets/none/x.cs"],
    ],
)
def test_refusals_change_nothing(project, argv):
    assert asset_move.main([*argv, "--apply"]) in (1, 2)
    assert status(project) == ""
    assert not (project / "Assets/C.meta").exists()


def test_untracked_source_refuses_the_whole_move(project):
    (project / "Assets/A/z.cs").write_text("z", encoding="utf-8")
    assert asset_move.main(["--to", "Assets/C", "Assets/A/*.cs", "--apply"]) == 1
    assert (project / "Assets/A/x.cs").is_file()


@pytest.mark.parametrize(
    ("old", "new"),
    [("Assets/A", "Assets/a"), ("Assets/A", "Assets/B/E"), ("Assets/A/x.cs", "Assets/A/w.cs")],
)
def test_rename_keeps_the_meta_with_the_asset(project, old, new):
    assert asset_move.main(["--rename", old, new, "--apply"]) == 0
    tracked = git(project, "ls-files").splitlines()
    assert f"{new}.meta" in tracked
    assert f"{old}.meta" not in tracked


@pytest.mark.parametrize("target", ["Assets/b", "Assets/b/new"])
def test_move_uses_the_existing_spelling_of_a_folder(project, capsys, target):
    assert asset_move.main(["--to", target, "Assets/A/y.cs", "--apply"]) == 0
    assert "Assets/B" in capsys.readouterr().out
    tracked = git(project, "ls-files").splitlines()
    assert any(p.endswith(target.replace("/b", "/B") + "/y.cs") for p in tracked)
    assert not any("Assets/b" in p for p in tracked)
    assert (project / "Assets/B.meta").read_text(encoding="utf-8") == f"guid: {'b' * 32}\n"


def test_move_into_the_same_folder_in_another_case_is_refused(project):
    assert asset_move.main(["--to", "Assets/a", "Assets/A/y.cs", "--apply"]) == 1
    assert status(project) == ""


def test_a_narrow_console_does_not_fail_an_applied_move(project, monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert asset_move.main(["--to", "Assets/\u0142\u6f22", "Assets/A/y.cs", "--apply"]) == 0
    sys.stdout.flush()
    assert b"\\u0142" in raw.getvalue()
    assert (project / "Assets/\u0142\u6f22/y.cs").is_file()


def test_unity_ignored_folders_are_not_moved(project):
    path = project / "Assets/A/Samples~/z.cs"
    path.parent.mkdir()
    path.write_text("z", encoding="utf-8")
    assert asset_move.main(["--to", "Assets/C", "Assets/A/**/*.cs", "--apply"]) == 0
    assert path.is_file()


def followed(real, name, after):
    def inner(*args, **kwargs):
        result = real(*args, **kwargs)
        after(args[1] if name == "git" else "rename")
        return result

    return inner


def hook(monkeypatch, after):
    """Run ``after(call)`` once each git call or file rename has happened."""
    for module, name in ((ac, "git"), (os, "rename")):
        monkeypatch.setattr(module, name, followed(getattr(module, name), name, after))


def guarded(real, blocked):
    def inner(root, *args, **kwargs):
        if args[0] in blocked:
            raise RuntimeError("index.lock exists")
        return real(root, *args, **kwargs)

    return inner


@pytest.mark.parametrize("step", ["between", "index"])
@pytest.mark.parametrize(
    "argv",
    [["--to", "Assets/C", "Assets/A/y.cs"], ["--rename", "Assets/A/y.cs", "Assets/A/w.cs"]],
)
def test_an_interrupt_rolls_asset_and_meta_back(project, monkeypatch, capsys, step, argv):
    fired = []

    def after(call):
        old, meta = project / "Assets/A/y.cs", project / "Assets/A/y.cs.meta"
        half = not old.exists() and meta.exists()
        written = call in ("update-index", "mv") and not meta.exists()
        if not fired and (half if step == "between" else written):
            fired.append(call)
            raise KeyboardInterrupt

    # Not monkeypatch.undo(): that would also undo the suite's isolation from the outer git.
    with monkeypatch.context() as injected:
        hook(injected, after)
        assert asset_move.main([*argv, "--apply"]) == 1
    assert fired
    assert "nothing moved" in capsys.readouterr().err
    assert status(project) == ""
    assert not (project / "Assets/C.meta").exists()


def repair(root, text):
    """Run the commands a failed rollback printed, as a POSIX shell would."""
    for line in text.splitlines():
        words = shlex.split(line) if line.startswith("  ") else []
        if words[:2] == ["mv", "--"]:
            (root / words[2]).rename(root / words[3])
        elif words[:1] == ["git"]:
            git(root, *words[1:])


@pytest.mark.parametrize("broken", ["files", "index"])
def test_a_failed_rollback_says_where_everything_is(project, monkeypatch, capsys, broken):
    calls = []

    def fail(*_args, **_kwargs):
        raise OSError("held open")

    def after(call):
        if calls:
            return
        if broken == "files" and call in ("rename", "mv"):
            calls.append(call)
            injected.setattr(os, "rename", fail)
            injected.setattr(ac, "git", guarded(ac.git, ("mv",)))
            raise OSError("held open")
        if broken == "index" and call in ("update-index", "mv"):
            calls.append(call)
            injected.setattr(ac, "git", guarded(ac.git, ("update-index", "mv")))
            raise RuntimeError("index broke")

    with monkeypatch.context() as injected:
        hook(injected, after)
        assert asset_move.main(["--to", "Assets/C", "Assets/A/y.cs", "--apply"]) == 1
    err = capsys.readouterr().err
    assert "nothing moved" not in err
    assert "Assets/C/y.cs" in err and "Assets/A/y.cs" in err
    repair(project, err)
    assert (project / "Assets/A/y.cs").is_file() and (project / "Assets/A/y.cs.meta").is_file()
    assert git(project, "status", "--porcelain", "--", "Assets/A") == ""
    assert "C/y.cs" not in git(project, "ls-files")


def test_a_long_path_list_stays_below_the_windows_limit(project, monkeypatch):
    names = [f"long_{'n' * 80}_{i:03}.cs" for i in range(220)]
    for name in names:
        (project / "Assets/A" / name).write_text(name, encoding="utf-8")
        (project / "Assets/A" / f"{name}.meta").write_text("guid: x\n", encoding="utf-8")
    git(project, "add", "-A")
    real, longest = subprocess.run, [0]

    def run(cmd, *args, **kwargs):
        longest[0] = max(longest[0], len(subprocess.list2cmdline(cmd)))
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(ac.subprocess, "run", run)
    assert asset_move.main(["--to", "Assets/C", "Assets/A/long_*.cs", "--apply"]) == 0
    assert longest[0] < 32767
    assert (project / f"Assets/C/{names[-1]}.meta").is_file()


def test_a_move_keeps_staged_and_unstaged_content_apart(project):
    path = project / "Assets/A/y.cs"
    path.write_text("staged", encoding="utf-8")
    git(project, "add", "--", "Assets/A/y.cs")
    path.write_text("unstaged", encoding="utf-8")
    assert asset_move.main(["--to", "Assets/C", "Assets/A/y.cs", "--apply"]) == 0
    assert git(project, "show", ":./Assets/C/y.cs") == "staged"
    assert (project / "Assets/C/y.cs").read_text(encoding="utf-8") == "unstaged"
