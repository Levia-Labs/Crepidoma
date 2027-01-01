"""Plural forms per language: suffix keys (`name_one`) and ICU plural and select branches.

Usage: from i18n_plurals import branch_findings, categories, plural_stems
"""

import re

from i18n_icu import blocks

SUFFIXES = ("zero", "one", "two", "few", "many", "other")  # CLDR category names, in CLDR order
# Cardinal categories by language: Unicode CLDR, supplemental/plurals.xml (unicode-org/cldr).
CARDINAL = {
    "other": "bm bo dz hnj id ig ii ja jbo jv jw kde kea km ko lkt lo ms my nqo osa sah ses sg"
    " su th to tpi vi wo yo yue zh",
    "one other": "af ak am an as asa ast az bal bem bez bg bho bn brx ce ceb cgg chr ckb csw da"
    " de doi dv ee el en eo et eu fa ff fi fil fo fur fy gl gsw gu guw ha haw hi hu hy ia io is"
    " jgo ji jmc ka kab kaj kcg kk kkj kl kn ks ksb ku ky lb lg lij ln mas mg mgo mk ml mn mr"
    " nah nb nd ne nl nn nnh no nr nso ny nyn om or os pa pap pcm ps rm rof rwk saq sc sd sdh"
    " seh si sn so sq ss ssy st sv sw syr ta te teo ti tig tk tl tn tr ts tzm ug ur uz ve vo"
    " vun wa wae xh xog yi zu",
    "one many other": "ca es fr it pt vec",
    "one two other": "he iu iw naq sat se sma smi smj smn sms",
    "zero one other": "blo ksh lag lv prg",
    "one few other": "bs hr mo ro sh shi sr",
    "one few many other": "be cs lt pl ru sk uk",
    "one two few other": "dsb gd hsb sl",
    "one two few many other": "br ga gv mt",
    "zero one two few many other": "ar ars cy kw",
}
LANGUAGES = {
    code: frozenset(names.split()) for names, codes in CARDINAL.items() for code in codes.split()
}


# CLDR `many` in these languages covers only millions (ca es fr it pt) or fractions (cs lt sk),
# so a pack without that form is warned about rather than failed.
SOFT_MANY = frozenset(("ca", "cs", "es", "fr", "it", "lt", "pt", "sk"))


def language(locale: str) -> str:
    return re.split(r"[-_]", locale)[0].lower()


def optional(locale: str) -> frozenset[str]:
    """Required plural forms whose absence is only a warning."""
    return frozenset(("many",)) if language(locale) in SOFT_MANY else frozenset()


def categories(locale: str) -> frozenset[str] | None:
    """Cardinal categories of the locale's language; None when the language is not listed."""
    return LANGUAGES.get(language(locale))


def split_form(key: str) -> tuple[str, str] | None:
    stem, _, category = key.rpartition("_")
    return (stem, category) if stem and category in SUFFIXES else None


def plural_stems(base: dict) -> set[str]:
    """Stems with an `_other` form and another form, or a count in the text."""
    found = set()
    for key, value in base.items():
        if (form := split_form(key)) and form[1] == "other":
            stem = form[0]
            counted = isinstance(value, str) and re.search(r"\{\s*count\b", value)
            if counted or any(f"{stem}_{name}" in base for name in SUFFIXES[:-1]):
                found.add(stem)
    return found


def required(stem: str, locale: str) -> frozenset[str]:
    """Forms a pack must hold; ordinal stems (other rules) only need `other`."""
    known = None if stem.endswith("_ordinal") else categories(locale)
    return known or frozenset(("other",))


def allowed(stem: str, locale: str) -> frozenset[str]:
    """Forms a pack may add; `zero` is the optional empty case of suffix plurals."""
    known = None if stem.endswith("_ordinal") else categories(locale)
    return known | {"zero"} if known else frozenset(SUFFIXES)


def branch_findings(base: str, own: str, locale: str) -> tuple[list[str], list[str]]:
    """(errors, warnings): what the translation's plural and select branches lack."""
    wanted = list(blocks(base))
    mine = list(blocks(own))
    kinds = {(name, kind) for name, kind, _ in mine}
    found = [f"{name}: {kind} dropped" for name, kind, _ in wanted if (name, kind) not in kinds]
    warned = []
    for name, kind, branches in mine:
        if "other" not in branches:
            found.append(f"{name}: no other")
        have = set(branches) | {"other"}
        need: set[str] = set()
        if kind == "plural":
            need = set(categories(locale) or ())
            # Where `one` means the number 1 alone, an exact `=1` covers it.
            if "=1" in have and not need & {"zero", "two", "few"}:
                have.add("one")
        elif kind == "select":
            need = {
                key for other, sort, keys in wanted if (other, sort) == (name, kind) for key in keys
            }
        lacking = need - have
        soft = lacking & optional(locale) if kind == "plural" else set()
        if soft:
            warned.append(f"{name}: lacks {' '.join(sorted(soft))}")
        if hard := sorted(lacking - soft):
            found.append(f"{name}: lacks {' '.join(hard)}")
    return list(dict.fromkeys(found)), list(dict.fromkeys(warned))
