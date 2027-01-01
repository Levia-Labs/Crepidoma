"""Pages from the second review, in a real headless browser; no request leaves."""

import importlib.util
from dataclasses import replace
from pathlib import Path

import pytest
import store_portal_page as engine
import store_portal_session as session
from store_portal_config import Page, Settings, Stop


def beside(name):
    """A sibling test module: pytest's importlib mode does not put this folder on the path."""
    path = Path(__file__).with_name(f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"beside_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


first = beside("test_store_portal_browser")
browser, attempt, static, site = first.browser, first.attempt, first.static, first.site
KEPT, BUTTON, NEW, BASE, HOST, F = (
    first.KEPT,
    first.BUTTON,
    first.NEW,
    first.BASE,
    first.HOST,
    first.F,
)

CLICK = "onclick=\"console.log('CLICKED')\""
SAVE = f"<button type=button id=save {CLICK}>Save draft</button>"


def shadow(outer, inner=SAVE):
    """A button inside an open shadow root whose host sits inside `outer`."""
    markup = inner.replace("'", "\\'")
    return outer.format("<div id=host></div>") + (
        f"<script>host.attachShadow({{mode:'open'}}).innerHTML='{markup}'</script>"
    )


@pytest.mark.parametrize(
    ("html", "message"),
    [
        (shadow("<a href=#x>{}</a>"), "inside"),
        (shadow("<div role=button>{}</div>"), "inside"),
        (f"<label for=save>Publish</label>{SAVE}", "refused"),
        (
            f"<span id=other>Something else</span>{SAVE}"
            "<script>save.ariaLabelledByElements=[other]</script>",
            "disagrees",
        ),
        (f"<label id=save role=button {CLICK}>Save draft</label>", "label element"),
        (
            f"<button type=button id=save {CLICK}>Save draft"
            "<svg width=8 height=8><use href='#s'></use></svg></button>",
            "symbol",
        ),
        (f"<style>#save::after{{content:url(data:,x)}}</style>{SAVE}", "generated"),
        (f"<style>#save::before{{content:'a' / 'b'}}</style>{SAVE}", "generated"),
        (f"<style>#save::before{{content:counter(x)}}</style>{SAVE}", "generated"),
        (f"<div style='opacity:0'>{SAVE}</div>", "invisible"),
        (
            f"<button type=button id=save {CLICK}><span style='opacity:0'>Save draft</span>"
            "<span style='display:inline-block;width:9px;height:9px'></span></button>",
            "invisible",
        ),
    ],
)
def test_a_disguised_save_control_is_never_clicked(browser, html, message):
    stop, logged = attempt(browser, KEPT + html, NEW)
    assert message in stop and logged == []


def test_an_agreeing_label_element_is_allowed(browser):
    html = KEPT + "<label for=save>Save draft</label>" + BUTTON
    assert attempt(browser, html, NEW) == ("", [])


@pytest.mark.parametrize("saves", [True, False])
def test_by_hand_the_person_saves_and_the_reload_decides(browser, saves):
    page = site(browser, static(KEPT + BUTTON))
    config = Page("d", BASE, "#r", "", "", "", F)
    settings = Settings((HOST,), BASE, "#r", (config,), pause=0.2, timeout=6, save_wait=3)
    old = engine.read_all(page, settings, [config])

    def ask(_):
        if saves:
            page.locator("#save").click()  # the person's own click
        return lambda: True

    if saves:
        engine.apply(page, settings, config, old, NEW, ask)
        assert engine.read_all(page, settings, [config]) == NEW
    else:
        with pytest.raises(Stop, match="not saved"):
            engine.apply(page, settings, config, old, NEW, ask)


PROBE = """() => ({
  fetchLater: typeof window.fetchLater,
  sharedWorker: typeof window.SharedWorker,
  opened: window.open('about:blank') !== null,
})"""


@pytest.mark.parametrize("writing", [True, False])
def test_while_writing_the_browser_opens_nothing_and_defers_nothing(tmp_path, monkeypatch, writing):
    pytest.importorskip("playwright.sync_api", reason="playwright is not installed")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    settings = replace(Settings((HOST,), BASE, "#r", ()), timeout=6)
    try:
        opened = session.browser(settings, False, writing=writing)
        page = opened.__enter__()
    except Stop:
        pytest.skip("no browser installed for this playwright version")
    try:
        page.context.route("**/*", static(""))
        page.goto(BASE)
        seen = page.evaluate(PROBE)
    finally:
        opened.__exit__(None, None, None)
        session.remove()
    if writing:
        assert seen == {"fetchLater": "undefined", "sharedWorker": "undefined", "opened": False}
    else:
        assert seen["sharedWorker"] == "function" and seen["opened"] is True
