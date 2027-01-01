"""The engine in a real headless browser against local fake pages; no request leaves."""

from urllib.parse import parse_qs

import pytest
import store_portal_barrier as barrier
import store_portal_page as engine
import store_portal_save as save
from store_portal_config import Page, Settings, Stop

HOST = "portal.example.com"
DRAFTS = "/d"  # the portal's page folder, a URL path
BASE = f"https://{HOST}{DRAFTS}"
F = {"t": "#t"}
# A kept field: the fake server of a page with no address of its own is localStorage.
KEPT = "<input id=t value=old><script>t.value=localStorage.v||'old'</script>"
STORE = "localStorage.v=t.value"
BUTTON = f'<button type=button id=save onclick="{STORE}">Save draft</button>'


@pytest.fixture
def browser():
    sync_api = pytest.importorskip("playwright.sync_api", reason="playwright is not installed")
    with sync_api.sync_playwright() as runner:
        try:
            started = runner.chromium.launch(args=["--host-resolver-rules=MAP * ~NOTFOUND"])
        except sync_api.Error:
            pytest.skip("no browser installed for this playwright version")
        yield started
        started.close()


def site(browser, answer, writing=True):
    """A page whose context is served by answer, with the barrier in front of it."""
    context = browser.new_context(service_workers="block")
    context.route("**/*", answer)
    page = context.new_page()
    barrier.install(page, (HOST,), writing)
    return page


def static(html):
    def answer(route):
        body = "<!doctype html><meta charset=utf-8><div id=r>ok</div>" + html
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

    return answer


def attempt(browser, html, new, url=BASE):
    """Read, then fill: the stop message ("" when verified) and what the page logged."""
    page = site(browser, static(html))
    logged = []
    page.on("console", lambda message: logged.append(message.text))
    config = Page("d", url, "#r", "#save", "Save draft", "", F)
    settings = Settings((HOST,), url, "#r", (config,), pause=0.2, timeout=6, auto_save=True)
    try:
        engine.apply(page, settings, config, engine.read_all(page, settings, [config]), new)
    except Stop as stop:
        return str(stop), logged
    return "", logged


NEW = {"t": "new"}


@pytest.mark.parametrize("url", [BASE, BASE + "#/details"])
def test_a_save_that_does_nothing_is_not_saved(browser, url):
    html = "<input id=t value=old><button type=button id=save>Save draft</button>"
    assert "not saved" in attempt(browser, html, NEW, url)[0]


@pytest.mark.parametrize("url", [BASE, BASE + "#/details"])
def test_a_save_that_keeps_the_text_is_verified(browser, url):
    assert attempt(browser, KEPT + BUTTON, NEW, url) == ("", [])


ICON = "<svg aria-hidden=true width=8 height=8></svg>"


def test_a_decorative_icon_is_allowed(browser):
    html = KEPT + BUTTON.replace(">Save draft", f">{ICON}<span>Save draft</span>")
    assert attempt(browser, html, NEW)[0] == ""


@pytest.mark.parametrize(
    ("button", "message"),
    [
        (
            "<button type=button id=save value='Save draft' onclick=\"console.log('PUBLISH')\">"
            "Ver\u00f6ffentlichen</button>",
            "refused",
        ),
        (
            "<button type=button id=save aria-label='Save draft' "
            "onclick=\"console.log('PUBLISH')\">\u041e\u0442\u043f\u0440\u0430\u0432\u0438\u0442\u044c"
            "</button>",
            "refused",
        ),
        (
            "<div id=save role=button aria-label='Save draft' style='width:100px;height:40px'>"
            "<span role=button aria-label=Publish onclick=\"console.log('NESTED PUBLISH')\" "
            "style='display:block;width:100px;height:40px'></span></div>",
            "holds",
        ),
        (
            "<button type=button id=save onclick=\"console.log('PUBLISH')\">Save draft"
            "<svg width=8 height=8><title>more</title></svg></button>",
            "holds",
        ),
        (
            "<style>#save::after{content:' and send'}</style>"
            "<button type=button id=save onclick=\"console.log('PUBLISH')\">Save draft</button>",
            "style",
        ),
        (
            "<button type=button id=save onclick=\"console.log('CLICKED')\">Save draft</button>"
            "<div style='position:fixed;inset:0'></div>",
            "covered",
        ),
    ],
)
def test_a_deceptive_save_control_is_never_clicked(browser, button, message):
    stop, logged = attempt(browser, KEPT + button, NEW)
    assert message in stop and logged == []


