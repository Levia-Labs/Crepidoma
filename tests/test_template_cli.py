import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import template_cli as cli
import template_write as write

BS = "\\"  # invented paths are built from pieces

# The import mode keeps tests/ off sys.path, so the sample values are loaded by file.
_SPEC = importlib.util.spec_from_file_location(
    "template_samples", Path(__file__).with_name("test_template_starter.py")
)
_SAMPLES = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_SAMPLES)
NAMES, values_for = _SAMPLES.NAMES, _SAMPLES.values_for
ODD = "Bob's zażółć game"


def sets(values):
    return [part for key, value in values.items() for part in ("--set", f"{key}={value}")]


def run(*argv):
    return cli.main([str(a) for a in argv])


def snapshot(folder):
    return {
        p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("layout", [ODD, "outer folder/nested ünit's app"])
def test_apply_twice_then_diff_is_clean(name, layout, tmp_path, capsys):
    target = tmp_path / layout
    assert run("apply", name, target, *sets(values_for(name))) == 0
    first = snapshot(target)
    assert run("apply", name, target, *sets(values_for(name))) == 0
    assert snapshot(target) == first
    assert run("diff", target) == 0
    assert "changed 0, missing 0" in capsys.readouterr().out


def test_apply_shows_the_plan_and_dry_run_writes_nothing(tmp_path, capsys):
    target = tmp_path / ODD
    assert run("apply", "web-static", target, "--set", "title=Game", "--dry-run") == 0
    assert "site/index.html" in capsys.readouterr().out
    assert not target.exists()


def test_changed_files_are_skipped_and_reported(tmp_path, capsys):
    (tmp_path / "site").mkdir()
    (tmp_path / "site" / "index.html").write_bytes(b"mine\n")
    (tmp_path / "keep.txt").write_bytes(b"mine\n")
    assert run("apply", "web-static", tmp_path, "--set", "title=Game") == 1
    out = capsys.readouterr().out
    assert "skipped" in out and "site/index.html" in out
    assert (tmp_path / "site" / "index.html").read_bytes() == b"mine\n"
    assert (tmp_path / "keep.txt").read_bytes() == b"mine\n"
    assert (tmp_path / "site" / "styles.css").is_file()


def test_crlf_checkout_counts_as_same(tmp_path):
    assert run("apply", "web-static", tmp_path, "--set", "title=Game") == 0
    page = tmp_path / "site" / "index.html"
    page.write_bytes(page.read_bytes().replace(b"\n", b"\r\n"))
    assert run("apply", "web-static", tmp_path, "--set", "title=Game") == 0
    assert run("diff", tmp_path) == 0


def test_a_folder_or_file_in_the_way_is_skipped(tmp_path):
    (tmp_path / "site").write_bytes(b"a file where a folder belongs\n")
    (tmp_path / "README.md").mkdir()
    assert run("apply", "web-static", tmp_path, "--set", "title=Game") == 1
    assert (tmp_path / "site").read_bytes().startswith(b"a file")
    assert (tmp_path / "CLAUDE.md").is_file()


@pytest.mark.parametrize(
    "argv",
    [
        ["apply", "web-static"],
        ["apply", "web-static", "T"],
        ["apply", "web-static", "T", "--set", "title"],
        ["apply", "web-static", "T", "--set", "title=<x>"],
        ["apply", "nope", "T"],
        ["apply", "web-react", "T", "--set", "name=../x", "--set", "title=Game"],
        ["diff", "T"],
    ],
)
def test_bad_inputs_exit_2_and_write_nothing(argv, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert run(*argv) == 2
    assert not list(tmp_path.iterdir())


def test_target_that_is_a_file_is_refused(tmp_path):
    (tmp_path / "f").write_bytes(b"x")
    assert run("apply", "web-static", tmp_path / "f", "--set", "title=Game") == 2


def link_folder(link: Path, to: Path) -> None:
    if sys.platform == "win32":
        done = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(to)], capture_output=True
        )
        if done.returncode:
            pytest.skip("cannot create a junction")
    else:
        link.symlink_to(to, target_is_directory=True)


def test_links_are_never_followed(tmp_path):
    outside, target = tmp_path / "outside", tmp_path / "target"
    outside.mkdir()
    target.mkdir()
    link_folder(target / "site", outside)
    assert run("apply", "web-static", target, "--set", "title=Game") == 1
    assert not list(outside.iterdir())


