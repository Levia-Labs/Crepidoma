"""store_portal tools: gates, state folder, logout, diff, task preconditions and deny rules."""

import contextlib
import importlib.util
import json
import os
import stat
from pathlib import Path

import pytest
import store_portal
import store_portal_browse as browse
import store_portal_fill as fill
import store_portal_session as session

ROOT = Path(__file__).resolve().parents[1]


def beside(name):
    """A sibling test module: pytest's importlib mode does not put this folder on the path."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"beside_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


project = beside("test_store_portal_config").project
Fake = beside("test_store_portal_page").Fake


@pytest.fixture(autouse=True)
def person(tmp_path, monkeypatch):
    """A person's shell with its own state folder; never the real one."""
    monkeypatch.delenv("CLAUDECODE", raising=False)
    monkeypatch.delenv("CONFIRM", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state home"))


def game(tmp_path, monkeypatch, summary="new", auto=False):
    root = project(tmp_path)
    if auto:
        path = root / "crepidoma.toml"
        text = path.read_text(encoding="utf-8")
        on = text.replace("enabled = true", "enabled = true\nauto_save = true")
        path.write_text(on, encoding="utf-8")
    (root / "store").mkdir()
    (root / "store" / "listing.toml").write_text(
        f'[fields]\nsummary = "{summary}"\n', encoding="utf-8"
    )
    monkeypatch.chdir(root)
    return root


def fake_browser(monkeypatch, page):
    opened = []

    @contextlib.contextmanager
    def browser(settings, headed, writing=None):
        opened.append((headed, writing))
        yield page

    monkeypatch.setattr(session, "browser", browser)
    return opened


def test_profile_is_private_and_logout_removes_it(tmp_path, capsys):
    folder = session.profile()
    assert folder.is_dir()
    assert tmp_path / "state home" in folder.parents
    if os.name != "nt":
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE(folder.parent.stat().st_mode) == 0o700
    (folder / "Cookies").write_text("x", encoding="utf-8")
    assert store_portal.main(["logout"]) == 0
    assert not folder.exists()
    assert store_portal.main(["logout"]) == 0
    assert "no saved sign-in" in capsys.readouterr().out


def test_profile_is_refused_inside_a_repository(tmp_path, monkeypatch):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "repo" / "state"))
    with pytest.raises(session.Stop, match="repository"):
        session.profile()
    assert not (tmp_path / "repo" / "state").exists()


def test_logout_leaves_a_folder_it_did_not_create(capsys):
    folder = session.state_dir()
    folder.mkdir(parents=True)
    (folder / "keep").write_text("x", encoding="utf-8")
    assert store_portal.main(["logout"]) == 1
    assert (folder / "keep").exists()


@pytest.mark.parametrize(
    ("tool", "argv"),
    [(browse, ["login"]), (browse, ["read"]), (fill, []), (store_portal, ["diff"])],
)
def test_every_tool_but_logout_is_off_by_default(tmp_path, monkeypatch, capsys, tool, argv):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CONFIRM", "yes")
    opened = fake_browser(monkeypatch, None)
    assert tool.main(argv) == 2
    assert "enabled = true" in capsys.readouterr().err
    assert opened == []


@pytest.mark.parametrize(("tool", "argv"), [(browse, ["login"]), (browse, ["read"]), (fill, [])])
def test_browser_tools_refuse_an_agent_session(tmp_path, monkeypatch, capsys, tool, argv):
    game(tmp_path, monkeypatch)
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CONFIRM", "yes")
    opened = fake_browser(monkeypatch, None)
    assert tool.main(argv) == 3
    assert opened == []


@pytest.mark.parametrize("value", [None, "no", "YES", "1"])
def test_fill_needs_confirm_yes(tmp_path, monkeypatch, capsys, value):
    game(tmp_path, monkeypatch)
    if value:
        monkeypatch.setenv("CONFIRM", value)
    opened = fake_browser(monkeypatch, None)
    assert fill.main([]) == 3
    assert opened == []