FORM = "<form onsubmit=\"console.log('FORM SUBMITTED');return false\">"


def test_a_line_break_never_submits_a_form(browser):
    html = FORM + "<input id=t value=old><button>Publish</button></form>" + BUTTON
    stop, logged = attempt(browser, html, {"t": "a\nb"})
    assert "line break" in stop and logged == []


def test_a_submit_button_of_a_form_is_never_clicked(browser):
    html = FORM + "<input id=t value=old><button id=save>Save draft</button></form>"
    stop, logged = attempt(browser, html, NEW)
    assert "form" in stop and logged == []


def test_label_that_changes_after_typing_is_not_clicked(browser):
    html = KEPT + (
        "<button type=button id=save onclick=\"console.log('CLICKED')\">Save draft</button>"
        "<div id=o style='position:fixed;inset:0;display:none'></div>"
        "<script>t.addEventListener('input',()=>{o.style.display='block';"
        "setTimeout(()=>{save.innerText='Publish';o.remove()},1500)})</script>"
    )
    stop, logged = attempt(browser, html, NEW)
    assert stop and logged == []


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("fetch('https://other.example.com/x',{method:'POST',body:'a'})", "not configured"),
        (f"fetch('{DRAFTS}/publish',{{method:'POST',body:'a'}})", "publish"),
        ("location.href='https://other.example.com/'", "not configured"),
        ("window.open('https://other.example.com/')", "not configured"),
    ],
)
def test_the_barrier_stops_what_the_page_sends(browser, script, message):
    button = f'<button type=button id=save onclick="{STORE};{script}">Save draft</button>'
    stop, _ = attempt(browser, KEPT + button, NEW)
    assert "blocked" in stop and message in stop


def test_read_fill_save_and_read_back_over_a_server(browser):
    stored = {"summary": "old", "description": "same"}
    requests = []
    html = """<!doctype html><meta charset=utf-8><div id=r>ok</div>
<form><input name=summary value="{summary}">
<textarea id=description>{description}</textarea>
<button type=button id=save onclick="fetch('{DRAFTS}/save',{{method:'POST',body:new URLSearchParams(
{{summary:document.querySelector('[name=summary]').value,description:description.value}})}})"
>Save draft</button><button id=send formaction={DRAFTS}/submit>Submit for review</button></form>"""

    def answer(route):
        request = route.request
        requests.append((request.method, request.url))
        if request.method == "POST":
            sent = parse_qs(request.post_data)
            stored.update({k: v[0].replace("\r\n", "\n") for k, v in sent.items()})
            route.fulfill(status=200, body="ok")
        else:
            route.fulfill(content_type="text/html; charset=utf-8", body=html.format(**stored))

    page = site(browser, answer)
    fields = {"summary": "input[name=summary]", "description": "#description"}
    config = Page("d", BASE, "#r", "#save", "Save draft", "", fields)
    settings = Settings((HOST,), BASE, "#r", (config,), pause=1, auto_save=True)
    old = engine.read_all(page, settings, [config])
    assert old == {"summary": "old", "description": "same"}
    new = {"summary": "new \u00e9", "description": "a\n\nb"}
    engine.apply(page, settings, config, old, new)
    assert stored == new
    with pytest.raises(Stop, match="refused"):
        save.click(page, config, "#send")
    assert all("submit" not in url for _, url in requests)