@pytest.mark.parametrize(
    "bad", ["../x", "a/../../x", "/x", "c:/x", "a\\..\\x", ".git/config", "a//b", ""]
)
def test_paths_that_leave_the_target_are_refused(bad, tmp_path):
    with pytest.raises(ValueError):
        write.plan(tmp_path, {bad: b"x"})


def test_a_failed_write_leaves_nothing_behind(tmp_path, monkeypatch):
    (tmp_path / "mine.txt").write_bytes(b"mine")
    target = tmp_path / "new" / "deeper"
    real, seen = write.put, []

    def flaky(path, data, created):
        seen.append(path)
        real(path, data, created)
        if len(seen) == 4:
            raise OSError("disk full")

    monkeypatch.setattr(write, "put", flaky)
    assert run("apply", "web-static", target, "--set", "title=Game") == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mine.txt"]


def test_diff_reports_changed_and_missing_and_writes_a_patch(tmp_path, capsys):
    project = tmp_path / ODD
    assert run("apply", "web-static", project, "--set", "title=Game") == 0
    (project / "README.md").write_bytes(b"mine\n")
    (project / "site" / "styles.css").unlink()
    capsys.readouterr()
    report = tmp_path / "patch.diff"
    assert run("diff", project, "--report", report) == 1
    out = capsys.readouterr().out
    assert "changed: README.md" in out and "missing: site/styles.css" in out
    assert "+mine" in report.read_text(encoding="utf-8")
    assert run("diff", project, "--report", report) == 2


def test_diff_takes_the_starter_from_the_command_line(tmp_path):
    assert run("diff", tmp_path, "--starter", "web-static", "--set", "title=Game") == 1


def test_list_names_every_starter_and_its_inputs(capsys):
    assert run("list") == 0
    out = capsys.readouterr().out
    assert all(name in out for name in NAMES)
    assert "web_port" in out and "api_port=8000" in out


def test_a_missing_root_is_refused_before_any_plan(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "exists", lambda self, **kwargs: False)
    assert run("apply", "web-static", tmp_path / "x", "--set", "title=Game", "--dry-run") == 2
    out, err = capsys.readouterr()
    assert "plan" not in out and "does not exist" in err


def test_the_folder_walk_stops_at_a_root(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "exists", lambda self, **kwargs: False)
    with pytest.raises(OSError, match="does not exist"):
        write._missing(tmp_path)


def missing_roots() -> list[str]:
    if sys.platform != "win32":
        return []
    letter = next(c for c in "QRSTUVWXYZ" if not Path(f"{c}:/").exists())
    return [f"{letter}:/game", f"{BS}{BS}localhost{BS}no-such-share-0000{BS}game"]


@pytest.mark.parametrize("target", missing_roots())
def test_a_missing_drive_or_share_is_an_error(target, capsys):
    assert run("apply", "web-static", target, "--set", "title=Game") == 2
    out, err = capsys.readouterr()
    assert not out and "does not exist" in err


@pytest.mark.parametrize(
    "change,shown",
    [
        (lambda data: data.rstrip(b"\n"), "\\ No newline at end of file"),
        (lambda data: data + b"\n", "\n+\n"),
        (lambda data: data.replace(b"\n", b"\r\n"), "has CRLF line ends"),
        (lambda data: data.replace(b"\n", b"\r", 1), "\\r"),
    ],
)
def test_the_report_shows_final_newline_and_line_ends(change, shown, tmp_path):
    project, report = tmp_path / "p", tmp_path / "patch.diff"
    assert run("apply", "web-static", project, "--set", "title=Game") == 0
    page = project / "site" / "styles.css"
    page.write_bytes(change(page.read_bytes()))
    run("diff", project, "--report", report)
    assert shown in report.read_text(encoding="utf-8")


def test_apply_names_the_plugin_settings_step(tmp_path, capsys):
    assert run("apply", "web-react", tmp_path, "--set", "name=game", "--set", "title=Game") == 0
    out = capsys.readouterr().out
    assert "templates/settings.json" in out and "permissions" in out
    assert "task docs:readmes" in out


def test_web_static_asks_for_no_folder_readme(tmp_path, capsys):
    assert run("apply", "web-static", tmp_path, "--set", "title=Game") == 0
    assert "docs:readmes" not in capsys.readouterr().out
