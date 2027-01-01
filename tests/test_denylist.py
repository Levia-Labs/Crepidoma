from pathlib import Path

import denylist


def test_parse_slug():
    assert denylist.parse_slug("https://github.com/Org/Repo.git\n") == "Org/Repo"
    assert denylist.parse_slug("git" + "@" + "github.com:Org/Repo.git") == "Org/Repo"
    assert denylist.parse_slug("https://gitlab.com/x/y") is None


def test_collect_private_and_remote_less(tmp_path: Path):
    for name in ("alpha", "beta"):
        (tmp_path / name / ".git").mkdir(parents=True)
    (tmp_path / "gamma" / "app").mkdir(parents=True)
    (tmp_path / "gamma" / "app" / "package.json").write_text("{}", encoding="utf-8")
    (tmp_path / "file.txt").write_text("x", encoding="utf-8")
    remotes = {"alpha": "Org/alpha-repo", "beta": "Org/beta", "gamma": None}
    private = {"Org/alpha-repo": True, "Org/beta": False}
    names = denylist.collect(
        tmp_path, remote=lambda d: remotes[d.name], probe=lambda slug: private[slug]
    )
    assert names == ["alpha", "alpha-repo", "gamma"]


def test_main_writes_lf_file(tmp_path: Path, monkeypatch):
    (tmp_path / "pillars" / "secret").mkdir(parents=True)
    (tmp_path / "pillars" / "secret" / "pyproject.toml").write_text("", encoding="utf-8")
    out = tmp_path / "deny"
    monkeypatch.setattr(denylist, "remote_slug", lambda d: None)
    assert denylist.main([str(tmp_path / "pillars"), "--out", str(out)]) == 0
    raw = out.read_bytes()
    assert b"\r\n" not in raw
    lines = raw.decode("utf-8").splitlines()
    assert lines[0].startswith("#")
    assert lines[1:] == ["secret", denylist.HAND]


def repo(folder: Path, name: str) -> None:
    (folder / name / ".git").mkdir(parents=True)


def test_main_takes_several_folders(tmp_path: Path, monkeypatch, capsys):
    repo(tmp_path / "first folder", "one")
    repo(tmp_path / "second", "two")
    out = tmp_path / "deny"
    monkeypatch.setattr(denylist, "remote_slug", lambda d: None)
    folders = [str(tmp_path / "first folder"), str(tmp_path / "second")]
    assert denylist.main([*folders, "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8").splitlines()[1:3] == ["one", "two"]
    assert capsys.readouterr().out == "2 names written to deny\n"


def test_main_keeps_names_in_the_hand_section(tmp_path: Path, monkeypatch):
    repo(tmp_path / "pillars", "one")
    out = tmp_path / "deny"
    monkeypatch.setattr(denylist, "remote_slug", lambda d: None)
    args = [str(tmp_path / "pillars"), "--out", str(out)]
    assert denylist.main(args) == 0
    with out.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("# why\ncodename\n")
    first = out.read_bytes()
    assert denylist.main(args) == 0
    assert denylist.main(args) == 0
    assert out.read_bytes() == first
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[lines.index(denylist.HAND) + 1 :] == ["# why", "codename"]


def test_main_moves_unknown_names_of_an_unmarked_file_to_the_hand_section(
    tmp_path: Path, monkeypatch
):
    repo(tmp_path / "pillars", "one")
    out = tmp_path / "deny"
    out.write_text("# old header\none\ncodename\n", encoding="utf-8")
    monkeypatch.setattr(denylist, "remote_slug", lambda d: None)
    assert denylist.main([str(tmp_path / "pillars"), "--out", str(out)]) == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[1:] == ["one", denylist.HAND, "codename"]


def test_main_rejects_a_missing_folder(tmp_path: Path):
    out = tmp_path / "deny"
    assert denylist.main([str(tmp_path / "nowhere"), "--out", str(out)]) == 2
    assert not out.exists()


def test_collect_skips_directories_that_are_not_repos(tmp_path: Path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    names = denylist.collect(tmp_path, remote=lambda d: None, probe=lambda slug: True)
    assert names == ["repo"]


def test_main_refuses_a_scan_that_found_less(tmp_path: Path, monkeypatch, capsys):
    repo(tmp_path / "pillars", "one")
    repo(tmp_path / "pillars", "two")
    (tmp_path / "empty").mkdir()
    out = tmp_path / "deny"
    monkeypatch.setattr(denylist, "remote_slug", lambda d: None)
    args = [str(tmp_path / "pillars"), "--out", str(out)]
    assert denylist.main(args) == 0
    before = out.read_bytes()
    assert denylist.main([str(tmp_path / "empty"), *args]) == 1
    (tmp_path / "pillars" / "two" / ".git").rmdir()
    (tmp_path / "pillars" / "two").rmdir()
    assert denylist.main(args) == 1
    assert out.read_bytes() == before
    assert "--allow-shrink" in capsys.readouterr().err
    assert denylist.main([*args, "--allow-shrink"]) == 0
    assert out.read_bytes() != before
