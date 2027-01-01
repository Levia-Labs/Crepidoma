import os
import random

import asset_mods
import pytest


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


LAYOUTS = ("", "client app/Gra é")  # repo root, and nested with a space


@pytest.fixture(params=LAYOUTS)
def folders(request, tmp_path, monkeypatch):
    import subprocess

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CONFIRM", raising=False)
    root = tmp_path / request.param
    write(root, {"ProjectSettings/ProjectVersion.txt": "v"})
    write(
        root / "source",
        {"Data/new.json": "n", "Data/changed.json": "2", "Data/new.json.meta": "m", "top.txt": "t"},
    )
    write(
        root / "install",
        {"Data/changed.json": "1", "Data/extra.json": "e", "Saves/s.json": "s", "Logs/l": "l"},
    )
    keys = ('mods_source = "source"', 'mods_install = "install"', 'mods_keep = ["Saves"]')
    config = "\n".join(["[asset]", *keys, 'mods_backups = "backups"', ""])
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    return root


def test_diff_lists_missing_differs_and_extra(folders, capsys):
    assert asset_mods.main(["diff"]) == 1
    out = capsys.readouterr().out
    assert "missing Data/new.json" in out
    assert "differs Data/changed.json" in out
    assert "extra Data/extra.json" in out
    assert "Saves" not in out
    assert "Logs" not in out
    assert ".meta" not in out


def test_sync_is_dry_run_by_default(folders, capsys):
    assert asset_mods.main(["sync", "--all"]) == 0
    assert "dry run" in capsys.readouterr().out
    assert not (folders / "install/Data/new.json").exists()


def test_apply_copies_with_backup_and_keeps_extras(folders):
    assert asset_mods.main(["sync", "--all", "--apply", "--stamp", "s1"]) == 0
    assert (folders / "install/Data/changed.json").read_text(encoding="utf-8") == "2"
    assert (folders / "backups/s1/Data/changed.json").read_text(encoding="utf-8") == "1"
    assert (folders / "install/Data/extra.json").exists()


def test_delete_needs_confirm(folders, monkeypatch):
    argv = ["sync", "--all", "--delete", "--apply", "--stamp", "s2"]
    assert asset_mods.main(argv) == 3
    assert not (folders / "install/Data/new.json").exists()
    monkeypatch.setenv("CONFIRM", "yes")
    assert asset_mods.main(argv) == 0
    assert not (folders / "install/Data/extra.json").exists()
    assert (folders / "backups/s2/Data/extra.json").read_text(encoding="utf-8") == "e"
    assert (folders / "install/Saves/s.json").exists()
    assert (folders / "install/Logs/l").exists()


def test_selected_files_are_validated(folders, capsys):
    bad = ["../x", "Saves/s.json", "Data/none.json"]
    assert asset_mods.main(["sync", "--apply", "--files", "top.txt", *bad]) == 1
    assert "refused 3" in capsys.readouterr().out
    assert (folders / "install/top.txt").exists()


@pytest.mark.parametrize(
    "argv",
    [
        ["diff", "--install", ""],
        ["diff", "--source", "none"],
        ["diff", "--install", "source/Data"],
        ["diff", "--sub", "../x"],
        ["sync"],
    ],
)
def test_unusable_folders_are_usage_errors(folders, argv):
    assert asset_mods.main(argv) == 2


@pytest.mark.parametrize(
    ("argv", "key"), [(["--source", "s"], "mods_install"), ([], "mods_source")]
)
def test_no_path_has_a_default(tmp_path, monkeypatch, capsys, argv, key):
    write(tmp_path, {"ProjectSettings/ProjectVersion.txt": "v"})
    (tmp_path / "s").mkdir()
    monkeypatch.chdir(tmp_path)
    assert asset_mods.main(["diff", *argv]) == 2
    assert key in capsys.readouterr().err


def test_safe_relative_never_escapes_or_touches_kept_folders():
    rng = random.Random(11)  # noqa: S311
    parts = ["a", "..", ".", "", "C:", "Saves", "saves", "b.meta", "x y", "é"]
    for _ in range(2000):
        text = rng.choice(["/", "\\"]).join(rng.choice(parts) for _ in range(rng.randint(1, 5)))
        rel = asset_mods.safe_relative(text, ("Saves",), ("*.meta",))
        if rel is None:
            continue
        pieces = rel.split("/")
        assert not {"", ".", ".."} & set(pieces)
        assert ":" not in rel and "\\" not in rel
        assert pieces[0].lower() != "saves"
        assert not rel.endswith(".meta")


def test_apply_needs_a_backup_folder(folders, tmp_path, capsys):
    (tmp_path / "crepidoma.toml").write_text("", encoding="utf-8")
    argv = ["sync", "--all", "--source", "source", "--install", "install", "--apply"]
    assert asset_mods.main(argv) == 2
    assert "mods_backups" in capsys.readouterr().err
    assert not (folders / "install/Data/new.json").exists()
    assert asset_mods.main([*argv, "--backups", str(tmp_path / "old files")]) == 0


