"""store_portal_save and the findings of the security review, on fake page objects."""

import importlib.util
import re
from dataclasses import replace
from pathlib import Path

import pytest
import store_portal_page as engine
import store_portal_save as save
from store_portal_config import Stop


def beside(name):
    """A sibling test module: pytest's importlib mode does not put this folder on the path."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"beside_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fake = beside("test_store_portal_page")
Element, Fake, PAGE, SETTINGS, URL = fake.Element, fake.Fake, fake.PAGE, fake.SETTINGS, fake.URL
OLD, written = fake.OLD, fake.written


def button(tag="button", text="Save draft", **about):
    page = Fake()
    page.change = fake.put("#save", Element(tag=tag, text=text, **about))
    page.goto(URL)
    return page


@pytest.mark.parametrize(
    ("about", "message"),
    [
        ({"text": "Other", "label": "Save draft"}, "label"),
        ({"label": "Other"}, "disagrees"),
        ({"labelledby": "Other"}, "disagrees"),
        ({"tag": "input", "type": "button", "text": "", "title": "Other"}, "label"),
        ({"text": "Ver\u00f6ffentlichen", "value": "Save draft"}, "refused"),
        ({"text": "\u041e\u0442\u043f\u0440\u0430\u0432\u0438\u0442\u044c"}, "refused"),
        ({"all": "Save draft and publish"}, "refused"),
        ({"submits": True}, "form"),
        ({"inside": True}, "holds"),
        ({"outside": True}, "inside"),
        ({"covered": True}, "covered"),
        ({"styled": "more"}, "style"),
        ({"tag": "label", "role": "button"}, "label element"),
        ({"labels": "Publish"}, "refused"),
        ({"labels": "Other"}, "disagrees"),
        ({"symbols": True}, "symbol"),
        ({"opaque": True}, "generated"),
        ({"invisible": True}, "invisible"),
    ],
)
def test_a_deceptive_control_is_not_clicked(about, message):
    page = button(**about)
    with pytest.raises(Stop, match=message):
        save.click(page, PAGE, "#save")
    assert written(page) == []


@pytest.mark.parametrize(
    "about",
    [
        {"text": "", "label": "Save draft"},
        {"tag": "input", "type": "submit"},
        {"tag": "div", "text": " Save  DRAFT ", "role": "button"},
    ],
)
def test_the_configured_label_is_accepted(about):
    page = button(**about)
    save.click(page, PAGE, "#save")
    assert written(page) == [("click", "#save")]


def test_a_word_of_the_project_is_refused_at_the_click():
    page = button(id="lanzar")
    with pytest.raises(Stop, match="lanzar"):
        save.click(page, PAGE, "#save", ("lanzar",))
    assert written(page) == []


def test_button_that_changes_between_check_and_click_is_not_clicked():
    page = button(becomes="Publish")
    with pytest.raises(Stop, match="changed"):
        save.click(page, PAGE, "#save")
    assert written(page) == []


def test_fragment_address_is_reloaded_so_a_dead_save_is_seen():
    config = replace(PAGE, url=URL + "#/details")
    page = Fake()
    page.keep = False
    old = engine.read_all(page, SETTINGS, [config])
    with pytest.raises(Stop, match="not saved"):
        engine.apply(page, SETTINGS, config, old, {"summary": "new"})


def test_line_break_for_a_single_line_field_stops_before_typing():
    page = Fake()
    with pytest.raises(Stop, match="line break"):
        engine.apply(page, SETTINGS, PAGE, OLD, {"summary": "a\nb"})
    with pytest.raises(Stop, match="line break"):
        engine.read_all(page, SETTINGS, SETTINGS.pages, {"summary": "a\nb"})
    assert written(page) == []


def test_a_blocked_request_stops_the_run():
    page = Fake()
    page.portal_blocked = ["blocked a POST request to a host that is not configured"]
    with pytest.raises(Stop, match="blocked a POST"):
        engine.read_all(page, SETTINGS, SETTINGS.pages)


def test_no_tool_submits_a_form_or_presses_enter():
    tools = Path(__file__).resolve().parents[1] / "tools"
    source = "".join(p.read_text(encoding="utf-8") for p in tools.glob("store_portal*.py"))
    assert not re.search(r"requestSubmit|\.submit\(|['\"]Enter['\"]", source)
