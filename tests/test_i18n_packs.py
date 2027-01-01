"""i18n tools: key paths, placeholder signatures, pack discovery and the commands."""

import json
import random
import subprocess
from pathlib import Path

import i18n_files
import i18n_keys
import i18n_packs
import pytest

BASE = {"menu": {"start": "Start", "hello": "Hello {name}"}, "title": "Title", "code": "123"}
XA = {"menu": {"start": "Xstart"}, "title": "Title", "code": "123"}
XB = {"menu": {"start": "Ystart", "hello": "Yhello {name}"}, "title": "Ytitle", "code": "123"}


def put(path: Path, data: dict, indent: int = 2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")


def read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def layout(root: Path, folder: str) -> Path:
    packs = root / folder
    for code, data in (("en", BASE), ("fr", XA), ("de", XB)):
        put(packs / f"{code}.json", data)
    return packs


@pytest.fixture(params=["lang", "sub project/text packs"])
def packs(request, tmp_path, monkeypatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "crepidoma.toml").write_text('[i18n]\nbase = "en"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return layout(tmp_path, request.param)


def run(packs: Path, *argv: str) -> int:
    return i18n_packs.main([*argv, "--packs-dir", str(packs)])


@pytest.mark.parametrize("seed", range(50))
def test_tokens_ignore_surrounding_text_and_order(seed):
    rng = random.Random(seed)  # noqa: S311
    marks = rng.sample(["{a}", "{{b}}", "{0}", "%s", "%d", "%1$s", "%(c)s"], 3)
    words = ["one", "two", "50%", "é"]
    first = " ".join([rng.choice(words), *marks])
    rng.shuffle(marks)
    second = " ".join([*marks, rng.choice(words)])
    assert i18n_keys.tokens(first) == i18n_keys.tokens(second)
    assert i18n_keys.tokens(first) != i18n_keys.tokens(rng.choice(words))


def test_tokens_of_plural_message_are_its_arguments():
    one = "{count, plural, one {# file by {user}} other {# files}}"
    many = "{count, plural, one {plik {user}} few {pliki} other {plikow}}"
    assert i18n_keys.tokens(one) == i18n_keys.tokens(many)
    assert i18n_keys.tokens("{n, number}") == i18n_keys.tokens("{n}")
    assert i18n_keys.tokens("100% sure, 5%off") == i18n_keys.tokens("none")


def test_set_refuses_a_key_that_is_also_a_group(packs, tmp_path, capsys):
    payload = tmp_path / "payload.json"
    put(payload, {"en": {"title.sub": "x"}})
    assert run(packs, "set", str(payload)) == 1
    assert "both a text and a group" in capsys.readouterr().err


def test_check_reports_missing_extra_and_placeholders(packs, capsys):
    put(packs / "de.json", {**XB, "old": "x", "menu": {"start": "Y", "hello": "Yhello"}})
    assert run(packs, "check") == 1
    out = capsys.readouterr().out
    assert "de missing 0 extra 1 placeholders 1" in out
    assert "fr missing 1 extra 0 placeholders 0" in out
    assert "fr missing menu.hello" in out
    assert "de placeholders menu.hello" in out


def test_check_passes_and_names_what_it_checked(packs, capsys):
    for code in ("fr", "de"):
        put(packs / f"{code}.json", BASE)
    assert run(packs, "check") == 0
    assert capsys.readouterr().out.startswith("ok 3 packs, 4 keys, base en")


def test_check_output_is_bounded_and_report_is_full(packs, tmp_path, capsys):
    put(packs / "en.json", {f"k{n}": "text" for n in range(200)})
    report = tmp_path / "out.txt"
    assert run(packs, "check", "--report", str(report)) == 1
    out = capsys.readouterr().out
    assert len(out.splitlines()) <= 20 and len(out.encode()) <= 1024
    assert "k199" in report.read_text(encoding="utf-8")


def test_stub_prefix_is_an_input(packs, capsys):
    for code in ("fr", "de"):
        put(packs / f"{code}.json", {**BASE, "title": "FIXME title"})
    assert run(packs, "check") == 0
    assert run(packs, "check", "--stub", "FIXME ") == 1
    assert "placeholder-text 1" in capsys.readouterr().out


def test_a_folder_without_packs_is_an_error(tmp_path, capsys):
    (tmp_path / "none").mkdir()
    assert i18n_packs.main(["check", "--packs-dir", str(tmp_path / "none")]) == 2
    assert capsys.readouterr().out == ""


def test_base_is_required_when_the_files_do_not_show_it(tmp_path, capsys):
    for code in ("fr", "de"):
        put(tmp_path / f"{code}.json", BASE)
    assert i18n_packs.main(["check", "--packs-dir", str(tmp_path)]) == 2
    assert "--base" in capsys.readouterr().err
    assert i18n_packs.main(["check", "--packs-dir", str(tmp_path), "--base", "fr"]) == 0


def test_configured_locale_without_a_file_is_an_error(packs, capsys):
    assert run(packs, "check", "--locales", "en,fr,it") == 2
    assert "it" in capsys.readouterr().err


def test_todo_lists_missing_and_untranslated(packs, capsys):
    put(packs / "it.json", {**XB, "title": "Itit"})
    assert run(packs, "todo", "fr") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].split("\t") == ["menu.hello", "Hello {name}"]
    assert "title\tTitle" in out
    assert not [line for line in out if line.startswith("code")]
    assert run(packs, "todo", "all") == 0
    assert "fr missing 1 same 1" in capsys.readouterr().out


def test_get_prints_one_line_per_pack(packs, capsys):
    assert run(packs, "get", "menu.hello", "--langs", "en,fr") == 0
    assert capsys.readouterr().out.splitlines() == ["en\tHello {name}", "fr\t<missing>"]
    assert run(packs, "get", "nope") == 1


def test_set_writes_in_base_order_and_keeps_indent(packs, tmp_path):
    put(packs / "fr.json", XA, indent=4)
    payload = tmp_path / "payload.json"
    put(payload, {"fr": {"menu.hello": "Bonjour {name}"}})
    assert run(packs, "set", str(payload)) == 0
    assert list(read(packs / "fr.json")["menu"]) == ["start", "hello"]
    assert '\n    "menu"' in (packs / "fr.json").read_text(encoding="utf-8")


def test_set_refuses_unknown_keys_and_writes_nothing(packs, tmp_path, capsys):
    before = (packs / "fr.json").read_bytes()
    payload = tmp_path / "payload.json"
    put(payload, {"fr": {"menu.hello": "ok", "nope": "x"}, "zz": {"title": "x"}})
    assert run(packs, "set", str(payload)) == 1
    assert (packs / "fr.json").read_bytes() == before
    assert "fr\tnope" in capsys.readouterr().out


def test_rm_refuses_packs_outside_the_repository(tmp_path, monkeypatch, capsys):
    outside = layout(tmp_path, "elsewhere")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(repo)
    before = (outside / "fr.json").read_bytes()
    assert i18n_packs.main(["rm", "title", "--base", "en", "--packs-dir", str(outside)]) == 2
    assert (outside / "fr.json").read_bytes() == before
    assert "outside the repository" in capsys.readouterr().err


def test_flat_packs_stay_flat_and_keep_line_endings(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    for code in ("en", "fr"):
        text = '{\r\n  "a.b": "x",\r\n  "a.c": "y"\r\n}'
        (tmp_path / f"{code}.json").write_bytes(text.encode())
    assert i18n_packs.main(["rm", "a.c", "--base", "en", "--packs-dir", str(tmp_path)]) == 0
    assert (tmp_path / "fr.json").read_bytes() == b'{\r\n  "a.b": "x"\r\n}'


def test_rm_removes_a_group_from_every_pack(packs, capsys):
    assert run(packs, "rm", "menu") == 0
    assert "menu" not in read(packs / "de.json")
    assert capsys.readouterr().out.strip() == "removed 5"
    assert run(packs, "rm", "menu") == 1


def test_duplicate_and_invalid_json_are_findings(packs, capsys):
    (packs / "fr.json").write_text('{"a": "1", "a": "2"}', encoding="utf-8")
    assert run(packs, "check") == 1
    assert "duplicate key 'a'" in capsys.readouterr().err


def test_discovery_finds_the_pack_folder(tmp_path, monkeypatch):
    folder = layout(tmp_path, "deep/words")
    put(tmp_path / "other" / "en.json", {"x": "y"})
    names = ["deep/words/en.json", "deep/words/fr.json", "deep/words/de.json", "other/en.json"]
    monkeypatch.chdir(tmp_path)
    found = i18n_files.find_dir(tmp_path, tmp_path, "{locale}.json", lambda *_: names)
    assert found == folder


@pytest.mark.parametrize("empty", ["aa", "en", "zz"])
def test_an_empty_pack_does_not_hide_the_folder(tmp_path, empty):
    names = [f"words/{code}.json" for code in sorted({"en", "fr", empty})]
    for name in names:
        put(tmp_path / name, {} if name == f"words/{empty}.json" else BASE)
    found = i18n_files.find_dir(tmp_path, tmp_path, "{locale}.json", lambda *_: names)
    assert found == tmp_path / "words"


@pytest.mark.parametrize("value", [None, {}, ""])
def test_no_text_where_the_base_has_text_is_a_finding(packs, capsys, value):
    put(packs / "fr.json", {**BASE, "title": value})
    put(packs / "de.json", BASE)
    assert run(packs, "check") == 1
    assert "fr empty title" in capsys.readouterr().out
    assert run(packs, "todo", "fr") == 0
    assert "title\tTitle" in capsys.readouterr().out


def test_an_empty_text_is_fine_where_the_base_is_empty(packs, capsys):
    for code in ("en", "fr", "de"):
        put(packs / f"{code}.json", {"gap": "", "title": "T"})
    assert run(packs, "check") == 0, capsys.readouterr().out


def test_discovery_with_two_candidates_asks_which(tmp_path):
    layout(tmp_path, "a")
    layout(tmp_path, "b")
    names = [f"{folder}/{code}.json" for folder in "ab" for code in ("en", "fr")]
    with pytest.raises(i18n_files.UsageError, match="--packs-dir"):
        i18n_files.find_dir(tmp_path, tmp_path, "{locale}.json", lambda *_: names)


def test_config_and_nested_pattern(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    for code in ("xx", "yy"):
        put(tmp_path / "res" / code / "ui.json", BASE)
    config = '[i18n]\npacks_dir = "res"\npattern = "{locale}/ui.json"\nbase = "xx"\n'
    (tmp_path / "crepidoma.toml").write_text(config, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert i18n_packs.main(["check"]) == 0
    assert "ok 2 packs" in capsys.readouterr().out
