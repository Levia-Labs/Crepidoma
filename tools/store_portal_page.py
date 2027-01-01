"""The store:portal engine on a browser page: check the layout, read, fill, save, read back.

Usage: from store_portal_page import apply, read_all, wait_for_person

It navigates only to configured addresses, loads one page at a time with a pause and never
retries. Every read is of a freshly loaded page, so a save is judged by what the site kept.
"""

import contextlib

from store_common import StoreError
from store_portal_barrier import check_blocked
from store_portal_config import (
    Page,
    Settings,
    Stop,
    address_matches,
    check_address,
    normalised,
)
from store_portal_save import click, one, save_button

SIGN_IN = "input[type=password]"
# The marks reCAPTCHA, hCaptcha and Cloudflare Turnstile document for their widgets.
CAPTCHA = (
    'iframe[src*="captcha"], iframe[src*="challenges.cloudflare.com"], .g-recaptcha, .h-captcha'
)
ABOUT = """e => ({
  tag: e.localName,
  type: (e.getAttribute('type') || '').toLowerCase(),
  rich: e.isContentEditable,
  locked: !!(e.disabled || e.readOnly),
})"""
TEXT_INPUTS = ("", "text", "url", "search", "email")


def visible(page, selector: str) -> bool:
    found = page.locator(selector)
    return any(found.nth(index).is_visible() for index in range(found.count()))


def pause(page, settings: Settings) -> None:
    page.wait_for_timeout(settings.pause * 1000)


def settle(page, settings: Settings) -> None:
    # A page that never goes idle is judged by its controls instead.
    with contextlib.suppress(Exception):
        page.wait_for_load_state("networkidle", timeout=settings.timeout * 1000)
    pause(page, settings)


def check_place(page, config: Page) -> None:
    """Stop unless the browser is still on the configured page and nothing stands in the way."""
    check_blocked(page)
    if visible(page, SIGN_IN):
        raise Stop("sign-in page; run task store:portal:login")
    if visible(page, CAPTCHA):
        raise Stop("the site shows a captcha; the tool never answers one")
    if not address_matches(page.url, config.url):
        raise Stop(f"page {config.name}: redirected away from the configured address")


def open_page(page, settings: Settings, config: Page) -> None:
    """Load the page anew: from a blank one, as a change of #fragment alone reloads nothing."""
    try:
        page.goto("about:blank")
        response = page.goto(config.url, wait_until="domcontentloaded")
    except Exception:
        check_blocked(page)
        raise
    if response is not None and response.status >= 400:
        raise Stop(f"page {config.name}: the site answered {response.status}; not retrying")
    settle(page, settings)
    check_place(page, config)
    try:
        page.locator(config.ready).first.wait_for(timeout=settings.timeout * 1000)
    except Exception as error:
        raise Stop(f"page {config.name}: unexpected layout, the ready element is absent") from error
    check_place(page, config)
    one(page, config.ready, f"page {config.name}: unexpected layout, ready element")


def layout(page, config: Page, words: tuple[str, ...] = (), button: bool = True) -> dict:
    """Every field, and the save button if the tool is to click it, each present once."""
    controls = {}
    for name, selector in config.fields.items():
        field = one(page, selector, f"page {config.name}: field {name}")
        about = field.evaluate(ABOUT)
        if about["tag"] == "textarea":
            kind = "lines"
        elif about["tag"] == "input" and about["type"] in TEXT_INPUTS:
            kind = "line"
        elif about["rich"]:
            kind = "rich"
        else:
            raise Stop(f"page {config.name}: field {name} is not a text field")
        if about["locked"]:
            raise Stop(f"page {config.name}: field {name} is read-only")
        controls[name] = (field, kind)
    if button:
        save_button(page, config, words)
    return controls


def read(controls: dict) -> dict[str, str]:
    return {
        name: normalised(field.inner_text() if kind == "rich" else field.input_value())
        for name, (field, kind) in controls.items()
    }