def link(target, at):
    """A junction on Windows (no privilege needed), a folder symlink elsewhere."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(at))
    else:
        at.symlink_to(target, target_is_directory=True)


def tree(root):
    return {
        p.relative_to(root).as_posix(): p.read_text(encoding="utf-8")
        for p in root.rglob("*")
        if p.is_file()
    }


SYNC_ALL = ["sync", "--all", "--delete", "--apply", "--stamp", "s3"]


def test_links_in_the_install_are_never_written_or_deleted_through(folders, monkeypatch, capsys):
    monkeypatch.setenv("CONFIRM", "yes")
    write(folders, {"source/Alias/s.json": "new", "source/Out/o.json": "new"})
    write(folders, {"outside/o.json": "o", "outside/extra": "x"})
    link(folders / "install/Saves", folders / "install/Alias")
    link(folders / "outside", folders / "install/Out")
    link(folders / "install/Saves", folders / "install/Data/via")
    assert asset_mods.main(SYNC_ALL) == 1
    out = capsys.readouterr().out
    assert "refused Alias/s.json" in out
    assert "refused Out/o.json" in out
    assert (folders / "install/Saves/s.json").read_text(encoding="utf-8") == "s"
    assert tree(folders / "outside") == {"o.json": "o", "extra": "x"}


@pytest.mark.parametrize("argv", [["--sub", "Alias"], ["--install", "shortcut"]])
def test_a_kept_folder_is_safe_whatever_path_reaches_it(folders, monkeypatch, argv):
    monkeypatch.setenv("CONFIRM", "yes")
    write(folders, {"source/Alias/s.json": "new"})
    link(folders / "install/Saves", folders / "install/Alias")
    link(folders / "install/Saves", folders / "shortcut")
    assert asset_mods.main([*SYNC_ALL, *argv]) == 2
    assert tree(folders / "install/Saves") == {"s.json": "s"}


@pytest.mark.parametrize(
    "files",
    [
        {"source/Data/extra.json/inner": "i"},  # the install has a file, the source a folder
        {"source/Logs": "l"},  # the install has a folder, the source a file
    ],
)
def test_file_over_folder_stops_before_any_write(folders, monkeypatch, capsys, files):
    monkeypatch.setenv("CONFIRM", "yes")
    write(folders, files)
    before = tree(folders / "install")
    assert asset_mods.main(SYNC_ALL) == 1
    assert "conflict" in capsys.readouterr().out
    assert tree(folders / "install") == before
    assert not (folders / "backups").exists()
    assert asset_mods.main(["diff"]) == 1
    assert "conflict" in capsys.readouterr().out


def test_a_reused_stamp_never_replaces_a_backup(folders, capsys):
    argv = ["sync", "--all", "--apply", "--stamp", "same"]
    assert asset_mods.main(argv) == 0
    write(folders, {"source/Data/changed.json": "3"})
    assert asset_mods.main(argv) == 2
    assert "--stamp" in capsys.readouterr().err
    assert (folders / "backups/same/Data/changed.json").read_text(encoding="utf-8") == "1"
    assert (folders / "install/Data/changed.json").read_text(encoding="utf-8") == "2"
    assert asset_mods.main([*argv[:-1], "../out"]) == 2


def test_two_runs_within_a_second_keep_both_backups(folders, monkeypatch):
    monkeypatch.setattr(asset_mods.time, "strftime", lambda _: "20000101-000000")
    assert asset_mods.main(["sync", "--all", "--apply"]) == 0
    write(folders, {"source/Data/changed.json": "3"})
    assert asset_mods.main(["sync", "--all", "--apply"]) == 0
    found = (folders / "backups").rglob("changed.json")
    assert sorted(p.read_text(encoding="utf-8") for p in found) == ["1", "2"]


def test_a_bad_report_path_is_refused_before_any_write(folders, tmp_path):
    argv = ["sync", "--all", "--apply", "--report", str(tmp_path.parent / "r.txt")]
    assert asset_mods.main(argv) == 2
    assert not (folders / "install/Data/new.json").exists()


def test_a_report_that_cannot_be_written_after_changes_is_not_a_failure(folders, capsys):
    (folders / "taken").mkdir()
    argv = ["sync", "--all", "--apply", "--report", str(folders / "taken")]
    assert asset_mods.main(argv) == 0
    assert "report not written" in capsys.readouterr().err
    assert (folders / "install/Data/new.json").exists()


def test_delete_alone_stops_on_a_conflict_too(folders, monkeypatch, capsys):
    monkeypatch.setenv("CONFIRM", "yes")
    write(folders, {"source/Data/extra.json/inner": "i"})
    before = tree(folders / "install")
    assert asset_mods.main(["sync", "--delete", "--apply"]) == 1
    assert "conflict" in capsys.readouterr().out
    assert tree(folders / "install") == before
