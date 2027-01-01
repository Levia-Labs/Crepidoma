"""i18n plurals: CLDR categories for suffix keys and ICU plural and select branches."""

import json
import subprocess
from pathlib import Path

import i18n_packs
import i18n_plurals
import pytest

EN = {"items_one": "{{count}} file", "items_other": "{{count}} files", "gender_other": "Other"}
RU = {
    "items_one": "{{count}} fajl",
    "items_few": "{{count}} fajla",
    "items_many": "{{count}} fajlov",
    "items_other": "{{count}} fajla",
    "gender_other": "Drugoj",
}
ICU = {
    "files": "{count, plural, one {# file of {user}} other {# files of {user}}}",
    "who": "{g, select, male {He} female {She} other {They}}",
}


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "crepidoma.toml").write_text('[i18n]\nbase = "en"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def put(repo: Path, code: str, data: dict) -> Path:
    path = repo / "lang" / f"{code}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def run(repo: Path, *argv: str) -> int:
    return i18n_packs.main([*argv, "--packs-dir", str(repo / "lang")])


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("en", "one other"),
        ("ru", "one few many other"),
        ("pt-BR", "one many other"),
        ("zh_Hans", "other"),
        ("ar", "zero one two few many other"),
    ],
)
def test_categories_by_language(locale, expected):
    assert i18n_plurals.categories(locale) == frozenset(expected.split())


def test_unknown_language_has_no_categories():
    assert i18n_plurals.categories("qq") is None


def test_forms_a_locale_needs_are_fine_and_unneeded_ones_optional(repo, capsys):
    put(repo, "en", EN)
    put(repo, "ru", RU)
    put(repo, "ja", {"items_other": "{{count}} ko", "gender_other": "Hoka"})
    assert run(repo, "check") == 0
    assert capsys.readouterr().out.startswith("ok 3 packs")


def test_a_form_the_locale_needs_is_a_finding(repo, capsys):
    put(repo, "en", EN)
    put(repo, "ru", {key: value for key, value in RU.items() if key != "items_few"})
    put(repo, "de", {**EN, "items_few": "x {{count}}"})
    assert run(repo, "check") == 1
    out = capsys.readouterr().out
    assert "ru missing items_few" in out
    assert "de extra items_few" in out
    assert "gender_one" not in out


def test_todo_and_set_cover_the_locale_forms(repo, capsys):
    put(repo, "en", EN)
    path = put(repo, "ru", {k: v for k, v in RU.items() if k != "items_few"})
    assert run(repo, "todo", "ru") == 0
    assert capsys.readouterr().out.splitlines() == ["items_few\t{{count}} files"]
    payload = repo / "payload.json"
    payload.write_text('{"ru": {"items_few": "{{count}} fajla"}}', encoding="utf-8")
    assert run(repo, "set", str(payload)) == 0
    keys = list(json.loads(path.read_text(encoding="utf-8")))
    assert keys.index("items_few") == keys.index("items_one") + 1


def test_matching_icu_branches_pass(repo, capsys):
    put(repo, "en", ICU)
    ru = "{count, plural, one {# f {user}} few {# f {user}} many {# f {user}} other {# f {user}}}"
    put(repo, "ru", {"files": ru, "who": "{g, select, male {On} female {Ona} other {Oni}}"})
    assert run(repo, "check") == 0, capsys.readouterr().out


@pytest.mark.parametrize(
    ("files", "who", "reason"),
    [
        ("{count} fichiers de {user}", None, "count: plural dropped"),
        ("{count, plural, one {# de {user}}}", None, "count: no other"),
        ("{count, plural, other {# de {user}}}", None, "count: lacks one"),
        (None, "{g, select, male {Il} other {Iel}}", "g: lacks female"),
        (None, "{g} dit", "g: select dropped"),
    ],
)
def test_broken_branches_are_findings(repo, capsys, files, who, reason):
    put(repo, "en", ICU)
    good = "{count, plural, one {# {user}} many {# {user}} other {# {user}}}"
    select = "{g, select, male {Il} female {Elle} other {Iel}}"
    put(repo, "fr", {"files": files or good, "who": who or select})
    assert run(repo, "check") == 1
    assert reason in capsys.readouterr().out


def test_an_exact_one_selector_counts_where_one_means_one(repo, capsys):
    text = "{n, plural, =1 {one file} other {# files}}"
    for code in ("en", "de"):
        put(repo, code, {"a": text})
    assert run(repo, "check") == 0, capsys.readouterr().out


@pytest.mark.parametrize("locale", ["es", "fr", "it", "pt-BR", "ca", "cs", "sk", "lt"])
def test_a_missing_many_form_only_warns(repo, capsys, locale):
    forms = sorted(i18n_plurals.categories(locale) - {"many"})
    own = {f"items_{form}": "{{count}} x" for form in forms}
    branches = " ".join(f"{form} {{# y {{user}}}}" for form in forms)
    files = f"{{count, plural, {branches}}}"
    put(repo, "en", {**EN, "files": ICU["files"]})
    put(repo, locale, {**own, "gender_other": "z", "files": files})
    assert run(repo, "check") == 0
    out = capsys.readouterr().out
    assert out.startswith("ok 2 packs")
    assert f"{locale} warning missing items_many" in out
    assert f"{locale} warning branches files (count: lacks many)" in out
    assert run(repo, "todo", locale) == 0
    assert "items_many\t" in capsys.readouterr().out


@pytest.mark.parametrize("locale", ["pl", "ru", "uk", "be", "ar"])
def test_a_missing_many_form_elsewhere_is_an_error(repo, capsys, locale):
    forms = i18n_plurals.categories(locale) - {"many"}
    put(repo, "en", EN)
    put(repo, locale, {**{f"items_{f}": "{{count}} x" for f in forms}, "gender_other": "z"})
    assert run(repo, "check") == 1
    assert f"{locale} missing items_many" in capsys.readouterr().out
