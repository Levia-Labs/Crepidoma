"""The save-draft button: what it must be, and the only click of the portal tools.

Usage: from store_portal_save import click, one, save_button

Used only with auto_save. The button is looked at, judged, and then looked at again and
clicked inside one script call, so nothing can change in between. It is never a form submit
button. What a page draws or does is not all visible to a script: see the store README.
"""

import json

from store_portal_config import Page, Stop
from store_portal_words import refused_word

# Gathers what the control is and says. With `expected`, clicks it only if that is unchanged.
LOOK = r"""(e, expected) => {
  const all = [e, ...e.querySelectorAll('*')];
  const generated = all.flatMap(x => ['::before', '::after']
    .map(p => getComputedStyle(x, p).content)).filter(c => c !== 'none' && c !== 'normal');
  const plain = /^"(?:[^"\\]|\\.)*"$/;
  const styled = generated.filter(c => plain.test(c) && /\p{L}/u.test(c));
  const seeable = x => x.checkVisibility({opacityProperty: true, visibilityProperty: true,
    checkOpacity: true, checkVisibilityCSS: true});
  const invisible = !seeable(e) || all.slice(1).some(x =>
    !!x.textContent.trim() && x.checkVisibility() && !seeable(x));
  const up = x => x.parentElement || x.getRootNode().host || null;
  let outside = false;
  for (let x = up(e); x; x = up(x)) {
    outside ||= x.matches('a, button, label, summary, [role=button], [role=link]');
  }
  const acting = 'a, area, button, input, select, textarea, label, summary, details, iframe, ' +
    'object, embed, title, [onclick], [tabindex], [contenteditable], [role=button], ' +
    '[role=link], [role=menuitem], [role=checkbox], [role=switch], [role=tab], [role=option], ' +
    '[aria-label], [aria-labelledby], [title], [alt]:not([alt=""])';
  const root = e.getRootNode();
  e.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
  const box = e.getBoundingClientRect();
  const covered = !box.width || !box.height || [0.25, 0.5, 0.75].some(at => {
    const x = box.left + box.width * at, y = box.top + box.height / 2;
    let hit = document.elementFromPoint(x, y);
    while (hit?.shadowRoot) {
      const inner = hit.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    return !(hit && e.contains(hit));
  });
  const named = e.ariaLabelledByElements || (e.getAttribute('aria-labelledby') || '')
    .split(/\s+/).filter(Boolean).map(id => root.getElementById(id)).filter(Boolean);
  const type = (e.type || e.getAttribute('type') || '').toLowerCase();
  const about = {
    tag: e.localName,
    type,
    role: e.getAttribute('role'),
    text: e.localName === 'input' ? e.value : e.innerText,
    all: e.textContent,
    styled: styled.join(' '),
    value: e.getAttribute('value'),
    label: e.getAttribute('aria-label'),
    labelledby: [...named].map(x => x.textContent).join(' '),
    labels: [...(e.labels || [])].map(x => x.textContent).join(' '),
    symbols: all.some(x => x.localName === 'use'),
    opaque: generated.some(c => !plain.test(c)) ||
      all.some(x => getComputedStyle(x).content !== 'normal'),
    invisible,
    title: e.getAttribute('title'),
    name: e.getAttribute('name'),
    id: e.id,
    formaction: e.getAttribute('formaction'),
    action: e.form ? e.form.getAttribute('action') : null,
    href: e.getAttribute('href'),
    submits: !!e.form && ['submit', 'image', 'reset'].includes(type),
    inside: !!e.shadowRoot || all.slice(1).some(x =>
      x.matches(acting) || !!x.onclick || !!x.shadowRoot),
    outside,
    covered,
    locked: e.matches(':disabled') || e.getAttribute('aria-disabled') === 'true',
  };
  const seen = JSON.stringify(about);
  if (expected === null) return seen;
  if (seen !== expected) return 'changed';
  e.click();
  return seen;
}"""
# What a control says about itself and where it sends; searched for refused words.
SAID = ("text", "all", "styled", "value", "title", "name", "id")
WORDS = (*SAID, "label", "labelledby", "labels")
SENDS = ("formaction", "action", "href")


def one(page, selector: str, what: str):
    found = page.locator(selector)
    count = found.count()
    if count != 1:
        raise Stop(f"{what}: {'missing' if not count else f'{count} matches, need one'}")
    if not found.is_visible():
        raise Stop(f"{what}: hidden")
    return found


def _plain(text: object) -> str:
    return " ".join(str(text or "").split()).casefold()


def problem(about: dict, label: str, extra: tuple[str, ...] = ()) -> str:
    """Why a control is not the save button the config describes, else ""."""
    tag = about["tag"]
    if tag == "label":
        return "the save control is a label element"
    is_input = tag == "input" and about["type"] in ("button", "submit")
    if not (tag == "button" or is_input or about.get("role") == "button"):
        return "the save control is not a button"
    if about.get("submits"):
        return "the save button would submit a form; the tool never does"
    if about.get("inside"):
        return "the save button holds a control or a labelled element"
    if about.get("outside"):
        return "the save button sits inside a link or another control"
    if about.get("symbols"):
        return "the save button draws from a symbol defined elsewhere"
    word = refused_word(*(str(about.get(key) or "") for key in (*WORDS, *SENDS)), extra=extra)
    if word:
        return f"click refused, the save control reads as {word!r}"
    if about.get("styled"):
        return "the style sheet adds text to the save button"
    if about.get("opaque"):
        return "the save button has generated content that cannot be read"
    if about.get("invisible"):
        return "the save button or its text is invisible"
    if about.get("covered") and not about.get("locked"):
        return "the save button is covered by another element"
    wanted = _plain(label)
    shown = _plain(about.get("text"))
    names = [_plain(about.get(key)) for key in ("label", "labelledby", "labels")]
    if shown and shown != wanted:
        return "the save button does not show the configured label"
    if not shown:
        names += [_plain(about.get(key)) for key in ("title", "value")]
        if not any(names):
            return "the save button carries no label"
    if any(name and name != wanted for name in names):
        if shown:
            return "the accessible name of the save button disagrees with its text"
        return "the save button does not carry the configured label"
    return ""


def save_button(page, config: Page, extra: tuple[str, ...] = ()):
    """The one save button, judged: (locator, what was seen, as text)."""
    button = one(page, config.save, f"page {config.name}: save button")
    seen = button.evaluate(LOOK, None)
    why = problem(json.loads(seen), config.save_label, extra)
    if why:
        raise Stop(f"page {config.name}: {why}")
    return button, seen


def click(page, config: Page, selector: str, extra: tuple[str, ...] = ()) -> None:
    """The only click there is."""
    if selector != config.save:
        raise Stop("click refused: only the save-draft button named in the config is clicked")
    button, seen = save_button(page, config, extra)
    if json.loads(seen).get("locked"):
        raise Stop(f"page {config.name}: the save button is disabled")
    if button.evaluate(LOOK, seen) != seen:
        raise Stop(f"page {config.name}: the save button changed while checked; not clicked")