def test_read_then_diff(tmp_path, monkeypatch, capsys):
    root = game(tmp_path, monkeypatch)
    opened = fake_browser(monkeypatch, Fake())
    assert browse.main(["read"]) == 0
    assert opened == [(False, False)]
    saved = json.loads((root / "store" / "draft.json").read_text(encoding="utf-8"))
    assert saved["fields"] == {"summary": "old", "description": "same"}
    capsys.readouterr()
    assert store_portal.main(["diff"]) == 1
    out = capsys.readouterr().out
    assert "-old" in out and "+new" in out


def test_read_never_overwrites_the_listing(tmp_path, monkeypatch, capsys):
    root = game(tmp_path, monkeypatch)
    opened = fake_browser(monkeypatch, Fake())
    assert browse.main(["read", "--out", "store/listing.toml"]) == 2
    assert opened == []
    assert "new" in (root / "store" / "listing.toml").read_text(encoding="utf-8")


def test_fill_shows_the_diff_before_writing_and_verifies(tmp_path, monkeypatch, capsys):
    game(tmp_path, monkeypatch, auto=True)
    page = Fake()
    seen = []
    page.typed = lambda text: seen.append(capsys.readouterr().out) or text
    fake_browser(monkeypatch, page)
    monkeypatch.setenv("CONFIRM", "yes")
    assert fill.main([]) == 0
    assert "-old" in seen[0] and "+new" in seen[0]
    assert page.stored["#summary"] == "new"
    assert "verified" in capsys.readouterr().out


def test_fill_without_differences_writes_nothing(tmp_path, monkeypatch, capsys):
    game(tmp_path, monkeypatch, summary="old", auto=True)
    page = Fake()
    fake_browser(monkeypatch, page)
    monkeypatch.setenv("CONFIRM", "yes")
    assert fill.main([]) == 0
    assert not [entry for entry in page.log if entry[0] != "goto"]


def test_login_waits_for_the_person_and_types_nothing(tmp_path, monkeypatch, capsys):
    game(tmp_path, monkeypatch)
    page = Fake()
    page.change = lambda elements: elements.__setitem__("#drafts", elements["#details"])
    opened = fake_browser(monkeypatch, page)
    assert browse.main(["login"]) == 0
    assert opened == [(True, None)]
    assert page.log == [("goto", "https://portal.example.com/drafts")]


def test_errors_do_not_name_the_home_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    def broken():
        raise OSError(f"cannot remove {tmp_path / 'x'}")

    monkeypatch.setattr(session, "remove", broken)
    assert store_portal.main(["logout"]) == 1
    assert str(tmp_path) not in capsys.readouterr().err


def test_taskfile_gates_fill_and_settings_deny_agents():
    text = (ROOT / "taskfiles" / "store" / "Taskfile.yml").read_text(encoding="utf-8")
    for name in ("login", "read", "diff", "fill", "logout"):
        assert f"\n  portal:{name}:\n" in text
    block = text.split("\n  portal:fill:\n", 1)[1].split("\n\n", 1)[0]
    gate = """preconditions:\n      - sh: '{{if eq .CONFIRM "yes"}}true{{else}}false{{end}}'"""
    assert gate in block
    settings = json.loads((ROOT / "templates" / "settings.json").read_text(encoding="utf-8"))
    deny = settings["permissions"]["deny"]
    for name in ("login", "read", "fill"):
        assert f"Bash(task store:portal:{name}*)" in deny
        assert f"Bash(task * store:portal:{name}*)" in deny


def test_logout_that_cannot_finish_can_be_run_again(monkeypatch, capsys):
    folder = session.profile()
    (folder / "Cookies").write_text("x", encoding="utf-8")
    real = session.shutil.rmtree

    def held(path, *args, **kwargs):
        # Removes what comes before the profile, then meets a held file, as rmtree would.
        if Path(path).name != "profile":
            (Path(path) / session.MARKER).unlink()
        raise PermissionError("held")

    monkeypatch.setattr(session.shutil, "rmtree", held)
    assert store_portal.main(["logout"]) == 1
    monkeypatch.setattr(session.shutil, "rmtree", real)
    assert store_portal.main(["logout"]) == 0
    assert not folder.exists()
