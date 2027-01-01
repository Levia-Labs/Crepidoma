"""The default way of saving: the person presses the portal's button, the tool only verifies."""

import importlib.util
import queue
import time
from dataclasses import replace
from pathlib import Path

import pytest
import store_portal_config as config
import store_portal_fill as fill
import store_portal_page as engine
import store_portal_session as session
from store_common import StoreError
from store_portal_config import Stop


def beside(name):
    """A sibling test module: pytest's importlib mode does not put this folder on the path."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"beside_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fake = beside("test_store_portal_page")
Fake, PAGE, OLD, written = fake.Fake, fake.PAGE, fake.OLD, fake.written
cli = beside("test_store_portal_cli")
person, game, fake_browser = cli.person, cli.game, cli.fake_browser
toml = beside("test_store_portal_config")

BY_HAND = replace(fake.SETTINGS, auto_save=False, save_wait=5)
UNSAVED = replace(PAGE, save="", save_label="")


def presses_save(page):
    """A person who presses the portal's button and then answers the terminal."""

    def ask(_):
        page.save()
        return lambda: True

    return ask


def test_by_hand_the_tool_clicks_nothing_and_verifies():
    page = Fake()
    engine.apply(page, BY_HAND, UNSAVED, OLD, {"summary": "new"}, presses_save(page))
    assert written(page) == [("fill", "#summary")]
    assert page.stored == {"#summary": "new", "#description": "same"}
    assert page.log[-1] == ("goto", fake.URL)


def test_by_hand_without_a_save_is_reported_after_the_limit():
    page = Fake()
    waits = []
    page.wait_for_timeout = waits.append
    with pytest.raises(Stop, match="not saved"):
        engine.apply(page, BY_HAND, UNSAVED, OLD, {"summary": "new"}, lambda _: lambda: False)
    assert waits.count(1000) >= BY_HAND.save_wait
    assert written(page) == [("fill", "#summary")]


def test_by_hand_without_a_person_types_nothing():
    page = Fake()
    with pytest.raises(Stop, match="person"):
        engine.apply(page, BY_HAND, UNSAVED, OLD, {"summary": "new"})
    assert written(page) == []


def test_auto_save_is_off_by_default_and_needs_no_button_until_on(tmp_path):
    bare = toml.TOML.replace('save = "#save"\n', "").replace('save_label = "Save draft"\n', "")
    settings = config.load(toml.project(tmp_path, bare))
    assert settings.auto_save is False and settings.save_wait >= 60
    on = bare.replace("enabled = true", "enabled = true\nauto_save = true")
    with pytest.raises(StoreError, match="save"):
        config.load(toml.project(tmp_path, on, "Other"))


@pytest.mark.parametrize("line", ['auto_save = "yes"', "headed = 1", "save_wait_seconds = 0"])
def test_wrong_types_are_refused(tmp_path, line):
    text = toml.TOML.replace("enabled = true", f"enabled = true\n{line}")
    with pytest.raises(StoreError, match=line.split()[0]):
        config.load(toml.project(tmp_path, text))


def test_fill_by_hand_opens_a_visible_browser_and_asks(tmp_path, monkeypatch, capsys):
    game(tmp_path, monkeypatch)
    page = Fake()
    opened = fake_browser(monkeypatch, page)
    monkeypatch.setenv("CONFIRM", "yes")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(fill, "waiter", lambda settings: presses_save(page))
    assert fill.main([]) == 0
    assert opened == [(True, True)]
    assert page.stored["#summary"] == "new"
    assert not [entry for entry in page.log if entry[0] == "click"]


def test_fill_by_hand_is_refused_without_a_visible_browser(tmp_path, monkeypatch, capsys):
    root = game(tmp_path, monkeypatch)
    text = (root / "crepidoma.toml").read_text(encoding="utf-8")
    hidden = text.replace("enabled = true", "enabled = true\nheaded = false")
    (root / "crepidoma.toml").write_text(hidden, encoding="utf-8")
    opened = fake_browser(monkeypatch, None)
    monkeypatch.setenv("CONFIRM", "yes")
    assert fill.main([]) == 3
    assert "visible browser" in capsys.readouterr().err
    assert opened == []


@pytest.mark.parametrize(
    ("platform", "env", "seen"),
    [
        ("linux", {}, False),
        ("linux", {"DISPLAY": ":0"}, True),
        ("linux", {"WAYLAND_DISPLAY": "w"}, True),
        ("win32", {}, True),
        ("darwin", {}, True),
    ],
)
def test_a_screen_is_needed_on_linux(platform, env, seen):
    assert session.has_screen(env, platform) is seen


def test_the_terminal_answer_ends_the_wait(capsys):
    keys = queue.Queue()
    done = fill.waiter(BY_HAND, keys.get)(UNSAVED)
    assert not done()
    keys.put("\n")
    for _ in range(200):
        if done():
            break
        time.sleep(0.01)
    assert done()
    out = capsys.readouterr().out
    assert "yourself" in out and "Enter" in out
    keys.put("")
