"""Pure operations on translation packs: dotted keys, placeholder signatures and comparisons.

Usage: from i18n_keys import compare, flatten, leaves, tokens
"""

import re
from collections import Counter
from collections.abc import Iterator

from i18n_icu import brace_names
from i18n_plurals import (
    SUFFIXES,
    allowed,
    branch_findings,
    optional,
    plural_stems,
    required,
    split_form,
)

# printf conversions (C, Python, Java, Apple `%@`); a letter right after means ordinary text.
PRINTF = re.compile(
    r"%(?:\([^)]+\))?(?:\d+\$)?[-+#0]*\d*(?:\.\d+)?(?:hh|ll|[hlz])?[sdiufFxXeEgGc@](?![A-Za-z])"
)
COUNT = {"{count}", "{{count}}"}


def leaves(node: dict, prefix: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], object]]:
    """(key path, value) of every leaf in document order. An empty group is a leaf."""
    for key, value in node.items():
        if isinstance(value, dict) and value:
            yield from leaves(value, (*prefix, key))
        else:
            yield (*prefix, key), value


def flatten(node: dict) -> dict:
    return {".".join(path): value for path, value in leaves(node)}


def text_of(value: object) -> str:
    if isinstance(value, list):
        return " ".join(text_of(item) for item in value)
    if isinstance(value, dict):
        return " ".join(text_of(item) for item in value.values())
    return value if isinstance(value, str) else ""


def tokens(value: object) -> tuple[frozenset[str], tuple[str, ...]]:
    """What a translation must keep: brace arguments, and printf conversions with their count."""
    text = text_of(value)
    return frozenset(brace_names(text)), tuple(sorted(PRINTF.findall(text.replace("%%", ""))))


def has_letter(value: object) -> bool:
    return re.search(r"[^\W\d_]", text_of(value)) is not None


def is_stub(value: object, stub: str | None) -> bool:
    return bool(stub) and isinstance(value, str) and value.startswith(str(stub))


def fixed_keys(base: dict, others: list[dict]) -> set[str]:
    """Keys that two or more other packs all leave equal to base: untranslated on purpose."""
    if len(others) < 2:
        return set()
    return {key for key, text in base.items() if all(other.get(key) == text for other in others)}


def form_of(stems: set[str], key: str) -> tuple[str, str] | None:
    form = split_form(key)
    return form if form and form[0] in stems else None


def ordered(base: dict) -> list[str]:
    """Base keys in base order, each plural stem expanded to all its forms."""
    stems = plural_stems(base)
    out: dict[str, None] = {}
    for key in base:
        form = form_of(stems, key)
        names = [f"{form[0]}_{name}" for name in SUFFIXES] if form else [key]
        out.update(dict.fromkeys(names))
    return list(out)


def source(base: dict, key: str) -> object:
    """The base text a key translates; a form base lacks takes the `other` one."""
    if key in base:
        return base[key]
    return base[f"{split_form(key)[0]}_other"]


def accepts(base: dict, key: str, locale: str) -> bool:
    """True when a pack of this locale may hold the key."""
    form = form_of(plural_stems(base), key)
    return key in base or bool(form and form[1] in allowed(form[0], locale))


def mismatch(base: dict, stems: set[str], key: str, value: object) -> bool:
    form = form_of(stems, key)
    if not form or form[1] == "other":
        return tokens(source(base, key)) != tokens(value)
    # A single form may leave the count out ("one file"), never another argument.
    forms = [tokens(base[k]) for k in (f"{form[0]}_{name}" for name in SUFFIXES) if k in base]
    braces, printf = tokens(value)
    most: Counter = Counter()
    for _, found in forms:
        most |= Counter(found)
    needed = tokens(base[f"{form[0]}_other"])[0] - COUNT
    known = frozenset().union(*(found for found, _ in forms))
    return not needed <= braces <= known or bool(Counter(printf) - most)


def no_text(wanted: object, value: object) -> bool:
    """True for "", null or an empty object where the base has something else."""
    if value == "":
        return wanted not in ("", None, [], {})
    return (value is None or value == {}) and bool(text_of(wanted))


def branches(base: dict, own: dict, keys: list[str], locale: str) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    for key in keys:
        hard, soft = branch_findings(text_of(source(base, key)), text_of(own[key]), locale)
        errors += [f"{key} ({reason})" for reason in hard]
        warnings += [f"{key} ({reason})" for reason in soft]
    return errors, warnings


def compare(
    base: dict, own: dict, fixed: set[str], stub: str | None, locale: str
) -> dict[str, list[str]]:
    """Problem keys of one pack against base, by kind."""
    stems = plural_stems(base)
    wanted = [
        key
        for key in ordered(base)
        if (form[1] in required(form[0], locale) if (form := form_of(stems, key)) else True)
    ]
    extra = [key for key in own if not accepts(base, key, locale)]
    known = [key for key in own if key not in extra]
    stubs = [key for key, value in own.items() if is_stub(value, stub)]
    checked = [key for key in known if key not in stubs]
    empty = [key for key in checked if no_text(source(base, key), own[key])]
    checked = [key for key in checked if key not in empty]
    absent = [key for key in wanted if key not in own]
    soft = [k for k in absent if (form := form_of(stems, k)) and form[1] in optional(locale)]
    errors, warnings = branches(base, own, checked, locale)
    return {
        "missing": [key for key in absent if key not in soft],
        "missing-many": soft,
        "empty": empty,
        "extra": extra,
        "placeholders": [key for key in checked if mismatch(base, stems, key, own[key])],
        "branches": errors,
        "branches-many": warnings,
        "placeholder-text": stubs,
        "same": [
            key
            for key in checked
            if key in base and own[key] == base[key] and has_letter(base[key]) and key not in fixed
        ],
    }


def under(key: str, prefix: str) -> bool:
    """True for the key itself and for everything inside the group it names."""
    return key == prefix or key.startswith(prefix + ".")
