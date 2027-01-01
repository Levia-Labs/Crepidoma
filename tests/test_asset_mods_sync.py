"""Sync safety: kept paths, read-only and failing files, and where backups may lie."""

import random
import shutil
import stat
import subprocess
from pathlib import Path

import asset_mods
import pytest
from asset_mods_sync import is_kept

LAYOUTS = ("", "client app/Gra é")  # repo root, and nested with a space


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@pytest.fixture(params=LAYOUTS)
def folders(request, tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CONFIRM", raising=False)
    root = tmp_path / request.param
    write(root, {"ProjectSettings/ProjectVersion.txt": "v"})
    write(root / "source", {"Data/new.json": "n", "Data/changed.json": "2", "top.txt": "t"})
    write(root / "install", {"Data/changed.json": "1", "Data/extra.json": "e"})
    write(root / "install", {"Saves/s.json": "s"})
    keys = ('mods_source = "source"', 'mods_install = "install"', 'mods_keep = ["Saves"]')
    config = "\n".join(["[asset]", *keys, 'mods_backups = "backups"', ""])
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    return root


def keep(tmp_path, *entries):
    config = tmp_path / "crepidoma.toml"
    listed = ", ".join(f'"{e}"' for e in entries)
    text = config.read_text(encoding="utf-8")
    text = text.replace('mods_keep = ["Saves"]', f"mods_keep = [{listed}]")
    config.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("sub", [[], ["--sub", "Data"]])
def test_keep_takes_a_relative_path(folders, tmp_path, monkeypatch, sub):
    keep(tmp_path, "Saves", "Data/Slots")
    write(folders, {"install/Data/Slots/mine": "m", "source/Data/Slots/theirs": "t"})
    write(folders, {"install/Data/Other/Slots/old": "o", "source/Data/Other/a": "a"})
    monkeypatch.setenv("CONFIRM", "yes")
    assert asset_mods.main(["sync", "--all", "--delete", "--apply", *sub]) == 0
    assert (folders / "install/Data/Slots/mine").is_file()
    assert not (folders / "install/Data/Slots/theirs").exists()
    assert not (folders / "install/Data/Other/Slots/old").exists()


@pytest.mark.parametrize("entry", ["/Data", "../Data", "Data/../Saves"])
def test_keep_rejects_a_path_that_is_not_plain(folders, tmp_path, entry):
    keep(tmp_path, entry)
    assert asset_mods.main(["diff"]) == 2


def contents(root):
    return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_an_unmatched_keep_entry_stops_a_delete_before_any_write(
    folders, tmp_path, monkeypatch, capsys
):
    keep(tmp_path, "Saves", "ModA/Sves")
    monkeypatch.setenv("CONFIRM", "yes")
    before = contents(folders)
    assert asset_mods.main(["sync", "--all", "--delete", "--apply"]) == 2
    err = capsys.readouterr().err
    assert "matches nothing: ModA/Sves" in err and "--keep-missing-ok" in err
    assert "Saves" not in err.replace("ModA/Sves", "")
    assert contents(folders) == before


def test_a_dry_run_shows_the_plan_with_the_warning(folders, tmp_path, capsys):
    keep(tmp_path, "Saves", "ModA/Sves")
    assert asset_mods.main(["sync", "--delete"]) == 0
    captured = capsys.readouterr()
    assert "delete Data/extra.json" in captured.out
    assert "matches nothing: ModA/Sves" in captured.err


@pytest.mark.parametrize(
    ("marked", "code"), [(["moda/sves/"], 0), (["ModA/Sves", "Other"], 0), (["Other"], 2)]
)
def test_an_entry_expected_to_be_absent_is_marked_by_name(
    folders, tmp_path, monkeypatch, marked, code
):
    keep(tmp_path, "Saves", "ModA/Sves")
    monkeypatch.setenv("CONFIRM", "yes")
    argv = ["sync", "--delete", "--apply", "--keep-missing-ok", *marked]
    assert asset_mods.main(argv) == code
    assert (folders / "install/Data/extra.json").exists() is bool(code)


def test_is_kept_follows_names_anywhere_and_paths_from_the_top():
    rng = random.Random(7)  # noqa: S311 - repeatable test data
    word = ["a", "B", "c", "saves"]
    for _ in range(2000):
        parts = [rng.choice(word) for _ in range(rng.randint(1, 4))]
        entry = [rng.choice(word) for _ in range(rng.randint(1, 3))]
        lower, wanted = [p.lower() for p in parts], [p.lower() for p in entry]
        expected = wanted[0] in lower if len(wanted) == 1 else lower[: len(wanted)] == wanted
        assert is_kept(parts, ("/".join(entry).upper(),)) is expected


def writable(path):
    return bool(path.stat().st_mode & stat.S_IWRITE)


def test_read_only_files_are_replaced_and_stay_writable(folders, monkeypatch):
    for name in ("source/Data/new.json", "source/Data/changed.json", "install/Data/changed.json"):
        (folders / name).chmod(stat.S_IREAD)
    (folders / "install/Data/extra.json").chmod(stat.S_IREAD)
    monkeypatch.setenv("CONFIRM", "yes")
    try:
        assert asset_mods.main(["sync", "--all", "--delete", "--apply", "--stamp", "r"]) == 0
        assert (folders / "install/Data/changed.json").read_text(encoding="utf-8") == "2"
        assert writable(folders / "install/Data/changed.json")
        assert writable(folders / "install/Data/new.json")
        assert writable(folders / "backups/r/Data/changed.json")
        assert not (folders / "install/Data/extra.json").exists()
    finally:
        for name in ("source/Data/new.json", "source/Data/changed.json"):
            (folders / name).chmod(stat.S_IREAD | stat.S_IWRITE)


def test_one_failing_file_does_not_stop_the_rest(folders, monkeypatch, capsys):
    real = shutil.copyfile

    def copyfile(source, target, **kwargs):
        if Path(source).parts[-3:] == ("source", "Data", "changed.json"):
            raise PermissionError("held open")
        return real(source, target, **kwargs)

    monkeypatch.setattr(shutil, "copyfile", copyfile)
    assert asset_mods.main(["sync", "--all", "--apply"]) == 1
    out = capsys.readouterr().out
    assert "failed 1" in out and "failed Data/changed.json" in out
    assert (folders / "install/Data/new.json").is_file() and (folders / "install/top.txt").is_file()
    assert (folders / "install/Data/changed.json").read_text(encoding="utf-8") == "1"
    left = sorted(p.name for p in (folders / "install/Data").iterdir())
    assert left == ["changed.json", "extra.json", "new.json"]


@pytest.mark.parametrize("apply", [[], ["--apply"]])
@pytest.mark.parametrize(
    ("folder", "extra"),
    [("source/backups", []), ("source/x", ["--sub", "Data"]), ("install/x", ["--sub", "Data"])],
)
def test_a_backup_folder_inside_source_or_target_is_refused(folders, capsys, folder, extra, apply):
    argv = ["sync", "--all", *apply, "--backups", str(folders / folder), *extra]
    assert asset_mods.main(argv) == 2
    assert "backup folder is inside" in capsys.readouterr().err
    assert not (folders / folder).exists()
    assert (folders / "install/Data/changed.json").read_text(encoding="utf-8") == "1"
