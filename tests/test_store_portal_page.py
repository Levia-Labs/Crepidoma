"""store_portal_page on fake page objects: layout stops, verified writes, the one click."""

import json
import re
from pathlib import Path

import pytest
import store_portal_page as engine
import store_portal_save as save
from store_portal_config import Page, Settings, Stop

HOST = "portal.example.com"
URL = f"https://{HOST}/drafts/000000/details"
PAGE = Page(
    name="details",
    url=URL,
    ready="#details",
    save="#save",
    save_label="Save draft",
    saved="",
    fields={"summary": "#summary", "description": "#description"},
)
SETTINGS = Settings(
    hosts=(HOST,), login_url=URL, signed_in="#details", pages=(PAGE,), pause=1, auto_save=True
)


class Element:
    def __init__(self, tag="input", type="text", value="", text="", **about):
        self.tag, self.type, self.value, self.text = tag, type, value, text
        self.about = about
        self.visible = True


class Locator:
    def __init__(self, page, selector, index=None):
        self.page, self.selector, self.index = page, selector, index

    def found(self):
        found = self.page.elements.get(self.selector, [])
        return found if self.index is None else found[self.index : self.index + 1]

    def one(self):
        [element] = self.found()
        return element

    def count(self):
        return len(self.found())

    def nth(self, index):
        return Locator(self.page, self.selector, index)

    @property
    def first(self):
        return self.nth(0)

    def is_visible(self):
        return bool(self.found()) and self.one().visible

    def wait_for(self, **_):
        if not self.is_visible():
            raise TimeoutError(self.selector)

    def evaluate(self, script, expected=None):
        element = self.one()
        about = {"tag": element.tag, "type": element.type, "text": element.text}
        about = {"rich": False, "locked": False, "value": element.value, **about, **element.about}
        if script != save.LOOK:
            return about
        seen = json.dumps(about)
        if expected is None:
            element.text = element.about.get("becomes", element.text)
        elif seen != expected:
            return "changed"
        else:
            self.page.log.append(("click", self.selector))
            self.page.save()
        return seen

    def input_value(self):
        return self.one().value

    def inner_text(self):
        return self.one().text

    def fill(self, text):
        self.page.log.append(("fill", self.selector))
        element = self.one()
        element.value = element.text = self.page.typed(text)


class Fake:
    """A site with one draft: goto renders the stored texts, the save button stores them."""

    def __init__(self, summary="old", description="same"):
        self.stored = {"#summary": summary, "#description": description}
        self.log, self.url, self.status = [], "about:blank", 200
        self.typed = lambda text: text
        self.keep = True
        self.redirect = None
        self.change = lambda elements: None

    def goto(self, url, **_):
        if url == "about:blank":
            self.url = url
            return None
        self.log.append(("goto", url))
        was, self.url = self.url, self.redirect or url
        if "#" in url and was.split("#")[0] == url.split("#")[0]:
            return None  # a browser does not reload for a change of the fragment
        self.elements = {
            "#details": [Element(tag="div")],
            "#summary": [Element(value=self.stored["#summary"])],
            "#description": [Element(tag="textarea", type="", value=self.stored["#description"])],
            "#save": [Element(tag="button", type="submit", text="Save draft")],
        }
        self.change(self.elements)
        return type("Response", (), {"status": self.status})()

    def save(self):
        if self.keep:
            self.stored = {key: self.elements[key][0].value for key in self.stored}

    def locator(self, selector):
        return Locator(self, selector)

    def wait_for_timeout(self, _):
        pass

    def wait_for_load_state(self, *_, **__):
        pass


def written(page):
    return [entry for entry in page.log if entry[0] in ("fill", "click")]


def test_read_all_returns_every_field():
    assert engine.read_all(Fake(), SETTINGS, SETTINGS.pages) == {
        "summary": "old",
        "description": "same",
    }


def test_apply_fills_only_differences_saves_and_reads_back():
    page = Fake()
    old = engine.read_all(page, SETTINGS, SETTINGS.pages)
    engine.apply(page, SETTINGS, PAGE, old, {"summary": "new"})
    assert written(page) == [("fill", "#summary"), ("click", "#save")]
    assert page.stored == {"#summary": "new", "#description": "same"}
    assert page.log[-1] == ("goto", URL)