def _refuse_breaks(controls: dict, new: dict) -> None:
    """A line break typed into a one-line field is an Enter key, which can send a form."""
    for name, (_, kind) in controls.items():
        if kind == "line" and "\n" in new.get(name, ""):
            raise Stop(f"field {name} is one line; its text has a line break; nothing typed")


def read_page(page, settings: Settings, config: Page, wanted: dict | None = None) -> dict[str, str]:
    open_page(page, settings, config)
    controls = layout(page, config, settings.refused, settings.auto_save)
    _refuse_breaks(controls, wanted or {})
    texts = read(controls)
    check_blocked(page)
    return texts


def read_all(page, settings: Settings, pages, wanted: dict | None = None) -> dict[str, str]:
    """The texts of the pages; wanted texts no field can take stop before anything is typed."""
    texts: dict[str, str] = {}
    for config in pages:
        texts |= read_page(page, settings, config, wanted)
    return texts


def _unequal(found: dict, wanted: dict) -> str:
    return ", ".join(name for name in wanted if found.get(name) != wanted[name])


def _click_save(page, settings: Settings, config: Page) -> None:
    click(page, config, config.save, settings.refused)
    if config.saved:
        try:
            page.locator(config.saved).first.wait_for(timeout=settings.timeout * 1000)
        except Exception as error:
            check_blocked(page)
            raise Stop(f"page {config.name}: no sign of a save; check it in the browser") from error


def _wait_for_hand(page, settings: Settings, answered) -> None:
    """Until the person says they saved, or the limit; the reload then shows what was kept."""
    for _ in range(settings.save_wait):
        if answered():
            return
        page.wait_for_timeout(1000)
        check_blocked(page)


def apply(page, settings: Settings, config: Page, old: dict, new: dict, ask=None) -> None:
    """Type the new texts into one page, have the draft saved and read it back.

    old holds the texts the diff was made from; new only the fields to change. With auto_save
    the tool clicks the save button; else ask(config) asks the person to, and returns what
    tells whether they have answered.
    """
    if not (settings.auto_save or ask):
        raise Stop("saving by hand needs a person at a visible browser; nothing typed")
    open_page(page, settings, config)
    controls = layout(page, config, settings.refused, settings.auto_save)
    _refuse_breaks(controls, new)
    held = {name: old[name] for name in config.fields}
    if read(controls) != held:
        raise Stop(f"page {config.name}: the draft changed since it was compared; not written")
    wanted = held | new
    for name, text in new.items():
        controls[name][0].fill(text)
        pause(page, settings)
    wrong = _unequal(read(controls), wanted)
    if wrong:
        raise Stop(f"{wrong}: the field does not hold the text after typing; not saved")
    check_place(page, config)
    if settings.auto_save:
        _click_save(page, settings, config)
    else:
        _wait_for_hand(page, settings, ask(config))
    settle(page, settings)
    check_blocked(page)
    wrong = _unequal(read_page(page, settings, config), wanted)
    if wrong:
        raise Stop(f"{wrong}: not saved, the reloaded draft differs; check it in the browser")


def _signed_in(page, settings: Settings) -> bool:
    try:
        check_address(page.url, settings.hosts)
        return not visible(page, SIGN_IN) and page.locator(settings.signed_in).count() > 0
    except StoreError:
        return False
    except Exception:  # the page is navigating under the person's hands
        return False


def wait_for_person(page, settings: Settings) -> None:
    """Open the sign-in address once, then only watch until the person has signed in."""
    page.goto(settings.login_url, wait_until="domcontentloaded")
    seen = 0
    for _ in range(settings.login_wait):
        seen = seen + 1 if _signed_in(page, settings) else 0
        if seen >= 3:  # some sites show their own page for a moment before redirecting
            return
        page.wait_for_timeout(1000)
    raise Stop(f"not signed in after {settings.login_wait} s")