OLD = {"summary": "old", "description": "same"}


def gone(selector):
    return lambda elements: elements.pop(selector)


def doubled(selector):
    return lambda elements: elements[selector].append(elements[selector][0])


def put(selector, element):
    return lambda elements: elements.__setitem__(selector, [element])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (gone("#details"), "layout"),
        (gone("#summary"), "missing"),
        (gone("#save"), "missing"),
        (doubled("#summary"), "2 "),
        (doubled("#save"), "2 "),
        (put("#summary", Element(type="password")), "sign-in|text field"),
        (put("#summary", Element(type="checkbox")), "text field"),
        (put("#summary", Element(tag="button", type="")), "text field"),
        (put("#summary", Element(locked=True)), "read-only"),
        (put("#save", Element(tag="button", text="Submit")), "refused"),
        (put("#save", Element(tag="button", text="Save draft", formaction="/publish")), "refused"),
        (put("#save", Element(tag="button", text="Save draft", id="acceptAll")), "refused"),
        (put("#save", Element(tag="button", text="Send")), "label"),
        (put("#save", Element(tag="div", text="Save draft")), "button"),
        (put("input[type=password]", Element(type="password")), "sign-in"),
        (put(engine.CAPTCHA, Element(tag="div")), "captcha"),
    ],
)
def test_unexpected_page_stops_before_anything_is_written(change, message):
    page = Fake()
    page.change = change
    with pytest.raises(Stop, match=message):
        engine.apply(page, SETTINGS, PAGE, OLD, {"summary": "new"})
    assert written(page) == []


@pytest.mark.parametrize(
    "url",
    [
        "https://login.example.com/drafts/000000/details",
        f"http://{HOST}/drafts/000000/details",
        f"https://{HOST}/drafts?next=000000",
        f"https://{HOST}/drafts/000001/details",
    ],
)
def test_redirect_stops_without_echoing_the_address(url):
    page = Fake()
    page.redirect = url + "#token=abc123"
    with pytest.raises(Stop, match="redirected") as caught:
        engine.read_all(page, SETTINGS, SETTINGS.pages)
    assert "abc123" not in str(caught.value) and "example.com" not in str(caught.value)


def test_error_status_stops_without_retrying():
    page = Fake()
    page.status = 429
    with pytest.raises(Stop, match="429"):
        engine.read_all(page, SETTINGS, SETTINGS.pages)
    assert page.log == [("goto", URL)]


def test_draft_changed_since_compared_writes_nothing():
    page = Fake(summary="edited meanwhile")
    with pytest.raises(Stop, match="changed"):
        engine.apply(page, SETTINGS, PAGE, OLD, {"summary": "new"})
    assert written(page) == []


def test_text_not_held_by_the_field_is_not_saved():
    page = Fake()
    page.typed = lambda text: text[:2]
    with pytest.raises(Stop, match="not saved"):
        engine.apply(page, SETTINGS, PAGE, OLD, {"summary": "new"})
    assert ("click", "#save") not in page.log


def test_save_that_does_not_persist_is_reported():
    page = Fake()
    page.keep = False
    with pytest.raises(Stop, match="summary"):
        engine.apply(page, SETTINGS, PAGE, OLD, {"summary": "new"})


@pytest.mark.parametrize("selector", ["#submit", "#summary", "button.other", ""])
def test_click_refuses_every_control_but_save(selector):
    page = Fake()
    page.goto(URL)
    page.elements[selector] = [Element(tag="button", text="Save draft")]
    with pytest.raises(Stop, match="refused"):
        save.click(page, PAGE, selector)
    assert written(page) == []


def test_only_one_click_and_no_key_presses_in_the_tools():
    tools = Path(__file__).resolve().parents[1] / "tools"
    source = "".join(p.read_text(encoding="utf-8") for p in tools.glob("store_portal*.py"))
    assert len(re.findall(r"\.(?:click|dblclick|tap)\(", source)) == 1
    acts = "press|check|select_option|dispatch_event|set_input_files"
    assert not re.search(rf"\.(?:{acts})\(", source)
